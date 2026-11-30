"""Opt-in doubles for tests that compose services without exercising Files I/O."""

import pytest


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
