"""Durable automation ownership, idempotency and one-use relay capabilities."""

from __future__ import annotations

import hashlib
import json
import secrets
import sqlite3
import time
from contextlib import nullcontext
from dataclasses import dataclass, field

from ..dto import BrowserRunRefDTO
from ..errors import DomainError, ErrorCode
from .capacity import CapacityLedger, RunRecord, RunStatus
from .database import ExtensionDatabase

ACTIVE_STATES = frozenset({"starting", "ready", "attached", "stopping", "recovering"})
TERMINAL_STATES = frozenset({"closed", "failed"})
TERMINAL_RETENTION_SECONDS = 24 * 60 * 60
ATTACH_TIMEOUT_SECONDS = 60
RENEW_INTERVAL_SECONDS = 10
LEASE_TTL_SECONDS = 30
_ACTIVE_SQL = "'starting', 'ready', 'attached', 'stopping', 'recovering'"


@dataclass(frozen=True, slots=True)
class AutomationSessionRecord:
    session_id: str
    service_id: str
    request_id: str
    client_tag: str = field(repr=False)
    ref: BrowserRunRefDTO
    host_id: str = field(repr=False)
    state: str
    worker_id: str | None = field(default=None, repr=False)
    worker_boot_id: str | None = field(default=None, repr=False)
    connection_generation: int | None = field(default=None, repr=False)
    identity_os: str | None = None
    runtime: dict[str, str] | None = None
    created_at: float = 0
    updated_at: float = 0
    expires_at: float | None = None
    attached_at: float | None = None
    terminal_at: float | None = None

    @property
    def profile_id(self) -> str:
        return self.ref.profile_id

    @property
    def run_id(self) -> str:
        return self.ref.run_id

    @property
    def owner(self) -> tuple:
        return (
            self.ref,
            self.host_id,
            self.worker_id,
            self.worker_boot_id,
            self.connection_generation,
        )


def _owner(run: RunRecord | AutomationSessionRecord) -> tuple:
    return (run.ref, run.host_id, run.worker_id, run.worker_boot_id, run.connection_generation)


class AutomationSessionDAO:
    def __init__(self, database: ExtensionDatabase, *, clock=time.time):
        self.database = database
        self.clock = clock
        self.ledger = CapacityLedger(database)

    def get(self, session_id: str) -> AutomationSessionRecord | None:
        with self.database.read() as connection:
            return self._get(connection, session_id)

    def attached_owner(self, session_id, service_id, *, connection):
        """Read the attached session and exact running owner in one caller snapshot."""
        record = self._get(connection, session_id)
        if record is None or record.service_id != service_id:
            raise DomainError(ErrorCode.FORBIDDEN_OR_NOT_FOUND)
        if record.state != "attached":
            raise DomainError(ErrorCode.AUTOMATION_SESSION_CLOSED)
        run = self._run(connection, record.ref)
        if (
            run is None
            or _owner(run) != record.owner
            or not run.automation_mode
            or run.status is not RunStatus.RUNNING
        ):
            raise DomainError(ErrorCode.STALE_RUN)
        return record, run

    @staticmethod
    def _get(connection, session_id):
        row = connection.execute(
            "SELECT * FROM automation_sessions WHERE session_id = ?", (session_id,)
        ).fetchone()
        return _record(row) if row is not None else None

    def find_request(self, service_id: str, request_id: str) -> AutomationSessionRecord | None:
        with self.database.read() as connection:
            row = connection.execute(
                "SELECT * FROM automation_sessions WHERE service_id = ? AND request_id = ?",
                (service_id, request_id),
            ).fetchone()
        return _record(row) if row is not None else None

    def for_run(self, ref: BrowserRunRefDTO) -> AutomationSessionRecord | None:
        with self.database.read() as connection:
            row = connection.execute(
                "SELECT * FROM automation_sessions WHERE profile_id = ? AND run_id = ?",
                (ref.profile_id, ref.run_id),
            ).fetchone()
        return _record(row) if row is not None else None

    def active(self) -> tuple[AutomationSessionRecord, ...]:
        with self.database.read() as connection:
            rows = connection.execute(
                f"SELECT * FROM automation_sessions WHERE state IN ({_ACTIVE_SQL})"
            ).fetchall()
        return tuple(_record(row) for row in rows)

    def active_for_profile(self, profile_id, connection=None) -> AutomationSessionRecord | None:
        with self.database.read() if connection is None else nullcontext(connection) as db:
            row = db.execute(
                f"SELECT * FROM automation_sessions WHERE profile_id = ? AND state IN ({_ACTIVE_SQL})",
                (profile_id,),
            ).fetchone()
        return _record(row) if row is not None else None

    def require_available(self, profile_id: str, connection=None) -> None:
        if self.active_for_profile(profile_id, connection) is not None:
            raise DomainError(ErrorCode.PROFILE_BUSY)

    def create_in_transaction(
        self,
        connection: sqlite3.Connection,
        *,
        service_id: str,
        request_id: str,
        profile_id: str,
        client_tag: str,
        run: RunRecord,
        now: float,
    ) -> AutomationSessionRecord:
        """Called by the existing capacity reservation before its transaction commits."""
        if not connection.in_transaction or run.ref.profile_id != profile_id:
            raise DomainError(ErrorCode.STALE_RUN)
        actual = self._run(connection, run.ref)
        if (
            actual is None
            or _owner(actual) != _owner(run)
            or actual.status is not RunStatus.RESERVED
            or not actual.automation_mode
        ):
            raise DomainError(ErrorCode.STALE_RUN)
        self.require_available(profile_id, connection)
        if connection.execute(
            "SELECT 1 FROM manual_leases WHERE profile_id = ? AND state != 'closed'",
            (profile_id,),
        ).fetchone():
            raise DomainError(ErrorCode.PROFILE_BUSY)
        session_id = secrets.token_urlsafe(24)
        try:
            connection.execute(
                "INSERT INTO automation_sessions "
                "(session_id, service_id, request_id, client_tag, profile_id, run_id, host_id, state, "
                "worker_id, worker_boot_id, connection_generation, created_at, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, 'starting', ?, ?, ?, ?, ?)",
                (
                    session_id,
                    service_id,
                    request_id,
                    client_tag,
                    profile_id,
                    run.ref.run_id,
                    run.host_id,
                    run.worker_id,
                    run.worker_boot_id,
                    run.connection_generation,
                    now,
                    now,
                ),
            )
        except sqlite3.IntegrityError:
            raise DomainError(ErrorCode.AUTOMATION_REQUEST_CONFLICT) from None
        claimed = connection.execute(
            "UPDATE browser_runs SET automation_session_id = ? "
            "WHERE run_id = ? AND profile_id = ? AND automation_session_id IS NULL",
            (session_id, run.ref.run_id, profile_id),
        )
        if claimed.rowcount != 1:
            raise DomainError(ErrorCode.STALE_RUN)
        return self._get(connection, session_id)

    def require_run_owner(self, run: RunRecord) -> None:
        with self.database.read() as connection:
            actual = self._run(connection, run.ref)
            if (
                actual is None
                or _owner(actual) != _owner(run)
                or actual.automation_mode != run.automation_mode
            ):
                raise DomainError(ErrorCode.STALE_RUN)
            session = self.active_for_profile(run.ref.profile_id, connection)
            if run.automation_mode:
                if session is None or session.owner != _owner(run):
                    raise DomainError(ErrorCode.STALE_RUN)
            elif session is not None:
                raise DomainError(ErrorCode.PROFILE_BUSY)

    def mark_ready(self, session_id, identity_os, runtime, *, now, expires_at) -> bool:
        with self.database.transaction() as connection:
            record = self._get(connection, session_id)
            if record is None or record.state != "starting":
                return False
            run = self._run(connection, record.ref)
            if (
                run is None
                or _owner(run) != record.owner
                or run.status is not RunStatus.RUNNING
                or not self._current_worker(connection, record)
            ):
                return False
            connection.execute(
                "UPDATE automation_sessions SET state = 'ready', identity_os = ?, runtime_json = ?, "
                "updated_at = ?, expires_at = ? WHERE session_id = ?",
                (identity_os, json.dumps(runtime, sort_keys=True), now, expires_at, session_id),
            )
            return True

    def attach(self, session_id, service_id, *, now, expires_at) -> AutomationSessionRecord:
        with self.database.transaction() as connection:
            record = self._get(connection, session_id)
            if record is None or record.service_id != service_id:
                raise DomainError(ErrorCode.FORBIDDEN_OR_NOT_FOUND)
            if record.state != "ready" or record.attached_at is not None:
                raise DomainError(ErrorCode.PROFILE_BUSY)
            run = self._run(connection, record.ref)
            if (
                run is None
                or _owner(run) != record.owner
                or run.status is not RunStatus.RUNNING
                or not self._current_worker(connection, record)
            ):
                raise DomainError(ErrorCode.STALE_RUN)
            connection.execute(
                "UPDATE automation_sessions SET state = 'attached', attached_at = ?, updated_at = ?, "
                "expires_at = ? WHERE session_id = ?",
                (now, now, expires_at, session_id),
            )
            return self._get(connection, session_id)

    def renew(self, session_id, service_id, *, now, expires_at) -> bool:
        with self.database.transaction() as connection:
            record = self._get(connection, session_id)
            if record is None or record.service_id != service_id or record.state != "attached":
                return False
            run = self._run(connection, record.ref)
            if (
                run is None
                or _owner(run) != record.owner
                or run.status is not RunStatus.RUNNING
                or not self._current_worker(connection, record)
            ):
                return False
            connection.execute(
                "UPDATE automation_sessions SET updated_at = ?, expires_at = ? WHERE session_id = ?",
                (now, expires_at, session_id),
            )
            return True

    def revoke_run(self, ref: BrowserRunRefDTO) -> None:
        """Revoke input immediately without making any claim about process death."""
        with self.database.transaction() as connection:
            connection.execute(
                "UPDATE automation_sessions SET state = 'stopping', expires_at = NULL, updated_at = ? "
                f"WHERE run_id = ? AND profile_id = ? AND state IN ({_ACTIVE_SQL}) "
                "AND (state NOT IN ('stopping', 'recovering') OR expires_at IS NOT NULL)",
                (self.clock(), ref.run_id, ref.profile_id),
            )
            connection.execute(
                "DELETE FROM automation_relay_grants WHERE run_id = ? AND profile_id = ?",
                (ref.run_id, ref.profile_id),
            )

    def recovering(self, session_id: str) -> None:
        with self.database.transaction() as connection:
            connection.execute(
                "UPDATE automation_sessions SET state = 'recovering', expires_at = NULL, updated_at = ? "
                f"WHERE session_id = ? AND state IN ({_ACTIVE_SQL}) "
                "AND (state != 'recovering' OR expires_at IS NOT NULL)",
                (self.clock(), session_id),
            )
            connection.execute(
                "DELETE FROM automation_relay_grants WHERE session_id = ?", (session_id,)
            )

    def reconcile_terminal(self, session_id: str) -> AutomationSessionRecord | None:
        """Only ledger death and the existing save outcome can release ownership."""
        with self.database.read() as connection:
            record = self._get(connection, session_id)
            if record is None or record.state in TERMINAL_STATES:
                return record
            if self._terminal_state(connection, record) is None:
                return record
        with self.database.transaction() as connection:
            record = self._get(connection, session_id)
            if record is None or record.state in TERMINAL_STATES:
                return record
            terminal = self._terminal_state(connection, record)
            if terminal is not None:
                now = self.clock()
                connection.execute(
                    "UPDATE automation_sessions SET state = ?, terminal_at = ?, updated_at = ?, "
                    "expires_at = NULL WHERE session_id = ?",
                    (terminal, now, now, session_id),
                )
                connection.execute(
                    "DELETE FROM automation_relay_grants WHERE session_id = ?", (session_id,)
                )
            return self._get(connection, session_id)

    def _terminal_state(self, connection, record):
        run = self._run(connection, record.ref)
        if run is None or _owner(run) != record.owner:
            return None
        if run.status is RunStatus.CANCELLED and run.process is None:
            return "failed"
        if run.status is RunStatus.CLOSED:
            row = connection.execute(
                "SELECT storage_outcome FROM browser_run_placements WHERE run_id = ?",
                (record.run_id,),
            ).fetchone()
            outcome = row[0] if row is not None else None
            if outcome == "not_started":
                return "failed"
            if outcome == "saved":
                return "closed"
        # Missing exact save evidence always retains ownership.
        return None

    def cleanup_evidence(self, session_id):
        """Observe changed owner, process, save, or Worker proof without probing it."""
        with self.database.read() as connection:
            row = connection.execute(
                "SELECT r.host_id, r.status, r.pid, r.start_ticks, p.worker_id, "
                "p.worker_boot_id, p.connection_generation, p.storage_outcome, "
                "d.updated_at, w.boot_id, w.connection_generation, w.connected, w.revoked, "
                "c.attested_at "
                "FROM automation_sessions a JOIN browser_runs r ON r.run_id=a.run_id "
                "AND r.profile_id=a.profile_id "
                "LEFT JOIN browser_run_placements p ON p.run_id=r.run_id "
                "LEFT JOIN runtime_descriptors d ON d.run_id=r.run_id "
                "LEFT JOIN workers w ON w.worker_id=p.worker_id "
                "LEFT JOIN local_browser_clean_exits c ON c.run_id=r.run_id "
                "AND c.profile_id=r.profile_id AND c.host_id=r.host_id "
                "AND c.supervisor_pid=r.pid AND c.supervisor_start_ticks=r.start_ticks "
                "WHERE a.session_id=?",
                (session_id,),
            ).fetchone()
        return tuple(row) if row is not None else None

    def purge_terminal(
        self, now: float | None = None, *, request: tuple[str, str] | None = None
    ) -> int:
        now = self.clock() if now is None else now
        query = (
            "DELETE FROM automation_sessions WHERE state IN ('closed', 'failed') "
            "AND terminal_at <= ?"
        )
        parameters = (now - TERMINAL_RETENTION_SECONDS,)
        if request is not None:
            query += " AND service_id = ? AND request_id = ?"
            parameters += request
        with self.database.transaction() as connection:
            return connection.execute(query, parameters).rowcount

    def issue_grant(self, session_id, owner, ttl=30) -> str:
        if type(ttl) not in (int, float) or not 0 < ttl <= 30:
            raise ValueError("relay grant lifetime must be between zero and 30 seconds")
        token = secrets.token_urlsafe(32)
        now = self.clock()
        with self.database.transaction() as connection:
            record = self._get(connection, session_id)
            if (
                record is None
                or record.state != "attached"
                or record.worker_id is None
                or record.owner != _owner(owner)
            ):
                raise DomainError(ErrorCode.STALE_RUN)
            run = self._run(connection, record.ref)
            if (
                run is None
                or _owner(run) != record.owner
                or run.status is not RunStatus.RUNNING
                or not self._current_worker(connection, record)
            ):
                raise DomainError(ErrorCode.STALE_RUN)
            connection.execute(
                "DELETE FROM automation_relay_grants WHERE session_id = ?", (session_id,)
            )
            connection.execute(
                "INSERT INTO automation_relay_grants VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, NULL)",
                (
                    _hash(token),
                    session_id,
                    record.profile_id,
                    record.run_id,
                    record.worker_id,
                    record.worker_boot_id,
                    record.connection_generation,
                    now,
                    now + ttl,
                ),
            )
        return token

    def consume_grant(
        self, token, session_id, worker_id, worker_boot_id, connection_generation
    ) -> bool:
        if not isinstance(token, str) or not 32 <= len(token) <= 128 or not token.isascii():
            return False
        now = self.clock()
        with self.database.transaction() as connection:
            record = self._get(connection, session_id)
            if (
                record is None
                or record.state != "attached"
                or (
                    record.worker_id,
                    record.worker_boot_id,
                    record.connection_generation,
                )
                != (worker_id, worker_boot_id, connection_generation)
            ):
                return False
            run = self._run(connection, record.ref)
            if (
                run is None
                or _owner(run) != record.owner
                or run.status is not RunStatus.RUNNING
                or not self._current_worker(connection, record)
            ):
                return False
            return (
                connection.execute(
                    "UPDATE automation_relay_grants SET consumed_at = ? WHERE token_hash = ? "
                    "AND session_id = ? AND profile_id = ? AND run_id = ? AND worker_id = ? "
                    "AND worker_boot_id = ? AND connection_generation = ? "
                    "AND consumed_at IS NULL AND expires_at > ?",
                    (
                        now,
                        _hash(token),
                        session_id,
                        record.profile_id,
                        record.run_id,
                        worker_id,
                        worker_boot_id,
                        connection_generation,
                        now,
                    ),
                ).rowcount
                == 1
            )

    @staticmethod
    def _current_worker(connection, record) -> bool:
        """Fence lease writes against generation changes in this same transaction."""
        if record.worker_id is None:
            return True
        return (
            connection.execute(
                "SELECT 1 FROM workers WHERE worker_id = ? AND boot_id = ? "
                "AND connection_generation = ? AND connected = 1 AND revoked = 0",
                (record.worker_id, record.worker_boot_id, record.connection_generation),
            ).fetchone()
            is not None
        )

    def _run(self, connection, ref):
        row = connection.execute(
            CapacityLedger._run_select()
            + " WHERE browser_runs.run_id = ? AND browser_runs.profile_id = ?",
            (ref.run_id, ref.profile_id),
        ).fetchone()
        return self.ledger._record(row) if row is not None else None


def _record(row) -> AutomationSessionRecord:
    return AutomationSessionRecord(
        session_id=row["session_id"],
        service_id=row["service_id"],
        request_id=row["request_id"],
        client_tag=row["client_tag"],
        ref=BrowserRunRefDTO(row["profile_id"], row["run_id"]),
        host_id=row["host_id"],
        state=row["state"],
        worker_id=row["worker_id"],
        worker_boot_id=row["worker_boot_id"],
        connection_generation=row["connection_generation"],
        identity_os=row["identity_os"],
        runtime=json.loads(row["runtime_json"]) if row["runtime_json"] else None,
        created_at=row["created_at"],
        updated_at=row["updated_at"],
        expires_at=row["expires_at"],
        attached_at=row["attached_at"],
        terminal_at=row["terminal_at"],
    )


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode("ascii")).hexdigest()
