"""One service-authenticated Playwright stream per durable automation session."""

from __future__ import annotations

import asyncio
import contextlib

from anyio import CancelScope
from fastapi import APIRouter, HTTPException, WebSocket

from src.api.dependencies import get_request_principal

from ..dto import PrincipalKind
from ..errors import DomainError, ErrorCode
from ..manual.http import _secure_transport
from .transport import TransportError, WebSocketPeer, bridge_text, connect_private_pipe

router = APIRouter(prefix="/ext/automation-sessions", tags=["automation sessions"])


def service_principal(connection):
    """Reuse existing bearer authority, without cookie/API-key fallback or URL secrets."""
    try:
        _secure_transport(connection)
    except HTTPException:
        error = DomainError(ErrorCode.AUTH_REQUIRED)
        raise HTTPException(
            status_code=403, detail={"code": error.code.value, "message": error.message}
        ) from None
    if connection.query_params:
        raise DomainError(ErrorCode.AUTH_REQUIRED)
    authorization = connection.headers.get("authorization", "")
    if not authorization.lower().startswith("bearer ") or not authorization[7:].strip():
        raise DomainError(ErrorCode.AUTH_REQUIRED)
    principal = get_request_principal(connection)
    if principal.kind is not PrincipalKind.SERVICE:
        raise DomainError(ErrorCode.AUTH_REQUIRED)
    return principal


class AutomationGateway:
    def __init__(self, service, worker_relay=None, *, authenticate=service_principal):
        self.service = service
        self.worker_relay = worker_relay
        self.authenticate = authenticate

    async def serve(self, websocket, principal, session_id):
        claimed = False
        peer = None
        close_code = 1000
        remote = False
        try:
            current = await asyncio.to_thread(self.authenticate, websocket)
            if current != principal:
                raise DomainError(ErrorCode.AUTH_REQUIRED)
            # The durable CAS happens before opening any pipe. In particular,
            # an unapproved second connection must not revoke the first owner.
            record = await asyncio.to_thread(self.service.authorize_attach, current, session_id)
            claimed = True
            remote = record.worker_id is not None

            async def validate():
                actor = await asyncio.to_thread(self.authenticate, websocket)
                if actor != principal:
                    raise DomainError(ErrorCode.AUTH_REQUIRED)
                await asyncio.to_thread(self.service.validate_attached, actor, session_id)
                if remote:
                    await asyncio.to_thread(self.worker_relay.validate_session, session_id)

            if remote:
                if self.worker_relay is None:
                    raise DomainError(ErrorCode.WORKER_UNAVAILABLE)
                peer = await self.worker_relay.open(record, principal)
            else:
                descriptor = await asyncio.to_thread(self.service.resolve_owner, record)
                if descriptor is None or descriptor.run != record.ref:
                    raise DomainError(ErrorCode.STALE_RUN)
                peer = await connect_private_pipe(
                    descriptor.tmp_path, descriptor.automation_endpoint, validate
                )
            await validate()
            await websocket.accept()
            await bridge_text(WebSocketPeer(websocket), peer, validate)
        except TransportError as error:
            close_code = error.close_code
        except (DomainError, HTTPException):
            close_code = 1008
        except (OSError, RuntimeError, TimeoutError):
            # Underlying library errors can include paths or frame contents.
            close_code = 1011
        finally:
            with CancelScope(shield=True):
                if claimed:
                    # Revoke authority before transport teardown or stop/save;
                    # these are scoped to this session's immutable run ID.
                    with contextlib.suppress(Exception):
                        await asyncio.to_thread(self.service.disconnect, session_id)
                    if remote and self.worker_relay is not None:
                        await self.worker_relay.close(session_id)
                    elif peer is not None:
                        await peer.close()
                with contextlib.suppress(Exception):
                    await asyncio.wait_for(websocket.close(code=close_code), 5)


@router.websocket("/{session_id}/ws")
async def automation_websocket(websocket: WebSocket, session_id: str):
    try:
        principal = await asyncio.to_thread(service_principal, websocket)
        gateway = await asyncio.to_thread(lambda: websocket.app.state.container.automation_gateway)
    except (DomainError, HTTPException):
        await websocket.close(code=1008)
        return
    await gateway.serve(websocket, principal, session_id)
