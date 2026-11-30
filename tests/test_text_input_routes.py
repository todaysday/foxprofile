"""Text entry REST and MCP contracts without browser or profile storage."""

import asyncio
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

PROFILE = "Typing fixture"
TEXT = "  Cà phê 🦊\n\t"
RESULT = {"url": "https://example.test/form", "title": "Typing fixture"}


@pytest.fixture
def text_api(tmp_path, monkeypatch):
    paths = {
        "DATA_DIR": str(tmp_path / "browser-data"),
        "PROFILES_FILE": str(tmp_path / "profiles.json"),
        "LOG_DIR": str(tmp_path / "logs"),
    }
    for key, value in paths.items():
        monkeypatch.setenv(f"FOXPROFILE_{key}", value)

    import src.core.config as config

    for key, value in paths.items():
        monkeypatch.setattr(config, key, value)

    from src.api import dependencies
    from src.api.routes import page

    calls = []

    def control(name, action, params):
        calls.append((name, action, params))
        return RESULT

    app = FastAPI()
    app.include_router(page.router, prefix="/api/v1")
    app.dependency_overrides[dependencies.get_profile_manager] = lambda: SimpleNamespace(
        profiles={PROFILE: object()}
    )
    app.dependency_overrides[dependencies.get_browser_launcher] = lambda: SimpleNamespace(
        control=control
    )
    app.dependency_overrides[dependencies.get_optional_principal] = lambda: None
    with TestClient(app) as client:
        yield client, calls


@pytest.mark.parametrize(
    ("suffix", "payload", "action", "defaults"),
    [
        (
            "type",
            {"selector": "#name", "text": TEXT},
            "type",
            {"clear": True, "submit": False, "timeout": 10_000},
        ),
        (
            "type",
            {"selector": "#name", "text": "", "clear": False, "submit": True, "timeout": 500},
            "type",
            {},
        ),
        ("keyboard", {"text": TEXT}, "keyboard_type", {}),
    ],
    ids=["selector-defaults", "selector-explicit-empty", "viewer-focused-text"],
)
def test_text_routes_preserve_payload_and_response(text_api, suffix, payload, action, defaults):
    client, calls = text_api

    response = client.post(f"/api/v1/browser/Typing%20fixture/page/{suffix}", json=payload)

    assert response.status_code == 200
    assert response.json() == RESULT
    assert calls == [(PROFILE, action, {**defaults, **payload})]


@pytest.mark.parametrize(
    ("suffix", "payload"),
    [
        ("type", {"selector": "#name", "text": "x" * 20_001}),
        ("keyboard", {"text": "x" * 20_001}),
        ("type", {"selector": "#name", "text": TEXT, "timeout": 99}),
        ("type", {"selector": "#name", "text": TEXT, "timeout": 120_001}),
    ],
    ids=["selector-text-limit", "keyboard-text-limit", "timeout-minimum", "timeout-maximum"],
)
def test_invalid_text_requests_do_not_reach_control(text_api, suffix, payload):
    client, calls = text_api

    response = client.post(f"/api/v1/browser/Typing%20fixture/page/{suffix}", json=payload)

    assert response.status_code == 422
    assert calls == []


@pytest.mark.parametrize("options", [{}, {"clear": False, "submit": True}])
def test_mcp_type_uses_rest_selector_route(text_api, monkeypatch, options):
    from src.mcp_server import server

    client, calls = text_api
    requests = []

    def request(method, path, body):
        requests.append((method, path, body))
        response = client.request(method, "/api/v1" + path, json=body)
        response.raise_for_status()
        return response.json()

    monkeypatch.setattr(server, "_request", request)

    result = asyncio.run(server.browser_type(PROFILE, "#name", TEXT, **options))

    payload = {"selector": "#name", "text": TEXT, "clear": True, "submit": False, **options}
    assert requests == [("POST", "/browser/Typing%20fixture/page/type", payload)]
    assert calls == [(PROFILE, "type", {**payload, "timeout": 10_000})]
    assert result == RESULT
