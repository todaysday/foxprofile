"""Private owner-side persistent-browser binding; no network listener fallback."""

from __future__ import annotations

import contextlib
import os
import re
import stat
import sys
from pathlib import Path

from .runtime import RuntimeUnavailable, installed_package_runtime

_COMPONENT = re.compile(r"^[A-Za-z0-9_@-][A-Za-z0-9_.@-]{0,127}$")


def validate_endpoint(endpoint: object) -> tuple[str, ...]:
    """Return strict namespace-relative components; never accept a caller URL."""
    if not isinstance(endpoint, str) or not endpoint.startswith("/tmp/"):
        raise RuntimeUnavailable("Automation owner pipe is invalid")
    parts = endpoint.removeprefix("/tmp/").split("/")
    if len(parts) < 2 or len(parts) > 8 or any(not _COMPONENT.fullmatch(part) for part in parts):
        raise RuntimeUnavailable("Automation owner pipe is invalid")
    if not parts[-1].endswith(".sock"):
        raise RuntimeUnavailable("Automation owner pipe is invalid")
    return tuple(parts)


def _private_directory(descriptor: int) -> None:
    info = os.fstat(descriptor)
    if (
        not stat.S_ISDIR(info.st_mode)
        or info.st_uid != os.getuid()
        or stat.S_IMODE(info.st_mode) != 0o700
    ):
        raise RuntimeUnavailable("Automation owner directory is not private")


def verify_owner_endpoint(private_tmp_path: str | Path, endpoint: object) -> None:
    from .transport import TransportError, pin_private_socket

    try:
        with pin_private_socket(private_tmp_path, endpoint):
            pass
    except TransportError:
        raise RuntimeUnavailable("Automation owner pipe could not be verified") from None


def prepare_owner_registry() -> None:
    """Run inside the confined child before any Playwright process is created."""
    if (
        not sys.platform.startswith("linux")
        or os.environ.get("HOME") != "/tmp"
        or os.environ.get("TMPDIR") != "/tmp"
        or os.environ.get("XDG_CACHE_HOME", "/tmp/.cache") != "/tmp/.cache"
    ):
        raise RuntimeUnavailable("Automation requires its private confined runtime")
    from ..config import extension_enabled

    if not extension_enabled():
        raise RuntimeUnavailable("Automation requires the protected runtime")
    installed_package_runtime()
    # This is a dedicated runner process. Set before starting Node so its
    # registry descriptors, socket parents and socket inherit owner-only modes.
    os.umask(0o077)
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    descriptor = os.open("/tmp", flags)
    try:
        _private_directory(descriptor)
        for part in (".cache", "ms-playwright", "b"):
            with contextlib.suppress(FileExistsError):
                os.mkdir(part, 0o700, dir_fd=descriptor)
            child = os.open(part, flags, dir_fd=descriptor)
            os.close(descriptor)
            descriptor = child
            _private_directory(descriptor)
        # Actual create/unlink proves writable registry rather than guessing
        # from mode bits or changing the pre-existing GeoIP mount.
        probe = ".foxprofile-registry-check"
        writable = os.open(
            probe, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=descriptor
        )
        os.close(writable)
        os.unlink(probe, dir_fd=descriptor)
    except OSError:
        raise RuntimeUnavailable("Automation registry is not privately writable") from None
    finally:
        os.close(descriptor)


async def bind_persistent_context(context: object, *, ready: bool) -> str:
    """Bind exactly the owner context after normal browser readiness preparation."""
    browser = context.browser
    if not ready or browser is None or list(browser.contexts) != [context]:
        raise RuntimeUnavailable("Automation persistent context is not ready")
    try:
        # title is required by Playwright 1.62; all keyword args stay absent.
        binding = await browser.bind("FoxProfile automation")
        endpoint = binding["endpoint"]
        verify_owner_endpoint("/tmp", endpoint)
    except Exception:
        # Driver exceptions can contain the private endpoint and launch options.
        # Never propagate those through the runner's ordinary diagnostic stream.
        raise RuntimeUnavailable("Automation browser binding failed") from None
    return endpoint
