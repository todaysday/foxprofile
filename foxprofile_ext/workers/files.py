"""Worker-local Files handles, outbound HTTP, and exact-run quiescence."""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import json
import math
import os
import re
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import quote
from uuid import uuid4

from ..dto import BrowserRunRefDTO
from ..files.contracts import (
    CHUNK_BYTES,
    CONNECT_TIMEOUT_SECONDS,
    IDLE_TIMEOUT_SECONDS,
    MAX_DOWNLOAD_BYTES,
    MAX_METADATA_BYTES,
    MAX_TRANSFERS,
    MAX_UPLOAD_BYTES,
    STOP_DRAIN_SECONDS,
    TOTAL_TIMEOUT_SECONDS,
    FilesError,
    FilesOwner,
)
from ..files.storage import Downloads, validate_name
from ..files.transfers import pending_stage_bytes, storage_error
from ..storage.capacity import RunStatus
from .agent import _file_io, secure_worker_directory

_ID = re.compile(r"^[a-f0-9]{32}$")
_DIGEST = re.compile(r"^[a-f0-9]{64}$")


@dataclass
class _Operation:
    transfer_id: str
    owner: FilesOwner
    actor_id: str
    action: str
    name: str | None
    size_bytes: int | None
    digest: str | None
    entry_version: str | None
    deadline: float
    loop: object = field(repr=False)
    task: object = field(default=None, repr=False)
    cleanup_task: object = field(default=None, repr=False)
    guard: object = field(default=None, repr=False)
    stream: object = field(default=None, repr=False)
    directory: object = field(default=None, repr=False)
    stage_directory_fd: int | None = field(default=None, repr=False)
    cancel: threading.Event = field(default_factory=threading.Event, repr=False)
    done: asyncio.Event = field(default_factory=asyncio.Event, repr=False)
    timed_out: bool = False
    streaming: bool = False
    last_progress: float = field(default_factory=time.monotonic)


class WorkerFiles:
    """Every open handle survives in this registry until its owner confirms close."""

    def __init__(self, agent):
        self.agent = agent
        self._lock = threading.RLock()
        self._operations: dict[str, _Operation] = {}
        self._closed_runs: set[tuple[str, str]] = set()

    @staticmethod
    def _ref(operation):
        return BrowserRunRefDTO(operation.owner.profile_id, operation.owner.run_id)

    def _owner(self, ref, payload, generation):
        owner = FilesOwner(
            ref.profile_id, ref.run_id, self.agent.worker_id, self.agent.boot_id, generation
        )
        actor = payload.get("actor_id")
        if (
            payload.get("run_scope") != owner.run_scope
            or not isinstance(actor, str)
            or not 1 <= len(actor) <= 128
            or any(ord(char) < 32 for char in actor)
        ):
            raise FilesError(409, "stale_run")
        return owner, actor

    @staticmethod
    def _check_cancelled(operation):
        if operation.timed_out or time.monotonic() >= operation.deadline:
            raise FilesError(504, "transfer_timeout")
        if operation.cancel.is_set():
            raise FilesError(409, "stale_run")

    def _check(self, operation):
        self._check_cancelled(operation)
        owner = operation.owner
        ref = self._ref(operation)
        context = self.agent.database.run_context(owner.run_id)
        if (
            self.agent.connection_generation != owner.connection_generation
            or context is None
            or any(
                context.get(key) != getattr(owner, key)
                for key in ("profile_id", "worker_id", "worker_boot_id", "connection_generation")
            )
            or self.agent.database.run_status(ref) is not RunStatus.RUNNING
        ):
            raise FilesError(409, "stale_run")
        with self._lock:
            if (owner.profile_id, owner.run_id) in self._closed_runs:
                raise FilesError(409, "stale_run")
        expected = self.agent.runtime.profile_directory(owner.run_id)
        if Path(str(context.get("data_dir", ""))) != expected:
            raise FilesError(409, "stale_run")

    def _begin(self, ref, payload, generation, action):
        owner, actor = self._owner(ref, payload, generation)
        name = None if action == "list" else validate_name(payload.get("name"))
        transfer_id = (
            payload.get("transfer_id") if action in {"upload", "download"} else uuid4().hex
        )
        remaining = payload.get("remaining_seconds", 30.0)
        size = payload.get("size_bytes")
        digest = payload.get("digest")
        if (
            not isinstance(transfer_id, str)
            or not _ID.fullmatch(transfer_id)
            or type(remaining) not in (int, float)
            or not math.isfinite(remaining)
            or not 0 < remaining <= TOTAL_TIMEOUT_SECONDS
        ):
            raise FilesError(422, "invalid_transfer")
        if action in {"upload", "download"}:
            cap = MAX_UPLOAD_BYTES if action == "upload" else MAX_DOWNLOAD_BYTES
            if type(size) is not int or not 0 <= size <= cap:
                raise FilesError(
                    413, "upload_too_large" if action == "upload" else "download_too_large"
                )
            if action == "upload" and (
                not isinstance(digest, str) or not _DIGEST.fullmatch(digest)
            ):
                raise FilesError(422, "invalid_transfer")
        operation = _Operation(
            transfer_id,
            owner,
            actor,
            action,
            name,
            size,
            digest,
            payload.get("entry_version"),
            time.monotonic() + remaining,
            asyncio.get_running_loop(),
            asyncio.current_task(),
        )
        self._check(operation)
        with self._lock:
            if (owner.profile_id, owner.run_id) in self._closed_runs:
                raise FilesError(409, "stale_run")
            if transfer_id in self._operations:
                raise FilesError(409, "invalid_transfer")
            active = tuple(self._operations.values())
            if (
                action in {"upload", "download"}
                and sum(item.action in {"upload", "download"} for item in active) >= MAX_TRANSFERS
            ):
                raise FilesError(429, "transfer_limit")
            if action == "upload" and any(
                item.action == "upload" and item.owner.profile_id == owner.profile_id
                for item in active
            ):
                raise FilesError(429, "transfer_limit")
            self._operations[transfer_id] = operation
        operation.guard = asyncio.create_task(self._watch(operation))
        return operation

    async def _watch(self, operation):
        while not operation.done.is_set():
            deadline = operation.deadline
            if operation.streaming:
                deadline = min(deadline, operation.last_progress + IDLE_TIMEOUT_SECONDS)
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                operation.timed_out = True
                self._cancel(operation)
                return
            await asyncio.sleep(min(remaining, IDLE_TIMEOUT_SECONDS))

    def _cancel(self, operation):
        operation.cancel.set()

        def cancel_owned_task():
            if operation.cleanup_task is not None and not operation.cleanup_task.done():
                return
            task = operation.task
            if task is not None and not task.done():
                task.cancel()
            elif not operation.done.is_set():
                operation.cleanup_task = asyncio.create_task(self._close_cancelled(operation))

        if not operation.loop.is_closed():
            operation.loop.call_soon_threadsafe(cancel_owned_task)

    async def _close_cancelled(self, operation):
        # A failed close stays owned; a later cancel/drain can retry this completed task.
        with contextlib.suppress(Exception):
            await _file_io(self._close, operation)

    def cancel_run(self, ref):
        with self._lock:
            self._closed_runs.add((ref.profile_id, ref.run_id))
            operations = tuple(
                op
                for op in self._operations.values()
                if (op.owner.profile_id, op.owner.run_id) == (ref.profile_id, ref.run_id)
            )
        for operation in operations:
            self._cancel(operation)

    def cancel_all(self):
        with self._lock:
            refs = tuple(self._ref(operation) for operation in self._operations.values())
        for ref in refs:
            self.cancel_run(ref)

    def quiescent(self, ref):
        with self._lock:
            return not any(
                (op.owner.profile_id, op.owner.run_id) == (ref.profile_id, ref.run_id)
                for op in self._operations.values()
            )

    def forget(self, ref):
        with self._lock:
            if self.quiescent(ref):
                self._closed_runs.discard((ref.profile_id, ref.run_id))

    async def drain(self, ref, timeout=STOP_DRAIN_SECONDS):
        self.cancel_run(ref)
        with self._lock:
            operations = tuple(
                op
                for op in self._operations.values()
                if (op.owner.profile_id, op.owner.run_id) == (ref.profile_id, ref.run_id)
            )
        try:
            await asyncio.wait_for(asyncio.gather(*(op.done.wait() for op in operations)), timeout)
        except asyncio.TimeoutError:
            return False
        return self.quiescent(ref)

    def _close(self, operation):
        if operation.stream is not None:
            operation.stream.close()
            if not operation.stream.closed:
                raise FilesError(409, "file_unavailable")
            operation.stream = None
        if operation.directory is not None:
            operation.directory.close()
            operation.directory = None
        if operation.stage_directory_fd is not None:
            os.close(operation.stage_directory_fd)
            operation.stage_directory_fd = None
        with self._lock:
            self._operations.pop(operation.transfer_id, None)

        def finished():
            operation.done.set()
            if operation.guard is not None:
                operation.guard.cancel()

        operation.loop.call_soon_threadsafe(finished)

    async def command(self, action, ref, payload, generation):
        if action == "files_cancel":
            owner, actor = self._owner(ref, payload, generation)
            with self._lock:
                operation = self._operations.get(payload.get("transfer_id"))
            if operation is not None:
                if operation.owner != owner or operation.actor_id != actor:
                    raise FilesError(409, "stale_run")
                self._cancel(operation)
                with contextlib.suppress(asyncio.TimeoutError):
                    await asyncio.wait_for(operation.done.wait(), STOP_DRAIN_SECONDS)
            return {
                "run_scope": owner.run_scope,
                "quiescent": operation is None or operation.done.is_set(),
            }
        if action == "files_commit":
            return await self._commit(ref, payload, generation)
        operation = self._begin(ref, payload, generation, action.removeprefix("files_"))
        prepared = False
        try:
            if action == "files_upload":
                await self._upload(operation, payload)
                self._check(operation)
                operation.streaming = False
                operation.task = None
                prepared = True
                return {"run_scope": operation.owner.run_scope, "prepared": True}
            if action == "files_download":
                result = await self._download(operation, payload)
            else:
                result = await _file_io(self._metadata, operation)
            self._check(operation)
            return {"run_scope": operation.owner.run_scope, **result}
        except asyncio.CancelledError:
            if operation.timed_out:
                raise FilesError(504, "transfer_timeout") from None
            if operation.cancel.is_set():
                raise FilesError(409, "stale_run") from None
            raise
        except OSError as error:
            raise storage_error(error) from None
        finally:
            if not prepared:
                await _file_io(self._close, operation)

    def _downloads(self, operation):
        self._check(operation)
        operation.directory = Downloads(
            self.agent.runtime.profile_directory(operation.owner.run_id),
            operation.owner.run_scope,
            check=lambda: self._check_cancelled(operation),
        )
        operation.directory.__enter__()
        return operation.directory

    def _metadata(self, operation):
        downloads = self._downloads(operation)
        if operation.action == "list":
            result = {"items": downloads.list_items()}
            if (
                len(json.dumps(result, ensure_ascii=False, separators=(",", ":")).encode())
                > MAX_METADATA_BYTES - 4096
            ):
                raise FilesError(413, "folder_too_large")
            return result
        if operation.action == "metadata":
            return {"item": downloads.metadata(operation.name)}
        if operation.action == "delete":
            downloads.delete(
                operation.name, operation.entry_version, authorize=lambda: self._check(operation)
            )
            return {"deleted": True}
        raise FilesError(422, "invalid_transfer")

    def _stage(self, operation):
        self._check(operation)
        directory = secure_worker_directory(self.agent.state_dir / "files")
        with self._lock:
            pending = sum(
                pending_stage_bytes(op.size_bytes, op.stream)
                for op in self._operations.values()
                if op.action == "upload"
            )
        directory_fd = os.open(
            directory, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC
        )
        operation.stage_directory_fd = directory_fd
        try:
            info = os.fstatvfs(directory_fd)
            if info.f_bavail * info.f_frsize < pending:
                raise FilesError(507, "insufficient_storage")
            # O_EXCL would prevent the eventual no-copy link from this unnamed
            # inode. The registry closes the FD after publish or cancellation.
            fd = os.open(".", os.O_TMPFILE | os.O_RDWR | os.O_CLOEXEC, 0o600, dir_fd=directory_fd)
            try:
                operation.stream = os.fdopen(fd, "w+b")
            except BaseException:
                os.close(fd)
                raise
        finally:
            os.close(directory_fd)
            operation.stage_directory_fd = None

    def _headers(self, operation):
        owner = operation.owner
        return {
            "X-Actor-ID": operation.actor_id,
            "X-Profile-ID": owner.profile_id,
            "X-Run-ID": owner.run_id,
            "X-Worker-ID": owner.worker_id,
            "X-Worker-Boot-ID": owner.worker_boot_id,
            "X-Connection-Generation": str(owner.connection_generation),
            "X-Foxprofile-Run-Scope": owner.run_scope,
            "X-File-Name": quote(operation.name, safe=""),
            "X-File-Size": str(operation.size_bytes),
            "X-File-Digest": operation.digest,
        }

    def _http(self, operation, payload):
        import aiohttp

        self._check(operation)
        token = payload.get("token")
        if not isinstance(token, str) or not 16 <= len(token) <= 512 or not token.isascii():
            raise FilesError(422, "invalid_transfer")
        url = self.agent._master_endpoint(payload.get("url"))
        headers = {"Authorization": "Bearer " + token, **self._headers(operation)}
        timeout = aiohttp.ClientTimeout(
            total=max(0.001, operation.deadline - time.monotonic()),
            connect=CONNECT_TIMEOUT_SECONDS,
            sock_read=IDLE_TIMEOUT_SECONDS,
        )
        operation.streaming = True
        operation.last_progress = time.monotonic()
        return url, headers, timeout

    @staticmethod
    async def _response(response):
        body = bytearray()
        while len(body) <= 4096:
            chunk = await response.content.read(4097 - len(body))
            if not chunk:
                break
            body.extend(chunk)
        if len(body) > 4096:
            raise FilesError(409, "file_unavailable")
        if response.status >= 400:
            try:
                code = json.loads(body).get("detail")
            except (ValueError, AttributeError):
                code = None
            if isinstance(code, str) and re.fullmatch(r"[a-z][a-z0-9_]{0,63}", code):
                raise FilesError(response.status, code)
            raise FilesError(409, "file_unavailable")
        if response.status != 200:
            raise FilesError(409, "file_unavailable")

    async def _upload(self, operation, payload):
        await _file_io(self._stage, operation)
        url, headers, timeout = self._http(operation, payload)
        count, digest = 0, hashlib.sha256()
        try:
            async with self.agent.session.get(
                url, headers=headers, timeout=timeout, allow_redirects=False
            ) as response:
                if response.status != 200:
                    await self._response(response)
                if response.headers.get("X-File-Digest") != operation.digest:
                    raise FilesError(412, "stale_entry")
                async for chunk in response.content.iter_chunked(CHUNK_BYTES):
                    await _file_io(self._check, operation)
                    count += len(chunk)
                    if count > min(operation.size_bytes, MAX_UPLOAD_BYTES):
                        raise FilesError(413, "upload_too_large")
                    digest.update(chunk)
                    await _file_io(operation.stream.write, chunk)
                    if chunk:
                        operation.last_progress = time.monotonic()
            if count != operation.size_bytes or digest.hexdigest() != operation.digest:
                raise FilesError(412, "stale_entry")
            await _file_io(operation.stream.flush)
            await _file_io(os.fsync, operation.stream.fileno())
            await _file_io(operation.stream.seek, 0)
        except asyncio.TimeoutError:
            raise FilesError(504, "transfer_timeout") from None

    async def _commit(self, ref, payload, generation):
        owner, actor = self._owner(ref, payload, generation)
        with self._lock:
            operation = self._operations.get(payload.get("transfer_id"))
            if (
                operation is None
                or operation.action != "upload"
                or operation.task is not None
                or operation.owner != owner
                or operation.actor_id != actor
                or operation.name != payload.get("name")
                or operation.size_bytes != payload.get("size_bytes")
                or operation.digest != payload.get("digest")
            ):
                raise FilesError(409, "stale_run")
            # Reject before taking ownership or entering another cleanup finally.
            self._check_cancelled(operation)
            if operation.cleanup_task is not None:
                raise FilesError(409, "stale_run")
            operation.task = asyncio.current_task()
        try:
            self._check(operation)

            def publish():
                downloads = self._downloads(operation)
                return downloads.publish(
                    operation.name, operation.stream, authorize=lambda: self._check(operation)
                )

            item = await _file_io(publish)
            return {"run_scope": owner.run_scope, "item": item}
        except asyncio.CancelledError:
            if operation.timed_out:
                raise FilesError(504, "transfer_timeout") from None
            if operation.cancel.is_set():
                raise FilesError(409, "stale_run") from None
            raise
        except OSError as error:
            raise storage_error(error) from None
        finally:
            await _file_io(self._close, operation)

    async def _download(self, operation, payload):
        try:

            def open_source():
                downloads = self._downloads(operation)
                operation.stream, item = downloads.open_download(
                    operation.name, operation.entry_version
                )
                if item["size_bytes"] != operation.size_bytes:
                    raise FilesError(412, "stale_entry")
                if item["size_bytes"] > MAX_DOWNLOAD_BYTES:
                    raise FilesError(413, "download_too_large")
                return item

            item = await _file_io(open_source)
            downloads = operation.directory

            def hash_source():
                count, digest = 0, hashlib.sha256()
                while True:
                    self._check(operation)
                    chunk = operation.stream.read(CHUNK_BYTES)
                    if not chunk:
                        break
                    count += len(chunk)
                    if count > operation.size_bytes:
                        raise FilesError(412, "stale_entry")
                    digest.update(chunk)
                if count != operation.size_bytes:
                    raise FilesError(412, "stale_entry")
                downloads.validate_download(
                    operation.name, operation.stream, operation.entry_version
                )
                operation.stream.seek(0)
                return digest.hexdigest()

            operation.digest = await _file_io(hash_source)
            url, headers, timeout = self._http(operation, payload)
            headers.update(
                {
                    "Content-Type": "application/octet-stream",
                    "Content-Length": str(operation.size_bytes),
                }
            )

            source_error = None

            async def chunks():
                nonlocal source_error
                try:
                    count = 0
                    while count < operation.size_bytes:
                        await _file_io(self._check, operation)
                        chunk = await _file_io(
                            operation.stream.read,
                            min(CHUNK_BYTES, operation.size_bytes - count),
                        )
                        if not chunk:
                            raise FilesError(412, "stale_entry")
                        count += len(chunk)
                        yield chunk
                        operation.last_progress = time.monotonic()
                except (FilesError, OSError) as error:
                    # aiohttp wraps body-writer failures as connection errors.
                    source_error = error
                    raise

            try:
                async with self.agent.session.post(
                    url, data=chunks(), headers=headers, timeout=timeout, allow_redirects=False
                ) as response:
                    await self._response(response)
            except Exception:
                if source_error is not None:
                    raise source_error from None
                raise
            await _file_io(
                downloads.validate_download,
                operation.name,
                operation.stream,
                operation.entry_version,
            )
            self._check(operation)
            return {"item": item, "digest": operation.digest}
        except asyncio.TimeoutError:
            raise FilesError(504, "transfer_timeout") from None
