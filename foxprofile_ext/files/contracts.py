"""Small shared contracts for bounded profile file operations."""

from __future__ import annotations

import base64
import hashlib
import json
from dataclasses import dataclass

MAX_UPLOAD_BYTES = 100 * 1024 * 1024
MAX_PROFILE_UPLOAD_BYTES = 256 * 1024 * 1024
MAX_DOWNLOAD_BYTES = 2 * 1024 * 1024 * 1024
MAX_MASTER_STAGING_BYTES = 2 * 1024 * 1024 * 1024
MAX_METADATA_BYTES = 16 * 1024 * 1024
MAX_TRANSFERS = 4
MAX_UPLOADS_PER_PROFILE = 1
CLAIM_TTL_SECONDS = 300
CONNECT_TIMEOUT_SECONDS = 10
IDLE_TIMEOUT_SECONDS = 30
TOTAL_TIMEOUT_SECONDS = 900
STOP_DRAIN_SECONDS = 10
CHUNK_BYTES = 64 * 1024


class FilesError(Exception):
    """Public, path-free error; adapters preserve its HTTP status and code."""

    def __init__(self, status: int, code: str):
        self.status = status
        self.status_code = status
        self.code = code
        super().__init__(code)


def fingerprint(value: object) -> str:
    payload = json.dumps(value, ensure_ascii=True, separators=(",", ":")).encode("ascii")
    return "v1." + base64.urlsafe_b64encode(hashlib.sha256(payload).digest()).decode().rstrip("=")


@dataclass(frozen=True, slots=True)
class FilesOwner:
    profile_id: str
    run_id: str
    worker_id: str | None = None
    worker_boot_id: str | None = None
    connection_generation: int | None = None

    @property
    def run_scope(self) -> str:
        values = [self.profile_id, self.run_id]
        if self.worker_id is not None:
            values.extend([self.worker_id, self.worker_boot_id, self.connection_generation])
        return fingerprint(values)

    @classmethod
    def from_run(cls, run) -> FilesOwner:
        return cls(
            run.ref.profile_id,
            run.ref.run_id,
            run.worker_id,
            run.worker_boot_id,
            run.connection_generation,
        )


def public_limits() -> dict[str, int]:
    return {
        "max_upload_bytes": MAX_UPLOAD_BYTES,
        "max_profile_upload_bytes": MAX_PROFILE_UPLOAD_BYTES,
        "max_download_bytes": MAX_DOWNLOAD_BYTES,
        "max_master_staging_bytes": MAX_MASTER_STAGING_BYTES,
        "max_transfers": MAX_TRANSFERS,
        "max_uploads_per_profile": MAX_UPLOADS_PER_PROFILE,
    }
