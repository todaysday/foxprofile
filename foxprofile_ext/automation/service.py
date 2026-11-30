"""Automation session lifecycle around the existing exact-run coordinator."""

from __future__ import annotations

import threading
import time
from collections import deque
from datetime import UTC, datetime

from ..catalog import CatalogOperationError
from ..dto import PrincipalDTO, ProfileRefDTO
from ..errors import DomainError, ErrorCode
from ..locking import catalog_lock
from ..policy import require_service
from ..storage.automation import (
    ATTACH_TIMEOUT_SECONDS,
    LEASE_TTL_SECONDS,
    TERMINAL_STATES,
    AutomationSessionDAO,
)
from ..storage.capacity import CapacityLedger, RunStatus
from .owner import AUTOMATION_STARTUP_TIMEOUT_SECONDS
from .runtime import RuntimeUnavailable, load_runtime_manifest, validate_public_runtime

_CLEANUP_RETRY_MAX_SECONDS = 30
_TERMINAL_PURGE_INTERVAL_SECONDS = 60


class _AutomationPool:
    """Bounded daemon workers; stalled preparation cannot hold process shutdown."""

    def __init__(self, workers, name):
        self._workers = workers
        self._name = name
        self._condition = threading.Condition()
        self._jobs = deque()
        self._threads = []
        self._closing = False

    def submit(self, callback):
        with self._condition:
            if self._closing:
                raise RuntimeError("Automation background work has stopped")
            self._jobs.append(callback)
            if len(self._threads) < self._workers:
                thread = threading.Thread(
                    target=self._run, name=f"{self._name}-{len(self._threads)}", daemon=True
                )
                self._threads.append(thread)
                thread.start()
            self._condition.notify()

    def _run(self):
        while True:
            with self._condition:
                while not self._jobs and not self._closing:
                    self._condition.wait()
                if not self._jobs:
                    return
                callback = self._jobs.popleft()
            try:
                callback()
            except Exception:
                # The service callback retains retry intent. One failed task
                # must not consume a worker needed by independent sessions.
                continue

    def shutdown(self, *, wait=True, cancel_futures=False):
        with self._condition:
            self._closing = True
            if cancel_futures:
                self._jobs.clear()
            threads = tuple(self._threads)
            self._condition.notify_all()
        if wait:
            for thread in threads:
                thread.join()


class AutomationService:
    def __init__(
        self,
        database,
        catalog,
        application,
        coordinator,
        *,
        manifest_loader=load_runtime_manifest,
        clock=time.time,
        monotonic=time.monotonic,
        background=True,
    ):
        self.dao = AutomationSessionDAO(database, clock=clock)
        self.ledger = CapacityLedger(database)
        self.catalog = catalog
        self.application = application
        self.coordinator = coordinator
        self.manifest_loader = manifest_loader
        self.clock = clock
        self.monotonic = monotonic
        self._guard = threading.RLock()
        self._deadlines: dict[str, float] = {}
        self._startup_deadlines: dict[str, float] = {}
        self._pending: set[tuple[str, str]] = set()
        self._revoke_pending: set[str] = set()
        self._cleanup_retries: dict[str, tuple[int, float, tuple | None]] = {}
        self._next_purge = self.monotonic()
        self._stop = threading.Event()
        self._executor = _AutomationPool(4, "automation-run")
        # A slow description/preparation must never occupy every stop worker.
        self._cleanup_executor = _AutomationPool(2, "automation-cleanup")
        self._thread = None
        # A new Master never adopts an old transport or trusts its wall-clock
        # expiry as evidence of death. Existing runtime recovery owns the proof.
        for record in self.dao.active():
            self.dao.recovering(record.session_id)
        if background:
            self._thread = threading.Thread(
                target=self._watch, name="automation-lease", daemon=True
            )
            self._thread.start()

    def _actor(self, principal):
        return require_service(self.application.current_principal(principal))

    @staticmethod
    def _text(value, maximum):
        if (
            not isinstance(value, str)
            or not value.strip()
            or len(value) > maximum
            or any(ord(char) < 32 or ord(char) == 127 for char in value)
        ):
            raise DomainError(ErrorCode.VALIDATION_ERROR)
        try:
            value.encode("utf-8")
        except UnicodeEncodeError:
            raise DomainError(ErrorCode.VALIDATION_ERROR) from None
        return value

    def create(self, principal: PrincipalDTO, profile_id, request_id, client_tag):
        actor = self._actor(principal)
        profile_id = self._text(profile_id, 128)
        request_id = self._text(request_id, 128)
        client_tag = self._text(client_tag, 128)
        self.dao.purge_terminal(request=(actor.subject_id, request_id))
        existing = self.dao.find_request(actor.subject_id, request_id)
        if existing is not None:
            return self._repeat(existing, profile_id)
        if self._stop.is_set():
            raise DomainError(ErrorCode.AUTOMATION_RUNTIME_UNAVAILABLE)
        # Artifact verification can read large files. Never do it with a catalog
        # or SQLite admission lock held.
        try:
            validate_public_runtime(self.manifest_loader())
        except RuntimeUnavailable:
            raise DomainError(ErrorCode.AUTOMATION_RUNTIME_UNAVAILABLE) from None
        claimed = []
        with catalog_lock(self.catalog.lock_path):
            actor = self._actor(actor)
            existing = self.dao.find_request(actor.subject_id, request_id)
            if existing is not None:
                return self._repeat(existing, profile_id)
            try:
                profile = self.catalog.get_profile(profile_id)
            except CatalogOperationError:
                raise DomainError(ErrorCode.FORBIDDEN_OR_NOT_FOUND) from None
            if profile.profile_id != profile_id:
                raise DomainError(ErrorCode.FORBIDDEN_OR_NOT_FOUND)
            if profile.engine != "camoufox":
                raise DomainError(ErrorCode.AUTOMATION_UNSUPPORTED_ENGINE)
            if profile.os_type not in {"linux", "windows", "macos"}:
                raise DomainError(ErrorCode.AUTOMATION_UNSUPPORTED_IDENTITY)

            def claim(connection, run):
                claimed.append(
                    self.dao.create_in_transaction(
                        connection,
                        service_id=actor.subject_id,
                        request_id=request_id,
                        profile_id=profile_id,
                        client_tag=client_tag,
                        run=run,
                        now=self.clock(),
                    )
                )

            # Serialize only the durable admission/handoff with shutdown. Slow
            # artifact verification and runtime effects stay outside this guard.
            with self._guard:
                if self._stop.is_set():
                    raise DomainError(ErrorCode.AUTOMATION_RUNTIME_UNAVAILABLE)
                self.coordinator.reserve_automation(
                    actor, ProfileRefDTO(profile.profile_id, profile.name), claim
                )
                record = claimed[0]
                self._submit(record.session_id, "launch", self._launch, actor, record.ref)
        return self.dao.get(record.session_id)

    @staticmethod
    def _repeat(record, profile_id):
        if record.profile_id != profile_id:
            raise DomainError(ErrorCode.AUTOMATION_REQUEST_CONFLICT)
        return record

    def get(self, principal, session_id):
        """Read-only: no renewal, admission, browser command or cleanup effect."""
        actor = self._actor(principal)
        record = self.dao.get(session_id)
        if record is None or record.service_id != actor.subject_id:
            raise DomainError(ErrorCode.FORBIDDEN_OR_NOT_FOUND)
        return record

    def descriptor(self, record, ws_url=None):
        result = {
            "contract_version": 1,
            "session_id": record.session_id,
            "profile_id": record.profile_id,
            "run_id": record.run_id,
            "state": record.state,
            "engine": "camoufox",
            "input_mode": "client_myuri",
        }
        if record.runtime is not None and record.identity_os is not None:
            result["runtime"] = validate_public_runtime(record.runtime)
            result["identity_os"] = record.identity_os
        if record.expires_at is not None and record.state not in TERMINAL_STATES:
            result["expires_at"] = datetime.fromtimestamp(record.expires_at, UTC).isoformat()
        if record.state in {"ready", "attached"} and ws_url is not None:
            with self._guard:
                deadline = self._deadlines.get(record.session_id)
                if deadline is not None and self.monotonic() < deadline:
                    result["ws_url"] = ws_url
        return result

    def authorize_attach(self, principal, session_id):
        with self._guard:
            record = self.get(principal, session_id)
            if record.state != "ready":
                raise DomainError(ErrorCode.PROFILE_BUSY)
            self._check_deadline(record)
            self._exact_run(record, running=True)
            self._check_deadline(record)
            now = self.clock()
            attached = self.dao.attach(
                session_id, record.service_id, now=now, expires_at=now + LEASE_TTL_SECONDS
            )
            self._check_deadline(record)
            self._deadlines[session_id] = self.monotonic() + LEASE_TTL_SECONDS
            return attached

    def validate_attached(self, principal, session_id):
        with self._guard:
            actor = self._actor(principal)
            with self.dao.database.read_snapshot() as connection:
                record, run = self.dao.attached_owner(
                    session_id, actor.subject_id, connection=connection
                )
                deadline = self._deadlines.get(session_id)
                if (
                    deadline is not None
                    and self.monotonic() < deadline
                    and record.worker_id is not None
                ):
                    self.coordinator.hub.connection_for(run, database_connection=connection)
            # Expiry revokes authority through a write transaction. Release the
            # read snapshot first so cleanup cannot block on our own read lock.
            self._check_deadline(record)
        if record.worker_id is None:
            self._resolve_owner_descriptor(record)
        return record

    def renew(self, principal, session_id):
        # Serialize expiry/renew with the local monotonic deadline. A late renew
        # can never resurrect a revoked route or a former Worker generation.
        with self._guard:
            record = self.validate_attached(principal, session_id)
            self._check_deadline(record)
            now = self.clock()
            if not self.dao.renew(
                session_id, record.service_id, now=now, expires_at=now + LEASE_TTL_SECONDS
            ):
                raise DomainError(ErrorCode.AUTOMATION_SESSION_CLOSED)
            self._check_deadline(record)
            self._deadlines[session_id] = self.monotonic() + LEASE_TTL_SECONDS
            return self.dao.get(session_id)

    def stop(self, principal, session_id):
        record = self.get(principal, session_id)
        if record.state not in TERMINAL_STATES:
            self.disconnect(session_id)
        return self.dao.get(session_id)

    def disconnect(self, session_id, *, retry=False):
        with self._guard:
            # Remember revocation before SQLite I/O; a failed write cannot leave
            # the only cleanup obligation in a discarded background exception.
            self._remember_revocation(session_id)
            if not retry:
                self._cleanup_retries.pop(session_id, None)
            record = self.dao.get(session_id)
            if record is None or record.state in TERMINAL_STATES:
                self._forget_session(session_id)
                return
            self.dao.revoke_run(record.ref)
            self._revoke_pending.discard(session_id)
        self._submit(session_id, "cleanup", self._cleanup, session_id)

    def _remember_revocation(self, session_id):
        with self._guard:
            self._revoke_pending.add(session_id)
            self._deadlines.pop(session_id, None)
            self._startup_deadlines.pop(session_id, None)

    def _retry_due(self, session_id):
        with self._guard:
            previous = self._cleanup_retries.get(session_id)
        if previous is None:
            return True
        evidence = self.dao.cleanup_evidence(session_id)
        with self._guard:
            if evidence != previous[2]:
                self._cleanup_retries.pop(session_id, None)
                return True
            return self.monotonic() >= previous[1]

    def _retry_later(self, session_id):
        try:
            evidence = self.dao.cleanup_evidence(session_id)
        except Exception:
            evidence = None
        with self._guard:
            previous = self._cleanup_retries.get(session_id)
            attempts = previous[0] + 1 if previous and previous[2] == evidence else 1
            delay = min(_CLEANUP_RETRY_MAX_SECONDS, 2 ** min(attempts - 1, 5))
            self._cleanup_retries[session_id] = (attempts, self.monotonic() + delay, evidence)

    def _check_deadline(self, record):
        deadline = self._deadlines.get(record.session_id)
        if deadline is None or self.monotonic() >= deadline:
            self.disconnect(record.session_id)
            raise DomainError(ErrorCode.AUTOMATION_SESSION_CLOSED)

    def _forget_session(self, session_id):
        with self._guard:
            self._deadlines.pop(session_id, None)
            self._startup_deadlines.pop(session_id, None)
            self._revoke_pending.discard(session_id)
            self._cleanup_retries.pop(session_id, None)

    def _exact_run(self, record, *, running=False):
        run = self.ledger.get(record.ref)
        if (
            run is None
            or (run.ref, run.host_id, run.worker_id, run.worker_boot_id, run.connection_generation)
            != record.owner
            or not run.automation_mode
        ):
            raise DomainError(ErrorCode.STALE_RUN)
        if running and run.status is not RunStatus.RUNNING:
            raise DomainError(ErrorCode.STALE_RUN)
        self.dao.require_run_owner(run)
        return run

    def resolve_owner(self, record):
        self._exact_run(record, running=True)
        return self._resolve_owner_descriptor(record)

    def _resolve_owner_descriptor(self, record):
        if record.worker_id is not None:
            raise DomainError(ErrorCode.STALE_RUN)
        descriptor = self.coordinator.runtime.verified_automation_descriptor(record.ref)
        if descriptor is None or descriptor.run != record.ref:
            raise DomainError(ErrorCode.STALE_RUN)
        return descriptor

    def _launch(self, principal, ref):
        try:
            self.coordinator.start_reserved_automation(principal, ref)
        except Exception:
            # This CAS releases only an unclaimed reservation. Any possible
            # live process instead follows the normal exact-run cleanup path.
            self.ledger.cancel_unclaimed(ref)
            record = self.dao.for_run(ref)
            if record is not None:
                self.disconnect(record.session_id)

    def _cleanup(self, session_id):
        try:
            record = self.dao.reconcile_terminal(session_id)
            if record is None or record.state in TERMINAL_STATES:
                self._forget_session(session_id)
                return
            run = self._exact_run(record)
            self.coordinator.stop_automation(run)
            current = self.dao.reconcile_terminal(session_id)
            if current is None or current.state in TERMINAL_STATES:
                self._forget_session(session_id)
                return
        except Exception:
            self._remember_revocation(session_id)
        try:
            self.dao.recovering(session_id)
            with self._guard:
                self._revoke_pending.discard(session_id)
        except Exception:
            self._remember_revocation(session_id)
        self._retry_later(session_id)

    def _ready(self, record, run):
        if record.worker_id is None:
            owner = self.resolve_owner(record)
            runtime = owner.automation_runtime
            identity_os = self.coordinator.profile_by_id(record.profile_id).os_type
        else:
            description = self.coordinator.hub.command(run, "automation_describe", {})
            if not isinstance(description, dict) or description.get("pipe_ready") is not True:
                raise DomainError(ErrorCode.RUNTIME_INCOMPATIBLE)
            runtime, identity_os = description.get("runtime"), description.get("identity_os")
        runtime = validate_public_runtime(runtime)
        profile = self.coordinator.profile_by_id(record.profile_id)
        if identity_os not in {"linux", "windows", "macos"} or identity_os != profile.os_type:
            raise DomainError(ErrorCode.AUTOMATION_UNSUPPORTED_IDENTITY)
        if record.worker_id is not None:
            # Description I/O can outlive a control connection. The DAO also
            # fences the generation inside its readiness transaction.
            self.coordinator.hub.connection_for(run)
        with self._guard:
            if self._stop.is_set() or record.session_id in self._revoke_pending:
                return
            now = self.clock()
            if self.dao.mark_ready(
                record.session_id,
                identity_os,
                runtime,
                now=now,
                expires_at=now + ATTACH_TIMEOUT_SECONDS,
            ):
                self._deadlines[record.session_id] = self.monotonic() + ATTACH_TIMEOUT_SECONDS

    def _refresh_ready(self, session_id):
        """Owner readiness may call a Worker; never stall the lease watchdog on it."""
        try:
            record = self.dao.get(session_id)
            if record is None or record.state != "starting":
                return
            run = self._exact_run(record, running=True)
            self._ready(record, run)
        except Exception:
            self.dao.recovering(session_id)
            self._submit(session_id, "cleanup", self._cleanup, session_id)

    def maintain(self):
        """One bounded sweep; the owned runtime remains responsible for stop/save."""
        try:
            with self._guard:
                revocations = tuple(self._revoke_pending)
            for session_id in revocations:
                try:
                    if self._retry_due(session_id):
                        self.disconnect(session_id, retry=True)
                except Exception:
                    self._retry_later(session_id)
            for record in self.dao.active():
                try:
                    current = self.dao.reconcile_terminal(record.session_id)
                    if current is None or current.state in TERMINAL_STATES:
                        self._forget_session(record.session_id)
                        continue
                    with self._guard:
                        if current.session_id in self._revoke_pending:
                            continue
                    run = self._exact_run(current)
                    if current.state in {"ready", "attached"}:
                        with self._guard:
                            self._check_deadline(current)
                        if run.status is not RunStatus.RUNNING:
                            self.disconnect(current.session_id)
                    elif current.state == "starting" and run.status is RunStatus.RUNNING:
                        with self._guard:
                            self._startup_deadlines.pop(current.session_id, None)
                        self._submit(
                            current.session_id, "ready", self._refresh_ready, current.session_id
                        )
                    elif (
                        current.state == "starting"
                        and run.status is RunStatus.STARTING
                        and run.worker_id is None
                        and run.process is not None
                    ):
                        with self._guard:
                            deadline = self._startup_deadlines.setdefault(
                                current.session_id,
                                self.monotonic() + AUTOMATION_STARTUP_TIMEOUT_SECONDS,
                            )
                        if self.monotonic() >= deadline:
                            self.disconnect(current.session_id)
                    elif current.state in {"stopping", "recovering"}:
                        if self._retry_due(current.session_id):
                            self._submit(
                                current.session_id, "cleanup", self._cleanup, current.session_id
                            )
                    elif run.status in {
                        RunStatus.UNCERTAIN,
                        RunStatus.CLOSED,
                        RunStatus.STOPPING,
                        RunStatus.SYNCING,
                    }:
                        self.disconnect(current.session_id)
                except DomainError as error:
                    if error.code is not ErrorCode.AUTOMATION_SESSION_CLOSED:
                        self._remember_revocation(record.session_id)
                except Exception:
                    self._remember_revocation(record.session_id)
            if self.monotonic() >= self._next_purge:
                self.dao.purge_terminal()
                self._next_purge = self.monotonic() + _TERMINAL_PURGE_INTERVAL_SECONDS
        finally:
            schedule_cleanup = getattr(self.coordinator, "schedule_profile_store_cleanup", None)
            if callable(schedule_cleanup):
                schedule_cleanup()

    def _submit(self, session_id, action, callback, *args):
        key = (session_id, action)
        with self._guard:
            if key in self._pending or self._stop.is_set():
                return
            self._pending.add(key)

        def run():
            try:
                if not self._stop.is_set():
                    callback(*args)
            except Exception:
                self._remember_revocation(session_id)
                if action == "cleanup":
                    self._retry_later(session_id)
            finally:
                with self._guard:
                    self._pending.discard(key)

        try:
            executor = self._cleanup_executor if action == "cleanup" else self._executor
            executor.submit(run)
        except RuntimeError:
            with self._guard:
                self._pending.discard(key)
            self._remember_revocation(session_id)

    def _watch(self):
        while not self._stop.wait(0.5):
            try:
                self.maintain()
            except Exception:
                # A failed DB read is not proof of death. Gateway validation
                # independently rejects unavailable state without logging it.
                continue

    def shutdown(self):
        with self._guard:
            self._stop.set()
            self._deadlines.clear()
            self._startup_deadlines.clear()
            self._pending.clear()
        failure = None
        for executor in (self._executor, self._cleanup_executor):
            try:
                executor.shutdown(wait=False, cancel_futures=True)
            except Exception as error:
                failure = failure or error
        if self._thread is not None:
            self._thread.join(timeout=2)
        try:
            records = self.dao.active()
        except Exception as error:
            records = ()
            failure = failure or error
        for record in records:
            try:
                self._remember_revocation(record.session_id)
                self.dao.revoke_run(record.ref)
                self.ledger.cancel_unclaimed(record.ref)
                current = self.dao.reconcile_terminal(record.session_id)
                if current is None or current.state in TERMINAL_STATES:
                    self._forget_session(record.session_id)
            except Exception as error:
                failure = failure or error
        if failure is not None:
            raise failure

    def reconcile_shutdown(self):
        """Reconcile only exact terminal/save evidence after runtime shutdown."""
        failure = None
        for record in self.dao.active():
            try:
                current = self.dao.reconcile_terminal(record.session_id)
                if current is None or current.state in TERMINAL_STATES:
                    self._forget_session(record.session_id)
            except Exception as error:
                failure = failure or error
        if failure is not None:
            raise failure
