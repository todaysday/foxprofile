"""Bounded, correlated commands on worker-initiated control connections."""

from __future__ import annotations

import asyncio
import concurrent.futures
import contextlib
import json
import logging
import re
import threading
import time
from dataclasses import dataclass, field
from uuid import uuid4

from anyio import CancelScope

from ..errors import DomainError, ErrorCode
from ..files.contracts import FilesError

MAX_MESSAGE_BYTES = 16 * 1024 * 1024
MAX_PENDING_COMMANDS = 128
MAX_PENDING_EVENTS = 128
MAX_EVENT_WORKERS = 4
HEARTBEAT_INTERVAL_SECONDS = 10
LOSS_TIMEOUT_SECONDS = 30


def _run_inventory(values):
    if (
        not isinstance(values, list)
        or len(values) > 10000
        or any(
            not isinstance(item, dict)
            or any(
                not isinstance(item.get(key), str) or not item[key].strip() or len(item[key]) > 128
                for key in ("profile_id", "run_id")
            )
            for item in values
        )
    ):
        raise DomainError(ErrorCode.VALIDATION_ERROR)
    result = tuple((item["profile_id"], item["run_id"]) for item in values)
    if len({run_id for _, run_id in result}) != len(result):
        raise DomainError(ErrorCode.VALIDATION_ERROR)
    return result


@dataclass
class WorkerConnection:
    worker_id: str
    boot_id: str
    generation: int
    websocket: object = field(repr=False)
    loop: asyncio.AbstractEventLoop = field(repr=False)
    pending: dict = field(default_factory=dict, repr=False)
    send_lock: asyncio.Lock = field(default_factory=asyncio.Lock, repr=False)
    dropped: bool = False
    drop_task: asyncio.Task | None = field(default=None, repr=False)
    event_cursor: tuple | None = field(default=None, repr=False)


class MasterWorkerHub:
    """Private connection owner; caller authorization stays in the application.

    API use cases run in worker threads. Only this object's event loop reads or
    writes the WebSocket, so slow transfers and browser operations cannot block
    authenticated heartbeats. Connection generation fences every response.
    """

    def __init__(self, registry, *, on_disconnect=None, on_event=None):
        self.registry = registry
        self.on_disconnect = on_disconnect or (lambda *_: None)
        self.on_event = on_event or (lambda *_: None)
        self._connections: dict[str, WorkerConnection] = {}
        self._lock = threading.RLock()
        self._events: dict[tuple, tuple[WorkerConnection, concurrent.futures.Future, int]] = {}
        self._event_bytes = 0
        self._event_executor = concurrent.futures.ThreadPoolExecutor(
            max_workers=MAX_EVENT_WORKERS, thread_name_prefix="worker-event"
        )
        self._closed = False

    def connection_for(self, run, *, database_connection=None) -> WorkerConnection:
        return self._connection_for_owner(
            run.worker_id,
            run.worker_boot_id,
            run.connection_generation,
            database_connection=database_connection,
        )

    def _connection_for_owner(
        self, worker_id, boot_id, generation, *, database_connection=None
    ) -> WorkerConnection:
        self.registry.require_current_connection(
            worker_id, boot_id, generation, connection=database_connection
        )
        with self._lock:
            connection = self._connections.get(worker_id)
            if (
                connection is None
                or connection.dropped
                or (connection.boot_id, connection.generation) != (boot_id, generation)
            ):
                raise DomainError(ErrorCode.WORKER_UNAVAILABLE)
            return connection

    def command(
        self, run, operation: str, payload: dict | None = None, *, timeout=30.0, cancel=None
    ):
        connection = self.connection_for(run)
        return self._command(connection, run, operation, payload, timeout=timeout, cancel=cancel)

    def cleanup_closed_run(self, run, connection, proof):
        """Acknowledge terminal storage only; never resume an older generation."""
        if (connection.worker_id, connection.boot_id) != (run.worker_id, run.worker_boot_id):
            raise DomainError(ErrorCode.STALE_RUN)
        current = self._connection_for_owner(
            connection.worker_id, connection.boot_id, connection.generation
        )
        return self._command(
            current, run, "cleanup", {"disposition": "closed", "proof": proof}, timeout=10
        )

    def _command(self, connection, run, operation, payload, *, timeout, cancel=None):
        message = {
            "type": "command",
            "command_id": uuid4().hex,
            "worker_id": connection.worker_id,
            "boot_id": connection.boot_id,
            "connection_generation": connection.generation,
            "profile_id": run.ref.profile_id,
            "run_id": run.ref.run_id,
            "operation": operation,
            "payload": payload or {},
        }
        if len(json.dumps(message).encode()) > MAX_MESSAGE_BYTES:
            raise DomainError(ErrorCode.VALIDATION_ERROR)
        request = self._request(connection, message, timeout)
        try:
            future = asyncio.run_coroutine_threadsafe(request, connection.loop)
        except RuntimeError:
            request.close()
            raise DomainError(ErrorCode.WORKER_UNAVAILABLE) from None
        try:
            if cancel is None:
                return future.result(timeout=timeout + 1)
            deadline = time.monotonic() + timeout
            while True:
                if cancel.is_set():
                    future.cancel()
                    raise FilesError(409, "stale_run")
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    future.cancel()
                    raise FilesError(504, "transfer_timeout")
                try:
                    return future.result(timeout=min(remaining, 0.25))
                except concurrent.futures.TimeoutError:
                    if future.done():
                        raise
        except (concurrent.futures.TimeoutError, TimeoutError):
            future.cancel()
            if operation.startswith("files_"):
                raise FilesError(504, "transfer_timeout") from None
            raise DomainError(ErrorCode.WORKER_UNAVAILABLE) from None
        except (OSError, RuntimeError):
            future.cancel()
            raise DomainError(ErrorCode.WORKER_UNAVAILABLE) from None

    async def _request(self, connection, message, timeout):
        if len(connection.pending) >= MAX_PENDING_COMMANDS:
            raise DomainError(ErrorCode.WORKER_UNAVAILABLE)
        command_id = message["command_id"]
        future = concurrent.futures.Future()
        connection.pending[command_id] = (message, future)
        try:
            await self._send(connection, message)
            return await asyncio.wait_for(asyncio.wrap_future(future), timeout)
        finally:
            connection.pending.pop(command_id, None)
            future.cancel()

    async def _send(self, connection, message):
        async with connection.send_lock:
            await asyncio.wait_for(connection.websocket.send_json(message), 10)

    async def _result(self, connection, message):
        pending = connection.pending.get(message.get("command_id"))
        if pending is None:
            return
        request, future = pending
        if future.done() or any(
            message.get(key) != request[key]
            for key in ("worker_id", "boot_id", "connection_generation", "profile_id", "run_id")
        ):
            return
        # A timeout or disconnect can settle the request while its owner check waits.
        with contextlib.suppress(asyncio.InvalidStateError, concurrent.futures.InvalidStateError):
            await asyncio.to_thread(self._publish_result, connection, message, future)

    def _publish_result(self, connection, message, future):
        try:
            # Acquire the durable guard before the short pointer lock so an unrelated
            # SQLite writer cannot block the WebSocket event loop through either lock.
            with (
                self.registry.connection_guard(
                    connection.worker_id, connection.boot_id, connection.generation
                ),
                self._lock,
            ):
                if (
                    connection.dropped
                    or self._connections.get(connection.worker_id) is not connection
                ):
                    raise DomainError(ErrorCode.STALE_RUN)
                if message.get("ok") is True:
                    future.set_result(message.get("result"))
                else:
                    code = message.get("error_code")
                    status = message.get("error_status")
                    pending = connection.pending.get(message.get("command_id"))
                    if (
                        pending is not None
                        and pending[0]["operation"].startswith("files_")
                        and type(status) is int
                        and 400 <= status <= 599
                        and isinstance(code, str)
                        and re.fullmatch(r"[a-z][a-z0-9_]{0,63}", code)
                    ):
                        future.set_exception(FilesError(status, code))
                        return
                    try:
                        code = ErrorCode(code)
                    except (TypeError, ValueError):
                        code = ErrorCode.WORKER_UNAVAILABLE
                    future.set_exception(DomainError(code))
        except DomainError as error:
            future.set_exception(error)

    def _dispatch_events(self, connection, message):
        """Reconcile bounded exact-run events without occupying the WSS reader.

        A stop proof can wait for Files cancellation acknowledgments on this same
        connection. Heartbeat inventories retry work omitted while the queue is full.
        The dedicated pool keeps that wait out of the heartbeat/result executor.
        """
        envelope = {
            "worker_id": connection.worker_id,
            "boot_id": connection.boot_id,
            "connection_generation": connection.generation,
        }
        inventory = message.get("type") == "heartbeat"
        running = message.get("running_runs", []) if inventory else []
        if message.get("type") == "event" and message.get("event") == "running":
            running = [message]
        events = []
        for profile_id, run_id in _run_inventory(running):
            key = (
                "running",
                connection.worker_id,
                connection.boot_id,
                connection.generation,
                profile_id,
                run_id,
            )
            event = {
                "type": "event",
                "event": "running",
                **envelope,
                "profile_id": profile_id,
                "run_id": run_id,
            }
            events.append((key, event))
        proofs = message.get("stopped_runs", [])
        if message.get("type") == "stopped":
            proofs = [message.get("proof")]
        if not isinstance(proofs, list) or len(proofs) > 10000:
            proofs = []
        for proof in proofs:
            if not isinstance(proof, dict):
                continue
            owner = tuple(
                proof.get(name) for name in ("worker_id", "worker_boot_id", "profile_id", "run_id")
            )
            generation = proof.get("connection_generation")
            if (
                any(
                    not isinstance(value, str) or not value.strip() or len(value) > 128
                    for value in owner
                )
                or type(generation) is not int
                or generation < 1
                or owner[:2] != (connection.worker_id, connection.boot_id)
            ):
                continue
            key = ("stopped", owner[0], owner[1], generation, owner[2], owner[3])
            events.append((key, {"type": "stopped", **envelope, "proof": proof}))
        start = 0
        if inventory:
            start = next(
                (index for index, (key, _) in enumerate(events) if key == connection.event_cursor),
                0,
            )
        for offset in range(len(events)):
            key, event = events[(start + offset) % len(events)]
            if not self._dispatch_event(connection, key, event):
                if inventory:
                    # Resume at the first omitted entry, then wrap to retry any
                    # unacknowledged prefix without retaining another event queue.
                    connection.event_cursor = key
                return
        if inventory:
            connection.event_cursor = None

    def _dispatch_event(self, connection, key, message):
        size = len(json.dumps(message).encode())
        with self._lock:
            if (
                self._closed
                or connection.dropped
                or self._connections.get(connection.worker_id) is not connection
            ):
                return False
            if key in self._events:
                return True
            if (
                len(self._events) >= MAX_PENDING_EVENTS
                or self._event_bytes + size > MAX_MESSAGE_BYTES
            ):
                return False
            future = self._event_executor.submit(self._publish_event, connection, message)
            self._events[key] = (connection, future, size)
            self._event_bytes += size
            future.add_done_callback(lambda done: self._event_done(key, done))
        return True

    def _publish_event(self, connection, message):
        # A queued event must reacquire current durable authority when it starts.
        # Release that short guard before a callback can wait on Files or a command.
        current = self._connection_for_owner(
            connection.worker_id, connection.boot_id, connection.generation
        )
        with self._lock:
            if (
                self._closed
                or connection.dropped
                or current is not connection
                or self._connections.get(connection.worker_id) is not connection
            ):
                return
        self.on_event(connection, message)

    def _event_done(self, key, future):
        error = None if future.cancelled() else future.exception()
        with self._lock:
            pending = self._events.get(key)
            if pending is not None and pending[1] is future:
                self._event_bytes -= pending[2]
                self._events.pop(key)
        if error is not None and not isinstance(
            error, (DomainError, ValueError, TypeError, KeyError, OSError)
        ):
            logging.getLogger(__name__).warning(
                "Worker event reconciliation failed (%s)", type(error).__name__
            )

    async def serve(self, websocket, credential: str):
        from .metrics import NodeMetrics

        connection = None
        await websocket.accept()
        try:
            hello = await self._receive(websocket, 10, max_bytes=65536)
            if hello.get("type") != "hello":
                raise DomainError(ErrorCode.AUTH_REQUIRED)
            worker = await asyncio.to_thread(
                self.registry.register,
                hello.get("worker_id"),
                credential,
                hello.get("boot_id"),
                hello.get("manifest_digest"),
                hello.get("preflight_ok") is True,
            )
            connection = WorkerConnection(
                worker.worker_id,
                worker.boot_id,
                worker.connection_generation,
                websocket,
                asyncio.get_running_loop(),
            )
            with self._lock:
                previous = self._connections.get(worker.worker_id)
                self._connections[worker.worker_id] = connection
            if previous is not None:
                await self._drop(previous)
            await self._send(
                connection,
                {
                    "type": "welcome",
                    "worker_id": worker.worker_id,
                    "connection_generation": worker.connection_generation,
                    "heartbeat_interval": HEARTBEAT_INTERVAL_SECONDS,
                    "loss_timeout": LOSS_TIMEOUT_SECONDS,
                },
            )
            heartbeat_deadline = connection.loop.time() + LOSS_TIMEOUT_SECONDS
            while True:
                message = await self._receive(
                    websocket, max(0, heartbeat_deadline - connection.loop.time())
                )
                if any(
                    message.get(key) != expected
                    for key, expected in (
                        ("worker_id", connection.worker_id),
                        ("boot_id", connection.boot_id),
                        ("connection_generation", connection.generation),
                    )
                ):
                    raise DomainError(ErrorCode.STALE_RUN)
                with self._lock:
                    if self._connections.get(connection.worker_id) is not connection:
                        raise DomainError(ErrorCode.STALE_RUN)
                kind = message.get("type")
                if kind == "heartbeat":
                    sample = message["metrics"]
                    metrics = NodeMetrics.from_report(**sample) if sample is not None else None
                    inventory = message["active_runs"]
                    active = _run_inventory(inventory) if inventory is not None else None
                    accounted = _run_inventory(message.get("memory_accounted_runs", []))
                    running = _run_inventory(message.get("running_runs", []))
                    if (
                        (metrics is not None and active is None)
                        or not set(accounted).issubset(active or ())
                        or not set(running).issubset(active or ())
                    ):
                        raise DomainError(ErrorCode.VALIDATION_ERROR)
                    await asyncio.to_thread(
                        self.registry.heartbeat,
                        connection.worker_id,
                        connection.boot_id,
                        connection.generation,
                        metrics,
                        tuple(run_id for _, run_id in active) if active is not None else None,
                        memory_accounted_run_ids=tuple(run_id for _, run_id in accounted),
                    )
                    heartbeat_deadline = connection.loop.time() + LOSS_TIMEOUT_SECONDS
                    await self._send(
                        connection,
                        {
                            "type": "heartbeat_ack",
                            "worker_id": connection.worker_id,
                            "boot_id": connection.boot_id,
                            "connection_generation": connection.generation,
                        },
                    )
                    self._dispatch_events(connection, message)
                elif kind == "result":
                    await self._result(connection, message)
                elif kind in {"stopped", "event"}:
                    self._dispatch_events(connection, message)
                else:
                    raise DomainError(ErrorCode.VALIDATION_ERROR)
        except (DomainError, ValueError, TypeError, KeyError, TimeoutError, OSError):
            pass
        finally:
            if connection is not None:
                with CancelScope(shield=True):
                    await self._drop(connection)
            with contextlib.suppress(Exception):
                await websocket.close(code=1008)

    @staticmethod
    async def _receive(websocket, timeout, *, max_bytes=MAX_MESSAGE_BYTES):
        from starlette.websockets import WebSocketDisconnect

        try:
            text = await asyncio.wait_for(websocket.receive_text(), timeout)
        except WebSocketDisconnect:
            raise OSError("Worker disconnected") from None
        if len(text.encode()) > max_bytes:
            raise DomainError(ErrorCode.VALIDATION_ERROR)
        value = json.loads(text)
        if not isinstance(value, dict):
            raise DomainError(ErrorCode.VALIDATION_ERROR)
        return value

    async def _drop(self, connection):
        if connection.drop_task is None:
            connection.drop_task = asyncio.create_task(self._drop_connection(connection))
        try:
            await asyncio.shield(connection.drop_task)
        except asyncio.CancelledError:
            # Cancelling an async wrapper cannot stop its reconciliation thread.
            # Every teardown caller joins the same owned cleanup before leaving.
            with CancelScope(shield=True):
                while not connection.drop_task.done():
                    with contextlib.suppress(asyncio.CancelledError):
                        await asyncio.shield(connection.drop_task)
            with contextlib.suppress(Exception):
                connection.drop_task.result()
            raise

    async def _drop_connection(self, connection):
        with self._lock:
            if connection.dropped:
                return
            connection.dropped = True
            if self._connections.get(connection.worker_id) is connection:
                self._connections.pop(connection.worker_id, None)
        for _, future in tuple(connection.pending.values()):
            with contextlib.suppress(concurrent.futures.InvalidStateError):
                future.set_exception(DomainError(ErrorCode.WORKER_UNAVAILABLE))
        try:
            await asyncio.to_thread(
                self.registry.disconnect,
                connection.worker_id,
                connection.boot_id,
                connection.generation,
            )
            await asyncio.to_thread(self.on_disconnect, connection)
        finally:
            with self._lock:
                events = tuple(
                    future for owner, future, _ in self._events.values() if owner is connection
                )
            for future in events:
                future.cancel()
            if events:
                await asyncio.gather(
                    *(asyncio.wrap_future(future) for future in events), return_exceptions=True
                )
            with contextlib.suppress(Exception):
                await connection.websocket.close(code=1012)

    def disconnect(self, worker_id):
        with self._lock:
            connection = self._connections.get(worker_id)
        if connection:
            asyncio.run_coroutine_threadsafe(self._drop(connection), connection.loop)

    def shutdown(self):
        with self._lock:
            self._closed = True
            ids = tuple(self._connections)
        for worker_id in ids:
            self.disconnect(worker_id)
        self._event_executor.shutdown(wait=False, cancel_futures=True)
