"""Logical transfer admission and stop proofs use real files and SQLite."""

import contextlib
import errno
import os
import sqlite3
import sys
import threading
import time
from types import SimpleNamespace

import pytest

from foxprofile_ext.dto import ProcessIdentity
from foxprofile_ext.files.contracts import FilesError, FilesOwner
from foxprofile_ext.files.transfers import (
    TransferManager,
    files_quiescent,
    wait_for_file_quiescence,
)
from foxprofile_ext.runtime.coordinator import RuntimeCoordinator
from foxprofile_ext.runtime.registry import current_host_id
from foxprofile_ext.storage import CapacityLedger, ExtensionDatabase
from foxprofile_ext.storage.capacity import ProcessLiveness


@pytest.fixture
def manager(tmp_path):
    if not sys.platform.startswith("linux"):
        pytest.skip("Protected Files transfers require Linux /proc, FDs and O_TMPFILE")
    value = TransferManager(ExtensionDatabase(tmp_path / "state.db"), tmp_path / "staging")
    yield value
    for operation in tuple(value._operations.values()):
        operation.close()
    value.shutdown()


def begin(manager, profile="alpha", run="run-a", *, kind="upload", size=10, staged=True):
    return manager.begin(FilesOwner(profile, run), kind, size, lambda: None, staged=staged)


def assert_error(code, callable):
    with pytest.raises(FilesError) as caught:
        callable()
    assert caught.value.code == code
    return caught.value


def test_run_scope_includes_run_and_remote_generation():
    first = FilesOwner("profile", "run")
    assert first.run_scope == FilesOwner("profile", "run").run_scope
    assert first.run_scope != FilesOwner("profile", "new-run").run_scope
    remote = FilesOwner("profile", "run", "worker", "boot", 1)
    assert remote.run_scope != FilesOwner("profile", "run", "worker", "boot", 2).run_scope
    assert remote.run_scope != first.run_scope
    assert "profile" not in first.run_scope


def test_permits_count_logical_operations_and_second_leg_reuses_one(manager):
    operations = [begin(manager, profile=str(index), run=str(index)) for index in range(4)]
    operations[0].pin()
    operations[0].unpin()
    assert_error("transfer_limit", lambda: begin(manager, "fifth", "fifth"))
    metadata = begin(manager, kind="action", staged=False, size=0)
    metadata.close()
    operations[0].close()
    replacement = begin(manager, "replacement", "replacement")
    replacement.close()
    for operation in operations:
        operation.close()


def test_one_upload_per_profile_across_two_managers(manager, tmp_path):
    operation = begin(manager)
    second = TransferManager(manager.database, manager.directory)
    try:
        assert_error("transfer_limit", lambda: begin(second))
    finally:
        second.shutdown()
        operation.close()


def test_reserved_stage_remains_charged_until_http_pin_closes(manager):
    manager.staging_limit = 10
    operation = begin(manager)
    operation.stage.write(b"1234567890")
    operation.stage.flush()
    operation.pin()
    operation.close()
    assert not operation.closed.is_set()
    assert not operation.stage.closed
    assert os.fstat(operation.stage.fileno()).st_size == 10
    assert_error("staging_budget", lambda: begin(manager, "other", "other", size=1))
    operation.unpin()
    assert operation.closed.is_set()
    assert operation.stage.closed
    replacement = begin(manager, "other", "other", size=10)
    replacement.close()


def test_failed_owned_handle_cleanup_retains_budget_and_occupied_run(manager):
    operation = begin(manager)
    retry = []

    def fail(*args, **kwargs):
        if not retry:
            raise OSError(errno.EIO, "synthetic close failure")

    operation.own(fail)
    with pytest.raises(OSError):
        operation.close()
    assert not files_quiescent(manager.database, operation.owner)
    assert not operation.closed.is_set()
    retry.append(True)
    operation.close()
    assert files_quiescent(manager.database, operation.owner)


@pytest.mark.parametrize("failure", ["owned_handle", "reservation_delete"])
@pytest.mark.parametrize("entrypoint", ["drain", "shutdown"])
def test_management_retries_joined_cleanup_after_transient_failure(
    manager, monkeypatch, failure, entrypoint
):
    operation = begin(manager)
    failures = 0

    def fail_once():
        nonlocal failures
        failures += 1
        if failures == 1:
            raise sqlite3.OperationalError("synthetic transient cleanup failure")

    if failure == "owned_handle":
        operation.own(fail_once)
    else:
        original_transaction = manager.database.transaction

        @contextlib.contextmanager
        def transaction():
            with original_transaction() as connection:

                def execute(sql, *args, **kwargs):
                    if sql.startswith("DELETE FROM profile_file_transfers"):
                        fail_once()
                    return connection.execute(sql, *args, **kwargs)

                yield SimpleNamespace(execute=execute)

        monkeypatch.setattr(manager.database, "transaction", transaction)

    with pytest.raises(sqlite3.OperationalError):
        operation.close()
    assert not operation.closed.is_set()
    assert not files_quiescent(manager.database, operation.owner)
    if entrypoint == "drain":
        assert manager.drain(operation.owner, timeout=0.2)
    else:
        manager.shutdown()
    assert operation.closed.is_set()
    assert operation.stage.closed
    assert files_quiescent(manager.database, operation.owner)
    assert failures == 2


def test_cleanup_retry_never_closes_a_still_pinned_leg(manager):
    operation = begin(manager)
    operation.pin()
    operation.close()
    assert not manager.drain(operation.owner, timeout=0.01)
    manager.shutdown()
    assert not operation.closed.is_set()
    assert not operation.stage.closed
    operation.unpin()
    assert operation.closed.is_set()
    assert manager._directory_fd is None


def test_unknown_upload_reserves_full_cap_before_body(manager):
    manager.staging_limit = 99 * 1024 * 1024
    assert_error("staging_budget", lambda: begin(manager, size=None))
    assert not list(manager.directory.iterdir())


def test_disk_preflight_rejects_without_stage_or_reservation(manager, monkeypatch):
    monkeypatch.setattr(os, "fstatvfs", lambda _: SimpleNamespace(f_bavail=0, f_frsize=4096))
    error = assert_error("insufficient_storage", lambda: begin(manager))
    assert error.status == 507
    assert not manager._operations
    assert not list(manager.directory.iterdir())


@pytest.mark.parametrize("materialized", [False, True])
def test_disk_preflight_counts_unwritten_demand_separately_from_retained_budget(
    manager, monkeypatch, materialized
):
    size = 1024 * 1024
    first = begin(manager, size=size)
    if materialized:
        first.stage.write(b"x" * size)
        first.stage.flush()
        assert os.fstat(first.stage.fileno()).st_blocks * 512 >= size
    monkeypatch.setattr(
        os, "fstatvfs", lambda _: SimpleNamespace(f_bavail=3 * size // 2, f_frsize=1)
    )
    if materialized:
        second = begin(manager, "other", "other", size=size)
        with manager.database.read() as db:
            assert (
                db.execute("SELECT SUM(reserved_bytes) FROM profile_file_transfers").fetchone()[0]
                == 2 * size
            )
        second.close()
    else:
        assert_error("insufficient_storage", lambda: begin(manager, "other", "other", size=size))
    first.close()


def test_opaque_other_manager_stage_keeps_conservative_disk_charge(manager, monkeypatch):
    size = 1024 * 1024
    first = begin(manager, size=size)
    first.stage.write(b"x" * size)
    first.stage.flush()
    other = TransferManager(manager.database, manager.directory)
    monkeypatch.setattr(
        os, "fstatvfs", lambda _: SimpleNamespace(f_bavail=3 * size // 2, f_frsize=1)
    )
    try:
        assert_error("insufficient_storage", lambda: begin(other, "other", "other", size=size))
    finally:
        other.shutdown()
        first.close()


def test_cancel_blocks_only_exact_run_and_wait_does_not_free_open_handle(manager):
    operation = begin(manager)
    manager.cancel_run(operation.owner)
    assert_error("stale_run", operation.check)
    assert_error("stale_run", lambda: begin(manager, kind="action", staged=False, size=0))
    assert not manager.drain(operation.owner, timeout=0.01)
    newer = begin(manager, run="run-b", kind="download", staged=False, size=0)
    newer.close()
    operation.close()
    assert manager.drain(operation.owner, timeout=0.01)


def test_deadline_does_not_extend_when_chunk_activity_occurs(manager):
    operation = begin(manager)
    operation.deadline = time.monotonic() - 1
    error = assert_error("transfer_timeout", operation.check)
    assert error.status == 504
    assert not operation.closed.is_set()
    operation.close()


def test_local_process_death_cannot_release_run_with_owned_files(manager):
    ledger = CapacityLedger(manager.database)
    run = ledger.reserve(("alpha",), "local-host").runs[0]
    identity = ProcessIdentity(12345, 999)
    assert ledger.claim(run.ref, "local-host", identity)
    assert ledger.mark_running(run.ref)
    operation = begin(manager, profile="alpha", run=run.ref.run_id)
    assert not ledger.release_after_exit(run.ref, identity, lambda *_: ProcessLiveness.DEAD)
    assert not wait_for_file_quiescence(manager.database, run.ref, timeout=0.01)
    operation.close()
    assert ledger.release_after_exit(run.ref, identity, lambda *_: ProcessLiveness.DEAD)


def test_stage_permissions_and_source_handle_are_private(manager):
    operation = begin(manager)
    assert os.fstat(operation.stage.fileno()).st_mode & 0o777 == 0o600
    assert manager.directory.stat().st_mode & 0o777 == 0o700
    operation.close()


def test_download_cap_checked_before_source_admission(manager):
    error = assert_error(
        "download_too_large", lambda: begin(manager, kind="download", size=2 * 1024**3 + 1)
    )
    assert error.status == 413
    assert not manager._operations


def test_stop_starts_browser_while_files_drain_without_database_lock(manager):
    ledger = CapacityLedger(manager.database)
    run = ledger.reserve(("alpha",), "local-host").runs[0]
    identity = ProcessIdentity(12345, 999)
    assert ledger.claim(run.ref, "local-host", identity)
    assert ledger.mark_running(run.ref)
    run = ledger.get(run.ref)
    started = threading.Event()
    events = []

    def stop(profile_id, run_id, timeout):
        assert (profile_id, run_id) == (run.ref.profile_id, run.ref.run_id)
        events.append("browser-stop")
        started.set()
        return False

    def drain(current, timeout):
        assert started.wait(2)
        with manager.database.transaction() as db:
            db.execute("UPDATE capacity_recovery SET blocked = 0")
        events.append("file-drain")
        return False

    coordinator = SimpleNamespace(
        files=SimpleNamespace(cancel_run=lambda _: events.append("cancel"), drain=drain),
        runtime=SimpleNamespace(request_stop=stop),
    )
    assert RuntimeCoordinator._stop_local(coordinator, run, 0.1) is False
    assert events == ["cancel", "browser-stop", "file-drain"]


def test_shutdown_retains_directory_until_owned_pin_closes(manager):
    operation = begin(manager)
    operation.pin()
    operation.close()
    manager.shutdown()
    assert manager._directory_fd is not None
    operation.unpin()
    assert manager._directory_fd is None
    manager.shutdown()


def test_recovery_requires_dead_master_and_remote_quiescence_proof(manager):
    local = FilesOwner("local-profile", "local-run")
    remote = FilesOwner("remote-profile", "remote-run", "worker", "boot", 1)
    unknown = FilesOwner("unknown-profile", "unknown-run")
    with manager.database.transaction() as db:
        for number, owner, host in (
            (1, local, current_host_id()),
            (2, remote, current_host_id()),
            (3, unknown, "unknown-host"),
        ):
            db.execute(
                "INSERT INTO profile_file_transfers VALUES (?, ?, ?, ?, 'upload', 10, ?, 1, NULL, ?)",
                (f"{number:032x}", owner.profile_id, owner.run_id, owner.run_scope, 2**30, host),
            )
    manager.recover_dead()
    assert files_quiescent(manager.database, local)
    assert not files_quiescent(manager.database, remote)
    assert not files_quiescent(manager.database, unknown)
    manager.recover_dead(remote, worker_quiescent=True)
    assert files_quiescent(manager.database, remote)
    assert not files_quiescent(manager.database, unknown)
