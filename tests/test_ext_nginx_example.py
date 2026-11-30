"""Application contracts for the supplied nginx template, without starting nginx."""

import re
from pathlib import Path
from types import SimpleNamespace

import pytest

from foxprofile_ext.dto import BrowserRunRefDTO
from foxprofile_ext.files import worker_http
from foxprofile_ext.files.contracts import IDLE_TIMEOUT_SECONDS, TOTAL_TIMEOUT_SECONDS, FilesOwner
from foxprofile_ext.files.remote import RemoteFiles
from foxprofile_ext.storage.capacity import RunRecord, RunStatus
from foxprofile_ext.transport import DETECTION_BUDGET_SECONDS
from src.api.app import API_PREFIX
from src.api.routes import ext_files


@pytest.fixture
def nginx_config():
    config = Path(__file__).parents[1] / "deploy/extension/nginx.conf.example"
    return config.read_text(encoding="utf-8")


@pytest.fixture
def proxy_location(nginx_config):
    locations = re.findall(r"(?m)^\s*location\s+([^{}]+)\{([^{}]*)\}", nginx_config)
    assert len(locations) == 1
    prefix, directives = locations[0]
    assert prefix.strip() == "/"
    return prefix.strip(), directives


def directive(config, name):
    values = re.findall(rf"(?m)^\s*{name}\s+([^;]+);", config)
    assert len(values) == 1, (name, values)
    return values[0].strip()


def timeout_seconds(config, name):
    value = directive(config, name)
    assert value.endswith("s")
    return float(value[:-1])


def test_nginx_example_matches_unlimited_archive_import_contract(nginx_config):
    assert directive(nginx_config, "client_max_body_size") == "0"


@pytest.mark.parametrize(
    ("router", "endpoint"),
    [(ext_files.router, ext_files.upload_file), (worker_http.router, worker_http.push_download)],
    ids=["personal-upload", "worker-download"],
)
def test_nginx_streams_files_request_bodies_to_application_admission(
    proxy_location, router, endpoint
):
    prefix, config = proxy_location
    route = next(route for route in router.routes if route.endpoint is endpoint)
    assert "POST" in route.methods
    assert (API_PREFIX + route.path).startswith(prefix)
    assert directive(config, "proxy_http_version") == "1.1"
    assert directive(config, "proxy_request_buffering") == "off"


def test_nginx_read_timeout_covers_remote_download_preparation(proxy_location):
    prefix, config = proxy_location
    route = next(
        route for route in ext_files.router.routes if route.endpoint is ext_files.download_file
    )
    assert "GET" in route.methods
    assert (API_PREFIX + route.path).startswith(prefix)
    run = RunRecord(
        BrowserRunRefDTO("alpha", "run-a"),
        "remote-host",
        RunStatus.RUNNING,
        worker_id="worker",
        worker_boot_id="boot",
        connection_generation=1,
    )
    owner = FilesOwner.from_run(run)
    metadata_timeouts = []

    def command(_run, action, _payload, *, timeout, cancel):
        assert action == "files_metadata"
        metadata_timeouts.append(timeout)
        return {"run_scope": owner.run_scope, "item": {}}

    remote = RemoteFiles(
        SimpleNamespace(hub=SimpleNamespace(connection_for=lambda _: None, command=command))
    )
    remote.metadata(run, owner, "alice", "report.txt", lambda: None)
    assert len(metadata_timeouts) == 1
    assert timeout_seconds(config, "proxy_read_timeout") > (
        metadata_timeouts[0] + TOTAL_TIMEOUT_SECONDS
    )
    assert timeout_seconds(config, "proxy_send_timeout") > IDLE_TIMEOUT_SECONDS
    assert directive(config, "proxy_buffering") == "off"


def test_nginx_preserves_websocket_upgrade_and_application_keepalive(nginx_config, proxy_location):
    _, config = proxy_location
    assert directive(config, r"proxy_set_header\s+Upgrade") == "$http_upgrade"
    assert directive(config, r"proxy_set_header\s+Connection") == "$foxprofile_extension_connection"
    upgrade_map = re.search(
        r"map\s+\$http_upgrade\s+\$foxprofile_extension_connection\s*\{([^{}]*)\}", nginx_config
    )
    assert upgrade_map is not None
    assert directive(upgrade_map[1], "default") == "upgrade"
    assert directive(upgrade_map[1], "''") == "close"
    assert timeout_seconds(config, "proxy_read_timeout") > DETECTION_BUDGET_SECONDS
