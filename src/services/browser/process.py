import os
import pathlib
import subprocess
import sys
from collections.abc import Callable

from ...core.logging import get_logger
from ...models.profile import Profile
from . import display

logger = get_logger("browser.process")


_PROJECT_ROOT = str(pathlib.Path(__file__).parents[3])


def runner_command(profile: Profile, *, automation: bool = False) -> list[str]:
    """The runner for the profile's engine; both speak the same stdout protocol."""
    if type(automation) is not bool or (automation and profile.engine != "camoufox"):
        raise ValueError("Automation requires a Camoufox profile")
    if profile.engine == "chrome":
        runner = ["-m", "chrome_engine.runner"]
    else:
        runner = [os.path.join(pathlib.Path(__file__).parent, "runner.py")]
    return [
        sys.executable,
        *runner,
        profile.name,
        str(profile.proxy),
        profile.os_type,
        profile.timezone or "",
        profile.locale or "",
        *(["--resolution", profile.resolution] if profile.engine == "camoufox" else []),
        *(["--automation"] if automation else []),
        *(
            ["--disable-ublock"]
            if profile.engine == "camoufox" and not profile.ublock_enabled
            else []
        ),
    ]


def helper_command(action: str, profile_name: str, os_type: str, engine: str) -> list[str]:
    """Build the fixed cookie-helper command for a trusted runtime supervisor."""
    if action not in {"export", "import"}:
        raise ValueError("unknown cookie helper action")
    return [
        sys.executable,
        str(pathlib.Path(__file__).with_name("cookie_tool.py")),
        action,
        profile_name,
        os_type,
        engine,
    ]


def spawn_browser(profile: Profile) -> subprocess.Popen:
    """Spawn the browser subprocess for the given profile."""
    from foxprofile_ext.config import extension_enabled

    if extension_enabled():
        raise RuntimeError("Protected browser launch requires the runtime adapter")
    env = os.environ.copy()
    existing_pythonpath = env.get("PYTHONPATH", "")
    env["PYTHONPATH"] = _PROJECT_ROOT + (
        os.pathsep + existing_pythonpath if existing_pythonpath else ""
    )
    return subprocess.Popen(
        runner_command(profile),
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        cwd=pathlib.Path.cwd(),
        env=env,
        text=True,
        encoding="utf-8",
        errors="replace",
        bufsize=1,
    )


def terminate(proc: subprocess.Popen, name: str, timeout: int = 5) -> None:
    """Gracefully terminate a browser process, force-kill on timeout."""
    if proc.poll() is not None:
        return
    try:
        proc.terminate()
        try:
            proc.wait(timeout=timeout)
            logger.info("Browser %s terminated gracefully", name)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=1)
            logger.warning("Browser %s force killed after timeout", name)
    except Exception as e:
        logger.exception("Error terminating browser %s: %s", name, e)
    finally:
        cleanup(proc)


def cleanup(proc: subprocess.Popen) -> None:
    """Stop the Xvfb of a runner that exited without stopping it (killed, crashed)."""
    if proc.poll() is not None:
        display.stop_for_runner(proc.pid)


def wait_for_exit(
    proc: subprocess.Popen,
    name: str,
    notify_stopped: Callable[[], None],
    *,
    cleanup_runner: bool = True,
    on_exit: Callable[[int | None], None] | None = None,
) -> None:
    """Block until the process exits, then fire the callback."""
    returncode = None
    try:
        returncode = proc.wait()
    except Exception as e:
        logger.exception("Wait error for profile %s: %s", name, e)
    finally:
        # A runner that died on its own (crash, OOM kill) never ran its cleanup.
        # Protected launches are represented here by the trusted supervisor
        # process. Its owner has the host-namespace mapping needed to clean up
        # the runner's X server; a source-side PID lookup would be ambiguous.
        if cleanup_runner:
            cleanup(proc)
        try:
            if on_exit is not None:
                on_exit(returncode)
        finally:
            notify_stopped()
