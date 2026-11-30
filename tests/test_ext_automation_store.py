"""Real SQLite automation admission, lifetime and one-use grant checks."""

import sqlite3
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace

import pytest

from foxprofile_ext.dto import BrowserRunRefDTO
from foxprofile_ext.errors import DomainError, ErrorCode
from foxprofile_ext.storage.automation import AutomationSessionDAO
from foxprofile_ext.storage.capacity import CapacityLedger
from foxprofile_ext.storage.database import ExtensionDatabase


def _store(tmp_path, clock=lambda: 100.0):
    database = ExtensionDatabase(tmp_path / "state.sqlite3")
    return AutomationSessionDAO(database, clock=clock), CapacityLedger(database)


def _reserve(dao, ledger, profile="profile", request="request", service="service"):
    sessions = []

    def claim(connection, run):
        sessions.append(
            dao.create_in_transaction(
                connection,
                service_id=service,
                request_id=request,
                profile_id=profile,
                client_tag="test-client",
                run=run,
                now=dao.clock(),
            )
        )

    ledger.reserve([profile], "local", automation=True, on_reserved=claim)
    return sessions[0]


def _running(dao, record, *, remote=False, ready=True):
    with dao.database.transaction() as db:
        db.execute("UPDATE browser_runs SET status = 'running' WHERE run_id = ?", (record.run_id,))
        if remote:
            db.execute(
                "INSERT INTO workers (worker_id, credential_hash, manifest_digest, connected, "
                "boot_id, connection_generation) VALUES ('worker', 'fixture-hash', 'fixture', "
                "1, 'boot', 1)"
            )
            db.execute(
                "INSERT INTO browser_run_placements "
                "(run_id, worker_id, worker_boot_id, connection_generation) VALUES (?, 'worker', 'boot', 1)",
                (record.run_id,),
            )
            db.execute(
                "UPDATE browser_runs SET host_id = 'worker:worker:boot' WHERE run_id = ?",
                (record.run_id,),
            )
            db.execute(
                "UPDATE automation_sessions SET host_id = 'worker:worker:boot', worker_id = 'worker', "
                "worker_boot_id = 'boot', connection_generation = 1 WHERE session_id = ?",
                (record.session_id,),
            )
    if ready:
        assert dao.mark_ready(
            record.session_id, "windows", {"fixture": "runtime"}, now=100, expires_at=160
        )
    return dao.get(record.session_id)


def test_v6_migration_preserves_existing_runs_and_private_descriptors(tmp_path):
    path = tmp_path / "previous.sqlite3"
    with sqlite3.connect(path) as db:
        db.executescript(
            "CREATE TABLE browser_runs (run_id TEXT PRIMARY KEY, profile_id TEXT, status TEXT, "
            "host_id TEXT, pid INTEGER);"
            "INSERT INTO browser_runs VALUES ('old-run', 'profile', 'running', 'local', 123);"
            "CREATE TABLE browser_run_placements (run_id TEXT PRIMARY KEY, worker_id TEXT);"
            "CREATE TABLE runtime_descriptors (run_id TEXT PRIMARY KEY, control_token TEXT);"
            "INSERT INTO runtime_descriptors VALUES ('old-run', 'synthetic-private-token');"
            "PRAGMA user_version = 6;"
        )
    database = ExtensionDatabase(path)
    ExtensionDatabase(path)
    with database.read() as db:
        assert db.execute("PRAGMA user_version").fetchone()[0] == 9
        assert tuple(
            db.execute(
                "SELECT run_id,profile_id,status,automation_mode FROM browser_runs"
            ).fetchone()
        ) == (
            "old-run",
            "profile",
            "running",
            0,
        )
        assert tuple(db.execute("SELECT * FROM runtime_descriptors").fetchone()) == (
            "old-run",
            "synthetic-private-token",
            None,
            None,
        )
        assert db.execute("SELECT COUNT(*) FROM automation_sessions").fetchone()[0] == 0


def test_session_and_capacity_claim_roll_back_together(tmp_path):
    dao, ledger = _store(tmp_path)

    def rejected_claim(connection, run):
        dao.create_in_transaction(
            connection,
            service_id="service",
            request_id="request",
            profile_id="profile",
            client_tag="test",
            run=run,
            now=100,
        )
        raise RuntimeError("simulated failure before commit")

    with pytest.raises(RuntimeError):
        ledger.reserve(["profile"], "local", automation=True, on_reserved=rejected_claim)
    assert not ledger.active_runs()
    assert not dao.active()


def test_session_creation_stamps_files_owner_in_reservation_transaction(tmp_path):
    dao, ledger = _store(tmp_path)
    record = _reserve(dao, ledger)
    with dao.database.read() as db:
        assert tuple(
            db.execute(
                "SELECT automation_mode, automation_session_id FROM browser_runs WHERE run_id=?",
                (record.run_id,),
            ).fetchone()
        ) == (1, record.session_id)


def test_conflicting_files_owner_rolls_back_automation_and_capacity(tmp_path):
    dao, ledger = _store(tmp_path)

    def conflicting_claim(connection, run):
        connection.execute(
            "UPDATE browser_runs SET automation_session_id='different-owner' WHERE run_id=?",
            (run.ref.run_id,),
        )
        dao.create_in_transaction(
            connection,
            service_id="service",
            request_id="request",
            profile_id="profile",
            client_tag="test",
            run=run,
            now=100,
        )

    with pytest.raises(DomainError) as error:
        ledger.reserve(["profile"], "local", automation=True, on_reserved=conflicting_claim)
    assert error.value.code == ErrorCode.STALE_RUN
    with dao.database.read() as db:
        assert db.execute("SELECT COUNT(*) FROM browser_runs").fetchone()[0] == 0
        assert db.execute("SELECT COUNT(*) FROM automation_sessions").fetchone()[0] == 0


def test_two_independent_callers_create_only_one_session_and_run(tmp_path):
    dao, ledger = _store(tmp_path)

    def claim(index):
        other = ExtensionDatabase(dao.database.path)
        try:
            return _reserve(AutomationSessionDAO(other), CapacityLedger(other), request=str(index))
        except DomainError as error:
            return error.code

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(claim, range(2)))
    assert sum(result == ErrorCode.PROFILE_BUSY for result in results) == 1
    assert len(dao.active()) == len(ledger.active_runs()) == 1


def test_request_identity_conflict_rolls_back_other_profile_reservation(tmp_path):
    dao, ledger = _store(tmp_path)
    first = _reserve(dao, ledger)
    assert dao.find_request("service", "request") == first
    with pytest.raises(DomainError) as caught:
        _reserve(dao, ledger, profile="other")
    assert caught.value.code is ErrorCode.AUTOMATION_REQUEST_CONFLICT
    assert len(ledger.active_runs()) == 1
    second_identity = _reserve(dao, ledger, profile="other", service="another-service")
    assert second_identity.session_id != first.session_id


def test_attach_is_single_use_and_failed_second_attach_does_not_revoke_first(tmp_path):
    dao, ledger = _store(tmp_path)
    record = _running(dao, _reserve(dao, ledger))
    attached = dao.attach(record.session_id, "service", now=101, expires_at=131)
    with pytest.raises(DomainError) as caught:
        dao.attach(record.session_id, "service", now=102, expires_at=132)
    assert caught.value.code is ErrorCode.PROFILE_BUSY
    assert dao.get(record.session_id) == attached
    assert dao.renew(record.session_id, "other-service", now=103, expires_at=133) is False


def test_failed_save_or_unknown_run_keeps_owner_despite_age(tmp_path):
    dao, ledger = _store(tmp_path)
    record = _running(dao, _reserve(dao, ledger))
    dao.revoke_run(record.ref)
    with dao.database.transaction() as db:
        db.execute("UPDATE browser_runs SET status = 'closed' WHERE run_id = ?", (record.run_id,))
        db.execute(
            "INSERT INTO browser_run_placements (run_id, storage_outcome) VALUES (?, 'unsaved')",
            (record.run_id,),
        )
    assert dao.reconcile_terminal(record.session_id).state == "stopping"
    dao.recovering(record.session_id)
    assert dao.purge_terminal(10**10) == 0
    with pytest.raises(DomainError):
        ledger.reserve(["profile"], "local")
    assert dao.active_for_profile("profile").state == "recovering"


def test_terminal_retention_starts_at_proven_terminal_transition(tmp_path):
    now = [100.0]
    dao, ledger = _store(tmp_path, clock=lambda: now[0])
    record = _reserve(dao, ledger)
    assert ledger.cancel_unclaimed(record.ref)
    now[0] = 500.0
    terminal = dao.reconcile_terminal(record.session_id)
    assert terminal.state == "failed"
    assert terminal.terminal_at == 500
    assert terminal.expires_at is None
    assert dao.purge_terminal(500 + 86400 - 0.001) == 0
    assert dao.find_request("service", "request") == terminal
    assert dao.purge_terminal(500 + 86400) == 1
    assert dao.find_request("service", "request") is None


def test_saved_closed_run_releases_session_but_old_revoke_cannot_touch_new_owner(tmp_path):
    dao, ledger = _store(tmp_path)
    record = _running(dao, _reserve(dao, ledger))
    with dao.database.transaction() as db:
        db.execute("UPDATE browser_runs SET status = 'closed' WHERE run_id = ?", (record.run_id,))
        db.execute(
            "INSERT INTO browser_run_placements (run_id, storage_outcome) VALUES (?, 'saved')",
            (record.run_id,),
        )
    assert dao.reconcile_terminal(record.session_id).state == "closed"
    new = _reserve(dao, ledger, request="next-request")
    dao.revoke_run(record.ref)
    assert dao.get(new.session_id).state == "starting"
    with pytest.raises(DomainError):
        dao.require_run_owner(replace(ledger.get(new.ref), automation_mode=False))


def test_relay_grants_are_hashed_single_use_bound_and_revoked(tmp_path):
    now = [100.0]
    dao, ledger = _store(tmp_path, clock=lambda: now[0])
    record = _running(dao, _reserve(dao, ledger), remote=True)
    record = dao.attach(record.session_id, "service", now=100, expires_at=130)
    token = dao.issue_grant(record.session_id, record)
    with dao.database.read() as db:
        row = db.execute("SELECT * FROM automation_relay_grants").fetchone()
        assert token not in tuple(row)
        assert len(row["token_hash"]) == 64
    assert not dao.consume_grant(token, record.session_id, "worker", "boot", 2)
    assert dao.consume_grant(token, record.session_id, "worker", "boot", 1)
    assert not dao.consume_grant(token, record.session_id, "worker", "boot", 1)
    token = dao.issue_grant(record.session_id, record)
    now[0] = 130
    assert not dao.consume_grant(token, record.session_id, "worker", "boot", 1)
    now[0] = 140
    token = dao.issue_grant(record.session_id, record)
    dao.revoke_run(record.ref)
    assert not dao.consume_grant(token, record.session_id, "worker", "boot", 1)


def test_changed_ledger_generation_invalidates_grant_and_owner(tmp_path):
    dao, ledger = _store(tmp_path)
    record = _running(dao, _reserve(dao, ledger), remote=True)
    record = dao.attach(record.session_id, "service", now=100, expires_at=130)
    run = ledger.get(record.ref)
    token = dao.issue_grant(record.session_id, run)
    with dao.database.transaction() as db:
        db.execute(
            "UPDATE browser_run_placements SET connection_generation = 2 WHERE run_id = ?",
            (record.run_id,),
        )
    assert not dao.consume_grant(token, record.session_id, "worker", "boot", 1)
    with pytest.raises(DomainError):
        dao.require_run_owner(run)
    assert dao.reconcile_terminal(record.session_id).state == "attached"


@pytest.mark.parametrize("operation", ["ready", "attach", "renew", "issue", "consume"])
@pytest.mark.parametrize(
    "worker_change",
    [
        "UPDATE workers SET boot_id = 'new-boot'",
        "UPDATE workers SET connection_generation = 2",
        "UPDATE workers SET connected = 0",
        "UPDATE workers SET revoked = 1",
        "DELETE FROM workers",
    ],
    ids=["boot", "generation", "disconnected", "revoked", "missing"],
)
def test_worker_registry_change_fences_every_lease_write_before_placement_cleanup(
    tmp_path, operation, worker_change
):
    dao, ledger = _store(tmp_path)
    record = _running(dao, _reserve(dao, ledger), remote=True, ready=operation != "ready")
    if operation in {"renew", "issue", "consume"}:
        record = dao.attach(record.session_id, "service", now=100, expires_at=130)
    token = dao.issue_grant(record.session_id, record) if operation == "consume" else None
    validated_run = ledger.get(record.ref)

    # The hub validated this tuple before I/O; the registry changes before the
    # lease CAS, while the delayed disconnect handler has not touched placement.
    with dao.database.transaction() as db:
        db.execute(worker_change)
    assert ledger.get(record.ref) == validated_run

    if operation == "ready":
        assert not dao.mark_ready(
            record.session_id, "windows", {"fixture": "runtime"}, now=101, expires_at=161
        )
    elif operation == "attach":
        with pytest.raises(DomainError) as failure:
            dao.attach(record.session_id, "service", now=101, expires_at=131)
        assert failure.value.code is ErrorCode.STALE_RUN
    elif operation == "renew":
        assert not dao.renew(record.session_id, "service", now=101, expires_at=131)
    elif operation == "issue":
        with pytest.raises(DomainError) as failure:
            dao.issue_grant(record.session_id, record)
        assert failure.value.code is ErrorCode.STALE_RUN
    else:
        assert not dao.consume_grant(token, record.session_id, "worker", "boot", 1)

    assert dao.get(record.session_id) == record
    with dao.database.read() as db:
        grants = db.execute("SELECT consumed_at FROM automation_relay_grants").fetchall()
        assert len(grants) == (1 if operation == "consume" else 0)
        assert all(grant["consumed_at"] is None for grant in grants)


def test_draining_worker_preserves_its_existing_automation_lease_and_relay(tmp_path):
    dao, ledger = _store(tmp_path)
    record = _running(dao, _reserve(dao, ledger), remote=True, ready=False)
    with dao.database.transaction() as db:
        db.execute("UPDATE workers SET draining = 1")
    assert dao.mark_ready(
        record.session_id, "windows", {"fixture": "runtime"}, now=100, expires_at=160
    )
    record = dao.attach(record.session_id, "service", now=100, expires_at=130)
    assert dao.renew(record.session_id, "service", now=101, expires_at=131)
    token = dao.issue_grant(record.session_id, record)
    assert dao.consume_grant(token, record.session_id, "worker", "boot", 1)


def test_lease_claim_rejects_mismatched_profile_and_non_transaction(tmp_path):
    dao, ledger = _store(tmp_path)
    run = ledger.reserve(["profile"], "local").runs[0]
    with dao.database.read() as db, pytest.raises(DomainError):
        dao.create_in_transaction(
            db,
            service_id="service",
            request_id="request",
            profile_id="different",
            client_tag="fixture",
            run=replace(run, ref=BrowserRunRefDTO("different", run.ref.run_id)),
            now=100,
        )
