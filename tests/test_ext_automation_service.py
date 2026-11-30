"""Controlled-clock lifecycle using the real SQLite lease, ledger and runtime admission."""

from __future__ import annotations

import sqlite3
import threading
from concurrent.futures import Future, ThreadPoolExecutor
from types import SimpleNamespace

import pytest

from foxprofile_ext.automation.runtime import RuntimeUnavailable
from foxprofile_ext.automation.service import AutomationService
from foxprofile_ext.capacity import CapacityService
from foxprofile_ext.catalog import CatalogOperationError
from foxprofile_ext.dto import (
    BrowserRunRefDTO,
    PrincipalDTO,
    PrincipalKind,
    ProcessIdentity,
    ProfileRefDTO,
)
from foxprofile_ext.errors import DomainError, ErrorCode
from foxprofile_ext.locking import catalog_lock
from foxprofile_ext.runtime.coordinator import RuntimeCoordinator
from foxprofile_ext.storage import AssignmentDAO, CapacityLedger, ExtensionDatabase, SettingsDAO
from foxprofile_ext.storage.capacity import ProcessLiveness, RunStatus
from src.models.profile import Profile

SERVICE = PrincipalDTO("fixture-service", PrincipalKind.SERVICE)
RUNTIME = {
    "python_version": "3.12.4",
    "playwright_version": "1.62.0",
    "driver_version": "1.62.0",
    "camoufox_version": "0.5.10b2",
    "browser_version": "v159.0-beta.43",
    "browser_sha256": "a" * 64,
    "myuri_version": "5.1.0",
    "myuri_source_commit": "43da392c62de81227647b545b9278da716f72cc4",
    "cursory_version": "2.1.0",
}


class Clock:
    def __init__(self):
        self.wall = 10_000.0
        self.mono = 200.0

    def advance(self, value):
        self.wall += value
        self.mono += value


class QueuedExecutor:
    """Run real submitted callbacks in a chosen order, without sleeps or browser processes."""

    def __init__(self):
        self.tasks = []
        self.lock = threading.Lock()

    def submit(self, function):
        future = Future()
        with self.lock:
            self.tasks.append((function, future))
        return future

    def drain(self):
        count = 0
        while self.tasks:
            assert count < 50, "unbounded lifecycle resubmission"
            count += 1
            with self.lock:
                function, future = self.tasks.pop(0)
            if future.set_running_or_notify_cancel():
                result = function()
                future.set_result(result)

    def shutdown(self, **_kwargs):
        for _function, future in self.tasks:
            future.cancel()
        self.tasks.clear()


class Fixture:
    def __init__(self, tmp_path):
        self.clock = Clock()
        self.database = ExtensionDatabase(tmp_path / "sessions.sqlite3")
        self.ledger = CapacityLedger(self.database)
        self.profiles = {
            "profile-a": Profile("Profile A", profile_id="profile-a", os_type="windows"),
            "profile-b": Profile("Profile B", profile_id="profile-b", os_type="linux"),
        }
        self.catalog = SimpleNamespace(
            lock_path=str(tmp_path / "catalog.lock"), get_profile=self.profile
        )
        self.application = SimpleNamespace(current_principal=self.actor)
        self.authorized = True
        self.manifest_available = True
        self.prepare_failure = False
        self.stop_outcome = "saved"
        self.owner_available = True
        self.runtime_metadata = dict(RUNTIME)
        self.effects = []
        self.verify_locks = False
        self.runtime = SimpleNamespace(
            host_id="fixture-host",
            prepare_browser=self.prepare,
            discard_prepared=lambda _ref: None,
            request_stop=self.stop_run,
            verified_automation_descriptor=self.owner,
        )
        self.coordinator = RuntimeCoordinator(
            CapacityService(self.ledger, AssignmentDAO(self.database)),
            self.ledger,
            self.runtime,
            SimpleNamespace(start_thread=self.start),
            profile_by_id=self.profile,
            authorize=lambda principal, _profile: self.actor(principal),
            lock_path=self.catalog.lock_path,
        )
        self.service = self.new_service()
        self.services = [self.service]

    def new_service(self):
        service = AutomationService(
            self.database,
            self.catalog,
            self.application,
            self.coordinator,
            manifest_loader=self.manifest,
            clock=lambda: self.clock.wall,
            monotonic=lambda: self.clock.mono,
            background=False,
        )
        service._executor.shutdown()
        service._cleanup_executor.shutdown()
        service._executor = service._cleanup_executor = QueuedExecutor()
        return service

    def profile(self, profile_id):
        if profile_id not in self.profiles:
            raise CatalogOperationError("Unknown fixture profile")
        return self.profiles[profile_id]

    def actor(self, principal):
        if not self.authorized:
            raise DomainError(ErrorCode.AUTH_REQUIRED)
        return principal

    def outside_locks(self):
        if not self.verify_locks:
            return

        def independent_admission():
            with (
                catalog_lock(self.catalog.lock_path, timeout=0.2),
                sqlite3.connect(self.database.path, timeout=0.2) as connection,
            ):
                connection.execute("BEGIN IMMEDIATE")

        with ThreadPoolExecutor(max_workers=1) as executor:
            executor.submit(independent_admission).result(1)

    def manifest(self):
        self.outside_locks()
        if not self.manifest_available:
            raise RuntimeUnavailable("Fixture runtime unavailable")
        return dict(RUNTIME)

    def prepare(self, _profile, profile_id, run_id):
        self.outside_locks()
        self.effects.append(("prepare", BrowserRunRefDTO(profile_id, run_id)))
        if self.prepare_failure:
            raise RuntimeError("Synthetic pre-spawn failure")

    def start(self, _profile, _log, **options):
        self.outside_locks()
        ref = BrowserRunRefDTO(options["profile_id"], options["run_id"])
        assert self.ledger.claim(ref, self.runtime.host_id, ProcessIdentity(10_001, 20_001))
        assert self.ledger.mark_running(ref, track_local_data=True)
        self.effects.append(("start", ref))
        options["on_ready"]()
        return True

    def owner(self, ref):
        if not self.owner_available:
            return None
        return SimpleNamespace(
            run=ref,
            automation_runtime=dict(self.runtime_metadata),
            automation_endpoint="/tmp/private-owner/browser.sock",
            tmp_path="/private/owner",
            control_token="private-control-token",
            worker_password="private-worker-password",
        )

    def stop_run(self, profile_id, run_id, _timeout):
        self.outside_locks()
        ref = BrowserRunRefDTO(profile_id, run_id)
        self.effects.append(("stop", ref))
        run = self.ledger.get(ref)
        self.ledger.mark_stopping(ref)
        if self.stop_outcome == "unknown":
            return False
        if self.stop_outcome == "saved":
            with self.database.transaction() as connection:
                connection.execute(
                    "UPDATE browser_run_placements SET storage_outcome = 'saved' WHERE run_id = ?",
                    (run_id,),
                )
        return self.ledger.release_after_exit(ref, run.process, lambda *_: ProcessLiveness.DEAD)

    def create(self, request_id="request-a", profile_id="profile-a", principal=SERVICE):
        return self.service.create(principal, profile_id, request_id, "test/publisher")

    def ready(self, request_id="request-a", profile_id="profile-a"):
        record = self.create(request_id, profile_id)
        self.service._executor.drain()
        self.service.maintain()
        self.service._executor.drain()
        result = self.service.get(SERVICE, record.session_id)
        assert result.state == "ready"
        return result

    def finish(self):
        for service in self.services:
            service.shutdown()


@pytest.fixture
def setup(tmp_path):
    fixture = Fixture(tmp_path)
    yield fixture
    fixture.finish()


def test_request_replay_survives_ready_and_terminal_without_new_effects(setup):
    record = setup.ready()
    effects = list(setup.effects)
    setup.manifest_available = False
    assert setup.create().session_id == record.session_id
    assert setup.effects == effects
    setup.service.stop(SERVICE, record.session_id)
    setup.service._executor.drain()
    closed = setup.service.get(SERVICE, record.session_id)
    assert closed.state == "closed"
    assert setup.create().session_id == closed.session_id
    assert setup.create().state == "closed"
    assert setup.ledger.active_runs() == ()
    assert len([effect for effect, _ref in setup.effects if effect == "start"]) == 1


def test_reused_request_for_another_profile_conflicts_without_second_reservation(setup):
    first = setup.create()
    with pytest.raises(DomainError) as failure:
        setup.create(profile_id="profile-b")
    assert failure.value.code is ErrorCode.AUTOMATION_REQUEST_CONFLICT
    assert [run.ref for run in setup.ledger.active_runs()] == [first.ref]
    assert setup.effects == []


@pytest.mark.parametrize("same_request", [False, True])
def test_concurrent_service_callers_keep_one_durable_run_and_one_launch(setup, same_request):
    barrier = threading.Barrier(2)

    def create(index):
        barrier.wait(2)
        try:
            return setup.create(request_id="same" if same_request else f"attempt-{index}")
        except DomainError as error:
            return error.code

    with ThreadPoolExecutor(max_workers=2) as executor:
        results = list(executor.map(create, range(2)))
    if same_request:
        assert results[0].session_id == results[1].session_id
    else:
        assert results.count(ErrorCode.PROFILE_BUSY) == 1
    assert len(setup.ledger.active_runs()) == len(setup.service.dao.active()) == 1
    setup.service._executor.drain()
    assert len([effect for effect, _ref in setup.effects if effect == "start"]) == 1


@pytest.mark.parametrize("elapsed,allowed", [(59.999, True), (60.0, False), (60.001, False)])
def test_first_attach_uses_exact_sixty_second_deadline(setup, elapsed, allowed):
    record = setup.ready()
    setup.clock.advance(elapsed)
    if allowed:
        attached = setup.service.authorize_attach(SERVICE, record.session_id)
        assert attached.state == "attached"
        assert attached.expires_at == setup.clock.wall + 30
    else:
        with pytest.raises(DomainError) as failure:
            setup.service.authorize_attach(SERVICE, record.session_id)
        assert failure.value.code is ErrorCode.AUTOMATION_SESSION_CLOSED
        assert setup.service.get(SERVICE, record.session_id).state == "stopping"
        assert setup.ledger.get(record.ref).status is RunStatus.RUNNING
        assert setup.service.dao.active_for_profile(record.profile_id) is not None


@pytest.mark.parametrize("elapsed,allowed", [(29.999, True), (30.0, False), (30.001, False)])
def test_renew_uses_monotonic_thirty_second_boundary(setup, elapsed, allowed):
    record = setup.ready()
    setup.service.authorize_attach(SERVICE, record.session_id)
    setup.clock.advance(elapsed)
    if allowed:
        assert setup.service.renew(SERVICE, record.session_id).expires_at == setup.clock.wall + 30
    else:
        with pytest.raises(DomainError) as failure:
            setup.service.renew(SERVICE, record.session_id)
        assert failure.value.code is ErrorCode.AUTOMATION_SESSION_CLOSED
        assert setup.ledger.get(record.ref).status is RunStatus.RUNNING
        assert setup.service.dao.active_for_profile(record.profile_id) is not None


def test_wall_clock_jump_cannot_expire_or_resurrect_live_monotonic_lease(setup):
    record = setup.ready()
    setup.service.authorize_attach(SERVICE, record.session_id)
    setup.clock.wall += 3600
    setup.clock.mono += 10
    renewed = setup.service.renew(SERVICE, record.session_id)
    assert renewed.expires_at == setup.clock.wall + 30
    setup.clock.wall -= 7200
    setup.clock.mono += 30
    with pytest.raises(DomainError):
        setup.service.renew(SERVICE, record.session_id)
    assert setup.service.get(SERVICE, record.session_id).state == "stopping"


def test_maintain_expiry_revokes_then_only_cleanup_releases_capacity(setup):
    record = setup.ready()
    setup.clock.advance(60)
    setup.service.maintain()
    assert setup.service.get(SERVICE, record.session_id).state == "stopping"
    assert setup.ledger.get(record.ref).status is RunStatus.RUNNING
    assert "ws_url" not in setup.service.descriptor(
        setup.service.get(SERVICE, record.session_id), "wss://master.example.test/session"
    )
    setup.service._executor.drain()
    assert setup.service.get(SERVICE, record.session_id).state == "closed"
    assert setup.ledger.active_runs() == ()


def test_get_is_read_only_even_after_expiry_and_descriptor_has_only_contract_fields(setup):
    record = setup.ready()
    before = setup.service.dao.get(record.session_id)
    pending = len(setup.service._executor.tasks)
    effects = list(setup.effects)
    public = setup.service.descriptor(before, "wss://master.example.test/session")
    assert set(public) == {
        "contract_version",
        "session_id",
        "profile_id",
        "run_id",
        "state",
        "engine",
        "input_mode",
        "runtime",
        "identity_os",
        "expires_at",
        "ws_url",
    }
    assert public["identity_os"] == "windows"
    assert public["runtime"] == RUNTIME
    assert "private" not in repr(public)
    setup.clock.advance(60)
    assert setup.service.get(SERVICE, record.session_id) == before
    assert setup.service.dao.get(record.session_id) == before
    assert setup.effects == effects
    assert len(setup.service._executor.tasks) == pending
    assert "ws_url" not in setup.service.descriptor(before, "wss://master.example.test/session")


def test_disconnect_never_permits_reconnect_or_another_run_while_uncertain(setup):
    record = setup.ready()
    setup.service.authorize_attach(SERVICE, record.session_id)
    setup.stop_outcome = "unknown"
    setup.service.disconnect(record.session_id)
    setup.service._executor.drain()
    assert setup.service.get(SERVICE, record.session_id).state == "recovering"
    setup.clock.advance(7 * 24 * 60 * 60)
    setup.service.maintain()
    setup.service._executor.drain()
    with pytest.raises(DomainError):
        setup.service.authorize_attach(SERVICE, record.session_id)
    with pytest.raises(DomainError) as failure:
        setup.create(request_id="new-attempt")
    assert failure.value.code is ErrorCode.PROFILE_BUSY
    assert setup.ledger.get(record.ref).status is RunStatus.STOPPING


def test_failed_save_keeps_process_dead_run_and_capacity_owned_until_save_proof(setup):
    SettingsDAO(setup.database).set_capacity(1)
    record = setup.ready()
    setup.stop_outcome = "save_failed"
    setup.service.disconnect(record.session_id)
    setup.service._executor.drain()
    assert setup.service.get(SERVICE, record.session_id).state == "recovering"
    assert setup.ledger.get(record.ref).status is RunStatus.STOPPING
    with pytest.raises(DomainError) as failure:
        setup.create(request_id="other", profile_id="profile-b")
    assert failure.value.code is ErrorCode.PROFILE_CAPACITY_EXCEEDED
    setup.stop_outcome = "saved"
    setup.clock.advance(1)
    setup.service.maintain()
    setup.service._executor.drain()
    assert setup.service.get(SERVICE, record.session_id).state == "closed"
    assert setup.create(request_id="other", profile_id="profile-b").state == "starting"


def test_master_restart_revokes_old_transport_and_preserves_unresolved_owner(setup):
    record = setup.ready()
    setup.service.authorize_attach(SERVICE, record.session_id)
    setup.stop_outcome = "unknown"
    setup.clock.advance(7 * 24 * 60 * 60)
    restarted = setup.new_service()
    setup.services.append(restarted)
    assert restarted.get(SERVICE, record.session_id).state == "recovering"
    assert "ws_url" not in restarted.descriptor(
        restarted.get(SERVICE, record.session_id), "wss://master.example.test/session"
    )
    restarted.maintain()
    restarted._executor.drain()
    assert setup.ledger.get(record.ref).status is RunStatus.STOPPING
    with pytest.raises(DomainError):
        restarted.authorize_attach(SERVICE, record.session_id)
    with pytest.raises(DomainError) as failure:
        restarted.create(SERVICE, record.profile_id, "restart-attempt", "test")
    assert failure.value.code is ErrorCode.PROFILE_BUSY


def test_cancel_before_spawn_fails_only_unclaimed_reservation(setup):
    record = setup.create()
    setup.service.stop(SERVICE, record.session_id)
    setup.service._executor.drain()
    assert setup.effects == []
    assert setup.ledger.get(record.ref).status is RunStatus.CANCELLED
    assert setup.service.get(SERVICE, record.session_id).state == "failed"
    assert setup.ledger.active_runs() == ()


def test_pre_spawn_failure_is_terminal_but_post_spawn_unknown_remains_owned(setup):
    setup.prepare_failure = True
    record = setup.create()
    setup.service._executor.drain()
    setup.service.maintain()
    assert setup.service.get(SERVICE, record.session_id).state == "failed"
    assert not any(effect == "start" for effect, _ref in setup.effects)
    setup.prepare_failure = False
    live = setup.ready("second")
    setup.stop_outcome = "unknown"
    setup.service.disconnect(live.session_id)
    setup.service._executor.drain()
    assert setup.service.get(SERVICE, live.session_id).state == "recovering"


def test_repeated_delete_cannot_stop_new_run_for_same_profile(setup):
    old = setup.ready()
    setup.service.stop(SERVICE, old.session_id)
    setup.service._executor.drain()
    replacement = setup.ready("new-attempt")
    effects = list(setup.effects)
    assert setup.service.stop(SERVICE, old.session_id).state == "closed"
    setup.service._executor.drain()
    assert setup.effects == effects
    assert setup.ledger.get(replacement.ref).status is RunStatus.RUNNING
    assert setup.service.get(SERVICE, replacement.session_id).state == "ready"


def test_existing_coordinator_stop_revokes_the_automation_stream(setup):
    record = setup.ready()
    setup.service.authorize_attach(SERVICE, record.session_id)
    profile = setup.profile(record.profile_id)
    assert setup.coordinator.stop(SERVICE, ProfileRefDTO(profile.profile_id, profile.name))
    with pytest.raises(DomainError):
        setup.service.validate_attached(SERVICE, record.session_id)
    setup.service.maintain()
    assert setup.service.get(SERVICE, record.session_id).state == "closed"
    assert ("stop", record.ref) in setup.effects


def test_runtime_manifest_launch_and_stop_never_execute_under_admission_locks(setup):
    setup.verify_locks = True
    record = setup.ready()
    setup.service.stop(SERVICE, record.session_id)
    setup.service._executor.drain()
    assert setup.service.get(SERVICE, record.session_id).state == "closed"
    assert [effect for effect, _ref in setup.effects] == ["prepare", "start", "stop"]


def test_unaccepted_runtime_unknown_profile_and_engine_never_reserve(setup):
    setup.manifest_available = False
    with pytest.raises(DomainError) as failure:
        setup.create()
    assert failure.value.code is ErrorCode.AUTOMATION_RUNTIME_UNAVAILABLE
    setup.manifest_available = True
    with pytest.raises(DomainError) as failure:
        setup.create(profile_id="missing")
    assert failure.value.code is ErrorCode.FORBIDDEN_OR_NOT_FOUND
    setup.profiles["profile-a"].engine = "chrome"
    with pytest.raises(DomainError) as failure:
        setup.create()
    assert failure.value.code is ErrorCode.AUTOMATION_UNSUPPORTED_ENGINE
    assert setup.ledger.active_runs() == () and setup.service.dao.active() == ()


def test_service_identity_owns_read_renew_and_delete_without_cross_owner_effects(setup):
    record = setup.ready()
    setup.service.authorize_attach(SERVICE, record.session_id)
    foreign = PrincipalDTO("another-service", PrincipalKind.SERVICE)
    for method in (setup.service.get, setup.service.renew, setup.service.stop):
        with pytest.raises(DomainError) as failure:
            method(foreign, record.session_id)
        assert failure.value.code is ErrorCode.FORBIDDEN_OR_NOT_FOUND
    assert setup.service.get(SERVICE, record.session_id).state == "attached"
    assert not any(effect == "stop" for effect, _ref in setup.effects)


def test_idempotency_expires_twenty_four_hours_after_terminal_only(setup):
    record = setup.ready()
    setup.service.stop(SERVICE, record.session_id)
    setup.service._executor.drain()
    setup.clock.advance(24 * 60 * 60 - 0.001)
    assert setup.create().session_id == record.session_id
    setup.clock.advance(0.001)
    newer = setup.create()
    assert newer.session_id != record.session_id
    assert newer.ref != record.ref


def test_unverified_owner_and_bad_runtime_readiness_trigger_cleanup_without_ready(setup):
    record = setup.create()
    setup.service._executor.drain()
    setup.runtime_metadata["browser_sha256"] = "unverified"
    setup.stop_outcome = "unknown"
    setup.service.maintain()
    setup.service._executor.drain()
    current = setup.service.get(SERVICE, record.session_id)
    assert current.state == "recovering"
    assert current.runtime is None
    assert "ws_url" not in setup.service.descriptor(current, "wss://master.example.test/session")
    assert ("stop", record.ref) in setup.effects


def test_changed_owner_tuple_cannot_stop_a_replacement_process(setup):
    record = setup.ready()
    setup.service.authorize_attach(SERVICE, record.session_id)
    with setup.database.transaction() as connection:
        connection.execute(
            "UPDATE browser_runs SET host_id = 'replacement-owner' WHERE run_id = ?",
            (record.run_id,),
        )
    with pytest.raises(DomainError) as failure:
        setup.service.validate_attached(SERVICE, record.session_id)
    assert failure.value.code is ErrorCode.STALE_RUN
    setup.service.disconnect(record.session_id)
    setup.service._executor.drain()
    assert setup.service.get(SERVICE, record.session_id).state == "recovering"
    assert not any(effect == "stop" for effect, _ref in setup.effects)
    assert setup.ledger.get(record.ref).status is RunStatus.RUNNING


def test_readiness_is_queued_so_one_worker_cannot_stall_other_lease_deadlines(setup):
    due = setup.ready()
    second = setup.create("second", "profile-b")
    setup.service._executor.drain()
    setup.clock.advance(60)
    calls = []

    def queued_ready(session_id):
        calls.append(session_id)

    setup.service._refresh_ready = queued_ready
    setup.service.maintain()
    assert calls == []  # no owner/Worker I/O in the maintenance pass
    assert setup.service.get(SERVICE, due.session_id).state == "stopping"
    setup.service._executor.drain()
    assert calls == [second.session_id]
    assert setup.service.get(SERVICE, due.session_id).state == "closed"


def test_worker_description_cannot_make_session_ready_after_control_channel_loss(setup):
    record = setup.create()
    setup.service._executor.drain()
    with setup.database.transaction() as connection:
        connection.execute(
            "UPDATE browser_run_placements SET worker_id = 'worker', worker_boot_id = 'boot', "
            "connection_generation = 1 WHERE run_id = ?",
            (record.run_id,),
        )
        connection.execute(
            "UPDATE automation_sessions SET worker_id = 'worker', worker_boot_id = 'boot', "
            "connection_generation = 1 WHERE session_id = ?",
            (record.session_id,),
        )
        connection.execute(
            "INSERT INTO workers (worker_id, credential_hash, manifest_digest, connected, "
            "boot_id, connection_generation) VALUES ('worker', 'fixture-hash', 'fixture', "
            "1, 'boot', 1)"
        )
    calls = []

    def describe(run, operation, payload):
        calls.append((operation, run.ref))
        return {"runtime": dict(RUNTIME), "identity_os": "windows", "pipe_ready": True}

    def lost_connection(run):
        calls.append(("health", run.ref))
        raise DomainError(ErrorCode.WORKER_UNAVAILABLE)

    setup.coordinator.hub = SimpleNamespace(command=describe, connection_for=lost_connection)
    setup.service._refresh_ready(record.session_id)
    current = setup.service.get(SERVICE, record.session_id)
    assert calls == [("automation_describe", record.ref), ("health", record.ref)]
    assert current.state == "recovering" and current.runtime is None
    assert "ws_url" not in setup.service.descriptor(current, "wss://master.example.test/session")
    assert setup.ledger.get(record.ref).status is RunStatus.RUNNING
