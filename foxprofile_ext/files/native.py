"""Protected native-download preferences and pinned Playwright launch seam."""

from __future__ import annotations

import ast
import contextlib
import errno
import inspect
import json
import os
import stat
import textwrap
from importlib.metadata import version
from pathlib import Path
from typing import Any

from ..media import seed_media
from .storage import (
    _DIRECTORY_FLAGS,
    _FILE_FLAGS,
    Downloads,
    _open_absolute_directory,
    _same_file,
)

PLAYWRIGHT_NATIVE_VERSION = "1.62.0"


def browser_download_path(profile_root: Path) -> str:
    """Create shared Downloads folder and return its confined browser path."""
    root = Path(profile_root)
    basename = root.name
    if not basename or basename in {".", ".."} or "/" in basename or "\\" in basename:
        raise RuntimeError("Native browser Downloads path is unavailable")
    with Downloads(root, "native-downloads"):
        pass
    return f"/profile/{basename}/Downloads"


def firefox_download_preferences(directory: str) -> dict[str, object]:
    return {
        "browser.download.dir": directory,
        "browser.download.folderList": 2,
        "browser.download.useDownloadDir": True,
    }


def merge_chromium_download_preference(
    profile_root: Path, directory: str, *, webrtc_policy: str | None = None
) -> None:
    """Merge native launch preferences through the owned regular-file reader."""
    root_fd = -1
    default_fd = -1
    temp_name: str | None = None
    try:
        root_fd = _open_absolute_directory(Path(profile_root))
        try:
            default_fd = os.open("Default", _DIRECTORY_FLAGS, dir_fd=root_fd)
        except FileNotFoundError:
            os.mkdir("Default", mode=0o700, dir_fd=root_fd)
            default_fd = os.open("Default", _DIRECTORY_FLAGS, dir_fd=root_fd)

        try:
            prefs_fd = os.open("Preferences", _FILE_FLAGS, dir_fd=default_fd)
        except FileNotFoundError:
            prefs = {}
            original_stat = None
        except OSError as error:
            if error.errno == errno.ELOOP:
                raise RuntimeError("Native browser Preferences path is unavailable") from error
            raise
        else:
            try:
                prefs_stat = os.fstat(prefs_fd)
                if not stat.S_ISREG(prefs_stat.st_mode):
                    raise RuntimeError("Native browser Preferences path is unavailable")
                with os.fdopen(prefs_fd, "r", encoding="utf-8", closefd=False) as source:
                    prefs = json.load(source)
                original_stat = prefs_stat
            finally:
                os.close(prefs_fd)
        if not isinstance(prefs, dict):
            raise RuntimeError("Native browser Preferences are invalid")
        download = prefs.get("download")
        if download is None:
            download = prefs["download"] = {}
        if not isinstance(download, dict):
            raise RuntimeError("Native browser Preferences are invalid")
        download["default_directory"] = directory
        if webrtc_policy is not None:
            webrtc = prefs.get("webrtc")
            if not isinstance(webrtc, dict):
                webrtc = prefs["webrtc"] = {}
            webrtc["ip_handling_policy"] = webrtc_policy

        temp_name = f".foxprofile-native-prefs-{os.urandom(12).hex()}"
        temp_fd = os.open(
            temp_name,
            os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_CLOEXEC | os.O_NOFOLLOW,
            0o600,
            dir_fd=default_fd,
        )
        try:
            payload = json.dumps(prefs, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
            view = memoryview(payload)
            while view:
                written = os.write(temp_fd, view)
                if not written:
                    raise OSError("short Preferences write")
                view = view[written:]
            os.fsync(temp_fd)
        finally:
            os.close(temp_fd)

        _verify_preferences_directory(root_fd, default_fd)
        current = _stat_regular_at(default_fd, "Preferences")
        if original_stat is None:
            if current is not None:
                raise RuntimeError("Native browser Preferences changed during launch setup")
        elif current is None or not _same_file(original_stat, current, content=True):
            raise RuntimeError("Native browser Preferences changed during launch setup")
        os.rename(
            temp_name,
            "Preferences",
            src_dir_fd=default_fd,
            dst_dir_fd=default_fd,
        )
        temp_name = None
        os.fsync(default_fd)
    except (OSError, ValueError, json.JSONDecodeError) as error:
        raise RuntimeError("Native browser Preferences are unavailable") from error
    finally:
        if temp_name is not None and default_fd >= 0:
            with contextlib.suppress(FileNotFoundError):
                os.unlink(temp_name, dir_fd=default_fd)
        if default_fd >= 0:
            os.close(default_fd)
        if root_fd >= 0:
            os.close(root_fd)


def _stat_regular_at(directory_fd: int, name: str) -> os.stat_result | None:
    try:
        info = os.stat(name, dir_fd=directory_fd, follow_symlinks=False)
    except FileNotFoundError:
        return None
    if not stat.S_ISREG(info.st_mode):
        raise RuntimeError("Native browser Preferences path is unavailable")
    return info


def _verify_preferences_directory(root_fd: int, default_fd: int) -> None:
    current = os.stat("Default", dir_fd=root_fd, follow_symlinks=False)
    pinned = os.fstat(default_fd)
    if not stat.S_ISDIR(current.st_mode) or not _same_file(current, pinned):
        raise RuntimeError("Native browser Preferences path is unavailable")


def _driver_version(playwright_module: Any) -> str | None:
    package = (
        Path(playwright_module.__file__).resolve().parent / "driver" / "package" / "package.json"
    )
    try:
        data = json.loads(package.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    value = data.get("version") if isinstance(data, dict) else None
    return value if isinstance(value, str) else None


def _call_name(call: ast.Call) -> str:
    return ast.unparse(call.func)


def _parse_method(method: Any) -> ast.Module | None:
    try:
        return ast.parse(textwrap.dedent(inspect.getsource(method)))
    except (AttributeError, OSError, TypeError, IndentationError, SyntaxError):
        return None


def _launch_argument_map(api_type: type) -> dict[str, tuple[str, str | None]] | None:
    method = getattr(api_type, "launch_persistent_context", None)
    tree = _parse_method(method)
    if tree is None or not inspect.iscoroutinefunction(method):
        return None
    try:
        parameters = set(inspect.signature(method).parameters) - {"self"}
    except (TypeError, ValueError):
        return None
    call = next(
        (
            node
            for node in ast.walk(tree)
            if isinstance(node, ast.Call)
            and _call_name(node) == "self._impl_obj.launch_persistent_context"
        ),
        None,
    )
    if call is None:
        return None
    result: dict[str, tuple[str, str | None]] = {}
    for keyword in call.keywords:
        if keyword.arg is None:
            return None
        value = keyword.value
        transform = None
        if isinstance(value, ast.Name):
            parameter = value.id
        elif isinstance(value, ast.Call) and len(value.args) == 1:
            transform = _call_name(value)
            if transform not in {"to_milliseconds", "mapping.to_impl"}:
                return None
            if not isinstance(value.args[0], ast.Name):
                return None
            parameter = value.args[0].id
        else:
            return None
        if parameter not in parameters or parameter in result:
            return None
        result[parameter] = (keyword.arg, transform)
    if set(result) != parameters or result.get("user_data_dir") != ("userDataDir", None):
        return None
    return result


def _has_launch_preparation_shape(implementation: type, api_type: type) -> bool:
    launch = _parse_method(getattr(implementation, "launch_persistent_context", None))
    prepare = _parse_method(getattr(implementation, "_prepare_browser_context_params", None))
    api = _parse_method(getattr(api_type, "launch_persistent_context", None))
    if launch is None or prepare is None or api is None or _launch_argument_map(api_type) is None:
        return False
    launch_source = ast.unparse(launch)
    prepare_source = ast.unparse(prepare)
    api_source = ast.unparse(api)
    required_launch_steps = (
        "await self._prepare_browser_context_params(params)",
        "normalize_launch_params(params)",
        "self._channel.send_return_as_dict('launchPersistentContext', TimeoutSettings.launch_timeout, params)",
        "browser._connect_to_browser_type(",
        "context._initialize_har_from_options(",
        "return context",
    )
    return (
        all(step in launch_source for step in required_launch_steps)
        and "if 'acceptDownloads' in params:" in prepare_source
        and "'accept' if params['acceptDownloads'] else 'deny'" in prepare_source
        and "self._impl_obj.launch_persistent_context(" in api_source
        and "mapping.from_impl(" in api_source
    )


def validate_playwright_installation(
    python_version: str,
    driver_version: str | None,
    implementation: type,
    api_type: type,
) -> None:
    if python_version != PLAYWRIGHT_NATIVE_VERSION or driver_version != PLAYWRIGHT_NATIVE_VERSION:
        raise RuntimeError("Native browser Downloads require Playwright Python and driver 1.62.0")
    if (
        not inspect.iscoroutinefunction(getattr(implementation, "launch_persistent_context", None))
        or not inspect.iscoroutinefunction(
            getattr(implementation, "_prepare_browser_context_params", None)
        )
        or not _has_launch_preparation_shape(implementation, api_type)
    ):
        raise RuntimeError("Native browser Downloads cannot verify Playwright launch protocol")


async def _prepare_native_launch(
    browser_type: Any,
    user_data_dir: str | Path,
    options: dict[str, Any],
) -> tuple[Any, dict[str, Any], dict[str, Any]]:
    """Bind and prepare options with pinned Playwright, then set native mode."""
    try:
        import playwright
        from playwright._impl._async_base import mapping
        from playwright._impl._browser_type import normalize_launch_params
        from playwright._impl._helper import locals_to_params, to_milliseconds

        python_version = version("playwright")
        driver_version = _driver_version(playwright)
        impl = browser_type._impl_obj
        validate_playwright_installation(
            python_version, driver_version, type(impl), type(browser_type)
        )
        argument_map = _launch_argument_map(type(browser_type))
        if argument_map is None:
            raise RuntimeError("Native browser Downloads cannot verify Playwright launch protocol")
        signature = inspect.signature(browser_type.launch_persistent_context)
        bound = signature.bind(user_data_dir, **options)
        bound.apply_defaults()
        public_values = bound.arguments
        internal_values = {}
        for public_name, (internal_name, transform) in argument_map.items():
            value = public_values[public_name]
            if public_name == "user_data_dir":
                value = impl._user_data_dir(value)
            elif transform == "to_milliseconds":
                value = to_milliseconds(value)
            elif transform == "mapping.to_impl":
                value = mapping.to_impl(value)
            internal_values[internal_name] = value
        params = locals_to_params({"self": impl, **internal_values})
        await impl._prepare_browser_context_params(params)
        if params.get("acceptDownloads") not in {None, "accept", "deny"}:
            raise RuntimeError("Native browser Downloads cannot verify Playwright launch protocol")
        params["acceptDownloads"] = "internal-browser-default"
        normalize_launch_params(params)
        return impl, params, public_values
    except RuntimeError:
        raise
    except Exception as error:
        raise RuntimeError(
            "Native browser Downloads require Playwright Python and driver 1.62.0"
        ) from error


async def launch_persistent_context_native(
    browser_type: Any,
    user_data_dir: str | Path,
    **options: Any,
) -> Any:
    """Use pinned Playwright wiring while selecting the native download mode."""
    try:
        from playwright._impl._async_base import mapping
        from playwright._impl._connection import from_channel
        from playwright._impl._helper import TimeoutSettings
    except Exception as error:
        raise RuntimeError(
            "Native browser Downloads require Playwright Python and driver 1.62.0"
        ) from error
    impl, params, public_values = await _prepare_native_launch(browser_type, user_data_dir, options)
    result = await impl._channel.send_return_as_dict(
        "launchPersistentContext", TimeoutSettings.launch_timeout, params
    )
    browser = from_channel(result["browser"])
    traces_dir = public_values["traces_dir"]
    browser._connect_to_browser_type(impl, str(traces_dir) if traces_dir is not None else None)
    context = from_channel(result["context"])
    await context._initialize_har_from_options(
        record_har_content=public_values["record_har_content"],
        record_har_mode=public_values["record_har_mode"],
        record_har_omit_content=public_values["record_har_omit_content"],
        record_har_path=public_values["record_har_path"],
        record_har_url_filter=public_values["record_har_url_filter"],
    )
    return mapping.from_impl(context)


class _NativeBrowserTypeFacade:
    def __init__(self, browser_type: Any):
        self._browser_type = browser_type

    async def launch_persistent_context(self, *args: Any, **options: Any) -> Any:
        if len(args) > 1:
            raise TypeError("launch_persistent_context accepts one positional user_data_dir")
        user_data_dir = args[0] if args else options.pop("user_data_dir")
        prefs = dict(options.get("firefox_user_prefs") or {})
        prefs.setdefault("media.eme.enabled", True)
        prefs.setdefault("media.gmp-manager.updateEnabled", True)
        for plugin in ("gmp-widevinecdm", "gmp-gmpopenh264"):
            prefs.setdefault(f"media.{plugin}.enabled", True)
            # Include bundled download metadata when the update service omits a plugin.
            prefs.setdefault(f"media.{plugin}.forceInstall", True)
        seed_media(Path(user_data_dir), options.get("executable_path"), prefs)
        options["firefox_user_prefs"] = prefs
        return await launch_persistent_context_native(self._browser_type, user_data_dir, **options)

    def __getattr__(self, name: str) -> Any:
        return getattr(self._browser_type, name)


class _CamoufoxPlaywrightFacade:
    def __init__(self, playwright: Any):
        self._playwright = playwright
        self.firefox = _NativeBrowserTypeFacade(playwright.firefox)

    def __getattr__(self, name: str) -> Any:
        return getattr(self._playwright, name)


def native_camoufox(**launch_options: Any) -> Any:
    """Preserve Camoufox setup while routing persistent launch through the helper."""
    from camoucat.async_api import AsyncCamoucat, AsyncNewBrowser
    from playwright.async_api import PlaywrightContextManager

    class NativeAsyncCamoucat(AsyncCamoucat):
        async def __aenter__(self):
            playwright = await PlaywrightContextManager.__aenter__(self)
            try:
                self.browser = await AsyncNewBrowser(
                    _CamoufoxPlaywrightFacade(playwright), **self.launch_options
                )
            except BaseException as error:
                await PlaywrightContextManager.__aexit__(
                    self, type(error), error, error.__traceback__
                )
                raise
            return self.browser

    return NativeAsyncCamoucat(**launch_options)
