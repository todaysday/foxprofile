"""Files cleanup and browser stop share one deadline without releasing uncertain runs."""

import signal
import sys
import threading
from pathlib import Path
from types import SimpleNamespace

import pytest

from foxprofile_ext.dto import BrowserRunRefDTO, ProcessIdentity
from foxprofile_ext.files import transfers
from foxprofile_ext.files.contracts import FilesOwner
from foxprofile_ext.runtime import coordinator as coordinator_module
from foxprofile_ext.runtime import processes
from foxprofile_ext.runtime.coordinator import RuntimeCoordinator
from foxprofile_ext.runtime.processes import RuntimeSupervisor
from foxprofile_ext.storage import ExtensionDatabase
from foxprofile_ext.storage.capacity import ProcessLiveness, RunRecord, RunStatus


@pytest.fixture
def clock(monkeypatch):
    class Clock:
        now = 100.0

        def monotonic(self):
            return self.now

        def sleep(self, delay):
            self.now += delay

    value = Clock()
    for module in (coordinator_module, processes, transfers):
        monkeypatch.setattr(module, "time", value)
    return value


def test_browser_timeout_does_not_receive_a_second_budget(clock):
    run = RunRecord(BrowserRunRefDTO("alpha", "run-a"), "local-host", RunStatus.RUNNING)
    started = threading.Event()
    drain_started = threading.Event()
    stop_budgets = []
    drain_budgets = []
    threads = []

    def stop(profile_id, run_id, timeout):
        assert (profile_id, run_id) == (run.ref.profile_id, run.ref.run_id)
        stop_budgets.append(timeout)
        if len(stop_budgets) == 1:
            threads.append(threading.current_thread())
            started.set()
            assert drain_started.wait(2)
        clock.sleep(timeout)
        return False

    def drain(current, timeout=10):
        assert current == run and started.wait(2)
        drain_budgets.append(timeout)
        drain_started.set()
        return True

    coordinator = SimpleNamespace(
        files=SimpleNamespace(cancel_run=lambda _: clock.sleep(2), drain=drain),
        runtime=SimpleNamespace(request_stop=stop),
    )
    assert RuntimeCoordinator._stop_local(coordinator, run, 10) is False
    assert stop_budgets == [8, 0]
    assert drain_budgets == [8]
    assert clock.now == 110
    assert all(not thread.is_alive() for thread in threads)


@pytest.mark.parametrize("drained", [False, True])
@pytest.mark.parametrize("timeout, drain_budget", [(10, 8), (30, 10)])
def test_files_drain_uses_remaining_budget_and_joins_browser(clock, drained, timeout, drain_budget):
    run = RunRecord(BrowserRunRefDTO("alpha", "run-a"), "local-host", RunStatus.RUNNING)
    started = threading.Event()
    drained_event = threading.Event()
    stop_budgets = []
    drain_budgets = []
    threads = []

    def stop(_profile_id, _run_id, timeout):
        threads.append(threading.current_thread())
        stop_budgets.append(timeout)
        started.set()
        assert drained_event.wait(2)
        return True

    def drain(_run, timeout=10):
        assert started.wait(2)
        drain_budgets.append(timeout)
        clock.sleep(timeout)
        drained_event.set()
        return drained

    coordinator = SimpleNamespace(
        files=SimpleNamespace(cancel_run=lambda _: clock.sleep(2), drain=drain),
        runtime=SimpleNamespace(request_stop=stop),
    )
    assert RuntimeCoordinator._stop_local(coordinator, run, timeout) is drained
    assert stop_budgets == [timeout - 2]
    assert drain_budgets == [drain_budget]
    assert clock.now == 102 + drain_budget
    assert all(not thread.is_alive() for thread in threads)


@pytest.fixture
def local_run(tmp_path, monkeypatch, clock):
    if not sys.platform.startswith("linux"):
        pytest.skip("Protected runtime and Files require Linux")
    database = ExtensionDatabase(tmp_path / "state.db")
    runtime = RuntimeSupervisor(
        database, data_dir=tmp_path / "data", code_root=Path.cwd(), runtime_paths=()
    )
    manager = transfers.TransferManager(database, tmp_path / "staging")
    ledger = runtime.ledger
    ref = ledger.reserve(("alpha",), runtime.host_id).newly_reserved[0]
    identity = ProcessIdentity(700004, 80)
    assert ledger.claim(ref, runtime.host_id, identity)
    assert ledger.mark_running(ref)
    runtime._owned_runs[ref.run_id] = ref
    descriptor = SimpleNamespace(
        host_id=runtime.host_id, supervisor=identity, boundary=None, namespace=None
    )
    monkeypatch.setattr(runtime.registry, "get", lambda _: SimpleNamespace(descriptor=descriptor))
    monkeypatch.setattr(processes, "probe_process", lambda *_: ProcessLiveness.DEAD)
    monkeypatch.setattr(runtime, "_probe_run", lambda *_: ProcessLiveness.DEAD)
    operation = manager.begin(
        FilesOwner.from_run(ledger.get(ref)), "download", 0, lambda: None, staged=False
    )
    files = SimpleNamespace(
        cancel_run=lambda run: manager.cancel_run(FilesOwner.from_run(run)),
        drain=lambda run, timeout=10: manager.drain(FilesOwner.from_run(run), timeout),
    )
    try:
        yield SimpleNamespace(
            runtime=runtime,
            ledger=ledger,
            run=ledger.get(ref),
            operation=operation,
            files=files,
            identity=identity,
        )
    finally:
        operation.close()
        manager.shutdown()
        runtime.close_unpublished()


@pytest.mark.parametrize(
    ("drain_time", "closed_during_drain", "expected"),
    [(3, False, True), (8, False, False), (8, True, True)],
)
def test_final_stop_reconciles_with_remaining_budget(
    local_run, clock, monkeypatch, drain_time, closed_during_drain, expected
):
    env = local_run
    first_stop_finished = threading.Event()
    stop_budgets = []
    drain_budgets = []
    request_stop = env.runtime.request_stop
    cancel_run = env.files.cancel_run
    drain_files = env.files.drain

    def stop(profile_id, run_id, timeout):
        stop_budgets.append(timeout)
        result = request_stop(profile_id, run_id, timeout)
        first_stop_finished.set()
        return result

    def cancel(run):
        cancel_run(run)
        clock.sleep(2)

    def drain(run, timeout=10):
        assert first_stop_finished.wait(2)
        drain_budgets.append(timeout)
        assert env.ledger.get(run.ref).status is RunStatus.STOPPING
        clock.sleep(drain_time)
        env.operation.close()
        if closed_during_drain:
            assert env.ledger.release_after_exit(run.ref, env.identity, env.runtime._probe_run)
        return drain_files(run, timeout)

    monkeypatch.setattr(env.runtime, "request_stop", stop)
    env.files.cancel_run = cancel
    env.files.drain = drain
    assert RuntimeCoordinator._stop_local(env, env.run, 10) is expected
    assert stop_budgets == [8, 8 - drain_time]
    assert drain_budgets == [8]
    assert clock.now == 102 + drain_time
    assert env.operation.closed.is_set()
    assert (env.ledger.get(env.run.ref).status is RunStatus.CLOSED) is expected
    assert (env.run.ref.run_id in env.runtime._owned_runs) is not expected


def test_zero_budget_observes_already_completed_stop(local_run, clock):
    env = local_run
    env.operation.close()
    assert env.ledger.release_after_exit(env.run.ref, env.identity, env.runtime._probe_run)
    assert RuntimeCoordinator._stop_local(env, env.run, 0) is True
    assert clock.now == 100
    assert env.run.ref.run_id not in env.runtime._owned_runs


def test_real_runtime_wait_cannot_renew_elapsed_budget(local_run, clock, monkeypatch):
    env = local_run
    env.operation.close()
    monkeypatch.setattr(processes, "probe_process", lambda *_: ProcessLiveness.LIVE)
    monkeypatch.setattr(env.runtime, "_probe_run", lambda *_: ProcessLiveness.LIVE)
    monkeypatch.setattr(processes, "process_identity", lambda _: env.identity)
    monkeypatch.setattr(processes.os, "kill", lambda *_: None)
    assert RuntimeCoordinator._stop_local(env, env.run, 0.15) is False
    assert clock.now == pytest.approx(100.15)
    assert env.ledger.get(env.run.ref).status is RunStatus.STOPPING
    assert env.runtime._owned_runs[env.run.ref.run_id] == env.run.ref


@pytest.mark.parametrize("liveness", list(ProcessLiveness))
def test_zero_budget_starts_stop_and_retains_unfinished_occupancy(
    local_run, clock, monkeypatch, liveness
):
    env = local_run
    signals = []
    monkeypatch.setattr(processes, "probe_process", lambda *_: liveness)
    monkeypatch.setattr(processes, "process_identity", lambda _: env.identity)
    monkeypatch.setattr(processes.os, "kill", lambda *args: signals.append(args))
    assert RuntimeCoordinator._stop_local(env, env.run, 0) is False
    assert clock.now == 100
    assert env.ledger.get(env.run.ref).status is RunStatus.STOPPING
    assert env.runtime._owned_runs[env.run.ref.run_id] == env.run.ref
    assert env.operation.cancel.is_set() and not env.operation.closed.is_set()
    assert not transfers.files_quiescent(env.ledger.database, env.run.ref)
    assert signals == (
        [(env.identity.pid, signal.SIGTERM)] if liveness is ProcessLiveness.LIVE else []
    )


@pytest.mark.parametrize("timeout", [0, 0.25, float("nan")])
def test_stop_without_files_preserves_direct_runtime_call(timeout):
    run = RunRecord(BrowserRunRefDTO("alpha", "run-a"), "local-host", RunStatus.RUNNING)
    calls = []
    coordinator = SimpleNamespace(
        files=None,
        runtime=SimpleNamespace(request_stop=lambda *args: calls.append(args) or True),
    )
    assert RuntimeCoordinator._stop_local(coordinator, run, timeout) is True
    assert len(calls) == 1
    assert calls[0][:2] == (run.ref.profile_id, run.ref.run_id)
    assert calls[0][2] is timeout


@pytest.mark.parametrize("timeout", [-1, True, None, float("nan"), float("inf")])
def test_files_stop_rejects_invalid_timeout_without_starting_cleanup(timeout):
    run = RunRecord(BrowserRunRefDTO("alpha", "run-a"), "local-host", RunStatus.RUNNING)
    coordinator = SimpleNamespace(files=object())
    assert RuntimeCoordinator._stop_local(coordinator, run, timeout) is False
