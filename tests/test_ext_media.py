from foxprofile_ext.media import PLUGINS, seed_media


def test_seed_media_copies_once_per_profile(tmp_path):
    executable = tmp_path / "camoucat"
    cache = tmp_path / "foxprofile-gmp"
    cache.mkdir()
    (cache / "abi").write_text("x86_64-gcc3\n")
    for plugin, files in PLUGINS.items():
        source = cache / plugin / "1.2"
        source.mkdir(parents=True)
        for name in files:
            (source / name).write_bytes(b"original")
    for name in ("first", "second"):
        profile = tmp_path / name
        profile.mkdir()
        prefs = {}
        seed_media(profile, executable, prefs)
        for plugin, files in PLUGINS.items():
            assert prefs[f"media.{plugin}.version"] == "1.2"
            assert prefs[f"media.{plugin}.abi"] == "x86_64-gcc3"
            copied = profile / plugin / "1.2" / files[0]
            assert copied.read_bytes() == b"original"
            copied.write_bytes(b"updated")
            assert (cache / plugin / "1.2" / files[0]).read_bytes() == b"original"
        again = {}
        seed_media(profile, executable, again)
        assert not again
        assert copied.read_bytes() == b"updated"


def test_seed_media_skips_existing_profile_and_incomplete_seed(tmp_path):
    profile = tmp_path / "profile"
    profile.mkdir()
    cache = tmp_path / "foxprofile-gmp"
    source = cache / "gmp-widevinecdm" / "1.2"
    source.mkdir(parents=True)
    (cache / "abi").write_text("x86_64-gcc3")
    (source / "libwidevinecdm.so").write_bytes(b"plugin")
    prefs = {}
    seed_media(profile, tmp_path / "camoucat", prefs)
    assert not list(profile.iterdir())
    assert not prefs
    (source / "LICENSE").touch()
    (source / "manifest.json").touch()
    (profile / "prefs.js").touch()
    seed_media(profile, tmp_path / "camoucat", prefs)
    assert not prefs
    assert not (profile / "gmp-widevinecdm").exists()
