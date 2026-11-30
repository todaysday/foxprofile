"""Automation shares the durable run reservation, capacity and exact cleanup proof."""

from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from threading import Barrier
from types import SimpleNamespace

import pytest

from foxprofile_ext.capacity import CapacityService
from foxprofile_ext.dto import PrincipalDTO, PrincipalKind, ProcessIdentity, ProfileRefDTO
from foxprofile_ext.errors import DomainError, ErrorCode
from foxprofile_ext.locking import catalog_lock
from foxprofile_ext.runtime.coordinator import RuntimeCoordinator
from foxprofile_ext.storage import AssignmentDAO, CapacityLedger, ExtensionDatabase, SettingsDAO
from foxprofile_ext.storage.automation import AutomationSessionDAO
from foxprofile_ext.storage.capacity import ProcessLiveness, RunStatus
from foxprofile_ext.workers.metrics import NodeMetrics
from foxprofile_ext.workers.placement import PlacementScheduler
from foxprofile_ext.workers.registry import WorkerRegistry
from src.models.profile import Profile

SERVICE = PrincipalDTO("automation-fixture", PrincipalKind.SERVICE)


def session_callback(database, request_id="attempt-a"):
    dao = AutomationSessionDAO(database)

    def create(connection, run):
        return dao.create_in_transaction(
            connection,
            service_id=SERVICE.subject_id,
            request_id=request_id,
            profile_id=run.ref.profile_id,
            client_tag="test/automation",
            run=run,
            now=100,
        )

    return create


def reserve(database, profile_id="profile-a", request_id="attempt-a"):
    return (
        CapacityLedger(database)
        .reserve(
            [profile_id],
            "master-fixture",
            automation=True,
            on_reserved=session_callback(database, request_id),
        )
        .runs[0]
    )


def test_independent_callers_reserve_only_one_session_and_one_run(tmp_path):
    path = tmp_path / "state.sqlite"
    database = ExtensionDatabase(path)
    barrier = Barrier(2)

    def caller(index):
        own_database = ExtensionDatabase(path)
        barrier.wait(3)
        try:
            return reserve(own_database, request_id=f"attempt-{index}").ref.run_id
        except DomainError as error:
            assert error.code is ErrorCode.PROFILE_BUSY
            return None

    with ThreadPoolExecutor(max_workers=2) as executor:
        results = tuple(executor.map(caller, (1, 2)))
    assert sum(result is not None for result in results) == 1
    (session,) = AutomationSessionDAO(database).active()
    (run,) = CapacityLedger(database).active_runs()
    assert session.ref == run.ref and run.automation_mode
    assert run.status is RunStatus.RESERVED


def test_failed_session_write_rolls_back_existing_capacity_reservation(tmp_path):
    database = ExtensionDatabase(tmp_path / "state.sqlite")
    ledger = CapacityLedger(database)

    def fail_after_session(connection, run):
        session_callback(database)(connection, run)
        raise RuntimeError("controlled database failure")

    with pytest.raises(RuntimeError, match="controlled"):
        ledger.reserve(["profile-a"], "master", automation=True, on_reserved=fail_after_session)
    assert ledger.active_runs() == ()
    assert AutomationSessionDAO(database).active() == ()
    with database.read() as connection:
        assert connection.execute("SELECT COUNT(*) FROM browser_runs").fetchone()[0] == 0


@pytest.mark.parametrize(
    "state", ["reserved", "starting", "running", "stopping", "syncing", "uncertain"]
)
def test_automation_never_adopts_an_existing_run(tmp_path, state):
    database = ExtensionDatabase(tmp_path / "state.sqlite")
    ledger = CapacityLedger(database)
    original = ledger.reserve(["profile-a"], "master-fixture").runs[0]
    with database.transaction() as connection:
        connection.execute("UPDATE browser_runs SET status = ?", (state,))
    with pytest.raises(DomainError) as busy:
        reserve(database)
    assert busy.value.code is ErrorCode.PROFILE_BUSY
    assert ledger.active_runs()[0].ref == original.ref
    assert AutomationSessionDAO(database).active() == ()


def test_session_and_remote_owner_tuple_commit_in_the_placement_transaction(tmp_path):
    database = ExtensionDatabase(tmp_path / "state.sqlite")
    ledger = CapacityLedger(database)
    registry = WorkerRegistry(database, "a" * 64)
    secret = registry.enroll("worker-fixture")
    worker = registry.register("worker-fixture", secret, "boot-fixture", "a" * 64, True)
    registry.heartbeat(
        worker.worker_id,
        worker.boot_id,
        worker.connection_generation,
        NodeMetrics(4096, None, 4096, ("camoufox",), automation_ready=True),
    )
    scheduler = PlacementScheduler(
        ledger,
        registry,
        local_metrics=lambda: NodeMetrics(0, None, 0, ()),
        browser_memory_bytes=128,
        system_reserve_bytes=128,
        staging_reserve_bytes=128,
    )
    (run,) = scheduler.reserve(
        [Profile("Profile A", profile_id="profile-a")],
        "master-fixture",
        automation=True,
        on_reserved=session_callback(database),
    ).runs
    session = AutomationSessionDAO(database).active_for_profile("profile-a")
    assert session.owner == (
        run.ref,
        run.host_id,
        worker.worker_id,
        worker.boot_id,
        worker.connection_generation,
    )
    assert run.automation_mode and run.worker_id is not None
    assert ledger.mark_remote_uncertain(
        run.ref, run.worker_id, run.worker_boot_id, run.connection_generation
    )
    assert not ledger.complete_remote(
        run.ref,
        run.worker_id,
        run.worker_boot_id,
        run.connection_generation,
        process_stopped=True,
        quarantined=True,
    )
    assert ledger.get(run.ref).status is RunStatus.UNCERTAIN
    assert AutomationSessionDAO(database).active_for_profile("profile-a").owner == session.owner


@pytest.mark.parametrize("recovery", [False, True])
def test_confirmed_local_death_keeps_capacity_until_save_proof(tmp_path, recovery):
    database = ExtensionDatabase(tmp_path / "state.sqlite")
    ledger = CapacityLedger(database)
    SettingsDAO(database).set_capacity(1)
    run = reserve(database)
    identity = ProcessIdentity(10001, 20001)
    assert ledger.claim(run.ref, run.host_id, identity)
    assert ledger.mark_running(run.ref, track_local_data=True)
    if recovery:
        report = ledger.recover(lambda *_: ProcessLiveness.DEAD)
        assert report.released_dead == 0 and report.uncertain == 1
    else:
        assert not ledger.release_after_exit(run.ref, identity, lambda *_: ProcessLiveness.DEAD)
    assert ledger.get(run.ref).status is RunStatus.STOPPING
    with pytest.raises(DomainError) as capacity:
        ledger.reserve(["profile-b"], run.host_id)
    assert capacity.value.code is ErrorCode.PROFILE_CAPACITY_EXCEEDED
    with database.transaction() as connection:
        connection.execute(
            "UPDATE browser_run_placements SET storage_outcome = 'saved' WHERE run_id = ?",
            (run.ref.run_id,),
        )
    assert ledger.release_after_exit(run.ref, identity, lambda *_: ProcessLiveness.DEAD)
    session = AutomationSessionDAO(database).active_for_profile("profile-a")
    assert AutomationSessionDAO(database).reconcile_terminal(session.session_id).state == "closed"
    assert ledger.reserve(["profile-b"], run.host_id).newly_reserved


def test_reservation_start_and_stop_have_no_browser_effect_under_admission_lock(tmp_path):
    database = ExtensionDatabase(tmp_path / "state.sqlite")
    ledger = CapacityLedger(database)
    profile = Profile("Profile A", profile_id="profile-a")
    lock = str(tmp_path / "catalog.lock")
    effects = []

    def assert_locks_released(effect):
        def independent_admission():
            with catalog_lock(lock, timeout=0.5), database.transaction():
                return True

        with ThreadPoolExecutor(max_workers=1) as executor:
            assert executor.submit(independent_admission).result(2)
        effects.append(effect)

    def start(_profile, _log, **options):
        assert_locks_released("start")
        current = ledger.active_runs()[0]
        assert current.ref.run_id == options["run_id"]
        assert ledger.claim(current.ref, current.host_id, ProcessIdentity(10002, 20002))
        options["on_ready"]()
        return True

    def stop(profile_id, run_id, timeout):
        assert_locks_released("stop")
        assert (profile_id, run_id) == (run.ref.profile_id, run.ref.run_id)
        return False  # Unconfirmed cleanup must retain this owner.

    runtime = SimpleNamespace(
        host_id="master-fixture",
        prepare_browser=lambda *_: assert_locks_released("prepare"),
        discard_prepared=lambda *_: None,
        request_stop=stop,
    )
    coordinator = RuntimeCoordinator(
        CapacityService(ledger, AssignmentDAO(database)),
        ledger,
        runtime,
        SimpleNamespace(start_thread=start),
        profile_by_id=lambda _: profile,
        authorize=lambda actor, _: actor,
        lock_path=lock,
    )
    ref = ProfileRefDTO(profile.profile_id, profile.name)
    run = coordinator.reserve_automation(SERVICE, ref, session_callback(database))
    assert effects == []
    coordinator.start_reserved_automation(SERVICE, run.ref)
    assert effects == ["prepare", "start"]
    with pytest.raises(DomainError) as stale:
        coordinator.stop_automation(replace(run, host_id="unrelated-host"))
    assert stale.value.code is ErrorCode.STALE_RUN
    assert not coordinator.stop(SERVICE, ref)
    assert effects == ["prepare", "start", "stop"]
    assert AutomationSessionDAO(database).active_for_profile(profile.profile_id).state == "stopping"
    assert ledger.active_runs()[0].ref == run.ref


def test_late_exact_stop_cannot_stop_new_profile_run(tmp_path):
    database = ExtensionDatabase(tmp_path / "state.sqlite")
    ledger = CapacityLedger(database)
    old = reserve(database)
    assert ledger.cancel_unclaimed(old.ref)
    dao = AutomationSessionDAO(database)
    dao.reconcile_terminal(dao.active_for_profile(old.ref.profile_id).session_id)
    replacement = ledger.reserve([old.ref.profile_id], old.host_id).runs[0]
    profile = Profile("Profile A", profile_id=old.ref.profile_id)
    coordinator = RuntimeCoordinator(
        CapacityService(ledger, AssignmentDAO(database)),
        ledger,
        SimpleNamespace(
            host_id=old.host_id, request_stop=lambda *_: pytest.fail("replacement stopped")
        ),
        SimpleNamespace(),
        profile_by_id=lambda _: profile,
        authorize=lambda actor, _: actor,
        lock_path=str(tmp_path / "catalog.lock"),
    )
    assert coordinator.stop_automation(old)
    assert ledger.get(replacement.ref).status is RunStatus.RESERVED
