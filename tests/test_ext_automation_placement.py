"""Automation capability placement and executing-host checks without a browser."""

import asyncio
import hashlib
import json
import sys
from dataclasses import asdict, replace
from pathlib import Path
from types import SimpleNamespace

import pytest

from foxprofile_ext.automation import runtime
from foxprofile_ext.dto import BrowserRunRefDTO
from foxprofile_ext.errors import DomainError, ErrorCode
from foxprofile_ext.runtime.processes import RuntimeSupervisor
from foxprofile_ext.storage.automation import AutomationSessionDAO
from foxprofile_ext.storage.capacity import CapacityLedger, RunStatus
from foxprofile_ext.storage.database import ExtensionDatabase
from foxprofile_ext.workers import metrics
from foxprofile_ext.workers.agent import WorkerRuntime
from foxprofile_ext.workers.manifest import VerifiedManifest, canonical_digest
from foxprofile_ext.workers.placement import PlacementScheduler
from foxprofile_ext.workers.registry import WorkerRegistry
from src.models.profile import Profile
from tests.test_ext_automation_admission import session_callback
from tests.test_ext_worker_agent import _agent
from tests.test_ext_worker_agent_review import _startup_snapshot

MANIFEST = "a" * 64


def resources(memory, automation_ready=False):
    return metrics.NodeMetrics(memory, None, 4096, ("camoufox",), automation_ready=automation_ready)


@pytest.fixture
def fleet(tmp_path):
    now = [100.0]
    database = ExtensionDatabase(tmp_path / "master.sqlite")
    ledger = CapacityLedger(database)
    registry = WorkerRegistry(database, MANIFEST, clock=lambda: now[0])
    workers = {}
    secrets = {}
    for worker_id, memory, accepted in (("ordinary", 4096, False), ("accepted", 2048, True)):
        secrets[worker_id] = registry.enroll(worker_id)
        worker = registry.register(worker_id, secrets[worker_id], "boot-a", MANIFEST, True)
        workers[worker_id] = registry.heartbeat(
            worker_id, worker.boot_id, worker.connection_generation, resources(memory, accepted)
        )
    scheduler = PlacementScheduler(
        ledger,
        registry,
        local_metrics=lambda: resources(0),
        browser_memory_bytes=128,
        system_reserve_bytes=128,
        staging_reserve_bytes=128,
        clock=lambda: now[0],
    )
    return SimpleNamespace(
        database=database,
        ledger=ledger,
        registry=registry,
        scheduler=scheduler,
        workers=workers,
        secrets=secrets,
        now=now,
    )


def reserve_automation(fleet, profile=None):
    profile = profile or Profile("Automation")
    return fleet.scheduler.reserve(
        [profile],
        "master",
        automation=True,
        on_reserved=session_callback(fleet.database, profile.profile_id),
    ).runs[0]


def test_automation_selects_accepted_worker_while_ordinary_keeps_greatest_headroom(fleet):
    ordinary = fleet.scheduler.reserve([Profile("Ordinary")], "master").runs[0]
    automation = reserve_automation(fleet)
    assert ordinary.worker_id == "ordinary"
    assert automation.worker_id == "accepted"
    assert {worker.state for worker in fleet.registry.list()} == {"ready"}
    session = AutomationSessionDAO(fleet.database).for_run(automation.ref)
    assert session.owner == (
        automation.ref,
        automation.host_id,
        automation.worker_id,
        automation.worker_boot_id,
        automation.connection_generation,
    )


@pytest.mark.parametrize("local_ready", [False, True])
def test_automation_preserves_local_first_only_for_accepted_local_runtime(fleet, local_ready):
    fleet.scheduler.local_metrics = lambda: resources(1024, local_ready)
    automation = reserve_automation(fleet)
    assert automation.worker_id == (None if local_ready else "accepted")
    ordinary = fleet.scheduler.reserve([Profile("Ordinary")], "master").runs[0]
    assert ordinary.worker_id is None


@pytest.mark.parametrize("change", ["disabled", "stale", "reconnect", "reboot"])
def test_missing_or_obsolete_automation_capability_cannot_reserve(fleet, change):
    worker = fleet.workers["accepted"]
    if change == "stale":
        fleet.now[0] += 30
        ordinary = fleet.workers["ordinary"]
        fleet.registry.heartbeat(
            ordinary.worker_id, ordinary.boot_id, ordinary.connection_generation, resources(4096)
        )
    elif change in {"reconnect", "reboot"}:
        new = fleet.registry.register(
            worker.worker_id,
            fleet.secrets[worker.worker_id],
            worker.boot_id if change == "reconnect" else "boot-b",
            MANIFEST,
            True,
        )
        assert new.metrics is None
        with pytest.raises(DomainError):
            fleet.registry.heartbeat(
                worker.worker_id,
                worker.boot_id,
                worker.connection_generation,
                resources(2048, True),
            )
        fleet.registry.heartbeat(
            new.worker_id, new.boot_id, new.connection_generation, resources(2048)
        )
    else:
        fleet.registry.heartbeat(
            worker.worker_id, worker.boot_id, worker.connection_generation, resources(2048)
        )
    with pytest.raises(DomainError) as unavailable:
        reserve_automation(fleet)
    assert unavailable.value.code is ErrorCode.AUTOMATION_RUNTIME_UNAVAILABLE
    assert fleet.ledger.active_runs() == ()
    assert AutomationSessionDAO(fleet.database).active() == ()
    with fleet.database.read() as connection:
        assert connection.execute("SELECT COUNT(*) FROM browser_run_placements").fetchone()[0] == 0


def test_uncertain_automation_run_keeps_exact_worker_without_failover(fleet):
    profile = Profile("Automation")
    run = reserve_automation(fleet, profile)
    assert fleet.ledger.mark_remote_uncertain(
        run.ref, run.worker_id, run.worker_boot_id, run.connection_generation
    )
    ordinary = fleet.workers["ordinary"]
    fleet.registry.heartbeat(
        ordinary.worker_id, ordinary.boot_id, ordinary.connection_generation, resources(4096, True)
    )
    with pytest.raises(DomainError) as busy:
        reserve_automation(fleet, profile)
    assert busy.value.code is ErrorCode.PROFILE_BUSY
    assert [current.ref for current in fleet.ledger.active_runs()] == [run.ref]
    assert fleet.ledger.get(run.ref).worker_id == "accepted"


@pytest.mark.parametrize("invalid", [None, 1, "true", [], {}])
def test_reported_automation_readiness_requires_a_boolean(invalid):
    report = json.loads(json.dumps(asdict(resources(4096))))
    report["automation_ready"] = invalid
    with pytest.raises(ValueError, match="automation_ready"):
        metrics.NodeMetrics.from_report(**report)


def test_automation_readiness_cannot_replace_ordinary_engine_readiness():
    with pytest.raises(ValueError, match="Camoufox"):
        metrics.NodeMetrics(4096, None, 4096, ("chrome",), automation_ready=True)


@pytest.fixture
def accepted_runtime(tmp_path, monkeypatch):
    # Synthetic acceptance exercises the production loader; it is not native evidence.
    executable = tmp_path / "camoufox"
    executable.write_bytes(b"synthetic accepted browser")
    executable.chmod(0o700)
    executable.with_name("version.json").write_text('{"version":"159.0","release":"beta.43"}')
    contract = json.loads(
        (Path(__file__).parent / "fixtures/automation-contract-v1.json").read_text()
    )
    metadata = {
        **contract["runtime"],
        "browser_sha256": hashlib.sha256(executable.read_bytes()).hexdigest(),
    }
    wheel = "b" * 64
    entry = {
        "status": "ACCEPTED",
        "runtime": metadata,
        "myuri_wheel_sha256": wheel,
        "native_evidence": {
            "status": "PASS",
            "architecture": "x86_64",
            "pins_sha256": canonical_digest({"runtime": metadata, "myuri_wheel_sha256": wheel}),
            "checks": dict.fromkeys(runtime.NATIVE_CHECKS, True),
        },
    }
    document = {
        "format_version": 1,
        "contract_version": 1,
        "host_os": "linux",
        "runtimes": {"x86_64": entry},
    }
    manifest_path = tmp_path / "automation.json"
    manifest_path.write_text(json.dumps(document))
    monkeypatch.setenv("FOXPROFILE_AUTOMATION_MANIFEST", str(manifest_path))
    monkeypatch.setenv("FOXPROFILE_CAMOUFOX_EXECUTABLE", str(tmp_path / "unapproved-browser"))
    monkeypatch.setattr(runtime, "architecture_name", lambda: "x86_64")
    monkeypatch.setattr(runtime, "installed_package_runtime", lambda: metadata)
    monkeypatch.setattr(
        runtime.importlib.metadata,
        "distribution",
        lambda _: SimpleNamespace(
            read_text=lambda _: json.dumps({"archive_info": {"hashes": {"sha256": wheel}}})
        ),
    )
    monkeypatch.setattr(metrics, "_read_mem_available", lambda _: 8 << 30)
    monkeypatch.setattr(metrics, "_read_cgroup_headroom", lambda _: None)
    return SimpleNamespace(executable=executable, path=manifest_path, document=document)


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="Linux runtime acceptance")
@pytest.mark.parametrize("change", ["unconfigured", "unaccepted", "artifact"])
def test_metrics_recheck_optional_acceptance_without_disabling_ordinary_engine(
    accepted_runtime, monkeypatch, tmp_path, change
):
    def sample():
        return metrics.read_local_metrics(
            tmp_path, ("camoufox",), automation_executable=accepted_runtime.executable
        )

    before = sample()
    assert before.automation_ready
    if change == "unconfigured":
        monkeypatch.delenv("FOXPROFILE_AUTOMATION_MANIFEST")
    elif change == "unaccepted":
        accepted_runtime.document["runtimes"]["x86_64"]["status"] = "NOT_ACCEPTED"
        accepted_runtime.path.write_text(json.dumps(accepted_runtime.document))
    else:
        accepted_runtime.executable.write_bytes(b"modified browser artifact")
    after = sample()
    assert not after.automation_ready
    assert after.ready_engines == before.ready_engines == ("camoufox",)
    assert after.usable_memory_bytes == before.usable_memory_bytes


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="Linux runtime acceptance")
def test_worker_heartbeat_reports_acceptance_for_its_pinned_executable(accepted_runtime, tmp_path):
    agent = _agent(tmp_path)
    agent.manifest = replace(
        agent.manifest,
        runtime={"binaries": {"camoufox": {"path": str(accepted_runtime.executable)}}},
    )
    report = agent._heartbeat_sample()
    assert report["metrics"]["automation_ready"] is True
    parsed = metrics.NodeMetrics.from_report(**json.loads(json.dumps(report["metrics"])))
    assert parsed.automation_ready and parsed.ready_engines == ("camoufox",)


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="Linux runtime acceptance")
@pytest.mark.parametrize("change_at", ["before_dispatch", "during_download"])
def test_worker_rechecks_acceptance_before_staging_and_again_before_launch(
    accepted_runtime, tmp_path, monkeypatch, change_at
):
    monkeypatch.setenv("FOXPROFILE_EXT_ENABLED", "true")
    agent = _agent(tmp_path)
    agent.manifest = VerifiedManifest(
        MANIFEST,
        ("camoufox",),
        {"binaries": {"camoufox": {"path": str(accepted_runtime.executable)}}},
    )
    supervisor = RuntimeSupervisor(
        agent.database,
        data_dir=agent.state_dir / "profiles",
        code_root=tmp_path,
        runtime_paths=(),
        settings={"FOXPROFILE_CAMOUFOX_EXECUTABLE": str(accepted_runtime.executable)},
        worker_execution=True,
    )
    agent.runtime = WorkerRuntime(
        agent.database,
        agent.state_dir,
        agent.manifest,
        supervisor=supervisor,
        launcher=SimpleNamespace(
            start_thread=lambda *a, **kw: pytest.fail("unaccepted browser launched")
        ),
    )
    ref = BrowserRunRefDTO("profile-automation", "run-automation")
    payload = {**_startup_snapshot(tmp_path, agent, ref), "automation_mode": True}
    downloaded = []
    download = agent._download_snapshot

    async def download_then_change(*args):
        downloaded.append(True)
        await download(*args)
        if change_at == "during_download":
            accepted_runtime.executable.write_bytes(b"modified browser artifact")

    try:
        assert agent._metrics().automation_ready
        agent._download_snapshot = download_then_change
        if change_at == "before_dispatch":
            monkeypatch.delenv("FOXPROFILE_AUTOMATION_MANIFEST")
        expected = DomainError if change_at == "before_dispatch" else runtime.RuntimeUnavailable
        with pytest.raises(expected) as refused:
            asyncio.run(agent._start_command(ref, payload, 1))
        if change_at == "before_dispatch":
            assert refused.value.code is ErrorCode.AUTOMATION_RUNTIME_UNAVAILABLE
            assert downloaded == []
        else:
            assert downloaded == [True]
        assert agent.database.run_status(ref) is RunStatus.CANCELLED
        (proof,) = agent.database.stopped_proofs()
        assert proof["shutdown_kind"] == "pre-spawn" and proof["run_id"] == ref.run_id
        assert not agent.runtime.profile_directory(ref.run_id).exists()
    finally:
        supervisor.shutdown(0)
