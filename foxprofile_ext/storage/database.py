"""SQLite connection and schema migration boundary for extension state."""

import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

_SCHEMA_VERSION = 9


class ExtensionDatabase:
    """Open short-lived connections to one explicit, local database path.

    Session timestamps and expiry values are Unix seconds in UTC. SQLite uses
    rollback journaling so no less-restricted WAL sidecar is left behind.
    """

    def __init__(self, path: str | Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.path.touch(mode=0o600, exist_ok=True)
        self.path.chmod(0o600)
        self._migrate()

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.path, timeout=10, isolation_level=None)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        connection.execute("PRAGMA busy_timeout = 10000")
        return connection

    def _migrate(self) -> None:
        connection = self._connect()
        try:
            connection.execute("BEGIN IMMEDIATE")
            version = connection.execute("PRAGMA user_version").fetchone()[0]
            if version > _SCHEMA_VERSION:
                raise RuntimeError(f"Unsupported extension schema version: {version}")
            if version < 1:
                for statement in (
                    "CREATE TABLE users (user_id TEXT PRIMARY KEY, username TEXT NOT NULL COLLATE NOCASE UNIQUE, password_hash TEXT NOT NULL, role TEXT NOT NULL CHECK (role IN ('admin', 'user')), active INTEGER NOT NULL CHECK (active IN (0, 1)), auth_version INTEGER NOT NULL DEFAULT 0 CHECK (auth_version >= 0))",
                    "CREATE TABLE sessions (session_id TEXT PRIMARY KEY, user_id TEXT NOT NULL REFERENCES users(user_id) ON DELETE CASCADE, token_hash TEXT NOT NULL UNIQUE, auth_version INTEGER NOT NULL CHECK (auth_version >= 0), created_at REAL NOT NULL, expires_at REAL NOT NULL CHECK (expires_at > created_at))",
                    "CREATE INDEX sessions_user_id ON sessions(user_id)",
                    "CREATE TABLE profile_grants (user_id TEXT NOT NULL REFERENCES users(user_id) ON DELETE CASCADE, profile_id TEXT NOT NULL, PRIMARY KEY (user_id, profile_id))",
                    "CREATE INDEX profile_grants_profile_id ON profile_grants(profile_id)",
                    "CREATE TABLE settings (setting_key TEXT PRIMARY KEY, setting_value TEXT NOT NULL)",
                    "INSERT INTO settings (setting_key, setting_value) VALUES ('max_concurrent_profiles', '10')",
                    "CREATE TABLE catalog_operations (operation_id TEXT PRIMARY KEY, kind TEXT NOT NULL CHECK (kind IN ('create', 'import', 'rename', 'delete', 'identity_migration')), profile_id TEXT NOT NULL, source_name TEXT, destination_name TEXT, status TEXT NOT NULL CHECK (status IN ('pending', 'complete', 'failed')), created_at REAL NOT NULL, updated_at REAL NOT NULL)",
                    "CREATE INDEX catalog_operations_status ON catalog_operations(status)",
                ):
                    connection.execute(statement)
                connection.execute("PRAGMA user_version = 1")
                version = 1
            if version < 2:
                connection.execute(
                    "ALTER TABLE catalog_operations ADD COLUMN actor_user_id TEXT REFERENCES users(user_id) ON DELETE SET NULL"
                )
                connection.execute(
                    "ALTER TABLE catalog_operations ADD COLUMN target_profile_id TEXT"
                )
                connection.execute(
                    "CREATE TABLE transfer_handles (handle_id TEXT PRIMARY KEY, user_id TEXT NOT NULL REFERENCES users(user_id) ON DELETE CASCADE, profile_id TEXT NOT NULL, server_path TEXT NOT NULL, expires_at REAL NOT NULL, status TEXT NOT NULL CHECK (status IN ('active', 'revoked', 'consumed')))"
                )
                connection.execute(
                    "CREATE INDEX transfer_handles_owner ON transfer_handles(user_id, profile_id, status)"
                )
                connection.execute("PRAGMA user_version = 2")
                version = 2
            if version < 3:
                connection.execute(
                    "CREATE TABLE browser_runs (run_id TEXT PRIMARY KEY, profile_id TEXT NOT NULL, host_id TEXT NOT NULL, status TEXT NOT NULL CHECK (status IN ('reserved', 'starting', 'running', 'stopping', 'cancelled', 'closed')), pid INTEGER, start_ticks INTEGER, created_at REAL NOT NULL, CHECK ((pid IS NULL AND start_ticks IS NULL) OR (pid > 0 AND start_ticks >= 0)))"
                )
                connection.execute(
                    "CREATE UNIQUE INDEX browser_runs_one_active_profile ON browser_runs(profile_id) WHERE status IN ('reserved', 'starting', 'running', 'stopping')"
                )
                connection.execute("CREATE INDEX browser_runs_status ON browser_runs(status)")
                connection.execute(
                    "CREATE TABLE capacity_recovery (singleton INTEGER PRIMARY KEY CHECK (singleton = 1), blocked INTEGER NOT NULL CHECK (blocked IN (0, 1)))"
                )
                connection.execute(
                    "INSERT INTO capacity_recovery (singleton, blocked) VALUES (1, 0)"
                )
                connection.execute("PRAGMA user_version = 3")
                version = 3
            if version < 4:
                connection.execute(
                    "CREATE TABLE manual_leases (session_id TEXT PRIMARY KEY, owner_user_id TEXT NOT NULL, personal_session_id TEXT NOT NULL, profile_id TEXT NOT NULL, browser_run_id TEXT NOT NULL, host_id TEXT NOT NULL, state TEXT NOT NULL CHECK (state IN ('provisioning', 'active', 'closing', 'recovering', 'closed')), created_at REAL NOT NULL, updated_at REAL NOT NULL, expires_at REAL NOT NULL, cleanup_deadline REAL NOT NULL, helper_pid INTEGER, helper_start_ticks INTEGER, CHECK (expires_at > created_at), CHECK (cleanup_deadline > created_at), CHECK ((helper_pid IS NULL AND helper_start_ticks IS NULL) OR (helper_pid > 0 AND helper_start_ticks >= 0)))"
                )
                connection.execute(
                    "CREATE UNIQUE INDEX manual_leases_one_open ON manual_leases((1)) WHERE state IN ('provisioning', 'active', 'closing', 'recovering')"
                )
                connection.execute("CREATE INDEX manual_leases_expiry ON manual_leases(expires_at)")
                connection.execute("PRAGMA user_version = 4")
                version = 4
            if version < 5:
                connection.execute(
                    "CREATE TABLE runtime_descriptors (run_id TEXT PRIMARY KEY, profile_id TEXT NOT NULL, host_id TEXT NOT NULL, supervisor_pid INTEGER NOT NULL, supervisor_start_ticks INTEGER NOT NULL, browser_pid INTEGER, browser_start_ticks INTEGER, boundary_pid INTEGER, boundary_start_ticks INTEGER, display TEXT, namespace TEXT, tmp_path TEXT, xauthority_path TEXT, control_port INTEGER, control_token TEXT, updated_at REAL NOT NULL, CHECK (supervisor_pid > 0 AND supervisor_start_ticks >= 0), CHECK ((browser_pid IS NULL AND browser_start_ticks IS NULL) OR (browser_pid > 0 AND browser_start_ticks >= 0)), CHECK ((boundary_pid IS NULL AND boundary_start_ticks IS NULL) OR (boundary_pid > 0 AND boundary_start_ticks >= 0)), CHECK ((control_port IS NULL AND control_token IS NULL) OR (control_port BETWEEN 1 AND 65535 AND control_token IS NOT NULL)))"
                )
                connection.execute(
                    "CREATE INDEX runtime_descriptors_profile ON runtime_descriptors(profile_id)"
                )
                connection.execute("PRAGMA user_version = 5")
                version = 5
            if version < 6:
                connection.execute(
                    "CREATE TABLE browser_runs_v6 (run_id TEXT PRIMARY KEY, profile_id TEXT NOT NULL, host_id TEXT NOT NULL, status TEXT NOT NULL CHECK (status IN ('reserved', 'transferring', 'starting', 'running', 'stopping', 'syncing', 'uncertain', 'cancelled', 'closed')), pid INTEGER, start_ticks INTEGER, created_at REAL NOT NULL, CHECK ((pid IS NULL AND start_ticks IS NULL) OR (pid > 0 AND start_ticks >= 0)))"
                )
                connection.execute(
                    "INSERT INTO browser_runs_v6 (run_id, profile_id, host_id, status, pid, start_ticks, created_at) "
                    "SELECT run_id, profile_id, host_id, status, pid, start_ticks, created_at FROM browser_runs"
                )
                connection.execute("DROP TABLE browser_runs")
                connection.execute("ALTER TABLE browser_runs_v6 RENAME TO browser_runs")
                connection.execute(
                    "CREATE UNIQUE INDEX browser_runs_one_active_profile ON browser_runs(profile_id) "
                    "WHERE status IN ('reserved', 'transferring', 'starting', 'running', 'stopping', 'syncing', 'uncertain')"
                )
                connection.execute("CREATE INDEX browser_runs_status ON browser_runs(status)")
                connection.execute(
                    "CREATE TABLE browser_run_placements (run_id TEXT PRIMARY KEY REFERENCES browser_runs(run_id) ON DELETE CASCADE, worker_id TEXT, worker_boot_id TEXT, connection_generation INTEGER, reserved_memory_bytes INTEGER NOT NULL DEFAULT 0 CHECK (reserved_memory_bytes >= 0), base_revision INTEGER CHECK (base_revision IS NULL OR base_revision >= 0), storage_outcome TEXT CHECK (storage_outcome IN ('saved', 'unsaved', 'not_started')), CHECK ((worker_id IS NULL AND worker_boot_id IS NULL AND connection_generation IS NULL) OR (worker_id IS NOT NULL AND worker_boot_id IS NOT NULL AND connection_generation > 0)))"
                )
                connection.execute("CREATE INDEX browser_runs_profile ON browser_runs(profile_id)")
                connection.execute(
                    "CREATE INDEX browser_run_placements_worker ON browser_run_placements(worker_id, worker_boot_id)"
                )
                connection.execute(
                    "CREATE TABLE workers (worker_id TEXT PRIMARY KEY, credential_hash TEXT NOT NULL, revoked INTEGER NOT NULL DEFAULT 0 CHECK (revoked IN (0, 1)), draining INTEGER NOT NULL DEFAULT 0 CHECK (draining IN (0, 1)), connected INTEGER NOT NULL DEFAULT 0 CHECK (connected IN (0, 1)), boot_id TEXT, connection_generation INTEGER NOT NULL DEFAULT 0 CHECK (connection_generation >= 0), manifest_digest TEXT NOT NULL, preflight_ok INTEGER NOT NULL DEFAULT 0 CHECK (preflight_ok IN (0, 1)), metrics_json TEXT, active_run_ids_json TEXT NOT NULL DEFAULT '[]', last_seen REAL)"
                )
                connection.execute("PRAGMA user_version = 6")
                version = 6
            if version < 9:
                # AICODE-NOTE: Files and automation independently shipped schemas 7/8.
                # Inspect their distinguishing columns before adding the missing family;
                # one transaction upgrades either history without discarding ownership.
                run_columns = {
                    row[1] for row in connection.execute("PRAGMA table_info(browser_runs)")
                }
                tables = {
                    row[0]
                    for row in connection.execute(
                        "SELECT name FROM sqlite_master WHERE type='table'"
                    )
                }
                if "automation_session_id" not in run_columns:
                    connection.execute(
                        "ALTER TABLE browser_runs ADD COLUMN automation_session_id TEXT"
                    )
                    connection.execute(
                        "CREATE TABLE profile_file_transfers (operation_id TEXT PRIMARY KEY, "
                        "profile_id TEXT NOT NULL, run_id TEXT NOT NULL, run_scope TEXT NOT NULL, "
                        "kind TEXT NOT NULL CHECK (kind IN ('action', 'upload', 'download')), "
                        "reserved_bytes INTEGER NOT NULL CHECK (reserved_bytes >= 0), "
                        "owner_pid INTEGER NOT NULL, owner_start_ticks INTEGER NOT NULL, "
                        "stage_name TEXT)"
                    )
                    connection.execute(
                        "CREATE INDEX profile_file_transfers_run ON profile_file_transfers(run_id)"
                    )
                    connection.execute(
                        "CREATE TABLE profile_file_run_barriers (run_id TEXT PRIMARY KEY, "
                        "profile_id TEXT NOT NULL)"
                    )
                transfer_columns = {
                    row[1]
                    for row in connection.execute("PRAGMA table_info(profile_file_transfers)")
                }
                if "owner_host_id" not in transfer_columns:
                    connection.execute(
                        "ALTER TABLE profile_file_transfers ADD COLUMN owner_host_id TEXT"
                    )
                if "automation_mode" not in run_columns:
                    connection.execute(
                        "ALTER TABLE browser_runs ADD COLUMN automation_mode INTEGER NOT NULL "
                        "DEFAULT 0 CHECK (automation_mode IN (0, 1))"
                    )
                    connection.execute(
                        "ALTER TABLE runtime_descriptors ADD COLUMN automation_endpoint TEXT"
                    )
                    connection.execute(
                        "ALTER TABLE runtime_descriptors ADD COLUMN automation_runtime TEXT"
                    )
                    connection.execute(
                        "CREATE TABLE automation_sessions ("
                        "session_id TEXT PRIMARY KEY, service_id TEXT NOT NULL, request_id TEXT NOT NULL, "
                        "client_tag TEXT NOT NULL, profile_id TEXT NOT NULL, "
                        "run_id TEXT NOT NULL UNIQUE REFERENCES browser_runs(run_id), host_id TEXT NOT NULL, "
                        "state TEXT NOT NULL CHECK (state IN "
                        "('starting', 'ready', 'attached', 'stopping', 'recovering', 'closed', 'failed')), "
                        "worker_id TEXT, worker_boot_id TEXT, connection_generation INTEGER, "
                        "identity_os TEXT CHECK (identity_os IN ('linux', 'windows', 'macos')), "
                        "runtime_json TEXT, created_at REAL NOT NULL, updated_at REAL NOT NULL, "
                        "expires_at REAL, attached_at REAL, terminal_at REAL, "
                        "UNIQUE (service_id, request_id), "
                        "CHECK ((worker_id IS NULL AND worker_boot_id IS NULL AND connection_generation IS NULL) "
                        "OR (worker_id IS NOT NULL AND worker_boot_id IS NOT NULL AND connection_generation > 0)), "
                        "CHECK ((state IN ('closed', 'failed') AND terminal_at IS NOT NULL AND expires_at IS NULL) "
                        "OR (state NOT IN ('closed', 'failed') AND terminal_at IS NULL)))"
                    )
                    connection.execute(
                        "CREATE UNIQUE INDEX automation_one_owner ON automation_sessions(profile_id) "
                        "WHERE state IN ('starting', 'ready', 'attached', 'stopping', 'recovering')"
                    )
                    connection.execute(
                        "CREATE TABLE automation_relay_grants ("
                        "token_hash TEXT PRIMARY KEY CHECK (length(token_hash) = 64), "
                        "session_id TEXT NOT NULL REFERENCES automation_sessions(session_id) ON DELETE CASCADE, "
                        "profile_id TEXT NOT NULL, run_id TEXT NOT NULL, worker_id TEXT NOT NULL, "
                        "worker_boot_id TEXT NOT NULL, connection_generation INTEGER NOT NULL CHECK (connection_generation > 0), "
                        "created_at REAL NOT NULL, expires_at REAL NOT NULL, consumed_at REAL, "
                        "CHECK (expires_at > created_at))"
                    )
                    connection.execute(
                        "CREATE INDEX automation_grants_session ON automation_relay_grants(session_id)"
                    )
                if "browser_run_launch_authority" not in tables:
                    connection.execute(
                        "CREATE TABLE browser_run_launch_authority ("
                        "run_id TEXT PRIMARY KEY REFERENCES browser_runs(run_id) ON DELETE CASCADE, "
                        "user_id TEXT NOT NULL, session_id TEXT NOT NULL, "
                        "auth_version INTEGER NOT NULL CHECK (auth_version >= 0), "
                        "requires_assignment INTEGER NOT NULL CHECK (requires_assignment IN (0, 1)))"
                    )
                    connection.execute(
                        "CREATE INDEX browser_launch_authority_user ON browser_run_launch_authority(user_id)"
                    )
                    connection.execute(
                        "CREATE INDEX browser_launch_authority_session ON browser_run_launch_authority(session_id)"
                    )
                    connection.execute(
                        "CREATE TABLE local_browser_clean_exits ("
                        "run_id TEXT PRIMARY KEY REFERENCES browser_runs(run_id) ON DELETE CASCADE, "
                        "profile_id TEXT NOT NULL, host_id TEXT NOT NULL, "
                        "supervisor_pid INTEGER NOT NULL CHECK (supervisor_pid > 0), "
                        "supervisor_start_ticks INTEGER NOT NULL CHECK (supervisor_start_ticks >= 0), "
                        "boundary_pid INTEGER NOT NULL CHECK (boundary_pid > 0), "
                        "boundary_start_ticks INTEGER NOT NULL CHECK (boundary_start_ticks >= 0), "
                        "namespace TEXT NOT NULL, profile_name TEXT NOT NULL, "
                        "engine TEXT NOT NULL CHECK (engine IN ('camoufox', 'chrome')), "
                        "source_stamp TEXT NOT NULL CHECK (length(source_stamp) = 64), "
                        "attested_at REAL NOT NULL)"
                    )
                    connection.execute(
                        "CREATE INDEX automation_terminal_expiry ON automation_sessions(terminal_at) "
                        "WHERE state IN ('closed', 'failed')"
                    )
                    # Old pending launches have no reconstructible personal authority.
                    # Claimed and remote runs retain their existing recovery owner.
                    connection.execute(
                        "UPDATE browser_runs SET status = 'cancelled' WHERE status = 'reserved' "
                        "AND pid IS NULL AND host_id NOT GLOB 'worker:?*:?*' "
                        "AND NOT EXISTS (SELECT 1 FROM browser_run_placements p "
                        "WHERE p.run_id = browser_runs.run_id AND p.worker_id IS NOT NULL)"
                    )
                connection.execute(
                    "UPDATE browser_runs SET automation_session_id = ("
                    "SELECT s.session_id FROM automation_sessions s WHERE s.run_id = browser_runs.run_id "
                    "AND s.profile_id = browser_runs.profile_id AND s.host_id = browser_runs.host_id) "
                    "WHERE automation_mode = 1 AND automation_session_id IS NULL"
                )
                connection.execute("PRAGMA user_version = 9")
            connection.commit()
        except BaseException:
            if connection.in_transaction:
                connection.rollback()
            raise
        finally:
            connection.close()

    @contextmanager
    def transaction(self) -> Iterator[sqlite3.Connection]:
        """Run a short write transaction; callers must not perform I/O inside."""
        connection = self._connect()
        try:
            connection.execute("BEGIN IMMEDIATE")
            yield connection
            connection.commit()
        except BaseException:
            if connection.in_transaction:
                connection.rollback()
            raise
        finally:
            connection.close()

    @contextmanager
    def read(self) -> Iterator[sqlite3.Connection]:
        connection = self._connect()
        try:
            yield connection
        finally:
            connection.close()

    @contextmanager
    def read_snapshot(self) -> Iterator[sqlite3.Connection]:
        """Read related authority rows together without acquiring the writer lock."""
        with self.read() as connection:
            connection.execute("BEGIN")
            try:
                yield connection
            finally:
                connection.rollback()
