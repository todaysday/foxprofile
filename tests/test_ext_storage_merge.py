"""Upgrade both published schema families without losing their durable owners."""

import json
import sqlite3
from pathlib import Path

import pytest

from foxprofile_ext.storage.database import ExtensionDatabase

SNAPSHOTS = Path(__file__).resolve().parents[1] / "deploy" / "extension"


def _historical_database(path, family, version):
    filename = "schema-v8.json" if family == "files" else "schema-automation-v8.json"
    if family == "automation" and version == 7:
        filename = "schema-v7.json"
    statements = json.loads((SNAPSHOTS / filename).read_text())
    with sqlite3.connect(path) as db:
        for statement in sorted(statements, key=lambda value: "CREATE TABLE" not in value):
            db.execute(statement)
        if family == "files" and version == 7:
            db.execute("ALTER TABLE profile_file_transfers DROP COLUMN owner_host_id")
        db.execute(f"PRAGMA user_version = {version}")
        db.execute("INSERT INTO settings VALUES ('max_concurrent_profiles', '3')")
        db.execute("INSERT INTO capacity_recovery VALUES (1, 0)")
        db.execute(
            "INSERT INTO browser_runs (run_id, profile_id, host_id, status, created_at) "
            "VALUES ('pending', 'pending-profile', 'local', 'reserved', 100)"
        )
        db.execute(
            "INSERT INTO browser_runs "
            "(run_id, profile_id, host_id, status, pid, start_ticks, created_at) "
            "VALUES ('live', 'live-profile', 'local', 'running', 123, 456, 100)"
        )
        if family == "files":
            db.execute(
                "UPDATE browser_runs SET automation_session_id='historical-owner' WHERE run_id='live'"
            )
            db.execute(
                "INSERT INTO profile_file_transfers "
                "(operation_id, profile_id, run_id, run_scope, kind, reserved_bytes, "
                "owner_pid, owner_start_ticks, stage_name) "
                "VALUES ('transfer', 'live-profile', 'live', 'local-scope', 'upload', "
                "8192, 987, 654, 'owned-stage')"
            )
            if version == 8:
                db.execute("UPDATE profile_file_transfers SET owner_host_id='local'")
            db.execute("INSERT INTO profile_file_run_barriers VALUES ('live', 'live-profile')")
        else:
            db.execute("UPDATE browser_runs SET automation_mode=1 WHERE run_id='live'")
            db.execute(
                "INSERT INTO automation_sessions "
                "(session_id, service_id, request_id, client_tag, profile_id, run_id, "
                "host_id, state, created_at, updated_at, expires_at) "
                "VALUES ('session', 'service', 'request', 'test', 'live-profile', 'live', "
                "'local', 'attached', 100, 100, 200)"
            )
            db.execute(
                "INSERT INTO automation_relay_grants "
                "(token_hash, session_id, profile_id, run_id, worker_id, worker_boot_id, "
                "connection_generation, created_at, expires_at) VALUES (?, 'session', "
                "'live-profile', 'live', 'worker', 'boot', 2, 100, 200)",
                ("a" * 64,),
            )
            if version == 8:
                db.execute(
                    "INSERT INTO browser_run_launch_authority "
                    "VALUES ('pending', 'user', 'personal-session', 7, 1)"
                )


@pytest.mark.parametrize("family", ["files", "automation"])
@pytest.mark.parametrize("version", [7, 8])
def test_both_schema_families_migrate_with_owners_intact(tmp_path, family, version):
    path = tmp_path / "previous.sqlite3"
    _historical_database(path, family, version)
    ExtensionDatabase(path)
    database = ExtensionDatabase(path)
    with database.read() as db:
        assert db.execute("PRAGMA user_version").fetchone()[0] == 9
        assert db.execute("PRAGMA foreign_key_check").fetchall() == []
        assert db.execute("SELECT setting_value FROM settings").fetchone()[0] == "3"
        live = db.execute("SELECT * FROM browser_runs WHERE run_id='live'").fetchone()
        assert (live["status"], live["pid"], live["start_ticks"]) == ("running", 123, 456)
        pending = db.execute("SELECT status FROM browser_runs WHERE run_id='pending'").fetchone()[0]
        assert pending == ("reserved" if (family, version) == ("automation", 8) else "cancelled")
        if family == "files":
            assert live["automation_session_id"] == "historical-owner"
            assert live["automation_mode"] == 0
            transfer = db.execute("SELECT * FROM profile_file_transfers").fetchone()
            assert tuple(transfer[key] for key in ("run_id", "reserved_bytes", "stage_name")) == (
                "live",
                8192,
                "owned-stage",
            )
            assert transfer["owner_host_id"] == ("local" if version == 8 else None)
            assert tuple(db.execute("SELECT * FROM profile_file_run_barriers").fetchone()) == (
                "live",
                "live-profile",
            )
            assert db.execute("SELECT COUNT(*) FROM automation_sessions").fetchone()[0] == 0
        else:
            assert live["automation_session_id"] == "session"
            assert live["automation_mode"] == 1
            assert tuple(
                db.execute("SELECT state, expires_at FROM automation_sessions").fetchone()
            ) == (
                "attached",
                200,
            )
            assert (
                db.execute("SELECT token_hash FROM automation_relay_grants").fetchone()[0]
                == "a" * 64
            )
            assert db.execute("SELECT COUNT(*) FROM profile_file_transfers").fetchone()[0] == 0
            if version == 8:
                assert tuple(
                    db.execute("SELECT * FROM browser_run_launch_authority").fetchone()
                ) == (
                    "pending",
                    "user",
                    "personal-session",
                    7,
                    1,
                )


@pytest.mark.parametrize("family", ["files", "automation"])
def test_family_upgrade_rolls_back_ddl_and_owners_on_failure(tmp_path, family):
    path = tmp_path / "previous.sqlite3"
    _historical_database(path, family, 8)
    collision = "automation_sessions" if family == "files" else "profile_file_run_barriers"
    with sqlite3.connect(path) as db:
        db.execute(f"CREATE TABLE {collision} (unexpected TEXT)")
        before = "\n".join(db.iterdump())
    with pytest.raises(sqlite3.OperationalError, match="already exists"):
        ExtensionDatabase(path)
    with sqlite3.connect(path) as db:
        assert db.execute("PRAGMA user_version").fetchone()[0] == 8
        assert "\n".join(db.iterdump()) == before


def test_unified_schema_snapshot_matches_fresh_database(tmp_path):
    database = ExtensionDatabase(tmp_path / "new.sqlite3")
    with database.read() as db:
        schema = [
            row[0]
            for row in db.execute(
                "SELECT sql FROM sqlite_master WHERE sql IS NOT NULL ORDER BY type, name"
            )
        ]
    assert schema == json.loads((SNAPSHOTS / "schema-v9.json").read_text())
