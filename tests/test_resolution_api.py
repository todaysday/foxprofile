import pytest

from foxprofile_ext.errors import DomainError
from foxprofile_ext.profile_defaults import resolve_resolution
from foxprofile_ext.storage import CapacityLedger
from foxprofile_ext.workers.agent import _profile_from_payload
from src.models.profile import (
    RESOLUTIONS,
    RESOLUTIONS_BY_OS,
    Profile,
    preset_resolutions,
)
from tests.test_ext_api_access import _login, _mutation_headers

pytest_plugins = ("tests.test_ext_api_access",)


def test_protected_resolution_create_read_edit_and_active_lock(real_api):
    client, _, database, _, _ = real_api
    headers = _mutation_headers(_login(client, "alice")["csrf_token"])
    created = client.post(
        "/api/v1/profiles", headers=headers, json={"name": "Screen", "resolution": "1440x900"}
    )
    assert created.status_code == 201
    profile_id = created.json()["profile_id"]
    assert created.json()["resolution"] == "1440x900"
    invalid_chrome = client.post(
        "/api/v1/profiles",
        headers=headers,
        json={"name": "Chrome", "engine": "chrome", "resolution": "1440x900"},
    )
    assert invalid_chrome.status_code == 400
    assert client.get(f"/api/v1/profiles/{profile_id}").json()["resolution"] == "1440x900"
    assert (
        next(
            p
            for p in client.get("/api/v1/profiles").json()["profiles"]
            if p["profile_id"] == profile_id
        )["resolution"]
        == "1440x900"
    )
    changed = client.patch(
        f"/api/v1/profiles/{profile_id}", headers=headers, json={"resolution": "1280x720"}
    )
    assert changed.status_code == 200 and changed.json()["resolution"] == "1280x720"
    assert (
        client.patch(
            f"/api/v1/profiles/{profile_id}", headers=headers, json={"resolution": "bad"}
        ).status_code
        == 400
    )
    unrelated = client.patch(
        f"/api/v1/profiles/{profile_id}", headers=headers, json={"name": "Renamed"}
    )
    assert unrelated.status_code == 200 and unrelated.json()["resolution"] == "1280x720"
    CapacityLedger(database).reserve((profile_id,), "test-host")
    assert (
        client.patch(
            f"/api/v1/profiles/{profile_id}", headers=headers, json={"resolution": "1920x1080"}
        ).status_code
        == 409
    )
    assert client.get(f"/api/v1/profiles/{profile_id}").json()["resolution"] == "1280x720"


def test_worker_profile_resolution_and_identity_roundtrip():
    profile = Profile(name="Screen", profile_id="profile-id", resolution="1440x900")
    restored = _profile_from_payload(profile.to_dict(), "profile-id", "run-id")
    assert restored.profile_id == "profile-id"
    assert restored.resolution == "1440x900"
    with pytest.raises(DomainError):
        _profile_from_payload({**profile.to_dict(), "engine": "chrome"}, "profile-id", "run-id")


def test_creation_preset_persists_generated_screen_once(real_api, monkeypatch):
    import camoucat.fingerprints

    calls = []

    def generate(*, os, screen):
        calls.append((os, screen))
        return {"screen": {"width": 1366, "height": 768}}

    monkeypatch.setattr(camoucat.fingerprints, "generate_fingerprint", generate)
    client, _, _, _, _ = real_api
    headers = _mutation_headers(_login(client, "alice")["csrf_token"])
    existing = real_api[3]
    unchanged = client.patch(
        f"/api/v1/profiles/{existing.profile_id}", headers=headers, json={"resolution": "auto"}
    )
    assert unchanged.status_code == 422
    response = client.post(
        "/api/v1/profiles",
        headers=headers,
        json={"name": "Preset", "os_type": "linux", "resolution": "small"},
    )
    assert response.status_code == 201
    assert response.json()["resolution"] == "1366x768"
    identifier = response.json()["profile_id"]
    assert client.get(f"/api/v1/profiles/{identifier}").json()["resolution"] == "1366x768"
    assert (
        client.patch(
            f"/api/v1/profiles/{identifier}", headers=headers, json={"resolution": "small"}
        ).status_code
        == 400
    )
    assert (
        client.patch(
            f"/api/v1/profiles/{identifier}", headers=headers, json={"resolution": "auto"}
        ).status_code
        == 422
    )
    assert len(calls) == 1
    mac = client.post(
        "/api/v1/profiles",
        headers=headers,
        json={"name": "Mac", "os_type": "macos", "resolution": "small"},
    )
    assert mac.status_code == 201
    assert mac.json()["resolution"] in {"1280x800", "1280x832", "1296x810", "1440x900"}


def test_preset_fallback_checks_width_and_os(monkeypatch):
    import camoucat.fingerprints

    monkeypatch.setattr(
        camoucat.fingerprints,
        "generate_fingerprint",
        lambda **_: {"screen": {"width": 1366, "height": 900}},
    )
    assert resolve_resolution("small", "camoufox", "linux") in preset_resolutions("small", "linux")
    monkeypatch.setattr(
        camoucat.fingerprints,
        "generate_fingerprint",
        lambda **_: (_ for _ in ()).throw(RuntimeError("unavailable")),
    )
    assert resolve_resolution("medium", "camoufox", "macos") in preset_resolutions(
        "medium", "macos"
    )
    assert "7680x2160" in preset_resolutions("large", "windows")
    assert "4096x3072" in preset_resolutions("large", "windows")
    assert "1440x960" in preset_resolutions("small", "windows")


def test_resolution_presets_partition_all_os_sizes_once():
    assert len(RESOLUTIONS) - 1 == 64
    for os_type, sizes in RESOLUTIONS_BY_OS.items():
        small = preset_resolutions("small", os_type)
        medium = preset_resolutions("medium", os_type)
        large = preset_resolutions("large", os_type)
        assert small and medium and large
        assert sorted(small + medium + large) == sorted(sizes)
        assert all(int(size.split("x")[0]) <= 1440 for size in small)
        assert all(1441 <= int(size.split("x")[0]) <= 1920 for size in medium)
        assert all(int(size.split("x")[0]) > 1920 for size in large)


def test_auto_selects_once_and_preserves_chrome(monkeypatch):
    import camoucat.fingerprints

    monkeypatch.setattr(
        camoucat.fingerprints,
        "generate_fingerprint",
        lambda **_: {"screen": {"width": 1280, "height": 720}},
    )
    assert resolve_resolution("auto", "camoufox", "windows") == "1280x720"
    assert resolve_resolution("auto", "chrome", "windows") == "auto"


def test_saved_auto_uses_screen_without_regeneration(tmp_path, monkeypatch):
    import camoucat.fingerprints

    from foxprofile_ext.profile_defaults import saved_resolution

    monkeypatch.setattr(camoucat.fingerprints, "generate_fingerprint", lambda **_: pytest.fail())
    path = tmp_path / "fingerprint.json"
    original = (
        b'{"fingerprint":{"screen":{"width":1280,"height":720},"window":{"devicePixelRatio":1.5}}}'
    )
    path.write_bytes(original)
    assert saved_resolution(tmp_path) == "1280x720"
    assert path.read_bytes() == original
