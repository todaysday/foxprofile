"""Durable browser-run reservations and process-identity reconciliation."""

import sqlite3
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from enum import Enum
from fnmatch import fnmatchcase
from time import time
from uuid import uuid4

from ..dto import BrowserRunRefDTO, CapacitySettings, PrincipalKind, ProcessIdentity, Role
from ..errors import DomainError, ErrorCode
from ..policy import require_capacity
from .database import ExtensionDatabase


class RunStatus(str, Enum):
    RESERVED = "reserved"
    TRANSFERRING = "transferring"
    STARTING = "starting"
    RUNNING = "running"
    STOPPING = "stopping"
    SYNCING = "syncing"
    UNCERTAIN = "uncertain"
    CANCELLED = "cancelled"
    CLOSED = "closed"


class ProcessLiveness(str, Enum):
    LIVE = "live"
    DEAD = "dead"
    UNKNOWN = "unknown"


_ACTIVE_SQL = (
    "'reserved', 'transferring', 'starting', 'running', 'stopping', 'syncing', 'uncertain'"
)
_REMOTE_HOST_GLOB = "worker:?*:?*"
_VALID_LAUNCH_AUTHORITY = (
    "SELECT 1 FROM sessions s JOIN users u ON u.user_id=s.user_id "
    "WHERE s.session_id=a.session_id AND s.user_id=a.user_id "
    "AND s.auth_version=a.auth_version AND u.auth_version=a.auth_version "
    "AND u.active=1 AND s.expires_at>? AND ((a.requires_assignment=0 AND u.role='admin') "
    "OR (a.requires_assignment=1 AND u.role='user' AND EXISTS "
    "(SELECT 1 FROM profile_grants g WHERE g.user_id=a.user_id AND g.profile_id=r.profile_id)))"
)
_REMOTE_TRANSITIONS = {
    RunStatus.RESERVED: {RunStatus.TRANSFERRING, RunStatus.UNCERTAIN},
    RunStatus.TRANSFERRING: {RunStatus.STARTING, RunStatus.UNCERTAIN},
    RunStatus.STARTING: {RunStatus.RUNNING, RunStatus.STOPPING, RunStatus.UNCERTAIN},
    RunStatus.RUNNING: {RunStatus.STOPPING, RunStatus.UNCERTAIN},
    RunStatus.STOPPING: {RunStatus.SYNCING, RunStatus.UNCERTAIN},
    RunStatus.SYNCING: {RunStatus.UNCERTAIN},
    RunStatus.UNCERTAIN: {RunStatus.STOPPING, RunStatus.SYNCING},
}


@dataclass(frozen=True, slots=True)
class RunRecord:
    ref: BrowserRunRefDTO
    host_id: str
    status: RunStatus
    process: ProcessIdentity | None = field(default=None, repr=False)
    created_at: float = 0
    worker_id: str | None = None
    worker_boot_id: str | None = None
    connection_generation: int | None = None
    reserved_memory_bytes: int = 0
    base_revision: int | None = None
    automation_mode: bool = False


@dataclass(frozen=True, slots=True)
class RecoveryReport:
    cancelled_unclaimed: int
    confirmed_live: int
    released_dead: int
    uncertain: int


@dataclass(frozen=True, slots=True)
class AdmissionResult:
    """Existing runs plus runs created by this admission request only."""

    runs: tuple[RunRecord, ...]
    newly_reserved: tuple[BrowserRunRefDTO, ...]


def bind_personal_launch(connection, run: RunRecord, principal) -> None:
    """Bind a newly admitted local run to its still-current personal authority."""
    if principal.kind is not PrincipalKind.PERSONAL or run.worker_id is not None:
        return
    session = connection.execute(
        "SELECT s.auth_version FROM sessions s JOIN users u ON u.user_id=s.user_id "
        "WHERE s.session_id=? AND s.user_id=? AND s.expires_at>? AND u.active=1 "
        "AND s.auth_version=u.auth_version AND u.role=?",
        (principal.session_id, principal.subject_id, time(), principal.role.value),
    ).fetchone()
    if session is None:
        raise DomainError(ErrorCode.AUTH_REQUIRED)
    requires_assignment = principal.role is Role.USER
    if (
        requires_assignment
        and connection.execute(
            "SELECT 1 FROM profile_grants WHERE user_id=? AND profile_id=?",
            (principal.subject_id, run.ref.profile_id),
        ).fetchone()
        is None
    ):
        raise DomainError(ErrorCode.FORBIDDEN_OR_NOT_FOUND)
    connection.execute(
        "INSERT INTO browser_run_launch_authority "
        "(run_id,user_id,session_id,auth_version,requires_assignment) VALUES (?,?,?,?,?)",
        (
            run.ref.run_id,
            principal.subject_id,
            principal.session_id,
            session["auth_version"],
            int(requires_assignment),
        ),
    )


def cancel_invalid_personal_launches(
    connection, *, user_id=None, session_id=None, profile_id=None, run_id=None
) -> None:
    """Serialize revocation with the child claim in the caller's transaction."""
    filters, values = [], []
    for column, value in (
        ("a.user_id", user_id),
        ("a.session_id", session_id),
        ("r.profile_id", profile_id),
        ("r.run_id", run_id),
    ):
        if value is not None:
            filters.append(f" AND {column}=?")
            values.append(value)
    connection.execute(
        "UPDATE browser_runs SET status='cancelled' WHERE run_id IN "
        "(SELECT r.run_id FROM browser_runs r JOIN browser_run_launch_authority a "
        "ON a.run_id=r.run_id WHERE r.status='reserved' AND r.pid IS NULL "
        f"AND r.host_id NOT GLOB '{_REMOTE_HOST_GLOB}' "
        "AND NOT EXISTS (SELECT 1 FROM browser_run_placements p "
        "WHERE p.run_id=r.run_id AND p.worker_id IS NOT NULL)"
        + "".join(filters)
        + " AND NOT EXISTS ("
        + _VALID_LAUNCH_AUTHORITY
        + "))",
        (*values, time()),
    )


class CapacityLedger:
    def __init__(self, database: ExtensionDatabase):
        self.database = database

    def reserve(
        self,
        profile_ids: Iterable[str],
        host_id: str,
        *,
        automation: bool = False,
        on_reserved: Callable[[sqlite3.Connection, RunRecord], object] | None = None,
    ) -> AdmissionResult:
        ids = tuple(dict.fromkeys(profile_ids))
        if not ids or any(not isinstance(item, str) or not item.strip() for item in ids):
            raise ValueError("profile IDs must be non-empty strings")
        if not isinstance(host_id, str) or not host_id.strip():
            raise ValueError("host ID must be a non-empty string")
        if _is_remote_host(host_id):
            raise DomainError(ErrorCode.WORKER_UNAVAILABLE)
        self._validate_automation_reservation(automation, on_reserved, len(ids))
        now = time()
        with self.database.transaction() as connection:
            blocked = connection.execute(
                "SELECT blocked FROM capacity_recovery WHERE singleton = 1"
            ).fetchone()[0]
            if blocked:
                raise DomainError(ErrorCode.RUNTIME_RECOVERING)
            existing: dict[str, sqlite3.Row] = {}
            for profile_id in ids:
                self.require_available(profile_id, connection=connection)
                if automation:
                    self._require_no_profile_use(connection, profile_id)
                row = connection.execute(
                    self._run_select()
                    + " WHERE browser_runs.profile_id = ? AND browser_runs.status IN ("
                    + _ACTIVE_SQL
                    + ")",
                    (profile_id,),
                ).fetchone()
                if row is not None:
                    record = self._record(row)
                    if automation or record.automation_mode:
                        raise DomainError(ErrorCode.PROFILE_BUSY)
                    if (
                        record.worker_id is not None or _is_remote_host(record.host_id)
                    ) and record.host_id != host_id:
                        raise DomainError(ErrorCode.PROFILE_BUSY)
                    existing[profile_id] = row
            new_ids = [profile_id for profile_id in ids if profile_id not in existing]
            occupied = connection.execute(
                f"SELECT COUNT(*) FROM browser_runs WHERE status IN ({_ACTIVE_SQL})"
            ).fetchone()[0]
            setting = connection.execute(
                "SELECT setting_value FROM settings WHERE setting_key = 'max_concurrent_profiles'"
            ).fetchone()
            capacity = CapacitySettings(int(setting[0]) if setting is not None else 10)
            require_capacity(capacity, occupied, len(new_ids))
            newly_reserved: list[BrowserRunRefDTO] = []
            for profile_id in new_ids:
                run_id = uuid4().hex
                connection.execute(
                    "INSERT INTO browser_runs "
                    "(run_id, profile_id, host_id, status, created_at, automation_mode) "
                    "VALUES (?, ?, ?, 'reserved', ?, ?)",
                    (run_id, profile_id, host_id, now, int(automation)),
                )
                record = connection.execute(
                    self._run_select() + " WHERE browser_runs.run_id = ?", (run_id,)
                ).fetchone()
                existing[profile_id] = record
                newly_reserved.append(BrowserRunRefDTO(profile_id, run_id))
                if on_reserved is not None:
                    on_reserved(connection, self._record(record))
            return AdmissionResult(
                tuple(self._record(existing[profile_id]) for profile_id in ids),
                tuple(newly_reserved),
            )

    def require_available(self, profile_id: str, *, connection=None) -> None:
        """Use the same durable lease check for all external profile effects."""
        from .automation import AutomationSessionDAO

        AutomationSessionDAO(self.database).require_available(profile_id, connection=connection)

    def require_run_owner(self, run: RunRecord) -> None:
        """Allow internal cleanup only for its still-current complete owner tuple."""
        from .automation import AutomationSessionDAO

        AutomationSessionDAO(self.database).require_run_owner(run)

    def revoke_automation(self, ref: BrowserRunRefDTO) -> None:
        from .automation import AutomationSessionDAO

        AutomationSessionDAO(self.database).revoke_run(ref)

    @staticmethod
    def _validate_automation_reservation(automation, on_reserved, count) -> None:
        if (
            type(automation) is not bool
            or (on_reserved is not None and not callable(on_reserved))
            or (automation and (count != 1 or on_reserved is None))
        ):
            raise DomainError(ErrorCode.VALIDATION_ERROR)

    @staticmethod
    def _require_no_profile_use(connection, profile_id) -> None:
        if (
            connection.execute(
                "SELECT 1 FROM manual_leases WHERE profile_id = ? AND state != 'closed'",
                (profile_id,),
            ).fetchone()
            or connection.execute(
                "SELECT 1 FROM catalog_operations WHERE profile_id = ? AND status = 'pending'",
                (profile_id,),
            ).fetchone()
        ):
            raise DomainError(ErrorCode.PROFILE_BUSY)

    def get(self, ref: BrowserRunRefDTO) -> RunRecord | None:
        with self.database.read() as connection:
            row = connection.execute(
                self._run_select()
                + " WHERE browser_runs.run_id = ? AND browser_runs.profile_id = ?",
                (ref.run_id, ref.profile_id),
            ).fetchone()
        return self._record(row) if row is not None else None

    def active_runs(self) -> tuple[RunRecord, ...]:
        with self.database.read() as connection:
            rows = connection.execute(
                self._run_select()
                + f" WHERE browser_runs.status IN ({_ACTIVE_SQL}) ORDER BY browser_runs.profile_id"
            )
            return tuple(self._record(row) for row in rows)

    def lifecycle_snapshot(self) -> dict[str, tuple[str, str]]:
        """Read active state or latest unsaved outcome in one SQLite snapshot."""
        with self.database.read() as connection:
            rows = connection.execute(
                "SELECT browser_runs.profile_id, browser_runs.status, capacity_recovery.blocked, "
                "browser_runs.host_id, browser_run_placements.worker_id "
                "FROM browser_runs CROSS JOIN capacity_recovery "
                "LEFT JOIN browser_run_placements ON browser_run_placements.run_id = browser_runs.run_id "
                f"WHERE capacity_recovery.singleton = 1 AND (browser_runs.status IN ({_ACTIVE_SQL}) "
                "OR (browser_runs.status = 'closed' AND browser_run_placements.storage_outcome = 'unsaved' "
                "AND NOT EXISTS (SELECT 1 FROM browser_runs later LEFT JOIN browser_run_placements p "
                "ON p.run_id = later.run_id WHERE later.profile_id = browser_runs.profile_id "
                "AND later.rowid > browser_runs.rowid "
                f"AND (later.status IN ({_ACTIVE_SQL}) OR (later.status = 'closed' "
                "AND p.storage_outcome IN ('saved', 'unsaved'))))))"
            )
            states = {}
            for row in rows:
                state = row["status"]
                if state == "closed":
                    state = "unsaved"
                elif row["blocked"]:
                    state = "recovering"
                location = "local"
                if row["worker_id"] is not None or _is_remote_host(row["host_id"]):
                    location = "remote"
                states[row["profile_id"]] = (state, location)
            return states

    def lifecycle_states(self) -> dict[str, str]:
        """Read lifecycle states and terminal save warnings in one snapshot."""
        return {
            profile_id: state
            for profile_id, (state, _location) in self.lifecycle_snapshot().items()
        }

    def claim(
        self, ref: BrowserRunRefDTO, host_id: str, process: ProcessIdentity, *, connection=None
    ) -> bool:
        if connection is None:
            with self.database.transaction() as connection:
                return self.claim(ref, host_id, process, connection=connection)
        if isinstance(self.database, ExtensionDatabase):
            cancel_invalid_personal_launches(connection, run_id=ref.run_id)
        cursor = connection.execute(
            "UPDATE browser_runs SET status = 'starting', pid = ?, start_ticks = ? "
            "WHERE run_id = ? AND profile_id = ? AND host_id = ? AND status = 'reserved' "
            "AND pid IS NULL AND NOT EXISTS (SELECT 1 FROM browser_run_placements "
            "WHERE browser_run_placements.run_id = browser_runs.run_id "
            "AND browser_run_placements.worker_id IS NOT NULL) "
            f"AND host_id NOT GLOB '{_REMOTE_HOST_GLOB}' "
            "AND EXISTS (SELECT 1 FROM capacity_recovery WHERE singleton = 1 AND blocked = 0)",
            (process.pid, process.start_ticks, ref.run_id, ref.profile_id, host_id),
        )
        return cursor.rowcount == 1

    def mark_running(self, ref: BrowserRunRefDTO, *, track_local_data: bool = False) -> bool:
        with self.database.transaction() as connection:
            cursor = connection.execute(
                "UPDATE browser_runs SET status = 'running' WHERE run_id = ? AND profile_id = ? "
                "AND status = 'starting' AND NOT EXISTS (SELECT 1 FROM browser_run_placements "
                "WHERE browser_run_placements.run_id = browser_runs.run_id "
                f"AND browser_run_placements.worker_id IS NOT NULL) AND host_id NOT GLOB '{_REMOTE_HOST_GLOB}'",
                (ref.run_id, ref.profile_id),
            )
            if cursor.rowcount and track_local_data:
                # A supervisor crash after readiness has no clean save proof.
                connection.execute(
                    "INSERT INTO browser_run_placements (run_id, storage_outcome) VALUES (?, 'unsaved') "
                    "ON CONFLICT(run_id) DO UPDATE SET storage_outcome = 'unsaved'",
                    (ref.run_id,),
                )
            return cursor.rowcount == 1

    def mark_stopping(self, ref: BrowserRunRefDTO) -> bool:
        with self.database.transaction() as connection:
            cursor = connection.execute(
                "UPDATE browser_runs SET status = 'stopping' WHERE run_id = ? AND profile_id = ? "
                "AND status IN ('starting', 'running') AND NOT EXISTS "
                "(SELECT 1 FROM browser_run_placements WHERE browser_run_placements.run_id = browser_runs.run_id "
                f"AND browser_run_placements.worker_id IS NOT NULL) AND host_id NOT GLOB '{_REMOTE_HOST_GLOB}'",
                (ref.run_id, ref.profile_id),
            )
            return cursor.rowcount == 1

    def cancel_unclaimed(self, ref: BrowserRunRefDTO) -> bool:
        """CAS cancellation frees only a never-claimed local reservation."""
        with self.database.transaction() as connection:
            cursor = connection.execute(
                "UPDATE browser_runs SET status = 'cancelled' WHERE run_id = ? AND profile_id = ? "
                "AND status = 'reserved' AND pid IS NULL AND NOT EXISTS "
                "(SELECT 1 FROM browser_run_placements WHERE browser_run_placements.run_id = browser_runs.run_id "
                f"AND browser_run_placements.worker_id IS NOT NULL) AND host_id NOT GLOB '{_REMOTE_HOST_GLOB}'",
                (ref.run_id, ref.profile_id),
            )
            return cursor.rowcount == 1

    def release_after_exit(
        self,
        ref: BrowserRunRefDTO,
        process: ProcessIdentity,
        probe: Callable[[str, ProcessIdentity], ProcessLiveness | str],
    ) -> bool:
        """Release only a local run after its exact process identity is confirmed dead."""
        current = self.get(ref)
        if (
            current is None
            or current.worker_id is not None
            or _is_remote_host(current.host_id)
            or current.process != process
        ):
            return False
        try:
            if ProcessLiveness(probe(current.host_id, process)) is not ProcessLiveness.DEAD:
                return False
        except Exception:
            return False
        with self.database.transaction() as connection:
            if self._local_automation_save_pending(connection, ref.run_id):
                connection.execute(
                    "UPDATE browser_runs SET status = 'stopping' WHERE run_id = ? AND profile_id = ? "
                    "AND pid = ? AND start_ticks = ? AND status IN ('starting', 'running')",
                    (ref.run_id, ref.profile_id, process.pid, process.start_ticks),
                )
                return False
            cursor = connection.execute(
                "UPDATE browser_runs SET status = 'closed' WHERE run_id = ? AND profile_id = ? "
                "AND host_id = ? AND pid = ? AND start_ticks = ? "
                "AND status IN ('starting', 'running', 'stopping') AND NOT EXISTS "
                "(SELECT 1 FROM profile_file_transfers f WHERE f.run_id = browser_runs.run_id) "
                "AND NOT EXISTS "
                "(SELECT 1 FROM browser_run_placements WHERE browser_run_placements.run_id = browser_runs.run_id "
                f"AND browser_run_placements.worker_id IS NOT NULL) AND host_id NOT GLOB '{_REMOTE_HOST_GLOB}'",
                (ref.run_id, ref.profile_id, current.host_id, process.pid, process.start_ticks),
            )
            return cursor.rowcount == 1

    def _local_automation_save_pending(self, connection, run_id: str) -> bool:
        # Worker execution records release after process proof; the Master
        # remote ledger retains capacity through their subsequent save.
        if not isinstance(self.database, ExtensionDatabase):
            return False
        row = connection.execute(
            "SELECT r.automation_mode, p.storage_outcome FROM browser_runs r "
            "LEFT JOIN browser_run_placements p ON p.run_id = r.run_id WHERE r.run_id = ?",
            (run_id,),
        ).fetchone()
        return (
            row is not None
            and bool(row["automation_mode"])
            and row["storage_outcome"]
            not in {
                "saved",
                "not_started",
            }
        )

    def transition_remote(
        self,
        ref: BrowserRunRefDTO,
        worker_id: str,
        worker_boot_id: str,
        connection_generation: int,
        expected_status: RunStatus | str,
        next_status: RunStatus | str,
    ) -> bool:
        """CAS an exact assigned remote run without releasing its reservation."""
        if not _valid_remote_identity(worker_id, worker_boot_id, connection_generation):
            return False
        expected, target = RunStatus(expected_status), RunStatus(next_status)
        if target not in _REMOTE_TRANSITIONS.get(expected, set()):
            return False
        with self.database.transaction() as connection:
            cursor = connection.execute(
                "UPDATE browser_runs SET status = ? WHERE run_id = ? AND profile_id = ? "
                "AND status = ? AND EXISTS (SELECT 1 FROM browser_run_placements p "
                "WHERE p.run_id = browser_runs.run_id AND p.worker_id = ? "
                "AND p.worker_boot_id = ? AND p.connection_generation = ?)",
                (
                    target.value,
                    ref.run_id,
                    ref.profile_id,
                    expected.value,
                    worker_id,
                    worker_boot_id,
                    connection_generation,
                ),
            )
            return cursor.rowcount == 1

    def mark_remote_uncertain(
        self,
        ref: BrowserRunRefDTO,
        worker_id: str,
        worker_boot_id: str,
        connection_generation: int,
        expected_status: RunStatus | str | None = None,
    ) -> bool:
        """Keep exact remote ownership and capacity reserved after lost certainty."""
        if not _valid_remote_identity(worker_id, worker_boot_id, connection_generation):
            return False
        expected_clause = ""
        parameters: list[object] = [ref.run_id, ref.profile_id]
        if expected_status is not None:
            expected_clause = " AND browser_runs.status = ?"
            parameters.append(RunStatus(expected_status).value)
        parameters.extend((worker_id, worker_boot_id, connection_generation))
        with self.database.transaction() as connection:
            cursor = connection.execute(
                "UPDATE browser_runs SET status = 'uncertain' WHERE run_id = ? AND profile_id = ? "
                f"AND status IN ({_ACTIVE_SQL}){expected_clause} AND EXISTS "
                "(SELECT 1 FROM browser_run_placements p WHERE p.run_id = browser_runs.run_id "
                "AND p.worker_id = ? AND p.worker_boot_id = ? AND p.connection_generation = ?)",
                tuple(parameters),
            )
            return cursor.rowcount == 1

    def complete_remote(
        self,
        ref: BrowserRunRefDTO,
        worker_id: str,
        worker_boot_id: str,
        connection_generation: int,
        *,
        process_stopped: bool,
        sync_verified: bool = False,
        quarantined: bool = False,
        no_process_created: bool = False,
        commit_receipt_id: str | None = None,
    ) -> bool:
        """Close an exact remote run only after stop and a safe storage outcome."""
        if not _valid_remote_identity(worker_id, worker_boot_id, connection_generation):
            return False
        if type(process_stopped) is not bool or type(sync_verified) is not bool:
            return False
        if (
            type(quarantined) is not bool
            or type(no_process_created) is not bool
            or not process_stopped
            or not (sync_verified or quarantined)
            or (no_process_created and not quarantined)
        ):
            return False
        with self.database.transaction() as connection:
            allowed_states = "'syncing', 'uncertain'"
            if connection.execute(
                "SELECT 1 FROM profile_file_transfers WHERE run_id = ? LIMIT 1", (ref.run_id,)
            ).fetchone():
                return False
            if quarantined and not no_process_created:
                owned = connection.execute(
                    "SELECT r.automation_mode FROM browser_runs r "
                    "JOIN browser_run_placements p ON p.run_id = r.run_id "
                    "WHERE r.run_id = ? AND r.profile_id = ? AND p.worker_id = ? "
                    "AND p.worker_boot_id = ? AND p.connection_generation = ? "
                    "AND r.status IN ('syncing', 'uncertain')",
                    (ref.run_id, ref.profile_id, worker_id, worker_boot_id, connection_generation),
                ).fetchone()
                if owned is not None and owned["automation_mode"]:
                    connection.execute(
                        "UPDATE browser_runs SET status = 'uncertain' WHERE run_id = ?",
                        (ref.run_id,),
                    )
                    return False
            if commit_receipt_id is not None:
                if not sync_verified or quarantined or no_process_created:
                    return False
                receipt = connection.execute(
                    "SELECT 1 FROM profile_sync_commits c "
                    "JOIN worker_stop_proofs s ON s.run_id = c.run_id "
                    "JOIN browser_run_placements p ON p.run_id = c.run_id "
                    "WHERE c.run_id = ? AND c.profile_id = ? AND c.receipt_id = ? "
                    "AND c.status = 'committed' AND c.worker_id = ? "
                    "AND c.worker_boot_id = ? AND c.connection_generation = ? "
                    "AND c.base_revision = p.base_revision AND s.archive_digest = c.archive_digest",
                    (
                        ref.run_id,
                        ref.profile_id,
                        commit_receipt_id,
                        worker_id,
                        worker_boot_id,
                        connection_generation,
                    ),
                ).fetchone()
                if receipt is None:
                    return False
                # A committed, proof-bound journal is authoritative even if an
                # earlier process quarantined the run before observing its save.
                allowed_states += ", 'closed'"
            cursor = connection.execute(
                "UPDATE browser_runs SET status = 'closed' WHERE run_id = ? AND profile_id = ? "
                f"AND status IN ({allowed_states}) AND EXISTS "
                "(SELECT 1 FROM browser_run_placements p WHERE p.run_id = browser_runs.run_id "
                "AND p.worker_id = ? AND p.worker_boot_id = ? AND p.connection_generation = ?)",
                (ref.run_id, ref.profile_id, worker_id, worker_boot_id, connection_generation),
            )
            if cursor.rowcount != 1:
                return False
            if no_process_created:
                outcome = "not_started"
            elif sync_verified:
                outcome = "saved"
            else:
                outcome = "unsaved"
            connection.execute(
                "UPDATE browser_run_placements SET storage_outcome = ? WHERE run_id = ?",
                (outcome, ref.run_id),
            )
            return True

    def recover(
        self,
        probe: Callable[[str, ProcessIdentity], ProcessLiveness | str],
        *,
        local_only: bool = False,
    ) -> RecoveryReport:
        """Reconcile local ownership; a local-only follow-up preserves Worker state."""
        with self.database.transaction() as connection:
            connection.execute("UPDATE capacity_recovery SET blocked = 1 WHERE singleton = 1")
            rows = tuple(
                connection.execute(
                    self._run_select() + f" WHERE browser_runs.status IN ({_ACTIVE_SQL})"
                )
            )

        cancelled = confirmed = released = uncertain = local_uncertain = 0
        decisions: list[tuple[sqlite3.Row, ProcessLiveness]] = []
        for row in rows:
            record = self._record(row)
            if record.worker_id is not None or _is_remote_host(record.host_id):
                if not local_only:
                    decisions.append((row, ProcessLiveness.UNKNOWN))
            elif row["pid"] is None:
                decisions.append((row, ProcessLiveness.DEAD))
            else:
                identity = ProcessIdentity(row["pid"], row["start_ticks"])
                try:
                    liveness = ProcessLiveness(probe(row["host_id"], identity))
                except Exception:
                    liveness = ProcessLiveness.UNKNOWN
                decisions.append((row, liveness))
        with self.database.transaction() as connection:
            for row, liveness in decisions:
                if row["worker_id"] is not None or _is_remote_host(row["host_id"]):
                    if row["worker_id"] is None:
                        cursor = connection.execute(
                            "UPDATE browser_runs SET status = 'uncertain' WHERE run_id = ? "
                            f"AND status IN ({_ACTIVE_SQL})",
                            (row["run_id"],),
                        )
                        uncertain += cursor.rowcount
                        continue
                    cursor = connection.execute(
                        "UPDATE browser_runs SET status = 'uncertain' WHERE run_id = ? "
                        f"AND status IN ({_ACTIVE_SQL}) AND EXISTS "
                        "(SELECT 1 FROM browser_run_placements p WHERE p.run_id = browser_runs.run_id "
                        "AND p.worker_id = ? AND p.worker_boot_id = ? AND p.connection_generation = ?)",
                        (
                            row["run_id"],
                            row["worker_id"],
                            row["worker_boot_id"],
                            row["connection_generation"],
                        ),
                    )
                    uncertain += cursor.rowcount
                elif liveness is ProcessLiveness.UNKNOWN:
                    uncertain += 1
                    local_uncertain += 1
                elif row["pid"] is None:
                    cursor = connection.execute(
                        "UPDATE browser_runs SET status = 'cancelled' WHERE run_id = ? "
                        "AND status = 'reserved' AND pid IS NULL",
                        (row["run_id"],),
                    )
                    cancelled += cursor.rowcount
                elif liveness is ProcessLiveness.DEAD:
                    if self._local_automation_save_pending(connection, row["run_id"]):
                        connection.execute(
                            "UPDATE browser_runs SET status = 'stopping' WHERE run_id = ? "
                            "AND pid = ? AND start_ticks = ? AND status IN ('starting', 'running')",
                            (row["run_id"], row["pid"], row["start_ticks"]),
                        )
                        uncertain += 1
                        continue
                    cursor = connection.execute(
                        "UPDATE browser_runs SET status = 'closed' WHERE run_id = ? "
                        "AND pid = ? AND start_ticks = ? AND status IN ('starting', 'running', 'stopping') "
                        "AND NOT EXISTS (SELECT 1 FROM profile_file_transfers f "
                        "WHERE f.run_id = browser_runs.run_id)",
                        (row["run_id"], row["pid"], row["start_ticks"]),
                    )
                    released += cursor.rowcount
                else:
                    confirmed += 1
            connection.execute(
                "UPDATE capacity_recovery SET blocked = ? WHERE singleton = 1",
                (int(local_uncertain > 0),),
            )
        return RecoveryReport(cancelled, confirmed, released, uncertain)

    @staticmethod
    def _run_select() -> str:
        return (
            "SELECT browser_runs.*, p.worker_id, p.worker_boot_id, p.connection_generation, "
            "COALESCE(p.reserved_memory_bytes, 0) AS reserved_memory_bytes, p.base_revision "
            "FROM browser_runs LEFT JOIN browser_run_placements p ON p.run_id = browser_runs.run_id"
        )

    def _record(self, row: sqlite3.Row) -> RunRecord:
        keys = set(row.keys())
        process = (
            ProcessIdentity(row["pid"], row["start_ticks"]) if row["pid"] is not None else None
        )
        return RunRecord(
            ref=BrowserRunRefDTO(row["profile_id"], row["run_id"]),
            host_id=row["host_id"],
            status=RunStatus(row["status"]),
            process=process,
            created_at=row["created_at"],
            worker_id=row["worker_id"] if "worker_id" in keys else None,
            worker_boot_id=row["worker_boot_id"] if "worker_boot_id" in keys else None,
            connection_generation=row["connection_generation"]
            if "connection_generation" in keys
            else None,
            reserved_memory_bytes=row["reserved_memory_bytes"]
            if "reserved_memory_bytes" in keys
            else 0,
            base_revision=row["base_revision"] if "base_revision" in keys else None,
            automation_mode=bool(row["automation_mode"]),
        )


def _is_remote_host(host_id: str) -> bool:
    return fnmatchcase(host_id, _REMOTE_HOST_GLOB)


def _valid_remote_identity(worker_id: str, worker_boot_id: str, generation: int) -> bool:
    return (
        isinstance(worker_id, str)
        and bool(worker_id.strip())
        and isinstance(worker_boot_id, str)
        and bool(worker_boot_id.strip())
        and type(generation) is int
        and generation > 0
    )
