"""Private Master endpoints for one Worker-initiated HTTPS file stream."""

from __future__ import annotations

import asyncio
import hashlib
import os
import time

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import StreamingResponse

from src.api.dependencies import domain_http_error

from ..errors import DomainError
from ..workers.agent import _file_io
from ..workers.http import _credential
from .contracts import CHUNK_BYTES, IDLE_TIMEOUT_SECONDS, FilesError
from .transfers import storage_error

router = APIRouter(prefix="/workers/files", tags=["worker profile files"])


def _http_error(error):
    if isinstance(error, FilesError):
        return HTTPException(error.status, detail=error.code)
    if isinstance(error, DomainError):
        return domain_http_error(error)
    if isinstance(error, OSError):
        failure = storage_error(error)
        return HTTPException(failure.status, detail=failure.code)
    return HTTPException(409, detail="file_unavailable")


def _claim(request, transfer_id, action):
    token = _credential(request)
    remote = request.app.state.container.files.remote
    if remote is None:
        raise FilesError(403, "invalid_file_capability")
    capability = remote.claim(token, transfer_id, action, request.headers)
    return remote, capability


def _remaining(capability):
    remaining = capability.operation.deadline - time.monotonic()
    if remaining <= 0:
        raise FilesError(504, "transfer_timeout")
    if capability.operation.cancel.is_set():
        raise FilesError(409, "stale_run")
    return min(IDLE_TIMEOUT_SECONDS, remaining)


class _WorkerFileResponse(StreamingResponse):
    def __init__(self, remote, capability):
        self.remote = remote
        self.capability = capability
        self.complete = False
        super().__init__(
            self._chunks(),
            media_type="application/octet-stream",
            headers={
                "Cache-Control": "no-store",
                "Content-Length": str(capability.size_bytes),
                "X-File-Digest": capability.digest,
            },
        )

    async def _chunks(self):
        capability = self.capability
        stage = capability.operation.stage
        await _file_io(stage.seek, 0)
        count = 0
        while count < capability.size_bytes:
            await _file_io(self.remote.check, capability)
            chunk = await _file_io(stage.read, min(CHUNK_BYTES, capability.size_bytes - count))
            if not chunk:
                raise FilesError(409, "file_unavailable")
            count += len(chunk)
            yield chunk
        await _file_io(self.remote.check, capability)

    async def stream_response(self, send):
        async def bounded_send(message):
            try:
                timeout = _remaining(self.capability)
                await asyncio.wait_for(send(message), timeout)
            except asyncio.TimeoutError:
                self.capability.operation.cancel.set()
                raise FilesError(504, "transfer_timeout") from None

        await super().stream_response(bounded_send)
        self.complete = True

    async def __call__(self, scope, receive, send):
        error = None
        try:
            await super().__call__(scope, receive, send)
            if not self.complete:
                error = FilesError(409, "stale_run")
        except BaseException as failure:
            error = failure
            raise
        finally:
            if error is not None:
                self.capability.operation.cancel.set()
            await _file_io(self.remote.finish, self.capability, error=error)


@router.get("/{transfer_id}")
async def pull_upload(transfer_id: str, request: Request):
    acquired = []

    def claim():
        result = _claim(request, transfer_id, "upload")
        acquired.append(result)
        return result

    try:
        remote, capability = await _file_io(claim)
        return _WorkerFileResponse(remote, capability)
    except BaseException as error:
        if acquired:
            remote, capability = acquired[0]
            await _file_io(remote.finish, capability, error=error)
        if isinstance(error, (FilesError, DomainError, OSError)):
            raise _http_error(error) from None
        raise


@router.post("/{transfer_id}")
async def push_download(transfer_id: str, request: Request):
    capability = None
    error = None
    acquired = []

    def claim():
        result = _claim(request, transfer_id, "download")
        acquired.append(result)
        return result

    try:
        remote, capability = await _file_io(claim)
        if request.headers.get("content-type", "").split(";", 1)[
            0
        ] != "application/octet-stream" or request.headers.get("content-length") != str(
            capability.size_bytes
        ):
            raise FilesError(422, "invalid_transfer")
        stage = capability.operation.stage
        await _file_io(stage.seek, 0)
        await _file_io(stage.truncate, 0)
        digest = hashlib.sha256()
        count = 0
        body = request.stream().__aiter__()
        while True:
            await _file_io(remote.check, capability)
            try:
                timeout = _remaining(capability)
                chunk = await asyncio.wait_for(body.__anext__(), timeout)
            except StopAsyncIteration:
                break
            if not chunk:
                continue
            count += len(chunk)
            if count > capability.size_bytes:
                raise FilesError(413, "download_too_large")
            digest.update(chunk)
            await _file_io(stage.write, chunk)
        if count != capability.size_bytes or digest.hexdigest() != capability.digest:
            raise FilesError(412, "stale_entry")
        await _file_io(stage.flush)
        await _file_io(os.fsync, stage.fileno())
        await _file_io(remote.check, capability)
        await _file_io(stage.seek, 0)
        return {"size_bytes": count, "digest": digest.hexdigest()}
    except asyncio.TimeoutError:
        error = FilesError(504, "transfer_timeout")
        raise _http_error(error) from None
    except (FilesError, DomainError, OSError) as failure:
        error = failure
        raise _http_error(error) from None
    except BaseException as failure:
        error = failure
        raise
    finally:
        if acquired:
            remote, capability = acquired[0]
            if error is not None:
                capability.operation.cancel.set()
            await _file_io(remote.finish, capability, error=error)
