"""One reservation per logical transfer, retained until every owned handle closes."""

from __future__ import annotations

import contextlib
import errno
import os
import threading
import time
from collections.abc import Callable
from pathlib import Path
from uuid import uuid4

from ..runtime.registry import process_identity
from .contracts import (
    MAX_DOWNLOAD_BYTES,
    MAX_MASTER_STAGING_BYTES,
    MAX_TRANSFERS,
    MAX_UPLOAD_BYTES,
    STOP_DRAIN_SECONDS,
    TOTAL_TIMEOUT_SECONDS,
    FilesError,
    FilesOwner,
)


def storage_error(error: OSError) -> FilesError:
    code = (
        "insufficient_storage"
        if error.errno in {errno.ENOSPC, errno.EDQUOT}
        else "file_unavailable"
    )
    return FilesError(507 if code == "insufficient_storage" else 409, code)


def close_run_admission(database, owner: FilesOwner) -> None:
    with database.transaction() as db:
        db.execute(
            "INSERT OR IGNORE INTO profile_file_run_barriers VALUES (?, ?)",
            (owner.run_id, owner.profile_id),
        )


def files_quiescent(database, ref) -> bool:
    with database.read() as db:
        return (
            db.execute(
                "SELECT 1 FROM profile_file_transfers WHERE run_id = ? AND profile_id = ? LIMIT 1",
                (ref.run_id, ref.profile_id),
            ).fetchone()
            is None
        )


def wait_for_file_quiescence(database, ref, timeout=STOP_DRAIN_SECONDS) -> bool:
    """Used by the child supervisor as well as Master; never wait in a transaction."""
    close_run_admission(database, FilesOwner(ref.profile_id, ref.run_id))
    deadline = time.monotonic() + timeout
    while not files_quiescent(database, ref):
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return False
        time.sleep(min(0.05, remaining))
    return True


class TransferOperation:
    def __init__(self, manager, owner, kind, expected_size, authorize, staged, operation_id):
        self.manager = manager
        self.owner = owner
        self.kind = kind
        self.expected_size = expected_size
        self.digest = None
        self.authorize = authorize
        self.deadline = time.monotonic() + manager.total_timeout
        self.cancel = threading.Event()
        self.operation_id = operation_id
        self.stage = None
        self.stage_name = operation_id if staged else None
        self._refs = 1
        self._closing = False
        self._cleaning = False
        self._cleanups = []
        self.closed = threading.Event()

    def check(self):
        if self.cancel.is_set():
            raise FilesError(409, "stale_run")
        if time.monotonic() >= self.deadline:
            self.cancel.set()
            raise FilesError(504, "transfer_timeout")
        self.authorize()

    def pin(self):
        with self.manager._condition:
            if self._closing or self.closed.is_set():
                raise FilesError(409, "stale_run")
            self._refs += 1

    def unpin(self):
        with self.manager._condition:
            if self._refs <= 0:
                raise RuntimeError("Unbalanced Files operation ownership")
            self._refs -= 1
        self._cleanup_if_ready()

    def own(self, cleanup: Callable[[], None]):
        """Attach an already-owned FD/context; close only after all HTTP legs return."""
        with self.manager._condition:
            if self._closing:
                raise FilesError(409, "stale_run")
            self._cleanups.append(cleanup)

    def close(self):
        with self.manager._condition:
            if not self._closing:
                self._closing = True
                self._refs -= 1
        self._cleanup_if_ready()

    def _cleanup_if_ready(self):
        with self.manager._condition:
            if not self._closing or self._refs or self._cleaning or self.closed.is_set():
                return
            self._cleaning = True
        try:
            # Failed cleanup remains charged and is retried only by an explicit close.
            while self._cleanups:
                self._cleanups[-1]()
                self._cleanups.pop()
            if self.stage is not None:
                self.stage.close()
            if self.stage_name is not None:
                with contextlib.suppress(FileNotFoundError):
                    os.unlink(self.stage_name, dir_fd=self.manager._directory_fd)
            with self.manager.database.transaction() as db:
                db.execute(
                    "DELETE FROM profile_file_transfers WHERE operation_id = ?",
                    (self.operation_id,),
                )
            with self.manager._condition:
                self.manager._operations.pop(self.operation_id, None)
                self.closed.set()
                self.manager._condition.notify_all()
        finally:
            with self.manager._condition:
                self._cleaning = False


class TransferManager:
    def __init__(
        self,
        database,
        directory: Path,
        *,
        total_timeout=TOTAL_TIMEOUT_SECONDS,
        staging_limit=MAX_MASTER_STAGING_BYTES,
        transfer_limit=MAX_TRANSFERS,
    ):
        self.database = database
        self.directory = Path(directory)
        self.total_timeout = total_timeout
        self.staging_limit = staging_limit
        self.transfer_limit = transfer_limit
        self._condition = threading.Condition(threading.RLock())
        self._operations = {}
        self.directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        self._directory_fd = os.open(self.directory, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        os.fchmod(self._directory_fd, 0o700)
        self._identity = process_identity(os.getpid())

    def begin(self, owner, kind, expected_size, authorize, *, staged=True):
        if kind not in {"action", "upload", "download"}:
            raise ValueError("Unknown Files operation")
        cap = MAX_UPLOAD_BYTES if kind == "upload" else MAX_DOWNLOAD_BYTES
        if expected_size is not None and (
            type(expected_size) is not int or expected_size < 0 or expected_size > cap
        ):
            raise FilesError(413, "upload_too_large" if kind == "upload" else "download_too_large")
        reserved = 0
        if staged:
            reserved = MAX_UPLOAD_BYTES if expected_size is None else expected_size
        authorize()
        operation_id = uuid4().hex
        operation = TransferOperation(
            self, owner, kind, expected_size, authorize, staged, operation_id
        )
        with self._condition:
            with self.database.transaction() as db:
                if db.execute(
                    "SELECT 1 FROM profile_file_run_barriers WHERE run_id = ?", (owner.run_id,)
                ).fetchone():
                    raise FilesError(409, "stale_run")
                count = db.execute(
                    "SELECT COUNT(*) FROM profile_file_transfers WHERE kind != 'action'"
                ).fetchone()[0]
                if kind != "action" and count >= self.transfer_limit:
                    raise FilesError(429, "transfer_limit")
                if (
                    kind == "upload"
                    and db.execute(
                        "SELECT 1 FROM profile_file_transfers WHERE profile_id = ? AND kind = 'upload'",
                        (owner.profile_id,),
                    ).fetchone()
                ):
                    raise FilesError(429, "transfer_limit")
                occupied = db.execute(
                    "SELECT COALESCE(SUM(reserved_bytes), 0) FROM profile_file_transfers"
                ).fetchone()[0]
                if occupied + reserved > self.staging_limit:
                    raise FilesError(429, "staging_budget")
                free = os.fstatvfs(self._directory_fd)
                if reserved and free.f_bavail * free.f_frsize < reserved + occupied:
                    raise FilesError(507, "insufficient_storage")
                db.execute(
                    "INSERT INTO profile_file_transfers VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        operation_id,
                        owner.profile_id,
                        owner.run_id,
                        owner.run_scope,
                        kind,
                        reserved,
                        self._identity.pid,
                        self._identity.start_ticks,
                        operation.stage_name,
                    ),
                )
            self._operations[operation_id] = operation
        try:
            operation.check()
            if staged:
                fd = os.open(
                    operation_id,
                    os.O_CREAT | os.O_EXCL | os.O_RDWR | os.O_NOFOLLOW,
                    0o600,
                    dir_fd=self._directory_fd,
                )
                operation.stage = os.fdopen(fd, "w+b")
            return operation
        except BaseException:
            operation.close()
            raise

    def cancel_run(self, owner):
        close_run_admission(self.database, owner)
        with self._condition:
            for operation in self._operations.values():
                if operation.owner == owner:
                    operation.cancel.set()
            self._condition.notify_all()

    def drain(self, owner, timeout=STOP_DRAIN_SECONDS):
        return wait_for_file_quiescence(self.database, owner, timeout)

    def shutdown(self):
        with self._condition:
            for operation in self._operations.values():
                operation.cancel.set()
            if not self._operations:
                os.close(self._directory_fd)
