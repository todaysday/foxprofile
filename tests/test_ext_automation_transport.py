"""Offline raw transport, path confinement, backpressure and gateway ownership checks."""

from __future__ import annotations

import asyncio
import errno
import json
import os
import socket
import threading
from types import SimpleNamespace

import pytest

from foxprofile_ext.automation.gateway import AutomationGateway, service_principal
from foxprofile_ext.automation.transport import (
    MAX_MESSAGE_BYTES,
    MessageQueue,
    NulDecoder,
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
        assert result == messages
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
        assert await queue.get() == '{"id":1}'
        await asyncio.wait_for(waiting, 1)
        assert await queue.get() == '{"id":2}'
        assert queue._bytes == 0

    asyncio.run(check())


class Peer:
    def __init__(self):
        self.incoming = asyncio.Queue()
        self.sent = []
        self.changed = asyncio.Event()
        self.closed = False

    async def receive_text(self):
        return await self.incoming.get()

    async def send_text(self, text):
        self.sent.append(text)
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
