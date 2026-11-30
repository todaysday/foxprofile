"""Native launch preference I/O uses one bounded reader and one FD owner."""

from __future__ import annotations

import asyncio
import contextlib
import json
import os
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from chrome_engine import engine
from foxprofile_ext.files import native

pytestmark = pytest.mark.skipif(
    not sys.platform.startswith("linux"), reason="Protected native preferences use Linux FDs"
)


def _browser(profile, monkeypatch, *, proxy=False, native_downloads=True):
    context = SimpleNamespace(pages=[], on=lambda *_: None, close=AsyncMock())
    driver = SimpleNamespace(
        chromium=SimpleNamespace(launch_persistent_context=AsyncMock(return_value=context)),
        stop=AsyncMock(),
    )
    monkeypatch.setattr(
        "playwright.async_api.async_playwright",
        lambda: SimpleNamespace(start=AsyncMock(return_value=driver)),
    )
    monkeypatch.setattr(native, "launch_persistent_context_native", AsyncMock(return_value=context))
    bridge = SimpleNamespace(url="http://127.0.0.1:4567", stop=AsyncMock())
    bridge.start = AsyncMock(return_value=bridge)
    monkeypatch.setattr(engine, "ProxyBridge", lambda _: bridge)
    browser = engine.ChromeEngine(
        profile,
        native_downloads=native_downloads,
        geoip=False,
        proxy="http://proxy.example.test:8080" if proxy else None,
    )
    monkeypatch.setattr(browser, "_resolve_executable", lambda: profile / "synthetic-browser")
    monkeypatch.setattr(browser, "_resolve_persona", lambda: SimpleNamespace(to_args=lambda: []))
    monkeypatch.setattr(browser, "_ignored_default_args", lambda: [])
    return browser, driver


@pytest.mark.parametrize("proxy", [False, True])
@pytest.mark.parametrize("native_downloads", [False, True])
def test_chromium_launch_preserves_webrtc_and_other_preferences(
    tmp_path, monkeypatch, proxy, native_downloads
):
    profile = tmp_path / "profile"
    preferences = profile / "Default" / "Preferences"
    preferences.parent.mkdir(parents=True)
    preferences.write_text(json.dumps({"existing": "kept", "webrtc": {"other": True}}))
    browser, driver = _browser(profile, monkeypatch, proxy=proxy, native_downloads=native_downloads)

    async def run():
        try:
            await browser.start()
        finally:
            await browser.stop()

    asyncio.run(run())
    saved = json.loads(preferences.read_text())
    assert saved["existing"] == "kept"
    assert saved["webrtc"] == {
        "other": True,
        "ip_handling_policy": engine.WEBRTC_POLICY_PROXY if proxy else engine.WEBRTC_POLICY_DIRECT,
    }
    if native_downloads:
        assert saved["download"]["default_directory"] == "/profile/profile/Downloads"
    else:
        assert "download" not in saved
    driver.stop.assert_awaited_once()


def test_native_chromium_rejects_fifo_before_any_blocking_preferences_read(tmp_path, monkeypatch):
    profile = tmp_path / "profile"
    preferences = profile / "Default" / "Preferences"
    preferences.parent.mkdir(parents=True)
    os.mkfifo(preferences)
    read_text = Path.read_text

    def bounded_read(path, *args, **kwargs):
        assert path != preferences, "Native launch reached a blocking FIFO reader"
        return read_text(path, *args, **kwargs)

    monkeypatch.setattr(Path, "read_text", bounded_read)
    browser, driver = _browser(profile, monkeypatch)
    with pytest.raises(RuntimeError, match="Preferences path is unavailable"):
        asyncio.run(browser.start())
    driver.stop.assert_awaited_once()
    native.launch_persistent_context_native.assert_not_awaited()


def test_failed_preferences_parse_cannot_close_a_reused_descriptor(tmp_path, monkeypatch):
    profile = tmp_path / "profile"
    preferences = profile / "Default" / "Preferences"
    preferences.parent.mkdir(parents=True)
    preferences.write_text('{"unfinished":')
    unrelated = tmp_path / "unrelated"
    unrelated.write_bytes(b"keep open")
    fdopen = os.fdopen
    tracked = {}

    class AllocateAfterStreamClose:
        def __init__(self, fd, *args, **kwargs):
            tracked["preferences"] = fd
            self.stream = fdopen(fd, *args, **kwargs)

        def __enter__(self):
            return self.stream.__enter__()

        def __exit__(self, *exc):
            result = self.stream.__exit__(*exc)
            tracked["unrelated"] = os.open(unrelated, os.O_RDONLY | os.O_CLOEXEC)
            return result

    monkeypatch.setattr(native.os, "fdopen", AllocateAfterStreamClose)
    try:
        with pytest.raises(RuntimeError, match="Preferences are unavailable"):
            native.merge_chromium_download_preference(profile, "/profile/profile/Downloads")
        assert os.read(tracked["unrelated"], 9) == b"keep open"
        with pytest.raises(OSError):
            os.fstat(tracked["preferences"])
    finally:
        if "unrelated" in tracked:
            with contextlib.suppress(OSError):
                os.close(tracked["unrelated"])


@pytest.mark.parametrize("failure", ["fstat", "fdopen"])
def test_preferences_descriptor_closes_if_stream_construction_fails(tmp_path, monkeypatch, failure):
    profile = tmp_path / "profile"
    preferences = profile / "Default" / "Preferences"
    preferences.parent.mkdir(parents=True)
    preferences.write_text("{}")
    opened = []
    original_open = os.open

    def capture_open(path, *args, **kwargs):
        fd = original_open(path, *args, **kwargs)
        if path == "Preferences":
            opened.append(fd)
        return fd

    original = getattr(os, failure)

    def fail(fd, *args, **kwargs):
        if fd in opened:
            raise OSError("synthetic Preferences setup failure")
        return original(fd, *args, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(native.os, "open", capture_open)
        patch.setattr(native.os, failure, fail)
        with pytest.raises(RuntimeError, match="Preferences are unavailable"):
            native.merge_chromium_download_preference(profile, "/profile/profile/Downloads")
    assert len(opened) == 1
    with pytest.raises(OSError):
        os.fstat(opened[0])
