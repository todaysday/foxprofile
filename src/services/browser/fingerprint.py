"""Per-profile fingerprint persistence.

Camoufox generates a fresh fingerprint on every launch unless one is passed
in. A profile that keeps its cookies but changes screen, GPU and fonts on each
launch looks like a spoofed browser, so the first launch generates a
fingerprint and every later launch reuses it from the profile's data dir.
"""

import json
import os
import pathlib
import re
from typing import Any

from ...core.config import FINGERPRINT_FILE
from ...core.logging import get_logger

logger = get_logger("browser.fingerprint")


def fingerprint_path(profile_dir: str) -> str:
    return os.path.join(profile_dir, FINGERPRINT_FILE)


def saved_resolution(profile_dir: pathlib.Path) -> str | None:
    """Read only the saved screen. Never generate or repair a fingerprint here."""
    from ...models.profile import RESOLUTIONS

    info = _read_summary(profile_dir / FINGERPRINT_FILE)
    if not info or not info["screen"]:
        return None
    size = info["screen"]
    if size not in RESOLUTIONS:
        raise ValueError("Unsupported screen in saved fingerprint")
    return size


def _align_browser_version(fingerprint: dict[str, Any]) -> None:
    """Use the same Firefox major version as Camoufox launch_options."""
    from camoucat.utils import resolve_verstr

    navigator = fingerprint.get("navigator", {})
    executable = os.environ.get("FOXPROFILE_CAMOUFOX_EXECUTABLE")
    if not navigator.get("userAgent"):
        return
    browser = pathlib.Path(executable) if executable else None
    major = resolve_verstr(browser).split(".", 1)[0]
    for key in ("userAgent", "appVersion"):
        if isinstance(navigator.get(key), str):
            navigator[key] = re.sub(r"(Firefox/|rv:)\d+\.\d+", rf"\g<1>{major}.0", navigator[key])


def load_or_create(profile_dir: str, os_type: str, resolution: str = "auto") -> dict[str, Any]:
    """Return the profile's saved fingerprint, generating it on first use."""
    path = pathlib.Path(fingerprint_path(profile_dir))
    if path.exists():
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            if data.get("os") == os_type and isinstance(data.get("fingerprint"), dict):
                return data["fingerprint"]
            logger.info("Fingerprint OS changed for %s, regenerating", profile_dir)
        except (OSError, ValueError) as e:
            logger.warning("Unreadable fingerprint in %s (%s), regenerating", path, e)

    from camoucat.fingerprints import generate_fingerprint

    from foxprofile_ext.config import extension_enabled

    options = {}
    if resolution == "auto" and extension_enabled() and os_type == "linux":
        resolution = "1366x768"
    if resolution != "auto":
        from camoucat.fingerprints import Screen

        width, height = map(int, resolution.split("x"))
        options["screen"] = Screen(
            min_width=width, max_width=width, min_height=height, max_height=height
        )
    fingerprint = generate_fingerprint(os=os_type, **options)
    if resolution != "auto":
        screen = fingerprint["screen"]
        if (screen["width"], screen["height"]) != (width, height):
            # Camoufox retries without constraints when fpgen has no exact match.
            from camoucat.fingerprints import handle_window_size

            screen.update(
                width=width,
                height=height,
                availWidth=width,
                availHeight=height,
                availLeft=0,
                availTop=0,
            )
            handle_window_size(fingerprint, width, height)
            fingerprint["window"].update(screenX=0, screenY=0)
    _align_browser_version(fingerprint)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps({"os": os_type, "fingerprint": fingerprint}),
        encoding="utf-8",
    )
    logger.info("Generated fingerprint for %s (%s)", profile_dir, os_type)
    return fingerprint


# The Chrome engine's equivalent of fingerprint.json (chrome_engine/persona.py).
CHROME_PERSONA_FILE = "chrome_persona.json"
# The locale kept for the exit IP's country, both engines (chrome_engine/geo.py).
GEO_LOCALE_FILE = "geo_locale.json"
# Files that make up a profile's identity rather than its browser data.
IDENTITY_FILES = (FINGERPRINT_FILE, CHROME_PERSONA_FILE, GEO_LOCALE_FILE)
_NAVIGATOR_PLATFORM = {"windows": "Win32", "macos": "MacIntel", "linux": "Linux x86_64"}


def reset(profile_dir: str) -> bool:
    """Delete the saved fingerprint so the next launch generates a new one."""
    removed = False
    for name in IDENTITY_FILES:
        path = pathlib.Path(profile_dir) / name
        if path.exists():
            path.unlink()
            removed = True
    return removed


_summary_cache: dict[str, tuple[float, dict[str, Any] | None]] = {}


def summary(profile_dir: str) -> dict[str, Any] | None:
    """Return the headline values of the saved fingerprint, if any.

    Cached by file mtime: the UI asks for every visible card on each refresh
    and the file is a few hundred KB.
    """
    path = pathlib.Path(fingerprint_path(profile_dir))
    reader = _read_summary
    if not path.exists():
        path = pathlib.Path(profile_dir) / CHROME_PERSONA_FILE
        reader = _read_chrome_summary
    try:
        mtime = path.stat().st_mtime
    except OSError:
        _summary_cache.pop(str(path), None)
        return None
    cached = _summary_cache.get(str(path))
    if cached and cached[0] == mtime:
        return cached[1]
    result = reader(path)
    _summary_cache[str(path)] = (mtime, result)
    return result


def _read_summary(path: pathlib.Path) -> dict[str, Any] | None:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    fp = data.get("fingerprint", {})
    navigator = fp.get("navigator", {}) or {}
    screen = fp.get("screen", {}) or {}
    # The stored userAgent carries the generator's Firefox version; Camoufox
    # rewrites it to the installed version at launch, so it is not reported.
    return {
        "os": data.get("os"),
        "platform": navigator.get("platform"),
        "screen": f"{screen.get('width')}x{screen.get('height')}" if screen.get("width") else None,
        "hardware_concurrency": navigator.get("hardwareConcurrency"),
    }


def _read_chrome_summary(path: pathlib.Path) -> dict[str, Any] | None:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    platform = data.get("platform")
    return {
        "os": platform,
        "platform": _NAVIGATOR_PLATFORM.get(platform),
        # The Chrome engine sets the screen only when headless; headed it is the
        # real monitor, so there is no stored value to report.
        "screen": None,
        "hardware_concurrency": data.get("hardware_concurrency"),
    }
