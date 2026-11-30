"""Exact local launch, stopping, save retry, and live-owner regressions; no browser."""

import io
import json
import os
import sys
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from foxprofile_ext.application import ProtectedApplication
from foxprofile_ext.auth import AuthService
from foxprofile_ext.automation import owner
from foxprofile_ext.automation.service import AutomationService
from foxprofile_ext.capacity import CapacityService
from foxprofile_ext.dto import PrincipalDTO, PrincipalKind, ProcessIdentity, ProfileRefDTO, Role
from foxprofile_ext.policy import require_profile_access
from foxprofile_ext.runtime import processes, supervisor
from foxprofile_ext.runtime.coordinator import RuntimeCoordinator
from foxprofile_ext.runtime.processes import RuntimeSupervisor
from foxprofile_ext.runtime.registry import RuntimeRegistry, current_host_id
from foxprofile_ext.storage import (
    AssignmentDAO,
    CapacityLedger,
    ExtensionDatabase,
    SessionDAO,
    UserDAO,
)
from foxprofile_ext.storage.automation import AutomationSessionDAO
from foxprofile_ext.storage.capacity import ProcessLiveness, RunStatus, bind_personal_launch
from foxprofile_ext.workers import profile_store
from src.models.profile import Profile
from src.services.browser.launcher import BrowserLauncher
from tests.test_ext_automation_runtime import metadata as metadata

pytestmark = pytest.mark.skipif(not sys.platform.startswith("linux"), reason="Linux runtime")
SERVICE = PrincipalDTO("fixture-service", PrincipalKind.SERVICE)


def _eventually(check):
    deadline = time.monotonic() + 2
    while not check():
        assert time.monotonic() < deadline, "fixture lifecycle did not settle"
        time.sleep(0.005)


@pytest.fixture
def local(tmp_path, monkeypatch, metadata):
    database = ExtensionDatabase(tmp_path / "state.sqlite3")
    ledger = CapacityLedger(database)
    profile = Profile("alpha", profile_id="profile-a", os_type="linux")
    directory = tmp_path / "data" / profile.name
    directory.mkdir(parents=True)
    (directory / "fingerprint.json").write_text('{"os":"linux","fingerprint":{"fixture":1}}')
    (directory / "cookies.sqlite").write_bytes(b"saved-browser-data")
    profile_store.initialize_profile_sync_database(database)
    capacity = CapacityService(ledger, AssignmentDAO(database))
    catalog = SimpleNamespace(
        lock_path=str(tmp_path / "catalog.lock"), get_profile=lambda _id: profile
    )

    def make_runtime():
        return RuntimeSupervisor(
            database,
            data_dir=directory.parent,
            code_root=Path.cwd(),
            runtime_paths=(Path(sys.prefix),),
            capacity=capacity,
            profile_by_name=lambda _name: profile,
            authorize=lambda actor, _ref: actor,
            lock_path=catalog.lock_path,
        )

    fixture = SimpleNamespace(
        database=database,
        ledger=ledger,
        profile=profile,
        directory=directory,
        capacity=capacity,
        catalog=catalog,
        runtime=make_runtime(),
        make_runtime=make_runtime,
    )
    monkeypatch.setattr(supervisor, "process_identity", lambda pid: ProcessIdentity(pid, 100))
    monkeypatch.setattr(supervisor.signal, "signal", lambda *_args: None)
    monkeypatch.setattr(supervisor, "_verified_namespace", lambda *_args: True)
    monkeypatch.setattr(
        supervisor, "_map_browser_process", lambda *_args: ProcessIdentity(4004, 100)
    )
    monkeypatch.setattr(supervisor, "_runtime_liveness", lambda *_args: ProcessLiveness.DEAD)
    monkeypatch.setattr(supervisor, "_process_group_liveness", lambda *_args: ProcessLiveness.DEAD)
    monkeypatch.setattr(processes, "probe_process", lambda *_args: ProcessLiveness.DEAD)
    monkeypatch.setattr(processes, "_runtime_liveness", lambda *_args: ProcessLiveness.DEAD)
    monkeypatch.setattr(owner, "verify_owner_endpoint", lambda *_args: None)
    monkeypatch.setattr(
        supervisor,
        "build_confined_command",
        lambda _spec, command, _settings: (
            [sys.executable, "--bind", str(directory), "/profile", "--", *command],
            {},
        ),
    )

    def supervise(*, stop_at=None, returncode=0, stall=False):
        dao = AutomationSessionDAO(database)
        records = []
        admission = ledger.reserve(
            [profile.profile_id],
            fixture.runtime.host_id,
            automation=True,
            on_reserved=lambda connection, run: records.append(
                dao.create_in_transaction(
                    connection,
                    service_id=SERVICE.subject_id,
                    request_id="request-a",
                    client_tag="fixture",
                    profile_id=profile.profile_id,
                    run=run,
                    now=time.time(),
                )
            ),
        )
        ref = admission.newly_reserved[0]
        fixture.ref, fixture.dao, fixture.session = ref, dao, records[0]
        private = directory.parent / ".foxprofile-runtime" / ref.run_id
        private.mkdir(mode=0o700, parents=True)
        lines = [
            "BOUNDARY:pid:[9000]",
            "RUNTIME:"
            + json.dumps(
                {
                    "namespace": "pid:[9000]",
                    "display": None,
                    "tmp_path": "/tmp",
                    "xauthority_path": None,
                    "browser_process": {"pid": 4, "start_ticks": 100},
                }
            ),
            'AUTOMATION:{"endpoint":"/tmp/pw-fixture/browser/exact.sock"}',
            "CONTROL:2345:fixture-control",
            "BROWSER_STARTED",
            "BROWSER_CLOSED",
        ]
        consumed, signals = [], []
        killed = threading.Event()

        def protocol():
            for line in lines:
                if stall and line.startswith("AUTOMATION:"):
                    assert killed.wait(1)
                    return
                if stop_at and line.startswith(stop_at):
                    assert ledger.mark_stopping(ref)
                consumed.append(line.split(":", 1)[0])
                yield line + "\n"
                if stop_at and line == "BROWSER_STARTED":
                    assert ledger.get(ref).status is RunStatus.STOPPING

        child = SimpleNamespace(
            pid=3003,
            stdin=io.StringIO(),
            stdout=protocol(),
            returncode=None if stall else returncode,
        )

        def wait(**_kwargs):
            if child.returncode is None:
                raise supervisor.subprocess.TimeoutExpired("fixture", 0)
            return child.returncode

        def signal_group(_identity, signum):
            signals.append(signum)
            if signum == supervisor.signal.SIGKILL:
                child.returncode = -9
                killed.set()
            return True

        child.wait, child.poll = wait, lambda: child.returncode
        monkeypatch.setattr(supervisor.subprocess, "Popen", lambda *_args, **_kwargs: child)
        if stall:
            monkeypatch.setattr(supervisor, "AUTOMATION_STARTUP_TIMEOUT_SECONDS", 0.02)
            monkeypatch.setattr(supervisor, "_signal_group", signal_group)
        config = dict(
            database_path=str(database.path),
            host_id=fixture.runtime.host_id,
            profile_id=ref.profile_id,
            run_id=ref.run_id,
            profile_path=str(directory),
            private_tmp_path=str(private),
            code_root=str(Path.cwd()),
            runtime_paths=[sys.prefix],
            settings={},
            command=[sys.executable, "-c", "pass"],
            engine="camoufox",
            automation_mode=True,
            automation_runtime=metadata,
            track_local_browser_data=True,
        )
        output = io.StringIO()
        result = supervisor.supervise(io.StringIO(json.dumps(config)), output)
        fixture.consumed, fixture.output, fixture.signals = consumed, output.getvalue(), signals
        return result

    fixture.supervise = supervise
    yield fixture
    _eventually(lambda: not fixture.runtime._save_retries)
    fixture.runtime.close_unpublished()


@pytest.mark.parametrize("stop_at", [None, "AUTOMATION:", "BROWSER_STARTED"])
def test_stopping_binding_drains_protocol_and_records_one_save(local, stop_at):
    assert local.supervise(stop_at=stop_at) == 0
    assert local.consumed == [
        "BOUNDARY",
        "RUNTIME",
        "AUTOMATION",
        "CONTROL",
        "BROWSER_STARTED",
        "BROWSER_CLOSED",
    ]
    assert "AUTOMATION:" not in local.output
    assert local.ledger.get(local.ref).status is RunStatus.CLOSED
    assert local.dao.reconcile_terminal(local.session.session_id).state == "closed"
    assert not local.ledger.active_runs()
    with local.database.read() as connection:
        assert (
            connection.execute(
                "SELECT COUNT(*) FROM profile_sync_commits WHERE status='committed'"
            ).fetchone()[0]
            == 1
        )
        assert tuple(
            connection.execute(
                "SELECT automation_endpoint,automation_runtime FROM runtime_descriptors"
            ).fetchone()
        ) == (None, None)


def _failed_save(local, monkeypatch):
    original = profile_store._profile_content

    def unreadable(*_args):
        raise profile_store.ProfileStoreError("TRANSFER_INVALID", "Transient fixture read failure")

    monkeypatch.setattr(profile_store, "_profile_content", unreadable)
    assert local.supervise(stop_at="AUTOMATION:") == 0
    monkeypatch.setattr(profile_store, "_profile_content", original)
    assert local.ledger.get(local.ref).status is RunStatus.STOPPING
    assert profile_store.local_clean_exit(local.database, local.ref) is not None
    with local.database.read() as connection:
        assert connection.execute("SELECT COUNT(*) FROM profile_sync_commits").fetchone()[0] == 0


@pytest.mark.parametrize("trigger", ["stop", "restart", "maintenance", "watcher"])
def test_transient_local_save_failure_retries_through_runtime_owner(
    local, monkeypatch, metadata, trigger
):
    _failed_save(local, monkeypatch)
    service = None
    if trigger == "restart":
        local.runtime.close_unpublished()
        local.runtime = local.make_runtime()
        report = local.runtime.recover()
        assert report.uncertain == 1
    elif trigger == "maintenance":
        coordinator = RuntimeCoordinator(
            local.capacity,
            local.ledger,
            local.runtime,
            SimpleNamespace(),
            profile_by_id=local.catalog.get_profile,
            authorize=lambda actor, _ref: actor,
            lock_path=local.catalog.lock_path,
        )
        service = AutomationService(
            local.database,
            local.catalog,
            SimpleNamespace(current_principal=lambda actor: actor),
            coordinator,
            manifest_loader=lambda: metadata,
            background=False,
        )
        service.maintain()
    elif trigger == "watcher":
        local.runtime._watch(local.ref, SimpleNamespace(wait=lambda: 0))
    else:
        assert local.runtime.request_stop(local.ref.profile_id, local.ref.run_id, 1)
    try:
        _eventually(lambda: local.ledger.get(local.ref).status is RunStatus.CLOSED)
        _eventually(lambda: not local.runtime._save_retries)
        assert local.runtime.request_stop(local.ref.profile_id, local.ref.run_id, 0)
        assert local.dao.reconcile_terminal(local.session.session_id).state == "closed"
        with local.database.read() as connection:
            receipt = tuple(
                connection.execute(
                    "SELECT receipt_id,target_revision FROM profile_sync_commits"
                ).fetchone()
            )
            assert (
                connection.execute("SELECT COUNT(*) FROM profile_sync_commits").fetchone()[0] == 1
            )
            assert (
                connection.execute("SELECT storage_outcome FROM browser_run_placements").fetchone()[
                    0
                ]
                == "saved"
            )
        assert (
            profile_store.record_local_session(
                local.database, local.ref, local.directory, "camoufox"
            ).receipt_id
            == receipt[0]
        )
        assert not local.ledger.active_runs()
    finally:
        if service is not None:
            service.shutdown()


@pytest.mark.parametrize("change", ["content", "identity", "supervisor", "later", "unknown"])
def test_local_save_retry_rejects_changed_or_unverifiable_owner(local, monkeypatch, change):
    _failed_save(local, monkeypatch)
    if change == "content":
        path = local.directory / "cookies.sqlite"
        before = path.stat()
        path.write_bytes(b"changed-browser-da")
        os.utime(path, ns=(before.st_atime_ns, before.st_mtime_ns))
    elif change == "identity":
        (local.directory / "fingerprint.json").write_text(
            '{"os":"linux","fingerprint":{"changed":1}}'
        )
    elif change == "supervisor":
        with local.database.transaction() as connection:
            connection.execute("UPDATE runtime_descriptors SET supervisor_start_ticks=101")
    elif change == "later":
        with local.database.transaction() as connection:
            connection.execute(
                "INSERT INTO browser_runs(run_id,profile_id,host_id,status,created_at) VALUES ('later',?,'local','cancelled',?)",
                (local.ref.profile_id, time.time()),
            )
    else:
        monkeypatch.setattr(processes, "_runtime_liveness", lambda *_args: ProcessLiveness.UNKNOWN)
    assert not local.runtime.request_stop(local.ref.profile_id, local.ref.run_id, 0.3)
    _eventually(lambda: not local.runtime._save_retries)
    assert local.ledger.get(local.ref).status is RunStatus.STOPPING
    with local.database.read() as connection:
        assert connection.execute("SELECT COUNT(*) FROM profile_sync_commits").fetchone()[0] == 0


def test_abnormal_exit_has_no_retryable_clean_proof(local):
    assert local.supervise(returncode=1) == 1
    assert profile_store.local_clean_exit(local.database, local.ref) is None
    assert not local.runtime.request_stop(local.ref.profile_id, local.ref.run_id, 0.05)
    assert local.ledger.get(local.ref).status is RunStatus.STOPPING


def test_unverified_boundary_cannot_attest_a_clean_local_exit(local, monkeypatch):
    monkeypatch.setattr(supervisor, "_runtime_liveness", lambda *_args: ProcessLiveness.UNKNOWN)
    assert local.supervise() == 0
    assert profile_store.local_clean_exit(local.database, local.ref) is None
    assert local.ledger.active_runs()


def test_stop_does_not_join_a_blocked_save_retry(local, monkeypatch):
    _failed_save(local, monkeypatch)
    entered, resume = threading.Event(), threading.Event()
    save = profile_store.record_local_session

    def blocked(*args, **kwargs):
        entered.set()
        assert resume.wait(2)
        return save(*args, **kwargs)

    monkeypatch.setattr(profile_store, "record_local_session", blocked)
    try:
        before = time.monotonic()
        assert not local.runtime.request_stop(local.ref.profile_id, local.ref.run_id, 0.02)
        assert time.monotonic() - before < 0.3
        assert entered.wait(0.5)
        assert local.ledger.get(local.ref).status is RunStatus.STOPPING
        assert len(local.runtime._save_retries) == 1
        assert not local.runtime.request_stop(local.ref.profile_id, local.ref.run_id, 0.01)
        assert len(local.runtime._save_retries) == 1
    finally:
        resume.set()
    _eventually(lambda: local.ledger.get(local.ref).status is RunStatus.CLOSED)


def test_startup_watchdog_kills_unresponsive_bind_without_clean_save(local):
    assert local.supervise(stall=True) == -9
    assert local.signals == [supervisor.signal.SIGTERM, supervisor.signal.SIGKILL]
    assert "BROWSER_STARTED" not in local.output
    assert profile_store.local_clean_exit(local.database, local.ref) is None
    assert local.ledger.get(local.ref).status is RunStatus.STOPPING


def _personal_accounts(database, profile_id):
    users, sessions, assignments = UserDAO(database), SessionDAO(database), AssignmentDAO(database)
    users.bootstrap_admin("admin", "admin", "fixture-hash")
    users.create("user", "user", "fixture-hash")
    now = time.time()
    sessions.create("admin-session", "admin", "admin-hash", now, now + 600)
    sessions.create("user-session", "user", "user-hash", now, now + 600)
    assignments.grant("user", profile_id)
    return (
        users,
        sessions,
        assignments,
        PrincipalDTO("admin", PrincipalKind.PERSONAL, Role.ADMIN, "admin-session"),
        PrincipalDTO("user", PrincipalKind.PERSONAL, Role.USER, "user-session"),
    )


def test_revocation_after_final_authorization_cancels_before_spawn(local, monkeypatch):
    users, sessions, assignments, admin, actor = _personal_accounts(
        local.database, local.profile.profile_id
    )
    auth = AuthService(users, sessions, assignments, lambda _id: True)
    application = ProtectedApplication(auth, local.catalog, assignments, local.ledger)

    def authorize(principal, ref):
        current = auth.validate_principal(principal)
        require_profile_access(current, ref, assignments.is_assigned)
        return current

    launcher = BrowserLauncher(local.runtime)
    entered, resume = threading.Event(), threading.Event()
    start = launcher.start_thread

    def paused(*args, **kwargs):
        entered.set()
        assert resume.wait(2)
        return start(*args, **kwargs)

    monkeypatch.setenv("FOXPROFILE_EXT_ENABLED", "true")
    monkeypatch.setattr(launcher, "start_thread", paused)
    spawned = []
    monkeypatch.setattr(
        processes.subprocess, "Popen", lambda *_args, **_kwargs: spawned.append(True)
    )
    coordinator = RuntimeCoordinator(
        local.capacity,
        local.ledger,
        local.runtime,
        launcher,
        profile_by_id=local.catalog.get_profile,
        authorize=authorize,
        lock_path=local.catalog.lock_path,
    )
    result = []
    thread = threading.Thread(
        target=lambda: result.extend(
            coordinator.reserve_and_start(
                actor, [ProfileRefDTO(local.profile.profile_id, local.profile.name)]
            )
        )
    )
    thread.start()
    try:
        assert entered.wait(2)
        application.replace_assignments(admin, actor.subject_id, [])
        assert not local.ledger.active_runs()
    finally:
        resume.set()
        thread.join(2)
    assert not thread.is_alive() and not spawned
    assert result[0].state == "failed"


@pytest.mark.parametrize("change", ["grant", "session", "account", "password", "role", "expiry"])
def test_exact_personal_claim_rechecks_revocation_and_never_revives(local, change):
    users, sessions, assignments, _admin, actor = _personal_accounts(
        local.database, local.profile.profile_id
    )
    ref = local.ledger.reserve(
        [local.profile.profile_id],
        local.runtime.host_id,
        on_reserved=lambda db, run: bind_personal_launch(db, run, actor),
    ).newly_reserved[0]
    if change == "grant":
        assignments.revoke(actor.subject_id, local.profile.profile_id)
        assignments.grant(actor.subject_id, local.profile.profile_id)
    elif change == "session":
        sessions.revoke(actor.session_id)
    elif change == "account":
        users.set_active(actor.subject_id, False)
    elif change == "password":
        users.set_password_hash(actor.subject_id, "replacement-hash")
    elif change == "role":
        users.set_role(actor.subject_id, Role.ADMIN)
    else:
        with local.database.transaction() as connection:
            connection.execute(
                "UPDATE sessions SET expires_at=created_at+1 WHERE session_id=?",
                (actor.session_id,),
            )
        time_now = time.time() + 2
        from unittest.mock import patch

        with patch("foxprofile_ext.storage.capacity.time", return_value=time_now):
            assert not local.runtime.registry.register_supervisor(
                ref, local.runtime.host_id, ProcessIdentity(22, 33)
            )
    assert not local.runtime.registry.register_supervisor(
        ref, local.runtime.host_id, ProcessIdentity(22, 33)
    )
    assert local.ledger.get(ref).status is RunStatus.CANCELLED
    with local.database.read() as connection:
        assert connection.execute("SELECT COUNT(*) FROM runtime_descriptors").fetchone()[0] == 0


def test_personal_claim_winning_revocation_keeps_exact_owned_run(local):
    _users, _sessions, assignments, _admin, actor = _personal_accounts(
        local.database, local.profile.profile_id
    )
    ref = local.ledger.reserve(
        [local.profile.profile_id],
        local.runtime.host_id,
        on_reserved=lambda db, run: bind_personal_launch(db, run, actor),
    ).newly_reserved[0]
    assignments.replace_for_user(actor.subject_id, [local.profile.profile_id])
    assert local.runtime.registry.register_supervisor(
        ref, local.runtime.host_id, ProcessIdentity(22, 33)
    )
    assignments.replace_for_user(actor.subject_id, [])
    assert local.ledger.get(ref).status is RunStatus.STARTING
    assert local.ledger.get(ref).process == ProcessIdentity(22, 33)


def test_live_browser_validation_never_enumerates_proc(local, monkeypatch, metadata):
    ref = local.ledger.reserve([local.profile.profile_id], local.runtime.host_id).newly_reserved[0]
    with local.database.transaction() as connection:
        connection.execute(
            "UPDATE browser_runs SET automation_mode=1 WHERE run_id=?", (ref.run_id,)
        )
    registry = RuntimeRegistry(local.database, local.ledger)
    process, browser = ProcessIdentity(123, 100), ProcessIdentity(456, 100)
    assert registry.register_supervisor(ref, local.runtime.host_id, process)
    private = local.directory.parent / ".foxprofile-runtime" / ref.run_id
    private.mkdir(mode=0o700, parents=True)
    authority = private / "authority"
    authority.touch(mode=0o600)
    assert registry.publish_browser(
        ref,
        process,
        browser,
        display=":99",
        namespace="pid:[9000]",
        tmp_path=str(private),
        xauthority_path=str(authority),
    )
    assert registry.publish_automation(ref, process, "/tmp/private/browser/owner.sock", metadata)
    assert local.ledger.mark_running(ref)
    monkeypatch.setattr(processes, "probe_process", lambda *_args: ProcessLiveness.LIVE)
    stat_path, readlink = Path.stat, os.readlink
    monkeypatch.setattr(
        Path,
        "stat",
        lambda path, **kw: (
            SimpleNamespace(st_uid=os.getuid())
            if str(path) == "/proc/456"
            else stat_path(path, **kw)
        ),
    )
    monkeypatch.setattr(
        os,
        "readlink",
        lambda path: (
            "pid:[9000]"
            if str(path) == "/proc/456/ns/pid"
            else ("pid:[1]" if str(path) == "/proc/self/ns/pid" else readlink(path))
        ),
    )

    def forbidden_scan(*_args):
        pytest.fail("a live owner must not enumerate the process table")

    monkeypatch.setattr(processes, "_runtime_liveness", forbidden_scan)
    for _ in range(24):
        assert local.runtime.verified_automation_descriptor(ref).browser == browser


@pytest.mark.parametrize("state", [ProcessLiveness.DEAD, ProcessLiveness.UNKNOWN])
def test_live_fast_path_retains_dead_leader_fallback_and_unknown_hold(monkeypatch, state):
    monkeypatch.setattr(processes, "probe_process", lambda *_args: state)
    scans = []
    monkeypatch.setattr(
        processes, "_runtime_liveness", lambda *_args: scans.append(True) or ProcessLiveness.LIVE
    )
    result = processes._verified_browser_liveness(
        current_host_id(), ProcessIdentity(22, 33), "pid:[9000]"
    )
    assert result is (
        ProcessLiveness.LIVE if state is ProcessLiveness.DEAD else ProcessLiveness.UNKNOWN
    )
    assert len(scans) == int(state is ProcessLiveness.DEAD)


@pytest.mark.parametrize("change", ["namespace", "uid", "unreadable", "generation"])
def test_live_browser_fast_path_requires_current_namespace_uid_and_generation(monkeypatch, change):
    identity = ProcessIdentity(456, 100)
    states = iter(
        [
            ProcessLiveness.LIVE,
            ProcessLiveness.DEAD if change == "generation" else ProcessLiveness.LIVE,
        ]
    )
    monkeypatch.setattr(processes, "probe_process", lambda *_args: next(states))
    monkeypatch.setattr(
        Path, "stat", lambda _path: SimpleNamespace(st_uid=os.getuid() + int(change == "uid"))
    )

    def namespace(path):
        if str(path) == "/proc/self/ns/pid":
            return "pid:[1]"
        if change == "unreadable":
            raise PermissionError("fixture namespace is unreadable")
        return "pid:[2]" if change == "namespace" else "pid:[9000]"

    monkeypatch.setattr(os, "readlink", namespace)
    assert (
        processes._verified_browser_liveness("local", identity, "pid:[9000]")
        is not ProcessLiveness.LIVE
    )


def test_reused_browser_pid_never_enters_live_fast_path_or_process_scan(monkeypatch):
    identity = ProcessIdentity(456, 100)
    monkeypatch.setattr(processes, "probe_process", lambda *_args: ProcessLiveness.DEAD)
    monkeypatch.setattr(processes, "process_identity", lambda _pid: ProcessIdentity(456, 101))
    monkeypatch.setattr(
        Path, "iterdir", lambda _path: pytest.fail("reused identity cannot authorize a scan")
    )
    assert (
        processes._verified_browser_liveness("local", identity, "pid:[9000]")
        is ProcessLiveness.UNKNOWN
    )
