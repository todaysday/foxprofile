"""Reconcile dead local runs after Files reclaims a previous Master's handles."""

import os
import sys
from types import SimpleNamespace

import pytest

from foxprofile_ext.dto import ProcessIdentity
from foxprofile_ext.files.contracts import FilesOwner
from foxprofile_ext.files.transfers import files_quiescent
from foxprofile_ext.runtime.registry import current_host_id, process_identity
from foxprofile_ext.storage.capacity import ProcessLiveness, RunStatus
from src.core.container import Container
from src.services.profile import manager as manager_module

pytestmark = pytest.mark.skipif(sys.platform != "linux", reason="Protected Files runtime is Linux")


def _configure(tmp_path, monkeypatch, factory):
    monkeypatch.setenv("FOXPROFILE_EXT_ENABLED", "true")
    monkeypatch.setenv("FOXPROFILE_EXT_DB", str(tmp_path / "state.db"))
    monkeypatch.setattr(manager_module, "DATA_DIR", tmp_path / "data")
    monkeypatch.setattr(manager_module, "PROFILES_FILE", tmp_path / "profiles.json")
    monkeypatch.setattr("src.core.container.setup_logging", lambda *_: None)
    monkeypatch.setattr("foxprofile_ext.compatibility.require_compatible_hooks", lambda: None)
    monkeypatch.setattr("foxprofile_ext.runtime_factory.build_run_coordinator", factory)


def _running(ledger, profile, host, identity):
    run = ledger.reserve((profile,), host).runs[0]
    assert ledger.claim(run.ref, host, identity)
    assert ledger.mark_running(run.ref)
    return ledger.get(run.ref)


def _retained_stage(database, run, identity):
    owner = FilesOwner.from_run(run)
    with database.transaction() as db:
        db.execute(
            "INSERT INTO profile_file_transfers VALUES (?, ?, ?, ?, 'upload', 10, ?, ?, NULL, ?)",
            (
                run.ref.run_id,
                owner.profile_id,
                owner.run_id,
                owner.run_scope,
                identity.pid,
                identity.start_ticks,
                current_host_id(),
            ),
        )


@pytest.mark.parametrize("initial_liveness", [ProcessLiveness.DEAD, ProcessLiveness.UNKNOWN])
def test_reclaimed_master_stage_releases_exact_dead_local_run(
    tmp_path, monkeypatch, initial_liveness
):
    observed = SimpleNamespace()

    def build(database, catalog, auth, assignments, ledger):
        del catalog, auth, assignments
        host = current_host_id()
        observed.ledger = ledger
        observed.run = _running(ledger, "profile", host, ProcessIdentity(2**30 - 1, 1))
        _retained_stage(database, observed.run, ProcessIdentity(2**30, 1))
        observed.initial = ledger.recover(lambda *_: initial_liveness)
        assert ledger.get(observed.run.ref).status is RunStatus.RUNNING
        observed.forgotten = []
        runtime = SimpleNamespace(
            host_id=host,
            _probe_run=lambda *_: ProcessLiveness.DEAD,
            _forget_terminal_run=observed.forgotten.append,
        )
        return SimpleNamespace(
            runtime=runtime, launcher=SimpleNamespace(), shutdown=lambda **_: None
        )

    _configure(tmp_path, monkeypatch, build)
    container = Container()
    try:
        assert observed.initial.released_dead == 0
        assert files_quiescent(observed.ledger.database, observed.run.ref)
        assert observed.ledger.get(observed.run.ref).status is RunStatus.CLOSED
        assert observed.forgotten == [observed.run.ref]
        replacement = observed.ledger.reserve(("profile",), current_host_id())
        assert len(replacement.newly_reserved) == 1
        assert replacement.newly_reserved[0] != observed.run.ref
    finally:
        container.shutdown()


def test_post_files_recovery_preserves_live_held_unknown_and_remote_runs(tmp_path, monkeypatch):
    observed = SimpleNamespace()

    def build(database, catalog, auth, assignments, ledger):
        del catalog, auth, assignments
        host = current_host_id()
        identities = {
            "live": ProcessIdentity(2**30 - 1, 1),
            "held": ProcessIdentity(2**30 - 2, 1),
            "unknown": ProcessIdentity(2**30 - 3, 1),
        }
        states = {
            identities["live"]: ProcessLiveness.LIVE,
            identities["held"]: ProcessLiveness.DEAD,
            identities["unknown"]: ProcessLiveness.UNKNOWN,
        }
        observed.ledger = ledger
        observed.runs = {
            name: _running(ledger, name, host, identity) for name, identity in identities.items()
        }
        _retained_stage(database, observed.runs["held"], process_identity(os.getpid()))
        ledger.recover(lambda _host, identity: states[identity])
        # A shared database can already have a current remote generation. The
        # local follow-up must never run global recover() over that assignment.
        with database.transaction() as db:
            db.execute(
                "INSERT INTO browser_runs (run_id, profile_id, host_id, status, created_at) "
                "VALUES ('remote-run', 'remote-profile', 'worker:worker-a:boot-a', 'running', 0)"
            )
            db.execute(
                "INSERT INTO browser_run_placements "
                "(run_id, worker_id, worker_boot_id, connection_generation) "
                "VALUES ('remote-run', 'worker-a', 'boot-a', 7)"
            )
        observed.forgotten = []
        runtime = SimpleNamespace(
            host_id=host,
            _probe_run=lambda _host, identity: states[identity],
            _forget_terminal_run=observed.forgotten.append,
        )
        return SimpleNamespace(
            runtime=runtime, launcher=SimpleNamespace(), shutdown=lambda **_: None
        )

    _configure(tmp_path, monkeypatch, build)
    container = Container()
    try:
        for run in observed.runs.values():
            assert observed.ledger.get(run.ref).status is RunStatus.RUNNING
        remote = next(run for run in observed.ledger.active_runs() if run.worker_id is not None)
        assert remote.status is RunStatus.RUNNING and remote.connection_generation == 7
        assert not files_quiescent(observed.ledger.database, observed.runs["held"].ref)
        assert observed.forgotten == []
        with observed.ledger.database.read() as db:
            assert db.execute("SELECT blocked FROM capacity_recovery").fetchone()[0] == 1
    finally:
        container.shutdown()


def test_injected_coordinator_needs_no_production_recovery_methods(tmp_path, monkeypatch):
    def unexpected(*_args):
        pytest.fail("An injected coordinator must not be replaced or recovered")

    _configure(tmp_path, monkeypatch, unexpected)
    container = Container(run_coordinator=SimpleNamespace(shutdown=lambda **_: None))
    try:
        assert container.files is not None
    finally:
        container.shutdown()
