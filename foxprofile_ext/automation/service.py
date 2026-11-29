"""Automation session lifecycle around the existing exact-run coordinator."""

from __future__ import annotations

import threading
import time
from concurrent.futures import ThreadPoolExecutor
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
from .runtime import RuntimeUnavailable, load_runtime_manifest, validate_public_runtime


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
        self._pending: set[tuple[str, str]] = set()
        self._stop = threading.Event()
        self._executor = ThreadPoolExecutor(max_workers=4, thread_name_prefix="automation-run")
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
        self.dao.purge_terminal()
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
            now = self.clock()
            attached = self.dao.attach(
                session_id, record.service_id, now=now, expires_at=now + LEASE_TTL_SECONDS
            )
            self._deadlines[session_id] = self.monotonic() + LEASE_TTL_SECONDS
            return attached

    def validate_attached(self, principal, session_id):
        with self._guard:
            record = self.get(principal, session_id)
            if record.state != "attached":
                raise DomainError(ErrorCode.AUTOMATION_SESSION_CLOSED)
            self._check_deadline(record)
            run = self._exact_run(record, running=True)
        if record.worker_id is not None:
            self.coordinator.hub.connection_for(run)
        else:
            self.resolve_owner(record)
        return record

    def renew(self, principal, session_id):
        # Serialize expiry/renew with the local monotonic deadline. A late renew
        # can never resurrect a revoked route or a former Worker generation.
        with self._guard:
            record = self.validate_attached(principal, session_id)
            now = self.clock()
            if not self.dao.renew(
                session_id, record.service_id, now=now, expires_at=now + LEASE_TTL_SECONDS
            ):
                raise DomainError(ErrorCode.AUTOMATION_SESSION_CLOSED)
            self._deadlines[session_id] = self.monotonic() + LEASE_TTL_SECONDS
            return self.dao.get(session_id)

    def stop(self, principal, session_id):
        record = self.get(principal, session_id)
        if record.state not in TERMINAL_STATES:
            self.disconnect(session_id)
        return self.dao.get(session_id)

    def disconnect(self, session_id):
        with self._guard:
            record = self.dao.get(session_id)
            if record is None or record.state in TERMINAL_STATES:
                return
            self.dao.revoke_run(record.ref)
            self._deadlines.pop(session_id, None)
        self._submit(session_id, "cleanup", self._cleanup, session_id)

    def _check_deadline(self, record):
        deadline = self._deadlines.get(record.session_id)
        if deadline is None or self.monotonic() >= deadline:
            self.disconnect(record.session_id)
            raise DomainError(ErrorCode.AUTOMATION_SESSION_CLOSED)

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
        record = self.dao.reconcile_terminal(session_id)
        if record is None or record.state in TERMINAL_STATES:
            return
        try:
            run = self._exact_run(record)
            self.coordinator.stop_automation(run)
        except Exception:
            self.dao.recovering(session_id)
            return
        current = self.dao.reconcile_terminal(session_id)
        if current is not None and current.state not in TERMINAL_STATES:
            self.dao.recovering(session_id)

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
        for record in self.dao.active():
            try:
                current = self.dao.reconcile_terminal(record.session_id)
                if current is None or current.state in TERMINAL_STATES:
                    with self._guard:
                        self._deadlines.pop(record.session_id, None)
                    continue
                run = self._exact_run(current)
                if current.state in {"ready", "attached"}:
                    with self._guard:
                        self._check_deadline(current)
                    if run.status is not RunStatus.RUNNING:
                        self.disconnect(current.session_id)
                elif current.state == "starting" and run.status is RunStatus.RUNNING:
                    self._submit(
                        current.session_id, "ready", self._refresh_ready, current.session_id
                    )
                elif current.state in {"stopping", "recovering"}:
                    self._submit(current.session_id, "cleanup", self._cleanup, current.session_id)
                elif run.status in {
                    RunStatus.UNCERTAIN,
                    RunStatus.CLOSED,
                    RunStatus.STOPPING,
                    RunStatus.SYNCING,
                }:
                    self.disconnect(current.session_id)
            except DomainError as error:
                if error.code is ErrorCode.AUTOMATION_SESSION_CLOSED:
                    # Deadline handling already revoked the route and queued
                    # exact stop. Only a failed cleanup makes it recovering.
                    continue
                self.dao.recovering(record.session_id)
                self._submit(record.session_id, "cleanup", self._cleanup, record.session_id)
            except Exception:
                self.dao.recovering(record.session_id)
                self._submit(record.session_id, "cleanup", self._cleanup, record.session_id)
        self.dao.purge_terminal()

    def _submit(self, session_id, action, callback, *args):
        key = (session_id, action)
        with self._guard:
            if key in self._pending or self._stop.is_set():
                return
            self._pending.add(key)

        def run():
            try:
                callback(*args)
            finally:
                with self._guard:
                    self._pending.discard(key)

        try:
            self._executor.submit(run)
        except RuntimeError:
            with self._guard:
                self._pending.discard(key)
            self.dao.recovering(session_id)

    def _watch(self):
        while not self._stop.wait(0.5):
            try:
                self.maintain()
            except Exception:
                # A failed DB read is not proof of death. Gateway validation
                # independently rejects unavailable state without logging it.
                continue

    def shutdown(self):
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=2)
        for record in self.dao.active():
            self.dao.revoke_run(record.ref)
        self._executor.shutdown(wait=True, cancel_futures=True)
        # Container then invokes the existing coordinator shutdown. A restart
        # reconciles the remaining durable records with its exact stop proof.
