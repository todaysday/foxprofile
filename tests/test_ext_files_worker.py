"""Bounded Worker Files streams, capabilities, and stop-before-snapshot proof."""

from __future__ import annotations

import asyncio
import concurrent.futures
import contextlib
import hashlib
import os
import sys
import tempfile
import threading
import time
from dataclasses import asdict
from types import SimpleNamespace
from urllib.parse import quote
from uuid import uuid4

import anyio
import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from foxprofile_ext.dto import BrowserRunRefDTO
from foxprofile_ext.errors import DomainError, ErrorCode
from foxprofile_ext.files.contracts import MAX_UPLOAD_BYTES, FilesError, FilesOwner
from foxprofile_ext.files.remote import RemoteFiles
from foxprofile_ext.files.storage import Downloads
from foxprofile_ext.files.worker_http import router
from foxprofile_ext.storage.capacity import RunStatus
from foxprofile_ext.workers.agent import WorkerAgent
from foxprofile_ext.workers.channel import MasterWorkerHub
from foxprofile_ext.workers.manifest import VerifiedManifest


class _Operation:
    """One logical owner plus independently pinned Worker and HTTP handle owners."""

    def __init__(self, size, content=b"", *, deadline=None):
        self.stage = tempfile.TemporaryFile(mode="w+b")  # noqa: SIM115 - operation owns close
        self.stage.write(content)
        self.stage.seek(0)
        self.expected_size = size
        self.digest = hashlib.sha256(content).hexdigest()
        self.deadline = deadline or time.monotonic() + 900
        self.cancel = threading.Event()
        self.refs = 1
        self.closing = False
        self.lock = threading.RLock()

    def check(self):
        if time.monotonic() >= self.deadline:
            raise FilesError(504, "transfer_timeout")
        if self.cancel.is_set():
            raise FilesError(409, "stale_run")

    def pin(self):
        with self.lock:
            assert not self.closing
            self.refs += 1

    def unpin(self):
        with self.lock:
            self.refs -= 1
            if self.refs == 0:
                self.stage.close()

    def close(self):
        with self.lock:
            if not self.closing:
                self.closing = True
                self.unpin()


def _remote(*, clock=time.monotonic, hub=None):
    owner = FilesOwner("profile-a", "run-a", "worker-a", "boot-a", 7)
    run = SimpleNamespace(
        ref=BrowserRunRefDTO(owner.profile_id, owner.run_id),
        worker_id=owner.worker_id,
        worker_boot_id=owner.worker_boot_id,
        connection_generation=owner.connection_generation,
    )
    hub = hub or SimpleNamespace(connection_for=lambda _: True)
    remote = RemoteFiles(
        SimpleNamespace(hub=hub, public_url="https://master.example.test"), clock=clock
    )
    return remote, run, owner


def _headers(capability, token):
    owner = capability.owner
    return {
        "authorization": "Bearer " + token,
        "x-actor-id": capability.actor_id,
        "x-profile-id": owner.profile_id,
        "x-run-id": owner.run_id,
        "x-worker-id": owner.worker_id,
        "x-worker-boot-id": owner.worker_boot_id,
        "x-connection-generation": str(owner.connection_generation),
        "x-foxprofile-run-scope": owner.run_scope,
        "x-file-name": quote(capability.name, safe=""),
        "x-file-size": str(capability.size_bytes),
        "x-file-digest": capability.digest or hashlib.sha256(b"file").hexdigest(),
    }


@pytest.mark.parametrize(
    "field",
    [
        "x-actor-id",
        "x-profile-id",
        "x-run-id",
        "x-worker-id",
        "x-worker-boot-id",
        "x-connection-generation",
        "x-foxprofile-run-scope",
        "x-file-name",
        "x-file-size",
        "x-file-digest",
    ],
)
def test_capability_binds_every_field_before_one_use_claim(field):
    remote, run, owner = _remote()
    operation = _Operation(4, b"file")
    capability, token = remote.issue(
        run, owner, "actor-a", "upload", "notes.txt", operation, operation.check
    )
    headers = _headers(capability, token)
    assert token not in repr(capability) and token not in remote._capabilities
    with pytest.raises(FilesError) as invalid:
        remote.claim(token, capability.transfer_id, "upload", {**headers, field: "wrong"})
    assert (invalid.value.status, invalid.value.code) == (403, "invalid_file_capability")
    assert not capability.claimed
    assert remote.claim(token, capability.transfer_id, "upload", headers) is capability
    with pytest.raises(FilesError, match="invalid_file_capability"):
        remote.claim(token, capability.transfer_id, "upload", headers)
    assert operation.refs == 3
    remote.finish(capability)
    remote._worker_done(capability)
    operation.close()
    assert operation.stage.closed


def test_capability_expires_at_300_seconds_and_cannot_change_action():
    now = [100.0]
    remote, run, owner = _remote(clock=lambda: now[0])
    operation = _Operation(4, b"file")
    capability, token = remote.issue(
        run, owner, "actor-a", "upload", "notes.txt", operation, operation.check
    )
    with pytest.raises(FilesError, match="invalid_file_capability"):
        remote.claim(token, capability.transfer_id, "download", _headers(capability, token))
    now[0] = 400.0
    with pytest.raises(FilesError, match="invalid_file_capability"):
        remote.claim(token, capability.transfer_id, "upload", _headers(capability, token))
    remote.prove_quiescent(owner)
    operation.close()


def test_capability_rechecks_live_worker_and_actor_after_issue():
    allowed = [True]

    def authorize():
        if not allowed[0]:
            raise FilesError(403, "forbidden")

    remote, run, owner = _remote()
    operation = _Operation(4, b"file")
    capability, token = remote.issue(
        run, owner, "actor-a", "upload", "notes.txt", operation, authorize
    )
    allowed[0] = False
    with pytest.raises(FilesError, match="forbidden"):
        remote.claim(token, capability.transfer_id, "upload", _headers(capability, token))
    allowed[0] = True
    run.connection_generation = 8
    with pytest.raises(FilesError, match="stale_run"):
        remote.claim(token, capability.transfer_id, "upload", _headers(capability, token))
    remote.prove_quiescent(owner)
    operation.close()


def test_lost_worker_retains_operation_until_exact_quiescence_proof():
    def unavailable(*_args, **_kwargs):
        raise DomainError(ErrorCode.WORKER_UNAVAILABLE)

    hub = SimpleNamespace(connection_for=lambda _: True, command=unavailable)
    remote, run, owner = _remote(hub=hub)
    operation = _Operation(4, b"file")
    with pytest.raises(DomainError):
        remote.upload(run, owner, "actor-a", "notes.txt", operation, operation.check)
    operation.close()
    assert operation.refs == 1 and not operation.stage.closed
    remote.prove_quiescent(FilesOwner("profile-a", "different-run", "worker-a", "boot-a", 7))
    assert not operation.stage.closed
    remote.prove_quiescent(owner)
    assert operation.stage.closed


def _app(remote):
    app = FastAPI()
    app.state.container = SimpleNamespace(files=SimpleNamespace(remote=remote))
    app.include_router(router, prefix="/api/v1")
    return app


def test_https_claim_replay_and_download_digest_validation():
    remote, run, owner = _remote()
    operation = _Operation(4)
    capability, token = remote.issue(
        run,
        owner,
        "actor-a",
        "download",
        "notes.txt",
        operation,
        operation.check,
        version="version",
    )
    headers = {**_headers(capability, token), "Content-Type": "application/octet-stream"}
    url = "/api/v1/workers/files/" + capability.transfer_id
    with TestClient(_app(remote), base_url="https://master.example.test") as client:
        result = client.post(url, content=b"bad!", headers=headers)
        assert result.status_code == 412 and result.json()["detail"] == "stale_entry"
        result = client.post(url, content=b"file", headers=headers)
        assert result.status_code in {403, 409}
    assert capability.finished.is_set()
    assert isinstance(capability.error, FilesError) and capability.error.code == "stale_entry"
    assert operation.refs == 2
    remote.prove_quiescent(owner)
    operation.close()


class _Database:
    def __init__(self, context):
        self.context = context
        self.status = RunStatus.RUNNING
        self.proofs = []

    def run_context(self, _run_id):
        return dict(self.context)

    def run_status(self, _ref):
        return self.status

    def update_run_context(self, _run_id, **values):
        self.context.update(values)
        return self.context

    def stopped_proofs(self, **_kwargs):
        return tuple(self.proofs)


def _agent(tmp_path):
    if not sys.platform.startswith("linux"):
        pytest.skip("Protected Worker Files storage requires Linux FDs and O_TMPFILE")
    ref = BrowserRunRefDTO("canonical-profile", "distinct-run-directory")
    state = tmp_path / "worker"
    root = state / "profiles" / ref.run_id
    root.mkdir(parents=True)
    owner = FilesOwner(ref.profile_id, ref.run_id, "worker-a", "boot-a", 7)
    context = {**asdict(owner), "data_dir": str(root), "manual_sessions": {}}
    database = _Database(context)
    stopped = threading.Event()
    runtime = SimpleNamespace(
        profile_directory=lambda _: root,
        stop=lambda *_: stopped.set() or True,
        clean_exit=lambda *_: True,
        tree_is_dead=lambda _: True,
    )
    agent = WorkerAgent(
        worker_id=owner.worker_id,
        credential="fixture-worker-credential",
        master_url="wss://master.example.test",
        state_dir=state,
        database=database,
        manifest=VerifiedManifest("a" * 64, ("camoufox",), {"binaries": {}, "native": {}}),
        runtime=runtime,
        watchdog=SimpleNamespace(),
        boot_id=owner.worker_boot_id,
    )
    agent.connection_generation = owner.connection_generation
    return SimpleNamespace(agent=agent, owner=owner, ref=ref, root=root, stopped=stopped)


def _payload(fixture, **values):
    return {"actor_id": "actor-a", "run_scope": fixture.owner.run_scope, **values}


class _Body:
    def __init__(self, response):
        self.response = response
        self.offset = 0

    async def read(self, count):
        body = await self.response.aread()
        chunk = body[self.offset : self.offset + count]
        self.offset += len(chunk)
        return chunk

    async def iter_chunked(self, count):
        async for chunk in self.response.aiter_bytes(count):
            yield chunk


class _HTTPContext:
    def __init__(self, context):
        self.context = context

    async def __aenter__(self):
        response = await self.context.__aenter__()
        return SimpleNamespace(
            status=response.status_code, headers=response.headers, content=_Body(response)
        )

    async def __aexit__(self, *args):
        return await self.context.__aexit__(*args)


class _Session:
    def __init__(self, client, *, before_post=None):
        self.client = client
        self.before_post = before_post
        self.requests = []

    def get(self, url, **kwargs):
        self.requests.append(("GET", kwargs))
        assert kwargs["allow_redirects"] is False
        assert kwargs["timeout"].connect == 10
        assert kwargs["timeout"].sock_read == 30
        return _HTTPContext(self.client.stream("GET", url, headers=kwargs["headers"]))

    def post(self, url, **kwargs):
        self.requests.append(("POST", kwargs))
        assert kwargs["allow_redirects"] is False
        assert kwargs["timeout"].connect == 10
        assert kwargs["timeout"].sock_read == 30
        if self.before_post:
            self.before_post()
        return _HTTPContext(
            self.client.stream("POST", url, content=kwargs["data"], headers=kwargs["headers"])
        )


class _Hub:
    def __init__(self, fixture, loop):
        self.fixture, self.loop = fixture, loop
        self.lost_commit_ack = False

    def connection_for(self, run):
        if run.connection_generation != self.fixture.agent.connection_generation:
            raise DomainError(ErrorCode.WORKER_UNAVAILABLE)
        return True

    def command(self, run, action, payload=None, *, timeout=30, cancel=None):
        self.connection_for(run)
        future = asyncio.run_coroutine_threadsafe(
            self.fixture.agent.files.command(
                action, self.fixture.ref, payload, run.connection_generation
            ),
            self.loop,
        )
        deadline = time.monotonic() + timeout
        while True:
            if cancel is not None and cancel.is_set():
                raise FilesError(409, "stale_run")
            try:
                result = future.result(timeout=min(0.02, max(0.001, deadline - time.monotonic())))
                if self.lost_commit_ack and action == "files_commit":
                    raise DomainError(ErrorCode.WORKER_UNAVAILABLE)
                return result
            except concurrent.futures.TimeoutError:
                if time.monotonic() >= deadline:
                    raise FilesError(504, "transfer_timeout") from None


async def _bridge(fixture, action, *, before_post=None, lost_commit_ack=False):
    hub = _Hub(fixture, asyncio.get_running_loop())
    hub.lost_commit_ack = lost_commit_ack
    run = SimpleNamespace(
        ref=fixture.ref,
        **{
            key: value
            for key, value in asdict(fixture.owner).items()
            if key not in {"profile_id", "run_id"}
        },
    )
    remote = RemoteFiles(SimpleNamespace(hub=hub, public_url="https://master.example.test"))
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=_app(remote)), base_url="https://master.example.test"
    ) as client:
        fixture.agent.session = _Session(client, before_post=before_post)
        return await action(remote, run)


def test_worker_upload_prepares_private_bytes_then_commits_noclobber(tmp_path, monkeypatch):
    fixture = _agent(tmp_path)
    content = b"profile file\0" * 10000

    def unexpected_copy(*_args, **_kwargs):
        pytest.fail("Same-filesystem upload must publish the existing staged inode")

    monkeypatch.setattr(Downloads, "_publish_copy", unexpected_copy)

    async def exercise(remote, run):
        operation = _Operation(len(content), content)
        try:
            result = await asyncio.to_thread(
                remote.upload,
                run,
                fixture.owner,
                "actor-a",
                "résumé.txt",
                operation,
                operation.check,
            )
            assert result["name"] == "résumé.txt"
            assert (fixture.root / "Downloads" / "résumé.txt").read_bytes() == content
            with Downloads(fixture.root, fixture.owner.run_scope) as downloads:
                assert downloads.metadata("résumé.txt")["entry_version"] == result["entry_version"]
            assert fixture.agent.files.quiescent(fixture.ref)
            assert list((fixture.agent.state_dir / "files").iterdir()) == []
            assert operation.refs == 1
        finally:
            operation.close()
        second = _Operation(3, b"new")
        try:
            with pytest.raises(FilesError, match="file_exists"):
                await asyncio.to_thread(
                    remote.upload, run, fixture.owner, "actor-a", "résumé.txt", second, second.check
                )
            assert (fixture.root / "Downloads" / "résumé.txt").read_bytes() == content
        finally:
            second.close()

    anyio.run(_bridge, fixture, exercise)


def test_lost_upload_ack_preserves_complete_file(tmp_path):
    fixture = _agent(tmp_path)
    content = b"published before lost response"

    async def exercise(remote, run):
        operation = _Operation(len(content), content)
        try:
            with pytest.raises(DomainError):
                await asyncio.to_thread(
                    remote.upload,
                    run,
                    fixture.owner,
                    "actor-a",
                    "kept.txt",
                    operation,
                    operation.check,
                )
            assert (fixture.root / "Downloads" / "kept.txt").read_bytes() == content
            assert fixture.agent.files.quiescent(fixture.ref)
            assert operation.refs == 1
        finally:
            operation.close()

    async def run():
        await _bridge(fixture, exercise, lost_commit_ack=True)

    anyio.run(run)


def test_upload_reauthorizes_after_get_before_worker_publish(tmp_path):
    fixture = _agent(tmp_path)
    allowed = [True]

    def authorize():
        if not allowed[0]:
            raise FilesError(403, "forbidden")

    async def exercise(remote, run):
        command = remote.coordinator.hub.command

        def revoke_after_get(run, action, *args, **kwargs):
            result = command(run, action, *args, **kwargs)
            if action == "files_upload":
                allowed[0] = False
            return result

        remote.coordinator.hub.command = revoke_after_get
        operation = _Operation(4, b"file")
        try:
            with pytest.raises(FilesError, match="forbidden"):
                await asyncio.to_thread(
                    remote.upload,
                    run,
                    fixture.owner,
                    "actor-a",
                    "blocked.txt",
                    operation,
                    authorize,
                )
            assert not (fixture.root / "Downloads").exists()
            assert fixture.agent.files.quiescent(fixture.ref)
            assert operation.refs == 1
        finally:
            operation.close()

    anyio.run(_bridge, fixture, exercise)


def test_client_cancel_closes_worker_http_owner_before_releasing_pin(tmp_path):
    fixture = _agent(tmp_path)
    entered = threading.Event()

    class Stalled:
        async def __aenter__(self):
            entered.set()
            await asyncio.Event().wait()

        async def __aexit__(self, *_args):
            return False

    async def run():
        hub = _Hub(fixture, asyncio.get_running_loop())
        fixture.agent.session = SimpleNamespace(get=lambda *_, **__: Stalled())
        remote = RemoteFiles(SimpleNamespace(hub=hub, public_url="https://master.example.test"))
        current = SimpleNamespace(
            ref=fixture.ref, worker_id="worker-a", worker_boot_id="boot-a", connection_generation=7
        )
        operation = _Operation(4, b"file")
        pending = asyncio.create_task(
            asyncio.to_thread(
                remote.upload,
                current,
                fixture.owner,
                "actor-a",
                "aborted.txt",
                operation,
                operation.check,
            )
        )
        assert await asyncio.to_thread(entered.wait, 1)
        operation.cancel.set()
        try:
            with pytest.raises(FilesError, match="stale_run"):
                await pending
            assert fixture.agent.files.quiescent(fixture.ref)
            assert operation.refs == 1
            assert not (fixture.root / "Downloads").exists()
        finally:
            operation.close()

    anyio.run(run)


def test_worker_download_hashes_and_posts_the_same_fd_without_worker_copy(tmp_path, monkeypatch):
    fixture = _agent(tmp_path)
    content = b"native browser bytes" * 10000
    (fixture.root / "Downloads").mkdir()
    (fixture.root / "Downloads" / "native.bin").write_bytes(content)
    with Downloads(fixture.root, fixture.owner.run_scope) as downloads:
        metadata = downloads.metadata("native.bin")
    original = Downloads.open_download
    opened = []

    def traced(self, *args):
        source, item = original(self, *args)
        opened.append(source)
        return source, item

    monkeypatch.setattr(Downloads, "open_download", traced)
    operation = _Operation(len(content))

    open_fd = os.open

    def no_temporary_file(path, flags, *args, **kwargs):
        assert flags & os.O_TMPFILE != os.O_TMPFILE, (
            "Worker download must not create a temporary file"
        )
        return open_fd(path, flags, *args, **kwargs)

    monkeypatch.setattr("foxprofile_ext.workers.files.os.open", no_temporary_file)

    async def exercise(remote, run):
        result = await asyncio.to_thread(
            remote.download,
            run,
            fixture.owner,
            "actor-a",
            "native.bin",
            metadata["entry_version"],
            operation,
            operation.check,
        )
        assert result == metadata
        assert operation.stage.read() == content
        assert operation.digest == hashlib.sha256(content).hexdigest()
        assert len(opened) == 1 and opened[0].closed
        assert not (fixture.agent.state_dir / "files").exists()
        assert operation.refs == 1

    try:
        anyio.run(_bridge, fixture, exercise)
    finally:
        operation.close()


def test_source_change_after_hash_is_rejected_before_delivery(tmp_path):
    fixture = _agent(tmp_path)
    (fixture.root / "Downloads").mkdir()
    path = fixture.root / "Downloads" / "changing.bin"
    path.write_bytes(b"original")
    with Downloads(fixture.root, fixture.owner.run_scope) as downloads:
        metadata = downloads.metadata(path.name)

    async def exercise(remote, run):
        operation = _Operation(8)
        try:
            with pytest.raises(FilesError, match="stale_entry"):
                await asyncio.to_thread(
                    remote.download,
                    run,
                    fixture.owner,
                    "actor-a",
                    path.name,
                    metadata["entry_version"],
                    operation,
                    operation.check,
                )
            assert fixture.agent.files.quiescent(fixture.ref)
            assert operation.refs == 1
        finally:
            operation.close()

    async def run():
        await _bridge(fixture, exercise, before_post=lambda: path.write_bytes(b"replaced"))

    anyio.run(run)


@pytest.mark.parametrize("generation,scope", [(8, None), (7, "old-scope")])
def test_worker_refuses_stale_owner_before_creating_downloads(tmp_path, generation, scope):
    fixture = _agent(tmp_path)
    payload = _payload(fixture)
    if scope is not None:
        payload["run_scope"] = scope
    with pytest.raises(FilesError, match="stale_run"):
        anyio.run(fixture.agent.files.command, "files_list", fixture.ref, payload, generation)
    assert not (fixture.root / "Downloads").exists()


class _Stalled:
    async def __aenter__(self):
        await asyncio.Event().wait()

    async def __aexit__(self, *_args):
        return False


@pytest.mark.parametrize("kind", ["idle", "total"])
def test_worker_deadline_cancels_outbound_http_and_closes_private_stage(
    tmp_path, monkeypatch, kind
):
    fixture = _agent(tmp_path)
    timeouts = []

    def get(_url, **kwargs):
        timeouts.append(kwargs["timeout"])
        return _Stalled()

    fixture.agent.session = SimpleNamespace(get=get)
    if kind == "idle":
        monkeypatch.setattr("foxprofile_ext.workers.files.IDLE_TIMEOUT_SECONDS", 0.03)
    payload = _payload(
        fixture,
        name="upload.bin",
        transfer_id=uuid4().hex,
        size_bytes=4,
        digest=hashlib.sha256(b"file").hexdigest(),
        remaining_seconds=0.03 if kind == "total" else 900,
        url="https://master.example.test/api/v1/workers/files/fixture",
        token="fixture-file-capability",
    )
    with pytest.raises(FilesError) as timeout:
        anyio.run(fixture.agent.files.command, "files_upload", fixture.ref, payload, 7)
    assert (timeout.value.status, timeout.value.code) == (504, "transfer_timeout")
    assert fixture.agent.files.quiescent(fixture.ref)
    assert list((fixture.agent.state_dir / "files").iterdir()) == []
    assert timeouts[0].connect == 10
    if kind == "total":
        assert 0 < timeouts[0].total <= 0.03


def test_upload_size_and_disk_preflight_refuse_before_get(tmp_path, monkeypatch):
    fixture = _agent(tmp_path)

    def unexpected(*_args, **_kwargs):
        pytest.fail("Disk and size admission must precede HTTP GET")

    fixture.agent.session = SimpleNamespace(get=unexpected)
    payload = _payload(
        fixture,
        name="upload.bin",
        transfer_id=uuid4().hex,
        size_bytes=MAX_UPLOAD_BYTES + 1,
        digest="a" * 64,
    )
    with pytest.raises(FilesError, match="upload_too_large"):
        anyio.run(fixture.agent.files.command, "files_upload", fixture.ref, payload, 7)
    payload["size_bytes"] = 4
    monkeypatch.setattr(
        "foxprofile_ext.workers.files.os.fstatvfs",
        lambda _: SimpleNamespace(f_bavail=0, f_frsize=4096),
    )
    with pytest.raises(FilesError) as full:
        anyio.run(fixture.agent.files.command, "files_upload", fixture.ref, payload, 7)
    assert full.value.status == 507
    assert fixture.agent.files.quiescent(fixture.ref)


def test_worker_admission_bounds_four_uploads_and_one_per_profile(tmp_path):
    fixture = _agent(tmp_path)
    contexts, paths = {}, {}
    fixture.agent.database.run_context = lambda run_id: contexts[run_id]
    fixture.agent.runtime.profile_directory = lambda run_id: paths[run_id]

    async def run():
        admitted = []
        try:
            for index in range(5):
                owner = FilesOwner(f"profile-{index}", f"run-{index}", "worker-a", "boot-a", 7)
                ref = BrowserRunRefDTO(owner.profile_id, owner.run_id)
                paths[owner.run_id] = fixture.agent.state_dir / "profiles" / owner.run_id
                contexts[owner.run_id] = {**asdict(owner), "data_dir": str(paths[owner.run_id])}
                payload = {
                    "actor_id": "actor-a",
                    "run_scope": owner.run_scope,
                    "name": "file.bin",
                    "transfer_id": uuid4().hex,
                    "size_bytes": MAX_UPLOAD_BYTES,
                    "digest": "a" * 64,
                }
                if index == 4:
                    with pytest.raises(FilesError, match="transfer_limit"):
                        fixture.agent.files._begin(ref, payload, 7, "upload")
                    break
                admitted.append(fixture.agent.files._begin(ref, payload, 7, "upload"))
                if index == 0:
                    payload["transfer_id"] = uuid4().hex
                    with pytest.raises(FilesError, match="transfer_limit"):
                        fixture.agent.files._begin(ref, payload, 7, "upload")
            assert sum(op.size_bytes for op in admitted) == 400 * 1024 * 1024
            assert not (fixture.agent.state_dir / "files").exists()
        finally:
            for operation in admitted:
                fixture.agent.files._close(operation)
            await asyncio.sleep(0)

    anyio.run(run)


def test_worker_large_metadata_returns_explicit_error(tmp_path, monkeypatch):
    fixture = _agent(tmp_path)
    monkeypatch.setattr("foxprofile_ext.workers.files.MAX_METADATA_BYTES", 5000)
    monkeypatch.setattr(Downloads, "list_items", lambda _: [{"name": "x" * 2000}])
    with pytest.raises(FilesError) as failure:
        anyio.run(fixture.agent.files.command, "files_list", fixture.ref, _payload(fixture), 7)
    assert (failure.value.status, failure.value.code) == (413, "folder_too_large")
    assert fixture.agent.files.quiescent(fixture.ref)


def test_failed_directory_close_retains_quiescence_barrier_until_close_proof(tmp_path, monkeypatch):
    fixture = _agent(tmp_path)
    close = Downloads.close
    failures = [1]

    def fail_once(directory):
        if failures[0]:
            failures[0] -= 1
            raise OSError(5, "fixture close failure")
        close(directory)

    monkeypatch.setattr(Downloads, "close", fail_once)

    async def run():
        pending = asyncio.create_task(
            fixture.agent.files.command("files_list", fixture.ref, _payload(fixture), 7)
        )
        with pytest.raises(OSError):
            await pending
        assert not fixture.agent.files.quiescent(fixture.ref)
        assert await fixture.agent.files.drain(fixture.ref, 1)
        assert fixture.agent.files.quiescent(fixture.ref)

    anyio.run(run)


def test_stop_starts_browser_stop_while_blocked_file_handle_retains_run(tmp_path, monkeypatch):
    fixture = _agent(tmp_path)
    entered, release = threading.Event(), threading.Event()
    snapshots = []

    def blocked(_operation):
        entered.set()
        release.wait(5)
        return {"items": []}

    monkeypatch.setattr(fixture.agent.files, "_metadata", blocked)
    monkeypatch.setattr("foxprofile_ext.workers.agent.STOP_DRAIN_SECONDS", 0.03)
    monkeypatch.setattr(
        "foxprofile_ext.workers.profile_store.pack_browser_data", lambda *_: snapshots.append(True)
    )

    async def run():
        pending = asyncio.create_task(
            fixture.agent.files.command("files_list", fixture.ref, _payload(fixture), 7)
        )
        assert await asyncio.to_thread(entered.wait, 1)
        try:
            with pytest.raises(DomainError) as held:
                await fixture.agent._stop_command(fixture.ref, {"timeout": 1})
            assert held.value.code is ErrorCode.RUN_UNCERTAIN
            assert fixture.stopped.is_set()
            assert not fixture.agent.files.quiescent(fixture.ref)
            assert snapshots == [] and fixture.agent.database.proofs == []
            with pytest.raises(FilesError, match="stale_run"):
                await fixture.agent.files.command("files_list", fixture.ref, _payload(fixture), 7)
        finally:
            release.set()
            await asyncio.gather(pending, return_exceptions=True)
        assert fixture.agent.files.quiescent(fixture.ref)

    anyio.run(run)


def test_natural_exit_cancels_handles_before_reporting_watchdog_proof(tmp_path, monkeypatch):
    fixture = _agent(tmp_path)
    entered, release = threading.Event(), threading.Event()

    def blocked(_operation):
        entered.set()
        release.wait(5)
        return {"items": []}

    monkeypatch.setattr(fixture.agent.files, "_metadata", blocked)
    fixture.agent.database.proofs.append(
        {"profile_id": fixture.ref.profile_id, "run_id": fixture.ref.run_id, "reason": "loss"}
    )

    async def run():
        pending = asyncio.create_task(
            fixture.agent.files.command("files_list", fixture.ref, _payload(fixture), 7)
        )
        assert await asyncio.to_thread(entered.wait, 1)
        fixture.agent._browser_exited(fixture.ref, 7, True)
        assert fixture.agent._proof_for_run(fixture.ref.run_id)["files_quiescent"] is False
        release.set()
        await asyncio.gather(pending, return_exceptions=True)
        assert fixture.agent._proof_for_run(fixture.ref.run_id)["files_quiescent"] is True

    anyio.run(run)


def test_files_error_transport_preserves_status_without_changing_existing_errors():
    registry = SimpleNamespace(connection_guard=lambda *_: contextlib.nullcontext())
    hub = MasterWorkerHub(registry)
    for action, expected in (("files_download", FilesError), ("control", DomainError)):
        future = concurrent.futures.Future()
        connection = SimpleNamespace(
            worker_id="worker",
            boot_id="boot",
            generation=1,
            dropped=False,
            pending={"command": ({"operation": action}, future)},
        )
        hub._connections["worker"] = connection
        hub._publish_result(
            connection,
            {
                "command_id": "command",
                "ok": False,
                "error_code": "stale_entry",
                "error_status": 412,
            },
            future,
        )
        with pytest.raises(expected) as failure:
            future.result()
        if expected is FilesError:
            assert failure.value.status == 412 and failure.value.code == "stale_entry"
        else:
            assert failure.value.code is ErrorCode.WORKER_UNAVAILABLE
