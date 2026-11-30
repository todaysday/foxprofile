"""Personal Files API exercised with real auth, catalog, run ledger and filesystem."""

import asyncio
import errno
import hashlib
import os
import sys
import threading
from types import SimpleNamespace
from urllib.parse import quote

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from foxprofile_ext.application import ProtectedApplication
from foxprofile_ext.auth import AuthService, hash_password
from foxprofile_ext.capacity import CapacityService
from foxprofile_ext.catalog import ProfileCatalog
from foxprofile_ext.dto import ProcessIdentity
from foxprofile_ext.files.contracts import FilesError, FilesOwner
from foxprofile_ext.files.service import ProfileFiles
from foxprofile_ext.policy import require_profile_access
from foxprofile_ext.runtime.coordinator import RuntimeCoordinator
from foxprofile_ext.runtime.registry import RuntimeRegistry
from foxprofile_ext.storage import (
    AssignmentDAO,
    CapacityLedger,
    CatalogOperationDAO,
    ExtensionDatabase,
    SessionDAO,
    UserDAO,
)
from foxprofile_ext.storage.capacity import ProcessLiveness
from src.api import auth as api_auth
from src.api.routes import ext_files
from src.api.routes.ext_auth import router as auth_router
from src.api.routes.ext_files import router as files_router
from src.services.profile import manager as manager_module
from src.services.profile.manager import ProfileManager

ORIGIN = "https://panel.example.test"
PASSWORD = "synthetic files test password"
SERVICE_TOKEN = "synthetic-service-token-for-files-tests"


@pytest.fixture
def env(tmp_path, monkeypatch, request):
    if not sys.platform.startswith("linux"):
        pytest.skip("Protected Files storage requires Linux /proc, FDs and O_TMPFILE")
    monkeypatch.setenv("FOXPROFILE_EXT_ENABLED", "true")
    monkeypatch.setattr(api_auth, "API_TOKEN", SERVICE_TOKEN)
    data = tmp_path / "profiles"
    monkeypatch.setattr(manager_module, "DATA_DIR", data)
    monkeypatch.setattr(manager_module, "PROFILES_FILE", tmp_path / "profiles.json")
    manager = ProfileManager()
    database = ExtensionDatabase(tmp_path / "state.db")
    users, sessions, assignments = UserDAO(database), SessionDAO(database), AssignmentDAO(database)
    users.bootstrap_admin("admin", "admin", hash_password(PASSWORD))
    users.create("alice", "alice", hash_password(PASSWORD))
    users.create("bob", "bob", hash_password(PASSWORD))
    catalog = ProfileCatalog(
        manager, CatalogOperationDAO(database), assignments, tmp_path / "catalog.lock"
    )
    alpha = catalog.create("alice", name="visible-profile-name", os_type="linux")
    beta = catalog.create("bob", name="other-profile", os_type="linux")
    legacy = None
    profile_ids = {alpha.profile_id, beta.profile_id}
    if getattr(request, "param", None):
        legacy = catalog.create("bob", name=request.param, os_type="linux")
        profile_ids.add(legacy.profile_id)
    auth = AuthService(
        users,
        sessions,
        assignments,
        lambda identifier: identifier in profile_ids,
    )
    ledger = CapacityLedger(database)

    def authorize(principal, ref):
        actor = auth.validate_principal(principal)
        require_profile_access(actor, ref, assignments.is_assigned)
        return actor

    runtime = SimpleNamespace(
        host_id="host",
        data_dir=data,
        registry=RuntimeRegistry(database, ledger),
        _probe_run=lambda *_: ProcessLiveness.LIVE,
    )
    coordinator = RuntimeCoordinator(
        CapacityService(ledger, assignments),
        ledger,
        runtime,
        SimpleNamespace(),
        profile_by_id=catalog.get_profile,
        authorize=authorize,
        lock_path=str(catalog.lock_path),
    )
    protected = ProtectedApplication(auth, catalog, assignments, ledger, coordinator)
    files = ProfileFiles(protected, coordinator, data, database)
    identity = ProcessIdentity(12345, 99)
    runs = {}
    for profile in (alpha, beta):
        run = ledger.reserve((profile.profile_id,), "host").runs[0]
        assert runtime.registry.register_supervisor(run.ref, "host", identity)
        assert ledger.mark_running(run.ref)
        runs[profile.profile_id] = ledger.get(run.ref)
    app = FastAPI()
    app.state.container = SimpleNamespace(
        auth_service=auth, protected_application=protected, files=files
    )
    app.include_router(auth_router, prefix="/api/v1")
    app.include_router(files_router, prefix="/api/v1")
    client = TestClient(app, base_url=ORIGIN)
    result = SimpleNamespace(
        client=client,
        files=files,
        auth=auth,
        database=database,
        ledger=ledger,
        alpha=alpha,
        beta=beta,
        legacy=legacy,
        runs=runs,
        identity=identity,
        data=data,
        base=f"/api/v1/ext/profiles/{alpha.profile_id}/files",
        users=users,
    )
    login = client.post(
        "/api/v1/ext/auth/login",
        json={"username": "alice", "password": PASSWORD},
        headers={"Origin": ORIGIN},
    )
    assert login.status_code == 200
    result.headers = {
        "Origin": ORIGIN,
        "X-CSRF-Token": login.json()["csrf_token"],
        "Content-Type": "application/octet-stream",
    }
    yield result
    for operation in tuple(files.transfers._operations.values()):
        operation.close()
    files.shutdown()


def listing(env):
    response = env.client.get(env.base)
    assert response.status_code == 200, response.text
    return response.json()


def upload(env, name="sample.bin", content=b"binary\x00\xff", scope=None):
    scope = scope if scope is not None else listing(env)["run_scope"]
    return env.client.post(
        env.base + "/" + quote(name, safe=""),
        content=content,
        headers={**env.headers, "X-Foxprofile-Run-Scope": scope},
    )


def test_personal_profile_isolation_and_service_rejected(env):
    result = listing(env)
    assert result["items"] == []
    assert result["limits"]["max_upload_bytes"] == 100 * 1024**2
    assert env.client.get(f"/api/v1/ext/profiles/{env.beta.profile_id}/files").status_code == 404
    assert (
        env.client.get(env.base, headers={"Authorization": f"Bearer {SERVICE_TOKEN}"}).status_code
        == 404
    )
    env.client.cookies.clear()
    assert env.client.get(env.base).status_code == 401


def test_upload_download_delete_roundtrip_uses_actual_profile_name(env):
    name, payload = 'тест <img> "x".bin', b"\x00\xff\x01synthetic-data"
    posted = upload(env, name, payload)
    assert posted.status_code == 201, posted.text
    item, scope = posted.json(), listing(env)["run_scope"]
    target = env.data / env.alpha.name / "Downloads" / name
    assert target.read_bytes() == payload
    assert not (env.data / env.alpha.profile_id).exists()
    url = env.base + "/" + quote(name, safe="")
    response = env.client.get(
        url, params={"run_scope": scope, "entry_version": item["entry_version"]}
    )
    assert response.status_code == 200, response.text
    assert hashlib.sha256(response.content).digest() == hashlib.sha256(payload).digest()
    assert response.headers["cache-control"] == "no-store"
    assert "filename*=UTF-8''" in response.headers["content-disposition"]
    deleted = env.client.delete(
        url,
        headers={**env.headers, "X-Foxprofile-Run-Scope": scope, "If-Match": item["entry_version"]},
    )
    assert deleted.status_code == 204, deleted.text
    assert not target.exists()
    assert not env.files.transfers._operations


@pytest.mark.parametrize("env", [".foxprofile-files"], indirect=True)
def test_shared_staging_survives_deleting_a_preexisting_profile_name(env):
    assert upload(env, "before.bin").status_code == 201
    owner = env.auth.login("bob", PASSWORD).principal
    env.files.application.delete_profile(owner, "id:" + env.legacy.profile_id)
    assert not (env.data / env.legacy.name).exists()
    response = upload(env, "after.bin")
    assert response.status_code == 201, response.text
    assert {item["name"] for item in listing(env)["items"]} == {"before.bin", "after.bin"}


@pytest.mark.parametrize(
    "state", ["foreign_host", "unknown", "missing_descriptor", "changed_supervisor"]
)
def test_unverified_local_run_cannot_open_files(env, state):
    item = upload(env).json()
    scope = listing(env)["run_scope"]
    runtime = env.files.coordinator.runtime
    run = env.runs[env.alpha.profile_id]
    if state == "foreign_host":
        runtime.host_id = "another-host-boot"
    elif state == "unknown":
        runtime._probe_run = lambda *_: ProcessLiveness.UNKNOWN
    else:
        with env.database.transaction() as db:
            if state == "missing_descriptor":
                db.execute("DELETE FROM runtime_descriptors WHERE run_id = ?", (run.ref.run_id,))
            else:
                db.execute(
                    "UPDATE runtime_descriptors SET supervisor_start_ticks = supervisor_start_ticks + 1 WHERE run_id = ?",
                    (run.ref.run_id,),
                )
    with env.database.transaction() as db:
        db.execute("UPDATE capacity_recovery SET blocked = 1")
    responses = [
        env.client.get(env.base),
        env.client.get(env.base, params={"run_scope": scope}),
        upload(env, "new.bin", scope=scope),
        env.client.get(
            env.base + "/sample.bin",
            params={"run_scope": scope, "entry_version": item["entry_version"]},
        ),
        env.client.delete(
            env.base + "/sample.bin",
            headers={
                **env.headers,
                "X-Foxprofile-Run-Scope": scope,
                "If-Match": item["entry_version"],
            },
        ),
    ]
    assert [response.status_code for response in responses] == [409] * 5
    directory = env.data / env.alpha.name / "Downloads"
    assert (directory / "sample.bin").exists()
    assert not (directory / "new.bin").exists()
    assert not env.files.transfers._operations


def test_verified_local_files_do_not_depend_on_global_recovery_bit(env):
    with env.database.transaction() as db:
        db.execute("UPDATE capacity_recovery SET blocked = 1")
    assert upload(env).status_code == 201
    assert len(listing(env)["items"]) == 1


def test_files_canonicalizes_configured_data_root_before_appending_profile(env, monkeypatch):
    files = ProfileFiles(
        env.files.application,
        env.files.coordinator,
        env.data / ".." / env.data.name,
        env.database,
    )
    monkeypatch.setattr(env.client.app.state.container, "files", files)
    try:
        content = b"configured-root roundtrip"
        item = upload(env, content=content).json()
        result = listing(env)
        assert files.data_dir == env.data.resolve()
        response = env.client.get(
            env.base + "/sample.bin",
            params={"run_scope": result["run_scope"], "entry_version": item["entry_version"]},
        )
        assert response.status_code == 200
        assert response.content == content
    finally:
        files.shutdown()


def test_mutations_require_csrf_exact_origin_and_run_precondition(env):
    scope = listing(env)["run_scope"]
    headers = {"Content-Type": "application/octet-stream", "X-Foxprofile-Run-Scope": scope}
    assert env.client.post(env.base + "/x", content=b"x", headers=headers).status_code == 403
    headers = {
        **env.headers,
        "X-Foxprofile-Run-Scope": scope,
        "Origin": "https://other.example.test",
    }
    assert env.client.post(env.base + "/x", content=b"x", headers=headers).status_code == 403
    response = env.client.post(env.base + "/x", content=b"x", headers=env.headers)
    assert response.status_code == 428
    assert not listing(env)["items"]


def test_collision_preserves_complete_file_and_releases_private_stage(env):
    assert upload(env, content=b"original").status_code == 201
    response = upload(env, content=b"replacement")
    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "file_exists"
    assert (env.data / env.alpha.name / "Downloads/sample.bin").read_bytes() == b"original"
    assert not list(env.files.transfers.directory.iterdir())


def test_stale_file_version_denies_download_and_delete(env):
    item = upload(env).json()
    scope = listing(env)["run_scope"]
    (env.data / env.alpha.name / "Downloads/sample.bin").write_bytes(b"changed")
    response = env.client.get(
        env.base + "/sample.bin",
        params={"run_scope": scope, "entry_version": item["entry_version"]},
    )
    assert response.status_code == 412
    response = env.client.delete(
        env.base + "/sample.bin",
        headers={**env.headers, "X-Foxprofile-Run-Scope": scope, "If-Match": item["entry_version"]},
    )
    assert response.status_code == 412


def test_restart_invalidates_old_list_and_download_even_same_stat(env):
    item = upload(env).json()
    scope = listing(env)["run_scope"]
    run = env.runs[env.alpha.profile_id]
    assert env.ledger.release_after_exit(run.ref, env.identity, lambda *_: ProcessLiveness.DEAD)
    replacement = env.ledger.reserve((env.alpha.profile_id,), "host").runs[0]
    assert env.files.coordinator.runtime.registry.register_supervisor(
        replacement.ref, "host", env.identity
    )
    assert env.ledger.mark_running(replacement.ref)
    stale = env.client.get(env.base, params={"run_scope": scope})
    assert stale.status_code == 409
    assert stale.json()["detail"]["code"] == "stale_run"
    assert upload(env, "old-action", scope=scope).status_code == 409
    assert (
        env.client.get(
            env.base + "/sample.bin",
            params={"run_scope": scope, "entry_version": item["entry_version"]},
        ).status_code
        == 409
    )
    new = listing(env)
    assert new["run_scope"] != scope
    assert new["items"][0]["entry_version"] != item["entry_version"]


def test_automation_owner_allows_reads_but_denies_mutations(env):
    item = upload(env).json()
    scope = listing(env)["run_scope"]
    with env.database.transaction() as db:
        db.execute(
            "UPDATE browser_runs SET automation_session_id = 'synthetic-session' WHERE run_id = ?",
            (env.runs[env.alpha.profile_id].ref.run_id,),
        )
    assert listing(env)["items"]
    assert (
        env.client.get(
            env.base + "/sample.bin",
            params={"run_scope": scope, "entry_version": item["entry_version"]},
        ).status_code
        == 200
    )
    response = upload(env, "busy.bin", scope=scope)
    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "profile_busy"
    assert (
        env.client.delete(
            env.base + "/sample.bin",
            headers={
                **env.headers,
                "X-Foxprofile-Run-Scope": scope,
                "If-Match": item["entry_version"],
            },
        ).status_code
        == 409
    )


def test_native_partials_hidden_without_removal(env):
    listing(env)
    directory = env.data / env.alpha.name / "Downloads"
    for name in ("firefox.zip", "firefox.zip.part", "chrome.zip.crdownload"):
        (directory / name).write_bytes(b"partial")
    assert listing(env)["items"] == []
    assert len(list(directory.iterdir())) == 3


@pytest.mark.parametrize(
    "name",
    [
        "../escape",
        "nested/file",
        "nested\\file",
        "x\x00",
        ".foxprofile-files-temp",
        "x.part",
        "x.crdownload",
    ],
)
def test_invalid_names_never_publish(env, name):
    response = upload(env, name)
    assert response.status_code in {400, 404, 409, 422}, response.text
    assert not listing(env)["items"]


def test_authority_revocation_during_list_rejected_before_metadata(env, monkeypatch):
    from foxprofile_ext.files.storage import Downloads

    original = Downloads.list_items

    def revoke(directory):
        result = original(directory)
        env.users.set_active("alice", False)
        return result

    monkeypatch.setattr(Downloads, "list_items", revoke)
    response = env.client.get(env.base)
    assert response.status_code == 401
    assert not env.files.transfers._operations


def test_native_oversize_download_rejected_before_response(env):
    scope = listing(env)["run_scope"]
    path = env.data / env.alpha.name / "Downloads/large.bin"
    with path.open("wb") as output:
        output.truncate(2 * 1024**3 + 1)
    item = listing(env)["items"][0]
    response = env.client.get(
        env.base + "/large.bin", params={"run_scope": scope, "entry_version": item["entry_version"]}
    )
    assert response.status_code == 413
    assert response.json()["detail"]["code"] == "download_too_large"


def test_lost_upload_response_never_rolls_back_complete_file(env, monkeypatch):
    original = env.files.commit_upload

    def cancel_after_commit(target, name, operation):
        original(target, name, operation)
        operation.cancel.set()
        operation.check()

    monkeypatch.setattr(env.files, "commit_upload", cancel_after_commit)
    response = upload(env, content=b"complete before lost response")
    assert response.status_code == 409
    assert not env.files.transfers._operations
    path = env.data / env.alpha.name / "Downloads/sample.bin"
    assert path.read_bytes() == b"complete before lost response"
    monkeypatch.setattr(env.files, "commit_upload", original)
    retry = upload(env, content=b"must not overwrite")
    assert retry.status_code == 409
    assert retry.json()["detail"]["code"] == "file_exists"
    assert path.read_bytes() == b"complete before lost response"


def test_unknown_length_body_is_hard_counted_and_aborted_before_publish(env, monkeypatch):
    monkeypatch.setattr(ext_files, "MAX_UPLOAD_BYTES", 8)
    scope = listing(env)["run_scope"]
    response = env.client.post(
        env.base + "/too-large.bin",
        content=iter((b"12345", b"6789")),
        headers={**env.headers, "X-Foxprofile-Run-Scope": scope},
    )
    assert response.status_code == 413
    assert not env.files.transfers._operations
    assert not listing(env)["items"]


def test_metadata_limit_returns_error_without_partial_list(env, monkeypatch):
    import foxprofile_ext.files.service as service

    assert upload(env).status_code == 201
    monkeypatch.setattr(service, "MAX_METADATA_BYTES", 100)
    response = env.client.get(env.base)
    assert response.status_code == 413
    assert response.json()["detail"]["code"] == "folder_too_large"
    assert "items" not in response.json()
    assert not env.files.transfers._operations


def test_storage_full_during_upload_sync_returns_507_without_publishing(env, monkeypatch):
    scope = listing(env)["run_scope"]

    def full(_fd):
        raise OSError(errno.ENOSPC, "synthetic full staging filesystem")

    with monkeypatch.context() as changes:
        changes.setattr("foxprofile_ext.files.service.os.fsync", full)
        response = upload(env, "incomplete.bin", scope=scope)
    assert response.status_code == 507
    assert response.json()["detail"]["code"] == "insufficient_storage"
    assert not env.files.transfers._operations
    assert not listing(env)["items"]


@pytest.mark.asyncio
@pytest.mark.parametrize("action", ["upload", "download"])
async def test_cancel_during_threaded_admission_joins_and_closes_owned_stage(
    env, monkeypatch, action
):
    from starlette.requests import Request

    entered, release = threading.Event(), threading.Event()
    owned = []

    def acquire(*_, cancel=None):
        operation = env.files.transfers.begin(
            FilesOwner(env.alpha.profile_id, env.runs[env.alpha.profile_id].ref.run_id),
            action,
            0,
            lambda: None,
            cancel=cancel,
        )
        owned.append(operation)
        entered.set()
        assert release.wait(3)
        if action == "upload":
            return None, operation
        return operation, operation.stage, {}, operation.check

    files = SimpleNamespace(begin_upload=acquire, download=acquire)
    monkeypatch.setattr(ext_files, "personal_files", lambda *_: files)

    async def receive():
        await asyncio.Event().wait()

    request = Request(
        {
            "type": "http",
            "headers": [(b"content-type", b"application/octet-stream")],
        },
        receive=receive,
    )
    if action == "upload":
        task = asyncio.create_task(ext_files.upload_file("profile", "file", request, None))
    else:
        task = asyncio.create_task(
            ext_files.download_file("profile", "file", request, "scope", "version", None)
        )
    try:
        assert await asyncio.to_thread(entered.wait, 3)
        task.cancel()
        await asyncio.sleep(0)
        assert owned[0].cancel.is_set()
        assert not owned[0].closed.is_set()
        assert env.files.transfers._operations
    finally:
        release.set()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert owned[0].stage.closed
    assert owned[0].closed.is_set()
    assert not env.files.transfers._operations


@pytest.mark.asyncio
async def test_idle_request_timeout_cancels_wait_and_releases_reservation(env, monkeypatch):
    from starlette.requests import Request

    operation = env.files.transfers.begin(
        FilesOwner(env.alpha.profile_id, env.runs[env.alpha.profile_id].ref.run_id),
        "upload",
        None,
        lambda: None,
    )
    monkeypatch.setattr("foxprofile_ext.files.http.IDLE_TIMEOUT_SECONDS", 0.02)

    async def empty_progress():
        await asyncio.sleep(0.001)
        return {"type": "http.request", "body": b"", "more_body": True}

    request = Request({"type": "http", "headers": []}, receive=empty_progress)
    try:
        with pytest.raises(FilesError) as error:
            await ext_files.guarded(request.stream().__aiter__().__anext__, operation)
        assert error.value.code == "transfer_timeout"
        assert operation.cancel.is_set()
    finally:
        operation.close()
    assert operation.closed.is_set()


@pytest.mark.parametrize("action", ["list", "upload", "delete"])
def test_failed_directory_cleanup_keeps_run_and_reservation_owned(env, monkeypatch, action):
    from foxprofile_ext.files.storage import Downloads

    item = upload(env).json()
    scope = listing(env)["run_scope"]
    original = Downloads.close
    directories = []
    fail_cleanup = True

    def failed_close(directory):
        if fail_cleanup:
            directories.append(directory)
            raise OSError(errno.EIO, "synthetic close failure")
        original(directory)

    monkeypatch.setattr(Downloads, "close", failed_close)
    if action == "list":
        response = env.client.get(env.base)
    elif action == "upload":
        response = upload(env, "second.bin", scope=scope)
    else:
        response = env.client.delete(
            env.base + "/sample.bin",
            headers={
                **env.headers,
                "X-Foxprofile-Run-Scope": scope,
                "If-Match": item["entry_version"],
            },
        )
    assert response.status_code == 409
    assert len(env.files.transfers._operations) == 1
    assert not env.files.quiescent(env.runs[env.alpha.profile_id])
    assert directories
    for directory in directories:
        os.fstat(directory._directory_fd)
        os.fstat(directory._root_fd)
    fail_cleanup = False
    run = env.runs[env.alpha.profile_id]
    env.files.cancel_run(run)
    assert env.files.drain(run, timeout=0.2)
    assert env.files.quiescent(env.runs[env.alpha.profile_id])


@pytest.mark.asyncio
async def test_rejected_authority_before_headers_sends_one_error_response(env):
    calls = 0

    def authorize():
        nonlocal calls
        calls += 1
        if calls >= 3:  # Transfer admission succeeds; response preparation then revokes.
            raise FilesError(409, "stale_run")

    operation = env.files.transfers.begin(
        FilesOwner(env.alpha.profile_id, env.runs[env.alpha.profile_id].ref.run_id),
        "download",
        0,
        authorize,
    )
    calls = 1  # First response check passes; the pre-send check must reject.
    response = ext_files._FileResponse(
        operation, operation.stage, {"name": "empty.bin", "size_bytes": 0}, operation.check
    )
    messages = []

    async def receive():
        await asyncio.Event().wait()

    async def send(message):
        messages.append(message)

    await response({"type": "http"}, receive, send)
    assert [
        message["status"] for message in messages if message["type"] == "http.response.start"
    ] == [409]
    assert operation.closed.is_set()


@pytest.mark.asyncio
@pytest.mark.parametrize("reason", ["task_cancel", "disconnect"])
async def test_abort_after_body_cancels_remote_leg_before_joining(env, monkeypatch, reason):
    from fastapi import HTTPException
    from starlette.requests import Request

    entered = threading.Event()
    owned = []

    def begin(*_, cancel=None):
        operation = env.files.transfers.begin(
            FilesOwner(env.alpha.profile_id, env.runs[env.alpha.profile_id].ref.run_id),
            "upload",
            1,
            lambda: None,
            cancel=cancel,
        )
        owned.append(operation)
        return None, operation

    def commit(_target, _name, operation):
        entered.set()
        assert operation.cancel.wait(3), "Remote leg was not cancelled before its join"
        operation.check()

    monkeypatch.setattr(
        ext_files,
        "personal_files",
        lambda *_: SimpleNamespace(begin_upload=begin, commit_upload=commit),
    )
    body_sent = False

    async def receive():
        nonlocal body_sent
        if not body_sent:
            body_sent = True
            return {"type": "http.request", "body": b"x", "more_body": False}
        if reason == "disconnect":
            assert await asyncio.to_thread(entered.wait, 3)
            return {"type": "http.disconnect"}
        await asyncio.Event().wait()

    request = Request(
        {"type": "http", "headers": [(b"content-type", b"application/octet-stream")]}, receive
    )
    task = asyncio.create_task(ext_files.upload_file("profile", "name", request, None))
    if reason == "task_cancel":
        assert await asyncio.to_thread(entered.wait, 3)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
    else:
        with pytest.raises(HTTPException) as error:
            await task
        assert error.value.status_code == 409
    assert owned[0].cancel.is_set()
    assert owned[0].closed.is_set()
    assert not env.files.transfers._operations
