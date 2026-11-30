"""Files wire-error regressions with fragmented streams and bounded HTTP fixtures."""

import asyncio
import hashlib
import io
import json
import sys
import threading
import time
from types import SimpleNamespace
from uuid import uuid4

import aiohttp
import anyio
import pytest
from aiohttp import web
from aiohttp.base_protocol import BaseProtocol
from fastapi import HTTPException

from foxprofile_ext.dto import BrowserRunRefDTO
from foxprofile_ext.files import worker_http
from foxprofile_ext.files.contracts import FilesError, FilesOwner
from foxprofile_ext.files.storage import Downloads
from foxprofile_ext.workers import files as worker_files
from tests.test_ext_files_worker import _agent, _payload


def _response_reader(loop):
    protocol = BaseProtocol(loop)
    protocol.connection_made(asyncio.Transport())
    return aiohttp.StreamReader(protocol, 65536, loop=loop)


@pytest.mark.parametrize(
    "status,code",
    [(403, "invalid_file_capability"), (504, "transfer_timeout"), (507, "insufficient_storage")],
)
@pytest.mark.parametrize("fragmented", [False, True])
def test_worker_error_response_preserves_fragmented_status_and_code(status, code, fragmented):
    async def run():
        loop = asyncio.get_running_loop()
        reader = _response_reader(loop)
        body = json.dumps({"detail": code}).encode()
        if fragmented:
            reader.feed_data(body[:10])

            def finish():
                reader.feed_data(body[10:])
                reader.feed_eof()

            loop.call_soon(finish)
        else:
            reader.feed_data(body)
            reader.feed_eof()
        with pytest.raises(FilesError) as caught:
            await worker_files.WorkerFiles._response(SimpleNamespace(status=status, content=reader))
        assert (caught.value.status, caught.value.code) == (status, code)
        await asyncio.sleep(0)

    anyio.run(run)


@pytest.mark.parametrize("status", [200, 403])
def test_worker_response_limit_applies_across_fragments(status):
    async def run():
        loop = asyncio.get_running_loop()
        reader = _response_reader(loop)
        body = b'{"detail":"invalid_file_capability"}' + b" " * 4097
        reader.feed_data(body[:10])

        def finish():
            reader.feed_data(body[10:])
            reader.feed_eof()

        loop.call_soon(finish)
        with pytest.raises(FilesError, match="file_unavailable"):
            await worker_files.WorkerFiles._response(SimpleNamespace(status=status, content=reader))
        await asyncio.sleep(0)

    anyio.run(run)


def test_asyncio_timeout_handlers_support_a_distinct_timeout_class(monkeypatch):
    class AsyncTimeout(Exception):
        pass

    class AsyncioModel:
        TimeoutError = AsyncTimeout

        def __getattr__(self, name):
            return getattr(asyncio, name)

        async def wait_for(self, awaitable, _timeout):
            try:
                return await asyncio.wait_for(awaitable, 0.001)
            except asyncio.TimeoutError:
                raise AsyncTimeout from None

    async def run():
        model = AsyncioModel()
        monkeypatch.setattr(worker_files, "asyncio", model)
        monkeypatch.setattr(worker_http, "asyncio", model)
        owner = FilesOwner("profile", "run", "worker", "boot", 7)
        ref = BrowserRunRefDTO(owner.profile_id, owner.run_id)
        files = worker_files.WorkerFiles(SimpleNamespace(worker_id="worker", boot_id="boot"))
        operation = SimpleNamespace(
            owner=owner, actor_id="actor", done=asyncio.Event(), cancel=threading.Event()
        )
        files._operations["transfer"] = operation
        monkeypatch.setattr(files, "_cancel", lambda op: op.cancel.set())
        try:
            assert not await files.drain(ref, timeout=0.001)
            result = await files.command(
                "files_cancel",
                ref,
                {"run_scope": owner.run_scope, "actor_id": "actor", "transfer_id": "transfer"},
                7,
            )
            assert not result["quiescent"]
        finally:
            operation.done.set()
            files._operations.clear()

        with io.BytesIO() as stage:
            capability = SimpleNamespace(
                size_bytes=1,
                digest=hashlib.sha256(b"x").hexdigest(),
                operation=SimpleNamespace(
                    stage=stage, deadline=time.monotonic() + 5, cancel=threading.Event()
                ),
            )
            finished = []
            remote = SimpleNamespace(
                check=lambda _: None, finish=lambda cap, **kw: finished.append(kw["error"])
            )

            async def stalled_body():
                await asyncio.Event().wait()
                yield b"x"

            body = stalled_body()
            request = SimpleNamespace(
                headers={"content-type": "application/octet-stream", "content-length": "1"},
                stream=lambda: body,
            )
            monkeypatch.setattr(worker_http, "_claim", lambda *_: (remote, capability))
            try:
                with pytest.raises(HTTPException) as caught:
                    await worker_http.push_download("transfer", request)
                assert caught.value.status_code == 504
                assert capability.operation.cancel.is_set()
                assert len(finished) == 1 and finished[0].code == "transfer_timeout"
            finally:
                await body.aclose()

    anyio.run(run)


@pytest.mark.skipif(sys.platform != "linux", reason="Protected Files source uses Linux FDs")
def test_aiohttp_body_writer_failure_preserves_worker_stale_entry_reply(tmp_path, monkeypatch):
    fixture = _agent(tmp_path)
    source = fixture.root / "Downloads" / "changing.bin"
    source.parent.mkdir()
    original = b"x" * (128 * 1024)
    source.write_bytes(original)
    with Downloads(fixture.root, fixture.owner.run_scope) as downloads:
        metadata = downloads.metadata(source.name)

    async def run():
        async def consume(request):
            try:
                await asyncio.wait_for(request.read(), 0.5)
            except (ConnectionError, asyncio.TimeoutError):
                return web.json_response({"detail": "file_unavailable"}, status=409)
            return web.json_response({})

        app = web.Application()
        app.router.add_post("/bytes", consume)
        runner = web.AppRunner(app, shutdown_timeout=0.2)
        await runner.setup()
        try:
            site = web.TCPSite(runner, "127.0.0.1", 0)
            await site.start()
            port = site._server.sockets[0].getsockname()[1]
            # Only this synthetic endpoint uses loopback HTTP; production URL policy is unchanged.
            monkeypatch.setattr(fixture.agent, "_master_endpoint", lambda url: url)
            sent = []

            async def capture(_socket, response):
                sent.append(response)

            monkeypatch.setattr(fixture.agent, "_send_json", capture)
            async with aiohttp.ClientSession() as session:

                class TruncateBeforePost:
                    def post(self, *args, **kwargs):
                        assert (
                            kwargs["headers"]["X-File-Digest"]
                            == hashlib.sha256(original).hexdigest()
                        )
                        source.write_bytes(b"z")
                        return session.post(*args, **kwargs)

                fixture.agent.session = TruncateBeforePost()
                message = {
                    "command_id": uuid4().hex,
                    "profile_id": fixture.owner.profile_id,
                    "run_id": fixture.owner.run_id,
                    "operation": "files_download",
                    "payload": _payload(
                        fixture,
                        transfer_id=uuid4().hex,
                        size_bytes=len(original),
                        name=source.name,
                        entry_version=metadata["entry_version"],
                        url=f"http://127.0.0.1:{port}/bytes",
                        token="synthetic-transfer-token",
                    ),
                }
                await fixture.agent._dispatch_and_reply(None, 7, message, "synthetic")
            assert sent[0]["ok"] is False
            assert sent[0]["error_code"] == "stale_entry"
            assert sent[0]["error_status"] == 412
            assert fixture.agent.files.quiescent(fixture.ref)
        finally:
            await runner.cleanup()

    anyio.run(run)
