from __future__ import annotations

import os
import stat
import sys
import tempfile
import threading

import pytest

from foxprofile_ext.files.contracts import MAX_PROFILE_UPLOAD_BYTES, FilesError
from foxprofile_ext.files.storage import Downloads, validate_name

pytestmark = pytest.mark.skipif(
    not sys.platform.startswith("linux"), reason="protected Files uses Linux FDs"
)


def _code(code: str):
    return pytest.raises(FilesError, match=code)


def _store(profile_root, scope="run-one"):
    return Downloads(profile_root, scope)


@pytest.mark.parametrize(
    "name",
    [
        "",
        ".",
        "..",
        "../secret",
        "/etc/passwd",
        "dir\\file",
        "bad\nname",
        "x.part",
        "x.crdownload",
        ".foxprofile-files-stage",
    ],
)
def test_validate_name_rejects_paths_controls_and_reserved_partials(name):
    with _code("invalid_name"):
        validate_name(name)


def test_downloads_creates_child_and_reports_scope_bound_metadata(tmp_path):
    profile = tmp_path / "actual-profile-dir"
    profile.mkdir()
    with _store(profile, "scope-a") as downloads:
        item_path = profile / "Downloads" / "report.txt"
        item_path.write_bytes(b"native bytes")
        item_path.chmod(0o600)

        item = downloads.metadata("report.txt")
        assert item["name"] == "report.txt"
        assert item["size_bytes"] == len(b"native bytes")
        assert item["modified_at"].endswith("Z")
        assert item["entry_version"].startswith("v1.")
        assert downloads.list_items() == [item]

    with _store(profile, "scope-b") as downloads:
        changed_scope = downloads.metadata("report.txt")
    assert changed_scope["entry_version"] != item["entry_version"]


def test_profile_root_and_downloads_leaf_symlink_fail_closed(tmp_path):
    profile = tmp_path / "real-profile"
    profile.mkdir()
    (profile / "Downloads").mkdir()
    root_link = tmp_path / "profile-link"
    root_link.symlink_to(profile, target_is_directory=True)
    with _code("files_unavailable"), _store(root_link):
        pass

    (profile / "Downloads").rename(profile / "old-downloads")
    (profile / "Downloads").symlink_to(tmp_path, target_is_directory=True)
    with _code("files_unavailable"), _store(profile):
        pass


def test_leaf_swap_after_open_is_detected(tmp_path):
    profile = tmp_path / "profile"
    profile.mkdir()
    store = _store(profile)
    with store:
        old = profile / "Downloads"
        old.rename(profile / "old-downloads")
        old.symlink_to(tmp_path, target_is_directory=True)
        with _code("files_unavailable"):
            store.list_items()


def test_download_closes_unreturned_fd_when_leaf_swaps_after_open(tmp_path):
    profile = tmp_path / "profile"
    profile.mkdir()
    with _store(profile) as downloads:
        path = profile / "Downloads" / "file.bin"
        path.write_bytes(b"safe")
        path.chmod(0o600)
        version = downloads.metadata("file.bin")["entry_version"]
        original_open = downloads._open_regular
        opened_fds = []

        def open_then_swap(name):
            fd, info = original_open(name)
            opened_fds.append(fd)
            path.parent.rename(profile / "pinned-downloads")
            path.parent.symlink_to(tmp_path, target_is_directory=True)
            return fd, info

        downloads._open_regular = open_then_swap
        with _code("files_unavailable"):
            downloads.open_download("file.bin", version)
        with pytest.raises(OSError):
            os.fstat(opened_fds[0])


def test_symlink_and_special_entries_are_never_listed_or_opened(tmp_path):
    profile = tmp_path / "profile"
    profile.mkdir()
    secret = tmp_path / "secret"
    secret.write_text("outside", encoding="utf-8")
    with _store(profile) as downloads:
        root = profile / "Downloads"
        (root / "shortcut").symlink_to(secret)
        os.mkfifo(root / "pipe")
        (root / "plain").write_bytes(b"ok")
        (root / "plain").chmod(0o600)

        assert [item["name"] for item in downloads.list_items()] == ["plain"]
        with _code("file_not_found"):
            downloads.metadata("shortcut")
        with _code("file_not_found"):
            downloads.metadata("pipe")
        assert secret.read_text(encoding="utf-8") == "outside"


def test_browser_partials_and_companion_are_hidden_and_immutable(tmp_path):
    profile = tmp_path / "profile"
    profile.mkdir()
    with _store(profile) as downloads:
        root = profile / "Downloads"
        (root / "unfinished.bin.crdownload").write_bytes(b"partial")
        (root / "unfinished.bin").write_bytes(b"")
        (root / "firefox.pdf.part").write_bytes(b"partial")
        assert downloads.list_items() == []

        for name in ("unfinished.bin", "unfinished.bin.crdownload", "firefox.pdf.part"):
            with _code("file_partial"):
                downloads.metadata(name)
            with _code("file_partial"):
                downloads.delete(name, "anything")

        assert (root / "unfinished.bin.crdownload").read_bytes() == b"partial"
        assert (root / "firefox.pdf.part").read_bytes() == b"partial"


def test_download_uses_open_fd_and_detects_changed_entry(tmp_path):
    profile = tmp_path / "profile"
    profile.mkdir()
    path = profile / "Downloads" / "data.bin"
    with _store(profile) as downloads:
        path.write_bytes(b"first")
        path.chmod(0o600)
        item = downloads.metadata("data.bin")
        opened, _ = downloads.open_download("data.bin", item["entry_version"])
        try:
            path.rename(path.with_suffix(".old"))
            path.write_bytes(b"second")
            path.chmod(0o600)
            assert opened.read() == b"first"
            with _code("stale_entry"):
                downloads.validate_download("data.bin", opened, item["entry_version"])
        finally:
            opened.close()


def test_stale_download_version_and_download_cap(tmp_path):
    profile = tmp_path / "profile"
    profile.mkdir()
    path = profile / "Downloads" / "large.bin"
    with _store(profile) as downloads:
        with path.open("wb") as file:
            file.truncate(2 * 1024 * 1024 * 1024 + 1)
        path.chmod(0o600)
        metadata = downloads.metadata("large.bin")
        with _code("download_too_large"):
            downloads.open_download("large.bin", metadata["entry_version"])

        path.unlink()
        path.write_bytes(b"old")
        path.chmod(0o600)
        metadata = downloads.metadata("large.bin")
        path.write_bytes(b"changed")
        path.chmod(0o600)
        with _code("stale_entry"):
            downloads.open_download("large.bin", metadata["entry_version"])


def test_publish_anonymous_same_filesystem_stage_without_copy(tmp_path):
    profile = tmp_path / "profile"
    profile.mkdir()
    directory_fd = os.open(tmp_path, os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC)
    try:
        stage_fd = os.open(
            ".",
            os.O_TMPFILE | os.O_RDWR | os.O_CLOEXEC,
            0o600,
            dir_fd=directory_fd,
        )
    finally:
        os.close(directory_fd)
    with os.fdopen(stage_fd, "w+b") as stage:
        stage.write(b"upload bytes")
        stage.flush()
        assert os.fstat(stage.fileno()).st_nlink == 0
        source_inode = os.fstat(stage.fileno()).st_ino

        with _store(profile) as downloads:
            result = downloads.publish("upload.bin", stage, authorize=lambda: None)
            target = profile / "Downloads" / "upload.bin"
            target_stat = target.stat()
            assert target_stat.st_ino == source_inode
            assert stat.S_IMODE(target_stat.st_mode) == 0o600
            with downloads.open_download("upload.bin", result["entry_version"])[0] as opened:
                assert opened.read() == b"upload bytes"


def test_publish_named_stage_returns_version_stable_after_stage_cleanup(tmp_path):
    profile = tmp_path / "profile"
    profile.mkdir()
    stage_path = tmp_path / "private-stage"
    with stage_path.open("w+b") as stage:
        stage.write(b"complete upload")
        stage.flush()
        os.fchmod(stage.fileno(), 0o600)
        with _store(profile) as downloads:
            result = downloads.publish("complete.bin", stage, authorize=lambda: None)
        # Closing and unlinking caller-owned staging must not mutate the published inode.
    stage_path.unlink()
    with _store(profile) as downloads:
        opened, metadata = downloads.open_download("complete.bin", result["entry_version"])
        with opened:
            assert opened.read() == b"complete upload"
        assert metadata["entry_version"] == result["entry_version"]
    assert (profile / "Downloads" / "complete.bin").read_bytes() == b"complete upload"


def test_publish_is_no_clobber_and_preserves_existing_bytes(tmp_path):
    profile = tmp_path / "profile"
    profile.mkdir()
    existing = profile / "Downloads" / "same.bin"
    existing.parent.mkdir()
    existing.write_bytes(b"existing")
    existing.chmod(0o600)
    with tempfile.TemporaryFile(dir=tmp_path) as stage, _store(profile) as downloads:
        stage.write(b"replacement")
        with _code("file_exists"):
            downloads.publish("same.bin", stage, authorize=lambda: None)
    assert existing.read_bytes() == b"existing"


def test_publish_enforces_profile_quota_at_commit(tmp_path):
    profile = tmp_path / "profile"
    profile.mkdir()
    large = profile / "Downloads" / "native-large.bin"
    large.parent.mkdir()
    with large.open("wb") as file:
        file.truncate(MAX_PROFILE_UPLOAD_BYTES)
    large.chmod(0o600)
    with tempfile.TemporaryFile(dir=tmp_path) as stage, _store(profile) as downloads:
        stage.write(b"x")
        with _code("folder_quota"):
            downloads.publish("new.bin", stage, authorize=lambda: None)
    assert not (profile / "Downloads" / "new.bin").exists()


def test_delayed_delete_cannot_remove_replacement_after_mutation_lock(tmp_path):
    profile = tmp_path / "profile"
    profile.mkdir()
    item_path = profile / "Downloads" / "race.bin"
    item_path.parent.mkdir()
    item_path.write_bytes(b"old")
    item_path.chmod(0o600)
    started = threading.Event()
    authorized = threading.Event()
    failures = []

    with _store(profile) as first, _store(profile) as delayed:
        old_version = first.metadata("race.bin")["entry_version"]

        def delete_old_version():
            started.set()
            try:
                delayed.delete(
                    "race.bin",
                    old_version,
                    authorize=lambda: authorized.set(),
                )
            except FilesError as error:
                failures.append(error.code)

        with first._mutation_lock():
            thread = threading.Thread(target=delete_old_version)
            thread.start()
            assert started.wait(1)
            assert not authorized.wait(0.05)
            item_path.unlink()
            item_path.write_bytes(b"new")
            item_path.chmod(0o600)

        thread.join(timeout=2)
        assert not thread.is_alive()
        assert authorized.is_set()
        assert failures == ["stale_entry"]
        assert item_path.read_bytes() == b"new"


def test_cross_filesystem_publish_checks_authority_while_copying(tmp_path):
    profile = tmp_path / "profile"
    profile.mkdir()
    shared_memory = "/dev/shm"
    if (
        not os.path.isdir(shared_memory)
        or os.stat(shared_memory).st_dev == os.stat(tmp_path).st_dev
    ):
        pytest.skip("No separate /dev/shm filesystem available")
    checks = []
    payload = b"x" * (2 * 64 * 1024 + 7)
    with tempfile.TemporaryFile(dir=shared_memory) as stage:
        stage.write(payload)
        stage.flush()
        stage_stat = os.fstat(stage.fileno())
        assert stage_stat.st_dev != os.stat(profile).st_dev
        with _store(profile) as downloads:
            result = downloads.publish(
                "copied.bin", stage, authorize=lambda: checks.append("authorized")
            )
            opened, _ = downloads.open_download("copied.bin", result["entry_version"])
            with opened:
                assert opened.read() == payload
        assert len(checks) >= 4
