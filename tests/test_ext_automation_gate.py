"""One durable automation gate covers application, UI, HTTP, MCP and manual entry points."""

import asyncio
import io
import urllib.error
import urllib.parse
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from threading import Barrier
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from foxprofile_ext.capacity import CapacityService
from foxprofile_ext.desktop import DesktopBinding
from foxprofile_ext.dto import ProcessIdentity
from foxprofile_ext.errors import DomainError, ErrorCode
from foxprofile_ext.runtime.coordinator import RuntimeCoordinator
from foxprofile_ext.storage import (
    CatalogOperationDAO,
    ExtensionDatabase,
    ManualLeaseDAO,
)
from foxprofile_ext.storage.automation import AutomationSessionDAO
from foxprofile_ext.storage.capacity import RunStatus
from src.api import dependencies
from src.api.routes import browser, page, profiles
from tests.test_ext_access import access as access
from tests.test_ext_automation_admission import SERVICE, reserve, session_callback
from tests.test_ext_distributed_integration import cluster as cluster
from tests.test_ext_manual_service import env as env


@pytest.fixture
def manual_env(env):
    return env


def busy(effect):
    with pytest.raises(DomainError) as caught:
        effect()
    assert caught.value.code is ErrorCode.PROFILE_BUSY


@pytest.mark.parametrize("state", ["starting", "ready", "attached", "stopping", "recovering"])
def test_durable_gate_survives_run_cancellation_and_blocks_profile_mutations(access, state):
    app, ledger = access["app"], access["ledger"]
    profile = next(p for p in access["catalog"].list_profiles() if p.name == "Profile A")
    run = reserve(ledger.database, profile.profile_id)
    assert ledger.cancel_unclaimed(run.ref)
    with ledger.database.transaction() as connection:
        connection.execute("UPDATE automation_sessions SET state = ?", (state,))
    actor = access["user_a"]
    identifier = f"id:{profile.profile_id}"
    effects = []
    for effect in (
        lambda: app.start_profile(actor, identifier),
        lambda: app.control_run(actor, identifier, "navigate", {"url": "https://example.test"}),
        lambda: app.perform_profile(actor, identifier, lambda _: effects.append("helper")),
        lambda: app.update_profile(actor, identifier, {"proxy": "http://user:pass@192.0.2.4:8080"}),
        lambda: app.delete_profile(actor, identifier),
        lambda: app.delete_profiles(actor, [identifier]),
        lambda: ledger.reserve([profile.profile_id], "master-fixture"),
        lambda: access["catalog"].rename(actor.subject_id, profile.profile_id, "New Name"),
        lambda: access["catalog"].delete(actor.subject_id, profile.profile_id),
        lambda: CatalogOperationDAO(ledger.database).begin(
            "competing-recovery", "rename", profile.profile_id, 100
        ),
    ):
        busy(effect)
    assert effects == []
    assert access["coordinator"].calls == []
    assert access["coordinator"].effect_calls == []
    assert app.list_profiles(actor)[0].profile_id == profile.profile_id
    snapshot = app.profile_snapshot(actor, identifier)
    snapshot.name = "Detached metadata"
    assert app.profile_snapshot(actor, identifier).name == profile.name
    assert app.run_status(actor, identifier).profile_id == profile.profile_id
    assert app.stop_run(actor, identifier)


def test_batch_checks_every_lease_before_starting_any_profile(access):
    app, ledger = access["app"], access["ledger"]
    first, second = access["catalog"].list_profiles()[:2]
    reserve(ledger.database, second.profile_id)
    busy(lambda: app.start_profiles(access["admin"], [first.profile_id, second.profile_id]))
    assert access["coordinator"].calls == []
    assert {run.ref.profile_id for run in ledger.active_runs()} == {second.profile_id}


def test_desktop_launch_cookie_and_config_callbacks_use_same_gate(access):
    app, ledger = access["app"], access["ledger"]
    profile = next(p for p in access["catalog"].list_profiles() if p.name == "Profile A")
    reserve(ledger.database, profile.profile_id)
    session = SimpleNamespace(application=app)
    binding = DesktopBinding(session, access["user_a"])
    session.binding = binding
    busy(lambda: binding.bl.start_profiles([profile.profile_id]))
    busy(lambda: binding.cookies(profile.profile_id))
    busy(lambda: binding.fingerprint(profile.profile_id, reset=True))
    busy(lambda: binding.pm.update_profile(profile.profile_id, profile.name, "", "linux"))
    assert binding.pm.list_profiles()[0].profile_id == profile.profile_id
    assert binding.bl.is_running(profile.profile_id)
    assert binding.profile(profile.profile_id).name == profile.name
    assert binding.bl.stop_profile(profile.profile_id)


def test_personal_profile_access_allows_exact_stop_and_revokes_before_effect(access, tmp_path):
    app, ledger = access["app"], access["ledger"]
    profile = next(p for p in access["catalog"].list_profiles() if p.name == "Profile A")
    run = reserve(ledger.database, profile.profile_id)
    assert ledger.claim(run.ref, run.host_id, ProcessIdentity(10203, 20405))
    assert ledger.mark_running(run.ref, track_local_data=True)
    stops = []

    def authorize(actor, ref):
        actor = app.current_principal(actor)
        assert app.resolve_profile(actor, f"id:{ref.profile_id}") == ref
        return actor

    def stop(profile_id, run_id, timeout):
        assert (
            AutomationSessionDAO(ledger.database).active_for_profile(profile_id).state == "stopping"
        )
        stops.append((profile_id, run_id))
        return False

    app._run_coordinator = RuntimeCoordinator(
        CapacityService(ledger, access["assignments"]),
        ledger,
        SimpleNamespace(host_id=run.host_id, request_stop=stop),
        SimpleNamespace(),
        profile_by_id=access["catalog"].get_profile,
        authorize=authorize,
        lock_path=str(tmp_path / "stop.lock"),
    )
    with pytest.raises(DomainError) as foreign:
        app.stop_run(access["user_b"], profile.profile_id)
    assert foreign.value.code is ErrorCode.FORBIDDEN_OR_NOT_FOUND
    assert stops == []
    assert not app.stop_run(access["user_a"], profile.profile_id)
    assert stops == [(profile.profile_id, run.ref.run_id)]
    assert ledger.active_runs()[0].ref == run.ref
    busy(lambda: app.control_run(access["user_a"], profile.profile_id, "click"))


def http_app(access):
    app = FastAPI()
    app.state.container = SimpleNamespace(protected_application=access["app"])
    app.include_router(browser.router, prefix="/api/v1")
    app.include_router(page.router, prefix="/api/v1")
    app.include_router(profiles.router, prefix="/api/v1")
    app.dependency_overrides[dependencies.get_optional_principal] = lambda: access["user_a"]
    app.dependency_overrides[dependencies.get_profile_manager] = lambda: SimpleNamespace()
    app.dependency_overrides[dependencies.get_browser_launcher] = lambda: SimpleNamespace(
        is_running=lambda _: True
    )
    app.dependency_overrides[dependencies.get_event_bus] = lambda: SimpleNamespace(
        emit=lambda: None
    )
    return app


def test_http_launch_page_controller_helper_and_config_gate_while_status_and_stop_work(access):
    profile = next(p for p in access["catalog"].list_profiles() if p.name == "Profile A")
    reserve(access["ledger"].database, profile.profile_id)
    with TestClient(http_app(access)) as client:
        for method, suffix, body in (
            ("POST", f"/browser/{profile.profile_id}/launch", None),
            (
                "POST",
                f"/browser/{profile.profile_id}/page/navigate",
                {"url": "https://example.test"},
            ),
            ("GET", f"/profiles/{profile.profile_id}/cookies", None),
            ("PATCH", f"/profiles/{profile.profile_id}", {"timezone": "Europe/Paris"}),
        ):
            response = client.request(method, "/api/v1" + suffix, json=body)
            assert response.status_code == 409, response.text
            assert response.json()["detail"]["code"] == "PROFILE_BUSY"
        assert client.get(f"/api/v1/browser/{profile.profile_id}/status").status_code == 200
        metadata = client.get(f"/api/v1/profiles/{profile.profile_id}")
        assert metadata.status_code == 200 and metadata.json()["name"] == profile.name
        assert client.post(f"/api/v1/browser/{profile.profile_id}/stop").status_code == 200
    assert access["coordinator"].calls == []
    assert [effect[0] for effect in access["coordinator"].effect_calls] == [
        "status",
        "status",
        "stop",
    ]


def test_mcp_launch_and_input_receive_same_api_busy_without_effect(access, monkeypatch):
    pytest.importorskip("mcp.server.fastmcp")
    from src.mcp_server import server

    profile = next(p for p in access["catalog"].list_profiles() if p.name == "Profile A")
    reserve(access["ledger"].database, profile.profile_id)
    with TestClient(http_app(access)) as client:

        def urlopen(request, timeout):
            path = urllib.parse.urlsplit(request.full_url).path
            response = client.request(
                request.method, path, content=request.data, headers=dict(request.header_items())
            )
            if response.status_code >= 400:
                raise urllib.error.HTTPError(
                    request.full_url,
                    response.status_code,
                    "fixture",
                    {},
                    io.BytesIO(response.content),
                )
            return io.BytesIO(response.content)

        monkeypatch.setattr(server.urllib.request, "urlopen", urlopen)
        for action in (
            server.launch_profile(profile.profile_id),
            server.browser_navigate(profile.profile_id, "https://example.test"),
        ):
            with pytest.raises(server.FoxProfileError, match="PROFILE_BUSY"):
                asyncio.run(action)
    assert access["coordinator"].calls == []
    assert access["coordinator"].effect_calls == []


def test_manual_create_and_raw_lease_admission_reject_automation_before_helper(manual_env):
    reserve(manual_env.database)
    busy(lambda: manual_env.service.create(manual_env.alice, "profile-a"))
    busy(
        lambda: manual_env.leases.acquire(
            "manual", "alice", "personal-a", "profile-a", "run-a", "host-a", 100, 1000, 1060
        )
    )
    assert manual_env.backend.starts == []
    assert manual_env.leases.current() is None


def test_manual_and_automation_race_across_connections_has_only_one_owner(manual_env):
    barrier = Barrier(2)
    path = manual_env.database.path

    def manual():
        dao = ManualLeaseDAO(ExtensionDatabase(path))
        barrier.wait(3)
        try:
            dao.acquire(
                "manual", "alice", "personal-a", "profile-a", "run-a", "host-a", 100, 1000, 1060
            )
            return "manual"
        except DomainError as error:
            assert error.code is ErrorCode.PROFILE_BUSY
            return None

    def automation():
        database = ExtensionDatabase(path)
        barrier.wait(3)
        try:
            reserve(database)
            return "automation"
        except DomainError as error:
            assert error.code is ErrorCode.PROFILE_BUSY
            return None

    with ThreadPoolExecutor(max_workers=2) as executor:
        results = [executor.submit(manual), executor.submit(automation)]
        assert sum(future.result(5) is not None for future in results) == 1
    assert (
        sum(
            (
                manual_env.leases.current() is not None,
                AutomationSessionDAO(manual_env.database).active_for_profile("profile-a")
                is not None,
            )
        )
        == 1
    )


def test_manual_input_rechecks_durable_automation_gate(manual_env):
    manual = manual_env.service.create(manual_env.alice, "profile-a")
    # A stale helper descriptor must not forward if its lease was recovered
    # before a new owner was admitted; the helper's own cleanup remains usable.
    with manual_env.database.transaction() as connection:
        connection.execute("UPDATE manual_leases SET state = 'closed'")
    reserve(manual_env.database)
    with manual_env.database.transaction() as connection:
        connection.execute("UPDATE manual_leases SET state = 'active'")
    busy(
        lambda: manual_env.service.before_forward(
            manual_env.alice, manual.session_id, manual.browser_run_id
        )
    )
    assert not any(event[0] == "heartbeat" for event in manual_env.backend.events)


def start_remote(cluster, monkeypatch):
    payloads = []
    command = cluster.hub.command

    def dispatch(run, operation, payload=None, **options):
        if operation == "start":
            payloads.append(payload)
        return command(run, operation, payload, **options)

    monkeypatch.setattr(cluster.hub, "command", dispatch)
    run = cluster.coordinator.reserve_automation(SERVICE, cluster.ref, session_callback(cluster.db))
    cluster.coordinator._start_remote(SERVICE, cluster.profile, run, cluster.profile.name)
    assert cluster.ledger.get(run.ref).status is RunStatus.RUNNING
    assert payloads[0]["automation_mode"] is True
    return cluster.ledger.get(run.ref)


def test_remote_owner_save_passes_gate_and_failed_save_keeps_owner_and_capacity(
    cluster, monkeypatch
):
    run = start_remote(cluster, monkeypatch)
    busy(lambda: cluster.coordinator.control(SERVICE, cluster.ref, "click"))
    busy(lambda: cluster.coordinator.reserve_and_start(SERVICE, [cluster.ref]))
    busy(lambda: cluster.store.initialize_identity(cluster.profile))
    cluster.hub.fail_sync = True
    with pytest.raises(DomainError) as failed:
        cluster.coordinator.stop(SERVICE, cluster.ref)
    assert failed.value.code is ErrorCode.SYNC_FAILED
    assert cluster.ledger.get(run.ref).status is RunStatus.SYNCING
    session = AutomationSessionDAO(cluster.db).active_for_profile(run.ref.profile_id)
    assert session.state == "stopping" and session.run_id == run.ref.run_id
    assert (cluster.directory / "cookies.sqlite").read_bytes() == b"old-cookies"
    with pytest.raises(DomainError) as stale:
        cluster.coordinator.stop_automation(
            replace(run, connection_generation=run.connection_generation + 1)
        )
    assert stale.value.code is ErrorCode.STALE_RUN
    cluster.hub.fail_sync = False
    assert cluster.coordinator.stop_automation(run)
    assert cluster.ledger.get(run.ref).status is RunStatus.CLOSED
    assert (cluster.directory / "cookies.sqlite").read_bytes() == b"new-cookie-session"
    assert AutomationSessionDAO(cluster.db).reconcile_terminal(session.session_id).state == "closed"
    archive = cluster.hub.path.parent / "return.zip"
    import hashlib

    receipt = cluster.coordinator.commit_upload(
        run, archive, hashlib.sha256(archive.read_bytes()).hexdigest()
    )
    assert receipt["run_id"] == run.ref.run_id


def test_prepared_recovery_cannot_mutate_data_of_another_automation_owner(cluster, monkeypatch):
    run = start_remote(cluster, monkeypatch)
    with cluster.db.transaction() as connection:
        connection.execute(
            "INSERT INTO profile_sync_commits "
            "(profile_id, run_id, worker_id, worker_boot_id, connection_generation, "
            "base_revision, archive_digest, target_revision, receipt_id, status, created_at, updated_at) "
            "VALUES (?, ?, ?, ?, ?, 1, ?, 2, 'stale-receipt', 'prepared', 100, 100)",
            (
                run.ref.profile_id,
                run.ref.run_id,
                run.worker_id,
                run.worker_boot_id,
                run.connection_generation + 1,
                "a" * 64,
            ),
        )
    monkeypatch.setattr(cluster.store, "_promote", lambda *_: pytest.fail("stale bytes promoted"))
    with pytest.raises(DomainError) as stale:
        cluster.store.recover()
    assert stale.value.code is ErrorCode.STALE_RUN
    assert (cluster.directory / "cookies.sqlite").read_bytes() == b"old-cookies"
    # Retain the uncertain browser claim; fixture shutdown is allowed to fail save.
    cluster.hub.fail_sync = True


def test_duplicate_remote_start_does_not_release_a_previously_dispatched_uncertain_run(cluster):
    run = cluster.coordinator.reserve_automation(SERVICE, cluster.ref, session_callback(cluster.db))
    cluster.hub.fail_start = True
    cluster.coordinator._start_remote(SERVICE, cluster.profile, run, cluster.profile.name)
    assert cluster.ledger.get(run.ref).status is RunStatus.UNCERTAIN
    cluster.coordinator._start_remote(SERVICE, cluster.profile, run, cluster.profile.name)
    assert cluster.ledger.get(run.ref).status is RunStatus.UNCERTAIN
    assert cluster.hub.calls.count("start") == 1
    assert AutomationSessionDAO(cluster.db).active_for_profile(run.ref.profile_id).ref == run.ref
