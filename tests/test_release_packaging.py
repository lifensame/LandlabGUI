"""Offline packaging tests; no Windows SDK, Qt or downloads needed."""
from __future__ import annotations

import runpy
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
BUILD = runpy.run_path(str(ROOT / "packaging/build_windows_installer.py"))


def test_consistent_versions():
    from app.core.version import __version__

    assert BUILD["preflight"]() == f"LandlabGUI-{__version__}-win64-setup.exe"
    assert len(BUILD["wheel_hashes"]()) > 0


def test_version_drift_rejected(tmp_path):
    (tmp_path / "app/core").mkdir(parents=True)
    (tmp_path / "app/core/version.py").write_text('__version__ = "0.0.0"')
    (tmp_path / "packaging").mkdir()
    cfg = ROOT / "packaging/installer.cfg"
    (tmp_path / "packaging/installer.cfg").write_bytes(cfg.read_bytes())
    with pytest.raises(ValueError, match="Installer target"):
        BUILD["preflight"](tmp_path)


def test_wheel_cache_must_be_complete_and_hash_verified(tmp_path):
    a = tmp_path / "one.whl"
    b = tmp_path / "two.whl"
    a.write_bytes(b"one")
    expected = {BUILD["sha256"](a)}
    check = BUILD["wheel_cache_complete"]
    assert not check(tmp_path, expected | {"another"})
    assert check(tmp_path, expected)
    b.write_bytes(b"two")
    with pytest.raises(ValueError, match="Unknown"):
        check(tmp_path, expected)
    b.write_bytes(b"one")
    with pytest.raises(ValueError, match="duplicate"):
        check(tmp_path, expected)
