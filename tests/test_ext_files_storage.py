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


def test_delayed_delete_cannot_remove_replacement_after_mutation_lock(tmp_path, monkeypatch):
    profile = tmp_path / "profile"
    profile.mkdir()
    item_path = profile / "Downloads" / "race.bin"
    item_path.parent.mkdir()
    item_path.write_bytes(b"old")
    item_path.chmod(0o600)
    started = threading.Event()
    authorized = threading.Event()
    opened = threading.Event()
    failures = []

    with _store(profile) as first, _store(profile) as delayed:
        old_version = first.metadata("race.bin")["entry_version"]
        original_open = delayed._open_regular

        def observe_open(name):
            opened.set()
            return original_open(name)

        monkeypatch.setattr(delayed, "_open_regular", observe_open)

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

        thread = threading.Thread(target=delete_old_version)
        try:
            with first._mutation_lock():
                thread.start()
                assert started.wait(1)
                assert not opened.wait(0.05)
                item_path.unlink()
                item_path.write_bytes(b"new")
                item_path.chmod(0o600)
        finally:
            thread.join(timeout=2)
        assert not thread.is_alive()
        assert authorized.is_set()
        assert opened.is_set()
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


@pytest.mark.parametrize("length", [244, 245, 250, 251, 255])
@pytest.mark.parametrize("multibyte", [False, True])
def test_long_ready_names_support_native_and_uploaded_files(tmp_path, length, multibyte):
    name = "é" * (length // 2) + "x" * (length % 2) if multibyte else "x" * length
    assert len(name.encode("utf-8")) == length
    profile = tmp_path / "profile"
    profile.mkdir()
    with _store(profile) as downloads:
        path = profile / "Downloads" / name
        path.write_bytes(b"native bytes")
        assert [item["name"] for item in downloads.list_items()] == [name]
        item = downloads.metadata(name)
        with downloads.open_download(name, item["entry_version"])[0] as source:
            assert source.read() == b"native bytes"
        downloads.delete(name, item["entry_version"])
        stage_fd = os.open(tmp_path, os.O_TMPFILE | os.O_RDWR | os.O_CLOEXEC, 0o600)
        with os.fdopen(stage_fd, "w+b") as stage:
            stage.write(b"uploaded bytes")
            uploaded = downloads.publish(name, stage, authorize=lambda: None)
        assert uploaded["name"] == name
        assert path.read_bytes() == b"uploaded bytes"


@pytest.mark.parametrize("suffix", [".PART", ".PaRt", ".CRDOWNLOAD", ".CrDoWnLoAd"])
def test_mixed_case_partials_block_every_companion_action(tmp_path, suffix):
    profile = tmp_path / "profile"
    profile.mkdir()
    with _store(profile) as downloads:
        root = profile / "Downloads"
        target = root / "Ready.bin"
        target.write_bytes(b"ready bytes")
        item = downloads.metadata(target.name)
        source, _ = downloads.open_download(target.name, item["entry_version"])
        partial = root / (target.name + suffix)
        partial.write_bytes(b"native partial")
        (root / "ready.bin").write_bytes(b"different case")
        try:
            assert [entry["name"] for entry in downloads.list_items()] == ["ready.bin"]
            with _code("file_partial"):
                downloads.metadata(target.name)
            with _code("file_partial"):
                downloads.open_download(target.name, item["entry_version"])
            with _code("file_partial"):
                downloads.validate_download(target.name, source, item["entry_version"])
            with _code("file_partial"):
                downloads.delete(target.name, item["entry_version"])
            assert target.read_bytes() == b"ready bytes"
        finally:
            source.close()
        target.unlink()
        with tempfile.TemporaryFile(dir=tmp_path) as stage:
            stage.write(b"new bytes")
            with _code("file_partial"):
                downloads.publish(target.name, stage, authorize=lambda: None)
        assert not target.exists()
        assert partial.read_bytes() == b"native partial"


@pytest.mark.parametrize("action", ["list", "metadata", "download", "delete"])
def test_entry_disappearing_after_open_is_scoped_to_that_entry(tmp_path, monkeypatch, action):
    profile = tmp_path / "profile"
    profile.mkdir()
    with _store(profile) as downloads:
        target = profile / "Downloads" / "victim.bin"
        stable = target.with_name("stable.bin")
        target.write_bytes(b"changing")
        stable.write_bytes(b"stable")
        item = downloads.metadata(target.name)
        original_open = os.open
        opened = []

        def disappear_after_open(name, flags, *args, **kwargs):
            fd = original_open(name, flags, *args, **kwargs)
            if name == target.name:
                opened.append(fd)
                target.unlink()
            return fd

        monkeypatch.setattr(os, "open", disappear_after_open)
        if action == "list":
            assert [entry["name"] for entry in downloads.list_items()] == [stable.name]
        else:
            with _code("stale_entry"):
                if action == "metadata":
                    downloads.metadata(target.name)
                elif action == "download":
                    downloads.open_download(target.name, item["entry_version"])
                else:
                    downloads.delete(target.name, item["entry_version"])
        assert len(opened) == 1
        with pytest.raises(OSError):
            os.fstat(opened[0])
        assert stable.read_bytes() == b"stable"


@pytest.mark.parametrize("component", ["profile", "Downloads"])
@pytest.mark.parametrize("native_helper", [False, True])
def test_failed_initial_pin_verification_closes_both_descriptors(
    tmp_path, monkeypatch, component, native_helper
):
    from foxprofile_ext.files.native import browser_download_path

    profile = tmp_path / "profile"
    profile.mkdir()
    original_verify = Downloads._verify_pinned
    captured = []

    def replace_before_verify(directory):
        if not captured:
            captured.append((directory, (directory._root_fd, directory._directory_fd)))
            changed = profile if component == "profile" else profile / "Downloads"
            changed.rename(changed.with_name(changed.name + "-original"))
            changed.mkdir()
        original_verify(directory)

    monkeypatch.setattr(Downloads, "_verify_pinned", replace_before_verify)
    try:
        with _code("files_unavailable"):
            if native_helper:
                browser_download_path(profile)
            else:
                with _store(profile):
                    pytest.fail("Changed directory must not enter successfully")
        assert len(captured) == 1
        for fd in captured[0][1]:
            with pytest.raises(OSError):
                os.fstat(fd)
    finally:
        for directory, _fds in captured:
            directory.close()


@pytest.mark.parametrize("action", ["delete", "upload"])
@pytest.mark.parametrize("reason", ["stale_run", "transfer_timeout"])
def test_waiting_mutation_stops_before_other_owner_unlocks(tmp_path, monkeypatch, action, reason):
    from foxprofile_ext.files import storage

    profile = tmp_path / "profile"
    profile.mkdir()
    cancelled = threading.Event()
    entered = threading.Event()
    finished = threading.Event()
    errors = []

    def authorize():
        if cancelled.is_set():
            raise FilesError(409 if reason == "stale_run" else 504, reason)

    with _store(profile) as holder, _store(profile) as waiter:
        target = profile / "Downloads" / "file.bin"
        target.write_bytes(b"original")
        version = holder.metadata(target.name)["entry_version"]
        original_flock = storage.fcntl.flock

        def observe_wait(fd, flags):
            if fd == waiter._directory_fd and flags & storage.fcntl.LOCK_EX:
                entered.set()
            return original_flock(fd, flags)

        monkeypatch.setattr(storage.fcntl, "flock", observe_wait)
        stage_fd = os.open(tmp_path, os.O_TMPFILE | os.O_RDWR | os.O_CLOEXEC, 0o600)
        with os.fdopen(stage_fd, "w+b") as stage:
            stage.write(b"uploaded")

            def mutate():
                try:
                    if action == "delete":
                        waiter.delete(target.name, version, authorize=authorize)
                    else:
                        waiter.publish("new.bin", stage, authorize=authorize)
                except FilesError as error:
                    errors.append(error.code)
                finally:
                    finished.set()

            thread = threading.Thread(target=mutate)
            try:
                with holder._mutation_lock():
                    thread.start()
                    assert entered.wait(1)
                    cancelled.set()
                    assert finished.wait(1), "cancelled mutation is still waiting for another owner"
            finally:
                cancelled.set()
                thread.join(2)
            assert not thread.is_alive()
        assert errors == [reason]
        assert target.read_bytes() == b"original"
        assert not target.with_name("new.bin").exists()


@pytest.mark.parametrize("copy_stage", [False, True])
@pytest.mark.parametrize("reason", ["stale_run", "transfer_timeout"])
def test_cancellation_during_final_quota_scan_prevents_publication(
    tmp_path, monkeypatch, copy_stage, reason
):
    from contextlib import contextmanager

    profile = tmp_path / "profile"
    profile.mkdir()
    revoked = False

    def authorize():
        if revoked:
            raise FilesError(409 if reason == "stale_run" else 504, reason)

    if copy_stage:
        stage = (tmp_path / "named-stage").open("w+b")
        os.fchmod(stage.fileno(), 0o600)
    else:
        stage = os.fdopen(os.open(tmp_path, os.O_TMPFILE | os.O_RDWR | os.O_CLOEXEC, 0o600), "w+b")
    with stage, _store(profile) as downloads:
        stage.write(b"complete upload")
        original_quota = downloads._check_quota
        original_lock = downloads._mutation_lock
        scans = 0
        locked = False

        @contextmanager
        def mutation_lock(authorize=None):
            nonlocal locked
            with original_lock(authorize):
                locked = True
                try:
                    yield
                finally:
                    locked = False

        def revoke_after_final_scan(size):
            nonlocal revoked, scans
            original_quota(size)
            scans += 1
            if locked:
                revoked = True

        monkeypatch.setattr(downloads, "_mutation_lock", mutation_lock)
        monkeypatch.setattr(downloads, "_check_quota", revoke_after_final_scan)
        with _code(reason):
            downloads.publish("new.bin", stage, authorize=authorize)
        assert scans == (2 if copy_stage else 1)
        assert not (profile / "Downloads" / "new.bin").exists()


@pytest.mark.parametrize("scan", ["partials", "listing", "quota", "companion"])
@pytest.mark.parametrize("reason", ["stale_run", "transfer_timeout"])
def test_directory_scans_stop_cooperatively(tmp_path, monkeypatch, scan, reason):
    from foxprofile_ext.files import storage

    profile = tmp_path / "profile"
    profile.mkdir()
    seen = 0
    cancelled = False

    def check():
        if cancelled:
            raise FilesError(409 if reason == "stale_run" else 504, reason)

    with Downloads(profile, "scope", check=check) as downloads:
        for index in range(40):
            (profile / "Downloads" / str(index)).mkdir()
        original_scandir = os.scandir

        class Entries:
            def __enter__(self):
                self.entries = original_scandir(downloads._directory_fd)
                return self

            def __exit__(self, *_args):
                self.entries.close()

            def __iter__(self):
                nonlocal seen, cancelled
                for entry in self.entries:
                    seen += 1
                    if seen == 5:
                        cancelled = True
                    yield entry

        monkeypatch.setattr(storage.os, "scandir", lambda _fd: Entries())
        if scan == "listing":
            monkeypatch.setattr(downloads, "_partial_names", lambda: set())
        with _code(reason):
            if scan == "partials":
                downloads._partial_names()
            elif scan == "listing":
                downloads.list_items()
            elif scan == "quota":
                downloads._check_quota(1)
            else:
                downloads._is_partial_or_companion("absent.bin")
        assert seen == 5
