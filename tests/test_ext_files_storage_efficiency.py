"""Bounded storage work counts and publication-boundary regressions."""

from __future__ import annotations

import contextlib
import os
import stat
import sys
import tempfile
from pathlib import Path

import pytest

from foxprofile_ext.files import storage
from foxprofile_ext.files.contracts import FilesError
from foxprofile_ext.files.storage import Downloads

pytestmark = pytest.mark.skipif(
    not sys.platform.startswith("linux"), reason="Protected Files uses Linux FDs"
)


def _stage(directory, named):
    if named:
        fd = os.open(directory / "stage", os.O_RDWR | os.O_CREAT | os.O_EXCL | os.O_CLOEXEC, 0o600)
    else:
        fd = os.open(directory, os.O_TMPFILE | os.O_RDWR | os.O_CLOEXEC, 0o600)
    return os.fdopen(fd, "w+b")


@pytest.mark.parametrize("count", [2, 1000])
def test_listing_root_traversals_do_not_grow_with_entries(tmp_path, monkeypatch, count):
    profile = tmp_path / "nested" / "profile"
    folder = profile / "Downloads"
    folder.mkdir(parents=True)
    names = [f"entry-{index:04d}.txt" for index in range(count)]
    for name in names:
        (folder / name).write_bytes(b"x")
    with Downloads(profile, "scope") as downloads:
        original = storage._open_absolute_directory
        traversals = 0

        def counted(path):
            nonlocal traversals
            traversals += 1
            return original(path)

        monkeypatch.setattr(storage, "_open_absolute_directory", counted)
        items = downloads.list_items()
        assert [item["name"] for item in items] == names
        assert all(item["size_bytes"] == 1 for item in items)
        assert traversals == 3


@pytest.mark.parametrize("component", ["profile", "Downloads"])
def test_listing_rejects_directory_replacement_after_last_open(tmp_path, monkeypatch, component):
    profile = tmp_path / "profile"
    folder = profile / "Downloads"
    folder.mkdir(parents=True)
    names = {f"entry-{index}.txt" for index in range(3)}
    for name in names:
        (folder / name).write_bytes(b"x")
    with Downloads(profile, "scope") as downloads:
        original_open = os.open
        opened = []

        def replace_after_last_open(name, *args, **kwargs):
            fd = original_open(name, *args, **kwargs)
            if name in names and kwargs.get("dir_fd") == downloads._directory_fd:
                opened.append(fd)
                if len(opened) == len(names):
                    changed = profile if component == "profile" else folder
                    changed.rename(changed.with_name(changed.name + "-old"))
                    folder.mkdir(parents=True)
            return fd

        monkeypatch.setattr(os, "open", replace_after_last_open)
        with pytest.raises(FilesError, match="files_unavailable"):
            downloads.list_items()
        assert len(opened) == len(names)
        for fd in opened:
            with pytest.raises(OSError):
                os.fstat(fd)


@pytest.mark.parametrize("named", [False, True])
def test_publish_quota_scans_keep_only_copy_preflight_and_locked_admission(
    tmp_path, monkeypatch, named
):
    profile = tmp_path / "profile"
    folder = profile / "Downloads"
    folder.mkdir(parents=True)
    for index in range(1000):
        (folder / f"entry-{index:04d}").write_bytes(b"x")
    with _stage(tmp_path, named) as stage, Downloads(profile, "scope") as downloads:
        stage.write(b"new bytes")
        stage.flush()
        source = os.fstat(stage.fileno())
        quota = downloads._check_quota
        mutation_lock = downloads._mutation_lock
        scans = []
        locked = False

        def counted_quota(size):
            scans.append((size, locked))
            return quota(size)

        @contextlib.contextmanager
        def counted_lock(authorize=None):
            nonlocal locked
            with mutation_lock(authorize):
                locked = True
                try:
                    yield
                finally:
                    locked = False

        monkeypatch.setattr(downloads, "_check_quota", counted_quota)
        monkeypatch.setattr(downloads, "_mutation_lock", counted_lock)
        downloads.publish("new.txt", stage, authorize=lambda: None)
        assert scans == ([(9, False), (9, True)] if named else [(9, True)])
        target = folder / "new.txt"
        assert target.read_bytes() == b"new bytes"
        assert stat.S_IMODE(target.stat().st_mode) == 0o600
        assert (target.stat().st_ino == source.st_ino) == (not named)


@pytest.mark.parametrize("cross_filesystem", [False, True])
def test_copy_quota_overflow_is_rejected_before_copy_io(tmp_path, monkeypatch, cross_filesystem):
    profile = tmp_path / "profile"
    profile.mkdir()
    with contextlib.ExitStack() as stack:
        stage_directory = tmp_path
        if cross_filesystem:
            shared = Path("/dev/shm")
            if not shared.is_dir() or shared.stat().st_dev == tmp_path.stat().st_dev:
                pytest.skip("No separate staging filesystem available")
            stage_directory = Path(stack.enter_context(tempfile.TemporaryDirectory(dir=shared)))
        stage = stack.enter_context(_stage(stage_directory, named=not cross_filesystem))
        downloads = stack.enter_context(Downloads(profile, "scope"))
        (profile / "Downloads" / "existing.bin").write_bytes(b"full")
        stage.write(b"x")
        monkeypatch.setattr(storage, "MAX_PROFILE_UPLOAD_BYTES", 4)
        monkeypatch.setattr(
            downloads,
            "_publish_copy",
            lambda *_: pytest.fail("Copy started before quota admission"),
        )
        with pytest.raises(FilesError, match="folder_quota"):
            downloads.publish("new.bin", stage, authorize=lambda: None)
        assert not (profile / "Downloads" / "new.bin").exists()


@pytest.mark.parametrize("named", [False, True])
@pytest.mark.parametrize("scenario", ["success", "collision", "partial", "quota", "authorization"])
def test_publication_commit_checks_match_for_linked_and_copied_stages(
    tmp_path, monkeypatch, named, scenario
):
    profile = tmp_path / "profile"
    profile.mkdir()
    target = profile / "Downloads" / "result.bin"
    with _stage(tmp_path, named) as stage, Downloads(profile, "scope") as downloads:
        stage.write(b"file")
        mutation_lock = downloads._mutation_lock
        revoked = False

        @contextlib.contextmanager
        def change_at_commit(authorize=None):
            nonlocal revoked
            with mutation_lock(authorize):
                if scenario == "collision":
                    target.write_bytes(b"existing")
                elif scenario == "partial":
                    target.with_name("result.bin.part").write_bytes(b"partial")
                elif scenario == "quota":
                    target.with_name("existing.bin").write_bytes(b"full")
                elif scenario == "authorization":
                    revoked = True
                yield

        monkeypatch.setattr(downloads, "_mutation_lock", change_at_commit)
        monkeypatch.setattr(storage, "MAX_PROFILE_UPLOAD_BYTES", 4)
        if scenario == "success":
            metadata = downloads.publish(target.name, stage, authorize=lambda: not revoked)
            stage.close()
            if named:
                (tmp_path / "stage").unlink()
            assert target.read_bytes() == b"file"
            assert downloads.metadata(target.name)["entry_version"] == metadata["entry_version"]
        else:
            expected = {
                "collision": "file_exists",
                "partial": "file_partial",
                "quota": "folder_quota",
                "authorization": "stale_run",
            }
            with pytest.raises(FilesError, match=expected[scenario]):
                downloads.publish(target.name, stage, authorize=lambda: not revoked)
            if scenario == "collision":
                assert target.read_bytes() == b"existing"
            else:
                assert not target.exists()


@pytest.mark.parametrize("named", [False, True])
def test_late_link_collision_preserves_existing_file_and_error_code(tmp_path, monkeypatch, named):
    profile = tmp_path / "profile"
    profile.mkdir()
    target = profile / "Downloads" / "result.bin"
    with _stage(tmp_path, named) as stage, Downloads(profile, "scope") as downloads:
        stage.write(b"upload")
        link = storage._call_linkat

        def concurrent_create(source_fd, directory_fd, name):
            target.write_bytes(b"concurrent")
            link(source_fd, directory_fd, name)

        monkeypatch.setattr(storage, "_call_linkat", concurrent_create)
        with pytest.raises(FilesError, match="file_exists"):
            downloads.publish(target.name, stage, authorize=lambda: None)
        assert target.read_bytes() == b"concurrent"
        assert list(target.parent.iterdir()) == [target]
