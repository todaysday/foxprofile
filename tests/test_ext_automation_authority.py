"""Real SQLite authority snapshots for Master automation transport validation."""

import asyncio
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from dataclasses import replace
from threading import Event
from types import SimpleNamespace

import pytest

from foxprofile_ext.automation.gateway import AutomationGateway
from foxprofile_ext.automation.transport import bridge_text
from foxprofile_ext.errors import DomainError
from foxprofile_ext.workers.automation import WorkerAutomationRelay, _MasterRelay
from foxprofile_ext.workers.channel import MasterWorkerHub, WorkerConnection
from foxprofile_ext.workers.metrics import NodeMetrics
from foxprofile_ext.workers.registry import WorkerRegistry
from tests.test_ext_automation_service import SERVICE, Fixture
from tests.test_ext_automation_transport import Peer, Socket


@pytest.fixture
def remote_owner(tmp_path):
    fixture = Fixture(tmp_path)
    record = fixture.ready()
    fixture.service.authorize_attach(SERVICE, record.session_id)
    registry = WorkerRegistry(fixture.database, "a" * 64, clock=lambda: fixture.clock.wall)
    token = registry.enroll("worker-fixture")
    worker = registry.register("worker-fixture", token, "boot-fixture", "a" * 64, True)
    registry.heartbeat(
        worker.worker_id,
        worker.boot_id,
        worker.connection_generation,
        NodeMetrics(4096, None, 4096, ("camoufox",)),
    )
    # Assemble a synthetic remote owner atomically; no Worker or browser is started.
    with fixture.database.transaction() as connection:
        host = "worker:worker-fixture:boot-fixture"
        connection.execute(
            "UPDATE browser_runs SET host_id = ? WHERE run_id = ?", (host, record.run_id)
        )
        connection.execute(
            "UPDATE browser_run_placements SET worker_id = ?, worker_boot_id = ?, "
            "connection_generation = ? WHERE run_id = ?",
            (worker.worker_id, worker.boot_id, worker.connection_generation, record.run_id),
        )
        connection.execute(
            "UPDATE automation_sessions SET host_id = ?, worker_id = ?, worker_boot_id = ?, "
            "connection_generation = ? WHERE session_id = ?",
            (
                host,
                worker.worker_id,
                worker.boot_id,
                worker.connection_generation,
                record.session_id,
            ),
        )
    record = fixture.service.dao.get(record.session_id)
    run = fixture.ledger.get(record.ref)
    hub = MasterWorkerHub(registry)
    fixture.coordinator.hub = hub
    try:
        yield SimpleNamespace(
            fixture=fixture, registry=registry, token=token, record=record, run=run, hub=hub
        )
    finally:
        fixture.finish()


def install_relay(owner):
    record = owner.record
    loop = asyncio.get_running_loop()
    owner.hub._connections[record.worker_id] = WorkerConnection(
        record.worker_id, record.worker_boot_id, record.connection_generation, object(), loop
    )
    relay = WorkerAutomationRelay(owner.fixture.service, owner.fixture.coordinator)
    entry = _MasterRelay(record, SERVICE, owner.run, loop)
    relay._relays[record.session_id] = entry
    return relay, entry


@contextmanager
def traced_reads(database, monkeypatch):
    trace = SimpleNamespace(connections=[], statements=[])
    connect = database._connect

    def traced_connect():
        connection = connect()
        trace.connections.append(connection)
        connection.set_trace_callback(trace.statements.append)
        return connection

    with monkeypatch.context() as patch:
        patch.setattr(database, "_connect", traced_connect)
        yield trace


def assert_read_phases(trace, count):
    assert len(trace.connections) == count
    assert trace.statements.count("BEGIN") == count
    assert sum(statement.startswith("SELECT") for statement in trace.statements) == count * 3
    assert not any(
        statement.startswith(("BEGIN IMMEDIATE", "UPDATE", "INSERT", "DELETE"))
        for statement in trace.statements
    )


@pytest.mark.parametrize("validator", ["service", "relay"])
def test_remote_validation_reads_one_snapshot_without_writer_lock(
    remote_owner, monkeypatch, validator
):
    async def check():
        relay, _entry = install_relay(remote_owner)
        service = remote_owner.fixture.service
        with traced_reads(remote_owner.fixture.database, monkeypatch) as trace:
            if validator == "service":
                service.validate_attached(SERVICE, remote_owner.record.session_id)
            else:
                relay.validate_session(remote_owner.record.session_id)
        assert_read_phases(trace, 1)

    asyncio.run(check())


def test_gateway_remote_frame_uses_two_required_snapshots(remote_owner, monkeypatch):
    async def check():
        relay, _entry = install_relay(remote_owner)
        service = remote_owner.fixture.service
        peer, websocket = Peer(), Socket()

        async def open_peer(_record, _principal):
            return peer

        monkeypatch.setattr(relay, "open", open_peer)
        monkeypatch.setattr(service, "authorize_attach", lambda *_: remote_owner.record)
        # Isolate the two frame phases from independent periodic idle checks.
        monkeypatch.setattr("foxprofile_ext.automation.transport.VALIDATION_INTERVAL", 60)
        gateway = AutomationGateway(service, relay, authenticate=lambda _: SERVICE)
        task = asyncio.create_task(
            gateway.serve(websocket, SERVICE, remote_owner.record.session_id)
        )
        try:
            await asyncio.wait_for(websocket.accepted.wait(), 1)
            with traced_reads(remote_owner.fixture.database, monkeypatch) as trace:
                await websocket.incoming.put({"type": "websocket.receive", "text": '{"id":1}'})
                await asyncio.wait_for(peer.changed.wait(), 1)
            assert peer.sent == ['{"id":1}']
            assert_read_phases(trace, 2)
            await websocket.incoming.put({"type": "websocket.disconnect", "code": 1000})
            await asyncio.wait_for(task, 1)
        finally:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)

    asyncio.run(check())


@pytest.mark.parametrize(
    "invalidation",
    ["revoke", "rotate", "register", "disconnect", "expire", "run", "session", "closed", "dropped"],
)
def test_remote_snapshot_rejects_invalidated_authority_before_send(remote_owner, invalidation):
    async def check():
        relay, entry = install_relay(remote_owner)
        registry, record = remote_owner.registry, remote_owner.record
        client, owner = Peer(), Peer()
        calls = 0

        def invalidate():
            if invalidation in {"revoke", "rotate"}:
                getattr(registry, invalidation)(record.worker_id)
            elif invalidation == "register":
                registry.register(
                    record.worker_id, remote_owner.token, record.worker_boot_id, "a" * 64, True
                )
            elif invalidation == "disconnect":
                registry.disconnect(
                    record.worker_id, record.worker_boot_id, record.connection_generation
                )
            elif invalidation == "expire":
                registry.clock = lambda: remote_owner.fixture.clock.wall + 31
            elif invalidation == "run":
                with remote_owner.fixture.database.transaction() as connection:
                    connection.execute(
                        "UPDATE browser_run_placements SET connection_generation = "
                        "connection_generation + 1 WHERE run_id = ?",
                        (record.run_id,),
                    )
            elif invalidation == "session":
                remote_owner.fixture.service.dao.revoke_run(record.ref)
            elif invalidation == "closed":
                entry.closed.set()
            else:
                remote_owner.hub._connections[record.worker_id].dropped = True

        async def validate():
            nonlocal calls
            calls += 1
            if calls == 2:
                invalidate()
            relay.validate_session(record.session_id)

        await client.incoming.put('{"id":1}')
        with pytest.raises(DomainError):
            await asyncio.wait_for(bridge_text(client, owner, validate), 1)
        assert owner.sent == []

    asyncio.run(check())


def test_draining_owner_remains_valid_but_replaced_relay_is_rejected(remote_owner, monkeypatch):
    async def check():
        relay, entry = install_relay(remote_owner)
        record = remote_owner.record
        remote_owner.registry.set_draining(record.worker_id, True)
        relay.validate_session(record.session_id)
        service = remote_owner.fixture.service
        validate = service.validate_attached

        def replaced(*args):
            result = validate(*args)
            relay._relays[record.session_id] = replace(entry)
            return result

        monkeypatch.setattr(service, "validate_attached", replaced)
        with pytest.raises(DomainError):
            relay.validate_session(record.session_id)

    asyncio.run(check())


def test_read_snapshot_holds_one_generation_until_all_authority_reads_finish(remote_owner):
    async def check():
        relay, _entry = install_relay(remote_owner)
        fixture, record = remote_owner.fixture, remote_owner.record
        updated = Event()

        def replace_generation():
            with fixture.database.transaction() as connection:
                for table in ("workers", "browser_run_placements", "automation_sessions"):
                    connection.execute(
                        f"UPDATE {table} SET connection_generation = connection_generation + 1 "
                        "WHERE worker_id = ?",
                        (record.worker_id,),
                    )
                updated.set()

        with ThreadPoolExecutor(max_workers=1) as executor:
            with fixture.database.read_snapshot() as connection:
                first, _run = fixture.service.dao.attached_owner(
                    record.session_id, SERVICE.subject_id, connection=connection
                )
                writer = executor.submit(replace_generation)
                assert updated.wait(1)
                assert not writer.done(), "Generation committed during the read snapshot"
                current, run = fixture.service.dao.attached_owner(
                    record.session_id, SERVICE.subject_id, connection=connection
                )
                assert current.owner == first.owner
                remote_owner.hub.connection_for(run, database_connection=connection)
            writer.result(1)
        with pytest.raises(DomainError):
            relay.validate_session(record.session_id)

    asyncio.run(check())


def test_expiry_closes_read_snapshot_before_revocation_and_foreign_actor_cannot_revoke(
    remote_owner,
):
    async def check():
        install_relay(remote_owner)
        fixture, record = remote_owner.fixture, remote_owner.record
        fixture.clock.advance(30)
        with pytest.raises(DomainError):
            fixture.service.validate_attached(
                replace(SERVICE, subject_id="other-service"), record.session_id
            )
        assert fixture.service.dao.get(record.session_id).state == "attached"
        with pytest.raises(DomainError):
            fixture.service.validate_attached(SERVICE, record.session_id)
        assert fixture.service.dao.get(record.session_id).state == "stopping"
        assert record.session_id not in fixture.service._deadlines

    asyncio.run(check())
