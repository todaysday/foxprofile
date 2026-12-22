from __future__ import annotations

import asyncio
import json
import os
import sys
from importlib.metadata import version
from pathlib import Path

import playwright
import pytest
from playwright._impl._async_base import mapping
from playwright._impl._browser_type import BrowserType as BrowserTypeImplementation
from playwright._impl._browser_type import normalize_launch_params
from playwright._impl._connection import from_channel
from playwright._impl._helper import TimeoutSettings, to_milliseconds
from playwright.async_api import BrowserType as AsyncBrowserType

from foxprofile_ext.files.native import (
    _CamoufoxPlaywrightFacade,
    _driver_version,
    browser_download_path,
    firefox_download_preferences,
    launch_persistent_context_native,
    merge_chromium_download_preference,
    validate_playwright_installation,
)


class _FakeSelectors:
    _selector_engines = []
    _test_id_attribute_name = "data-testid"


class _FakePlaywright:
    selectors = _FakeSelectors()


class _FakeBrowser:
    def __init__(self):
        self.connection = None

    def _connect_to_browser_type(self, browser_type, traces_dir):
        self.connection = (browser_type, traces_dir)


class _FakeContext:
    def __init__(self):
        self.har = None

    async def _initialize_har_from_options(self, **options):
        self.har = options


class _WrappedChannelObject:
    def __init__(self, value):
        self._object = value


class _FakeChannel:
    def __init__(self):
        self.browser = _FakeBrowser()
        self.context = _FakeContext()
        self.params = None

    async def send_return_as_dict(self, method, timeout, params):
        assert method == "launchPersistentContext"
        self.params = params
        return {
            "browser": _WrappedChannelObject(self.browser),
            "context": _WrappedChannelObject(self.context),
        }


class _FakeBrowserTypeImplementation:
    def __init__(self):
        self._playwright = _FakePlaywright()
        self._channel = _FakeChannel()

    def _user_data_dir(self, value):
        return str(value)

    async def launch_persistent_context(
        self,
        userDataDir,
        channel=None,
        args=None,
        timeout=None,
        env=None,
        acceptDownloads=None,
        firefoxUserPrefs=None,
        tracesDir=None,
        recordHarPath=None,
        recordHarOmitContent=None,
        recordHarUrlFilter=None,
        recordHarMode=None,
        recordHarContent=None,
    ):
        userDataDir = self._user_data_dir(userDataDir)
        params = {"userDataDir": userDataDir, "acceptDownloads": acceptDownloads}
        await self._prepare_browser_context_params(params)
        normalize_launch_params(params)
        result = await self._channel.send_return_as_dict(
            "launchPersistentContext", TimeoutSettings.launch_timeout, params
        )
        browser = from_channel(result["browser"])
        browser._connect_to_browser_type(self, str(tracesDir) if tracesDir is not None else None)
        context = from_channel(result["context"])
        await context._initialize_har_from_options(
            record_har_content=recordHarContent,
            record_har_mode=recordHarMode,
            record_har_omit_content=recordHarOmitContent,
            record_har_path=recordHarPath,
            record_har_url_filter=recordHarUrlFilter,
        )
        return context

    async def _prepare_browser_context_params(self, params):
        if "acceptDownloads" in params:
            params["acceptDownloads"] = "accept" if params["acceptDownloads"] else "deny"
        params["selectorEngines"] = self._playwright.selectors._selector_engines
        params["testIdAttributeName"] = self._playwright.selectors._test_id_attribute_name
        for key in (
            "recordHarPath",
            "recordHarOmitContent",
            "recordHarUrlFilter",
            "recordHarMode",
            "recordHarContent",
        ):
            params.pop(key, None)


class _FakeBrowserType:
    def __init__(self):
        self._impl_obj = _FakeBrowserTypeImplementation()

    async def launch_persistent_context(
        self,
        user_data_dir,
        *,
        channel=None,
        args=None,
        timeout=None,
        env=None,
        accept_downloads=None,
        firefox_user_prefs=None,
        traces_dir=None,
        record_har_path=None,
        record_har_omit_content=None,
        record_har_url_filter=None,
        record_har_mode=None,
        record_har_content=None,
    ):
        return mapping.from_impl(
            await self._impl_obj.launch_persistent_context(
                userDataDir=user_data_dir,
                channel=channel,
                args=mapping.to_impl(args),
                timeout=to_milliseconds(timeout),
                env=mapping.to_impl(env),
                acceptDownloads=accept_downloads,
                firefoxUserPrefs=mapping.to_impl(firefox_user_prefs),
                tracesDir=traces_dir,
                recordHarPath=record_har_path,
                recordHarOmitContent=record_har_omit_content,
                recordHarUrlFilter=record_har_url_filter,
                recordHarMode=record_har_mode,
                recordHarContent=record_har_content,
            )
        )


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="Native Downloads use Linux FDs")
def test_protected_download_path_uses_actual_profile_mount_basename(tmp_path):
    profile = tmp_path / "mounted-profile-name"
    profile.mkdir()
    assert browser_download_path(profile) == "/profile/mounted-profile-name/Downloads"
    assert (profile / "Downloads").is_dir()


def test_firefox_download_preferences_use_the_confined_directory():
    assert firefox_download_preferences("/profile/mounted-profile-name/Downloads") == {
        "browser.download.dir": "/profile/mounted-profile-name/Downloads",
        "browser.download.folderList": 2,
        "browser.download.useDownloadDir": True,
    }


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="Native preferences use Linux FDs")
def test_chromium_preference_merge_preserves_existing_values(tmp_path):
    profile = tmp_path / "profile"
    default = profile / "Default"
    default.mkdir(parents=True)
    prefs_path = default / "Preferences"
    existing = {
        "profile": {"name": "Profile 3"},
        "webrtc": {"ip_handling_policy": "disable_non_proxied_udp"},
        "download": {"prompt_for_download": True, "directory_upgrade": True},
    }
    prefs_path.write_text(json.dumps(existing), encoding="utf-8")

    merge_chromium_download_preference(profile, "/profile/run-actual/Downloads")

    merged = json.loads(prefs_path.read_text(encoding="utf-8"))
    assert merged["profile"] == existing["profile"]
    assert merged["webrtc"] == existing["webrtc"]
    assert merged["download"] == {
        "prompt_for_download": True,
        "directory_upgrade": True,
        "default_directory": "/profile/run-actual/Downloads",
    }
    assert os.stat(prefs_path).st_mode & 0o077 == 0


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="Native preferences use Linux FDs")
def test_chromium_preferences_symlink_fails_closed(tmp_path):
    profile = tmp_path / "profile"
    default = profile / "Default"
    default.mkdir(parents=True)
    outside = tmp_path / "outside"
    outside.write_text("{}", encoding="utf-8")
    (default / "Preferences").symlink_to(outside)

    with pytest.raises(RuntimeError, match="Preferences path is unavailable"):
        merge_chromium_download_preference(profile, "/profile/run/Downloads")
    assert outside.read_text(encoding="utf-8") == "{}"


def test_pinned_launch_helper_changes_only_prepared_accept_downloads_and_keeps_wiring():
    browser_type = _FakeBrowserType()
    impl = browser_type._impl_obj
    before = dict(vars(impl))
    traces_dir = Path("/private/traces")

    async def launch():
        return await launch_persistent_context_native(
            browser_type,
            "/profile/run-actual",
            accept_downloads=True,
            args=["--sample"],
            timeout=1250,
            env={"FOXPROFILE_SAMPLE": "kept"},
            firefox_user_prefs={"browser.download.dir": "/profile/run-actual/Downloads"},
            traces_dir=traces_dir,
            record_har_path="/private/trace.har",
            record_har_omit_content=True,
            record_har_url_filter="https://example.test/*",
            record_har_mode="full",
            record_har_content="embed",
        )

    context = asyncio.run(launch())
    params = impl._channel.params
    assert context is impl._channel.context
    assert params == {
        "userDataDir": "/profile/run-actual",
        "acceptDownloads": "internal-browser-default",
        "args": ["--sample"],
        "timeout": 1250,
        "env": [{"name": "FOXPROFILE_SAMPLE", "value": "kept"}],
        "firefoxUserPrefs": {"browser.download.dir": "/profile/run-actual/Downloads"},
        "tracesDir": str(traces_dir),
        "selectorEngines": [],
        "testIdAttributeName": "data-testid",
    }
    assert impl._channel.browser.connection == (impl, str(traces_dir))
    assert impl._channel.context.har == {
        "record_har_content": "embed",
        "record_har_mode": "full",
        "record_har_omit_content": True,
        "record_har_path": "/private/trace.har",
        "record_har_url_filter": "https://example.test/*",
    }
    assert vars(impl) == before
    assert "_prepare_browser_context_params" not in vars(impl)


@pytest.mark.parametrize(
    ("python_version", "driver_version"),
    [("1.61.0", "1.62.0"), ("1.62.0", "1.61.0"), (None, "1.62.0")],
)
def test_playwright_version_mismatch_fails_closed(python_version, driver_version):
    with pytest.raises(RuntimeError, match="Playwright Python and driver 1.62.0"):
        validate_playwright_installation(
            python_version,
            driver_version,
            _FakeBrowserTypeImplementation,
            _FakeBrowserType,
        )


def test_playwright_protocol_shape_mismatch_fails_closed():
    class WrongShape:
        async def launch_persistent_context(self):
            return None

        async def _prepare_browser_context_params(self, params):
            params["acceptDownloads"] = True

    with pytest.raises(RuntimeError, match="cannot verify Playwright launch protocol"):
        validate_playwright_installation("1.62.0", "1.62.0", WrongShape, _FakeBrowserType)


def test_installed_pinned_playwright_sources_match_native_launch_seam():
    validate_playwright_installation(
        version("playwright"),
        _driver_version(playwright),
        BrowserTypeImplementation,
        AsyncBrowserType,
    )


def test_camoufox_uses_a_facade_without_mutating_playwright_objects():
    browser_type = _FakeBrowserType()

    class RealPlaywright:
        firefox = browser_type
        marker = object()

    real = RealPlaywright()
    before = dict(vars(browser_type._impl_obj))
    facade = _CamoufoxPlaywrightFacade(real)
    assert facade._playwright is real
    assert facade.firefox is not browser_type
    assert facade.marker is real.marker
    assert vars(browser_type._impl_obj) == before


@pytest.mark.asyncio
async def test_camoucat_requests_media_plugins_on_startup(monkeypatch, tmp_path):
    async def capture(browser_type, user_data_dir, **options):
        return options["firefox_user_prefs"]

    monkeypatch.setattr("foxprofile_ext.files.native.launch_persistent_context_native", capture)
    playwright = _FakePlaywright()
    playwright.firefox = _FakeBrowserType()
    browser = _CamoufoxPlaywrightFacade(playwright).firefox
    original = {"browser.download.dir": "/profile/Downloads"}
    prefs = await browser.launch_persistent_context(tmp_path, firefox_user_prefs=original)
    assert prefs == {
        **original,
        "media.eme.enabled": True,
        "media.gmp-manager.updateEnabled": True,
        "media.gmp-widevinecdm.enabled": True,
        "media.gmp-widevinecdm.forceInstall": True,
        "media.gmp-gmpopenh264.enabled": True,
        "media.gmp-gmpopenh264.forceInstall": True,
    }
    assert original == {"browser.download.dir": "/profile/Downloads"}
    disabled = await browser.launch_persistent_context(
        tmp_path, firefox_user_prefs={"media.eme.enabled": False}
    )
    assert disabled["media.eme.enabled"] is False
