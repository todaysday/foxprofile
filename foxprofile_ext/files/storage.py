"""Descriptor-rooted storage for one active profile's flat Downloads folder."""

from __future__ import annotations

import contextlib
import ctypes
import errno
import json
import os
import stat
import time
import unicodedata
from collections.abc import Callable
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import BinaryIO

try:
    import fcntl
except ImportError:  # Protected Files storage is Linux-only; keep legacy imports portable.
    fcntl = None

from .contracts import (
    CHUNK_BYTES,
    MAX_DOWNLOAD_BYTES,
    MAX_METADATA_BYTES,
    MAX_PROFILE_UPLOAD_BYTES,
    MAX_UPLOAD_BYTES,
    TOTAL_TIMEOUT_SECONDS,
    FilesError,
    fingerprint,
)

_DIRECTORY_FLAGS = (
    os.O_RDONLY
    | getattr(os, "O_DIRECTORY", 0)
    | getattr(os, "O_CLOEXEC", 0)
    | getattr(os, "O_NOFOLLOW", 0)
)
_FILE_FLAGS = (
    os.O_RDONLY
    | getattr(os, "O_CLOEXEC", 0)
    | getattr(os, "O_NOFOLLOW", 0)
    | getattr(os, "O_NONBLOCK", 0)
)
_AT_EMPTY_PATH = 0x1000
_PARTIAL_SUFFIXES = (".part", ".crdownload")
_RESERVED_PREFIX = ".foxprofile-files-"
_MAX_NAME_BYTES = 255


def validate_name(name: object) -> str:
    """Require one ordinary UTF-8 basename; no path parsing or normalization."""
    if not isinstance(name, str) or not name:
        raise FilesError(400, "invalid_name")
    try:
        encoded = name.encode("utf-8", errors="strict")
    except UnicodeEncodeError as error:
        raise FilesError(400, "invalid_name") from error
    if (
        len(encoded) > _MAX_NAME_BYTES
        or name in {".", ".."}
        or "/" in name
        or "\\" in name
        or name.startswith(_RESERVED_PREFIX)
        or _has_partial_suffix(name)
        or any(unicodedata.category(char) == "Cc" for char in name)
    ):
        raise FilesError(400, "invalid_name")
    return name


def _has_partial_suffix(name: str) -> bool:
    return _partial_base(name) is not None


def _partial_base(name: str) -> str | None:
    lowered = name.lower()
    for suffix in _PARTIAL_SUFFIXES:
        if lowered.endswith(suffix):
            return name[: -len(suffix)]
    return None


def _open_absolute_directory(path: Path) -> int:
    if not path.is_absolute() or len(path.parts) < 2 or ".." in path.parts:
        raise OSError(errno.EINVAL, "profile root must be an absolute directory")
    fd = os.open("/", _DIRECTORY_FLAGS)
    try:
        for part in path.parts[1:]:
            if part in {"", ".", ".."}:
                raise OSError(errno.EINVAL, "invalid profile root")
            next_fd = os.open(part, _DIRECTORY_FLAGS, dir_fd=fd)
            os.close(fd)
            fd = next_fd
        return fd
    except BaseException:
        os.close(fd)
        raise


def _same_file(left: os.stat_result, right: os.stat_result, *, content: bool = False) -> bool:
    identity = (left.st_dev, left.st_ino) == (right.st_dev, right.st_ino)
    if not content:
        return identity
    return identity and (left.st_size, left.st_mtime_ns, left.st_ctime_ns) == (
        right.st_size,
        right.st_mtime_ns,
        right.st_ctime_ns,
    )


def _storage_error(error: OSError) -> FilesError:
    if error.errno in {errno.ENOSPC, getattr(errno, "EDQUOT", errno.ENOSPC)}:
        return FilesError(507, "insufficient_storage")
    return FilesError(503, "files_unavailable")


def _call_linkat(source_fd: int, directory_fd: int, name: str) -> None:
    linkat = getattr(ctypes.CDLL(None, use_errno=True), "linkat", None)
    if linkat is None:
        raise OSError(errno.ENOSYS, "linkat is unavailable")
    linkat.argtypes = [
        ctypes.c_int,
        ctypes.c_char_p,
        ctypes.c_int,
        ctypes.c_char_p,
        ctypes.c_int,
    ]
    linkat.restype = ctypes.c_int
    ctypes.set_errno(0)
    result = linkat(
        source_fd,
        b"",
        directory_fd,
        name.encode("utf-8"),
        _AT_EMPTY_PATH,
    )
    if result != 0:
        code = ctypes.get_errno() or errno.EIO
        raise OSError(code, os.strerror(code))


def _modified_at(info: os.stat_result) -> str:
    return datetime.fromtimestamp(info.st_mtime, timezone.utc).isoformat().replace("+00:00", "Z")


def _entry_version(run_scope: str, info: os.stat_result) -> str:
    return fingerprint(
        [run_scope, info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns]
    )


def _metadata(name: str, run_scope: str, info: os.stat_result) -> dict:
    return {
        "name": name,
        "size_bytes": info.st_size,
        "modified_at": _modified_at(info),
        "entry_version": _entry_version(run_scope, info),
    }


class Downloads:
    """Pin profile root and its Downloads child for one file operation scope."""

    def __init__(self, root: Path, run_scope: str, *, check: Callable[[], object] | None = None):
        self.root = Path(root)
        self.run_scope = run_scope
        self._check = check
        self._root_fd: int | None = None
        self._directory_fd: int | None = None
        self._root_identity: tuple[int, int] | None = None
        self._directory_identity: tuple[int, int] | None = None

    def __enter__(self) -> Downloads:
        if self._root_fd is not None:
            raise RuntimeError("Downloads context is already open")
        try:
            self._root_fd = _open_absolute_directory(self.root)
            root_stat = os.fstat(self._root_fd)
            if not stat.S_ISDIR(root_stat.st_mode):
                raise OSError(errno.ENOTDIR, "profile root is not a directory")
            self._root_identity = (root_stat.st_dev, root_stat.st_ino)
            with contextlib.suppress(FileExistsError):
                os.mkdir("Downloads", mode=0o700, dir_fd=self._root_fd)
            self._directory_fd = os.open("Downloads", _DIRECTORY_FLAGS, dir_fd=self._root_fd)
            directory_stat = os.fstat(self._directory_fd)
            if not stat.S_ISDIR(directory_stat.st_mode):
                raise OSError(errno.ENOTDIR, "Downloads is not a directory")
            self._directory_identity = (directory_stat.st_dev, directory_stat.st_ino)
            self._verify_pinned()
            return self
        except BaseException as error:
            self.close()
            if isinstance(error, OSError):
                raise _storage_error(error) from error
            raise

    def __exit__(self, *_exc: object) -> None:
        self.close()

    def close(self) -> None:
        errors = []
        for attr in ("_directory_fd", "_root_fd"):
            fd = getattr(self, attr)
            if fd is None:
                continue
            try:
                os.close(fd)
            except OSError as error:
                if error.errno == errno.EBADF:
                    setattr(self, attr, None)
                else:
                    errors.append(error)
            else:
                setattr(self, attr, None)
        if self._directory_fd is None:
            self._directory_identity = None
        if self._root_fd is None:
            self._root_identity = None
        if errors:
            raise _storage_error(errors[0]) from errors[0]

    @contextmanager
    def _mutation_lock(self, authorize: Callable[[], object] | None = None):
        _root_fd, directory_fd = self._require_open()
        if fcntl is None:
            raise FilesError(503, "files_unavailable")
        deadline = time.monotonic() + TOTAL_TIMEOUT_SECONDS
        while True:
            self._check_progress()
            if authorize is not None:
                self._authorize(authorize)
            if time.monotonic() >= deadline:
                raise FilesError(504, "transfer_timeout")
            try:
                fcntl.flock(directory_fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except OSError as error:
                if error.errno not in {errno.EAGAIN, errno.EACCES}:
                    raise _storage_error(error) from error
            time.sleep(0.05)
        try:
            yield
        finally:
            try:
                fcntl.flock(directory_fd, fcntl.LOCK_UN)
            except OSError as error:
                raise _storage_error(error) from error

    def _require_open(self) -> tuple[int, int]:
        if self._root_fd is None or self._directory_fd is None:
            raise RuntimeError("Downloads context is not open")
        self._check_progress()
        self._verify_pinned()
        return self._root_fd, self._directory_fd

    def _check_progress(self) -> None:
        if self._check is not None:
            self._check()

    def _verify_pinned(self) -> None:
        if self._root_fd is None or self._directory_fd is None:
            raise RuntimeError("Downloads context is not open")
        try:
            current_root_fd = _open_absolute_directory(self.root)
            try:
                root_stat = os.fstat(self._root_fd)
                current_root_stat = os.fstat(current_root_fd)
                if not _same_file(root_stat, current_root_stat):
                    raise OSError(errno.ESTALE, "profile root changed")
            finally:
                os.close(current_root_fd)

            entry_stat = os.stat("Downloads", dir_fd=self._root_fd, follow_symlinks=False)
            directory_stat = os.fstat(self._directory_fd)
            if (
                not stat.S_ISDIR(entry_stat.st_mode)
                or not stat.S_ISDIR(directory_stat.st_mode)
                or not _same_file(entry_stat, directory_stat)
            ):
                raise OSError(errno.ESTALE, "Downloads directory changed")
        except OSError as error:
            raise FilesError(409, "files_unavailable") from error

    def _stat_name(self, name: str) -> os.stat_result | None:
        _root_fd, directory_fd = self._require_open()
        try:
            return os.stat(name, dir_fd=directory_fd, follow_symlinks=False)
        except FileNotFoundError:
            return None
        except OSError as error:
            raise _storage_error(error) from error

    def _is_partial_or_companion(self, name: str) -> bool:
        if _has_partial_suffix(name):
            return True
        _root_fd, directory_fd = self._require_open()
        try:
            with os.scandir(directory_fd) as entries:
                for entry in entries:
                    self._check_progress()
                    if _partial_base(entry.name) == name:
                        return True
        except OSError as error:
            raise _storage_error(error) from error
        return False

    def _open_regular(self, name: str) -> tuple[int, os.stat_result]:
        _root_fd, directory_fd = self._require_open()
        try:
            before = os.stat(name, dir_fd=directory_fd, follow_symlinks=False)
        except FileNotFoundError as error:
            raise FilesError(404, "file_not_found") from error
        except OSError as error:
            raise _storage_error(error) from error
        if not stat.S_ISREG(before.st_mode):
            raise FilesError(404, "file_not_found")
        try:
            fd = os.open(name, _FILE_FLAGS, dir_fd=directory_fd)
        except FileNotFoundError as error:
            raise FilesError(404, "file_not_found") from error
        except OSError as error:
            if error.errno == errno.ELOOP:
                raise FilesError(404, "file_not_found") from error
            raise _storage_error(error) from error
        try:
            after = os.fstat(fd)
            try:
                named_after = os.stat(name, dir_fd=directory_fd, follow_symlinks=False)
            except FileNotFoundError as error:
                raise FilesError(412, "stale_entry") from error
            if not stat.S_ISREG(after.st_mode) or not _same_file(before, after, content=True):
                raise FilesError(412, "stale_entry")
            if not stat.S_ISREG(named_after.st_mode) or not _same_file(after, named_after):
                raise FilesError(412, "stale_entry")
            return fd, after
        except BaseException:
            os.close(fd)
            raise

    def _partial_names(self) -> set[str]:
        _root_fd, directory_fd = self._require_open()
        partials: set[str] = set()
        size = 0
        try:
            with os.scandir(directory_fd) as entries:
                for entry in entries:
                    self._check_progress()
                    name = entry.name
                    base = _partial_base(name)
                    if base is not None:
                        partials.add(name)
                        if base:
                            partials.add(base)
                        size += len(os.fsencode(name))
                        if size > MAX_METADATA_BYTES:
                            raise FilesError(413, "folder_too_large")
        except OSError as error:
            raise _storage_error(error) from error
        return partials

    def list_items(self) -> list[dict]:
        _root_fd, directory_fd = self._require_open()
        partials = self._partial_names()
        items: list[dict] = []
        used = 0
        try:
            with os.scandir(directory_fd) as entries:
                for entry in entries:
                    self._check_progress()
                    name = entry.name
                    if name in partials:
                        continue
                    try:
                        validate_name(name)
                    except FilesError:
                        continue
                    try:
                        info = entry.stat(follow_symlinks=False)
                    except FileNotFoundError:
                        continue
                    except OSError as error:
                        raise _storage_error(error) from error
                    if not stat.S_ISREG(info.st_mode):
                        continue
                    try:
                        fd, opened = self._open_regular(name)
                    except FilesError as error:
                        if error.code in {"file_not_found", "stale_entry"}:
                            continue
                        raise
                    else:
                        os.close(fd)
                    if not _same_file(info, opened, content=True):
                        continue
                    item = _metadata(name, self.run_scope, opened)
                    serialized_size = len(
                        json.dumps(item, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
                    )
                    used += serialized_size + 1
                    if used > MAX_METADATA_BYTES - 512:
                        raise FilesError(413, "folder_too_large")
                    items.append(item)
        except FilesError:
            raise
        except OSError as error:
            raise _storage_error(error) from error
        self._verify_pinned()
        items.sort(key=lambda item: item["name"].encode("utf-8"))
        return items

    def metadata(self, name: str) -> dict:
        if isinstance(name, str) and _has_partial_suffix(name):
            raise FilesError(409, "file_partial")
        validate_name(name)
        if self._is_partial_or_companion(name):
            raise FilesError(409, "file_partial")
        fd, info = self._open_regular(name)
        os.close(fd)
        return _metadata(name, self.run_scope, info)

    def open_download(self, name: str, entry_version: str) -> tuple[BinaryIO, dict]:
        if isinstance(name, str) and _has_partial_suffix(name):
            raise FilesError(409, "file_partial")
        validate_name(name)
        if self._is_partial_or_companion(name):
            raise FilesError(409, "file_partial")
        fd, info = self._open_regular(name)
        try:
            if info.st_size > MAX_DOWNLOAD_BYTES:
                raise FilesError(413, "download_too_large")
            metadata = _metadata(name, self.run_scope, info)
            if metadata["entry_version"] != entry_version:
                raise FilesError(412, "stale_entry")
            self._verify_pinned()
            source = os.fdopen(fd, "rb", closefd=True)
            fd = -1
            return source, metadata
        finally:
            if fd >= 0:
                os.close(fd)

    def validate_download(self, name: str, source: BinaryIO, entry_version: str) -> None:
        if isinstance(name, str) and _has_partial_suffix(name):
            raise FilesError(409, "file_partial")
        validate_name(name)
        if self._is_partial_or_companion(name):
            raise FilesError(409, "file_partial")
        try:
            source_fd = source.fileno()
            source_stat = os.fstat(source_fd)
        except (AttributeError, OSError, ValueError) as error:
            raise FilesError(400, "invalid_source") from error
        if not stat.S_ISREG(source_stat.st_mode):
            raise FilesError(400, "invalid_source")
        if _entry_version(self.run_scope, source_stat) != entry_version:
            raise FilesError(412, "stale_entry")
        named = self._stat_name(name)
        if (
            named is None
            or not stat.S_ISREG(named.st_mode)
            or not _same_file(source_stat, named, content=True)
        ):
            raise FilesError(412, "stale_entry")
        self._verify_pinned()

    def delete(
        self,
        name: str,
        entry_version: str,
        *,
        authorize: Callable[[], object] | None = None,
    ) -> None:
        if isinstance(name, str) and _has_partial_suffix(name):
            raise FilesError(409, "file_partial")
        validate_name(name)
        with self._mutation_lock(authorize):
            if authorize is not None:
                self._authorize(authorize)
            if self._is_partial_or_companion(name):
                raise FilesError(409, "file_partial")
            fd, info = self._open_regular(name)
            try:
                if _entry_version(self.run_scope, info) != entry_version:
                    raise FilesError(412, "stale_entry")
                _root_fd, directory_fd = self._require_open()
                current = self._stat_name(name)
                if current is None or not _same_file(info, current, content=True):
                    raise FilesError(412, "stale_entry")
                if authorize is not None:
                    self._authorize(authorize)
                self._verify_pinned()
                os.unlink(name, dir_fd=directory_fd)
                os.fsync(directory_fd)
            except FileNotFoundError as error:
                raise FilesError(412, "stale_entry") from error
            except OSError as error:
                raise _storage_error(error) from error
            finally:
                os.close(fd)

    def publish(
        self,
        name: str,
        stage_file: BinaryIO,
        *,
        authorize: Callable[[], object],
    ) -> dict:
        validate_name(name)
        if not callable(authorize):
            raise TypeError("authorize must be callable")
        self._require_open()
        if self._is_partial_or_companion(name):
            raise FilesError(409, "file_partial")
        try:
            source_fd = stage_file.fileno()
        except (AttributeError, OSError, ValueError) as error:
            raise FilesError(400, "invalid_source") from error
        try:
            stage_file.flush()
            os.fsync(source_fd)
            source_stat = os.fstat(source_fd)
        except (AttributeError, OSError, ValueError) as error:
            if isinstance(error, OSError):
                raise _storage_error(error) from error
            raise FilesError(400, "invalid_source") from error
        if not stat.S_ISREG(source_stat.st_mode) or source_stat.st_size < 0:
            raise FilesError(400, "invalid_source")
        if source_stat.st_size > MAX_UPLOAD_BYTES:
            raise FilesError(413, "upload_too_large")
        if stat.S_IMODE(source_stat.st_mode) & 0o077:
            raise FilesError(400, "invalid_source")
        if source_stat.st_nlink > 1:
            raise FilesError(400, "invalid_source")
        _root_fd, directory_fd = self._require_open()
        directory_stat = os.fstat(directory_fd)
        if not self._target_available(name):
            raise FilesError(409, "file_exists")
        self._check_quota(source_stat.st_size)
        self._authorize(authorize)
        try:
            if source_stat.st_dev == directory_stat.st_dev and source_stat.st_nlink == 0:
                try:
                    self._publish_link(source_fd, name, authorize)
                except OSError as error:
                    if error.errno == errno.EEXIST:
                        raise FilesError(409, "file_exists") from error
                    raise _storage_error(error) from error
            else:
                self._publish_copy(source_fd, source_stat, name, authorize)
        except FilesError:
            raise
        except OSError as error:
            raise _storage_error(error) from error
        self._verify_pinned()
        return self.metadata(name)

    def _target_available(self, name: str) -> bool:
        return self._stat_name(name) is None

    def _check_quota(self, upload_size: int) -> None:
        _root_fd, directory_fd = self._require_open()
        total = 0
        try:
            with os.scandir(directory_fd) as entries:
                for entry in entries:
                    self._check_progress()
                    try:
                        info = entry.stat(follow_symlinks=False)
                    except FileNotFoundError:
                        continue
                    except OSError as error:
                        raise _storage_error(error) from error
                    if stat.S_ISREG(info.st_mode):
                        total += info.st_size
                        if total + upload_size > MAX_PROFILE_UPLOAD_BYTES:
                            raise FilesError(413, "folder_quota")
        except FilesError:
            raise
        except OSError as error:
            raise _storage_error(error) from error
        if total + upload_size > MAX_PROFILE_UPLOAD_BYTES:
            raise FilesError(413, "folder_quota")

    @staticmethod
    def _authorize(authorize: Callable[[], object]) -> None:
        if authorize() is False:
            raise FilesError(409, "stale_run")

    def _publish_link(self, source_fd: int, name: str, authorize: Callable[[], object]) -> None:
        with self._mutation_lock(authorize):
            _root_fd, directory_fd = self._require_open()
            self._authorize(authorize)
            if self._is_partial_or_companion(name):
                raise FilesError(409, "file_partial")
            if not self._target_available(name):
                raise FilesError(409, "file_exists")
            self._check_quota(os.fstat(source_fd).st_size)
            self._verify_pinned()
            self._authorize(authorize)
            _call_linkat(source_fd, directory_fd, name)
            try:
                os.fsync(directory_fd)
            except OSError as error:
                raise _storage_error(error) from error

    def _publish_copy(
        self,
        source_fd: int,
        initial_stat: os.stat_result,
        name: str,
        authorize: Callable[[], object],
    ) -> None:
        _root_fd, directory_fd = self._require_open()
        tmp_flag = getattr(os, "O_TMPFILE", 0)
        if not tmp_flag:
            raise FilesError(503, "files_unavailable")
        try:
            temp_fd = os.open(
                ".",
                tmp_flag | os.O_RDWR | os.O_CLOEXEC,
                0o600,
                dir_fd=directory_fd,
            )
        except OSError as error:
            raise _storage_error(error) from error
        try:
            os.fchmod(temp_fd, 0o600)
            offset = 0
            while offset < initial_stat.st_size:
                self._authorize(authorize)
                chunk = os.pread(source_fd, min(CHUNK_BYTES, initial_stat.st_size - offset), offset)
                if not chunk:
                    raise FilesError(412, "stale_entry")
                written = 0
                while written < len(chunk):
                    count = os.write(temp_fd, chunk[written:])
                    if not count:
                        raise OSError(errno.EIO, "short staging write")
                    written += count
                offset += len(chunk)
            after_stat = os.fstat(source_fd)
            if not _same_file(initial_stat, after_stat, content=True):
                raise FilesError(412, "stale_entry")
            temp_stat = os.fstat(temp_fd)
            if not stat.S_ISREG(temp_stat.st_mode) or temp_stat.st_size != initial_stat.st_size:
                raise FilesError(412, "stale_entry")
            os.fsync(temp_fd)
            with self._mutation_lock(authorize):
                self._authorize(authorize)
                if self._is_partial_or_companion(name):
                    raise FilesError(409, "file_partial")
                if not self._target_available(name):
                    raise FilesError(409, "file_exists")
                self._check_quota(initial_stat.st_size)
                self._verify_pinned()
                self._authorize(authorize)
                try:
                    _call_linkat(temp_fd, directory_fd, name)
                except OSError as error:
                    if error.errno == errno.EEXIST:
                        raise FilesError(409, "file_exists") from error
                    raise _storage_error(error) from error
                os.fsync(directory_fd)
        except OSError as error:
            raise _storage_error(error) from error
        finally:
            os.close(temp_fd)
