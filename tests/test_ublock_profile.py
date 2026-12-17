import json

import pytest

from src.models.profile import Profile
from src.services.profile.manager import ProfileManager
from src.services.profile.transfer import import_from_zip


def test_ublock_persists_and_survives_unrelated_edit(tmp_path, monkeypatch):
    monkeypatch.setattr("src.services.profile.manager.DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setattr(
        "src.services.profile.manager.PROFILES_FILE", str(tmp_path / "profiles.json")
    )
    manager = ProfileManager()
    assert manager.add_profile("example", "", "linux", ublock_enabled=False)
    manager.reload_profiles()
    assert manager.profiles["example"].ublock_enabled is False
    assert manager.update_profile("example", "example", "", "linux")
    manager.reload_profiles()
    assert manager.profiles["example"].ublock_enabled is False
    raw = json.loads(manager.profiles_file.read_text())
    del raw["example"]["ublock_enabled"]
    manager.profiles_file.write_text(json.dumps(raw))
    manager.reload_profiles()
    assert manager.profiles["example"].ublock_enabled is True


def test_ublock_rejects_invalid_and_chrome(tmp_path, monkeypatch):
    monkeypatch.setattr("src.services.profile.manager.DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setattr(
        "src.services.profile.manager.PROFILES_FILE", str(tmp_path / "profiles.json")
    )
    manager = ProfileManager()
    with pytest.raises(ValueError):
        manager.add_profile("example", "", "linux", ublock_enabled="false")
    with pytest.raises(ValueError):
        manager.add_profile("example", "", "windows", engine="chrome", ublock_enabled=False)


def test_portable_ublock_round_trip(tmp_path):
    import zipfile

    archive = tmp_path / "profile.zip"
    with zipfile.ZipFile(archive, "w") as output:
        output.writestr(
            "profile.json", json.dumps(Profile("example", ublock_enabled=False).to_portable_dict())
        )
    success, profile = import_from_zip(str(archive), str(tmp_path / "data"))
    assert success
    assert profile.ublock_enabled is False
