"""Static and offline JavaScript contracts for the protected profile Files panel."""

from __future__ import annotations

import re
import shutil
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[1]
ASSETS = ROOT / "foxprofile_ext" / "assets"


def test_files_component_keeps_one_scoped_personal_api_contract():
    files = (ASSETS / "panel-files.js").read_text(encoding="utf-8")
    panel = (ASSETS / "panel.js").read_text(encoding="utf-8")
    shell = (ROOT / "src" / "web" / "index.html").read_text(encoding="utf-8")

    assert '"./panel-files.js"' in panel
    assert "/ext/profiles/${encodeURIComponent(profile.profile_id)}/files" in files
    assert "run_scope: snapshot.scope" in files
    assert '"X-Foxprofile-Run-Scope": snapshot.scope' in files
    assert '"If-Match": item.entry_version' in files
    assert "entry_version: item.entry_version" in files
    assert "new URLSearchParams(values)" in files
    assert "encodeURIComponent(name)" in files
    assert "AbortController" in files and "active.abort()" in files
    assert 'error.code === "stale_run"' in files
    assert 'src="/assets/ext/panel-viewer.js"' in shell
    assert "panel?.files?.close()" in (ASSETS / "panel-viewer.js").read_text(encoding="utf-8")

    assert 'binary ? "application/octet-stream" : "application/json"' in panel
    assert "body: body === undefined ? undefined : binary ? body : JSON.stringify(body)" in panel
    assert 'headers["X-CSRF-Token"] = csrf' in panel
    assert 'credentials: "same-origin"' in panel


def test_files_component_uses_text_nodes_attachment_links_and_manual_refresh_only():
    files = (ASSETS / "panel-files.js").read_text(encoding="utf-8")

    assert 'h("span", { class: "files-filename", title: item.name }, item.name)' in files
    assert 'h("a", { class: "btn btn-line", href, target: `files-download-${version}` }' in files
    assert "setInterval" not in files
    assert "createObjectURL" not in files
    assert "innerHTML" not in files
    assert "set_input_files" not in files
    assert "onclick: () => void list(version, true)" in files


def test_files_and_error_messages_have_matching_english_and_vietnamese_keys():
    files = (ASSETS / "panel-files.js").read_text(encoding="utf-8")
    panel = (ASSETS / "panel.js").read_text(encoding="utf-8")

    def keys(source: str, language: str, next_language: str | None = None) -> set[str]:
        start = source.index(f"{language}: {{") + len(f"{language}: {{")
        end = (
            source.index(f"{next_language}: {{", start)
            if next_language
            else source.index("\n  },\n};", start)
        )
        return set(re.findall(r"\b([a-z][a-z0-9_]+)\s*:", source[start:end]))

    assert keys(files, "en", "vi") == keys(files, "vi")
    assert not re.findall(r"\bfiles_err_[a-z0-9_]+\s*:", panel)
    error_map = files.split("const FILES_ERROR_KEYS = {", 1)[1].split("};", 1)[0]
    for code in ("files_unavailable", "invalid_name", "invalid_source"):
        assert re.search(rf"\b{code}:\s*\"files_err_[a-z0-9_]+\"", error_map), code


def test_files_panel_module_is_served_as_an_offline_extension_asset(monkeypatch):
    from fastapi.testclient import TestClient

    from src.api.app import create_app

    monkeypatch.setenv("FOXPROFILE_EXT_ENABLED", "false")
    client = TestClient(create_app(SimpleNamespace()), base_url="http://127.0.0.1")
    response = client.get("/assets/ext/panel-files.js")
    assert response.status_code == 200
    assert "createFilesPanel" in response.text


def test_files_component_offline_javascript_behavior():
    node = shutil.which("node")
    if not node:
        pytest.skip("Node.js is needed for the offline Files panel behavior harness")
    result = subprocess.run(
        [node, str(ROOT / "tests" / "ext_files_ui_harness.mjs"), str(ASSETS / "panel-files.js")],
        capture_output=True,
        text=True,
        timeout=10,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    assert "Files panel behavior passed" in result.stdout
