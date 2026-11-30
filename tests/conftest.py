"""Opt-in doubles for service composition without native filesystem initialization."""

from pathlib import Path

import pytest


@pytest.fixture
def isolated_worker_directory(monkeypatch):
    from foxprofile_ext.workers import agent

    def prepared_directory(path):
        directory = Path(path).resolve()
        directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        directory.chmod(0o700)
        return directory

    monkeypatch.setattr(agent, "secure_worker_directory", prepared_directory)


@pytest.fixture
def isolated_profile_files(monkeypatch):
    from foxprofile_ext.files import service

    class UnusedProfileFiles:
        def __init__(self, application, coordinator, data_dir, database):
            self.application = application
            self.coordinator = coordinator
            self.closed = False
            coordinator.files = self

        def shutdown(self):
            self.closed = True

        def __getattr__(self, name):
            pytest.fail(f"Unexpected Files operation in an isolated Container fixture: {name}")

    monkeypatch.setattr(service, "ProfileFiles", UnusedProfileFiles)
    return UnusedProfileFiles
