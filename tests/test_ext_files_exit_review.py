"""Files cleanup must retain and resume each exact browser completion owner."""

from __future__ import annotations

import asyncio
import concurrent.futures
import hashlib
import subprocess
import sys
import threading
import time
from dataclasses import asdict
from pathlib import Path
from types import SimpleNamespace

import anyio
import pytest

from foxprofile_ext.dto import BrowserRunRefDTO, ProcessIdentity
from foxprofile_ext.errors import DomainError, ErrorCode
from foxprofile_ext.files import transfers
from foxprofile_ext.files.contracts import FilesOwner
from foxprofile_ext.files.transfers import TransferManager
from foxprofile_ext.runtime.processes import RuntimeSupervisor
from foxprofile_ext.runtime.registry import current_host_id
from foxprofile_ext.storage.capacity import CapacityLedger, ProcessLiveness, RunStatus
from foxprofile_ext.storage.database import ExtensionDatabase
from foxprofile_ext.workers.agent import WorkerAgent
from foxprofile_ext.workers.execution import WorkerExecutionDatabase
from foxprofile_ext.workers.manifest import VerifiedManifest
from tests.test_ext_supervisor import ROOT, start_supervisor, stop_owned


def _worker(tmp_path):
    if not sys.platform.startswith("linux"):
        pytest.skip("Protected Worker Files uses Linux filesystem and process primitives")
    state = tmp_path / "worker"
    database = WorkerExecutionDatabase(state / "state.sqlite3")
    ref = BrowserRunRefDTO("profile-a", "run-a")
    owner = FilesOwner(ref.profile_id, ref.run_id, "worker-a", "boot-a", 7)
    profile = state / "profiles" / ref.run_id
    (profile / "Downloads").mkdir(parents=True)
    (profile / "Downloads" / "complete.txt").write_text("complete")
    context = {
        **asdict(owner),
        "data_dir": str(profile),
        "manual_sessions": {},
        "engine": "camoufox",
        "identity_digest": "b" * 64,
    }
    assert database.reserve_exact(ref, "fixture-host", context=context)
    ledger = CapacityLedger(database)
    identity = ProcessIdentity(12345, 17)
    assert ledger.claim(ref, "fixture-host", identity)
    assert ledger.mark_running(ref)
    runtime = SimpleNamespace(
        ledger=ledger,
        tree_is_dead=lambda _: True,
        profile_directory=lambda _: profile,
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
    return SimpleNamespace(agent=agent, ref=ref, owner=owner, identity=identity, runtime=runtime)


def _command(fixture, operation):
    return {
        "operation": operation,
        "profile_id": fixture.ref.profile_id,
        "run_id": fixture.ref.run_id,
        "payload": {
            "actor_id": "actor-a",
            "run_scope": fixture.owner.run_scope,
            "timeout": 0.1,
        },
    }


async def _until_async(predicate, timeout=2):
    deadline = time.monotonic() + timeout
    while not predicate():
        assert time.monotonic() < deadline, "owned async condition timed out"
        await asyncio.sleep(0.005)


def _until(predicate, timeout=3):
    deadline = time.monotonic() + timeout
    while not predicate():
        assert time.monotonic() < deadline, "owned condition timed out"
        time.sleep(0.005)


def _snapshot(ledger, ref):
    with ledger.database.read() as db:
        transfers = db.execute(
            "SELECT COUNT(*) FROM profile_file_transfers WHERE run_id=?", (ref.run_id,)
        ).fetchone()[0]
        has_receipts = db.execute(
            "SELECT name FROM sqlite_master WHERE name='profile_sync_commits'"
        ).fetchone()
        receipts = (
            db.execute(
                "SELECT COUNT(*) FROM profile_sync_commits WHERE run_id=?", (ref.run_id,)
            ).fetchone()[0]
            if has_receipts
            else 0
        )
    return ledger.get(ref).status, transfers, receipts


@pytest.mark.parametrize("replacement", [False, True])
def test_clean_worker_exit_resumes_after_files_grace_or_preserves_reconnect_intent(
    tmp_path, monkeypatch, replacement
):
    fixture = _worker(tmp_path)
    agent = fixture.agent
    entered, release = threading.Event(), threading.Event()
    metadata = agent.files._metadata
    packs = []

    def blocked(operation):
        result = metadata(operation)
        entered.set()
        assert release.wait(3), "owned Files barrier timed out"
        return result

    def pack(_directory, _engine, target):
        assert agent.files.quiescent(fixture.ref)
        packs.append(target)
        data = b"completed browser snapshot"
        Path(target).write_bytes(data)
        return SimpleNamespace(
            archive_digest=hashlib.sha256(data).hexdigest(),
            size_bytes=len(data),
            identity_digest="b" * 64,
        )

    monkeypatch.setattr(agent.files, "_metadata", blocked)
    monkeypatch.setattr("foxprofile_ext.workers.agent.STOP_DRAIN_SECONDS", 0.03)
    monkeypatch.setattr("foxprofile_ext.workers.profile_store.pack_browser_data", pack)

    async def run():
        agent._loop = asyncio.get_running_loop()
        agent._events = asyncio.Queue()
        pending = asyncio.create_task(agent._dispatch(_command(fixture, "files_list"), 7))
        try:
            await _until_async(entered.is_set)
            # The Worker supervisor has already proven its own boundary dead.
            assert fixture.runtime.ledger.release_after_exit(
                fixture.ref, fixture.identity, lambda *_: ProcessLiveness.DEAD
            )
            agent._browser_exited(fixture.ref, 7, True)
            await asyncio.sleep(0.09)
            assert agent.database.run_context(fixture.ref.run_id).get("clean_stopped") is True
            assert not agent.files.quiescent(fixture.ref)
            assert agent.database.stopped_proofs() == ()
            assert packs == [] and agent._events.empty()
            if replacement:
                agent.connection_generation = None
                await agent._cancel_exit_tasks()
                assert not agent._exit_tasks
                assert not agent.files.quiescent(fixture.ref)
            release.set()
            await asyncio.gather(pending, return_exceptions=True)
            if replacement:
                await _until_async(lambda: not agent._exit_tasks)
                await agent._retire_previous_runs()
                assert agent.database.stopped_proofs() == ()
                assert packs == []
                assert agent.database.run_context(fixture.ref.run_id)["clean_stopped"] is True
            else:
                await _until_async(lambda: bool(agent.database.stopped_proofs()))
                proof = agent.database.stopped_proofs()[0]
                assert proof["reason"] == "clean" and proof["files_quiescent"] is True
                assert proof["connection_generation"] == 7
                assert len(packs) == 1
                await _until_async(lambda: not agent._events.empty())
                assert (await agent._events.get())["proof"] == proof
                await _until_async(lambda: not agent._exit_tasks)
        finally:
            release.set()
            agent.connection_generation = None
            await asyncio.gather(pending, return_exceptions=True)
            await asyncio.gather(
                *getattr(agent, "_exit_tasks", {}).values(), return_exceptions=True
            )
            assert agent.files.quiescent(fixture.ref)

    anyio.run(run)


def test_stale_worker_exit_does_not_finalize_current_generation(tmp_path, monkeypatch):
    fixture = _worker(tmp_path)
    calls = []

    async def finalize(*args, **kwargs):
        calls.append((args, kwargs))

    monkeypatch.setattr(fixture.agent, "_finalize_stopped", finalize)

    async def run():
        fixture.agent._loop = asyncio.get_running_loop()
        fixture.agent._browser_exited(fixture.ref, 6, True)
        await asyncio.sleep(0.03)
        await asyncio.gather(
            *getattr(fixture.agent, "_exit_tasks", {}).values(), return_exceptions=True
        )
        assert calls == []
        assert fixture.agent.database.run_context(fixture.ref.run_id).get("clean_stopped") is None
        assert fixture.runtime.ledger.get(fixture.ref).status is RunStatus.RUNNING
        listing = await fixture.agent._dispatch(_command(fixture, "files_list"), 7)
        assert listing["items"][0]["name"] == "complete.txt"

    anyio.run(run)


@pytest.mark.parametrize("unconfirmed", ["tree", "helpers"])
def test_clean_worker_intent_requires_confirmed_tree_and_helper_cleanup(
    tmp_path, monkeypatch, unconfirmed
):
    fixture = _worker(tmp_path)

    async def close_helpers(*_args):
        return unconfirmed != "helpers"

    monkeypatch.setattr(fixture.runtime, "tree_is_dead", lambda _: unconfirmed != "tree")
    monkeypatch.setattr(fixture.agent, "_close_manual_for_run", close_helpers)

    async def run():
        if unconfirmed == "tree":
            with pytest.raises(DomainError) as uncertain:
                await fixture.agent._finalize_stopped(fixture.ref, reason="clean", event=False)
            assert uncertain.value.code is ErrorCode.RUN_UNCERTAIN
            assert fixture.agent.database.stopped_proofs() == ()
        else:
            proof = await fixture.agent._finalize_stopped(fixture.ref, reason="clean", event=False)
            assert proof["reason"] == "loss" and proof["manual_helpers_stopped"] is False
        assert fixture.agent.database.run_context(fixture.ref.run_id).get("clean_stopped") is None

    anyio.run(run)


def test_worker_exit_retries_when_files_close_at_failed_drain_boundary(tmp_path, monkeypatch):
    fixture = _worker(tmp_path)
    pending = [True]
    attempts = []

    async def finalize(*_args, **_kwargs):
        attempts.append(True)
        if len(attempts) == 1:
            # The timed-out drain's owner finishes before its caller handles failure.
            pending[0] = False
            raise DomainError(ErrorCode.RUN_UNCERTAIN)

    monkeypatch.setattr(fixture.agent.files, "quiescent", lambda _: not pending[0])
    monkeypatch.setattr(fixture.agent, "_finalize_stopped", finalize)
    anyio.run(fixture.agent._complete_browser_exit, fixture.ref, 7, "clean")
    assert len(attempts) == 2


def test_browser_stop_starts_with_every_files_executor_slot_occupied(tmp_path, monkeypatch):
    fixture = _worker(tmp_path)
    agent = fixture.agent
    release, stop_started = threading.Event(), threading.Event()
    entered = set()
    lock = threading.Lock()
    metadata = agent.files._metadata

    def blocked(operation):
        result = metadata(operation)
        with lock:
            entered.add(operation.transfer_id)
        assert release.wait(3), "owned Files barrier timed out"
        return result

    monkeypatch.setattr(agent.files, "_metadata", blocked)
    monkeypatch.setattr("foxprofile_ext.workers.agent.STOP_DRAIN_SECONDS", 0.03)
    fixture.runtime.stop = lambda *_: stop_started.set() or True

    async def run(executor):
        asyncio.get_running_loop().set_default_executor(executor)
        limiter = anyio.to_thread.current_default_thread_limiter()
        prior_tokens = limiter.total_tokens
        limiter.total_tokens = 2
        pending = [
            asyncio.create_task(agent._dispatch(_command(fixture, "files_list"), 7))
            for _ in range(2)
        ]
        stopping = None
        try:
            await _until_async(lambda: len(entered) == 2)
            stopping = asyncio.create_task(agent._dispatch(_command(fixture, "stop"), 7))
            await _until_async(stop_started.is_set, timeout=0.5)
            assert not release.is_set() and not agent.files.quiescent(fixture.ref)
            with pytest.raises(DomainError) as held:
                await asyncio.wait_for(asyncio.shield(stopping), 0.5)
            assert held.value.code is ErrorCode.RUN_UNCERTAIN
            assert agent.database.stopped_proofs() == ()
        finally:
            release.set()
            await asyncio.gather(
                *pending, *(() if stopping is None else (stopping,)), return_exceptions=True
            )
            limiter.total_tokens = prior_tokens
            assert agent.files.quiescent(fixture.ref)

    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as executor:
        anyio.run(run, executor)


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="Linux supervisor protocol")
def test_local_clean_supervisor_keeps_receipt_owner_past_files_grace(tmp_path, monkeypatch):
    finish = tmp_path / "finish-browser"
    expired = tmp_path / "files-grace-expired"
    code = f"""
import json, os, pathlib, sys, time
print("RUNTIME:" + json.dumps(dict(display=None, namespace=os.readlink("/proc/self/ns/pid"),
                                    tmp_path="/tmp", xauthority_path=None)), flush=True)
print("CONTROL:9001:fixture-run-token", flush=True)
print("BROWSER_STARTED", flush=True)
deadline = time.monotonic() + 5
while not pathlib.Path({str(finish)!r}).exists():
    assert time.monotonic() < deadline, "owned browser gate timed out"
    time.sleep(0.005)
print("BROWSER_CLOSED", flush=True)
"""
    popen = subprocess.Popen

    def short_grace(args, *other, **kwargs):
        args = list(args)
        bootstrap = "sys.exit(m.supervise(sys.stdin,sys.stdout))"
        assert args[1] == "-c" and bootstrap in args[2]
        injection = (
            "from foxprofile_ext.files import transfers as ft\n"
            "from pathlib import Path\n"
            "file_wait = ft.wait_for_file_quiescence\n"
            "def bounded_wait(database, ref):\n"
            " result = file_wait(database, ref, timeout=0.03)\n"
            f" if not result: Path({str(expired)!r}).touch()\n"
            " return result\n"
            "ft.wait_for_file_quiescence = bounded_wait\n"
        )
        args[2] = args[2].replace(bootstrap, injection + bootstrap)
        return popen(args, *other, **kwargs)

    with monkeypatch.context() as scoped:
        scoped.setattr(subprocess, "Popen", short_grace)
        database, ledger, ref, process, private_tmp = start_supervisor(
            tmp_path, code, local_store=True
        )
    manager = TransferManager(database, tmp_path / "files-stage")
    operation = source = None
    try:
        _until(lambda: ledger.get(ref).status is RunStatus.RUNNING)
        operation = manager.begin(
            FilesOwner(ref.profile_id, ref.run_id), "action", 0, lambda: None, staged=False
        )
        source = (tmp_path / "data" / "alpha" / "fingerprint.json").open("rb")
        operation.own(source.close)
        finish.touch()
        _until(expired.exists)
        assert _snapshot(ledger, ref) == (RunStatus.STOPPING, 1, 0)
        assert process.poll() is None, "clean completion owner exited before Files quiescence"
        operation.close()
        output, error = process.communicate(timeout=5)
        assert process.returncode == 0, error
        assert "BROWSER_CLOSED" in output
        assert source.closed and operation.closed.is_set()
        assert _snapshot(ledger, ref) == (RunStatus.CLOSED, 0, 1)
        with database.read() as db:
            assert (
                db.execute(
                    "SELECT storage_outcome FROM browser_run_placements WHERE run_id=?",
                    (ref.run_id,),
                ).fetchone()[0]
                == "saved"
            )
        assert not private_tmp.exists()
        assert ledger.reserve([ref.profile_id], current_host_id()).newly_reserved
    finally:
        finish.touch()
        if operation is not None:
            operation.close()
        if source is not None:
            source.close()
        stop_owned(process)
        manager.shutdown()


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="Linux runtime manager")
@pytest.mark.parametrize("retain", [None, "unknown", "replacement", "shutdown"])
def test_dead_supervisor_watcher_retries_exact_files_owner(tmp_path, monkeypatch, retain):
    database = ExtensionDatabase(tmp_path / "state.sqlite3")
    runtime = RuntimeSupervisor(
        database, data_dir=tmp_path / "data", code_root=ROOT, runtime_paths=()
    )
    ledger = runtime.ledger
    manager = TransferManager(database, tmp_path / "files-stage")
    ref = ledger.reserve(["profile-a"], runtime.host_id).newly_reserved[0]
    identity = ProcessIdentity(12345, 67)
    assert ledger.claim(ref, runtime.host_id, identity)
    assert ledger.mark_running(ref)
    operation = manager.begin(
        FilesOwner(ref.profile_id, ref.run_id), "action", 0, lambda: None, staged=False
    )
    source = (tmp_path / "owned-file").open("w+b")
    allow_close = threading.Event()

    def close_source():
        if not allow_close.is_set():
            raise OSError("fixture handle closure is unconfirmed")
        source.close()

    operation.own(close_source)
    process = SimpleNamespace(wait=lambda: 1)
    runtime._handles[ref.run_id] = process
    runtime._owned_runs[ref.run_id] = ref
    monkeypatch.setattr(runtime, "_probe_run", lambda *_: ProcessLiveness.DEAD)
    waiting = threading.Event()
    rechecked = threading.Event()
    wait_for_files = transfers.wait_for_file_quiescence

    def observe_wait(*args, **kwargs):
        if waiting.is_set():
            rechecked.set()
        waiting.set()
        return wait_for_files(*args, **kwargs)

    monkeypatch.setattr(transfers, "wait_for_file_quiescence", observe_wait)
    watcher = threading.Thread(target=runtime._watch, args=(ref, process))
    watcher.start()
    try:
        assert waiting.wait(2)
        assert watcher.is_alive(), "exit reconciliation disappeared while Files retained ownership"
        assert _snapshot(ledger, ref)[1:] == (1, 0)
        with pytest.raises(OSError, match="unconfirmed"):
            operation.close()
        assert rechecked.wait(2)
        assert watcher.is_alive() and not source.closed
        assert _snapshot(ledger, ref) == (RunStatus.STOPPING, 1, 0)
        if retain == "unknown":
            monkeypatch.setattr(runtime, "_probe_run", lambda *_: ProcessLiveness.UNKNOWN)
        elif retain == "replacement":
            with database.transaction() as db:
                db.execute(
                    "UPDATE browser_runs SET start_ticks=? WHERE run_id=?",
                    (identity.start_ticks + 1, ref.run_id),
                )
        elif retain == "shutdown":
            runtime.shutdown(0)
        allow_close.set()
        operation.close()
        watcher.join(timeout=3)
        assert not watcher.is_alive()
        if retain is None:
            assert _snapshot(ledger, ref) == (RunStatus.CLOSED, 0, 0)
            assert ref.run_id not in runtime._owned_runs
            assert ledger.reserve([ref.profile_id], runtime.host_id).newly_reserved
        else:
            assert ledger.get(ref).status is not RunStatus.CLOSED
            assert ledger.reserve([ref.profile_id], runtime.host_id).newly_reserved == ()
    finally:
        allow_close.set()
        operation.close()
        source.close()
        manager.shutdown()
        runtime.shutdown(0)
        watcher.join(timeout=3)
        assert not watcher.is_alive()
