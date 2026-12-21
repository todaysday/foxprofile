import logging
from dataclasses import asdict, dataclass
from secrets import choice
from uuid import uuid4

# Browser engines a profile can run on. A profile keeps its engine for life:
# the two keep incompatible browser data in the same directory.
logger = logging.getLogger(__name__)
ENGINES = ("camoufox", "chrome")
RESOLUTIONS_BY_OS = {
    "windows": (
        "1088x612",
        "1280x720",
        "1280x800",
        "1280x1024",
        "1344x756",
        "1366x768",
        "1382x864",
        "1440x810",
        "1440x900",
        "1440x960",
        "1488x930",
        "1536x864",
        "1536x960",
        "1568x882",
        "1600x900",
        "1600x1200",
        "1632x1020",
        "1680x1050",
        "1707x960",
        "1707x1067",
        "1760x990",
        "1824x1026",
        "1920x955",
        "1920x1080",
        "1920x1200",
        "1984x1116",
        "2048x1152",
        "2133x1200",
        "2176x1224",
        "2240x1260",
        "2560x1067",
        "2560x1080",
        "2560x1440",
        "2560x1600",
        "2637x1104",
        "2752x1152",
        "3072x1728",
        "3440x1440",
        "3638x1919",
        "3840x1600",
        "3840x2160",
        "4096x3072",
        "5120x1440",
        "7680x2160",
    ),
    "linux": (
        "1200x800",
        "1280x720",
        "1360x768",
        "1366x768",
        "1440x900",
        "1600x900",
        "1621x912",
        "1835x1147",
        "1920x1080",
        "1920x1200",
        "2048x1080",
        "2048x1152",
        "2133x1333",
        "2304x1296",
        "2458x1536",
        "2560x1440",
        "2944x1656",
        "3440x1440",
        "3840x2160",
        "4096x1152",
        "5120x1440",
    ),
    "macos": (
        "1280x800",
        "1280x832",
        "1296x810",
        "1440x900",
        "1470x956",
        "1512x982",
        "1536x960",
        "1710x1107",
        "1710x1112",
        "1728x1117",
        "1792x1120",
        "1800x1169",
        "1920x1080",
        "2048x1080",
        "2056x1329",
        "2304x1296",
        "2560x1440",
        "3440x1440",
        "3840x2160",
    ),
}
RESOLUTIONS = ("auto", *sorted({size for sizes in RESOLUTIONS_BY_OS.values() for size in sizes}))
RESOLUTION_PRESETS = {
    "small": (None, 1440),
    "medium": (1441, 1920),
    "large": (1921, None),
}


def preset_resolutions(preset: str, os_type: str) -> tuple[str, ...]:
    min_w, max_w = RESOLUTION_PRESETS[preset]

    def within_bounds(size: str) -> bool:
        width = int(size.split("x", maxsplit=1)[0])
        return (min_w is None or width >= min_w) and (max_w is None or width <= max_w)

    return tuple(size for size in RESOLUTIONS_BY_OS[os_type] if within_bounds(size))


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


@dataclass
class Profile:
    name: str
    proxy: str | None = None
    os_type: str = "windows"
    # None = follow the proxy's exit IP (Camoufox geoip); set to pin a value.
    timezone: str | None = None
    locale: str | None = None
    engine: str = "camoufox"
    # Local catalog identity. Portable profile archives deliberately omit it.
    profile_id: str = ""
    resolution: str = "auto"
    ublock_enabled: bool = False

    def __post_init__(self) -> None:
        if not self.profile_id:
            self.profile_id = str(uuid4())

    def to_dict(self) -> dict:
        return asdict(self)

    def to_portable_dict(self) -> dict:
        data = asdict(self)
        data.pop("profile_id", None)
        return data
