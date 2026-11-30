"""Exact-generation outbound Playwright relay, separate from control and RFB channels."""

from __future__ import annotations

import asyncio
import contextlib
import re
import threading
from dataclasses import dataclass, field

from anyio import CancelScope

from ..automation.transport import (
    MAX_MESSAGE_BYTES,
    VALIDATION_INTERVAL,
    AiohttpPeer,
    TransportError,
    WebSocketPeer,
    bridge_text,
    connect_private_pipe,
)
from ..errors import DomainError, ErrorCode
from ..storage.capacity import RunStatus


def _owner(record):
    return (
        record.ref.profile_id,
        record.ref.run_id,
        record.worker_id,
        record.worker_boot_id,
        record.connection_generation,
    )


@dataclass(repr=False)
class _MasterRelay:
    record: object
    principal: object
    run: object
    loop: asyncio.AbstractEventLoop
    connected: asyncio.Event = field(default_factory=asyncio.Event)
    closed: asyncio.Event = field(default_factory=asyncio.Event)
    websocket: object | None = None
    consumed: bool = False


class WorkerAutomationRelay:
    """Bind a one-use durable capability to the waiting service client's exact run."""

    def __init__(self, service, coordinator):
        self.service = service
        self.coordinator = coordinator
        self._relays: dict[str, _MasterRelay] = {}
        self._lock = threading.RLock()

    def _validate(self, relay):
        current = self.service.validate_attached(relay.principal, relay.record.session_id)
        if (
            relay.closed.is_set()
            or current.session_id != relay.record.session_id
            or current.owner != relay.record.owner
        ):
            raise DomainError(ErrorCode.STALE_RUN)

    def validate_session(self, session_id):
        with self._lock:
            relay = self._relays.get(session_id)
        if relay is None:
            raise DomainError(ErrorCode.STALE_RUN)
        self._validate(relay)
        with self._lock:
            if self._relays.get(session_id) is not relay or relay.closed.is_set():
                raise DomainError(ErrorCode.STALE_RUN)

    async def open(self, record, principal):
        run = await asyncio.to_thread(self.coordinator.ledger.get, record.ref)
        if run is None or run.worker_id is None or _owner(run) != _owner(record):
            raise DomainError(ErrorCode.STALE_RUN)
        relay = _MasterRelay(record, principal, run, asyncio.get_running_loop())
        await asyncio.to_thread(self._validate, relay)
        with self._lock:
            if record.session_id in self._relays:
                raise DomainError(ErrorCode.PROFILE_BUSY)
            self._relays[record.session_id] = relay
        try:
            token = await asyncio.to_thread(
                self.service.dao.issue_grant, record.session_id, record, ttl=30
            )
            public_url = self.coordinator.public_url
            if not public_url.startswith("https://"):
                raise DomainError(ErrorCode.RUNTIME_INCOMPATIBLE)
            url = public_url.replace("https://", "wss://", 1).rstrip("/")
            await asyncio.to_thread(
                self.coordinator.hub.command,
                run,
                "automation_open",
                {
                    "session_id": record.session_id,
                    "relay": {
                        "url": f"{url}/api/v1/workers/automation/{record.session_id}",
                        "token": token,
                    },
                },
                timeout=15,
            )
            await asyncio.wait_for(relay.connected.wait(), 10)
            await asyncio.to_thread(self._validate, relay)
            if relay.websocket is None:
                raise DomainError(ErrorCode.WORKER_UNAVAILABLE)
            return WebSocketPeer(relay.websocket)
        except BaseException:
            await self.close(record.session_id)
            raise

    async def serve(self, websocket, session_id, token, worker_id, worker_boot_id, generation):
        with self._lock:
            relay = self._relays.get(session_id)
            if (
                relay is None
                or relay.consumed
                or relay.loop is not asyncio.get_running_loop()
                or (worker_id, worker_boot_id, generation) != _owner(relay.record)[2:]
            ):
                raise DomainError(ErrorCode.FORBIDDEN_OR_NOT_FOUND)
        await asyncio.to_thread(self._validate, relay)
        consumed = await asyncio.to_thread(
            self.service.dao.consume_grant,
            token,
            session_id,
            worker_id,
            worker_boot_id,
            generation,
        )
        if not consumed:
            raise DomainError(ErrorCode.FORBIDDEN_OR_NOT_FOUND)
        with self._lock:
            if self._relays.get(session_id) is not relay or relay.consumed:
                raise DomainError(ErrorCode.FORBIDDEN_OR_NOT_FOUND)
            relay.consumed = True
        try:
            await asyncio.to_thread(self._validate, relay)
            await websocket.accept()
            relay.websocket = websocket
            relay.connected.set()
            # The service route owns this socket's one reader and writer. This
            # handler keeps its ASGI lifetime and fences idle generation loss.
            while not relay.closed.is_set():
                with contextlib.suppress(TimeoutError):
                    await asyncio.wait_for(relay.closed.wait(), VALIDATION_INTERVAL)
                if not relay.closed.is_set():
                    await asyncio.to_thread(self._validate, relay)
        finally:
            with CancelScope(shield=True):
                await self.close(session_id)
                with contextlib.suppress(Exception):
                    await asyncio.wait_for(websocket.close(code=1000), 5)

    async def close(self, session_id):
        with self._lock:
            relay = self._relays.pop(session_id, None)
        if relay is not None:
            relay.closed.set()
            relay.connected.set()
            if relay.websocket is not None:
                with contextlib.suppress(Exception):
                    await asyncio.wait_for(relay.websocket.close(code=1000), 5)

    def revoke(self, session_id):
        """Called by lifecycle threads; only this route's event loop touches its socket."""
        with self._lock:
            relay = self._relays.get(session_id)
        if relay is not None:
            with contextlib.suppress(RuntimeError):
                asyncio.run_coroutine_threadsafe(self.close(session_id), relay.loop)


@dataclass(repr=False)
class _WorkerRelay:
    session_id: str
    ref: object
    generation: int
    descriptor: object
    url: str
    token: str = field(repr=False)
    connected: asyncio.Event = field(default_factory=asyncio.Event)
    task: asyncio.Task | None = None
    closing: bool = False


class WorkerPipeRelays:
    """One never-reconnected outbound WSS/pipe bridge for an automation run."""

    def __init__(self, agent):
        self.agent = agent
        self._relays: dict[str, _WorkerRelay] = {}

    def descriptor(self, ref):
        run = self.agent.runtime.ledger.get(ref)
        context = self.agent.database.run_context(ref.run_id)
        if (
            run is None
            or not getattr(run, "automation_mode", False)
            or run.status is not RunStatus.RUNNING
            or context is None
            or context.get("profile_id") != ref.profile_id
            or context.get("worker_id") != self.agent.worker_id
            or context.get("worker_boot_id") != self.agent.boot_id
            or context.get("connection_generation") != self.agent.connection_generation
            or context.get("engine") != "camoufox"
        ):
            raise DomainError(ErrorCode.STALE_RUN)
        descriptor = self.agent.runtime.supervisor.verified_automation_descriptor(ref)
        if descriptor is None:
            raise DomainError(ErrorCode.RUNTIME_INCOMPATIBLE)
        return descriptor

    def describe(self, ref):
        descriptor = self.descriptor(ref)
        context = self.agent.database.run_context(ref.run_id)
        identity_os = context.get("identity_os")
        if identity_os not in {"linux", "windows", "macos"}:
            raise DomainError(ErrorCode.RUNTIME_INCOMPATIBLE)
        return {
            "runtime": descriptor.automation_runtime,
            "identity_os": identity_os,
            "pipe_ready": True,
        }

    def _validate(self, relay):
        if relay.closing or self.agent.connection_generation != relay.generation:
            raise DomainError(ErrorCode.STALE_RUN)
        if self.descriptor(relay.ref) != relay.descriptor:
            raise DomainError(ErrorCode.STALE_RUN)

    async def open(self, ref, payload):
        session_id = payload.get("session_id")
        grant = payload.get("relay")
        if (
            not isinstance(session_id, str)
            or not re.fullmatch(r"[A-Za-z0-9_-]{8,128}", session_id)
            or not isinstance(grant, dict)
            or set(grant) != {"url", "token"}
            or not isinstance(grant["token"], str)
            or not 16 <= len(grant["token"]) <= 512
        ):
            raise DomainError(ErrorCode.VALIDATION_ERROR)
        endpoint = self.agent._master_endpoint(grant["url"], web_socket=True)
        if endpoint != f"{self.agent.master_url}/api/v1/workers/automation/{session_id}":
            raise DomainError(ErrorCode.VALIDATION_ERROR)
        lock = self.agent._run_locks.setdefault(ref.run_id, asyncio.Lock())
        async with lock:
            descriptor = await asyncio.to_thread(self.descriptor, ref)
            context = self.agent.database.run_context(ref.run_id)
            # Persist the first attach. Process-local task loss never authorizes a
            # reconnect to this same browser, even on the same control generation.
            if context.get("automation_attached") is not None or ref.run_id in self._relays:
                raise DomainError(ErrorCode.PROFILE_BUSY)
            self.agent.database.update_run_context(ref.run_id, automation_attached=session_id)
            relay = _WorkerRelay(
                session_id,
                ref,
                self.agent.connection_generation,
                descriptor,
                endpoint,
                grant["token"],
            )
            self._relays[ref.run_id] = relay
            relay.task = asyncio.create_task(self._serve(relay))
        connected = asyncio.create_task(relay.connected.wait())
        try:
            done, _pending = await asyncio.wait(
                (relay.task, connected), timeout=10, return_when=asyncio.FIRST_COMPLETED
            )
            if relay.task in done:
                relay.task.result()
                raise DomainError(ErrorCode.WORKER_UNAVAILABLE)
            if connected not in done:
                raise DomainError(ErrorCode.WORKER_UNAVAILABLE)
            await asyncio.to_thread(self._validate, relay)
            return {"opened": True}
        except BaseException:
            await self.close_run(ref)
            raise
        finally:
            connected.cancel()
            await asyncio.gather(connected, return_exceptions=True)

    async def _serve(self, relay):
        pipe = None
        try:

            async def validate():
                await asyncio.to_thread(self._validate, relay)

            pipe = await connect_private_pipe(
                relay.descriptor.tmp_path, relay.descriptor.automation_endpoint, validate
            )
            async with self.agent.session.ws_connect(
                relay.url,
                headers=self.agent._transfer_headers(relay.token, relay.generation),
                heartbeat=10,
                max_msg_size=MAX_MESSAGE_BYTES,
                autoping=True,
                autoclose=True,
            ) as websocket:
                relay.token = ""
                await validate()
                relay.connected.set()
                try:
                    await bridge_text(AiohttpPeer(websocket), pipe, validate)
                except TransportError as error:
                    with contextlib.suppress(Exception):
                        await asyncio.wait_for(websocket.close(code=error.close_code), 5)
                    raise
                except DomainError:
                    with contextlib.suppress(Exception):
                        await asyncio.wait_for(websocket.close(code=1008), 5)
                    raise
                except (OSError, RuntimeError, TimeoutError):
                    with contextlib.suppress(Exception):
                        await asyncio.wait_for(websocket.close(code=1011), 5)
                    raise
        except (TransportError, DomainError, OSError, RuntimeError, TimeoutError):
            # Transport frames and private owner paths must never enter logs.
            pass
        finally:
            with CancelScope(shield=True):
                if pipe is not None:
                    await pipe.close()
                # Detach the data task before acquiring the run's stop lock.
                # A simultaneous explicit Stop may hold that lock while closing
                # relays; it must never join a relay waiting for the same lock.
                self._relays.pop(relay.ref.run_id, None)
                if not relay.closing:
                    relay.closing = True
                    # Same clean stop/save path as a Master stop command. A lost
                    # generation cannot publish new proof; existing watchdog
                    # and recovery retain its ownership until acknowledged.
                    with contextlib.suppress(Exception):
                        result = await self.agent._stop_command(relay.ref, {"timeout": 5.0})
                        if self.agent.connection_generation == relay.generation and result.get(
                            "proof"
                        ):
                            self.agent._emit_event({"type": "stopped", "proof": result["proof"]})

    async def close_run(self, ref):
        relay = self._relays.pop(ref.run_id, None)
        if relay is None or relay.ref != ref:
            return
        relay.closing = True
        if relay.task is not None and relay.task is not asyncio.current_task():
            relay.task.cancel()
            await asyncio.gather(relay.task, return_exceptions=True)

    async def close_all(self):
        for relay in tuple(self._relays.values()):
            await self.close_run(relay.ref)
