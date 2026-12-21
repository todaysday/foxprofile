"""Offline owner-runtime contracts; no browser or native socket is started."""

from __future__ import annotations

import asyncio
import copy
import hashlib
import io
import json
import os
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from foxprofile_ext.automation import owner, runtime
from foxprofile_ext.dto import ProcessIdentity
from foxprofile_ext.runtime.registry import RuntimeRegistry, current_host_id
from foxprofile_ext.storage.capacity import CapacityLedger
from foxprofile_ext.storage.database import ExtensionDatabase
from foxprofile_ext.workers.manifest import canonical_digest


@pytest.fixture
def metadata():
    return {
        "python_version": "3.12.14",
        "playwright_version": "1.62.0",
        "driver_version": "1.62.0",
        "camoucat_version": "0.5.12",
        "browser_version": "v159.0-beta.51",
        "browser_sha256": "a" * 64,
        "myuri_version": "5.1.1",
        "myuri_source_commit": runtime.MYURI_SOURCE_COMMIT,
        "cursory_version": "2.1.0",
    }


@pytest.fixture
def manifest(metadata):
    # Explicit synthetic acceptance fixture; never a deployment artifact.
    entry = {
        "status": "ACCEPTED",
        "runtime": metadata,
        "myuri_wheel_sha256": "b" * 64,
        "native_evidence": {
            "status": "PASS",
            "architecture": "x86_64",
            "pins_sha256": canonical_digest({"runtime": metadata, "myuri_wheel_sha256": "b" * 64}),
            "checks": dict.fromkeys(runtime.NATIVE_CHECKS, True),
        },
    }
    return {
        "format_version": 1,
        "contract_version": 1,
        "host_os": "linux",
        "runtimes": {"x86_64": entry},
    }


def test_accepted_manifest_compares_every_observed_artifact(manifest, metadata):
    observed = {**metadata, "myuri_wheel_sha256": "b" * 64}
    assert runtime.validate_runtime_manifest(manifest, observed, "x86_64") == metadata
    for key in observed:
        changed = {**observed, key: "mismatch"}
        with pytest.raises(runtime.RuntimeUnavailable):
            runtime.validate_runtime_manifest(manifest, changed, "x86_64")


@pytest.mark.parametrize("architecture", ["aarch64", "i686", "darwin", ""])
def test_architecture_needs_its_own_accepted_hash(manifest, metadata, architecture):
    with pytest.raises(runtime.RuntimeUnavailable):
        runtime.validate_runtime_manifest(
            manifest, {**metadata, "myuri_wheel_sha256": "b" * 64}, architecture
        )


def test_acceptance_requires_pass_checks_and_evidence_bound_to_exact_pins(manifest, metadata):
    observed = {**metadata, "myuri_wheel_sha256": "b" * 64}
    for key in runtime.NATIVE_CHECKS:
        changed = copy.deepcopy(manifest)
        changed["runtimes"]["x86_64"]["native_evidence"]["checks"][key] = False
        with pytest.raises(runtime.RuntimeUnavailable, match="native acceptance"):
            runtime.validate_runtime_manifest(changed, observed, "x86_64")
    for field, replacement in (
        ("status", "NOT_RUN"),
        ("architecture", "aarch64"),
        ("pins_sha256", "c" * 64),
    ):
        changed = copy.deepcopy(manifest)
        changed["runtimes"]["x86_64"]["native_evidence"][field] = replacement
        with pytest.raises(runtime.RuntimeUnavailable, match="native acceptance"):
            runtime.validate_runtime_manifest(changed, observed, "x86_64")


@pytest.mark.parametrize(
    "patch",
    [
        {"browser_sha256": ""},
        {"python_version": "3.10.19"},
        {"driver_version": "1.61.1"},
        {"private_endpoint": "/tmp/private.sock"},
    ],
)
def test_public_metadata_is_exact_and_unsupported_versions_fail_closed(metadata, patch):
    with pytest.raises(runtime.RuntimeUnavailable):
        runtime.validate_public_runtime({**metadata, **patch})


def test_unconfigured_manifest_never_claims_acceptance(monkeypatch):
    monkeypatch.delenv("FOXPROFILE_AUTOMATION_MANIFEST", raising=False)
    with pytest.raises(runtime.RuntimeUnavailable):
        runtime.load_runtime_manifest()


def test_example_manifest_does_not_invent_binary_or_native_evidence():
    root = Path(__file__).resolve().parents[1]
    document = json.loads((root / "deploy/automation/runtime-manifest.example.json").read_text())
    assert document["runtimes"] == {}
    pins = json.loads((root / "deploy/automation/package-pins.json").read_text())
    assert pins["browser"]["architecture_hashes"] == {}
    assert pins["myuri"]["source"] == runtime.MYURI_SOURCE_COMMIT


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="Linux manifest file policy")
def test_read_manifest_refuses_symlinks_and_world_writable_files(tmp_path):
    source = tmp_path / "manifest.json"
    source.write_text("{}")
    source.chmod(0o644)
    link = tmp_path / "link.json"
    link.symlink_to(source)
    with pytest.raises(runtime.RuntimeUnavailable):
        runtime._read_json(link, "manifest")
    source.chmod(0o666)
    with pytest.raises(runtime.RuntimeUnavailable):
        runtime._read_json(source, "manifest")


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="Linux installed runtime")
def test_installed_embedded_driver_is_read_separately_from_package(monkeypatch, tmp_path):
    driver = tmp_path / "package.json"
    driver.write_text('{"version":"1.61.1"}')
    monkeypatch.setattr(
        runtime.importlib.metadata,
        "version",
        lambda name: {
            "playwright": "1.62.0",
            "camoucat": "0.5.12",
            "myuri": "5.1.1",
            "cursory": "2.1.0",
        }[name],
    )
    monkeypatch.setattr(
        runtime.importlib.metadata,
        "distribution",
        lambda _name: SimpleNamespace(locate_file=lambda _path: driver),
    )
    with pytest.raises(runtime.RuntimeUnavailable, match="embedded driver"):
        runtime.installed_package_runtime()


@pytest.mark.parametrize(
    "endpoint",
    [
        "ws://127.0.0.1:9000",
        "\0private",
        "/tmp/a/../b.sock",
        "/tmp//a/b.sock",
        "/tmp/a/./b.sock",
        "/tmp/a/b.sock?secret",
        "/tmp/a/b\x00.sock",
        "/private/a.sock",
        "/tmp/a/not-socket",
    ],
)
def test_owner_endpoint_rejects_fallbacks_traversal_and_ambiguous_components(endpoint):
    with pytest.raises(runtime.RuntimeUnavailable):
        owner.validate_endpoint(endpoint)


def test_bind_uses_existing_context_empty_kwargs_and_does_not_leak_endpoint(monkeypatch):
    calls = []

    class Browser:
        async def bind(self, *args, **kwargs):
            calls.append((args, kwargs))
            return {"endpoint": "/tmp/pw-fixture/browser/exact-run.sock"}

    browser = Browser()
    context = SimpleNamespace(browser=browser)
    browser.contexts = [context]
    verified = []
    monkeypatch.setattr(
        owner, "verify_owner_endpoint", lambda root, endpoint: verified.append((root, endpoint))
    )
    endpoint = asyncio.run(owner.bind_persistent_context(context, ready=True))
    assert calls == [(("FoxProfile automation",), {})]
    assert verified == [("/tmp", endpoint)]
    assert browser.contexts == [context]
    with pytest.raises(runtime.RuntimeUnavailable, match="not ready"):
        asyncio.run(owner.bind_persistent_context(context, ready=False))
    browser.contexts = [context, object()]
    with pytest.raises(runtime.RuntimeUnavailable, match="not ready"):
        asyncio.run(owner.bind_persistent_context(context, ready=True))
    assert len(calls) == 1


def test_bind_exception_is_safe_without_private_driver_launch_details(monkeypatch):
    async def bind(_title):
        raise RuntimeError("/tmp/private-runtime SECRET_PROXY SECRET_TOKEN")

    browser = SimpleNamespace(bind=bind)
    context = SimpleNamespace(browser=browser)
    browser.contexts = [context]
    with pytest.raises(runtime.RuntimeUnavailable) as error:
        asyncio.run(owner.bind_persistent_context(context, ready=True))
    assert str(error.value) == "Automation browser binding failed"
    assert error.value.__suppress_context__


@pytest.mark.parametrize("stop", [False, True])
def test_binding_deadline_and_shutdown_do_not_join_stalled_playwright_abort(monkeypatch, stop):
    from playwright._impl._browser import Browser
    from playwright._impl._connection import Channel

    async def exercise():
        loop = asyncio.get_running_loop()
        response, transport_error = loop.create_future(), loop.create_future()
        sent, abort_started, release_abort = asyncio.Event(), asyncio.Event(), asyncio.Event()
        shutdown = asyncio.Event()
        bind_tasks, commands = [], []

        async def wrap_api_call(callback, *_args):
            bind_tasks.append(asyncio.current_task())
            return await callback()

        async def abort(*_args):
            abort_started.set()
            await release_abort.wait()

        def send(_object, method, _params, timeout):
            commands.append((method, timeout))
            sent.set()
            return SimpleNamespace(future=response)

        connection = SimpleNamespace(
            _error=None,
            _transport=SimpleNamespace(on_error_future=transport_error),
            wrap_api_call=wrap_api_call,
            _send_message_to_server=send,
            _abort=abort,
            _on_event_listener_error=lambda *_args: None,
        )
        browser = Browser.__new__(Browser)
        browser._guid = "fixture-browser"
        browser._channel = Channel(connection, browser)
        context = SimpleNamespace(browser=browser)
        browser._contexts = [context]
        cleanup, messages = [], []
        if stop:
            from src.services.browser import runner

            context.pages = [SimpleNamespace(on=lambda *_args: None, is_closed=lambda: False)]
            context.on = lambda *_args: None

            class BrowserContext:
                async def __aenter__(self):
                    return context

                async def __aexit__(self, *_args):
                    cleanup.append("context")

            async def cleanup_control():
                cleanup.append("control")

            async def serve(_context, *, private_display):
                return SimpleNamespace(cleanup=cleanup_control), 12345, "fixture-token"

            monkeypatch.setattr(runner, "AsyncCamoucat", lambda **_kwargs: BrowserContext())
            for name in ("load_or_create", "camoufox_runtime_options"):
                monkeypatch.setattr(runner, name, lambda *_args, **_kwargs: {})
            for name in (
                "pin_geoip_locale",
                "start_virtual_display",
                "_emit_runtime_metadata",
                "browser_process_metadata",
            ):
                monkeypatch.setattr(runner, name, lambda *_args, **_kwargs: None)
            monkeypatch.setattr(runner, "exit_ip", lambda *_args: "192.0.2.1")
            monkeypatch.setattr(runner, "RESTORE_TABS", False)
            monkeypatch.setattr(runner, "_safe_print", messages.append)
            monkeypatch.setattr(runner, "_shutdown", shutdown)
            monkeypatch.setattr(runner.control, "serve", serve)
            monkeypatch.setattr(owner, "prepare_owner_registry", lambda: None)
            monkeypatch.setenv("FOXPROFILE_EXT_ENABLED", "false")
            task = asyncio.create_task(
                runner.run_browser("fixture", "", "linux", locale="en-US", automation=True)
            )
        else:
            task = asyncio.create_task(
                owner.bind_persistent_context(context, ready=True, shutdown=shutdown)
            )
        await asyncio.wait_for(sent.wait(), 1)
        if stop:
            shutdown.set()
        try:
            if stop:
                assert await asyncio.wait_for(task, 0.3) == 1
                assert cleanup == ["control", "context"]
                assert "BROWSER_STARTED" not in messages
            else:
                with pytest.raises(runtime.RuntimeUnavailable, match="binding failed"):
                    await asyncio.wait_for(task, 0.3)
            await asyncio.wait_for(abort_started.wait(), 1)
            assert commands == [("startServer", 0)]
            assert not bind_tasks[0].done()
        finally:
            release_abort.set()
            await asyncio.gather(*bind_tasks, return_exceptions=True)

    monkeypatch.setattr(owner, "AUTOMATION_STARTUP_TIMEOUT_SECONDS", 0.02)
    asyncio.run(exercise())


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="protected Linux runner")
def test_registry_readiness_preserves_geoip_and_requires_private_mount(monkeypatch, tmp_path):
    root = tmp_path / "private"
    root.mkdir(mode=0o700)
    geoip = root / ".cache/camoucore/geoip"
    geoip.mkdir(parents=True, mode=0o700)
    (root / ".cache").chmod(0o700)
    (geoip / "fixture").write_text("immutable")
    monkeypatch.setenv("FOXPROFILE_EXT_ENABLED", "true")
    monkeypatch.setenv("HOME", "/tmp")
    monkeypatch.setenv("TMPDIR", "/tmp")
    monkeypatch.setenv("XDG_CACHE_HOME", "/tmp/.cache")
    monkeypatch.setattr(owner, "installed_package_runtime", lambda: {})
    open_file = os.open
    monkeypatch.setattr(
        owner.os,
        "open",
        lambda path, *args, **kwargs: open_file(root if path == "/tmp" else path, *args, **kwargs),
    )
    masks = []
    monkeypatch.setattr(owner.os, "umask", lambda value: masks.append(value))
    owner.prepare_owner_registry()
    assert masks == [0o077]
    assert (root / ".cache/ms-playwright/b").stat().st_mode & 0o777 == 0o700
    assert list((root / ".cache/ms-playwright/b").iterdir()) == []
    assert (geoip / "fixture").read_text() == "immutable"
    root.chmod(0o755)
    with pytest.raises(runtime.RuntimeUnavailable, match="not private"):
        owner.prepare_owner_registry()


def test_registry_binding_requires_exact_automation_run_and_clears_only_terminal(
    metadata, tmp_path
):
    database = ExtensionDatabase(tmp_path / "state.sqlite3")
    ledger = CapacityLedger(database)
    ref = ledger.reserve(("profile-a",), current_host_id()).newly_reserved[0]
    with database.transaction() as connection:
        connection.execute(
            "UPDATE browser_runs SET automation_mode=1 WHERE run_id=?", (ref.run_id,)
        )
    registry = RuntimeRegistry(database, ledger)
    process = ProcessIdentity(101, 203)
    assert registry.register_supervisor(ref, current_host_id(), process)
    endpoint = "/tmp/pw-fixture/browser/own-run.sock"
    assert not registry.publish_automation(ref, ProcessIdentity(101, 204), endpoint, metadata)
    assert registry.publish_automation(ref, process, endpoint, metadata)
    descriptor = registry.get(ref).descriptor
    assert descriptor.automation_endpoint == endpoint
    assert descriptor.automation_runtime == metadata
    assert endpoint not in repr(descriptor)
    registry.clear_automation(ref)
    assert registry.get(ref).descriptor.automation_endpoint == endpoint
    with database.transaction() as connection:
        connection.execute("UPDATE browser_runs SET status='closed' WHERE run_id=?", (ref.run_id,))
    registry.clear_automation(ref)
    with database.read() as connection:
        assert tuple(
            connection.execute(
                "SELECT automation_endpoint,automation_runtime FROM runtime_descriptors WHERE run_id=?",
                (ref.run_id,),
            ).fetchone()
        ) == (None, None)


def test_owner_humanization_and_launch_flag_do_not_change_ordinary_runs(monkeypatch):
    from src.models.profile import Profile
    from src.services.browser import process, runner

    monkeypatch.setattr(runner, "runtime_executable", lambda _engine: None)
    assert runner.camoufox_runtime_options(False)["humanize"] is True
    assert runner.camoufox_runtime_options(False, automation=True)["humanize"] is False
    profile = Profile("example", os_type="windows")
    assert "--automation" not in process.runner_command(profile)
    command = process.runner_command(profile, automation=True)
    assert command[-1] == "--automation" and "windows" in command
    with pytest.raises(ValueError):
        process.runner_command(Profile("chrome-example", engine="chrome"), automation=True)


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="offline Linux supervisor IPC")
def test_unexpected_private_protocol_line_is_consumed_before_launcher_log(tmp_path):
    from tests.test_ext_supervisor import start_supervisor

    code = 'print(\'AUTOMATION:{"endpoint":"/tmp/private-canary/secret.sock"}\',flush=True)'
    _database, _ledger, _ref, process, _temporary = start_supervisor(tmp_path, code)
    output, error = process.communicate(timeout=10)
    assert "private-canary" not in output + error
    assert "AUTOMATION:" not in output + error


@pytest.mark.skipif(
    not sys.platform.startswith("linux"), reason="offline Linux supervisor protocol"
)
@pytest.mark.parametrize("stop_before_ready", [False, True])
def test_valid_binding_is_registered_before_ready_but_never_forwarded(
    monkeypatch, tmp_path, metadata, stop_before_ready
):
    from foxprofile_ext.runtime import supervisor
    from foxprofile_ext.storage.capacity import ProcessLiveness, RunStatus
    from foxprofile_ext.workers.profile_store import initialize_profile_sync_database

    database = ExtensionDatabase(tmp_path / "state.sqlite3")
    ledger = CapacityLedger(database)
    ref = ledger.reserve(("profile-a",), current_host_id()).newly_reserved[0]
    with database.transaction() as connection:
        connection.execute(
            "UPDATE browser_runs SET automation_mode=1 WHERE run_id=?", (ref.run_id,)
        )
    profile = tmp_path / "data/alpha"
    profile.mkdir(parents=True)
    if stop_before_ready:
        initialize_profile_sync_database(database)
        (profile / "fingerprint.json").write_text('{"os":"linux","fingerprint":{"fixture":1}}')
    private = tmp_path / "data/.foxprofile-runtime" / ref.run_id
    private.mkdir(mode=0o700, parents=True)
    endpoint = "/tmp/pw-private-canary/browser/exact-run.sock"
    details = {
        "namespace": "pid:[9000]",
        "display": None,
        "tmp_path": "/tmp",
        "xauthority_path": None,
        "browser_process": {"pid": 4, "start_ticks": 100},
    }
    lines = [
        "BOUNDARY:pid:[9000]",
        "RUNTIME:" + json.dumps(details),
        "AUTOMATION:" + json.dumps({"endpoint": endpoint}),
        "CONTROL:2345:private-control",
        "BROWSER_STARTED",
        "BROWSER_CLOSED",
    ]

    def protocol():
        for line in lines:
            if stop_before_ready and line == "BROWSER_STARTED":
                assert ledger.mark_stopping(ref)
            yield line + "\n"
            if line == "BROWSER_STARTED":
                stored = RuntimeRegistry(database, ledger).get(ref).descriptor
                assert stored.automation_endpoint == endpoint
                assert stored.automation_runtime == metadata
            if stop_before_ready and line == "BROWSER_STARTED":
                # Readiness must retain the stopping state while recording that
                # this exact browser generation now needs a clean save proof.
                assert ledger.get(ref).status is RunStatus.STOPPING
                with database.read() as connection:
                    row = connection.execute(
                        "SELECT storage_outcome FROM browser_run_placements WHERE run_id=?",
                        (ref.run_id,),
                    ).fetchone()
                assert row is not None and row["storage_outcome"] == "unsaved"

    child = SimpleNamespace(
        pid=3003,
        stdin=io.StringIO(),
        stdout=protocol(),
        returncode=0,
        wait=lambda **_kw: 0,
        poll=lambda: 0,
    )
    monkeypatch.setattr(supervisor.subprocess, "Popen", lambda *args, **kwargs: child)
    monkeypatch.setattr(supervisor.signal, "signal", lambda *args: None)
    monkeypatch.setattr(supervisor, "process_identity", lambda pid: ProcessIdentity(pid, 100))
    monkeypatch.setattr(supervisor, "_verified_namespace", lambda *_args: True)
    monkeypatch.setattr(
        supervisor, "_map_browser_process", lambda *_args: ProcessIdentity(4004, 100)
    )
    monkeypatch.setattr(supervisor, "_runtime_liveness", lambda *_args: ProcessLiveness.DEAD)
    monkeypatch.setattr(supervisor, "_process_group_liveness", lambda *_args: ProcessLiveness.DEAD)
    monkeypatch.setattr(
        supervisor,
        "build_confined_command",
        lambda spec, command, settings: (
            [sys.executable, "--bind", str(profile), "/profile", "--", *command],
            {},
        ),
    )
    checked = []
    monkeypatch.setattr(
        owner, "verify_owner_endpoint", lambda root, value: checked.append((root, value))
    )
    config = {
        "database_path": str(database.path),
        "host_id": current_host_id(),
        "profile_id": ref.profile_id,
        "run_id": ref.run_id,
        "profile_path": str(profile),
        "private_tmp_path": str(private),
        "code_root": str(Path(__file__).resolve().parents[1]),
        "runtime_paths": [sys.prefix],
        "settings": {},
        "command": [sys.executable, "-c", "pass"],
        "engine": "camoufox",
        "automation_mode": True,
        "automation_runtime": metadata,
        "track_local_browser_data": stop_before_ready,
    }
    output = io.StringIO()
    assert supervisor.supervise(io.StringIO(json.dumps(config)), output) == 0
    assert checked == [(private, endpoint)]
    assert "BROWSER_STARTED" in output.getvalue()
    assert "AUTOMATION:" not in output.getvalue() and endpoint not in output.getvalue()
    if stop_before_ready:
        assert ledger.get(ref).status is RunStatus.CLOSED
        assert RuntimeRegistry(database, ledger).get(ref) is None
        with database.read() as connection:
            saved = connection.execute(
                "SELECT p.storage_outcome, c.status FROM browser_run_placements p "
                "JOIN profile_sync_commits c ON c.run_id=p.run_id "
                "WHERE p.run_id=? AND c.profile_id=?",
                (ref.run_id, ref.profile_id),
            ).fetchone()
        assert tuple(saved) == ("saved", "committed")
    else:
        # Process death alone cannot release automation capacity without a save.
        assert ledger.get(ref).status is RunStatus.STOPPING


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="Linux installed runtime")
def test_runtime_loader_requires_installed_myuri_build_provenance(monkeypatch, tmp_path):
    document = tmp_path / "manifest.json"
    document.write_text(
        json.dumps({"runtimes": {runtime.architecture_name(): {"status": "ACCEPTED"}}})
    )
    monkeypatch.setattr(runtime.sys, "platform", "linux")
    monkeypatch.setattr(
        runtime.importlib.metadata,
        "distribution",
        lambda _name: SimpleNamespace(read_text=lambda _path: None),
    )
    with pytest.raises(runtime.RuntimeUnavailable, match="source-built wheel"):
        runtime.load_runtime_manifest(document)


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="Linux installed runtime")
def test_loader_hashes_actual_executable_and_reads_its_version(
    monkeypatch, tmp_path, manifest, metadata
):
    executable = tmp_path / "browser"
    executable.write_bytes(b"offline executable fixture; never execute")
    executable.chmod(0o700)
    (tmp_path / "version.json").write_text('{"version":"159.0","build":"beta.51"}')
    expected = {**metadata, "browser_sha256": hashlib.sha256(executable.read_bytes()).hexdigest()}
    entry = manifest["runtimes"]["x86_64"]
    entry["runtime"] = expected
    entry["native_evidence"]["pins_sha256"] = canonical_digest(
        {"runtime": expected, "myuri_wheel_sha256": "b" * 64}
    )
    path = tmp_path / "manifest.json"
    path.write_text(json.dumps(manifest))
    monkeypatch.setattr(runtime, "architecture_name", lambda: "x86_64")
    monkeypatch.setattr(
        runtime,
        "installed_package_runtime",
        lambda: {
            key: value
            for key, value in metadata.items()
            if key not in {"browser_version", "browser_sha256", "myuri_source_commit"}
        },
    )
    origin = {"archive_info": {"hashes": {"sha256": "b" * 64}}}
    monkeypatch.setattr(
        runtime.importlib.metadata,
        "distribution",
        lambda _name: SimpleNamespace(read_text=lambda _path: json.dumps(origin)),
    )
    assert runtime.load_runtime_manifest(path, browser_executable=executable) == expected
    executable.write_bytes(b"different executable bytes")
    with pytest.raises(runtime.RuntimeUnavailable, match="differ"):
        runtime.load_runtime_manifest(path, browser_executable=executable)


def test_package_pins_match_contract_metadata():
    import tomllib

    root = Path(__file__).resolve().parents[1]
    metadata = tomllib.loads((root / "pyproject.toml").read_text())
    assert metadata["project"]["requires-python"] == ">=3.11"
    requirements = (root / "requirements.txt").read_text()
    assert "playwright==1.62.0" in requirements
    assert "camoucat[geoip]==0.5.12" in requirements
    assert runtime.MYURI_SOURCE_COMMIT in requirements
    assert "cursory==2.1.0" in requirements
