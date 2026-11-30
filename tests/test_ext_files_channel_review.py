"""Bounded reconciliation progress and resilient Worker heartbeat inventories."""

import asyncio
import json
import time
from dataclasses import asdict
from threading import Event, Lock
from types import SimpleNamespace

import pytest

from foxprofile_ext.dto import BrowserRunRefDTO, ProcessIdentity
from foxprofile_ext.storage.capacity import CapacityLedger, RunStatus
from foxprofile_ext.workers import channel as channel_module
from foxprofile_ext.workers.coordinator import DistributedCoordinator
from foxprofile_ext.workers.metrics import NodeMetrics
from foxprofile_ext.workers.placement import PlacementScheduler
from src.models.profile import Profile
from tests.test_ext_worker_agent import _agent, _worker_owner
from tests.test_ext_worker_channel import (
    DIGEST,
    _envelope,
    _heartbeat,
    _stop_proof,
    channel_api,
    connect,
    ready,
)


@pytest.fixture
def channel(tmp_path):
    fixture = channel_api.__wrapped__(tmp_path)
    api = next(fixture)
    try:
        yield api
    finally:
        fixture.close()
        api.hub._event_executor.shutdown(wait=True, cancel_futures=True)


def _until(predicate):
    deadline = time.monotonic() + 2
    while not predicate():
        assert time.monotonic() < deadline, "Owned reconciliation did not finish"
        time.sleep(0.005)


def _running_heartbeat(socket, run, proofs=(), running=None):
    refs = running if running is not None else [asdict(run.ref)]
    message = {
        "type": "heartbeat",
        **_envelope(run),
        "metrics": asdict(NodeMetrics(8 << 30, None, 8 << 30, ("camoufox",))),
        "active_runs": refs,
        "running_runs": refs,
        "stopped_runs": list(proofs),
    }
    assert len(json.dumps(message).encode()) <= channel_module.MAX_MESSAGE_BYTES
    socket.send_json(message)
    assert socket.receive_json()["type"] == "heartbeat_ack"


def test_full_retained_inventory_advances_and_retries_unacknowledged_prefix(channel, monkeypatch):
    monkeypatch.setattr(channel_module, "MAX_PENDING_EVENTS", 6)
    gate, lock, seen = Event(), Lock(), []

    def reconcile(_connection, message):
        with lock:
            seen.append(message["proof"]["run_id"])
        assert gate.wait(2)

    channel.hub.on_event = reconcile
    with connect(channel) as socket:
        run = ready(socket)
        proofs = [_stop_proof(run, f"retained-{index}") for index in range(10)]
        for proof in proofs[:6]:
            proof["manual_helpers_stopped"] = False
        try:
            for _ in range(3):
                gate.clear()
                _heartbeat(socket, run, proofs)
                _until(lambda: len(channel.hub._events) == 6)
                with channel.hub._lock:
                    assert 0 < channel.hub._event_bytes <= channel_module.MAX_MESSAGE_BYTES
                gate.set()
                _until(lambda: not channel.hub._events)
            assert set(seen) == {proof["run_id"] for proof in proofs}
            assert seen.count("retained-0") >= 2, "Unacknowledged proofs must remain retryable"
            assert channel.hub._event_bytes == 0
        finally:
            gate.set()


@pytest.mark.parametrize("bound", ["count", "bytes"])
def test_saturated_proofs_keep_readiness_and_same_channel_cancel_replies(
    channel, monkeypatch, bound
):
    monkeypatch.setattr(channel_module, "MAX_PENDING_EVENTS", 6)
    release, ask_cancel, cancelled, running = Event(), Event(), Event(), Event()
    replies = []

    def reconcile(_connection, message):
        if message.get("event") == "running":
            running.set()
            return
        if message["proof"]["run_id"] == "retained-0" and not cancelled.is_set():
            assert ask_cancel.wait(2)
            replies.append(channel.hub.command(run, "files_cancel", timeout=1))
            cancelled.set()
        assert release.wait(2)

    channel.hub.on_event = reconcile
    with connect(channel) as socket:
        run = ready(socket)
        connection = channel.hub.connection_for(run)
        count = 6 if bound == "count" else 2
        proofs = [_stop_proof(run, f"retained-{index}") for index in range(count)]
        retries = proofs if bound == "count" else ()
        event = {"type": "event", "event": "running", **_envelope(run), **asdict(run.ref)}
        if bound == "bytes":
            for proof in proofs:
                proof["padding"] = "x" * 512
            sizes = [
                len(json.dumps({"type": "stopped", **_envelope(run), "proof": proof}).encode())
                for proof in proofs
            ]
            monkeypatch.setattr(
                channel_module,
                "MAX_MESSAGE_BYTES",
                sum(sizes) + len(json.dumps(event).encode()) - 1,
            )
        try:
            _heartbeat(socket, run, proofs)
            _until(lambda: len(channel.hub._events) == count)
            socket.send_json(event)
            _running_heartbeat(socket, run, retries)
            assert channel.hub.connection_for(run) is connection
            assert not connection.dropped and not running.is_set()
            with channel.hub._lock:
                assert len(channel.hub._events) == count
                assert channel.hub._event_bytes <= channel_module.MAX_MESSAGE_BYTES
            ask_cancel.set()
            command = socket.receive_json()
            assert command["operation"] == "files_cancel"
            socket.send_json(
                {**command, "type": "result", "ok": True, "result": {"quiescent": True}}
            )
            assert cancelled.wait(2), "The WSS reader must process the callback's own reply"
            assert replies == [{"quiescent": True}]
            release.set()
            _until(lambda: not channel.hub._events)
            _running_heartbeat(socket, run, retries)
            assert running.wait(2), "Heartbeat inventory must retry omitted running readiness"
            assert channel.hub.connection_for(run) is connection
            assert channel.dropped == []
        finally:
            ask_cancel.set()
            release.set()


@pytest.mark.parametrize("invalidation", ["stop", "replace-run", "replace-connection"])
def test_delayed_running_inventory_cannot_revive_invalidated_owner(channel, invalidation):
    ledger = CapacityLedger(channel.registry.database)
    scheduler = PlacementScheduler(
        ledger,
        channel.registry,
        local_metrics=lambda: NodeMetrics(0, 0, 0, ()),
        browser_memory_bytes=1 << 30,
        system_reserve_bytes=0,
        staging_reserve_bytes=0,
    )
    coordinator = DistributedCoordinator.__new__(DistributedCoordinator)
    coordinator.ledger = ledger
    gate, reconciled = Event(), Event()

    def reconcile(connection, message):
        if message.get("event") == "running":
            coordinator._event(connection, message)
            reconciled.set()
        else:
            assert gate.wait(2)

    channel.hub.on_event = reconcile
    with connect(channel) as socket:
        ready(socket)
        profile = Profile("Fixture")
        (run,) = scheduler.reserve([profile], "fixture-master").runs
        owner = (run.ref, run.worker_id, run.worker_boot_id, run.connection_generation)
        assert ledger.transition_remote(*owner, RunStatus.RESERVED, RunStatus.TRANSFERRING)
        assert ledger.transition_remote(*owner, RunStatus.TRANSFERRING, RunStatus.STARTING)
        try:
            _heartbeat(socket, run, [_stop_proof(run, f"blocked-{i}") for i in range(4)])
            _until(lambda: len(channel.hub._events) == 4)
            _running_heartbeat(socket, run)
            _until(lambda: len(channel.hub._events) == 5)
            if invalidation == "replace-connection":
                channel.registry.register("worker-a", channel.token, "boot-a", DIGEST, True)
            else:
                assert ledger.transition_remote(*owner, RunStatus.STARTING, RunStatus.STOPPING)
                if invalidation == "replace-run":
                    assert ledger.mark_remote_uncertain(*owner)
                    assert ledger.complete_remote(*owner, process_stopped=True, quarantined=True)
                    (replacement,) = scheduler.reserve([profile], "fixture-master").runs
            gate.set()
            _until(lambda: not channel.hub._events)
            if invalidation == "replace-connection":
                assert not reconciled.is_set()
                assert ledger.get(run.ref).status is RunStatus.STARTING
            elif invalidation == "replace-run":
                assert reconciled.is_set()
                assert ledger.get(run.ref).status is RunStatus.CLOSED
                assert ledger.get(replacement.ref).status is RunStatus.RESERVED
            else:
                assert reconciled.is_set()
                assert ledger.get(run.ref).status is RunStatus.STOPPING
        finally:
            gate.set()


def _reserve(agent, ref, status):
    context = _worker_owner(ref, worker_id=agent.worker_id, boot_id=agent.boot_id)
    assert agent.database.reserve_exact(ref, "fixture-host", context=context)
    ledger = CapacityLedger(agent.database)
    if status is not RunStatus.RESERVED:
        assert ledger.claim(ref, "fixture-host", ProcessIdentity(990001, 10))
    if status in {RunStatus.RUNNING, RunStatus.STOPPING}:
        assert ledger.mark_running(ref)
    if status is RunStatus.STOPPING:
        assert ledger.mark_stopping(ref)


def test_heartbeat_retries_only_running_refs_even_without_metrics(tmp_path, monkeypatch):
    agent = _agent(tmp_path)
    running = BrowserRunRefDTO("profile-running", "run-running")
    for status in (RunStatus.RESERVED, RunStatus.STARTING, RunStatus.RUNNING, RunStatus.STOPPING):
        _reserve(agent, BrowserRunRefDTO(f"profile-{status.value}", f"run-{status.value}"), status)

    def unavailable():
        raise OSError("Metrics temporarily unavailable")

    monkeypatch.setattr(agent, "_metrics", unavailable)
    sample = agent._heartbeat_sample()
    assert sample["metrics"] is None
    assert sample["running_runs"] == [asdict(running)]
    assert len(sample["active_runs"]) == 4
    assert sample["memory_accounted_runs"] == []


@pytest.mark.parametrize(
    "identity",
    [
        {"run_id": "closed-run"},
        {"profile_id": "closed-profile"},
        {"profile_id": [], "run_id": "closed-run"},
        {"profile_id": "closed-profile", "run_id": {}},
        {"profile_id": "closed-profile", "run_id": None},
        {"profile_id": "", "run_id": "closed-run"},
        {"profile_id": "closed-profile", "run_id": "  "},
        {"profile_id": False, "run_id": "closed-run"},
        {"profile_id": "closed-profile", "run_id": 7},
    ],
    ids=["missing-profile", "missing-run", "list", "dict", "null", "empty", "blank", "bool", "int"],
)
def test_malformed_retained_proof_keeps_heartbeat_lease_and_durable_record(
    tmp_path, monkeypatch, identity
):
    agent = _agent(tmp_path)
    agent.connection_generation = 1
    agent.heartbeat_interval = 0.01
    active = BrowserRunRefDTO("active-profile", "active-run")
    _reserve(agent, active, RunStatus.RUNNING)
    malformed = {"terminated": True, **identity}
    valid = {"profile_id": "valid-profile", "run_id": "valid-run", "terminated": True}
    agent.database.record_stop_proof("malformed-row", malformed)
    agent.database.record_stop_proof("valid-run", valid)
    monkeypatch.setattr(
        agent, "_metrics", lambda: NodeMetrics(3 << 30, None, 1 << 30, ("camoufox",))
    )
    before = agent.database.stopped_proofs(include_acknowledged=False)
    sample = agent._heartbeat_sample()
    assert sample["stopped_runs"] == [{**valid, "files_quiescent": True}]
    assert agent.files._closed_runs == {("valid-profile", "valid-run")}
    sent, incoming = [], asyncio.Queue()

    class Socket:
        def __aiter__(self):
            return self

        async def __anext__(self):
            message = await incoming.get()
            if message is None:
                raise StopAsyncIteration
            return SimpleNamespace(type=1, data=json.dumps(message))

        async def send_str(self, raw):
            message = json.loads(raw)
            sent.append(message)
            envelope = {
                key: message[key] for key in ("worker_id", "boot_id", "connection_generation")
            }
            await incoming.put({"type": "heartbeat_ack", **envelope})
            if len(sent) == 3:
                await incoming.put(None)

    async def scenario():
        loop = asyncio.get_running_loop()
        run_in_executor = loop.run_in_executor

        def completed_sample(executor, function, *args):
            if function != agent._heartbeat_sample:
                return run_in_executor(executor, function, *args)
            # Inventory validation must not depend on SQLite finishing within 10 ms.
            result = loop.create_future()
            result.set_result(function(*args))
            return result

        monkeypatch.setattr(loop, "run_in_executor", completed_sample)
        await asyncio.wait_for(agent._serve_connection(Socket(), 1), 2)

    asyncio.run(scenario())
    assert agent.watchdog.renewed == [1, 1, 1]
    assert len(sent) == 3
    for heartbeat in sent:
        assert heartbeat["stopped_runs"] == sample["stopped_runs"]
        assert heartbeat["running_runs"] == [asdict(active)]
    assert agent.database.stopped_proofs(include_acknowledged=False) == before
    assert agent.database.run_status(active) is RunStatus.RUNNING
    assert agent.files._closed_runs == {("valid-profile", "valid-run")}
