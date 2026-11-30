"""Both pre-merge Worker databases retain ownership after the combined upgrade."""

import json
import sqlite3

import pytest

from foxprofile_ext.dto import BrowserRunRefDTO
from foxprofile_ext.storage.capacity import CapacityLedger, RunStatus
from foxprofile_ext.workers.execution import WorkerExecutionDatabase, assert_worker_only_database


@pytest.mark.parametrize("source", ["files-v1", "automation-v2"])
def test_worker_upgrade_preserves_run_context_and_both_feature_states(tmp_path, source):
    path = tmp_path / "worker.sqlite3"
    automation = source == "automation-v2"
    ref = BrowserRunRefDTO("profile-a", "run-a")
    context = {
        "profile_id": ref.profile_id,
        "run_id": ref.run_id,
        "worker_id": "worker-a",
        "worker_boot_id": "boot-a",
        "connection_generation": 3,
        "automation_mode": automation,
    }
    with sqlite3.connect(path) as connection:
        connection.execute(
            "CREATE TABLE browser_runs (run_id TEXT PRIMARY KEY, profile_id TEXT NOT NULL, "
            "host_id TEXT NOT NULL, status TEXT NOT NULL, pid INTEGER, start_ticks INTEGER, "
            "created_at REAL NOT NULL)"
        )
        connection.execute(
            "INSERT INTO browser_runs VALUES (?, ?, 'worker-host', 'running', 12345, 67, 1)",
            (ref.run_id, ref.profile_id),
        )
        if automation:
            connection.execute(
                "ALTER TABLE browser_runs ADD COLUMN automation_mode INTEGER NOT NULL DEFAULT 0"
            )
            connection.execute("UPDATE browser_runs SET automation_mode = 1")
        else:
            connection.execute(
                "CREATE TABLE profile_file_transfers (operation_id TEXT PRIMARY KEY, "
                "profile_id TEXT NOT NULL, run_id TEXT NOT NULL, run_scope TEXT NOT NULL, "
                "kind TEXT NOT NULL, reserved_bytes INTEGER NOT NULL, owner_pid INTEGER NOT NULL, "
                "owner_start_ticks INTEGER NOT NULL, stage_name TEXT, owner_host_id TEXT)"
            )
            connection.execute(
                "INSERT INTO profile_file_transfers VALUES "
                "('operation-a', ?, ?, 'scope-a', 'download', 128, 12345, 67, NULL, 'worker-host')",
                (ref.profile_id, ref.run_id),
            )
            connection.execute(
                "CREATE TABLE profile_file_run_barriers (run_id TEXT PRIMARY KEY, "
                "profile_id TEXT NOT NULL)"
            )
            connection.execute(
                "INSERT INTO profile_file_run_barriers VALUES (?, ?)",
                (ref.run_id, ref.profile_id),
            )
        connection.execute(
            "CREATE TABLE capacity_recovery (singleton INTEGER PRIMARY KEY, blocked INTEGER NOT NULL, "
            "run_context_json TEXT NOT NULL, stopped_proofs_json TEXT NOT NULL DEFAULT '{}')"
        )
        connection.execute(
            "INSERT INTO capacity_recovery(singleton, blocked, run_context_json) VALUES (1, 0, ?)",
            (json.dumps({ref.run_id: context}),),
        )
        connection.execute(f"PRAGMA user_version = {2 if automation else 1}")

    database = WorkerExecutionDatabase(path)
    run = CapacityLedger(database).get(ref)
    assert run.status is RunStatus.RUNNING
    assert run.automation_mode is automation
    assert (run.process.pid, run.process.start_ticks) == (12345, 67)
    assert database.run_context(ref.run_id) == context
    with database.read() as connection:
        assert connection.execute("PRAGMA user_version").fetchone()[0] == 2
        claims = tuple(connection.execute("SELECT * FROM profile_file_transfers"))
        barriers = tuple(connection.execute("SELECT * FROM profile_file_run_barriers"))
        if automation:
            assert claims == barriers == ()
        else:
            assert tuple(claims[0]) == (
                "operation-a",
                ref.profile_id,
                ref.run_id,
                "scope-a",
                "download",
                128,
                12345,
                67,
                None,
                "worker-host",
            )
            assert tuple(barriers[0]) == (ref.run_id, ref.profile_id)
        descriptor_columns = {
            row[1] for row in connection.execute("PRAGMA table_info(runtime_descriptors)")
        }
        assert {"automation_endpoint", "automation_runtime"} <= descriptor_columns
    reopened = WorkerExecutionDatabase(path)
    reopened.update_run_context(ref.run_id, clean_stopped=True)
    assert database.run_context(ref.run_id) == {**context, "clean_stopped": True}
    assert_worker_only_database(path)
