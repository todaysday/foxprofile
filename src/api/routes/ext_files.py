"""Raw personal file exchange; HTTP responses retain their original open FD."""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import threading
import time
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import JSONResponse, Response

from foxprofile_ext.errors import DomainError
from foxprofile_ext.files.contracts import (
    CHUNK_BYTES,
    IDLE_TIMEOUT_SECONDS,
    MAX_UPLOAD_BYTES,
    FilesError,
)
from foxprofile_ext.files.transfers import storage_error
from foxprofile_ext.policy import require_personal
from foxprofile_ext.workers.agent import _file_io as _owned_file_io

from ..dependencies import domain_http_error, get_request_principal, require_cookie_csrf

router = APIRouter(prefix="/ext/profiles", tags=["profile files"])


def file_http_error(error):
    if isinstance(error, DomainError):
        return domain_http_error(error)
    return HTTPException(error.status, detail={"code": error.code, "message": error.code})


def personal_files(request, principal):
    require_personal(request.app.state.container.protected_application.current_principal(principal))
    return request.app.state.container.files


async def _file_io(function, *args, cancel=None, **kwargs):
    return await _owned_file_io(
        function,
        *args,
        on_cancel=cancel.set if cancel is not None else None,
        **kwargs,
    )


async def _watch_disconnect(receive, cancel):
    while True:
        if (await receive())["type"] == "http.disconnect":
            cancel.set()
            return


async def guarded(make_awaitable, operation, *, idle_deadline=None):
    """Cancel stalled body/send waits promptly on Stop without abandoning owned I/O."""
    if idle_deadline is None:
        idle_deadline = time.monotonic() + IDLE_TIMEOUT_SECONDS
    await _file_io(operation.check, cancel=operation.cancel)
    if min(idle_deadline, operation.deadline) <= time.monotonic():
        operation.cancel.set()
        raise FilesError(504, "transfer_timeout")
    task = asyncio.ensure_future(make_awaitable())
    try:
        while True:
            remaining = min(idle_deadline, operation.deadline) - time.monotonic()
            if remaining <= 0:
                operation.cancel.set()
                raise FilesError(504, "transfer_timeout")
            done, _ = await asyncio.wait({task}, timeout=min(0.25, remaining))
            if done:
                return task.result()
            await _file_io(operation.check, cancel=operation.cancel)
    except asyncio.CancelledError:
        operation.cancel.set()
        raise
    finally:
        if not task.done():
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await task


@router.get("/{profile_id}/files")
def list_files(
    profile_id: str,
    request: Request,
    run_scope: str | None = None,
    principal=Depends(get_request_principal),
):
    try:
        result = personal_files(request, principal).list(principal, profile_id, run_scope)
        return JSONResponse(result, headers={"Cache-Control": "no-store"})
    except (DomainError, FilesError) as error:
        raise file_http_error(error) from error
    except OSError as error:
        raise file_http_error(storage_error(error)) from error


@router.post(
    "/{profile_id}/files/{name:path}", status_code=201, dependencies=[Depends(require_cookie_csrf)]
)
async def upload_file(
    profile_id: str, name: str, request: Request, principal=Depends(get_request_principal)
):
    cancel = threading.Event()
    watcher = None
    acquired = []
    try:
        files = personal_files(request, principal)
        if (
            request.headers.get("content-type", "").split(";", 1)[0].strip()
            != "application/octet-stream"
        ):
            raise FilesError(415, "binary_body_required")
        raw_length = request.headers.get("content-length", "")
        expected = int(raw_length) if raw_length.isascii() and raw_length.isdigit() else None

        def begin():
            value = files.begin_upload(
                principal,
                profile_id,
                name,
                request.headers.get("X-Foxprofile-Run-Scope"),
                expected,
                cancel=cancel,
            )
            acquired.append(value)
            return value

        target, operation = await _file_io(begin, cancel=cancel)
        digest = hashlib.sha256()
        count = 0
        iterator = request.stream().__aiter__()
        idle_deadline = time.monotonic() + IDLE_TIMEOUT_SECONDS
        while True:
            try:
                chunk = await guarded(iterator.__anext__, operation, idle_deadline=idle_deadline)
            except StopAsyncIteration:
                break
            if not chunk:
                continue
            count += len(chunk)
            if count > MAX_UPLOAD_BYTES:
                raise FilesError(413, "upload_too_large")
            if expected is not None and count > expected:
                raise FilesError(400, "length_mismatch")
            await _file_io(operation.check, cancel=cancel)
            await _file_io(operation.stage.write, chunk, cancel=cancel)
            digest.update(chunk)
            idle_deadline = time.monotonic() + IDLE_TIMEOUT_SECONDS
        operation.digest = digest.hexdigest()
        watcher = asyncio.create_task(_watch_disconnect(request.receive, cancel))
        result = await _file_io(files.commit_upload, target, name, operation, cancel=cancel)
        return JSONResponse(result, status_code=201, headers={"Cache-Control": "no-store"})
    except (DomainError, FilesError) as error:
        raise file_http_error(error) from error
    except OSError as error:
        raise file_http_error(storage_error(error)) from error
    finally:
        cancel.set()
        if watcher is not None:
            watcher.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await watcher
        if acquired:
            operation = acquired[0][1]
            try:
                await _file_io(operation.close)
            except (DomainError, FilesError) as error:
                raise file_http_error(error) from error
            except OSError as error:
                raise file_http_error(storage_error(error)) from error


class _FileResponse(Response):
    media_type = "application/octet-stream"

    def __init__(self, operation, source, metadata, check):
        super().__init__()
        self.operation, self.source, self.metadata, self.check = operation, source, metadata, check

    async def __call__(self, scope, receive, send):
        operation = self.operation
        started = False
        disconnected = False

        async def watch_disconnect():
            nonlocal disconnected
            while True:
                if (await receive())["type"] == "http.disconnect":
                    disconnected = True
                    operation.cancel.set()
                    return

        watcher = asyncio.create_task(watch_disconnect())
        try:
            headers = [
                (b"content-type", b"application/octet-stream"),
                (b"cache-control", b"no-store"),
                (b"x-content-type-options", b"nosniff"),
                (b"content-length", str(self.metadata["size_bytes"]).encode("ascii")),
                (
                    b"content-disposition",
                    (
                        "attachment; filename=\"download\"; filename*=UTF-8''"
                        + quote(self.metadata["name"], safe="")
                    ).encode("ascii"),
                ),
            ]

            async def start_response():
                nonlocal started
                started = True
                await send({"type": "http.response.start", "status": 200, "headers": headers})

            count = 0
            while True:
                await _file_io(self.check, cancel=operation.cancel)
                chunk = await _file_io(self.source.read, CHUNK_BYTES, cancel=operation.cancel)
                count += len(chunk)
                if count > self.metadata["size_bytes"]:
                    raise FilesError(412, "file_changed")
                await _file_io(self.check, cancel=operation.cancel)
                final = count == self.metadata["size_bytes"]
                if final:
                    if await _file_io(self.source.read, 1, cancel=operation.cancel):
                        raise FilesError(412, "file_changed")
                    await _file_io(self.check, cancel=operation.cancel)
                elif not chunk:
                    raise FilesError(412, "file_changed")
                if not started:
                    await guarded(start_response, operation)
                await guarded(
                    lambda chunk=chunk, final=final: send(
                        {"type": "http.response.body", "body": chunk, "more_body": not final}
                    ),
                    operation,
                )
                if final:
                    break
        except (DomainError, FilesError, OSError) as error:
            if not started and not disconnected:
                mapped = file_http_error(
                    storage_error(error) if isinstance(error, OSError) else error
                )
                await JSONResponse({"detail": mapped.detail}, status_code=mapped.status_code)(
                    scope, receive, send
                )
            elif not disconnected:
                # No terminal success body: the connection must report an interrupted file.
                raise
        finally:
            operation.cancel.set()
            watcher.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await watcher
            await _file_io(operation.close)


@router.get("/{profile_id}/files/{name:path}")
async def download_file(
    profile_id: str,
    name: str,
    request: Request,
    run_scope: str | None = None,
    entry_version: str | None = None,
    principal=Depends(get_request_principal),
):
    acquired = []
    cancel = threading.Event()
    watcher = asyncio.create_task(_watch_disconnect(request.receive, cancel))
    try:
        files = personal_files(request, principal)

        def prepare():
            value = files.download(
                principal, profile_id, name, run_scope, entry_version, cancel=cancel
            )
            acquired.append(value)
            return value

        return _FileResponse(*await _file_io(prepare, cancel=cancel))
    except BaseException as error:
        if acquired:
            operation = acquired[0][0]
            operation.cancel.set()
            try:
                await _file_io(operation.close)
            except (DomainError, FilesError) as cleanup_error:
                raise file_http_error(cleanup_error) from cleanup_error
            except OSError as cleanup_error:
                raise file_http_error(storage_error(cleanup_error)) from cleanup_error
        if isinstance(error, (DomainError, FilesError)):
            raise file_http_error(error) from error
        if isinstance(error, OSError):
            raise file_http_error(storage_error(error)) from error
        raise
    finally:
        watcher.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await watcher


@router.delete(
    "/{profile_id}/files/{name:path}", status_code=204, dependencies=[Depends(require_cookie_csrf)]
)
def delete_file(
    profile_id: str, name: str, request: Request, principal=Depends(get_request_principal)
):
    try:
        personal_files(request, principal).delete(
            principal,
            profile_id,
            name,
            request.headers.get("X-Foxprofile-Run-Scope"),
            request.headers.get("If-Match"),
        )
        return Response(status_code=204, headers={"Cache-Control": "no-store"})
    except (DomainError, FilesError) as error:
        raise file_http_error(error) from error
    except OSError as error:
        raise file_http_error(storage_error(error)) from error
