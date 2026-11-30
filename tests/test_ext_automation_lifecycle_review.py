"""Offline regression coverage for retry, expiry, and shutdown lifecycle races."""

import sqlite3
import threading
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace

import pytest

from foxprofile_ext.automation.owner import AUTOMATION_STARTUP_TIMEOUT_SECONDS
from foxprofile_ext.automation.service import AutomationService, _AutomationPool
from foxprofile_ext.dto import ProcessIdentity
from foxprofile_ext.errors import DomainError, ErrorCode
from foxprofile_ext.maintenance import MaintenanceError, _assert_closed
from foxprofile_ext.storage.automation import TERMINAL_RETENTION_SECONDS
from foxprofile_ext.storage.capacity import RunStatus
from src.core.container import Container
from src.models.profile import Profile
from tests.test_ext_automation_service import RUNTIME, SERVICE, Fixture, QueuedExecutor
from tests.test_ext_distributed_integration import cluster as cluster


@pytest.fixture
def setup(tmp_path):
    fixture = Fixture(tmp_path)
    yield fixture
    fixture.finish()


def container_for(service, coordinator):
    container = Container.__new__(Container)
    container._Container__extension_enabled = True
    container._Container__instances = {
        "automation": service,
        "ext": SimpleNamespace(files=SimpleNamespace(shutdown=lambda: None)),
    }
    container._Container__run_coordinator = coordinator
    return container


@pytest.mark.parametrize("failed", [None, "manual", "automation", "runtime", "files", "reconcile"])
def test_combined_shutdown_attempts_files_and_automation_cleanup_after_errors(failed):
    calls = []
    failure = RuntimeError("synthetic component shutdown failure")

    def action(name):
        def run(**_kwargs):
            calls.append(name)
            if name == failed:
                raise failure

        return run

    service = SimpleNamespace(shutdown=action("automation"), reconcile_shutdown=action("reconcile"))
    container = container_for(service, SimpleNamespace(shutdown=action("runtime")))
    container._Container__instances["manual"] = SimpleNamespace(shutdown=action("manual"))
    container._Container__instances["ext"].files.shutdown = action("files")

    if failed is None:
        container.shutdown(timeout=0)
    else:
        with pytest.raises(RuntimeError) as error:
            container.shutdown(timeout=0)
        assert error.value is failure
    assert calls == ["manual", "automation", "runtime", "files", "reconcile"]


def short_database_timeout(database, monkeypatch, statements=None):
    connect = database._connect

    def connection():
        result = connect()
        result.execute("PRAGMA busy_timeout = 10")
        if statements is not None:
            result.set_trace_callback(statements.append)
        return result

    monkeypatch.setattr(database, "_connect", connection)


@pytest.mark.parametrize("claimed", [False, True])
def test_failed_launch_keeps_retry_intent_across_real_sqlite_lock(setup, monkeypatch, claimed):
    record = setup.ready() if claimed else setup.create()
    setup.stop_outcome = "unknown"
    short_database_timeout(setup.database, monkeypatch)

    def failed_start(*_args):
        raise RuntimeError("Synthetic preparation failure")

    monkeypatch.setattr(setup.coordinator, "start_reserved_automation", failed_start)
    if claimed:
        setup.service._submit(
            record.session_id, "launch", setup.service._launch, SERVICE, record.ref
        )
    blocker = sqlite3.connect(setup.database.path, isolation_level=None)
    try:
        blocker.execute("BEGIN IMMEDIATE")
        setup.service._executor.drain()
        assert record.session_id in setup.service._revoke_pending
        assert (record.session_id, "launch") not in setup.service._pending
        blocker.rollback()
        setup.service.maintain()
        setup.service._executor.drain()
    finally:
        blocker.rollback()
        blocker.close()
    if claimed:
        assert setup.ledger.get(record.ref).status is RunStatus.STOPPING
        assert setup.service.dao.get(record.session_id).state == "recovering"
        assert setup.service.dao.active_for_profile(record.profile_id).ref == record.ref
    else:
        assert setup.ledger.get(record.ref).status is RunStatus.CANCELLED
        assert setup.service.dao.get(record.session_id).state == "failed"
        assert setup.effects == []
        assert setup.ledger.active_runs() == ()


def test_shutdown_fences_create_that_is_still_verifying_manifest(setup):
    entered, resume = threading.Event(), threading.Event()

    def manifest():
        entered.set()
        assert resume.wait(2)
        return dict(RUNTIME)

    setup.service.manifest_loader = manifest
    shutdowns = []
    container = container_for(
        setup.service, SimpleNamespace(shutdown=lambda **_: shutdowns.append(True))
    )
    with ThreadPoolExecutor(max_workers=1) as executor:
        creating = executor.submit(setup.create)
        try:
            assert entered.wait(1)
            container.shutdown(timeout=0)
        finally:
            resume.set()
        with pytest.raises(DomainError) as refused:
            creating.result(1)
    assert refused.value.code is ErrorCode.AUTOMATION_RUNTIME_UNAVAILABLE
    assert shutdowns == [True]
    assert setup.service.dao.active() == setup.ledger.active_runs() == ()
    assert setup.effects == []


def test_shutdown_accounts_for_admission_that_won_the_closing_race(setup):
    record = setup.create()
    container = container_for(setup.service, SimpleNamespace(shutdown=lambda **_: None))
    container.shutdown(timeout=0)
    setup.service._executor.drain()
    assert setup.service.dao.get(record.session_id).state == "failed"
    assert setup.ledger.get(record.ref).status is RunStatus.CANCELLED
    assert setup.create().session_id == record.session_id
    assert setup.effects == []
    with pytest.raises(DomainError) as refused:
        setup.create("after-shutdown", "profile-b")
    assert refused.value.code is ErrorCode.AUTOMATION_RUNTIME_UNAVAILABLE


@pytest.mark.parametrize("operation", ["attach", "renew"])
@pytest.mark.parametrize("delay_at", ["owner", "write"])
def test_attach_or_renew_cannot_replace_deadline_crossed_during_io(
    setup, monkeypatch, operation, delay_at
):
    record = setup.ready()
    if operation == "renew":
        setup.service.authorize_attach(SERVICE, record.session_id)
    setup.clock.advance(59 if operation == "attach" else 29)
    if delay_at == "write":
        target = setup.service.dao
        method = "attach" if operation == "attach" else "renew"
    else:
        target = setup.service
        method = "_exact_run" if operation == "attach" else "_resolve_owner_descriptor"
    original = getattr(target, method)

    def delayed(*args, **kwargs):
        result = original(*args, **kwargs)
        setup.clock.advance(2)
        return result

    monkeypatch.setattr(target, method, delayed)
    call = setup.service.authorize_attach if operation == "attach" else setup.service.renew
    with pytest.raises(DomainError) as expired:
        call(SERVICE, record.session_id)
    assert expired.value.code is ErrorCode.AUTOMATION_SESSION_CLOSED
    assert record.session_id not in setup.service._deadlines
    assert setup.service.dao.get(record.session_id).state == "stopping"
    assert setup.ledger.get(record.ref).status is RunStatus.RUNNING
    setup.service._executor.drain()
    assert setup.service.dao.get(record.session_id).state == "closed"


@pytest.mark.parametrize(
    "execution", ["unclaimed", "local-starting", "remote-starting", "remote-staging"]
)
def test_readiness_deadline_starts_only_after_a_local_claim(setup, execution):
    record = setup.create()
    if execution != "unclaimed":
        assert setup.ledger.claim(record.ref, setup.runtime.host_id, ProcessIdentity(900001, 22))
    if execution.startswith("remote"):
        with setup.database.transaction() as connection:
            connection.execute(
                "INSERT INTO browser_run_placements (run_id,worker_id,worker_boot_id,connection_generation) "
                "VALUES (?, 'worker', 'boot', 1)",
                (record.run_id,),
            )
            connection.execute(
                "UPDATE automation_sessions SET worker_id='worker',worker_boot_id='boot',connection_generation=1 "
                "WHERE session_id=?",
                (record.session_id,),
            )
            if execution == "remote-staging":
                connection.execute(
                    "UPDATE browser_runs SET status='transferring' WHERE run_id=?", (record.run_id,)
                )
    setup.stop_outcome = "unknown"
    setup.service.maintain()
    setup.clock.advance(AUTOMATION_STARTUP_TIMEOUT_SECONDS - 0.001)
    setup.service.maintain()
    assert setup.service.dao.get(record.session_id).state == "starting"
    setup.clock.advance(0.001)
    setup.service.maintain()
    if execution == "local-starting":
        assert setup.service.dao.get(record.session_id).state == "stopping"
        setup.service._executor.drain()
        assert setup.service.dao.get(record.session_id).state == "recovering"
        assert setup.ledger.get(record.ref).status is RunStatus.STOPPING
    else:
        assert setup.service.dao.get(record.session_id).state == "starting"
        assert record.session_id not in setup.service._startup_deadlines


def test_blocked_preparation_cannot_delay_runtime_shutdown_or_spawn_late(setup):
    ready = setup.ready()
    entered, release = threading.Event(), threading.Event()
    setup.service._executor.shutdown()
    launches = setup.service._executor = _AutomationPool(4, "fixture-launch")
    cleanups = setup.service._cleanup_executor = _AutomationPool(2, "fixture-cleanup")
    prepare = setup.runtime.prepare_browser

    def blocked_prepare(*args):
        entered.set()
        assert release.wait(3)
        prepare(*args)

    setup.runtime.prepare_browser = blocked_prepare
    shutdowns = []

    def runtime_shutdown(timeout):
        shutdowns.append(timeout)
        setup.coordinator.stop_automation(setup.ledger.get(ready.ref), timeout=timeout)

    setup.runtime.shutdown = runtime_shutdown
    preparing = setup.create("preparing", "profile-b")
    try:
        assert entered.wait(1)
        with ThreadPoolExecutor(max_workers=1) as executor:
            closing = executor.submit(
                container_for(setup.service, setup.coordinator).shutdown, timeout=0.2
            )
            try:
                closing.result(1)
                assert shutdowns == [0.2]
                assert not release.is_set()
                assert setup.service.dao.get(ready.session_id).state == "closed"
                assert setup.ledger.get(preparing.ref).status is RunStatus.CANCELLED
                assert all(thread.daemon for thread in launches._threads)
            finally:
                release.set()
    finally:
        release.set()
        launches.shutdown(wait=True, cancel_futures=True)
        cleanups.shutdown(wait=True, cancel_futures=True)
    assert ("start", preparing.ref) not in setup.effects
    assert setup.service.dao.get(preparing.session_id).state == "failed"


@pytest.mark.parametrize("failure_at", ["active", "revoke"])
@pytest.mark.parametrize("later_runtime_error", [False, True])
def test_database_error_does_not_skip_dispatch_or_runtime_shutdown(
    setup, monkeypatch, failure_at, later_runtime_error
):
    record = setup.ready()
    unrelated = setup.ledger.reserve(["unrelated"], "different-host").runs[0]
    failure = sqlite3.OperationalError("database is locked")
    method = "active" if failure_at == "active" else "revoke_run"
    original = getattr(setup.service.dao, method)
    failed = False

    def once(*args, **kwargs):
        nonlocal failed
        if not failed:
            failed = True
            raise failure
        return original(*args, **kwargs)

    monkeypatch.setattr(setup.service.dao, method, once)
    stopped_pools = []
    queued = setup.service._executor
    setup.service._executor = SimpleNamespace(
        shutdown=lambda **kw: stopped_pools.append(("launch", kw))
    )
    setup.service._cleanup_executor = SimpleNamespace(
        shutdown=lambda **kw: stopped_pools.append(("cleanup", kw))
    )
    shutdowns = []

    def shutdown(**_kwargs):
        shutdowns.append(True)
        setup.coordinator.stop_automation(setup.ledger.get(record.ref))
        if later_runtime_error:
            raise RuntimeError("Synthetic later shutdown failure")

    setup.service._thread = threading.Thread(target=setup.service._watch, daemon=True)
    setup.service._thread.start()
    with pytest.raises(sqlite3.OperationalError) as caught:
        container_for(setup.service, SimpleNamespace(shutdown=shutdown)).shutdown(timeout=0)
    assert caught.value is failure
    assert setup.service._stop.is_set() and not setup.service._thread.is_alive()
    assert [name for name, _ in stopped_pools] == ["launch", "cleanup"]
    assert all(options == {"wait": False, "cancel_futures": True} for _, options in stopped_pools)
    assert shutdowns == [True]
    assert setup.service.dao.get(record.session_id).state == "closed"
    assert setup.ledger.get(unrelated.ref) == unrelated
    queued.shutdown()


def test_real_shutdown_writer_contention_still_reaches_runtime_after_error(setup, monkeypatch):
    record = setup.ready()
    short_database_timeout(setup.database, monkeypatch)
    blocker = sqlite3.connect(setup.database.path, isolation_level=None)
    calls = []

    def shutdown(**_kwargs):
        calls.append(True)
        blocker.rollback()
        setup.coordinator.stop_automation(setup.ledger.get(record.ref))

    try:
        blocker.execute("BEGIN IMMEDIATE")
        with pytest.raises(sqlite3.OperationalError, match="locked"):
            container_for(setup.service, SimpleNamespace(shutdown=shutdown)).shutdown(timeout=0)
    finally:
        blocker.rollback()
        blocker.close()
    assert calls == [True]
    assert setup.service.dao.get(record.session_id).state == "closed"


@pytest.mark.parametrize("outcome", ["saved", "failed-save", "lost-stop-proof"])
def test_container_reconciles_remote_shutdown_without_restart(cluster, outcome):
    service = AutomationService(
        cluster.db,
        SimpleNamespace(
            lock_path=cluster.coordinator.lock_path, get_profile=lambda _: cluster.profile
        ),
        SimpleNamespace(current_principal=lambda actor: actor),
        cluster.coordinator,
        manifest_loader=lambda: dict(RUNTIME),
        background=False,
    )
    service._executor.shutdown()
    service._cleanup_executor.shutdown()
    service._executor = service._cleanup_executor = QueuedExecutor()
    record = service.create(SERVICE, cluster.profile.profile_id, "shutdown", "test/shutdown")
    run = cluster.ledger.get(record.ref)
    cluster.coordinator._start_remote(SERVICE, cluster.profile, run, cluster.profile.name)
    assert service.dao.mark_ready(
        record.session_id,
        cluster.profile.os_type,
        RUNTIME,
        now=service.clock(),
        expires_at=service.clock() + 60,
    )
    service._deadlines[record.session_id] = service.monotonic() + 60
    service.authorize_attach(SERVICE, record.session_id)
    cluster.hub.fail_sync = outcome == "failed-save"
    cluster.hub.lose_stop_ack = outcome == "lost-stop-proof"
    container_for(service, cluster.coordinator).shutdown(timeout=0)
    if outcome == "saved":
        assert service.dao.get(record.session_id).state == "closed"
        _assert_closed(cluster.db.path)
    else:
        assert service.dao.get(record.session_id).state not in {"closed", "failed"}
        with pytest.raises(MaintenanceError, match="active or uncertain"):
            _assert_closed(cluster.db.path)


@pytest.mark.parametrize("trigger", ["expiry", "disconnect", "stop"])
def test_cleanup_runs_while_all_readiness_workers_are_blocked(setup, monkeypatch, trigger):
    local = setup.ready()
    for index in range(4):
        profile_id = f"remote-{index}"
        setup.profiles[profile_id] = Profile(
            f"Remote {index}", profile_id=profile_id, os_type="linux"
        )
        record = setup.create(profile_id, profile_id)
        setup.service._executor.drain()
        with setup.database.transaction() as connection:
            connection.execute(
                "UPDATE browser_run_placements SET worker_id=?,worker_boot_id='boot',connection_generation=1 WHERE run_id=?",
                (profile_id, record.run_id),
            )
            connection.execute(
                "UPDATE automation_sessions SET worker_id=?,worker_boot_id='boot',connection_generation=1 WHERE session_id=?",
                (profile_id, record.session_id),
            )
            connection.execute(
                "INSERT INTO workers (worker_id,credential_hash,manifest_digest,connected,boot_id,connection_generation) "
                "VALUES (?, 'synthetic', 'synthetic', 1, 'boot', 1)",
                (profile_id,),
            )
    entered, release, closed = threading.Barrier(5), threading.Event(), threading.Event()

    def describe(*_args):
        entered.wait(2)
        assert release.wait(3)
        return {"pipe_ready": True, "runtime": dict(RUNTIME), "identity_os": "linux"}

    setup.coordinator.hub = SimpleNamespace(command=describe, connection_for=lambda _: None)
    forget = setup.service._forget_session

    def observe_closed(session_id):
        forget(session_id)
        if session_id == local.session_id:
            closed.set()

    monkeypatch.setattr(setup.service, "_forget_session", observe_closed)
    setup.service._executor.shutdown()
    readiness = setup.service._executor = _AutomationPool(4, "fixture-ready")
    cleanup = setup.service._cleanup_executor = _AutomationPool(2, "fixture-cleanup")
    try:
        setup.service.maintain()
        entered.wait(2)
        if trigger == "expiry":
            setup.clock.advance(60)
            setup.service.maintain()
        elif trigger == "disconnect":
            setup.service.disconnect(local.session_id)
        else:
            setup.service.stop(SERVICE, local.session_id)
        assert closed.wait(2)
        assert not release.is_set()
        cleanup.shutdown(wait=True)
        assert setup.service.dao.get(local.session_id).state == "closed"
        assert (local.session_id, "cleanup") not in setup.service._pending
        assert [ref for effect, ref in setup.effects if effect == "stop"] == [local.ref]
    finally:
        release.set()
        readiness.shutdown(wait=True, cancel_futures=True)
        cleanup.shutdown(wait=True, cancel_futures=True)


def test_unchanged_cleanup_uses_capped_retry_delays_without_tick_writes(setup, monkeypatch):
    record = setup.ready()
    setup.stop_outcome = "unknown"
    setup.service.disconnect(record.session_id)
    setup.service._executor.drain()
    statements = []
    short_database_timeout(setup.database, monkeypatch, statements)
    setup.clock.advance(0.5)
    setup.service.maintain()
    setup.service._executor.drain()
    assert not any(
        statement.startswith(("BEGIN IMMEDIATE", "UPDATE", "DELETE")) for statement in statements
    )
    expected_stops = 1
    for delay in (0.5, 2, 4, 8, 16, 30, 30):
        setup.clock.advance(delay - 0.001)
        setup.service.maintain()
        setup.service._executor.drain()
        assert sum(effect == "stop" for effect, _ in setup.effects) == expected_stops
        setup.clock.advance(0.001)
        setup.service.maintain()
        setup.service._executor.drain()
        expected_stops += 1
        assert sum(effect == "stop" for effect, _ in setup.effects) == expected_stops
    assert setup.ledger.get(record.ref).status is RunStatus.STOPPING
    assert setup.service.dao.active_for_profile(record.profile_id).ref == record.ref


@pytest.mark.parametrize("trigger", ["new-save-proof", "new-clean-exit-proof", "explicit-stop"])
def test_changed_proof_or_explicit_stop_retries_cleanup_immediately(setup, trigger):
    record = setup.ready()
    setup.stop_outcome = "save_failed"
    setup.service.disconnect(record.session_id)
    setup.service._executor.drain()
    setup.stop_outcome = "saved"
    if trigger == "new-save-proof":
        with setup.database.transaction() as connection:
            connection.execute(
                "UPDATE browser_run_placements SET storage_outcome='saved' WHERE run_id=?",
                (record.run_id,),
            )
        setup.service.maintain()
    elif trigger == "new-clean-exit-proof":
        run = setup.ledger.get(record.ref)
        with setup.database.transaction() as connection:
            connection.execute(
                "INSERT INTO local_browser_clean_exits "
                "(run_id,profile_id,host_id,supervisor_pid,supervisor_start_ticks,boundary_pid,"
                "boundary_start_ticks,namespace,profile_name,engine,source_stamp,attested_at) "
                "VALUES (?,?,?,?,?,30002,40002,'fixture','Profile A','camoufox',?,?)",
                (
                    record.run_id,
                    record.profile_id,
                    run.host_id,
                    run.process.pid,
                    run.process.start_ticks,
                    "a" * 64,
                    setup.clock.wall,
                ),
            )
        setup.service.maintain()
    else:
        setup.service.stop(SERVICE, record.session_id)
    setup.service._executor.drain()
    assert setup.service.dao.get(record.session_id).state == "closed"
    assert sum(effect == "stop" for effect, _ in setup.effects) == 2
    assert record.session_id not in setup.service._cleanup_retries
    assert record.session_id not in setup.service._revoke_pending


def test_terminal_collection_uses_expiry_index_and_avoids_idle_tick_writes(setup, monkeypatch):
    now = setup.clock.wall
    with setup.database.transaction() as connection:
        connection.executemany(
            "INSERT INTO browser_runs (run_id,profile_id,host_id,status,created_at) VALUES (?,?, 'fixture-host','cancelled',?)",
            ((f"run-{i}", f"profile-{i}", now) for i in range(10_000)),
        )
        connection.executemany(
            "INSERT INTO automation_sessions (session_id,service_id,request_id,client_tag,profile_id,run_id,host_id,state,created_at,updated_at,terminal_at) "
            "VALUES (?, 'history', ?, 'test', ?, ?, 'fixture-host', 'failed', ?, ?, ?)",
            (
                (f"session-{i}", f"request-{i}", f"profile-{i}", f"run-{i}", now, now, now)
                for i in range(10_000)
            ),
        )
        plan = connection.execute(
            "EXPLAIN QUERY PLAN DELETE FROM automation_sessions WHERE state IN ('closed','failed') AND terminal_at <= ?",
            (now - TERMINAL_RETENTION_SECONDS,),
        ).fetchall()
    assert any("automation_terminal_expiry" in row[3] for row in plan)
    setup.service.maintain()
    statements = []
    short_database_timeout(setup.database, monkeypatch, statements)
    for _ in range(100):
        setup.clock.advance(0.5)
        setup.service.maintain()
    assert not any(statement.startswith(("BEGIN IMMEDIATE", "DELETE")) for statement in statements)
    setup.clock.advance(10)
    setup.service.maintain()
    assert (
        sum(statement.startswith("DELETE FROM automation_sessions") for statement in statements)
        == 1
    )


def test_create_expires_only_its_matching_terminal_request_at_exact_boundary(setup):
    first = setup.ready("first")
    setup.service.stop(SERVICE, first.session_id)
    setup.service._executor.drain()
    second = setup.ready("second", "profile-b")
    setup.service.stop(SERVICE, second.session_id)
    setup.service._executor.drain()
    setup.clock.advance(TERMINAL_RETENTION_SECONDS - 0.001)
    assert setup.create("first").session_id == first.session_id
    with pytest.raises(DomainError) as conflict:
        setup.create("first", "profile-b")
    assert conflict.value.code is ErrorCode.AUTOMATION_REQUEST_CONFLICT
    setup.clock.advance(0.001)
    new = setup.create("first")
    assert new.session_id != first.session_id
    assert setup.service.dao.get(first.session_id) is None
    assert setup.service.dao.get(second.session_id) is not None
    assert setup.service.dao.get(new.session_id).state == "starting"
