"""Repeated stream validation preserves changing companions without repeated scans."""

import asyncio
import os
import sys
import threading
import time
from types import SimpleNamespace

import pytest

from foxprofile_ext.files import storage
from foxprofile_ext.files.contracts import CHUNK_BYTES, FilesError
from foxprofile_ext.files.storage import Downloads
from src.api.routes.ext_files import _FileResponse

pytestmark = pytest.mark.skipif(
    not sys.platform.startswith("linux"), reason="Protected Files uses Linux FDs"
)


def _count_scans(monkeypatch, on_exit=lambda: None):
    original = os.scandir
    counts = {"scans": 0, "entries": 0}

    class Scan:
        def __init__(self, path):
            self.entries = original(path)
            counts["scans"] += 1

        def __enter__(self):
            self.entries.__enter__()
            return self

        def __exit__(self, *args):
            result = self.entries.__exit__(*args)
            on_exit()
            return result

        def __iter__(self):
            return self

        def __next__(self):
            entry = next(self.entries)
            counts["entries"] += 1
            return entry

    monkeypatch.setattr(storage.os, "scandir", Scan)
    return counts


@pytest.mark.parametrize("entries", [1, 501])
def test_unchanged_stream_discovers_companions_once(tmp_path, monkeypatch, entries):
    folder = tmp_path / "profile" / "Downloads"
    folder.mkdir(parents=True)
    name = "a" * 255
    content = b"x" * (3 * CHUNK_BYTES + 7)
    (folder / name).write_bytes(content)
    for index in range(entries - 1):
        (folder / f"other-{index}.bin").touch()

    with Downloads(folder.parent, "scope") as directory:
        counts = _count_scans(monkeypatch)
        metadata = directory.metadata(name)
        source, _ = directory.open_download(name, metadata["entry_version"])
        validations = 0

        def validate():
            nonlocal validations
            validations += 1
            directory.validate_download(name, source, metadata["entry_version"])

        operation = SimpleNamespace(
            cancel=threading.Event(),
            deadline=time.monotonic() + 20,
            check=lambda: None,
            close=source.close,
        )
        messages = []

        async def deliver():
            async def receive():
                await asyncio.Event().wait()

            async def send(message):
                messages.append(message)

            await _FileResponse(operation, source, metadata, validate)(
                {"type": "http"}, receive, send
            )

        try:
            asyncio.run(deliver())
            body = b"".join(message.get("body", b"") for message in messages)
            assert body == content and source.closed
            assert validations == 9
            assert sum(bool(message.get("body")) for message in messages) == 4
            assert counts == {"scans": 1, "entries": entries}
        finally:
            source.close()


@pytest.mark.parametrize("suffix", [".PaRt", ".cRdOwNlOaD"])
def test_companion_observation_follows_entry_changes(tmp_path, suffix):
    with Downloads(tmp_path, "scope") as directory:
        folder = tmp_path / "Downloads"
        target = folder / "Target.bin"
        target.write_bytes(b"ready")
        (folder / ("target.bin" + suffix)).touch()
        item = directory.metadata(target.name)
        with directory.open_download(target.name, item["entry_version"])[0] as source:
            directory.validate_download(target.name, source, item["entry_version"])
            before = folder.stat()
            partial = folder / (target.name + suffix)
            partial.touch()
            # Restoring mtime cannot preserve a negative observation: ctime changes.
            os.utime(folder, ns=(before.st_atime_ns, before.st_mtime_ns))
            with pytest.raises(FilesError, match="file_partial"):
                directory.validate_download(target.name, source, item["entry_version"])
            partial.unlink()
            directory.validate_download(target.name, source, item["entry_version"])
            other = folder / ("other" + suffix)
            other.touch()
            directory.validate_download(target.name, source, item["entry_version"])
            other.rename(partial)
            with pytest.raises(FilesError, match="file_partial"):
                directory.validate_download(target.name, source, item["entry_version"])
            partial.rename(other)
            directory.validate_download(target.name, source, item["entry_version"])


def test_directory_change_during_discovery_is_not_cached(tmp_path, monkeypatch):
    with Downloads(tmp_path, "scope") as directory:
        target = tmp_path / "Downloads" / "ready.bin"
        target.write_bytes(b"ready")
        changed = False

        def change_after_scan():
            nonlocal changed
            if not changed:
                changed = True
                target.with_name(target.name + ".PART").touch()

        counts = _count_scans(monkeypatch, change_after_scan)
        directory.metadata(target.name)
        with pytest.raises(FilesError, match="file_partial"):
            directory.metadata(target.name)
        assert counts["scans"] == 2


def test_companion_observation_is_scoped_to_name_and_open_context(tmp_path, monkeypatch):
    directory = Downloads(tmp_path, "scope")
    with directory:
        folder = tmp_path / "Downloads"
        (folder / "ready.bin").write_bytes(b"ready")
        (folder / "busy.bin").write_bytes(b"busy")
        (folder / "busy.bin.PART").touch()
        counts = _count_scans(monkeypatch)
        directory.metadata("ready.bin")
        directory.metadata("ready.bin")
        assert counts["scans"] == 1
        with pytest.raises(FilesError, match="file_partial"):
            directory.metadata("busy.bin")
        directory.metadata("ready.bin")
        before = counts["scans"]
    with directory:
        directory.metadata("ready.bin")
        assert counts["scans"] == before + 1


def test_warm_companion_observation_keeps_cancel_and_source_checks(tmp_path):
    cancelled = False

    def check():
        if cancelled:
            raise FilesError(409, "stale_run")

    with Downloads(tmp_path, "scope", check=check) as directory:
        target = tmp_path / "Downloads" / "ready.bin"
        target.write_bytes(b"ready")
        item = directory.metadata(target.name)
        with directory.open_download(target.name, item["entry_version"])[0] as source:
            cancelled = True
            with pytest.raises(FilesError, match="stale_run"):
                directory.validate_download(target.name, source, item["entry_version"])
            cancelled = False
            target.write_bytes(b"changed")
            with pytest.raises(FilesError, match="stale_entry"):
                directory.validate_download(target.name, source, item["entry_version"])


def test_warm_companion_observation_keeps_directory_pin_checks(tmp_path):
    with Downloads(tmp_path, "scope") as directory:
        folder = tmp_path / "Downloads"
        target = folder / "ready.bin"
        target.write_bytes(b"ready")
        item = directory.metadata(target.name)
        with directory.open_download(target.name, item["entry_version"])[0] as source:
            folder.rename(tmp_path / "replaced")
            folder.mkdir()
            with pytest.raises(FilesError, match="files_unavailable"):
                directory.validate_download(target.name, source, item["entry_version"])
