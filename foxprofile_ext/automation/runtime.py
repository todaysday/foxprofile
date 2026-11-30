"""Accepted, measured owner artifacts for the automation contract.

This is an additional gate; it does not replace the existing Worker native
manifest. Reading it never launches a browser or downloads a dependency.
"""

from __future__ import annotations

import hashlib
import importlib.metadata
import json
import os
import platform
import re
import stat
import sys
import threading
from collections import OrderedDict
from pathlib import Path

from ..workers.manifest import architecture_name, canonical_digest

PLAYWRIGHT_VERSION = "1.62.0"
CAMOUFOX_VERSION = "0.5.10b2"
BROWSER_VERSION = "v159.0-beta.43"
MYURI_VERSION = "5.1.0"
MYURI_SOURCE_COMMIT = "43da392c62de81227647b545b9278da716f72cc4"
CURSORY_VERSION = "2.1.0"
RUNTIME_KEYS = frozenset(
    {
        "python_version",
        "playwright_version",
        "driver_version",
        "camoufox_version",
        "browser_version",
        "browser_sha256",
        "myuri_version",
        "myuri_source_commit",
        "cursory_version",
    }
)
NATIVE_CHECKS = frozenset(
    {
        "persistent_context",
        "native_pipe_bind",
        "private_registry",
        "long_path_connect",
        "symlink_rejection",
        "unrelated_uid_denied",
        "other_run_denied",
        "no_tcp_listener",
        "stop_save",
    }
)
_SHA256 = re.compile(r"^[a-f0-9]{64}$")
_PINS = {
    "playwright_version": PLAYWRIGHT_VERSION,
    "driver_version": PLAYWRIGHT_VERSION,
    "camoufox_version": CAMOUFOX_VERSION,
    "browser_version": BROWSER_VERSION,
    "myuri_version": MYURI_VERSION,
    "myuri_source_commit": MYURI_SOURCE_COMMIT,
    "cursory_version": CURSORY_VERSION,
}
_HASH_CACHE_LIMIT = 8
_HASH_CACHE: OrderedDict[tuple[int, ...], str] = OrderedDict()
_HASH_LOCK = threading.Lock()


class RuntimeUnavailable(RuntimeError):
    """Safe setup diagnostic without paths, environment, or package payloads."""


def validate_public_runtime(value: object) -> dict[str, str]:
    """Validate the exact public version shape, never an acceptance assertion."""
    if (
        not isinstance(value, dict)
        or set(value) != RUNTIME_KEYS
        or any(not isinstance(item, str) for item in value.values())
        or any(value.get(key) != pin for key, pin in _PINS.items())
        or not _SHA256.fullmatch(value.get("browser_sha256", ""))
    ):
        raise RuntimeUnavailable("Automation runtime metadata does not match contract v1")
    version = value["python_version"].split(".")
    if (
        len(version) != 3
        or any(not part.isdecimal() for part in version)
        or tuple(map(int, version[:2])) < (3, 11)
        or int(version[0]) != 3
    ):
        raise RuntimeUnavailable("Automation requires a supported Python 3.11+ runtime")
    return dict(value)


def validate_runtime_manifest(
    document: object, observed: dict[str, str], architecture: str
) -> dict[str, str]:
    """Compare installed artifacts with accepted evidence for this architecture."""
    if (
        not isinstance(document, dict)
        or document.get("format_version") != 1
        or document.get("contract_version") != 1
        or document.get("host_os") != "linux"
        or architecture not in {"x86_64", "aarch64"}
    ):
        raise RuntimeUnavailable("Automation manifest does not support this Linux runtime")
    runtimes = document.get("runtimes")
    entry = runtimes.get(architecture) if isinstance(runtimes, dict) else None
    if not isinstance(entry, dict) or entry.get("status") != "ACCEPTED":
        raise RuntimeUnavailable("Automation runtime has no accepted architecture manifest")
    runtime = validate_public_runtime(entry.get("runtime"))
    if any(observed.get(key) != value for key, value in runtime.items()):
        raise RuntimeUnavailable("Installed automation artifacts differ from accepted pins")
    wheel_hash = entry.get("myuri_wheel_sha256")
    if (
        not isinstance(wheel_hash, str)
        or not _SHA256.fullmatch(wheel_hash)
        or observed.get("myuri_wheel_sha256") != wheel_hash
    ):
        raise RuntimeUnavailable("Myuri source build artifact has not been verified")
    evidence = entry.get("native_evidence")
    pins = {"runtime": runtime, "myuri_wheel_sha256": wheel_hash}
    if (
        not isinstance(evidence, dict)
        or evidence.get("status") != "PASS"
        or evidence.get("architecture") != architecture
        or evidence.get("pins_sha256") != canonical_digest(pins)
        or not isinstance(evidence.get("checks"), dict)
        or any(evidence["checks"].get(check) is not True for check in NATIVE_CHECKS)
    ):
        raise RuntimeUnavailable("Automation runtime lacks matching native acceptance evidence")
    return runtime


def _read_json(path: Path, label: str) -> object:
    try:
        descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(descriptor, "rb") as stream:
            info = os.fstat(stream.fileno())
            if (
                not stat.S_ISREG(info.st_mode)
                or info.st_uid not in {0, os.getuid()}
                or info.st_mode & 0o022
                or info.st_size > 256 * 1024
            ):
                raise RuntimeUnavailable(f"Automation {label} is not a trusted regular file")
            return json.load(stream)
    except (OSError, ValueError, TypeError):
        raise RuntimeUnavailable(f"Automation {label} is unavailable or invalid") from None


def _artifact_identity(info: os.stat_result) -> tuple[int, ...]:
    return (
        info.st_dev,
        info.st_ino,
        info.st_uid,
        info.st_mode,
        info.st_nlink,
        info.st_size,
        info.st_mtime_ns,
        info.st_ctime_ns,
    )


def _file_hash(path: Path) -> str:
    """Reuse a digest only while the opened file and its path keep the measured identity."""
    try:
        descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(descriptor, "rb") as stream:
            info = os.fstat(stream.fileno())
            if (
                not stat.S_ISREG(info.st_mode)
                or info.st_uid not in {0, os.getuid()}
                or info.st_mode & 0o022
            ):
                raise RuntimeUnavailable("Automation artifact is not a trusted regular file")
            identity = _artifact_identity(info)
            # Serialize only executable measurement. Every caller still opens
            # and checks the actual file; all other pin metadata is reread by
            # load_runtime_manifest on admission, telemetry and preparation.
            with _HASH_LOCK:
                if _artifact_identity(os.fstat(stream.fileno())) != identity:
                    raise RuntimeUnavailable("Automation artifact changed during verification")
                digest = _HASH_CACHE.get(identity)
                if digest is None:
                    digest = hashlib.file_digest(stream, "sha256").hexdigest()
                if (
                    _artifact_identity(os.fstat(stream.fileno())) != identity
                    or _artifact_identity(os.stat(path, follow_symlinks=False)) != identity
                ):
                    raise RuntimeUnavailable("Automation artifact changed during verification")
                _HASH_CACHE[identity] = digest
                _HASH_CACHE.move_to_end(identity)
                while len(_HASH_CACHE) > _HASH_CACHE_LIMIT:
                    _HASH_CACHE.popitem(last=False)
                return digest
    except OSError:
        raise RuntimeUnavailable("Automation artifact could not be verified") from None


def installed_package_runtime() -> dict[str, str]:
    """Read package/driver metadata without importing a browser launcher."""
    try:
        versions = {
            f"{name}_version": importlib.metadata.version(name)
            for name in ("playwright", "camoufox", "myuri", "cursory")
        }
        driver = importlib.metadata.distribution("playwright").locate_file(
            "playwright/driver/package/package.json"
        )
        metadata = _read_json(Path(driver), "Playwright driver metadata")
        versions["driver_version"] = metadata["version"]
    except (importlib.metadata.PackageNotFoundError, KeyError, TypeError):
        raise RuntimeUnavailable("Required automation package or driver is unavailable") from None
    if any(versions[key] != pin for key, pin in _PINS.items() if key in versions):
        raise RuntimeUnavailable("Automation package or embedded driver version mismatch")
    return {"python_version": platform.python_version(), **versions}


def load_runtime_manifest(
    path: str | Path | None = None, *, browser_executable: str | Path | None = None
) -> dict[str, str]:
    """Fail closed unless accepted pins match the actual installed owner artifacts."""
    if not sys.platform.startswith("linux") or sys.version_info[:2] < (3, 11):
        raise RuntimeUnavailable("Automation requires protected Linux and Python 3.11+")
    path = path or os.environ.get("FOXPROFILE_AUTOMATION_MANIFEST")
    if not path or not Path(path).is_absolute():
        raise RuntimeUnavailable("Automation runtime manifest is not configured")
    document = _read_json(Path(path), "manifest")
    arch = architecture_name()
    entries = document.get("runtimes") if isinstance(document, dict) else None
    entry = entries.get(arch) if isinstance(entries, dict) else None
    if not isinstance(entry, dict) or entry.get("status") != "ACCEPTED":
        raise RuntimeUnavailable("Automation runtime has no accepted architecture manifest")
    # Myuri must be installed from the retained source-built wheel. Its direct
    # install provenance binds the installed distribution to the accepted hash;
    # the deployment manifest attests that wheel's immutable source revision.
    try:
        origin = json.loads(importlib.metadata.distribution("myuri").read_text("direct_url.json"))
        wheel_hash = origin["archive_info"]["hashes"]["sha256"]
    except (importlib.metadata.PackageNotFoundError, KeyError, TypeError, ValueError):
        raise RuntimeUnavailable(
            "Myuri requires a source-built wheel with install provenance"
        ) from None
    executable = browser_executable or os.environ.get("FOXPROFILE_CAMOUFOX_EXECUTABLE")
    if not executable or not Path(executable).is_absolute() or not os.access(executable, os.X_OK):
        raise RuntimeUnavailable("Automation browser executable is not configured")
    version = _read_json(Path(executable).parent / "version.json", "browser version")
    if not isinstance(version, dict):
        raise RuntimeUnavailable("Automation browser version is invalid")
    release = version.get("build", version.get("release", version.get("tag")))
    browser_version = f"v{str(version.get('version', '')).removeprefix('v')}-{release}"
    observed = {
        **installed_package_runtime(),
        "browser_version": browser_version,
        "browser_sha256": _file_hash(Path(executable)),
        "myuri_source_commit": MYURI_SOURCE_COMMIT,
        "myuri_wheel_sha256": wheel_hash,
    }
    return validate_runtime_manifest(document, observed, arch)
