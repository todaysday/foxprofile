"""Authorized batch admission and lifecycle coordination for browser runs."""

from __future__ import annotations

import concurrent.futures
import math
import time
from collections.abc import Callable, Sequence

from src.models.profile import Profile

from ..capacity import CapacityService
from ..dto import BrowserRunRefDTO, PrincipalDTO, ProfileRefDTO
from ..errors import DomainError, ErrorCode
from ..files.contracts import STOP_DRAIN_SECONDS
from ..locking import catalog_lock
from ..policy import require_service
from ..run_contracts import RunLaunchResult, RunStatusResult
from ..storage.capacity import CapacityLedger, RunRecord, RunStatus, bind_personal_launch
from .processes import RuntimeSupervisor


class RuntimeCoordinator:
    """Recheck identity, atomically admit batches, then start only new runs."""

    def __init__(
        self,
        capacity: CapacityService,
        ledger: CapacityLedger,
        runtime: RuntimeSupervisor,
        launcher: object,
        *,
        profile_by_id: Callable[[str], Profile],
        authorize: Callable[[PrincipalDTO, ProfileRefDTO], PrincipalDTO],
        lock_path: str,
    ) -> None:
        self.capacity = capacity
        self.ledger = ledger
        self.runtime = runtime
        self.launcher = launcher
        self.profile_by_id = profile_by_id
        self.authorize = authorize
        self.lock_path = lock_path
        self.host_id = runtime.host_id
        self.files = None

    def authorize_file_mutation(self, principal, profile):
        """The session owner marks its admitted run; reads do not use this gate."""
        self.authorize(principal, profile)
        self.require_file_mutation_available(profile)

    def require_file_mutation_available(self, profile):
        """Check durable mutation ownership after the caller authorizes the profile."""
        with self.ledger.database.read() as db:
            busy = db.execute(
                "SELECT 1 FROM browser_runs WHERE profile_id = ? "
                "AND automation_session_id IS NOT NULL "
                "AND status NOT IN ('closed', 'cancelled')",
                (profile.profile_id,),
            ).fetchone()
        if busy:
            from ..files.contracts import FilesError

            raise FilesError(409, "profile_busy")

    def reserve_and_start(
        self,
        principal: PrincipalDTO,
        profiles: Sequence[ProfileRefDTO],
        *,
        wait: bool = False,
        timeout: float = 30,
    ) -> tuple[RunLaunchResult, ...]:
        if (
            type(wait) is not bool
            or type(timeout) not in (int, float)
            or not math.isfinite(timeout)
            or timeout < 0
        ):
            raise DomainError(ErrorCode.VALIDATION_ERROR)
        if isinstance(profiles, (str, bytes)) or not profiles:
            raise DomainError(ErrorCode.VALIDATION_ERROR)
        targets = _unique_profiles(profiles)
        with catalog_lock(self.lock_path):
            current_actor = principal
            current_profiles: dict[str, Profile] = {}
            refs: list[ProfileRefDTO] = []
            for ref in targets:
                if not isinstance(ref, ProfileRefDTO):
                    raise DomainError(ErrorCode.VALIDATION_ERROR)
                profile = self.profile_by_id(ref.profile_id)
                if profile.profile_id != ref.profile_id or profile.name != ref.name:
                    raise DomainError(ErrorCode.FORBIDDEN_OR_NOT_FOUND)
                current_ref = ProfileRefDTO(profile.profile_id, profile.name)
                current_actor = self.authorize(current_actor, current_ref)
                current_profiles[ref.profile_id] = profile
                refs.append(current_ref)
            admission = self.capacity.reserve(
                current_actor,
                refs,
                self.host_id,
                on_reserved=lambda connection, run: bind_personal_launch(
                    connection, run, current_actor
                ),
            )
            new_ids = {ref.profile_id: ref.run_id for ref in admission.newly_reserved}
            profile_names = {ref.profile_id: ref.name for ref in refs}

        for ref in admission.newly_reserved:
            self._prepare_and_start(
                principal, current_profiles[ref.profile_id], ref, profile_names[ref.profile_id]
            )

        deadline = time.monotonic() + float(timeout)
        results: list[RunLaunchResult] = []
        for run in admission.runs:
            ref = ProfileRefDTO(run.ref.profile_id, profile_names[run.ref.profile_id])
            state = _launch_state(run.status)
            error_code = _launch_error(run.status) if state == "failed" else None
            if ref.profile_id in new_ids:
                record = self.ledger.get(run.ref)
                if record is not None:
                    state = _launch_state(record.status)
                if wait and state == "starting":
                    remaining = max(0.0, deadline - time.monotonic())
                    ok, error = self.launcher.wait_for_launch(ref.name, remaining, run.ref.run_id)
                    record = self.ledger.get(run.ref)
                    if ok and record is not None and record.status is RunStatus.STARTING:
                        self.ledger.mark_running(run.ref)
                        record = self.ledger.get(run.ref)
                    state = _launch_state(record.status) if record is not None else "failed"
                    if state == "failed" or (not ok and error != "timeout"):
                        error_code = _launch_error(record.status if record is not None else None)
                elif state == "failed":
                    error_code = _launch_error(record.status if record is not None else None)
            results.append(
                RunLaunchResult(
                    ref.profile_id,
                    ref.name,
                    run.ref.run_id,
                    state,
                    error_code,
                )
            )
        return tuple(results)

    def reserve_automation(self, principal, profile, on_reserved) -> RunRecord:
        """Atomically reserve one new run and its lease before any runtime effect."""
        if not isinstance(profile, ProfileRefDTO) or not callable(on_reserved):
            raise DomainError(ErrorCode.VALIDATION_ERROR)
        with catalog_lock(self.lock_path):
            actor = require_service(self.authorize(principal, profile))
            current = self.profile_by_id(profile.profile_id)
            if current.profile_id != profile.profile_id or current.name != profile.name:
                raise DomainError(ErrorCode.FORBIDDEN_OR_NOT_FOUND)
            if current.engine != "camoufox":
                raise DomainError(ErrorCode.RUNTIME_INCOMPATIBLE)
            admitted = self.capacity.reserve(
                actor,
                (profile,),
                self.host_id,
                automation=True,
                on_reserved=on_reserved,
            )
            return admitted.runs[0]

    def start_reserved_automation(self, principal, ref: BrowserRunRefDTO) -> None:
        """Start only the exact reservation already committed by admission."""
        if not isinstance(ref, BrowserRunRefDTO):
            raise DomainError(ErrorCode.VALIDATION_ERROR)
        with catalog_lock(self.lock_path):
            profile = self.profile_by_id(ref.profile_id)
            current = ProfileRefDTO(profile.profile_id, profile.name)
            require_service(self.authorize(principal, current))
            run = self.ledger.get(ref)
            if run is None or not run.automation_mode:
                raise DomainError(ErrorCode.STALE_RUN)
            if run.status is not RunStatus.RESERVED:
                return
            self._require_start_owner(run, principal)
        self._prepare_and_start(principal, profile, ref, current.name)

    def _require_start_owner(self, run: RunRecord, principal: PrincipalDTO) -> None:
        if not run.automation_mode:
            self.ledger.require_available(run.ref.profile_id)
            return
        from ..storage.automation import AutomationSessionDAO

        self.ledger.require_run_owner(run)
        session = AutomationSessionDAO(self.ledger.database).active_for_profile(run.ref.profile_id)
        if (
            session is None
            or session.ref != run.ref
            or session.state != "starting"
            or session.service_id != require_service(principal).subject_id
        ):
            raise DomainError(ErrorCode.STALE_RUN)

    def _prepare_and_start(
        self, principal: PrincipalDTO, profile: Profile, ref: BrowserRunRefDTO, expected_name: str
    ) -> None:
        try:
            self.runtime.prepare_browser(profile, ref.profile_id, ref.run_id)
        except Exception:
            self.ledger.cancel_unclaimed(ref)
            self.runtime.discard_prepared(ref)
            return

        try:
            with catalog_lock(self.lock_path):
                current_profile = self.profile_by_id(ref.profile_id)
                if (
                    current_profile.profile_id != ref.profile_id
                    or current_profile.name != expected_name
                ):
                    raise DomainError(ErrorCode.FORBIDDEN_OR_NOT_FOUND)
                current_ref = ProfileRefDTO(current_profile.profile_id, current_profile.name)
                self.authorize(principal, current_ref)
                run = self.ledger.get(ref)
                if (
                    run is None
                    or run.host_id != self.host_id
                    or run.status is not RunStatus.RESERVED
                ):
                    raise DomainError(ErrorCode.STALE_RUN)
                self._require_start_owner(run, principal)
        except DomainError:
            self.ledger.cancel_unclaimed(ref)
            self.runtime.discard_prepared(ref)
            return

        # The exact child claim fences Stop and personal authority revocation. No process
        # preparation, spawn, or wait may keep the catalog admission lock held.
        try:
            started = self.launcher.start_thread(
                current_profile,
                lambda _message: None,
                on_ready=lambda: self.ledger.mark_running(ref),
                on_stop=lambda: self._launch_stopped(ref),
                run_id=ref.run_id,
                profile_id=ref.profile_id,
            )
            if not started:
                self.ledger.cancel_unclaimed(ref)
        except Exception:
            self.ledger.cancel_unclaimed(ref)
            record = self.ledger.get(ref)
            if record is not None and record.status in {
                RunStatus.STARTING,
                RunStatus.RUNNING,
            }:
                self.runtime.request_stop(ref.profile_id, ref.run_id, 1.0)
        finally:
            self.runtime.discard_prepared(ref)

    def _launch_stopped(self, ref) -> None:
        if not self.ledger.cancel_unclaimed(ref):
            self.ledger.mark_stopping(ref)

    def status(self, principal: PrincipalDTO, profile: ProfileRefDTO) -> RunStatusResult | None:
        current, run = self._current_run(principal, profile)
        if run is None:
            return None
        state = run.status.value
        if (
            self.files is not None
            and run.status is RunStatus.STOPPING
            and not self.files.quiescent(run)
        ):
            state = "recovering"
        return RunStatusResult(current.profile_id, current.name, run.ref.run_id, state)

    def stop(
        self, principal: PrincipalDTO, profile: ProfileRefDTO, *, timeout: float = 30.0
    ) -> bool:
        _, run = self._current_run(principal, profile)
        if run is not None and run.automation_mode:
            return self.stop_automation(run, timeout=timeout)
        return self._stop_local(run, timeout) if run is not None else False

    def stop_automation(self, run: RunRecord, *, timeout: float = 30.0) -> bool:
        current = self._exact_automation_run(run)
        if current.status in {RunStatus.CANCELLED, RunStatus.CLOSED}:
            return True
        self.ledger.require_run_owner(current)
        self.ledger.revoke_automation(current.ref)
        return self._stop_local(current, timeout)

    def _exact_automation_run(self, run: RunRecord) -> RunRecord:
        if not isinstance(run, RunRecord) or not run.automation_mode:
            raise DomainError(ErrorCode.STALE_RUN)
        current = self.ledger.get(run.ref)
        if (
            current is None
            or not current.automation_mode
            or (
                current.host_id,
                current.worker_id,
                current.worker_boot_id,
                current.connection_generation,
            )
            != (
                run.host_id,
                run.worker_id,
                run.worker_boot_id,
                run.connection_generation,
            )
        ):
            raise DomainError(ErrorCode.STALE_RUN)
        return current

    def _stop_local(self, run: RunRecord, timeout: float) -> bool:
        if run.status is RunStatus.RESERVED:
            with catalog_lock(self.lock_path):
                if self.ledger.cancel_unclaimed(run.ref):
                    return True
        if self.files is None:
            return self.runtime.request_stop(run.ref.profile_id, run.ref.run_id, timeout)
        if type(timeout) not in (int, float) or not math.isfinite(timeout) or timeout < 0:
            return False
        deadline = time.monotonic() + timeout
        self.files.cancel_run(run)

        def stop_browser() -> bool:
            return self.runtime.request_stop(
                run.ref.profile_id, run.ref.run_id, max(0.0, deadline - time.monotonic())
            )

        # Browser stop starts immediately; file I/O drains without catalog/DB locks.
        with concurrent.futures.ThreadPoolExecutor(max_workers=1) as executor:
            stop = executor.submit(stop_browser)
            drained = self.files.drain(
                run, timeout=min(STOP_DRAIN_SECONDS, max(0.0, deadline - time.monotonic()))
            )
            stopped = stop.result()
        if not drained:
            return False
        return stopped or stop_browser()

    def control(
        self,
        principal: PrincipalDTO,
        profile: ProfileRefDTO,
        action: str,
        params: dict[str, object] | None = None,
    ) -> object:
        _, run = self._current_run(principal, profile)
        self.ledger.require_available(profile.profile_id)
        if run is None:
            raise DomainError(ErrorCode.STALE_BROWSER_RUN)
        return self._control_local(run.ref, action, params)

    def _control_local(
        self, ref: BrowserRunRefDTO, action: str, params: dict[str, object] | None
    ) -> object:
        return self.runtime.control(ref.profile_id, ref.run_id, action, params)

    def shutdown(self, *, timeout: float = 30.0) -> None:
        self.runtime.shutdown(timeout)

    def _current_run(
        self, principal: PrincipalDTO, ref: ProfileRefDTO
    ) -> tuple[ProfileRefDTO, RunRecord | None]:
        if not isinstance(ref, ProfileRefDTO):
            raise DomainError(ErrorCode.VALIDATION_ERROR)
        with catalog_lock(self.lock_path):
            actor = self.authorize(principal, ref)
            profile = self.profile_by_id(ref.profile_id)
            if profile.profile_id != ref.profile_id or profile.name != ref.name:
                raise DomainError(ErrorCode.FORBIDDEN_OR_NOT_FOUND)
            current = ProfileRefDTO(profile.profile_id, profile.name)
            self.authorize(actor, current)
            run = next(
                (
                    item
                    for item in self.ledger.active_runs()
                    if item.ref.profile_id == ref.profile_id
                ),
                None,
            )
            return current, run


def _unique_profiles(profiles: Sequence[ProfileRefDTO]) -> tuple[ProfileRefDTO, ...]:
    unique: dict[str, ProfileRefDTO] = {}
    for profile in profiles:
        if not isinstance(profile, ProfileRefDTO):
            raise DomainError(ErrorCode.VALIDATION_ERROR)
        existing = unique.get(profile.profile_id)
        if existing is not None and existing.name != profile.name:
            raise DomainError(ErrorCode.VALIDATION_ERROR)
        unique.setdefault(profile.profile_id, profile)
    return tuple(unique.values())


def _launch_state(status: RunStatus) -> str:
    if status is RunStatus.RUNNING:
        return "running"
    if status in {RunStatus.CANCELLED, RunStatus.CLOSED, RunStatus.UNCERTAIN, RunStatus.SYNCING}:
        return "failed"
    return "starting"


def _launch_error(status: RunStatus | None) -> str:
    if status is RunStatus.UNCERTAIN:
        return "RUN_UNCERTAIN"
    if status is RunStatus.SYNCING:
        return "SYNC_FAILED"
    return "LAUNCH_FAILED"
