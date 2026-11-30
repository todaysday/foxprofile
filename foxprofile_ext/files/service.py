"""Personal authorization, exact-run routing and filesystem/transport composition."""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from pathlib import Path

from src.utils.validation import validate_profile_name

from ..errors import DomainError, ErrorCode
from ..locking import catalog_lock
from ..policy import require_personal
from ..storage.capacity import ProcessLiveness, RunStatus
from .contracts import (
    MAX_DOWNLOAD_BYTES,
    MAX_METADATA_BYTES,
    MAX_UPLOAD_BYTES,
    FilesError,
    FilesOwner,
    public_limits,
)
from .storage import Downloads, validate_name
from .transfers import TransferManager, files_quiescent


@dataclass(frozen=True)
class FileTarget:
    actor: object
    profile: object
    run: object
    owner: FilesOwner
    root: Path | None


class ProfileFiles:
    def __init__(self, application, coordinator, data_dir, database):
        self.application = application
        self.coordinator = coordinator
        self.data_dir = Path(data_dir).resolve()
        self.transfers = TransferManager(
            database, database.path.with_name(f".{database.path.name}.files")
        )
        self.remote = None
        if hasattr(coordinator, "hub"):
            from .remote import RemoteFiles

            self.remote = RemoteFiles(coordinator)
        coordinator.files = self

    def resolve(self, principal, profile_id, scope=None, *, mutation=False):
        actor = require_personal(self.application.current_principal(principal))
        profile = self.application.resolve_profile(actor, profile_id)
        if profile.profile_id != profile_id:
            raise DomainError(ErrorCode.FORBIDDEN_OR_NOT_FOUND)
        _, run = self.coordinator._current_run(actor, profile)
        target = self._target(actor, profile, run, scope)
        if mutation:
            self.coordinator.authorize_file_mutation(actor, profile)
        return target

    def _target(self, actor, profile, run, scope):
        if run is None or run.status is not RunStatus.RUNNING:
            raise FilesError(409, "stale_run" if scope is not None else "profile_not_running")
        owner = FilesOwner.from_run(run)
        if scope is not None and scope != owner.run_scope:
            raise FilesError(409, "stale_run")
        if run.worker_id is not None:
            try:
                self.coordinator.hub.connection_for(run)
            except DomainError:
                raise FilesError(409, "stale_run") from None
            root = None
        else:
            runtime = self.coordinator.runtime
            record = runtime.registry.get(run.ref)
            if (
                run.host_id != runtime.host_id
                or run.process is None
                or record is None
                or record.descriptor.supervisor != run.process
                or runtime._probe_run(run.host_id, run.process) is not ProcessLiveness.LIVE
            ):
                raise FilesError(409, "stale_run" if scope is not None else "profile_not_running")
            if not validate_profile_name(profile.name)[0]:
                raise FilesError(409, "file_unavailable")
            root = self.data_dir / profile.name
        return FileTarget(actor, profile, run, owner, root)

    def revalidate(self, target, *, mutation=False):
        with catalog_lock(self.coordinator.lock_path):
            actor = require_personal(self.application.current_principal(target.actor))
            profile = self.application._ref_by_id_locked(actor, target.profile.profile_id)
            run = self.coordinator.ledger.get(target.run.ref)
            current = self._target(actor, profile, run, target.owner.run_scope)
            if (
                current.profile != target.profile
                or current.owner != target.owner
                or current.run.host_id != target.run.host_id
                or current.root != target.root
            ):
                raise FilesError(409, "stale_run")
            if mutation:
                self.coordinator.require_file_mutation_available(profile)
        with self.transfers.database.read() as db:
            if db.execute(
                "SELECT 1 FROM profile_file_run_barriers WHERE run_id = ?", (target.owner.run_id,)
            ).fetchone():
                raise FilesError(409, "stale_run")

    def list(self, principal, profile_id, scope=None):
        target = self.resolve(principal, profile_id, scope)
        operation = self.transfers.begin(
            target.owner, "action", 0, lambda: self.revalidate(target), staged=False
        )
        try:
            if target.root is None:
                items = self.remote.list(
                    target.run,
                    target.owner,
                    target.actor.subject_id,
                    operation.check,
                    cancel=operation.cancel,
                )
            else:
                directory = self._directory(target, operation)
                items = directory.list_items()
            operation.check()
            result = {
                "run_scope": target.owner.run_scope,
                "items": items,
                "limits": public_limits(),
            }
            size = sum(
                len(part.encode("utf-8"))
                for part in json.JSONEncoder(ensure_ascii=False).iterencode(result)
            )
            if size > MAX_METADATA_BYTES:
                raise FilesError(413, "folder_too_large")
            return result
        finally:
            operation.close()

    def begin_upload(self, principal, profile_id, name, scope, expected_size, *, cancel=None):
        target = self.resolve(principal, profile_id, self._scope(scope), mutation=True)
        validate_name(name)
        operation = self.transfers.begin(
            target.owner,
            "upload",
            expected_size,
            lambda: self.revalidate(target, mutation=True),
            cancel=cancel,
        )
        return target, operation

    def commit_upload(self, target, name, operation):
        operation.check()
        operation.stage.flush()
        os.fsync(operation.stage.fileno())
        actual = os.fstat(operation.stage.fileno()).st_size
        if actual > MAX_UPLOAD_BYTES:
            raise FilesError(413, "upload_too_large")
        if operation.expected_size is not None and actual != operation.expected_size:
            raise FilesError(400, "length_mismatch")
        operation.expected_size = actual
        operation.stage.seek(0)
        if target.root is None:
            result = self.remote.upload(
                target.run, target.owner, target.actor.subject_id, name, operation, operation.check
            )
        else:
            directory = self._directory(target, operation)
            result = directory.publish(name, operation.stage, authorize=operation.check)
        operation.check()
        return result

    def download(self, principal, profile_id, name, scope, version, *, cancel=None):
        target = self.resolve(principal, profile_id, self._scope(scope))
        validate_name(name)
        self._version(version)

        def authorize():
            if cancel is not None and cancel.is_set():
                raise FilesError(409, "stale_run")
            self.revalidate(target)

        if target.root is None:
            metadata = self.remote.metadata(
                target.run, target.owner, target.actor.subject_id, name, authorize, cancel=cancel
            )
            authorize()
            if metadata["entry_version"] != version:
                raise FilesError(412, "stale_entry")
            if metadata["size_bytes"] > MAX_DOWNLOAD_BYTES:
                raise FilesError(413, "download_too_large")
            operation = self.transfers.begin(
                target.owner, "download", metadata["size_bytes"], authorize, cancel=cancel
            )
            try:
                metadata = self.remote.download(
                    target.run,
                    target.owner,
                    target.actor.subject_id,
                    name,
                    version,
                    operation,
                    operation.check,
                )
                operation.check()
                operation.stage.seek(0)
                return operation, operation.stage, metadata, operation.check
            except BaseException:
                operation.cancel.set()
                operation.close()
                raise
        operation = self.transfers.begin(
            target.owner, "download", 0, authorize, staged=False, cancel=cancel
        )
        try:
            directory = self._directory(target, operation)
            source, metadata = directory.open_download(name, version)
            operation.own(source.close)
            if metadata["size_bytes"] > MAX_DOWNLOAD_BYTES:
                raise FilesError(413, "download_too_large")
            operation.expected_size = metadata["size_bytes"]

            def check():
                operation.check()
                directory.validate_download(name, source, version)

            check()
            return operation, source, metadata, check
        except BaseException:
            operation.close()
            raise

    def delete(self, principal, profile_id, name, scope, version):
        target = self.resolve(principal, profile_id, self._scope(scope), mutation=True)
        validate_name(name)
        self._version(version)
        operation = self.transfers.begin(
            target.owner, "action", 0, lambda: self.revalidate(target, mutation=True), staged=False
        )
        try:
            if target.root is None:
                self.remote.delete(
                    target.run,
                    target.owner,
                    target.actor.subject_id,
                    name,
                    version,
                    operation.check,
                    cancel=operation.cancel,
                )
            else:
                directory = self._directory(target, operation)
                operation.check()
                directory.delete(name, version, authorize=operation.check)
            operation.check()
        finally:
            operation.close()

    def cancel_run(self, run):
        owner = FilesOwner.from_run(run)
        self.transfers.cancel_run(owner)
        if self.remote is not None and owner.worker_id is not None:
            self.remote.cancel_run(owner)

    def drain(self, run, timeout=10):
        return self.transfers.drain(FilesOwner.from_run(run), timeout)

    def prove_worker_quiescent(self, run):
        owner = FilesOwner.from_run(run)
        self.remote.prove_quiescent(owner)
        self.transfers.recover_dead(owner, worker_quiescent=True)

    def quiescent(self, run):
        return files_quiescent(self.transfers.database, run.ref)

    def shutdown(self):
        self.transfers.shutdown()

    @staticmethod
    def _directory(target, operation):
        directory = Downloads(target.root, target.owner.run_scope, check=operation.check_cancelled)
        operation.own(directory.close)
        directory.__enter__()
        return directory

    @staticmethod
    def _scope(scope):
        if not isinstance(scope, str) or not scope:
            raise FilesError(428, "run_scope_required")
        return scope

    @staticmethod
    def _version(version):
        if not isinstance(version, str) or not version:
            raise FilesError(428, "entry_version_required")
