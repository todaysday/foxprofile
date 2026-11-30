"""Four service-only HTTP operations from Foxprofile–PinProfit contract v1."""

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.routing import APIRoute
from pydantic import BaseModel, ConfigDict, Field, StrictStr
from starlette.exceptions import HTTPException as StarletteHTTPException

from src.api.dependencies import domain_http_error

from ..dto import PrincipalDTO
from ..errors import DomainError, ErrorCode
from ..storage.automation import TERMINAL_STATES
from .gateway import service_principal


class AutomationRoute(APIRoute):
    def get_route_handler(self):
        handler = super().get_route_handler()

        async def checked(request):
            try:
                return await handler(request)
            except RequestValidationError:
                raise _error(DomainError(ErrorCode.VALIDATION_ERROR)) from None
            except StarletteHTTPException as error:
                if (
                    error.status_code == 400
                    and error.detail == "There was an error parsing the body"
                ):
                    raise _error(DomainError(ErrorCode.VALIDATION_ERROR)) from None
                raise

        return checked


router = APIRouter(
    prefix="/ext/automation-sessions", tags=["automation sessions"], route_class=AutomationRoute
)


class CreateSessionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    profile_id: StrictStr = Field(min_length=1, max_length=128)
    request_id: StrictStr = Field(min_length=1, max_length=128)
    client_tag: StrictStr = Field(min_length=1, max_length=128)


def _error(error):
    if error.code in {ErrorCode.VALIDATION_ERROR, ErrorCode.RUNTIME_INCOMPATIBLE}:
        return HTTPException(
            status_code=400 if error.code is ErrorCode.VALIDATION_ERROR else 422,
            detail={"code": error.code.value, "message": error.message},
        )
    return domain_http_error(error)


def _principal(request: Request) -> PrincipalDTO:
    try:
        return service_principal(request)
    except DomainError as error:
        raise _error(error) from None
    except HTTPException as error:
        if error.status_code != 401:
            raise
        normalized = _error(DomainError(ErrorCode.AUTH_REQUIRED))
        normalized.headers = error.headers
        raise normalized from None


def _describe(request, record):
    return request.app.state.container.automation_service.descriptor(
        record, str(request.url_for("automation_websocket", session_id=record.session_id))
    )


@router.post("", status_code=202)
def create_session(
    body: CreateSessionRequest,
    request: Request,
    principal: PrincipalDTO = Depends(_principal),
):
    try:
        record = request.app.state.container.automation_service.create(
            principal, body.profile_id, body.request_id, body.client_tag
        )
        return _describe(request, record)
    except DomainError as error:
        raise _error(error) from None


@router.get("/{session_id}")
def read_session(request: Request, session_id: str, principal: PrincipalDTO = Depends(_principal)):
    try:
        record = request.app.state.container.automation_service.get(principal, session_id)
        return _describe(request, record)
    except DomainError as error:
        raise _error(error) from None


@router.post("/{session_id}/renew")
def renew_session(request: Request, session_id: str, principal: PrincipalDTO = Depends(_principal)):
    try:
        record = request.app.state.container.automation_service.renew(principal, session_id)
        return _describe(request, record)
    except DomainError as error:
        raise _error(error) from None


@router.delete("/{session_id}")
def stop_session(
    request: Request,
    response: Response,
    session_id: str,
    principal: PrincipalDTO = Depends(_principal),
):
    try:
        record = request.app.state.container.automation_service.stop(principal, session_id)
        response.status_code = 200 if record.state in TERMINAL_STATES else 202
        return _describe(request, record)
    except DomainError as error:
        raise _error(error) from None
