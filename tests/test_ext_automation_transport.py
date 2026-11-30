"""Offline raw transport, path confinement, backpressure and gateway ownership checks."""

from __future__ import annotations

import asyncio
import errno
import json
import os
import socket
import sys
import threading
from dataclasses import FrozenInstanceError
from types import SimpleNamespace

import pytest

from foxprofile_ext.automation.gateway import AutomationGateway, service_principal
from foxprofile_ext.automation.transport import (
    MAX_MESSAGE_BYTES,
    AiohttpPeer,
    MessageQueue,
    NulDecoder,
    PipePeer,
    ProtocolMessage,
    TransportError,
    WebSocketPeer,
    bridge_text,
    connect_private_pipe,
    encode_message,
    pin_private_socket,
)
from foxprofile_ext.dto import BrowserRunRefDTO, PrincipalDTO, PrincipalKind
from foxprofile_ext.errors import DomainError, ErrorCode


def test_fragmented_utf8_and_coalesced_records_preserve_exact_text():
    messages = ['{"id":1,"text":"Привет 🌴"}', '{ "id": 2, "value": true }', "{}"]
    wire = b"\0".join(item.encode() for item in messages) + b"\0"
    for split in range(len(wire) + 1):
        decoder = NulDecoder()
        result = [*decoder.feed(wire[:split]), *decoder.feed(wire[split:])]
        assert [item.text for item in result] == messages
        decoder.finish()


@pytest.mark.parametrize(
    "value", [b"{}", "[]", "1", "null", "", "{", "{}\0{}", '{"x":NaN}', '{"x":"\ud800"}']
)
def test_non_protocol_text_is_rejected_before_any_write(value):
    with pytest.raises(TransportError):
        encode_message(value)


def test_nul_decoder_enforces_limit_before_terminator_and_rejects_truncation():
    decoder = NulDecoder(limit=8)
    assert list(decoder.feed(b'{"x":"')) == []
    with pytest.raises(TransportError, match="limit") as error:
        list(decoder.feed(b"abcdef"))
    assert error.value.close_code == 1009
    assert len(decoder.pending) <= 8
    decoder = NulDecoder()
    list(decoder.feed(b'{"id":1}'))
    with pytest.raises(TransportError, match="within a message"):
        decoder.finish()
    with pytest.raises(TransportError):
        list(NulDecoder().feed(b'{"x":"\xff"}\0'))


def test_message_limit_is_exact_and_error_never_echoes_payload():
    text = json.dumps({"secret": "x" * 20})
    assert encode_message(text, limit=len(text)) == text.encode()
    with pytest.raises(TransportError) as failure:
        encode_message(text, limit=len(text) - 1)
    assert "secret" not in str(failure.value)
    assert MAX_MESSAGE_BYTES == 16 * 1024 * 1024


def test_queue_propagates_backpressure_and_preserves_order():
    async def check():
        queue = MessageQueue(byte_limit=16, item_limit=1)
        await queue.put('{"id":1}')
        waiting = asyncio.create_task(queue.put('{"id":2}'))
        await asyncio.sleep(0)
        assert not waiting.done()
        assert queue._bytes == 8
        assert (await queue.get()).text == '{"id":1}'
        await asyncio.wait_for(waiting, 1)
        assert (await queue.get()).text == '{"id":2}'
        assert queue._bytes == 0
        await queue.finish()
        assert await queue.get() is None

    asyncio.run(check())


class Peer:
    def __init__(self):
        self.incoming = asyncio.Queue()
        self.sent = []
        self.changed = asyncio.Event()
        self.closed = False

    async def receive_message(self):
        return await self.incoming.get()

    async def send_message(self, message):
        self.sent.append(message.text)
        self.changed.set()

    async def close(self):
        self.closed = True


def test_bridge_checks_both_directions_and_revokes_idle_stream():
    async def check():
        left, right = Peer(), Peer()
        active = True
        validations = 0

        async def validate():
            nonlocal validations
            validations += 1
            if not active:
                raise DomainError(ErrorCode.STALE_RUN)

        task = asyncio.create_task(bridge_text(left, right, validate))
        await left.incoming.put('{"id":1}')
        await right.incoming.put('{"id":2}')
        await asyncio.wait_for(right.changed.wait(), 1)
        await asyncio.wait_for(left.changed.wait(), 1)
        assert right.sent == ['{"id":1}']
        assert left.sent == ['{"id":2}']
        assert validations >= 4
        active = False
        with pytest.raises(DomainError):
            await asyncio.wait_for(task, 1)

    asyncio.run(check())


def test_invalid_message_never_reaches_destination():
    async def check():
        left, right = Peer(), Peer()

        async def validate():
            pass

        await left.incoming.put(b'{"id":1}')
        with pytest.raises(TransportError):
            await bridge_text(left, right, validate)
        assert right.sent == []

    asyncio.run(check())


@pytest.mark.parametrize("blocked", ["validation", "send"])
@pytest.mark.parametrize("count", [1, 4])
def test_owner_eof_drains_complete_pipe_records_with_backpressure(monkeypatch, blocked, count):
    if count > 1:
        monkeypatch.setattr(
            "foxprofile_ext.automation.transport.MessageQueue",
            lambda: MessageQueue(byte_limit=64, item_limit=1),
        )

    async def check():
        client = Peer()
        local, owner = socket.socketpair()
        local.setblocking(False)
        owner.setblocking(False)
        pipe = PipePeer(local)
        paused, release = asyncio.Event(), asyncio.Event()
        calls = 0
        send = client.send_message

        async def validate():
            nonlocal calls
            calls += 1
            if blocked == "validation" and calls == 2:
                paused.set()
                await release.wait()
            await asyncio.sleep(0)

        async def send_message(message):
            if blocked == "send":
                paused.set()
                await release.wait()
            await send(message)

        client.send_message = send_message
        messages = [f'{{ "id": {index}, "text": "🌴" }}' for index in range(count)]
        task = asyncio.create_task(bridge_text(client, pipe, validate))
        try:
            await asyncio.get_running_loop().sock_sendall(
                owner, b"\0".join(text.encode() for text in messages) + b"\0"
            )
            owner.shutdown(socket.SHUT_WR)
            await asyncio.wait_for(paused.wait(), 1)
            await asyncio.sleep(0)
            assert not task.done(), "Owner EOF canceled an accepted message"
            release.set()
            await asyncio.wait_for(task, 1)
            assert client.sent == messages
        finally:
            release.set()
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
            owner.close()
            await pipe.close()

    asyncio.run(check())


@pytest.mark.parametrize("owner_eof", [False, True])
def test_client_eof_aborts_pending_sends_instead_of_flushing_commands(owner_eof):
    async def check():
        client, owner = Peer(), Peer()
        paused = asyncio.Event()
        calls = 0

        async def validate():
            nonlocal calls
            calls += 1
            if calls == 2:
                paused.set()
                await asyncio.Event().wait()

        source = owner if owner_eof else client
        await source.incoming.put('{"id":1}')
        if owner_eof:
            await owner.incoming.put(None)
        task = asyncio.create_task(bridge_text(client, owner, validate))
        await asyncio.wait_for(paused.wait(), 1)
        await client.incoming.put(None)
        await asyncio.wait_for(task, 1)
        assert owner.sent == []
        assert client.sent == []

    asyncio.run(check())


def test_owner_eof_drain_revalidates_before_delivery():
    async def check():
        client, owner = Peer(), Peer()
        paused, release = asyncio.Event(), asyncio.Event()
        active = True
        calls = 0

        async def validate():
            nonlocal calls
            calls += 1
            if calls == 2:
                paused.set()
                await release.wait()
            if not active:
                raise DomainError(ErrorCode.STALE_RUN)

        await owner.incoming.put('{"id":1}')
        await owner.incoming.put(None)
        task = asyncio.create_task(bridge_text(client, owner, validate))
        await asyncio.wait_for(paused.wait(), 1)
        active = False
        release.set()
        with pytest.raises(DomainError):
            await asyncio.wait_for(task, 1)
        assert client.sent == []

    asyncio.run(check())


@pytest.mark.parametrize("source", ["starlette", "aiohttp", "pipe"])
def test_bridge_parses_and_encodes_one_large_message_once_per_hop(monkeypatch, source):
    import aiohttp

    from foxprofile_ext.automation import transport

    async def check():
        text = '{ "payload": "' + "x" * (1024 * 1024) + '" }'
        wire = text.encode() + b"\0"
        received = asyncio.Queue()
        written = asyncio.Event()
        output = []
        encoded, parsed = [], []
        encode, parse = transport.encode_message, transport.json.loads

        def encode_once(value, **kwargs):
            encoded.append(value)
            return encode(value, **kwargs)

        def parse_once(value, **kwargs):
            parsed.append(value)
            return parse(value, **kwargs)

        async def read(_socket, _size):
            return await received.get()

        async def write(_socket, data):
            output.append(data)
            written.set()

        async def send_text(value):
            output.append(value)
            written.set()

        async def validate():
            await asyncio.sleep(0)

        loop = asyncio.get_running_loop()
        monkeypatch.setattr(loop, "sock_recv", read)
        monkeypatch.setattr(loop, "sock_sendall", write)
        monkeypatch.setattr(transport, "encode_message", encode_once)
        monkeypatch.setattr(transport.json, "loads", parse_once)
        websocket = SimpleNamespace(receive=received.get, send_text=send_text, send_str=send_text)
        if source == "pipe":
            left, right = WebSocketPeer(websocket), PipePeer(object())
            await received.put(wire)
            await received.put(b"")
        elif source == "aiohttp":
            left, right = AiohttpPeer(websocket), PipePeer(object())
            await received.put(SimpleNamespace(type=aiohttp.WSMsgType.TEXT, data=text))
        else:
            left, right = WebSocketPeer(websocket), PipePeer(object())
            await received.put({"type": "websocket.receive", "text": text})
        # Only the chosen input adapter reads the supplied message.
        if source == "pipe":
            websocket.receive = asyncio.Queue().get
        else:

            async def idle_read(_socket, _size):
                await asyncio.Event().wait()

            monkeypatch.setattr(loop, "sock_recv", idle_read)
        task = asyncio.create_task(bridge_text(left, right, validate))
        try:
            await asyncio.wait_for(written.wait(), 1)
            if source == "starlette":
                await received.put({"type": "websocket.disconnect", "code": 1000})
            elif source == "aiohttp":
                await received.put(SimpleNamespace(type=aiohttp.WSMsgType.CLOSED, data=1000))
            await asyncio.wait_for(task, 1)
            assert encoded == [text]
            assert parsed == [text]
            assert output == [text if source == "pipe" else wire]
        finally:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)

    asyncio.run(check())


@pytest.mark.parametrize("value", [b"{}", "[]", '{"x":NaN}', "{}\0{}", '{"x":"\ud800"}'])
def test_direct_raw_peer_output_and_queue_still_validate(monkeypatch, value):
    async def check():
        writes = []

        async def send(*args):
            writes.append(args)

        websocket = SimpleNamespace(send_text=send, send_str=send)
        monkeypatch.setattr(asyncio.get_running_loop(), "sock_sendall", send)
        for peer in (PipePeer(object()), WebSocketPeer(websocket), AiohttpPeer(websocket)):
            with pytest.raises(TransportError):
                await peer.send_text(value)
        with pytest.raises(TransportError):
            await MessageQueue().put(value)
        assert writes == []

    asyncio.run(check())


def test_validated_message_is_immutable_and_retains_smaller_queue_byte_limit():
    async def check():
        message = ProtocolMessage('{ "text": "🌴" }')
        assert message.data == message.text.encode()
        assert "🌴" not in repr(message)
        with pytest.raises(FrozenInstanceError):
            message.text = "invalid"
        queue = MessageQueue(byte_limit=len(message.data) - 1)
        with pytest.raises(TransportError) as failure:
            await queue.put(message)
        assert failure.value.close_code == 1009
        assert queue._bytes == 0

    asyncio.run(check())


@pytest.mark.parametrize(
    "endpoint",
    [
        "/etc/a.sock",
        "/tmp/../escape/a.sock",
        "/tmp/pw/../a.sock",
        "/tmp//a.sock",
        "/tmp/pw/a.sock\0",
        "ws://localhost:123/a.sock",
        "\0abstract",
        "/tmp/pw/a.txt",
    ],
)
def test_private_endpoint_rejects_unsafe_namespace_paths(tmp_path, endpoint):
    with pytest.raises(TransportError), pin_private_socket(tmp_path, endpoint):
        pytest.fail("unsafe endpoint accepted")


def test_private_endpoint_rejects_symlink_directory_and_regular_file(tmp_path):
    root = tmp_path / "private"
    root.mkdir(mode=0o700)
    target = tmp_path / "elsewhere"
    target.mkdir(mode=0o700)
    (root / "pw").symlink_to(target, target_is_directory=True)
    with pytest.raises(TransportError), pin_private_socket(root, "/tmp/pw/browser.sock"):
        pytest.fail("symlink directory accepted")
    (root / "pw").unlink()
    (root / "pw").mkdir(mode=0o700)
    (root / "pw" / "browser.sock").write_text("not a socket")
    with pytest.raises(TransportError), pin_private_socket(root, "/tmp/pw/browser.sock"):
        pytest.fail("regular file accepted")


def private_listener(root):
    """Local socket fixture only; this does not launch or validate any browser runtime."""
    if sys.platform != "linux":
        pytest.skip("Private procfs socket fixtures require Linux")
    directory = root / "pw"
    directory.mkdir(mode=0o700, parents=True)
    root.chmod(0o700)
    path = directory / "browser.sock"
    descriptor = os.open(directory, os.O_RDONLY | os.O_DIRECTORY)
    sock = None
    try:
        sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        sock.bind(f"/proc/self/fd/{descriptor}/browser.sock")
        path.chmod(0o600)
        sock.listen(1)
        sock.setblocking(False)
        return sock, path
    except OSError as error:
        if sock is not None:
            sock.close()
        if error.errno in {errno.EPERM, errno.EACCES, errno.EAFNOSUPPORT}:
            pytest.skip("BLOCKED/NOT RUN: execution policy denies native AF_UNIX fixture")
        raise
    finally:
        os.close(descriptor)


def test_pinned_pipe_uses_short_alias_and_detects_substitution(tmp_path):
    root = tmp_path / ("deep" * 25) / ("path" * 20)
    listener, path = private_listener(root)
    try:
        assert len(str(path).encode()) > 108
        with pin_private_socket(root, "/tmp/pw/browser.sock") as pinned:
            assert len(pinned.alias.encode()) < 108
            assert pinned.alias.startswith("/proc/self/fd/")
            path.unlink()
            path.write_text("substitution")
            with pytest.raises(TransportError):
                pinned.verify()
    finally:
        listener.close()


def test_pipe_rejects_public_permissions_and_other_uid(tmp_path, monkeypatch):
    root = tmp_path / "private"
    listener, _path = private_listener(root)
    try:
        root.chmod(0o755)
        with pytest.raises(TransportError), pin_private_socket(root, "/tmp/pw/browser.sock"):
            pytest.fail("public root accepted")
        root.chmod(0o700)
        uid = os.getuid()
        monkeypatch.setattr(os, "getuid", lambda: uid + 1)
        with pytest.raises(TransportError), pin_private_socket(root, "/tmp/pw/browser.sock"):
            pytest.fail("different UID accepted")
    finally:
        listener.close()


def test_private_pipe_roundtrip_preserves_nul_framing(tmp_path):
    root = tmp_path / "private"
    listener, _path = private_listener(root)

    async def check():
        calls = 0

        async def validate():
            nonlocal calls
            calls += 1

        peer = await connect_private_pipe(root, "/tmp/pw/browser.sock", validate)
        other, _address = await asyncio.get_running_loop().sock_accept(listener)
        try:
            await peer.send_text('{"id":1}')
            assert await asyncio.get_running_loop().sock_recv(other, 1024) == b'{"id":1}\0'
            await asyncio.get_running_loop().sock_sendall(other, b'{"id":2}\0{"id":3}\0')
            assert await peer.receive_text() == '{"id":2}'
            assert await peer.receive_text() == '{"id":3}'
            assert calls == 3
        finally:
            other.close()
            await peer.close()

    try:
        asyncio.run(asyncio.wait_for(check(), 2))
    finally:
        listener.close()


class Socket:
    def __init__(self):
        self.accepted = asyncio.Event()
        self.closed = asyncio.Event()
        self.incoming = asyncio.Queue()
        self.sent = []
        self.close_codes = []

    async def accept(self):
        self.accepted.set()

    async def receive(self):
        return await self.incoming.get()

    async def send_text(self, text):
        self.sent.append(text)

    async def close(self, code=1000):
        self.close_codes.append(code)
        self.closed.set()


class SessionService:
    def __init__(self):
        self.ref = BrowserRunRefDTO("profile-one", "run-one")
        self.record = SimpleNamespace(ref=self.ref, worker_id=None)
        self.state = "ready"
        self.stops = []
        self.lock = threading.Lock()

    def authorize_attach(self, _principal, _session_id):
        with self.lock:
            if self.state != "ready":
                raise DomainError(ErrorCode.PROFILE_BUSY)
            self.state = "attached"
            return self.record

    def validate_attached(self, _principal, _session_id):
        if self.state != "attached":
            raise DomainError(ErrorCode.STALE_RUN)
        return self.record

    def resolve_owner(self, _record):
        return SimpleNamespace(
            run=self.ref, tmp_path="private-owner-path", automation_endpoint="private-endpoint"
        )

    def disconnect(self, session_id):
        self.stops.append((session_id, self.ref))
        self.state = "stopping"


def test_gateway_denies_second_attach_without_stopping_first_and_rechecks_auth(monkeypatch):
    async def check():
        service = SessionService()
        principal = PrincipalDTO("fixture-service", PrincipalKind.SERVICE)
        active = True
        peer = Peer()

        def auth(_websocket):
            if not active:
                raise DomainError(ErrorCode.AUTH_REQUIRED)
            return principal

        async def connect(_path, _endpoint, validate):
            await validate()
            return peer

        monkeypatch.setattr("foxprofile_ext.automation.gateway.connect_private_pipe", connect)
        gateway = AutomationGateway(service, authenticate=auth)
        first, second = Socket(), Socket()
        owner = asyncio.create_task(gateway.serve(first, principal, "session-one"))
        await asyncio.wait_for(first.accepted.wait(), 1)
        await gateway.serve(second, principal, "session-one")
        assert second.close_codes == [1008]
        assert service.stops == []
        assert not first.closed.is_set()
        await first.incoming.put({"type": "websocket.receive", "text": '{"id":1}'})
        await asyncio.wait_for(peer.changed.wait(), 1)
        assert peer.sent == ['{"id":1}']
        active = False
        await asyncio.wait_for(owner, 1)
        assert first.close_codes == [1008]
        assert service.stops == [("session-one", service.ref)]
        assert peer.closed

    asyncio.run(check())


def test_gateway_binary_rejection_revokes_exact_owner_without_partial_write(monkeypatch):
    async def check():
        service = SessionService()
        principal = PrincipalDTO("fixture-service", PrincipalKind.SERVICE)
        peer = Peer()

        async def connect(*_args):
            return peer

        monkeypatch.setattr("foxprofile_ext.automation.gateway.connect_private_pipe", connect)
        websocket = Socket()
        await websocket.incoming.put({"type": "websocket.receive", "bytes": b"private-content"})
        await AutomationGateway(service, authenticate=lambda _: principal).serve(
            websocket, principal, "session-one"
        )
        assert websocket.close_codes == [1003]
        assert peer.sent == []
        assert service.stops == [("session-one", service.ref)]

    asyncio.run(check())


@pytest.mark.parametrize("failure", [None, "blocked", "write", "truncated"])
def test_gateway_owner_eof_preserves_output_or_reports_drain_failure(monkeypatch, failure):
    async def check():
        service = SessionService()
        principal = PrincipalDTO("fixture-service", PrincipalKind.SERVICE)
        websocket = Socket()
        local, owner = socket.socketpair()
        local.setblocking(False)
        owner.setblocking(False)
        pipe = PipePeer(local)

        async def connect(*_args):
            return pipe

        async def send(_text):
            if failure == "write":
                raise OSError("private output failure")
            await asyncio.Event().wait()

        if failure in {"blocked", "write"}:
            websocket.send_text = send
        monkeypatch.setattr("foxprofile_ext.automation.gateway.connect_private_pipe", connect)
        monkeypatch.setattr("foxprofile_ext.automation.transport.DRAIN_TIMEOUT_SECONDS", 0.02)
        try:
            data = b'{"id":123,"result":{"value":"complete"}}\0'
            if failure == "truncated":
                data += b"{"
            await asyncio.get_running_loop().sock_sendall(owner, data)
            owner.shutdown(socket.SHUT_WR)
            await asyncio.wait_for(
                AutomationGateway(service, authenticate=lambda _: principal).serve(
                    websocket, principal, "session-one"
                ),
                1,
            )
            expected = {None: 1000, "truncated": 1003, "blocked": 1011, "write": 1011}[failure]
            assert websocket.close_codes == [expected]
            if failure is None:
                assert websocket.sent == ['{"id":123,"result":{"value":"complete"}}']
            assert service.stops == [("session-one", service.ref)]
        finally:
            owner.close()
            await pipe.close()

    asyncio.run(check())


def test_gateway_unauthorized_request_has_no_lifecycle_effect():
    async def check():
        service = SessionService()

        def reject(_websocket):
            raise DomainError(ErrorCode.AUTH_REQUIRED)

        websocket = Socket()
        await AutomationGateway(service, authenticate=reject).serve(websocket, None, "session-one")
        assert service.state == "ready"
        assert service.stops == []
        assert not websocket.accepted.is_set()

    asyncio.run(check())


def test_worker_transport_error_close_is_preserved_without_payload():
    async def check():
        websocket = Socket()
        await websocket.incoming.put(
            {"type": "websocket.disconnect", "code": 1009, "reason": "private content"}
        )
        with pytest.raises(TransportError) as failure:
            await WebSocketPeer(websocket).receive_text()
        assert failure.value.close_code == 1009
        assert "private" not in str(failure.value)

    asyncio.run(check())


@pytest.mark.parametrize(
    "headers,query",
    [
        ({}, {}),
        ({"x-api-key": "fixture-token"}, {}),
        ({"authorization": "Basic fixture-token"}, {}),
        ({"authorization": "Bearer fixture-token"}, {"token": "fixture-token"}),
    ],
)
def test_service_gateway_rejects_cookie_key_and_url_credential_fallback(
    headers, query, monkeypatch
):
    called = []
    monkeypatch.setattr(
        "foxprofile_ext.automation.gateway.get_request_principal", lambda _: called.append(True)
    )
    connection = SimpleNamespace(
        headers=headers,
        query_params=query,
        client=SimpleNamespace(host="192.0.2.1"),
        url=SimpleNamespace(scheme="wss", hostname="master.example.test"),
    )
    with pytest.raises(DomainError) as failure:
        service_principal(connection)
    assert failure.value.code is ErrorCode.AUTH_REQUIRED
    assert called == []
