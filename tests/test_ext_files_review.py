"""Review regressions for transport progress, cancellation and HTTP completion."""

from __future__ import annotations

import asyncio
import concurrent.futures
import contextlib
import hashlib
import os
import sys
import threading
from dataclasses import asdict
from types import SimpleNamespace
from uuid import uuid4

import anyio
import h11
import pytest

from foxprofile_ext.dto import BrowserRunRefDTO
from foxprofile_ext.files.contracts import CHUNK_BYTES, FilesError, FilesOwner
from foxprofile_ext.files.storage import Downloads
from foxprofile_ext.files.worker_http import _WorkerFileResponse
from foxprofile_ext.workers import agent as worker_agent
from src.api.routes import ext_files
from tests.test_ext_files_worker import _agent, _Operation, _payload

pytestmark = pytest.mark.skipif(
    not sys.platform.startswith("linux"), reason="protected Files uses Linux FDs"
)


@pytest.mark.parametrize("materialized", [False, True])
def test_worker_disk_preflight_excludes_already_allocated_stage_bytes(
    tmp_path, monkeypatch, materialized
):
    fixture = _agent(tmp_path)
    files = fixture.agent.files
    contexts, paths = {}, {}
    fixture.agent.database.run_context = lambda run_id: contexts[run_id]
    fixture.agent.runtime.profile_directory = lambda run_id: paths[run_id]
    size = 1024 * 1024

    async def run():
        operations = []
        try:
            for index in range(2):
                owner = FilesOwner(f"profile-{index}", f"run-{index}", "worker-a", "boot-a", 7)
                paths[owner.run_id] = fixture.agent.state_dir / "profiles" / owner.run_id
                contexts[owner.run_id] = {**asdict(owner), "data_dir": str(paths[owner.run_id])}
                operation = files._begin(
                    BrowserRunRefDTO(owner.profile_id, owner.run_id),
                    {
                        "actor_id": "actor-a",
                        "run_scope": owner.run_scope,
                        "name": "data.bin",
                        "transfer_id": uuid4().hex,
                        "size_bytes": size,
                        "digest": "a" * 64,
                    },
                    7,
                    "upload",
                )
                operations.append(operation)
                if index == 0:
                    files._stage(operation)
                    if materialized:
                        operation.stream.write(b"x" * size)
                        operation.stream.flush()
                    monkeypatch.setattr(
                        os,
                        "fstatvfs",
                        lambda _: SimpleNamespace(f_bavail=3 * size // 2, f_frsize=1),
                    )
                elif materialized:
                    files._stage(operation)
                    assert operation.stream is not None
                else:
                    with pytest.raises(FilesError, match="insufficient_storage"):
                        files._stage(operation)
        finally:
            for operation in operations:
                files._close(operation)
            await asyncio.sleep(0)

    anyio.run(run)


@pytest.mark.parametrize("helper", [worker_agent._file_io, ext_files._file_io])
def test_files_waiters_leave_default_executor_available_for_control(helper):
    async def run():
        loop = asyncio.get_running_loop()
        loop.set_default_executor(concurrent.futures.ThreadPoolExecutor(max_workers=2))
        entered = threading.Barrier(2)

        def command_wait():
            entered.wait(timeout=2)
            reply = asyncio.run_coroutine_threadsafe(asyncio.to_thread(lambda: 42), loop)
            return reply.result(timeout=0.5)

        results = await asyncio.gather(
            helper(command_wait), helper(command_wait), return_exceptions=True
        )
        assert results == [42, 42]

    anyio.run(run)


@pytest.mark.parametrize("cancel", ["duplicate", "concurrent_drain", "cancel_then_drain"])
def test_prepared_upload_cleanup_survives_repeated_cancellation(tmp_path, monkeypatch, cancel):
    fixture = _agent(tmp_path)
    files = fixture.agent.files

    async def prepare(operation, _payload):
        await worker_agent._file_io(files._stage, operation)
        await worker_agent._file_io(operation.stream.write, b"data")

    monkeypatch.setattr(files, "_upload", prepare)

    async def run():
        transfer_id = uuid4().hex
        prepared = await files.command(
            "files_upload",
            fixture.ref,
            _payload(
                fixture,
                transfer_id=transfer_id,
                name="data.bin",
                size_bytes=4,
                digest=hashlib.sha256(b"data").hexdigest(),
            ),
            7,
        )
        operation = files._operations[transfer_id]
        stream = operation.stream
        assert prepared["prepared"] and operation.task is None
        try:
            if cancel == "concurrent_drain":
                assert await asyncio.gather(
                    files.drain(fixture.ref, 0.2), files.drain(fixture.ref, 0.2)
                ) == [True, True]
            else:
                files.cancel_run(fixture.ref)
                if cancel == "duplicate":
                    files.cancel_run(fixture.ref)
                    await asyncio.wait_for(operation.done.wait(), 0.2)
                else:
                    assert await files.drain(fixture.ref, 0.2)
            assert stream.closed and operation.done.is_set()
            assert files.quiescent(fixture.ref)
        finally:
            if not operation.done.is_set():
                files._close(operation)
            await asyncio.sleep(0)

    anyio.run(run)


def test_anyio_disconnect_joins_file_io_without_busy_polling(monkeypatch):
    async def run():
        entered = asyncio.Event()
        release = threading.Event()
        joined = threading.Event()
        loop = asyncio.get_running_loop()
        operation = _Operation(4, b"data")
        capability = SimpleNamespace(operation=operation, size_bytes=4, digest="a" * 64)
        finishes = []
        shield_calls = 0
        original_shield = asyncio.shield

        def counted_shield(*args, **kwargs):
            nonlocal shield_calls
            shield_calls += 1
            return original_shield(*args, **kwargs)

        def check(_capability):
            loop.call_soon_threadsafe(entered.set)
            release.wait(2)
            joined.set()

        async def receive():
            await entered.wait()
            loop.call_later(0.05, release.set)
            return {"type": "http.disconnect"}

        async def send(_message):
            pass

        response = _WorkerFileResponse(
            SimpleNamespace(
                check=check,
                finish=lambda _capability, *, error: finishes.append(error),
            ),
            capability,
        )
        monkeypatch.setattr(asyncio, "shield", counted_shield)
        try:
            await response(
                {"type": "http", "asgi": {"version": "3.0", "spec_version": "2.3"}},
                receive,
                send,
            )
            assert joined.is_set() and operation.cancel.is_set()
            assert len(finishes) == 1
            assert shield_calls < 50
        finally:
            release.set()
            operation.close()

    anyio.run(run)


@pytest.mark.parametrize("size", [0, 4, CHUNK_BYTES + 4])
@pytest.mark.parametrize("changed", [False, True])
def test_attachment_completion_waits_for_final_source_validation(tmp_path, size, changed):
    with Downloads(tmp_path, "scope") as directory:
        path = tmp_path / "Downloads" / "data.bin"
        path.write_bytes(b"A" * size)
        item = directory.metadata(path.name)
        source, _ = directory.open_download(path.name, item["entry_version"])
        operation = _Operation(0)
        operation.close = source.close
        reads = 0

        class ReadSource:
            def read(self, count):
                nonlocal reads
                reads += 1
                if changed and reads == (2 if size > CHUNK_BYTES else 1):
                    previous = path.stat()
                    with path.open("r+b") as writer:
                        writer.seek(CHUNK_BYTES if size > CHUNK_BYTES else 0)
                        writer.write(b"BBBB")
                    os.utime(path, ns=(previous.st_atime_ns, previous.st_mtime_ns + 1_000_000_000))
                return source.read(count)

        def check():
            operation.check()
            directory.validate_download(path.name, source, item["entry_version"])

        server, client = h11.Connection(h11.SERVER), h11.Connection(h11.CLIENT)
        server.receive_data(
            client.send(h11.Request(method="GET", target="/data", headers=[("host", "test")]))
            + client.send(h11.EndOfMessage())
        )
        assert isinstance(server.next_event(), h11.Request)
        assert isinstance(server.next_event(), h11.EndOfMessage)
        events = []

        async def receive():
            await asyncio.Event().wait()

        async def send(message):
            if message["type"] == "http.response.start":
                wire = server.send(
                    h11.Response(status_code=message["status"], headers=message["headers"])
                )
            else:
                wire = server.send(h11.Data(data=message.get("body", b"")))
                if not message.get("more_body", False):
                    wire += server.send(h11.EndOfMessage())
            if wire:
                client.receive_data(wire)
            while True:
                event = client.next_event()
                if event is h11.NEED_DATA or event is h11.PAUSED:
                    break
                events.append(event)

        async def run():
            with contextlib.suppress(FilesError):
                await ext_files._FileResponse(operation, ReadSource(), item, check)(
                    {"type": "http"}, receive, send
                )

        try:
            anyio.run(run)
            status = next(event.status_code for event in events if isinstance(event, h11.Response))
            complete = any(isinstance(event, h11.EndOfMessage) for event in events)
            if changed:
                assert status != 200 or not complete
            else:
                assert status == 200 and complete
                assert (
                    b"".join(event.data for event in events if isinstance(event, h11.Data))
                    == b"A" * size
                )
            assert source.closed
        finally:
            source.close()
            operation.stage.close()
