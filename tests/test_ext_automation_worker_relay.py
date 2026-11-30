"""Offline Worker Playwright relay ownership, grant consumption and disconnect checks."""

from __future__ import annotations

import asyncio
import hashlib
from types import SimpleNamespace
from weakref import WeakValueDictionary

import aiohttp
import pytest

from foxprofile_ext.dto import BrowserRunRefDTO, PrincipalDTO, PrincipalKind
from foxprofile_ext.errors import DomainError, ErrorCode
from foxprofile_ext.storage.capacity import RunStatus
from foxprofile_ext.workers.agent import WorkerAgent
from foxprofile_ext.workers.automation import WorkerAutomationRelay, WorkerPipeRelays
from foxprofile_ext.workers.execution import WorkerExecutionDatabase


class MasterSocket:
    def __init__(self):
        self.accepted = asyncio.Event()
        self.closed = asyncio.Event()
        self.incoming = asyncio.Queue()
        self.sent = []

    async def accept(self):
        self.accepted.set()

    async def receive(self):
        return await self.incoming.get()

    async def send_text(self, value):
        self.sent.append(value)

    async def close(self, code=1000):
        self.closed.set()


class GrantDAO:
    def __init__(self):
        self.consumed = False
        self.digest = None

    def issue_grant(self, session_id, owner, ttl):
        assert ttl == 30
        self.session_id = session_id
        self.owner = (owner.worker_id, owner.worker_boot_id, owner.connection_generation)
        token = "test-relay-capability-with-32-characters"
        self.digest = hashlib.sha256(token.encode()).hexdigest()
        return token

    def consume_grant(self, token, session_id, worker_id, worker_boot_id, generation):
        if (
            self.consumed
            or hashlib.sha256(token.encode()).hexdigest() != self.digest
            or session_id != self.session_id
            or (worker_id, worker_boot_id, generation) != self.owner
        ):
            return False
        self.consumed = True
        return True


def master_fixture():
    ref = BrowserRunRefDTO("fixture-profile", "fixture-run")
    record = SimpleNamespace(
        ref=ref,
        session_id="fixture-session",
        worker_id="worker-one",
        worker_boot_id="boot-one",
        connection_generation=4,
    )
    record.owner = (ref, "worker:worker-one:boot-one", "worker-one", "boot-one", 4)
    run = SimpleNamespace(**record.__dict__, status=RunStatus.RUNNING)
    principal = PrincipalDTO("fixture-service", PrincipalKind.SERVICE)
    current = {"generation": 4, "active": True}

    def validate(actor, session_id):
        assert actor == principal and session_id == record.session_id
        if not current["active"]:
            raise DomainError(ErrorCode.STALE_RUN)
        connection(run)
        return record

    def connection(candidate):
        if candidate.connection_generation != current["generation"]:
            raise DomainError(ErrorCode.STALE_RUN)

    service = SimpleNamespace(dao=GrantDAO(), validate_attached=validate)
    hub = SimpleNamespace(connection_for=connection)
    coordinator = SimpleNamespace(
        ledger=SimpleNamespace(get=lambda run_ref: run if run_ref == ref else None),
        hub=hub,
        public_url="https://master.example.test",
    )
    return WorkerAutomationRelay(service, coordinator), record, principal, current


def test_master_relay_consumes_one_grant_and_fences_replacement_generation():
    async def check():
        relay, record, principal, current = master_fixture()
        websocket = MasterSocket()
        loop = asyncio.get_running_loop()
        handler = None
        grant = None

        def command(run, operation, payload, timeout):
            nonlocal handler, grant
            assert operation == "automation_open" and run.ref == record.ref
            assert timeout == 15
            grant = payload["relay"]
            assert (
                grant["url"]
                == "wss://master.example.test/api/v1/workers/automation/fixture-session"
            )
            assert "?" not in grant["url"]
            handler = asyncio.run_coroutine_threadsafe(
                relay.serve(
                    websocket,
                    record.session_id,
                    grant["token"],
                    record.worker_id,
                    record.worker_boot_id,
                    4,
                ),
                loop,
            )
            return {"opened": True}

        relay.coordinator.hub.command = command
        peer = await relay.open(record, principal)
        assert relay.service.dao.consumed
        await websocket.incoming.put({"type": "websocket.receive", "text": '{"id":1}'})
        assert await peer.receive_text() == '{"id":1}'
        await peer.send_text('{"id":2}')
        assert websocket.sent == ['{"id":2}']
        duplicate = MasterSocket()
        with pytest.raises(DomainError):
            await relay.serve(
                duplicate,
                record.session_id,
                grant["token"],
                record.worker_id,
                record.worker_boot_id,
                4,
            )
        assert not duplicate.accepted.is_set()
        assert not websocket.closed.is_set()
        current["generation"] = 5
        with pytest.raises(DomainError):
            relay.validate_session(record.session_id)
        await asyncio.wait_for(websocket.closed.wait(), 1)
        with pytest.raises(DomainError):
            await asyncio.wrap_future(handler)
        assert record.session_id not in relay._relays

    asyncio.run(check())


def test_wrong_worker_generation_does_not_consume_waiting_grant():
    async def check():
        relay, record, principal, _current = master_fixture()
        websocket = MasterSocket()
        loop = asyncio.get_running_loop()
        wrong = MasterSocket()
        handler = None

        def command(_run, _operation, payload, **_kwargs):
            nonlocal handler

            async def handshake():
                with pytest.raises(DomainError):
                    await relay.serve(
                        wrong,
                        record.session_id,
                        payload["relay"]["token"],
                        record.worker_id,
                        record.worker_boot_id,
                        99,
                    )
                assert not relay.service.dao.consumed
                await relay.serve(
                    websocket,
                    record.session_id,
                    payload["relay"]["token"],
                    record.worker_id,
                    record.worker_boot_id,
                    4,
                )

            handler = asyncio.run_coroutine_threadsafe(handshake(), loop)
            return {"opened": True}

        relay.coordinator.hub.command = command
        await relay.open(record, principal)
        assert not wrong.accepted.is_set()
        assert relay.service.dao.consumed
        await relay.close(record.session_id)
        await asyncio.wrap_future(handler)

    asyncio.run(check())


class WorkerSocket:
    def __init__(self):
        self.incoming = asyncio.Queue()
        self.sent = []
        self.changed = asyncio.Event()
        self.close_codes = []

    async def receive(self):
        return await self.incoming.get()

    async def send_str(self, value):
        self.sent.append(value)
        self.changed.set()

    async def close(self, code=1000):
        self.close_codes.append(code)


class WebSocketContext:
    def __init__(self, websocket):
        self.websocket = websocket

    async def __aenter__(self):
        return self.websocket

    async def __aexit__(self, *_args):
        pass


class Pipe:
    def __init__(self):
        self.incoming = asyncio.Queue()
        self.sent = []
        self.changed = asyncio.Event()
        self.closed = False

    async def receive_message(self):
        return await self.incoming.get()

    async def send_message(self, value):
        self.sent.append(value.text)
        self.changed.set()

    async def close(self):
        self.closed = True


def worker_fixture(monkeypatch):
    ref = BrowserRunRefDTO("fixture-profile", "fixture-run")
    context = {
        "profile_id": ref.profile_id,
        "worker_id": "worker-one",
        "worker_boot_id": "boot-one",
        "connection_generation": 4,
        "engine": "camoufox",
        "identity_os": "windows",
    }
    descriptor = SimpleNamespace(
        tmp_path="private-root",
        automation_endpoint="private-pipe",
        automation_runtime={"playwright_version": "1.62.0"},
    )
    run = SimpleNamespace(automation_mode=True, status=RunStatus.RUNNING)
    websocket, pipe = WorkerSocket(), Pipe()
    connect_args = []
    stops, events = [], []

    def ws_connect(url, **kwargs):
        connect_args.append((url, kwargs))
        return WebSocketContext(websocket)

    async def stop(run_ref, payload):
        stops.append((run_ref, payload))
        return {"proof": {"run_id": run_ref.run_id}}

    agent = SimpleNamespace(
        runtime=SimpleNamespace(
            ledger=SimpleNamespace(get=lambda candidate: run if candidate == ref else None),
            supervisor=SimpleNamespace(
                verified_automation_descriptor=lambda candidate: (
                    descriptor if candidate == ref else None
                )
            ),
        ),
        database=SimpleNamespace(
            run_context=lambda run_id: context if run_id == ref.run_id else None,
            update_run_context=lambda _run_id, **changes: context.update(changes),
        ),
        worker_id="worker-one",
        boot_id="boot-one",
        connection_generation=4,
        master_url="wss://master.example.test",
        _master_endpoint=lambda value, **_kwargs: value,
        _transfer_headers=lambda token, generation: {
            "Authorization": f"Bearer {token}",
            "X-Connection-Generation": str(generation),
        },
        session=SimpleNamespace(ws_connect=ws_connect),
        _run_locks=WeakValueDictionary(),
        _stop_command=stop,
        _emit_event=events.append,
    )

    async def connect(path, endpoint, validate):
        assert (path, endpoint) == ("private-root", "private-pipe")
        await validate()
        return pipe

    monkeypatch.setattr("foxprofile_ext.workers.automation.connect_private_pipe", connect)
    payload = {
        "session_id": "fixture-session",
        "relay": {
            "url": "wss://master.example.test/api/v1/workers/automation/fixture-session",
            "token": "fixture-secret-capability",
        },
    }
    return WorkerPipeRelays(agent), ref, payload, websocket, pipe, stops, events, connect_args


@pytest.mark.parametrize("loss", ["websocket", "generation", "binary", "pipe"])
def test_worker_relay_is_text_only_outbound_and_stops_only_exact_run_on_loss(monkeypatch, loss):
    async def check():
        relays, ref, payload, websocket, pipe, stops, events, args = worker_fixture(monkeypatch)
        assert relays.describe(ref)["identity_os"] == "windows"
        assert await relays.open(ref, payload) == {"opened": True}
        owned_task = relays._relays[ref.run_id].task
        assert args[0][0].startswith("wss://master.example.test/")
        assert args[0][1]["headers"]["Authorization"].startswith("Bearer ")
        assert args[0][1]["max_msg_size"] == 16 * 1024 * 1024
        assert relays._relays[ref.run_id].token == ""
        with pytest.raises(DomainError) as duplicate:
            await relays.open(ref, payload)
        assert duplicate.value.code is ErrorCode.PROFILE_BUSY
        assert stops == []
        await websocket.incoming.put(SimpleNamespace(type=aiohttp.WSMsgType.TEXT, data='{"id":1}'))
        await asyncio.wait_for(pipe.changed.wait(), 1)
        await pipe.incoming.put('{"id":2}')
        await asyncio.wait_for(websocket.changed.wait(), 1)
        assert pipe.sent == ['{"id":1}']
        assert websocket.sent == ['{"id":2}']
        if loss == "generation":
            relays.agent.connection_generation = 5
        elif loss == "pipe":
            await pipe.incoming.put(None)
        else:
            kind = aiohttp.WSMsgType.BINARY if loss == "binary" else aiohttp.WSMsgType.CLOSED
            await websocket.incoming.put(SimpleNamespace(type=kind, data=b"private-content"))
        await asyncio.wait_for(owned_task, 1)
        assert stops == [(ref, {"timeout": 5.0})]
        assert pipe.closed
        assert ref.run_id not in relays._relays
        if loss == "generation":
            assert events == []
        else:
            assert events == [{"type": "stopped", "proof": {"run_id": ref.run_id}}]
        if loss == "binary":
            assert websocket.close_codes == [1003]
        assert pipe.sent == ['{"id":1}']

    asyncio.run(check())


def test_worker_explicit_stop_closes_relay_without_recursive_stop(monkeypatch):
    async def check():
        relays, ref, payload, _websocket, pipe, stops, _events, _args = worker_fixture(monkeypatch)
        await relays.open(ref, payload)
        await relays.close_run(ref)
        assert pipe.closed
        assert stops == []
        with pytest.raises(DomainError) as failure:
            await relays.open(ref, payload)
        assert failure.value.code is ErrorCode.PROFILE_BUSY

    asyncio.run(check())


@pytest.mark.parametrize("failure", [None, "blocked", "write"])
def test_worker_owner_eof_drains_last_output_or_closes_with_error(monkeypatch, failure):
    async def check():
        relays, ref, payload, websocket, pipe, stops, events, _args = worker_fixture(monkeypatch)
        monkeypatch.setattr("foxprofile_ext.automation.transport.DRAIN_TIMEOUT_SECONDS", 0.02)

        async def send(_text):
            if failure == "write":
                raise OSError("private output failure")
            await asyncio.Event().wait()

        if failure is not None:
            websocket.send_str = send
        await relays.open(ref, payload)
        task = relays._relays[ref.run_id].task
        await pipe.incoming.put('{"id":123,"result":{"value":"complete"}}')
        await pipe.incoming.put(None)
        await asyncio.wait_for(task, 1)
        if failure is None:
            assert websocket.sent == ['{"id":123,"result":{"value":"complete"}}']
            assert websocket.close_codes == []
        else:
            assert websocket.sent == []
            assert websocket.close_codes == [1011]
        assert stops == [(ref, {"timeout": 5.0})]
        assert events == [{"type": "stopped", "proof": {"run_id": ref.run_id}}]
        assert pipe.closed
        assert ref.run_id not in relays._relays

    asyncio.run(check())


def test_lost_relay_cleanup_does_not_deadlock_with_explicit_stop_lock(monkeypatch):
    async def check():
        relays, ref, payload, websocket, _pipe, _stops, _events, _args = worker_fixture(monkeypatch)
        lock = asyncio.Lock()
        cleanup_waiting = asyncio.Event()

        async def stop(_ref, _payload):
            cleanup_waiting.set()
            async with lock:
                return {"proof": {"run_id": ref.run_id}}

        relays.agent._stop_command = stop
        await relays.open(ref, payload)
        task = relays._relays[ref.run_id].task
        async with lock:
            await websocket.incoming.put(SimpleNamespace(type=aiohttp.WSMsgType.CLOSED, data=None))
            await asyncio.wait_for(cleanup_waiting.wait(), 1)
            # An explicit Stop holds the lifecycle lock while revoking input.
            await asyncio.wait_for(relays.close_run(ref), 1)
        await asyncio.wait_for(task, 1)

    asyncio.run(check())


def test_worker_normal_control_manual_and_describe_cannot_bypass_automation_gate(tmp_path):
    ref = BrowserRunRefDTO("fixture-profile", "fixture-run")
    run = SimpleNamespace(automation_mode=True, status=RunStatus.RUNNING)
    agent = object.__new__(WorkerAgent)
    agent.database = WorkerExecutionDatabase(tmp_path / "worker.sqlite3")
    agent.database.reserve_exact(
        ref,
        "fixture-host",
        context={
            "profile_id": ref.profile_id,
            "run_id": ref.run_id,
            "worker_id": "worker-one",
            "worker_boot_id": "boot-one",
            "connection_generation": 4,
        },
    )
    with agent.database.transaction() as connection:
        connection.execute("UPDATE browser_runs SET status = 'running', automation_mode = 1")
    # No control or helper backend is installed: none may be reached.
    agent.runtime = SimpleNamespace(
        ledger=SimpleNamespace(get=lambda candidate: run if candidate == ref else None)
    )

    async def check():
        for operation in (
            agent._control_command(ref, {"action": "click", "params": {}}),
            agent._manual_open_command(ref, {}),
        ):
            with pytest.raises(DomainError) as failure:
                await operation
            assert failure.value.code is ErrorCode.PROFILE_BUSY

    asyncio.run(check())
    with pytest.raises(DomainError) as failure:
        agent._describe_command(ref)
    assert failure.value.code is ErrorCode.PROFILE_BUSY
