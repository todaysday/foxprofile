"""Cancellation must cross the metadata and private HTTP adapter boundaries."""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import sys
import threading
import time
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from foxprofile_ext.files import worker_http
from foxprofile_ext.files.contracts import FilesError
from foxprofile_ext.files.service import FileTarget, ProfileFiles
from foxprofile_ext.files.transfers import TransferManager
from foxprofile_ext.storage.database import ExtensionDatabase
from foxprofile_ext.workers.channel import MasterWorkerHub, WorkerConnection
from tests.test_ext_files_worker import _headers, _remote

pytestmark = pytest.mark.skipif(
    not sys.platform.startswith("linux"),
    reason="Real Files reservations/stages use Linux primitives",
)


@pytest.mark.parametrize("action", ["list", "delete", "metadata"])
def test_remote_metadata_wait_observes_stop_or_client_cancellation(tmp_path, action):
    async def run_case():
        entered = asyncio.Event()

        class Peer:
            async def send_json(self, _message):
                entered.set()

        hub = MasterWorkerHub(
            SimpleNamespace(
                connection_guard=lambda *_: contextlib.nullcontext(),
                require_current_connection=lambda *_args, **_kwargs: None,
            )
        )
        remote, run, owner = _remote(hub=hub)
        connection = WorkerConnection(
            owner.worker_id,
            owner.worker_boot_id,
            owner.connection_generation,
            Peer(),
            asyncio.get_running_loop(),
        )
        hub._connections[owner.worker_id] = connection
        manager = TransferManager(ExtensionDatabase(tmp_path / "state.db"), tmp_path / "stages")
        service = object.__new__(ProfileFiles)
        service.transfers, service.remote = manager, remote
        target = FileTarget(
            SimpleNamespace(subject_id="actor"),
            SimpleNamespace(profile_id=owner.profile_id),
            run,
            owner,
            None,
        )
        service.resolve = lambda *_args, **_kwargs: target
        service.revalidate = lambda *_args, **_kwargs: None
        cancel = threading.Event()
        calls = {
            "list": lambda: service.list(None, owner.profile_id),
            "delete": lambda: service.delete(
                None, owner.profile_id, "file.bin", owner.run_scope, "version"
            ),
            "metadata": lambda: service.download(
                None, owner.profile_id, "file.bin", owner.run_scope, "version", cancel=cancel
            ),
        }
        task = asyncio.create_task(asyncio.to_thread(calls[action]))
        try:
            await asyncio.wait_for(entered.wait(), 1)
            cancel.set()
            service.cancel_run(run)
            service.prove_worker_quiescent(run)
            done, _ = await asyncio.wait({task}, timeout=1)
            assert task in done, "Adapter retained its command after cancellation and Worker proof"
            with pytest.raises(FilesError, match="stale_run"):
                await task
            assert service.drain(run, 0.01)
            assert not manager._operations
        finally:
            # Settle the delayed peer even when the original adapter regression is present.
            for _, future in tuple(connection.pending.values()):
                if not future.done():
                    future.set_result(
                        {
                            "run_scope": owner.run_scope,
                            "items": [],
                            "item": {"entry_version": "version", "size_bytes": 4},
                        }
                    )
            await asyncio.wait_for(asyncio.gather(task, return_exceptions=True), 2)
            manager.shutdown()
            hub._connections.clear()
            hub.shutdown()

    asyncio.run(run_case())


@pytest.mark.parametrize("direction", ["send", "body"])
@pytest.mark.parametrize("trigger", ["cancel", "deadline"])
def test_private_http_wait_joins_and_releases_its_last_owner(
    tmp_path, monkeypatch, direction, trigger
):
    async def run_case():
        manager = TransferManager(ExtensionDatabase(tmp_path / "state.db"), tmp_path / "stages")
        remote, run, owner = _remote()
        action = "upload" if direction == "send" else "download"
        operation = manager.begin(owner, action, 4, lambda: None)
        operation.stage.write(b"file")
        operation.stage.flush()
        operation.digest = hashlib.sha256(b"file").hexdigest()
        capability, token = remote.issue(
            run, owner, "actor", action, "file.bin", operation, operation.check
        )
        remote.claim(token, capability.transfer_id, action, _headers(capability, token))
        entered, joined, never = asyncio.Event(), asyncio.Event(), asyncio.Event()

        async def receive():
            await never.wait()
            return {"type": "http.disconnect"}

        async def send(message):
            if message["type"] == "http.response.body" and message.get("body"):
                entered.set()
                try:
                    await never.wait()
                finally:
                    joined.set()

        async def body():
            entered.set()
            try:
                await never.wait()
                yield b"file"
            finally:
                joined.set()

        if direction == "send":
            response = worker_http._WorkerFileResponse(remote, capability)
            task = asyncio.create_task(
                response({"type": "http", "asgi": {"spec_version": "2.3"}}, receive, send)
            )
        else:
            request = SimpleNamespace(
                headers={"content-type": "application/octet-stream", "content-length": "4"},
                stream=body,
            )
            monkeypatch.setattr(worker_http, "_claim", lambda *_: (remote, capability))
            task = asyncio.create_task(worker_http.push_download(capability.transfer_id, request))
        try:
            await asyncio.wait_for(entered.wait(), 1)
            operation.close()
            if trigger == "cancel":
                remote.prove_quiescent(owner)
            else:
                remote._worker_done(capability)
                operation.deadline = time.monotonic() + 0.01
            assert not operation.closed.is_set(), "The HTTP owner still holds the stage"
            done, _ = await asyncio.wait({task}, timeout=1)
            assert task in done, "Private HTTP wait ignored cancellation or the current deadline"
            error = task.exception()
            code = "stale_run" if trigger == "cancel" else "transfer_timeout"
            if direction == "send":
                assert isinstance(error, FilesError) and error.code == code
            else:
                assert isinstance(error, HTTPException) and error.detail == code
            assert joined.is_set()
            assert capability.finished.is_set()
            assert operation.closed.is_set()
            assert not manager._operations
        finally:
            task.cancel()
            await asyncio.wait_for(asyncio.gather(task, return_exceptions=True), 2)
            remote.prove_quiescent(owner)
            operation.close()
            manager.shutdown()

    asyncio.run(run_case())


@pytest.mark.parametrize("distinct_authorizer", [False, True])
def test_remote_transfer_revalidates_once_per_boundary_and_keeps_distinct_checks(
    tmp_path, distinct_authorizer
):
    manager = TransferManager(ExtensionDatabase(tmp_path / "state.db"), tmp_path / "stages")
    remote, run, owner = _remote()
    validations, extra = [], []
    operation = manager.begin(owner, "upload", 4, lambda: validations.append("current owner"))
    operation.digest = hashlib.sha256(b"file").hexdigest()
    authorize = (
        (lambda: extra.append("additional policy")) if distinct_authorizer else operation.check
    )
    try:
        before = len(validations)
        capability, _ = remote.issue(
            run, owner, "actor", "upload", "file.bin", operation, authorize
        )
        assert len(validations) - before == 1
        before = len(validations)
        remote.check(capability)
        assert len(validations) - before == 1
        assert len(extra) == (2 if distinct_authorizer else 0)
        operation.cancel.set()
        with pytest.raises(FilesError, match="stale_run"):
            remote.check(capability)
        assert len(validations) - before == 1, "Cancellation precedes expensive validation"
    finally:
        remote.prove_quiescent(owner)
        operation.close()
        manager.shutdown()
