"""Creation defaults shared by the desktop, imports and protected catalog."""

import logging
import pathlib
from secrets import choice

from src.models.profile import (
    ENGINES,
    RESOLUTION_PRESETS,
    RESOLUTIONS,
    RESOLUTIONS_BY_OS,
    Profile,
    preset_resolutions,
)

logger = logging.getLogger(__name__)


def resolve_ublock(engine: str, enabled: bool | None) -> bool:
    if enabled is None:
        return engine == "chrome"
    if type(enabled) is not bool or (engine == "chrome" and not enabled):
        raise ValueError("Invalid ublock_enabled for engine")
    return enabled


def resolve_resolution(resolution: str, engine: str, os_type: str) -> str:
    """Resolve a creation preset once to an OS-supported concrete size."""
    if engine not in ENGINES or os_type not in RESOLUTIONS_BY_OS:
        raise ValueError("Invalid profile engine or OS")
    if engine == "chrome":
        if resolution != "auto":
            raise ValueError("Chrome supports only automatic resolution")
        return resolution
    if resolution == "auto":
        candidates = RESOLUTIONS_BY_OS[os_type]
    elif resolution in RESOLUTIONS:
        return resolution
    elif resolution in RESOLUTION_PRESETS:
        candidates = preset_resolutions(resolution, os_type)
    else:
        raise ValueError("Invalid resolution for engine")
    if not candidates:
        raise ValueError("No supported resolution for preset and OS")
    min_w, max_w = RESOLUTION_PRESETS.get(resolution, (None, None))
    try:
        from camoucat.fingerprints import Screen, generate_fingerprint

        fingerprint = generate_fingerprint(
            os=os_type,
            screen=Screen(min_width=min_w, max_width=max_w),
        )
        screen = fingerprint["screen"]
        selected = f"{screen['width']}x{screen['height']}"
        if selected in candidates:
            return selected
    except (ImportError, OSError, RuntimeError, ValueError, KeyError, TypeError) as error:
        logger.warning("Resolution generator unavailable: %s", error)
    return choice(candidates)


def saved_resolution(profile_dir: pathlib.Path) -> str | None:
    """Read only the saved screen. Never generate or repair a fingerprint here."""
    from src.core.config import FINGERPRINT_FILE
    from src.services.browser.fingerprint import _read_summary

    info = _read_summary(profile_dir / FINGERPRINT_FILE)
    if not info or not info["screen"]:
        return None
    size = info["screen"]
    if size not in RESOLUTIONS:
        raise ValueError("Unsupported screen in saved fingerprint")
    return size


def pin_auto_resolution(profile: Profile, directory: pathlib.Path) -> bool:
    if profile.engine != "camoufox" or profile.resolution != "auto":
        return False
    profile.resolution = saved_resolution(directory) or resolve_resolution(
        "auto", profile.engine, profile.os_type
    )
    return True
