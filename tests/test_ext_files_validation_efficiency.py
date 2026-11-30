"""Bounded exact-target validation costs and unchanged live-state boundaries."""

from __future__ import annotations

import ast
import asyncio
import hashlib
import json
import os
import sqlite3
import time
from dataclasses import asdict, replace
from pathlib import Path
from types import SimpleNamespace
from uuid import UUID

import pytest

from foxprofile_ext.catalog import CatalogOperationError
from foxprofile_ext.dto import BrowserRunRefDTO, ProfileRefDTO
from foxprofile_ext.errors import DomainError, ErrorCode
from foxprofile_ext.files.contracts import CHUNK_BYTES, FilesError, FilesOwner
from foxprofile_ext.files.storage import Downloads
from foxprofile_ext.policy import require_profile_access
from foxprofile_ext.storage.capacity import ProcessLiveness
from foxprofile_ext.workers.execution import WorkerExecutionDatabase
from foxprofile_ext.workers.files import WorkerFiles, _Operation
from src.api.routes.ext_files import _FileResponse

from .test_ext_files_http import PASSWORD
from .test_ext_files_http import env as env


@pytest.fixture
def master(env, monkeypatch):
    # Exercise the production callbacks without constructing browser supervisors.
    source = Path(__file__).parents[1] / "foxprofile_ext/runtime_factory.py"
    factory = next(
        node
        for node in ast.parse(source.read_text()).body
        if isinstance(node, ast.FunctionDef) and node.name == "build_run_coordinator"
    )
    definitions = [
        node
        for node in factory.body
        if isinstance(node, ast.FunctionDef) and node.name in {"profile_by_id", "authorize"}
    ]
    assert len(definitions) == 2
    namespace = {
        "catalog": env.files.application._catalog,
        "auth_service": env.auth,
        "assignments": env.files.application._assignments,
        "CatalogOperationError": CatalogOperationError,
        "DomainError": DomainError,
        "ErrorCode": ErrorCode,
        "ProfileRefDTO": ProfileRefDTO,
        "require_profile_access": require_profile_access,
    }
    exec(compile(ast.Module(body=definitions, type_ignores=[]), str(source), "exec"), namespace)
    monkeypatch.setattr(env.files.coordinator, "authorize", namespace["authorize"])
    env.actor = env.auth.login("alice", PASSWORD).principal
    env.target = env.files.resolve(env.actor, env.alpha.profile_id)
    return env


def _catalog_size(master, count):
    path = master.files.application._catalog.manager.profiles_file
    values = json.loads(path.read_text())
    for index in range(count - len(values)):
        name = f"retained-profile-{index:04d}"
        values[name] = {
            **values[master.alpha.name],
            "name": name,
            "profile_id": str(UUID(int=index + 1)),
        }
    path.write_text(json.dumps(values))


def _master_counters(master, patch):
    counts = {"reloads": 0, "connections": 0, "active_run_scans": 0, "revalidations": 0}
    methods = (
        (master.files.application._catalog.manager, "reload_profiles", "reloads"),
        (master.database, "_connect", "connections"),
        (master.ledger, "active_runs", "active_run_scans"),
        (master.files, "revalidate", "revalidations"),
    )

    def count_calls(method, key):
        def counted(*args, **kwargs):
            counts[key] += 1
            return method(*args, **kwargs)

        return counted

    for instance, name, key in methods:
        patch.setattr(instance, name, count_calls(getattr(instance, name), key))
    return counts


@pytest.mark.parametrize("profile_count", [2, 1000])
@pytest.mark.parametrize("mutation", [False, True])
def test_master_loads_profile_once_per_boundary(
    master, monkeypatch, record_property, profile_count, mutation
):
    _catalog_size(master, profile_count)
    with monkeypatch.context() as patch:
        counts = _master_counters(master, patch)
        started = time.perf_counter()
        for _ in range(20):
            master.files.revalidate(master.target, mutation=mutation)
        measurement = {
            "profiles": profile_count,
            "mutation": mutation,
            **counts,
            "elapsed_seconds": time.perf_counter() - started,
        }
    record_property("measurement", json.dumps(measurement))
    assert counts["revalidations"] == 20
    assert counts["reloads"] == 20, measurement
    assert counts["active_run_scans"] == 0, measurement


async def _response(args, messages):
    async def receive():
        await asyncio.Event().wait()

    async def send(message):
        messages.append(message)

    await _FileResponse(*args)({"type": "http"}, receive, send)


def _master_download(master):
    content = b"x" * (3 * CHUNK_BYTES + 7)
    target = master.target
    with Downloads(target.root, target.owner.run_scope) as directory:
        (target.root / "Downloads" / "chunked.bin").write_bytes(content)
        item = directory.metadata("chunked.bin")
    args = master.files.download(
        master.actor,
        master.alpha.profile_id,
        "chunked.bin",
        target.owner.run_scope,
        item["entry_version"],
    )
    return content, args


@pytest.mark.parametrize("profile_count", [2, 1000])
def test_master_stream_preserves_output_and_validation_boundaries(
    master, monkeypatch, record_property, profile_count
):
    _catalog_size(master, profile_count)
    content, args = _master_download(master)
    messages = []
    with monkeypatch.context() as patch:
        counts = _master_counters(master, patch)
        started = time.perf_counter()
        asyncio.run(_response(args, messages))
        elapsed = time.perf_counter() - started
    bodies = [message.get("body", b"") for message in messages if message["type"].endswith("body")]
    assert b"".join(bodies) == content
    assert args[0].closed.is_set() and not master.files.transfers._operations
    measurement = {
        "profiles": profile_count,
        **counts,
        "chunks": sum(bool(body) for body in bodies),
        "bytes": len(content),
        "digest": hashlib.sha256(content).hexdigest(),
        "elapsed_seconds": elapsed,
        "closed": True,
    }
    record_property("measurement", json.dumps(measurement))
    assert measurement["chunks"] == 4
    assert counts["revalidations"] >= 12
    assert counts["reloads"] == counts["revalidations"], measurement
    assert counts["active_run_scans"] == 0, measurement


@pytest.mark.parametrize(
    "change,code",
    [
        ("assignment", ErrorCode.FORBIDDEN_OR_NOT_FOUND),
        ("account", ErrorCode.AUTH_REQUIRED),
        ("session", ErrorCode.AUTH_REQUIRED),
        ("removed_profile", ErrorCode.FORBIDDEN_OR_NOT_FOUND),
        ("pending_profile", ErrorCode.FORBIDDEN_OR_NOT_FOUND),
        ("renamed_profile", "stale_run"),
        ("data_root", "stale_run"),
        ("replacement_run", "stale_run"),
        ("stopping", "stale_run"),
        ("foreign_host", "stale_run"),
        ("runtime_host", "stale_run"),
        ("missing_process", "stale_run"),
        ("missing_descriptor", "stale_run"),
        ("changed_supervisor", "stale_run"),
        ("dead_process", "stale_run"),
        ("unknown_process", "stale_run"),
        ("barrier", "stale_run"),
    ],
)
def test_master_rechecks_changed_target(master, monkeypatch, change, code):
    target = master.target
    master.files.revalidate(target)
    catalog = master.files.application._catalog
    runtime = master.files.coordinator.runtime
    if change == "assignment":
        master.files.application._assignments.replace_for_user("alice", [])
    elif change == "account":
        master.users.set_active("alice", False)
    elif change == "session":
        master.auth.logout(target.actor)
    elif change in {"removed_profile", "renamed_profile"}:
        path = catalog.manager.profiles_file
        values = json.loads(path.read_text())
        profile = values.pop(target.profile.name)
        if change == "renamed_profile":
            values["renamed-profile"] = {**profile, "name": "renamed-profile"}
        path.write_text(json.dumps(values))
    elif change == "pending_profile":
        catalog.operations.begin("pending-rename", "rename", target.profile.profile_id, time.time())
    elif change == "data_root":
        master.files.data_dir = target.root.parent / "replacement-root"
    elif change == "replacement_run":
        assert master.ledger.release_after_exit(
            target.run.ref, master.identity, lambda *_: ProcessLiveness.DEAD
        )
        replacement = master.ledger.reserve((target.profile.profile_id,), "host").runs[0]
        assert runtime.registry.register_supervisor(replacement.ref, "host", master.identity)
        assert master.ledger.mark_running(replacement.ref)
    elif change == "runtime_host":
        runtime.host_id = "another-host"
    elif change in {"dead_process", "unknown_process"}:
        value = ProcessLiveness.DEAD if change == "dead_process" else ProcessLiveness.UNKNOWN
        monkeypatch.setattr(runtime, "_probe_run", lambda *_: value)
    else:
        statements = {
            "stopping": "UPDATE browser_runs SET status = 'stopping' WHERE run_id = ?",
            "foreign_host": "UPDATE browser_runs SET host_id = 'another-host' WHERE run_id = ?",
            "missing_process": "UPDATE browser_runs SET pid = NULL, start_ticks = NULL WHERE run_id = ?",
            "missing_descriptor": "DELETE FROM runtime_descriptors WHERE run_id = ?",
            "changed_supervisor": "UPDATE runtime_descriptors SET supervisor_start_ticks = supervisor_start_ticks + 1 WHERE run_id = ?",
            "barrier": "INSERT INTO profile_file_run_barriers (run_id, profile_id) SELECT run_id, profile_id FROM browser_runs WHERE run_id = ?",
        }
        with master.database.transaction() as connection:
            connection.execute(statements[change], (target.owner.run_id,))
    with pytest.raises((DomainError, FilesError)) as rejected:
        master.files.revalidate(target)
    assert rejected.value.code == code


def test_master_rechecks_mutation_owner_without_blocking_reads(master):
    master.files.revalidate(master.target, mutation=True)
    with master.database.transaction() as connection:
        connection.execute(
            "UPDATE browser_runs SET automation_session_id = 'synthetic-owner' WHERE run_id = ?",
            (master.target.owner.run_id,),
        )
    master.files.revalidate(master.target)
    with pytest.raises(FilesError, match="profile_busy"):
        master.files.revalidate(master.target, mutation=True)


def test_master_revocation_after_read_prevents_send(master):
    _, args = _master_download(master)
    operation, source, metadata, check = args

    class RevokingReader:
        def read(self, size):
            value = source.read(size)
            if value:
                master.users.set_active("alice", False)
            return value

    messages = []
    asyncio.run(_response((operation, RevokingReader(), metadata, check), messages))
    assert [message["status"] for message in messages if message["type"].endswith("start")] == [401]
    body = b"".join(message.get("body", b"") for message in messages)
    assert json.loads(body)["detail"]["code"] == ErrorCode.AUTH_REQUIRED.value
    assert operation.closed.is_set()


@pytest.mark.parametrize(
    "change",
    [
        "worker_id",
        "worker_boot_id",
        "connection_generation",
        "host_id",
        "renamed_profile",
        "lost_connection",
    ],
)
def test_master_rechecks_exact_remote_owner(master, monkeypatch, change):
    current = replace(
        master.target.run,
        host_id="worker:worker-a:boot-a",
        worker_id="worker-a",
        worker_boot_id="boot-a",
        connection_generation=7,
    )
    monkeypatch.setattr(master.ledger, "active_runs", lambda: (current,))
    monkeypatch.setattr(master.ledger, "get", lambda _ref: current)

    def connection_for(_run):
        if change == "lost_connection" and disconnected:
            raise DomainError(ErrorCode.WORKER_UNAVAILABLE)

    disconnected = False
    monkeypatch.setattr(
        master.files.coordinator,
        "hub",
        SimpleNamespace(connection_for=connection_for),
        raising=False,
    )
    target = master.files.resolve(master.actor, master.alpha.profile_id)
    master.files.revalidate(target)
    if change == "lost_connection":
        disconnected = True
    elif change == "renamed_profile":
        catalog = master.files.application._catalog
        catalog.rename("alice", master.alpha.profile_id, "renamed-profile")
    else:
        value = 8 if change == "connection_generation" else "replacement"
        current = replace(current, **{change: value})
    with pytest.raises(FilesError, match="stale_run"):
        master.files.revalidate(target)


@pytest.fixture
def worker(tmp_path):
    root = tmp_path / "profiles" / "target-run"
    root.mkdir(parents=True)
    database = WorkerExecutionDatabase(tmp_path / "worker.sqlite")
    owner = FilesOwner("target-profile", "target-run", "synthetic-worker", "synthetic-boot", 7)
    ref = BrowserRunRefDTO(owner.profile_id, owner.run_id)
    context = {
        **asdict(owner),
        "data_dir": str(root),
        "manual_sessions": {"nested": {"state": "open"}},
    }
    assert database.reserve_exact(ref, "synthetic-host", context=context)
    with database.transaction() as connection:
        connection.execute(
            "UPDATE browser_runs SET status = 'running' WHERE run_id = ?", (owner.run_id,)
        )
    agent = SimpleNamespace(
        database=database,
        worker_id=owner.worker_id,
        boot_id=owner.worker_boot_id,
        connection_generation=7,
        runtime=SimpleNamespace(profile_directory=lambda _: root),
        _master_endpoint=lambda url: url,
    )
    files = WorkerFiles(agent)
    operation = _Operation(
        "a" * 32,
        owner,
        "synthetic-user",
        "download",
        "chunked.bin",
        3 * CHUNK_BYTES + 7,
        None,
        None,
        time.monotonic() + 20,
        None,
    )
    return SimpleNamespace(
        root=root,
        database=database,
        owner=owner,
        ref=ref,
        context=context,
        agent=agent,
        files=files,
        operation=operation,
    )


def _context_map(worker, count):
    contexts = {worker.owner.run_id: worker.context}
    for index in range(count - 1):
        run_id = f"retained-run-{index:04d}"
        contexts[run_id] = {
            **worker.context,
            "run_id": run_id,
            "profile_id": f"retained-profile-{index:04d}",
            "manual_sessions": {"retained": {"state": "closing", "description": "x" * 1024}},
        }
    encoded = json.dumps(contexts, separators=(",", ":"))
    assert len(encoded.encode()) < 4 * 1024**2
    with worker.database.transaction() as connection:
        connection.execute(
            "UPDATE capacity_recovery SET run_context_json = ? WHERE singleton = 1", (encoded,)
        )
    return encoded


def _decode_counts(patch, encoded):
    counts = {"full_map_decodes": 0, "decoded_bytes": 0}
    loads = json.loads

    def counted(value, *args, **kwargs):
        if value == encoded:
            counts["full_map_decodes"] += 1
            counts["decoded_bytes"] += len(value.encode())
        return loads(value, *args, **kwargs)

    patch.setattr(json, "loads", counted)
    return counts


@pytest.mark.parametrize("context_count", [1, 1001])
def test_worker_decodes_unchanged_contexts_once(
    worker, monkeypatch, record_property, context_count
):
    encoded = _context_map(worker, context_count)
    with monkeypatch.context() as patch:
        counts = _decode_counts(patch, encoded)
        started = time.perf_counter()
        for _ in range(100):
            worker.files._check(worker.operation)
        measurement = {
            "contexts": context_count,
            "map_bytes": len(encoded.encode()),
            "checks": 100,
            **counts,
            "elapsed_seconds": time.perf_counter() - started,
        }
    record_property("measurement", json.dumps(measurement))
    assert counts["full_map_decodes"] == 1, measurement


@pytest.mark.skipif(os.name != "posix", reason="Downloads streaming uses POSIX directory FDs")
@pytest.mark.parametrize("context_count", [1, 1001])
def test_worker_stream_preserves_output_and_decodes_once(
    worker, monkeypatch, record_property, context_count
):
    encoded = _context_map(worker, context_count)
    content = b"x" * worker.operation.size_bytes
    with Downloads(worker.root, worker.owner.run_scope) as directory:
        (worker.root / "Downloads" / worker.operation.name).write_bytes(content)
        item = directory.metadata(worker.operation.name)
    received = []

    class Sink:
        def post(self, _url, *, data, **_kwargs):
            self.data = data
            return self

        async def __aenter__(self):
            async for chunk in self.data:
                received.append(chunk)

            async def read(_size):
                return b""

            return SimpleNamespace(status=200, content=SimpleNamespace(read=read))

        async def __aexit__(self, *_):
            return False

    worker.agent.session = Sink()

    async def download():
        operation = worker.operation
        operation.loop = asyncio.get_running_loop()
        operation.entry_version = item["entry_version"]
        try:
            result = await worker.files._download(
                operation,
                {"token": "synthetic-file-token-123", "url": "https://master.example.test/unused"},
            )
            assert result == {"item": item, "digest": hashlib.sha256(content).hexdigest()}
        finally:
            worker.files._close(operation)
        await asyncio.wait_for(operation.done.wait(), 1)

    with monkeypatch.context() as patch:
        counts = _decode_counts(patch, encoded)
        started = time.perf_counter()
        asyncio.run(download())
        elapsed = time.perf_counter() - started
    assert b"".join(received) == content and len(received) == 4
    assert worker.operation.done.is_set() and not worker.files._operations
    measurement = {
        "contexts": context_count,
        "map_bytes": len(encoded.encode()),
        **counts,
        "chunks": len(received),
        "bytes": len(content),
        "digest": hashlib.sha256(content).hexdigest(),
        "elapsed_seconds": elapsed,
        "closed": True,
    }
    record_property("measurement", json.dumps(measurement))
    assert counts["full_map_decodes"] == 1, measurement


@pytest.mark.parametrize(
    "change",
    [
        "profile_id",
        "worker_id",
        "worker_boot_id",
        "connection_generation",
        "data_dir",
        "missing_context",
        "run_status",
        "agent_generation",
        "closed_barrier",
        "runtime_directory",
    ],
)
def test_worker_rechecks_changed_state_from_another_writer(worker, change):
    worker.files._check(worker.operation)
    writer = WorkerExecutionDatabase(worker.database.path)
    if change in {"profile_id", "worker_id", "worker_boot_id", "data_dir"}:
        writer.update_run_context(worker.owner.run_id, **{change: "replacement"})
    elif change == "connection_generation":
        writer.update_run_context(worker.owner.run_id, connection_generation=8)
    elif change == "missing_context":
        with writer.transaction() as connection:
            connection.execute(
                "UPDATE capacity_recovery SET run_context_json = '{}' WHERE singleton = 1"
            )
    elif change == "run_status":
        with writer.transaction() as connection:
            connection.execute(
                "UPDATE browser_runs SET status = 'stopping' WHERE run_id = ?",
                (worker.owner.run_id,),
            )
    elif change == "agent_generation":
        worker.agent.connection_generation = 8
    elif change == "closed_barrier":
        worker.files._closed_runs.add((worker.owner.profile_id, worker.owner.run_id))
    else:
        worker.agent.runtime.profile_directory = lambda _: worker.root / "replacement"
    with pytest.raises(FilesError, match="stale_run"):
        worker.files._check(worker.operation)


@pytest.mark.parametrize("writer", ["put", "update", "stop_proof", "raw_sql", "replace"])
def test_worker_context_refreshes_after_every_writer(worker, writer):
    assert worker.database.run_context(worker.owner.run_id) == worker.context
    replacement = {**worker.context, "data_dir": str(worker.root / "replacement")}
    external = WorkerExecutionDatabase(worker.database.path)
    if writer == "put":
        external.put_run_context(worker.owner.run_id, replacement)
    elif writer == "update":
        external.update_run_context(worker.owner.run_id, data_dir=replacement["data_dir"])
    elif writer == "stop_proof":
        external.record_stop_proof(worker.owner.run_id, {"reason": "clean"}, context=replacement)
    else:
        statement = (
            "UPDATE capacity_recovery SET run_context_json = ? WHERE singleton = 1"
            if writer == "raw_sql"
            else "INSERT OR REPLACE INTO capacity_recovery (singleton, blocked, run_context_json) VALUES (1, 0, ?)"
        )
        with sqlite3.connect(worker.database.path) as connection:
            connection.execute(statement, (json.dumps({worker.owner.run_id: replacement}),))
    assert worker.database.run_context(worker.owner.run_id) == replacement
    with pytest.raises(FilesError, match="stale_run"):
        worker.files._check(worker.operation)


def test_worker_context_returns_detached_nested_values(worker):
    context = worker.database.run_context(worker.owner.run_id)
    context["data_dir"] = "changed-by-caller"
    context["manual_sessions"]["nested"]["state"] = "changed-by-caller"
    assert worker.database.run_context(worker.owner.run_id) == worker.context
    worker.files._check(worker.operation)


@pytest.mark.parametrize("corrupt", ["[]", "null", "{", '{"unrelated": null}'])
def test_worker_context_rechecks_corrupt_maps_after_success(worker, corrupt):
    worker.files._check(worker.operation)
    with sqlite3.connect(worker.database.path) as connection:
        connection.execute(
            "UPDATE capacity_recovery SET run_context_json = ? WHERE singleton = 1", (corrupt,)
        )
    for _ in range(2):
        with pytest.raises((RuntimeError, json.JSONDecodeError)):
            worker.files._check(worker.operation)


def test_worker_revision_initializes_existing_state_and_survives_reopen(tmp_path):
    path = tmp_path / "existing.sqlite"
    with sqlite3.connect(path) as connection:
        connection.execute(
            "CREATE TABLE capacity_recovery (singleton INTEGER PRIMARY KEY, blocked INTEGER NOT NULL, "
            "run_context_json TEXT NOT NULL DEFAULT '{}', stopped_proofs_json TEXT NOT NULL DEFAULT '{}')"
        )
        connection.execute(
            "INSERT INTO capacity_recovery (singleton, blocked, run_context_json) VALUES (1, 0, ?)",
            (json.dumps({"existing-run": {"data_dir": "original"}}),),
        )
    database = WorkerExecutionDatabase(path)
    assert database.run_context("existing-run") == {"data_dir": "original"}
    reopened = WorkerExecutionDatabase(path)
    reopened.update_run_context("existing-run", data_dir="replacement")
    assert database.run_context("existing-run") == {"data_dir": "replacement"}


def test_worker_context_refreshes_after_terminal_acknowledgement(worker):
    worker.database.record_stop_proof(worker.owner.run_id, {"reason": "clean"})
    assert worker.database.run_context(worker.owner.run_id) == worker.context
    external = WorkerExecutionDatabase(worker.database.path)
    with external.transaction() as connection:
        connection.execute(
            "UPDATE browser_runs SET status = 'closed' WHERE run_id = ?", (worker.owner.run_id,)
        )
    assert external.acknowledge_terminal_run(worker.owner.run_id)
    context = worker.database.run_context(worker.owner.run_id)
    assert context["terminal_acknowledged"] is True
    assert "data_dir" not in context and "manual_sessions" not in context


def test_worker_rolled_back_context_write_preserves_cached_state(worker):
    assert worker.database.run_context(worker.owner.run_id) == worker.context
    with pytest.raises(RuntimeError, match="rollback"), worker.database.transaction() as connection:
        connection.execute(
            "UPDATE capacity_recovery SET run_context_json = '{}' WHERE singleton = 1"
        )
        raise RuntimeError("rollback")
    assert worker.database.run_context(worker.owner.run_id) == worker.context
    worker.files._check(worker.operation)
