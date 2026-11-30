"""Synthetic accepted artifacts; measure real hashes without launching a browser."""

from __future__ import annotations

import hashlib
import json
import os
import sys
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier, Event, Lock
from types import SimpleNamespace

import pytest

from foxprofile_ext.automation import runtime
from foxprofile_ext.runtime.processes import RuntimeSupervisor
from foxprofile_ext.storage.capacity import RunStatus
from foxprofile_ext.workers.manifest import canonical_digest
from tests.test_ext_automation_service import Fixture

pytestmark = pytest.mark.skipif(
    not sys.platform.startswith("linux"), reason="Linux executable and manifest file policy"
)


def write_json(path, value):
    path.write_text(json.dumps(value))
    path.chmod(0o600)


@pytest.fixture(autouse=True)
def isolated_digest_cache(monkeypatch):
    monkeypatch.setattr(runtime, "_HASH_CACHE", OrderedDict())


@pytest.fixture
def hashes(monkeypatch):
    measured = []
    digest = runtime.hashlib.file_digest

    def counted(stream, algorithm):
        measured.append(os.fstat(stream.fileno()).st_size)
        return digest(stream, algorithm)

    monkeypatch.setattr(runtime.hashlib, "file_digest", counted)
    return measured


@pytest.fixture
def artifact(tmp_path, monkeypatch):
    root = tmp_path / "artifacts"
    root.mkdir()
    executable = root / "synthetic-browser"
    executable.write_bytes(b"SYNTHETIC FILE; NEVER EXECUTE\n" + b"x" * (1024 * 1024))
    executable.chmod(0o700)
    version, driver, origin = (
        root / name for name in ("version.json", "driver.json", "origin.json")
    )
    write_json(version, {"version": "159.0", "build": "beta.43"})
    write_json(driver, {"version": runtime.PLAYWRIGHT_VERSION})
    write_json(origin, {"archive_info": {"hashes": {"sha256": "b" * 64}}})
    expected = {
        "python_version": runtime.platform.python_version(),
        **runtime._PINS,
        "browser_sha256": hashlib.sha256(executable.read_bytes()).hexdigest(),
    }
    document = {
        "format_version": 1,
        "contract_version": 1,
        "host_os": "linux",
        "runtimes": {
            "x86_64": {
                "status": "ACCEPTED",
                "runtime": expected,
                "myuri_wheel_sha256": "b" * 64,
                "native_evidence": {
                    "status": "PASS",
                    "architecture": "x86_64",
                    "pins_sha256": canonical_digest(
                        {"runtime": expected, "myuri_wheel_sha256": "b" * 64}
                    ),
                    "checks": dict.fromkeys(runtime.NATIVE_CHECKS, True),
                },
            }
        },
    }
    manifest = root / "SYNTHETIC-ONLY-manifest.json"
    write_json(manifest, document)
    packages = {
        name: expected[f"{name}_version"] for name in ("playwright", "camoufox", "myuri", "cursory")
    }
    reads = []
    read_json = runtime._read_json

    def observed_json(path, label):
        reads.append(("json", path.name))
        return read_json(path, label)

    def package_version(name):
        reads.append(("package", name))
        return packages[name]

    def provenance(name):
        assert name == "direct_url.json"
        reads.append(("provenance", name))
        return origin.read_text()

    def distribution(name):
        if name == "myuri":
            return SimpleNamespace(read_text=provenance)
        assert name == "playwright"
        return SimpleNamespace(locate_file=lambda _name: driver)

    monkeypatch.setattr(runtime, "architecture_name", lambda: "x86_64")
    monkeypatch.setattr(runtime, "_read_json", observed_json)
    monkeypatch.setattr(runtime.importlib.metadata, "version", package_version)
    monkeypatch.setattr(runtime.importlib.metadata, "distribution", distribution)
    monkeypatch.setenv("FOXPROFILE_AUTOMATION_MANIFEST", str(manifest))
    monkeypatch.setenv("FOXPROFILE_CAMOUFOX_EXECUTABLE", str(executable))
    return SimpleNamespace(
        executable=executable,
        version=version,
        driver=driver,
        origin=origin,
        manifest=manifest,
        document=document,
        packages=packages,
        expected=expected,
        reads=reads,
    )


@pytest.fixture
def local_runtime(tmp_path, artifact):
    fixture = Fixture(tmp_path / "sessions")
    supervisor = RuntimeSupervisor(
        fixture.database,
        data_dir=tmp_path / "data",
        code_root=Path.cwd(),
        runtime_paths=(),
        settings={"FOXPROFILE_CAMOUFOX_EXECUTABLE": str(artifact.executable)},
    )
    supervisor.host_id = fixture.runtime.host_id
    fixture.runtime.prepare_browser = supervisor.prepare_browser
    fixture.service.manifest_loader = runtime.load_runtime_manifest
    try:
        yield fixture, supervisor
    finally:
        supervisor.close_unpublished()
        fixture.finish()


def test_admission_and_local_preparation_share_hash_but_reread_all_metadata(
    artifact, local_runtime, hashes
):
    fixture, supervisor = local_runtime
    first = fixture.create("first-request", "profile-a")
    second = fixture.create("second-request", "profile-b")
    assert first.run_id != second.run_id
    assert hashes == [artifact.executable.stat().st_size]
    fixture.service._executor.drain()
    for record in (first, second):
        assert supervisor._prepared_automation[record.ref] == artifact.expected
        assert fixture.ledger.get(record.ref).status is RunStatus.RUNNING
    for _ in range(2):
        assert runtime.load_runtime_manifest() == artifact.expected
    assert hashes == [artifact.executable.stat().st_size]
    for path in (artifact.manifest, artifact.version, artifact.driver):
        assert artifact.reads.count(("json", path.name)) == 6
    for package in artifact.packages:
        assert artifact.reads.count(("package", package)) == 6
    assert artifact.reads.count(("provenance", "direct_url.json")) == 6


def test_concurrent_callers_open_independently_and_share_one_real_hash(
    artifact, hashes, monkeypatch
):
    callers = 6
    start = Barrier(callers + 1)
    hashing, release, all_opened = Event(), Event(), Event()
    lock = Lock()
    opened = []
    open_file, digest = runtime.os.open, runtime.hashlib.file_digest

    def observed_open(path, flags, *args, **kwargs):
        descriptor = open_file(path, flags, *args, **kwargs)
        if Path(path) == artifact.executable:
            assert flags & os.O_NOFOLLOW
            with lock:
                opened.append(descriptor)
                if len(opened) == callers:
                    all_opened.set()
        return descriptor

    def paused_digest(stream, algorithm):
        hashing.set()
        assert release.wait(3), "Test did not release the measuring thread"
        return digest(stream, algorithm)

    def load():
        start.wait(3)
        return runtime.load_runtime_manifest()

    monkeypatch.setattr(runtime.os, "open", observed_open)
    monkeypatch.setattr(runtime.hashlib, "file_digest", paused_digest)
    with ThreadPoolExecutor(max_workers=callers) as executor:
        pending = [executor.submit(load) for _ in range(callers)]
        try:
            start.wait(3)
            assert hashing.wait(1)
            assert all_opened.wait(1)
        finally:
            release.set()
        assert [future.result(2) for future in pending] == [artifact.expected] * callers
    assert len(opened) == callers
    assert hashes == [artifact.executable.stat().st_size]


@pytest.mark.parametrize("change", ["content", "inode", "safe-permission", "writable", "symlink"])
def test_executable_identity_changes_invalidate_or_reject_cached_digest(artifact, hashes, change):
    path = artifact.executable
    assert runtime.load_runtime_manifest() == artifact.expected
    previous = path.stat()
    if change == "content":
        path.write_bytes(b"y" * previous.st_size)
        os.utime(path, ns=(previous.st_atime_ns, previous.st_mtime_ns))
        assert path.stat().st_mtime_ns == previous.st_mtime_ns
        assert path.stat().st_ctime_ns != previous.st_ctime_ns
    elif change == "inode":
        replacement = path.with_name("replacement")
        replacement.write_bytes(path.read_bytes())
        replacement.chmod(0o700)
        os.utime(replacement, ns=(previous.st_atime_ns, previous.st_mtime_ns))
        replacement.replace(path)
        assert path.stat().st_ino != previous.st_ino
    elif change == "safe-permission":
        path.chmod(0o500)
    elif change == "writable":
        path.chmod(0o722)
    else:
        target = path.with_name("target")
        path.rename(target)
        path.symlink_to(target)
    if change in {"inode", "safe-permission"}:
        assert runtime.load_runtime_manifest() == artifact.expected
        assert len(hashes) == 2
    else:
        with pytest.raises(runtime.RuntimeUnavailable):
            runtime.load_runtime_manifest()
        assert len(hashes) == (2 if change == "content" else 1)


@pytest.mark.parametrize(
    "change", ["executable", "manifest", "version", "package", "driver", "provenance"]
)
def test_prepare_rechecks_artifacts_changed_by_prepare_launch(
    artifact, local_runtime, hashes, change
):
    fixture, supervisor = local_runtime
    record = fixture.create()
    assert len(hashes) == 1

    def mutate(_profile):
        if change == "executable":
            artifact.executable.write_bytes(b"different synthetic executable")
        elif change == "manifest":
            artifact.document["runtimes"]["x86_64"]["native_evidence"]["checks"]["stop_save"] = (
                False
            )
            write_json(artifact.manifest, artifact.document)
        elif change == "version":
            write_json(artifact.version, {"version": "159.0", "build": "different"})
        elif change == "package":
            artifact.packages["camoufox"] = "0.0.0"
        elif change == "driver":
            write_json(artifact.driver, {"version": "1.61.1"})
        else:
            write_json(artifact.origin, {"archive_info": {"hashes": {"sha256": "c" * 64}}})

    supervisor.prepare_launch = mutate
    with pytest.raises(runtime.RuntimeUnavailable):
        supervisor.prepare_browser(
            fixture.profile(record.profile_id), record.profile_id, record.run_id
        )
    assert record.ref not in supervisor._prepared_automation
    assert fixture.ledger.get(record.ref).status is RunStatus.CANCELLED
    assert not any(effect == "start" for effect, _ref in fixture.effects)
    assert len(hashes) == (2 if change == "executable" else 1)


@pytest.mark.parametrize("change", ["content", "replace", "permissions"])
def test_mutation_during_hash_never_publishes_a_cached_digest(
    artifact, hashes, monkeypatch, change
):
    hashing, release = Event(), Event()
    digest = runtime.hashlib.file_digest

    def paused_digest(stream, algorithm):
        result = digest(stream, algorithm)
        hashing.set()
        assert release.wait(3), "Test did not release the measuring thread"
        return result

    monkeypatch.setattr(runtime.hashlib, "file_digest", paused_digest)
    with ThreadPoolExecutor(max_workers=1) as executor:
        pending = executor.submit(runtime.load_runtime_manifest)
        try:
            assert hashing.wait(1)
            path = artifact.executable
            if change == "content":
                before = path.stat()
                path.write_bytes(b"y" * before.st_size)
                os.utime(path, ns=(before.st_atime_ns, before.st_mtime_ns))
            elif change == "replace":
                replacement = path.with_name("replacement")
                replacement.write_bytes(path.read_bytes())
                replacement.chmod(0o700)
                replacement.replace(path)
            else:
                path.chmod(0o722)
        finally:
            release.set()
        with pytest.raises(runtime.RuntimeUnavailable, match="changed during verification"):
            pending.result(2)
    assert len(hashes) == 1
    assert runtime._HASH_CACHE == {}


@pytest.mark.parametrize("race", ["descriptor", "path"])
def test_cached_digest_still_rechecks_open_descriptor_and_path(artifact, hashes, monkeypatch, race):
    assert runtime.load_runtime_manifest() == artifact.expected
    original = artifact.executable.stat()
    replacement = artifact.executable.with_name("replacement")
    replacement.write_bytes(b"different synthetic executable")
    replacement.chmod(0o700)
    fstat = runtime.os.fstat
    checks = 0

    def changed_after_check(descriptor):
        nonlocal checks
        info = fstat(descriptor)
        if info.st_ino == original.st_ino and info.st_dev == original.st_dev:
            checks += 1
            if checks == 2:
                replacement.replace(artifact.executable)
        return info

    if race == "descriptor":
        monkeypatch.setattr(runtime.os, "fstat", changed_after_check)
    else:
        path_stat = runtime.os.stat

        def changed_before_path_check(path, *args, **kwargs):
            if Path(path) == artifact.executable and kwargs.get("follow_symlinks") is False:
                replacement.replace(artifact.executable)
            return path_stat(path, *args, **kwargs)

        monkeypatch.setattr(runtime.os, "stat", changed_before_path_check)
    with pytest.raises(runtime.RuntimeUnavailable, match="changed during verification"):
        runtime._file_hash(artifact.executable)
    assert len(hashes) == 1


def test_digest_cache_is_bounded_and_evicts_least_recent_file(tmp_path, hashes, monkeypatch):
    monkeypatch.setattr(runtime, "_HASH_CACHE_LIMIT", 2)
    paths = [tmp_path / f"artifact-{index}" for index in range(3)]
    for index, path in enumerate(paths):
        path.write_bytes(f"synthetic artifact {index}".encode())
        path.chmod(0o600)
    runtime._file_hash(paths[0])
    runtime._file_hash(paths[1])
    runtime._file_hash(paths[0])
    assert len(hashes) == 2
    runtime._file_hash(paths[2])
    assert len(runtime._HASH_CACHE) == 2
    runtime._file_hash(paths[0])
    assert len(hashes) == 3
    runtime._file_hash(paths[1])
    assert len(hashes) == 4
    assert len(runtime._HASH_CACHE) == 2
