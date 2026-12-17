import asyncio
import copy
import types

import pytest
from camoufox.fingerprints import from_fpgen
from camoufox.utils import merge_into

from src.models.profile import RESOLUTIONS, Profile
from src.services.browser import process, runner


@pytest.mark.parametrize("resolution", RESOLUTIONS[1:])
@pytest.mark.parametrize("protected", [False, True])
@pytest.mark.parametrize("ublock_enabled", [False, True])
def test_resolution_launch_geometry_and_display(
    monkeypatch, tmp_path, resolution, protected, ublock_enabled
):
    from foxprofile_ext import config
    from foxprofile_ext.files import native
    from foxprofile_ext.runtime import cache

    fingerprint = {
        "screen": {"width": 1920, "height": 1080, "availWidth": 1920, "availHeight": 1040},
        "window": {"outerWidth": 1800, "outerHeight": 1000, "screenX": 40, "screenY": 20},
        "navigator": {"platform": "Linux x86_64"},
    }
    original = copy.deepcopy(fingerprint)
    seen = {}

    class Display:
        def __init__(self, **kwargs):
            seen["display"] = kwargs
            self.proc = types.SimpleNamespace(pid=42)
            self.authority_path = "/tmp/test-authority"

        def get(self):
            return ":91"

        def authorize(self, _):
            pass

        def kill(self):
            pass

    def launch(**kwargs):
        seen["launch"] = kwargs
        raise RuntimeError("stop before browser start")

    monkeypatch.setattr(config, "extension_enabled", lambda: protected)
    monkeypatch.setattr(cache, "require_geoip_cache", lambda: None)
    monkeypatch.setattr(native, "browser_download_path", lambda _: "/tmp/downloads")
    monkeypatch.setattr(native, "native_camoufox", launch)
    monkeypatch.setattr(runner, "AsyncCamoufox", launch)
    monkeypatch.setattr(runner, "runtime_executable", lambda _: None)
    monkeypatch.setattr(runner, "HEADLESS", "virtual")
    monkeypatch.setattr(runner, "DATA_DIR", str(tmp_path))
    monkeypatch.setattr(runner, "load_or_create", lambda *_: fingerprint)
    monkeypatch.setattr(runner, "exit_ip", lambda *_: "203.0.113.1")
    monkeypatch.setattr(runner, "pin_geoip_locale", lambda *_: None)
    monkeypatch.setattr(runner, "_emit_runtime_metadata", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(runner, "VirtualDisplay", Display)
    monkeypatch.setattr(runner, "_PrivateVirtualDisplay", Display)
    monkeypatch.setattr(runner.xvfb, "sweep_stale", lambda: None)
    monkeypatch.setattr(runner.xvfb, "record", lambda *_: None)
    monkeypatch.setattr(runner.xvfb, "clear", lambda: None)

    assert (
        asyncio.run(
            runner.run_browser(
                "p",
                "None",
                "linux",
                locale="en-US",
                resolution=resolution,
                ublock_enabled=ublock_enabled,
            )
        )
        == 1
    )
    width, height = map(int, resolution.split("x"))
    assert seen["display"] == {"screen": f"{resolution}x24"}
    from camoufox.addons import DefaultAddons

    assert seen["launch"].get("exclude_addons", []) == (
        [] if ublock_enabled else [DefaultAddons.UBO]
    )
    geometry = seen["launch"]["config"]
    assert (geometry["screen.width"], geometry["screen.height"]) == (width, height)
    assert (geometry["window.outerWidth"], geometry["window.outerHeight"]) == (width, height)
    # Camoufox merges fingerprint values only into keys absent from config.
    merged = dict(geometry)
    merge_into(merged, from_fpgen(fingerprint, "150"))
    assert merged["screen.width"] == width and merged["screen.height"] == height
    assert merged["window.outerWidth"] == width and merged["window.outerHeight"] == height
    assert fingerprint == original


def test_runner_command_passes_resolution_for_automation_and_regular_launch():
    profile = Profile(name="p", resolution="1280x720")
    for automation in (False, True):
        command = process.runner_command(profile, automation=automation)
        assert command[command.index("--resolution") + 1] == "1280x720"
        assert ("--automation" in command) is automation


def test_auto_uses_original_display_policy(monkeypatch):
    from foxprofile_ext import config

    seen = {}
    monkeypatch.setattr(config, "extension_enabled", lambda: False)
    monkeypatch.setattr(runner.xvfb, "sweep_stale", lambda: None)
    monkeypatch.setattr(runner.xvfb, "record", lambda *_: None)

    class Display:
        def __init__(self, **kwargs):
            seen.update(kwargs)
            self.proc = types.SimpleNamespace(pid=42)

        def get(self):
            return ":91"

    monkeypatch.setattr(runner, "VirtualDisplay", Display)
    runner.start_virtual_display({"headless": "virtual", "fingerprint": {}})
    assert seen == {}


@pytest.mark.parametrize("enabled", [True, False])
@pytest.mark.parametrize("automation", [True, False])
def test_ublock_command_preserves_launch_options(enabled, automation):
    profile = Profile(name="p", resolution="1280x720", ublock_enabled=enabled)
    command = process.runner_command(profile, automation=automation)
    assert ("--disable-ublock" in command) is not enabled
    assert ("--automation" in command) is automation
    assert command[command.index("--resolution") + 1] == "1280x720"
    chrome = Profile(name="c", engine="chrome", ublock_enabled=enabled)
    assert "--disable-ublock" not in process.runner_command(chrome)
