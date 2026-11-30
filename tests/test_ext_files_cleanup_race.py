"""A prepared upload has one cleanup owner even when a commit arrives late."""

import asyncio
import errno
import hashlib
import threading
from uuid import uuid4

import anyio
import pytest

from foxprofile_ext.files.contracts import FilesError
from foxprofile_ext.workers.agent import _file_io
from tests.test_ext_files_worker import _agent, _payload

CONTENT = b"prepared upload bytes"


@pytest.fixture
def upload(tmp_path, monkeypatch):
    fixture = _agent(tmp_path)
    files = fixture.agent.files

    async def receive(operation, _payload):
        def stage():
            files._stage(operation)
            operation.stream.write(CONTENT)
            operation.stream.flush()
            operation.stream.seek(0)

        await _file_io(stage)

    monkeypatch.setattr(files, "_upload", receive)
    payload = _payload(
        fixture,
        transfer_id=uuid4().hex,
        name="prepared.bin",
        size_bytes=len(CONTENT),
        digest=hashlib.sha256(CONTENT).hexdigest(),
    )
    return fixture, payload


async def _prepare(fixture, payload):
    files = fixture.agent.files
    result = await files.command("files_upload", fixture.ref, payload, 7)
    operation = files._operations[payload["transfer_id"]]
    assert result["prepared"] and operation.task is None
    return operation


async def _join(fixture, operation):
    files = fixture.agent.files
    if not operation.done.is_set():
        assert await files.drain(fixture.ref, 0.5)
    if operation.cleanup_task is not None:
        await asyncio.wait_for(asyncio.shield(operation.cleanup_task), 0.5)
    await asyncio.gather(operation.guard, return_exceptions=True)


class _CloseGate:
    def __init__(self, stream, *, fail=False):
        self.stream = stream
        self.fail = fail
        self.calls = []
        self.loop = asyncio.get_running_loop()
        self.entered = asyncio.Event()
        self.release = threading.Event()

    @property
    def closed(self):
        return self.stream.closed

    def close(self):
        self.calls.append(threading.get_ident())
        if len(self.calls) == 1:
            self.loop.call_soon_threadsafe(self.entered.set)
            if not self.release.wait(2):
                raise TimeoutError("test cleanup gate was not released")
            if self.fail:
                raise OSError(errno.EIO, "synthetic first close failure")
        self.stream.close()


@pytest.mark.parametrize("reason", ["cancel", "timeout"])
def test_late_commit_cannot_claim_cancellation_cleanup(upload, reason):
    fixture, payload = upload
    files = fixture.agent.files

    async def run():
        operation = await _prepare(fixture, payload)
        gate = _CloseGate(operation.stream)
        operation.stream = gate
        try:
            if reason == "timeout":
                operation.deadline = 0
                await files._watch(operation)
            else:
                files.cancel_run(fixture.ref)
            await asyncio.wait_for(gate.entered.wait(), 0.5)
            cleanup = operation.cleanup_task
            with pytest.raises(FilesError) as rejected:
                await asyncio.wait_for(files.command("files_commit", fixture.ref, payload, 7), 0.5)
            assert rejected.value.code == (
                "transfer_timeout" if reason == "timeout" else "stale_run"
            )
            assert len(gate.calls) == 1
            assert operation.task is None and operation.cleanup_task is cleanup
            assert not cleanup.done() and not operation.done.is_set()
            assert not files.quiescent(fixture.ref) and not gate.closed
            assert not (fixture.root / "Downloads" / payload["name"]).exists()
        finally:
            gate.release.set()
            await _join(fixture, operation)
        assert len(gate.calls) == 1 and gate.closed
        assert operation.done.is_set() and files.quiescent(fixture.ref)

    anyio.run(run)


def test_commit_cannot_claim_before_queued_cancel_cleanup_starts(upload):
    fixture, payload = upload
    files = fixture.agent.files

    async def run():
        operation = await _prepare(fixture, payload)
        stream = operation.stream

        async def late_commit():
            files._cancel(operation)
            assert operation.cleanup_task is None
            try:
                await files.command("files_commit", fixture.ref, payload, 7)
            except BaseException as error:
                return error, operation.task
            raise AssertionError("cancelled upload was committed")

        try:
            error, claimed_task = await asyncio.wait_for(asyncio.create_task(late_commit()), 0.5)
            assert isinstance(error, FilesError) and error.code == "stale_run"
            assert claimed_task is None
            assert not (fixture.root / "Downloads" / payload["name"]).exists()
        finally:
            await _join(fixture, operation)
        assert stream.closed and files.quiescent(fixture.ref)

    anyio.run(run)


def test_failed_cancel_cleanup_retains_stage_and_retries_without_commit_owner(upload):
    fixture, payload = upload
    files = fixture.agent.files

    async def run():
        operation = await _prepare(fixture, payload)
        gate = _CloseGate(operation.stream, fail=True)
        operation.stream = gate
        try:
            files.cancel_run(fixture.ref)
            await asyncio.wait_for(gate.entered.wait(), 0.5)
            first_cleanup = operation.cleanup_task
            gate.release.set()
            await asyncio.wait_for(asyncio.shield(first_cleanup), 0.5)
            assert first_cleanup.done() and not operation.done.is_set()
            assert not gate.closed and not files.quiescent(fixture.ref)
            with pytest.raises(FilesError, match="stale_run"):
                await files.command("files_commit", fixture.ref, payload, 7)
            assert operation.task is None and len(gate.calls) == 1
            assert operation.cleanup_task is first_cleanup
            assert not (fixture.root / "Downloads" / payload["name"]).exists()
            assert await files.drain(fixture.ref, 0.5)
            assert operation.cleanup_task is not first_cleanup
        finally:
            gate.release.set()
            await _join(fixture, operation)
        assert gate.closed and len(gate.calls) == 2
        assert files.quiescent(fixture.ref)

    anyio.run(run)


def test_normal_prepared_commit_still_publishes_and_closes(upload):
    fixture, payload = upload
    files = fixture.agent.files

    async def run():
        operation = await _prepare(fixture, payload)
        stream = operation.stream
        try:
            result = await files.command("files_commit", fixture.ref, payload, 7)
            assert result["item"]["name"] == payload["name"]
            assert (fixture.root / "Downloads" / payload["name"]).read_bytes() == CONTENT
        finally:
            await _join(fixture, operation)
        assert stream.closed and files.quiescent(fixture.ref)

    anyio.run(run)
