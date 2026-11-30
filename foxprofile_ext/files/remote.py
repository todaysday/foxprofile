"""Exact Worker commands and single-use capabilities for private HTTPS file legs."""

from __future__ import annotations

import hashlib
import json
import re
import secrets
import threading
import time
from dataclasses import dataclass, field
from urllib.parse import quote
from uuid import uuid4

from ..errors import DomainError
from .contracts import (
    CLAIM_TTL_SECONDS,
    MAX_DOWNLOAD_BYTES,
    MAX_METADATA_BYTES,
    MAX_UPLOAD_BYTES,
    STOP_DRAIN_SECONDS,
    FilesError,
    FilesOwner,
)

_DIGEST = re.compile(r"^[a-f0-9]{64}$")


@dataclass
class FileCapability:
    transfer_id: str
    actor_id: str
    owner: FilesOwner
    action: str
    name: str
    size_bytes: int
    digest: str | None
    entry_version: str | None
    run: object = field(repr=False)
    operation: object = field(repr=False)
    authorize: object = field(repr=False)
    expires_at: float
    token_hash: str = field(repr=False)
    claimed: bool = False
    revoked: bool = False
    worker_pinned: bool = True
    error: BaseException | None = field(default=None, repr=False)
    finished: threading.Event = field(default_factory=threading.Event, repr=False)


class RemoteFiles:
    """No new permit or archive grant: each leg borrows its logical operation."""

    def __init__(self, coordinator, *, clock=time.monotonic):
        self.coordinator = coordinator
        self._clock = clock
        self._lock = threading.RLock()
        self._capabilities: dict[str, FileCapability] = {}
        self._operations: dict[str, FileCapability] = {}

    @staticmethod
    def _payload(owner, actor_id, **values):
        return {"actor_id": actor_id, "run_scope": owner.run_scope, **values}

    def _check(self, run, owner, authorize, operation=None):
        if operation is not None:
            operation.check()
        if operation is None or authorize != operation.check:
            authorize()
        if FilesOwner.from_run(run) != owner:
            raise FilesError(409, "stale_run")
        self.coordinator.hub.connection_for(run)

    def _command(self, run, owner, actor_id, action, authorize, *, cancel=None, **values):
        self._check(run, owner, authorize)
        result = self.coordinator.hub.command(
            run, action, self._payload(owner, actor_id, **values), timeout=30, cancel=cancel
        )
        self._check(run, owner, authorize)
        if not isinstance(result, dict) or result.get("run_scope") != owner.run_scope:
            raise FilesError(409, "stale_run")
        if (
            len(json.dumps(result, ensure_ascii=False, separators=(",", ":")).encode())
            > MAX_METADATA_BYTES
        ):
            raise FilesError(413, "folder_too_large")
        return result

    def list(self, run, owner, actor_id, authorize, *, cancel=None):
        result = self._command(run, owner, actor_id, "files_list", authorize, cancel=cancel)
        if not isinstance(result.get("items"), list):
            raise FilesError(409, "file_unavailable")
        return result["items"]

    def metadata(self, run, owner, actor_id, name, authorize, *, cancel=None):
        return self._command(
            run, owner, actor_id, "files_metadata", authorize, cancel=cancel, name=name
        )["item"]

    def delete(self, run, owner, actor_id, name, version, authorize, *, cancel=None):
        self._command(
            run,
            owner,
            actor_id,
            "files_delete",
            authorize,
            cancel=cancel,
            name=name,
            entry_version=version,
        )

    def issue(self, run, owner, actor_id, action, name, operation, authorize, *, version=None):
        """Keep only the token hash; a claim fixes one exact HTTP operation."""
        self._check(run, owner, authorize, operation)
        size = operation.expected_size
        cap = MAX_UPLOAD_BYTES if action == "upload" else MAX_DOWNLOAD_BYTES
        if action not in {"upload", "download"} or type(size) is not int or not 0 <= size <= cap:
            raise FilesError(422, "invalid_transfer")
        digest = operation.digest if action == "upload" else None
        if action == "upload" and (not isinstance(digest, str) or not _DIGEST.fullmatch(digest)):
            raise FilesError(422, "invalid_transfer")
        token = secrets.token_urlsafe(32)
        token_hash = hashlib.sha256(token.encode("ascii")).hexdigest()
        operation.pin()
        capability = FileCapability(
            uuid4().hex,
            actor_id,
            owner,
            action,
            name,
            size,
            digest,
            version,
            run,
            operation,
            authorize,
            min(self._clock() + CLAIM_TTL_SECONDS, operation.deadline),
            token_hash,
        )
        with self._lock:
            self._capabilities[token_hash] = capability
            self._operations[capability.transfer_id] = capability
        return capability, token

    def check(self, capability):
        if capability.revoked:
            raise FilesError(409, "stale_run")
        self._check(capability.run, capability.owner, capability.authorize, capability.operation)

    def claim(self, token, transfer_id, action, headers):
        """Validate binding before atomic one-use consumption and FD ownership."""
        if not isinstance(token, str) or not 16 <= len(token) <= 512:
            raise FilesError(403, "invalid_file_capability")
        try:
            hashed = hashlib.sha256(token.encode("ascii")).hexdigest()
        except UnicodeError:
            raise FilesError(403, "invalid_file_capability") from None
        with self._lock:
            capability = self._capabilities.get(hashed)
        if capability is None:
            raise FilesError(403, "invalid_file_capability")
        owner = capability.owner
        binding = {
            "x-actor-id": capability.actor_id,
            "x-profile-id": owner.profile_id,
            "x-run-id": owner.run_id,
            "x-worker-id": owner.worker_id,
            "x-worker-boot-id": owner.worker_boot_id,
            "x-connection-generation": str(owner.connection_generation),
            "x-foxprofile-run-scope": owner.run_scope,
            "x-file-name": quote(capability.name, safe=""),
            "x-file-size": str(capability.size_bytes),
        }
        digest = headers.get("x-file-digest", "")
        if (
            capability.transfer_id != transfer_id
            or capability.action != action
            or any(headers.get(key) != value for key, value in binding.items())
            or not isinstance(digest, str)
            or not _DIGEST.fullmatch(digest)
            or (capability.digest is not None and capability.digest != digest)
        ):
            raise FilesError(403, "invalid_file_capability")
        self.check(capability)
        with self._lock:
            if (
                capability.revoked
                or capability.claimed
                or self._capabilities.get(hashed) is not capability
                or self._clock() >= capability.expires_at
            ):
                raise FilesError(403, "invalid_file_capability")
            capability.operation.pin()
            capability.claimed = True
            capability.digest = digest
        return capability

    def finish(self, capability, *, error=None):
        """Called only after the HTTP writer/reader and its file work have joined."""
        with self._lock:
            if capability.finished.is_set():
                return
            capability.error = error
            capability.finished.set()
        capability.operation.unpin()

    def _worker_done(self, capability):
        with self._lock:
            if not capability.worker_pinned:
                return
            capability.worker_pinned = False
            self._operations.pop(capability.transfer_id, None)
        capability.operation.unpin()

    def _revoke(self, capability):
        with self._lock:
            capability.revoked = True
            self._capabilities.pop(capability.token_hash, None)

    def cancel_run(self, owner):
        # Stop must start browser termination without waiting on network or SQLite.
        with self._lock:
            operations = tuple(c for c in self._operations.values() if c.owner == owner)
            for capability in operations:
                capability.operation.cancel.set()
                capability.revoked = True
                self._capabilities.pop(capability.token_hash, None)

    def prove_quiescent(self, owner):
        """Caller has accepted exact Worker Files death or host-fence evidence."""
        self.cancel_run(owner)
        with self._lock:
            operations = tuple(c for c in self._operations.values() if c.owner == owner)
        for capability in operations:
            self._worker_done(capability)

    def _cancel(self, capability):
        self._revoke(capability)
        capability.operation.cancel.set()
        try:
            result = self.coordinator.hub.command(
                capability.run,
                "files_cancel",
                self._payload(
                    capability.owner, capability.actor_id, transfer_id=capability.transfer_id
                ),
                timeout=STOP_DRAIN_SECONDS + 1,
            )
        except (DomainError, FilesError, OSError, RuntimeError):
            return
        if isinstance(result, dict) and result.get("quiescent") is True:
            self._worker_done(capability)

    def _transfer_command(self, capability, action, **payload):
        self.check(capability)
        result = self.coordinator.hub.command(
            capability.run,
            action,
            self._payload(
                capability.owner,
                capability.actor_id,
                transfer_id=capability.transfer_id,
                name=capability.name,
                size_bytes=capability.size_bytes,
                digest=capability.digest,
                entry_version=capability.entry_version,
                remaining_seconds=max(0, capability.operation.deadline - self._clock()),
                **payload,
            ),
            timeout=max(0.001, capability.operation.deadline - self._clock()),
            cancel=capability.operation.cancel,
        )
        self.check(capability)
        if not isinstance(result, dict) or result.get("run_scope") != capability.owner.run_scope:
            raise FilesError(409, "stale_run")
        return result

    def _transfer(self, run, owner, actor_id, name, operation, authorize, *, action, version=None):
        capability, token = self.issue(
            run, owner, actor_id, action, name, operation, authorize, version=version
        )
        completed = False
        try:
            result = self._transfer_command(
                capability,
                "files_" + action,
                url=f"{self.coordinator.public_url}/api/v1/workers/files/{capability.transfer_id}",
                token=token,
            )
            while not capability.finished.wait(0.1):
                self.check(capability)
            if capability.error is not None:
                raise capability.error
            if action == "upload":
                # Reauthorize after the entire outbound GET before allowing publication.
                result = self._transfer_command(capability, "files_commit")
            elif result.get("digest") != capability.digest:
                raise FilesError(412, "stale_entry")
            self.check(capability)
            item = result.get("item")
            if (
                not isinstance(item, dict)
                or item.get("name") != name
                or item.get("size_bytes") != capability.size_bytes
            ):
                raise FilesError(409, "file_unavailable")
            if action == "download" and item.get("entry_version") != version:
                raise FilesError(412, "stale_entry")
            operation.digest = capability.digest
            operation.stage.seek(0)
            completed = True
            self._worker_done(capability)
            return item
        except BaseException:
            if isinstance(capability.error, FilesError):
                raise capability.error from None
            raise
        finally:
            self._revoke(capability)
            if not completed:
                self._cancel(capability)

    def upload(self, run, owner, actor_id, name, operation, authorize):
        return self._transfer(run, owner, actor_id, name, operation, authorize, action="upload")

    def download(self, run, owner, actor_id, name, version, operation, authorize):
        return self._transfer(
            run, owner, actor_id, name, operation, authorize, action="download", version=version
        )
