"""Real HTTP/session/SQLite boundary with a deterministic, non-browser runtime."""

import json
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from foxprofile_ext.automation.service import AutomationService
from foxprofile_ext.catalog import CatalogOperationError
from foxprofile_ext.dto import PrincipalDTO, PrincipalKind
from foxprofile_ext.errors import DomainError, ErrorCode
from foxprofile_ext.policy import require_authenticated
from foxprofile_ext.storage.automation import (
    ATTACH_TIMEOUT_SECONDS,
    LEASE_TTL_SECONDS,
    RENEW_INTERVAL_SECONDS,
    TERMINAL_RETENTION_SECONDS,
)
from foxprofile_ext.storage.capacity import CapacityLedger
from foxprofile_ext.storage.database import ExtensionDatabase
from src.api import app as api_app
from src.api import auth as api_auth
from src.models.profile import Profile

CONTRACT = json.loads((Path(__file__).parent / "fixtures/automation-contract-v1.json").read_text())
RUNTIME = CONTRACT["runtime"]
TOKEN = "synthetic-automation-service-token-long-enough"
BASE = "/api/v1/ext/automation-sessions"
HEADERS = {"Authorization": f"Bearer {TOKEN}"}
SERVICE = PrincipalDTO("trusted-service", PrincipalKind.SERVICE)


class Catalog:
    def __init__(self, path):
        self.lock_path = path
        self.profiles = {
            "profile-a": Profile("saved-profile", os_type="windows", profile_id="profile-a"),
            "profile-b": Profile("chrome-profile", engine="chrome", profile_id="profile-b"),
        }

    def get_profile(self, profile_id):
        if profile_id not in self.profiles:
            raise CatalogOperationError("Profile unavailable")
        return self.profiles[profile_id]


class Coordinator:
    def __init__(self, database, catalog):
        self.ledger = CapacityLedger(database)
        self.catalog = catalog
        self.starts = []
        self.stops = []
        self.runtime = SimpleNamespace(verified_automation_descriptor=self.descriptor)
        self.profile_by_id = catalog.get_profile

    def reserve_automation(self, actor, profile, claim):
        return self.ledger.reserve(
            [profile.profile_id], "master", automation=True, on_reserved=claim
        ).runs[0]

    def start_reserved_automation(self, actor, ref):
        self.starts.append(ref)
        with self.ledger.database.transaction() as db:
            db.execute("UPDATE browser_runs SET status = 'running' WHERE run_id = ?", (ref.run_id,))

    def descriptor(self, ref):
        return SimpleNamespace(
            run=ref,
            tmp_path="/private/owned/runtime-directory",
            automation_endpoint="/tmp/private-playwright.pipe",
            automation_runtime=RUNTIME,
        )

    def stop_automation(self, run):
        self.stops.append(run.ref)
        with self.ledger.database.transaction() as db:
            db.execute(
                "UPDATE browser_runs SET status = 'closed' WHERE run_id = ?", (run.ref.run_id,)
            )
            db.execute(
                "INSERT INTO browser_run_placements (run_id, storage_outcome) VALUES (?, 'saved')",
                (run.ref.run_id,),
            )
        return True


@pytest.fixture
def setup(tmp_path, monkeypatch):
    monkeypatch.setenv("FOXPROFILE_EXT_ENABLED", "true")
    monkeypatch.setattr(api_auth, "API_TOKEN", TOKEN)
    database = ExtensionDatabase(tmp_path / "state.sqlite3")
    catalog = Catalog(tmp_path / "catalog.lock")
    coordinator = Coordinator(database, catalog)
    facade = SimpleNamespace(current_principal=require_authenticated)
    service = AutomationService(
        database, catalog, facade, coordinator, manifest_loader=lambda: RUNTIME, background=False
    )
    pending = []
    service._submit = lambda _session, _action, callback, *args: pending.append((callback, args))

    def drain():
        while pending:
            callback, args = pending.pop(0)
            callback(*args)

    container = SimpleNamespace(automation_service=service, protected_application=facade)
    client = TestClient(api_app.create_app(container), base_url="https://master.example.test")
    with client:
        yield SimpleNamespace(
            client=client, service=service, coordinator=coordinator, drain=drain, catalog=catalog
        )
    service.shutdown()


def create(setup, **changes):
    return setup.client.post(BASE, headers=HEADERS, json={**CONTRACT["request"], **changes})


def test_http_flow_uses_existing_profile_identity_and_whitelisted_descriptor(setup):
    response = create(setup)
    assert response.status_code == 202
    starting = response.json()
    assert set(starting) == set(CONTRACT["required_fields"])
    assert starting["state"] == "starting"
    assert not setup.coordinator.starts
    setup.drain()
    setup.service.maintain()
    setup.drain()
    sid = starting["session_id"]
    ready = setup.client.get(f"{BASE}/{sid}", headers=HEADERS).json()
    sample = CONTRACT["ready_descriptor"]
    assert set(ready) == set(sample)
    for field in (
        "contract_version",
        "profile_id",
        "state",
        "engine",
        "input_mode",
        "identity_os",
        "runtime",
    ):
        assert ready[field] == sample[field]
    assert ready["state"] == "ready"
    assert ready["identity_os"] == "windows"
    assert ready["runtime"] == RUNTIME
    assert ready["ws_url"] == f"wss://master.example.test{BASE}/{sid}/ws"
    assert ready["engine"] == "camoufox" and ready["input_mode"] == "client_myuri"
    encoded = json.dumps(ready)
    for private in (
        "/tmp/",
        "/private/",
        "worker_id",
        "control_token",
        TOKEN,
        "argv",
        "client_tag",
    ):
        assert private not in encoded
    setup.service.authorize_attach(SERVICE, sid)
    renewed = setup.client.post(f"{BASE}/{sid}/renew", headers=HEADERS)
    assert renewed.status_code == 200 and renewed.json()["state"] == "attached"
    assert setup.client.delete(f"{BASE}/{sid}", headers=HEADERS).status_code == 202
    setup.drain()
    closed = setup.client.delete(f"{BASE}/{sid}", headers=HEADERS)
    assert closed.status_code == 200 and closed.json()["state"] == "closed"
    assert "expires_at" not in closed.json() and "ws_url" not in closed.json()
    assert setup.coordinator.stops == setup.coordinator.starts


def test_post_is_idempotent_and_conflicting_profile_returns_409(setup):
    first = create(setup)
    assert create(setup).json() == first.json()
    conflict = create(setup, profile_id="profile-b")
    assert conflict.status_code == 409
    assert conflict.json()["detail"]["code"] == "AUTOMATION_REQUEST_CONFLICT"
    setup.drain()
    assert len(setup.coordinator.starts) == 1
    assert len(setup.service.ledger.active_runs()) == 1


@pytest.mark.parametrize(
    "headers,query",
    [
        ({}, ""),
        ({"X-API-Key": TOKEN}, ""),
        ({"Authorization": "Bearer "}, ""),
        ({"Authorization": "Basic wrong"}, ""),
        ({"Authorization": "Bearer wrong"}, ""),
        (HEADERS, "?token=secret"),
    ],
)
@pytest.mark.parametrize(
    "method,path", [("POST", ""), ("GET", "/{sid}"), ("POST", "/{sid}/renew"), ("DELETE", "/{sid}")]
)
def test_service_bearer_required_without_cookie_key_or_query_fallback(
    setup, headers, query, method, path
):
    record = setup.service.create(SERVICE, **CONTRACT["request"])
    response = setup.client.request(
        method,
        BASE + path.format(sid=record.session_id) + query,
        headers=headers,
        json=CONTRACT["request"] if not path else None,
    )
    assert response.status_code == 401
    assert response.json()["detail"] == {
        "code": "AUTH_REQUIRED",
        "message": "Authentication required.",
    }
    if headers.get("Authorization") == "Bearer wrong":
        assert response.headers["WWW-Authenticate"] == "Bearer"
    assert setup.service.dao.get(record.session_id) == record
    assert not setup.coordinator.starts and not setup.coordinator.stops


def test_personal_cookie_alone_never_authenticates_automation(setup):
    setup.client.cookies.set("foxprofile_session", "synthetic-cookie")
    response = setup.client.post(BASE, json=CONTRACT["request"])
    assert response.status_code == 401
    assert not setup.service.dao.active()


def test_service_requires_secure_transport_with_machine_readable_error(setup):
    response = setup.client.post(
        f"http://master.example.test{BASE}", headers=HEADERS, json=CONTRACT["request"]
    )
    expected = CONTRACT["insecure_transport_error"]
    assert response.status_code == expected["status"]
    assert response.json()["detail"] == {
        "code": expected["code"],
        "message": "Authentication required.",
    }
    assert not setup.service.dao.active()


@pytest.mark.parametrize(
    "body",
    [
        None,
        [],
        {},
        {**CONTRACT["request"], "request_id": 12},
        {**CONTRACT["request"], "raw_endpoint": "/tmp/socket"},
        {**CONTRACT["request"], "client_tag": "\n"},
    ],
)
def test_malformed_request_is_safe_400(setup, body):
    response = setup.client.post(BASE, headers=HEADERS, json=body)
    assert response.status_code == 400
    assert response.json()["detail"] == {
        "code": "VALIDATION_ERROR",
        "message": "Invalid request or setting.",
    }
    assert not setup.coordinator.starts


@pytest.mark.parametrize("content", [b"{", b"\xff"])
def test_unparseable_json_is_safe_400(setup, content):
    response = setup.client.post(
        BASE, headers={**HEADERS, "Content-Type": "application/json"}, content=content
    )
    assert response.status_code == 400
    assert response.json()["detail"] == {
        "code": "VALIDATION_ERROR",
        "message": "Invalid request or setting.",
    }
    assert not setup.service.dao.active()
    assert not setup.coordinator.starts


def test_unrelated_http_error_is_preserved(setup, monkeypatch):
    def reject(*_args):
        raise HTTPException(status_code=400, detail="Unrelated request failure")

    monkeypatch.setattr(setup.service, "create", reject)
    response = create(setup)
    assert response.status_code == 400
    assert response.json()["detail"] == "Unrelated request failure"


def test_unknown_id_and_unsupported_engine_identity_do_not_start(setup):
    assert create(setup, profile_id="saved-profile").status_code == 404
    assert create(setup, profile_id="profile-b").status_code == 422
    setup.catalog.profiles["profile-a"] = replace(
        setup.catalog.profiles["profile-a"], os_type="other"
    )
    assert create(setup).status_code == 422
    assert not setup.coordinator.starts and not setup.service.dao.active()


def test_unaccepted_runtime_fails_before_reservation(setup):
    from foxprofile_ext.automation.runtime import RuntimeUnavailable

    def unavailable():
        raise RuntimeUnavailable("private setup details")

    setup.service.manifest_loader = unavailable
    response = create(setup)
    assert response.status_code == 503
    assert "private setup details" not in response.text
    assert not setup.service.ledger.active_runs()


def test_wrong_service_cannot_read_renew_or_stop_another_owner(setup):
    record = setup.service.create(SERVICE, **CONTRACT["request"])
    other = PrincipalDTO("another-service", PrincipalKind.SERVICE)
    for method in (setup.service.get, setup.service.renew, setup.service.stop):
        with pytest.raises(DomainError) as denied:
            method(other, record.session_id)
        assert denied.value.code is ErrorCode.FORBIDDEN_OR_NOT_FOUND


def test_contract_fixture_matches_timings_paths_and_runtime_metadata(setup):
    from foxprofile_ext.automation.http import _error
    from foxprofile_ext.automation.runtime import validate_public_runtime
    from foxprofile_ext.compatibility import route_inventory

    assert CONTRACT["attach_timeout_seconds"] == ATTACH_TIMEOUT_SECONDS == 60
    assert CONTRACT["renew_interval_seconds"] == RENEW_INTERVAL_SECONDS == 10
    assert CONTRACT["lease_ttl_seconds"] == LEASE_TTL_SECONDS == 30
    assert CONTRACT["terminal_retention_seconds"] == TERMINAL_RETENTION_SECONDS == 86400
    assert validate_public_runtime(CONTRACT["runtime"]) == CONTRACT["runtime"]
    for code, status in CONTRACT["error_statuses"].items():
        response = _error(DomainError(ErrorCode(code)))
        assert response.status_code == status
        assert response.detail["code"] == code
    keys = {item["key"] for item in route_inventory(setup.client.app)}
    assert all(f"HTTP {method} {path}" in keys for method, path in CONTRACT["http"])
    assert f"WEBSOCKET * {CONTRACT['websocket']}" in keys
