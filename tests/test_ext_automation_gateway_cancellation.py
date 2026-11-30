"""Cancellation of the real durable one-shot attach must retain cleanup ownership."""

import asyncio
import threading

import anyio
import pytest

from foxprofile_ext.automation.gateway import AutomationGateway
from tests.test_ext_automation_service import SERVICE, Fixture
from tests.test_ext_automation_transport import Peer, Socket


@pytest.mark.parametrize("mode", ["anyio", "task"])
@pytest.mark.parametrize("existing_owner", [False, True])
def test_cancelled_attach_settles_real_claim_without_revoking_rejected_owner(
    tmp_path, monkeypatch, mode, existing_owner
):
    fixture = Fixture(tmp_path)
    started, release = threading.Event(), threading.Event()
    stops, opened = [], []
    record = fixture.ready()
    service = fixture.service
    if existing_owner:
        service.authorize_attach(SERVICE, record.session_id)
    previous_deadline = service._deadlines[record.session_id]
    attach, disconnect = service.authorize_attach, service.disconnect

    def delayed_attach(*args):
        started.set()
        assert release.wait(3), "Test did not release attach worker"
        return attach(*args)

    def stop(session_id):
        stops.append(session_id)
        disconnect(session_id)

    async def connect(*_args):
        opened.append(True)
        return Peer()

    monkeypatch.setattr(service, "authorize_attach", delayed_attach)
    monkeypatch.setattr(service, "disconnect", stop)
    monkeypatch.setattr("foxprofile_ext.automation.gateway.connect_private_pipe", connect)

    async def check():
        websocket = Socket()
        gateway = AutomationGateway(service, authenticate=lambda _: SERVICE)
        ended = asyncio.Event()

        async def serve():
            try:
                await gateway.serve(websocket, SERVICE, record.session_id)
            finally:
                ended.set()

        if mode == "anyio":
            async with anyio.create_task_group() as group:
                group.start_soon(serve)
                assert await asyncio.to_thread(started.wait, 1)
                group.cancel_scope.cancel()
                with anyio.CancelScope(shield=True):
                    await asyncio.sleep(0)
                    assert not ended.is_set()
                    release.set()
        else:
            task = asyncio.create_task(serve())
            try:
                assert await asyncio.to_thread(started.wait, 1)
                task.cancel()
                await asyncio.sleep(0)
                task.cancel()
                await asyncio.sleep(0)
                assert not ended.is_set()
                release.set()
                with pytest.raises(asyncio.CancelledError):
                    await asyncio.wait_for(task, 1)
            finally:
                release.set()
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)
        assert ended.is_set()
        assert websocket.closed.is_set()
        assert opened == []
        current = service.dao.get(record.session_id)
        if existing_owner:
            assert stops == []
            assert current.state == "attached"
            assert service._deadlines[record.session_id] == previous_deadline
        else:
            assert stops == [record.session_id]
            assert current.state == "stopping"
            assert current.attached_at is not None
            assert record.session_id not in service._deadlines

    try:
        asyncio.run(check())
    finally:
        release.set()
        fixture.finish()


@pytest.mark.parametrize("close_failure", [False, True])
def test_repeated_direct_cancellation_waits_for_owned_cleanup(tmp_path, monkeypatch, close_failure):
    fixture = Fixture(tmp_path)
    started, release = threading.Event(), threading.Event()
    record = fixture.ready()
    stops = []
    disconnect = fixture.service.disconnect

    def delayed_disconnect(session_id):
        stops.append(session_id)
        started.set()
        assert release.wait(3), "Test did not release cleanup worker"
        disconnect(session_id)

    monkeypatch.setattr(fixture.service, "disconnect", delayed_disconnect)

    async def check():
        peer, websocket = Peer(), Socket()

        async def close():
            peer.closed = True
            if close_failure:
                raise OSError("private close failure")

        peer.close = close

        async def connect(*_args):
            return peer

        monkeypatch.setattr("foxprofile_ext.automation.gateway.connect_private_pipe", connect)
        gateway = AutomationGateway(fixture.service, authenticate=lambda _: SERVICE)
        task = asyncio.create_task(gateway.serve(websocket, SERVICE, record.session_id))
        try:
            await asyncio.wait_for(websocket.accepted.wait(), 1)
            task.cancel()
            assert await asyncio.to_thread(started.wait, 1)
            task.cancel()
            await asyncio.sleep(0)
            task.cancel()
            await asyncio.sleep(0)
            assert not task.done()
            assert not websocket.closed.is_set()
            release.set()
            with pytest.raises(asyncio.CancelledError):
                await asyncio.wait_for(task, 1)
            assert stops == [record.session_id]
            assert fixture.service.dao.get(record.session_id).state == "stopping"
            assert record.session_id not in fixture.service._deadlines
            assert peer.closed
            assert websocket.close_codes == [1011]
        finally:
            release.set()
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)

    try:
        asyncio.run(check())
    finally:
        release.set()
        fixture.finish()
