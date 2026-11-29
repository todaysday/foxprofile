"""Bounded Playwright Text/NUL transport over an exact run's private Unix pipe."""

from __future__ import annotations

import asyncio
import contextlib
import json
import os
import socket
import stat
from collections import deque
from contextlib import contextmanager
from dataclasses import dataclass, field

from .owner import validate_endpoint
from .runtime import RuntimeUnavailable

MAX_MESSAGE_BYTES = 16 * 1024 * 1024
READ_CHUNK_BYTES = 65536
VALIDATION_INTERVAL = 0.25


class TransportError(Exception):
    """Public-safe transport failure; never attach a payload or owner pathname."""

    def __init__(self, message="Automation transport is unavailable.", *, close_code=1008):
        self.close_code = close_code
        super().__init__(message)


def _invalid_constant(_value):
    raise ValueError("Non-JSON number")


def encode_message(text, *, limit=MAX_MESSAGE_BYTES):
    """Validate a complete protocol message before writing any of its bytes."""
    if not isinstance(text, str) or "\0" in text:
        raise TransportError("Automation transport requires JSON Text messages.", close_code=1003)
    try:
        data = text.encode("utf-8")
        if len(data) > limit:
            raise TransportError("Automation message exceeds the transport limit.", close_code=1009)
        value = json.loads(text, parse_constant=_invalid_constant)
        if not isinstance(value, dict):
            raise ValueError("Protocol record must be an object")
    except (UnicodeError, ValueError, RecursionError):
        raise TransportError(
            "Automation transport requires JSON Text messages.", close_code=1003
        ) from None
    return data


class NulDecoder:
    """Incrementally decode NUL-delimited JSON, independent of stream read boundaries."""

    def __init__(self, *, limit=MAX_MESSAGE_BYTES):
        self.limit = limit
        self.pending = bytearray()

    def feed(self, chunk):
        if not isinstance(chunk, bytes):
            raise TransportError()
        offset = 0
        while offset < len(chunk):
            end = chunk.find(b"\0", offset)
            stop = len(chunk) if end < 0 else end
            if len(self.pending) + stop - offset > self.limit:
                raise TransportError(
                    "Automation message exceeds the transport limit.", close_code=1009
                )
            self.pending.extend(chunk[offset:stop])
            if end < 0:
                return
            try:
                text = self.pending.decode("utf-8")
            except UnicodeError:
                raise TransportError(
                    "Automation pipe contains invalid JSON.", close_code=1003
                ) from None
            self.pending.clear()
            encode_message(text, limit=self.limit)
            yield text
            offset = end + 1

    def finish(self):
        if self.pending:
            raise TransportError("Automation pipe ended within a message.", close_code=1003)


def _identity(info):
    return info.st_dev, info.st_ino, info.st_uid, info.st_mode


def _private_directory(info):
    if (
        not stat.S_ISDIR(info.st_mode)
        or stat.S_IMODE(info.st_mode) != 0o700
        or info.st_uid != os.getuid()
    ):
        raise TransportError()


@dataclass(repr=False)
class PinnedPipe:
    root_path: str
    root_fd: int
    parent_fd: int
    basename: str
    root_identity: tuple
    socket_identity: tuple
    alias: str

    def verify(self):
        root = os.stat(self.root_path, follow_symlinks=False)
        if _identity(root) != self.root_identity:
            raise TransportError()
        _private_directory(os.fstat(self.root_fd))
        parent = os.fstat(self.parent_fd)
        _private_directory(parent)
        proc_parent = os.stat(f"/proc/self/fd/{self.parent_fd}")
        if _identity(proc_parent) != _identity(parent):
            raise TransportError()
        current = os.stat(self.basename, dir_fd=self.parent_fd, follow_symlinks=False)
        if _identity(current) != self.socket_identity or not stat.S_ISSOCK(current.st_mode):
            raise TransportError()


@contextmanager
def pin_private_socket(private_tmp_path, endpoint):
    """Pin directory FDs, reject symlinks, and keep sun_path independent of host depth."""
    opened = []
    try:
        parts = validate_endpoint(endpoint)
        root_path = os.fspath(private_tmp_path)
        if not isinstance(root_path, str) or not root_path.startswith("/"):
            raise TransportError()
        root_parts = root_path[1:].split("/")
        if any(part in {"", ".", ".."} for part in root_parts) or "\0" in root_path:
            raise TransportError()
        flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC
        parent = os.open("/", flags)
        opened.append(parent)
        for part in root_parts:
            next_fd = os.open(part, flags, dir_fd=parent)
            opened.append(next_fd)
            parent = next_fd
        root_fd = parent
        root_info = os.fstat(root_fd)
        _private_directory(root_info)
        for part in parts[:-1]:
            parent = os.open(part, flags, dir_fd=parent)
            opened.append(parent)
            _private_directory(os.fstat(parent))
        basename = parts[-1]
        info = os.stat(basename, dir_fd=parent, follow_symlinks=False)
        if (
            not stat.S_ISSOCK(info.st_mode)
            or info.st_uid != os.getuid()
            or stat.S_IMODE(info.st_mode) & 0o077
        ):
            raise TransportError()
        alias = f"/proc/self/fd/{parent}/{basename}"
        # Linux sockaddr_un.sun_path includes the final NUL.
        if len(os.fsencode(alias)) >= 108:
            raise TransportError()
        pinned = PinnedPipe(
            root_path, root_fd, parent, basename, _identity(root_info), _identity(info), alias
        )
        pinned.verify()
        yield pinned
    except (OSError, TypeError, ValueError, AttributeError, RuntimeUnavailable):
        raise TransportError() from None
    finally:
        for fd in reversed(opened):
            with contextlib.suppress(OSError):
                os.close(fd)


async def connect_private_pipe(private_tmp_path, endpoint, validate):
    """Connect only while the same owner and socket remain verified; never fall back to TCP."""
    peer = None
    try:
        await validate()
        with pin_private_socket(private_tmp_path, endpoint) as pinned:
            await validate()
            pinned.verify()
            peer = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            peer.setblocking(False)
            await asyncio.wait_for(asyncio.get_running_loop().sock_connect(peer, pinned.alias), 5)
            pinned.verify()
            await validate()
        return PipePeer(peer)
    except BaseException as error:
        if peer is not None:
            peer.close()
        if isinstance(error, (OSError, TimeoutError)):
            raise TransportError() from None
        raise


class PipePeer:
    def __init__(self, sock):
        self.socket = sock
        self.decoder = NulDecoder()
        self.records = iter(())

    async def receive_text(self):
        while True:
            value = next(self.records, None)
            if value is not None:
                return value
            data = await asyncio.get_running_loop().sock_recv(self.socket, READ_CHUNK_BYTES)
            if not data:
                self.decoder.finish()
                return None
            self.records = self.decoder.feed(data)

    async def send_text(self, value):
        data = encode_message(value)
        await asyncio.get_running_loop().sock_sendall(self.socket, data + b"\0")

    async def close(self):
        self.socket.close()


class WebSocketPeer:
    """Starlette WebSocket adapter with explicit binary rejection."""

    def __init__(self, websocket):
        self.websocket = websocket

    async def receive_text(self):
        message = await self.websocket.receive()
        if message["type"] == "websocket.disconnect":
            _check_close_code(message.get("code", 1000))
            return None
        if message["type"] != "websocket.receive" or message.get("bytes") is not None:
            raise TransportError("Automation transport requires Text messages.", close_code=1003)
        value = message.get("text")
        encode_message(value)
        return value

    async def send_text(self, value):
        await self.websocket.send_text(value)


class AiohttpPeer:
    """Worker outbound WebSocket adapter; application frames are Text only."""

    def __init__(self, websocket):
        self.websocket = websocket

    async def receive_text(self):
        import aiohttp

        message = await self.websocket.receive()
        if message.type in {
            aiohttp.WSMsgType.CLOSE,
            aiohttp.WSMsgType.CLOSED,
            aiohttp.WSMsgType.CLOSING,
        }:
            _check_close_code(message.data if isinstance(message.data, int) else 1000)
            return None
        if message.type is not aiohttp.WSMsgType.TEXT:
            raise TransportError("Automation transport requires Text messages.", close_code=1003)
        encode_message(message.data)
        return message.data

    async def send_text(self, value):
        await self.websocket.send_str(value)


def _check_close_code(code):
    if code not in {1000, 1001}:
        safe_code = code if code in {1003, 1008, 1009, 1011} else 1011
        raise TransportError("Automation transport closed with an error.", close_code=safe_code)


@dataclass
class MessageQueue:
    """Bound both bytes and item count; producers wait instead of dropping frames."""

    byte_limit: int = MAX_MESSAGE_BYTES
    item_limit: int = 64
    _items: deque = field(default_factory=deque, repr=False)
    _bytes: int = 0
    _condition: asyncio.Condition = field(default_factory=asyncio.Condition, repr=False)

    async def put(self, text):
        size = len(encode_message(text, limit=min(self.byte_limit, MAX_MESSAGE_BYTES)))
        async with self._condition:
            await self._condition.wait_for(
                lambda: self._bytes + size <= self.byte_limit and len(self._items) < self.item_limit
            )
            self._items.append((text, size))
            self._bytes += size
            self._condition.notify_all()

    async def get(self):
        async with self._condition:
            await self._condition.wait_for(lambda: bool(self._items))
            text, size = self._items.popleft()
            self._bytes -= size
            self._condition.notify_all()
            return text


async def bridge_text(left, right, validate):
    """Full duplex with a finite byte queue per direction and idle authority checks."""

    async def receive(source, queue):
        while True:
            value = await source.receive_text()
            if value is None:
                return
            encode_message(value)
            await validate()
            await queue.put(value)

    async def send(queue, destination):
        while True:
            value = await queue.get()
            await validate()
            await destination.send_text(value)

    async def idle():
        while True:
            await asyncio.sleep(VALIDATION_INTERVAL)
            await validate()

    outgoing, incoming = MessageQueue(), MessageQueue()
    tasks = [
        asyncio.create_task(receive(left, outgoing)),
        asyncio.create_task(send(outgoing, right)),
        asyncio.create_task(receive(right, incoming)),
        asyncio.create_task(send(incoming, left)),
        asyncio.create_task(idle()),
    ]
    try:
        done, _pending = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        for task in done:
            task.result()
    finally:
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
