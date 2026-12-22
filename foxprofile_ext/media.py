"""Seed fresh Linux profiles from the trusted, read-only Camoucat installation."""

from __future__ import annotations

import re
import shutil
import tempfile
from pathlib import Path

PLUGINS = {
    "gmp-widevinecdm": ("libwidevinecdm.so", "manifest.json", "LICENSE"),
    "gmp-gmpopenh264": ("libgmpopenh264.so", "gmpopenh264.info"),
}


def seed_media(profile: Path, executable: str | Path | None, prefs: dict) -> None:
    if not executable or (profile / "prefs.js").exists():
        return
    cache = Path(executable).parent / "foxprofile-gmp"
    if not cache.is_dir():
        return
    for plugin, files in PLUGINS.items():
        key = f"media.{plugin}"
        if not prefs.get(f"{key}.enabled", True) or f"{key}.version" in prefs:
            continue
        if plugin == "gmp-widevinecdm" and not prefs.get("media.eme.enabled", True):
            continue
        target = profile / plugin
        if target.exists() or target.is_symlink():
            continue
        try:
            versions = list((cache / plugin).iterdir())
            if len(versions) != 1 or not re.fullmatch(r"[0-9]+(?:\.[0-9]+)+", versions[0].name):
                continue
            source = versions[0]
            abi = (cache / "abi").read_text().strip()
            if not abi:
                continue
            with tempfile.TemporaryDirectory(dir=profile) as tmp:
                staged = Path(tmp) / plugin
                version = staged / source.name
                version.mkdir(parents=True)
                for name in files:
                    shutil.copyfile(source / name, version / name)
                staged.rename(target)
        except OSError:
            # A missing or incomplete seed leaves installation to the browser.
            continue
        prefs[f"{key}.version"] = source.name
        prefs[f"{key}.abi"] = abi
