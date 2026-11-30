"""One reservation per logical transfer, retained until every owned handle closes."""

from __future__ import annotations

import contextlib
import errno
import os
import re
import stat
import threading
import time
from collections.abc import Callable
from pathlib import Path
from uuid import uuid4

from ..dto import ProcessIdentity
from ..runtime.registry import current_host_id, probe_process, process_identity
from ..storage.capacity import ProcessLiveness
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


def pending_stage_bytes(reserved: int, stage) -> int:
    """Current free space already excludes allocated blocks of an owned stage."""
    if not reserved:
        return 0
    try:
        allocated = os.fstat(stage.fileno()).st_blocks * 512
    except (AttributeError, OSError, ValueError):
        # Another manager's or otherwise uninspectable stage retains its full charge.
        return reserved
    return max(0, reserved - allocated)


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


def wait_for_file_quiescence(
    database, ref, timeout=STOP_DRAIN_SECONDS, *, retry_cleanup=None
) -> bool:
    """Used by the child supervisor as well as Master; never wait in a transaction."""
    close_run_admission(database, FilesOwner(ref.profile_id, ref.run_id))
    deadline = time.monotonic() + timeout
    while True:
        if retry_cleanup is not None:
            retry_cleanup()
        if files_quiescent(database, ref):
            return True
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return False
        time.sleep(min(0.05, remaining))


class TransferOperation:
    def __init__(self, manager, owner, kind, expected_size, authorize, operation_id, cancel):
        self.manager = manager
        self.owner = owner
        self.kind = kind
        self.expected_size = expected_size
        self.digest = None
        self.authorize = authorize
        self.deadline = time.monotonic() + manager.total_timeout
        self.cancel = cancel if cancel is not None else threading.Event()
        self.operation_id = operation_id
        self.stage = None
        self.stage_name = None
        self._refs = 1
        self._closing = False
        self._cleaning = False
        self._cleanups = []
        self.closed = threading.Event()

    def check(self):
        self.check_cancelled()
        self.authorize()

    def check_cancelled(self):
        if self.cancel.is_set():
            raise FilesError(409, "stale_run")
        if time.monotonic() >= self.deadline:
            self.cancel.set()
            raise FilesError(504, "transfer_timeout")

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
            # Failed cleanup remains charged; drain/shutdown retry only after all owners join.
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
                self.manager._close_directory_if_idle()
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
        self._closed = False
        self.directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        self._directory_fd = os.open(self.directory, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        os.fchmod(self._directory_fd, 0o700)
        self._identity = process_identity(os.getpid())
        self._host_id = current_host_id()
        self.recover_dead()

    def begin(self, owner, kind, expected_size, authorize, *, staged=True, cancel=None):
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
            self, owner, kind, expected_size, authorize, operation_id, cancel
        )
        with self._condition:
            if self._closed:
                raise FilesError(409, "stale_run")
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
                reservations = tuple(
                    db.execute(
                        "SELECT operation_id, reserved_bytes FROM profile_file_transfers "
                        "WHERE reserved_bytes > 0"
                    )
                )
                occupied = sum(row["reserved_bytes"] for row in reservations)
                if occupied + reserved > self.staging_limit:
                    raise FilesError(429, "staging_budget")
                pending = reserved
                for row in reservations:
                    owned = self._operations.get(row["operation_id"])
                    pending += pending_stage_bytes(
                        row["reserved_bytes"], owned.stage if owned is not None else None
                    )
                free = os.fstatvfs(self._directory_fd)
                if reserved and free.f_bavail * free.f_frsize < pending:
                    raise FilesError(507, "insufficient_storage")
                db.execute(
                    "INSERT INTO profile_file_transfers VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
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
                        self._host_id,
                    ),
                )
            self._operations[operation_id] = operation
        try:
            operation.check()
            if staged:
                fd = os.open(
                    ".",
                    os.O_TMPFILE | os.O_RDWR | os.O_CLOEXEC,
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

    def recover_dead(self, owner=None, *, worker_quiescent=False):
        """Reclaim anonymous stages only after exact Master and remote-owner proofs."""
        with self.database.read() as db:
            rows = tuple(
                db.execute(
                    "SELECT f.*, p.worker_id FROM profile_file_transfers f "
                    "LEFT JOIN browser_run_placements p ON p.run_id = f.run_id"
                )
            )
        for row in rows:
            if owner is not None and row["run_scope"] != owner.run_scope:
                continue
            if row["worker_id"] is not None and not worker_quiescent:
                continue
            if (
                not worker_quiescent
                and row["run_scope"] != FilesOwner(row["profile_id"], row["run_id"]).run_scope
            ):
                continue
            if (
                not row["owner_host_id"]
                or probe_process(
                    row["owner_host_id"],
                    ProcessIdentity(row["owner_pid"], row["owner_start_ticks"]),
                )
                is not ProcessLiveness.DEAD
            ):
                continue
            name = row["stage_name"]
            if name is not None:
                # Named stages from an interrupted earlier admission remain charged
                # until their exact generated entry has also been removed safely.
                if not re.fullmatch(r"[a-f0-9]{32}", name):
                    continue
                try:
                    info = os.stat(name, dir_fd=self._directory_fd, follow_symlinks=False)
                    if not stat.S_ISREG(info.st_mode):
                        continue
                    os.unlink(name, dir_fd=self._directory_fd)
                except FileNotFoundError:
                    pass
                except OSError:
                    continue
            with self.database.transaction() as db:
                db.execute(
                    "DELETE FROM profile_file_transfers WHERE operation_id = ?",
                    (row["operation_id"],),
                )

    def drain(self, owner, timeout=STOP_DRAIN_SECONDS):
        return wait_for_file_quiescence(
            self.database, owner, timeout, retry_cleanup=lambda: self._retry_cleanup(owner)
        )

    def _retry_cleanup(self, owner=None):
        with self._condition:
            operations = tuple(
                operation
                for operation in self._operations.values()
                if owner is None or operation.owner == owner
            )
        for operation in operations:
            # The operation itself admits cleanup only when closing with no live references.
            with contextlib.suppress(Exception):
                operation._cleanup_if_ready()

    def shutdown(self):
        with self._condition:
            self._closed = True
            for operation in self._operations.values():
                operation.cancel.set()
            self._close_directory_if_idle()
        self._retry_cleanup()

    def _close_directory_if_idle(self):
        if self._closed and not self._operations and self._directory_fd is not None:
            os.close(self._directory_fd)
            self._directory_fd = None
