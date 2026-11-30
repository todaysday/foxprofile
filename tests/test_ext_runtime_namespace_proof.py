"""Opaque procfs entries require positive namespace proof before exclusion."""

from __future__ import annotations

import contextlib
import json
import os
import select
import signal
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from foxprofile_ext.dto import ProcessIdentity
from foxprofile_ext.runtime import processes
from foxprofile_ext.runtime.processes import RuntimeSupervisor
from foxprofile_ext.storage.capacity import ProcessLiveness, RunStatus
from foxprofile_ext.storage.database import ExtensionDatabase

pytestmark = pytest.mark.skipif(not sys.platform.startswith("linux"), reason="Linux procfs proof")


@pytest.fixture
def opaque_host_process():
    code = (
        "import ctypes,json,os,time; "
        "assert ctypes.CDLL(None).prctl(4,0,0,0)==0; "
        "print(json.dumps({'namespace':os.readlink('/proc/self/ns/pid')}),flush=True); "
        "time.sleep(30)"
    )
    process = subprocess.Popen(
        [sys.executable, "-c", code],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        start_new_session=True,
    )
    try:
        ready, _, _ = select.select([process.stdout], [], [], 5)
        assert ready, "opaque process did not publish its namespace"
        details = json.loads(process.stdout.readline())
        assert details["namespace"] == os.readlink("/proc/self/ns/pid")
        assert Path(f"/proc/{process.pid}").stat().st_uid == os.getuid()
        with pytest.raises(PermissionError):
            os.readlink(f"/proc/{process.pid}/ns/pid")
        yield process
    finally:
        if process.poll() is None:
            with contextlib.suppress(ProcessLookupError):
                os.killpg(process.pid, signal.SIGTERM)
        process.wait(timeout=3)
        process.stdout.close()
        process.stderr.close()


@pytest.mark.parametrize(
    "self_status,candidate_status,expected",
    [
        ("NSpid:\t11\n", "NSpid:\t22\n", ProcessLiveness.DEAD),
        ("Name:\tfixture\nNSpid: 11\n", "NSpid: 22\nName:\tfixture\n", ProcessLiveness.DEAD),
        ("NSpid: 11 1\n", "NSpid: 22\n", ProcessLiveness.UNKNOWN),
        ("NSpid: 11\n", "NSpid: 22 1\n", ProcessLiveness.UNKNOWN),
        ("NSpid: 11 1\n", "NSpid: 22 1\n", ProcessLiveness.UNKNOWN),
        ("NSpid: 11 1\n", "NSpid: 22 2 1\n", ProcessLiveness.UNKNOWN),
        ("", "NSpid: 22\n", ProcessLiveness.UNKNOWN),
        ("NSpid: 11\n", "", ProcessLiveness.UNKNOWN),
        ("NSpid: 11\nNSpid: 11\n", "NSpid: 22\n", ProcessLiveness.UNKNOWN),
        ("NSpid: 11\n", "NSpid: 22\nNSpid: 22\n", ProcessLiveness.UNKNOWN),
        ("NSpid: 12\n", "NSpid: 22\n", ProcessLiveness.UNKNOWN),
        ("NSpid: 11\n", "NSpid: 23\n", ProcessLiveness.UNKNOWN),
        ("NSpid: 0\n", "NSpid: 22\n", ProcessLiveness.UNKNOWN),
        ("NSpid: 11\n", "NSpid: 0\n", ProcessLiveness.UNKNOWN),
        ("NSpid: 11\n", "NSpid: -22\n", ProcessLiveness.UNKNOWN),
        ("NSpid: 11\n", "NSpid: +22\n", ProcessLiveness.UNKNOWN),
        ("NSpid: 11\n", "NSpid: garbage\n", ProcessLiveness.UNKNOWN),
        ("NSpid: 11\n", "NSpid: \u0662\u0662\n", ProcessLiveness.UNKNOWN),
        (None, "NSpid: 22\n", ProcessLiveness.UNKNOWN),
        ("NSpid: 11\n", None, ProcessLiveness.UNKNOWN),
    ],
)
def test_opaque_namespace_requires_exact_procfs_namespace_equality(
    monkeypatch, self_status, candidate_status, expected
):
    with monkeypatch.context() as patch:
        candidate = Path("/proc/22")
        patch.setattr(processes, "_process_group_liveness", lambda _identity: ProcessLiveness.DEAD)
        patch.setattr(Path, "iterdir", lambda _path: iter((candidate,)))
        patch.setattr(Path, "stat", lambda _path: SimpleNamespace(st_uid=os.getuid()))
        patch.setattr(os, "getpid", lambda: 11)

        def read(path, **_kwargs):
            if path == candidate / "stat":
                return "22 (fixture) S 1 22 22"
            status = self_status if path == Path("/proc/self/status") else candidate_status
            if status is None:
                raise PermissionError("status is unreadable")
            return status

        def namespace(path):
            if str(path) == "/proc/self/ns/pid":
                return "pid:[1]"
            raise PermissionError("namespace is unreadable")

        patch.setattr(Path, "read_text", read)
        patch.setattr(os, "readlink", namespace)
        observed = processes._runtime_liveness(ProcessIdentity(33, 1), "pid:[2]")
    assert observed is expected


@pytest.mark.parametrize("namespace", [None, "pid:[1]"])
def test_unknown_or_current_namespace_cannot_be_reported_dead(monkeypatch, namespace):
    monkeypatch.setattr(
        processes, "_process_group_liveness", lambda _identity: ProcessLiveness.DEAD
    )
    monkeypatch.setattr(os, "readlink", lambda _path: "pid:[1]")
    monkeypatch.setattr(Path, "iterdir", lambda _path: pytest.fail("invalid namespace cannot scan"))
    assert processes._runtime_liveness(ProcessIdentity(33, 1), namespace) is ProcessLiveness.UNKNOWN


@pytest.mark.parametrize("closed_during_probe", [False, True])
def test_stop_rechecks_durable_close_after_runtime_descriptor_race(
    tmp_path, monkeypatch, closed_during_probe
):
    runtime = RuntimeSupervisor(
        ExtensionDatabase(tmp_path / "state.sqlite3"),
        data_dir=tmp_path / "data",
        code_root=Path(__file__).resolve().parents[1],
        runtime_paths=(Path(sys.prefix),),
    )
    ref = runtime.ledger.reserve(("profile-a",), runtime.host_id).newly_reserved[0]
    identity = ProcessIdentity(12345, 17)
    assert runtime.registry.register_supervisor(ref, runtime.host_id, identity)
    assert runtime.registry.publish_boundary(ref, identity, ProcessIdentity(23456, 18))
    assert runtime.ledger.mark_running(ref)
    monkeypatch.setattr(processes, "probe_process", lambda *_args: ProcessLiveness.DEAD)
    monkeypatch.setattr(processes, "_runtime_liveness", lambda *_args: ProcessLiveness.DEAD)
    read_descriptor = runtime.registry.get
    reads = 0

    def concurrent_close(current):
        nonlocal reads
        reads += 1
        if reads == 2:
            if closed_during_probe:
                assert runtime.ledger.release_after_exit(
                    ref, identity, lambda *_args: ProcessLiveness.DEAD
                )
            return None
        return read_descriptor(current)

    monkeypatch.setattr(runtime.registry, "get", concurrent_close)
    try:
        assert runtime.request_stop(ref.profile_id, ref.run_id, 1) is closed_during_probe
        assert reads == 2
        assert runtime.ledger.get(ref).status is (
            RunStatus.CLOSED if closed_during_probe else RunStatus.STOPPING
        )
    finally:
        runtime.close_unpublished()
