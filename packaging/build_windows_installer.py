"""Build the x64 offline installer on Windows or Linux (Pynsist 2.8 + NSIS 3).

The Python runtime and the complete Windows wheel set are SHA-256 locked.
Use --check for a fast offline preflight or --wheels-only to prepare the CI venv.
"""
from __future__ import annotations

import argparse
import configparser
import hashlib
import os
from pathlib import Path
import re
import runpy
import shutil
import subprocess
import sys
import tempfile
import urllib.request

ROOT = Path(__file__).resolve().parents[1]
PACKAGING = ROOT / "packaging"
WHEELS = PACKAGING / "wheels"
LOCK = PACKAGING / "windows-py312.lock"
PYTHON = "3.12.10"
EMBED_SHA = "4acbed6dd1c744b0376e3b1cf57ce906f9dc9e95e68824584c8099a63025a3c3"


def sha256(path: Path) -> str:
    with path.open("rb") as stream:
        digest = hashlib.sha256()
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
        return digest.hexdigest()


def preflight(root: Path = ROOT) -> str:
    version = runpy.run_path(str(root / "app/core/version.py"))["__version__"]
    cfg = configparser.ConfigParser()
    cfg.read(root / "packaging/installer.cfg", encoding="utf-8")
    name = f"LandlabGUI-{version}-win64-setup.exe"
    if (cfg["Application"]["version"] != version or cfg["Build"]["installer_name"] != name
            or cfg["Python"]["version"] != PYTHON or cfg["Python"]["bitness"] != "64"):
        raise ValueError("Installer target does not match app version or embedded CPython")
    return name


def wheel_hashes(lock: Path = LOCK) -> set[str]:
    rows = [s.strip() for s in lock.read_text(encoding="utf-8").splitlines()
            if s.strip() and not s.lstrip().startswith("#")]
    hashes = set()
    for row in rows:
        match = re.fullmatch(r"[\w.-]+==[\w.+-]+ --hash=sha256:([a-f0-9]{64})", row)
        if not match or match[1] in hashes:
            raise ValueError(f"Invalid or duplicate lock entry: {row}")
        hashes.add(match[1])
    if not hashes:
        raise ValueError("Empty Windows wheel lock")
    return hashes


def wheel_cache_complete(folder: Path, expected: set[str]) -> bool:
    actual = [sha256(p) for p in folder.glob("*.whl")]
    if len(set(actual)) != len(actual) or not set(actual) <= expected:
        raise ValueError(f"Unknown or duplicate Windows wheel. Move {folder} aside and rebuild.")
    return set(actual) == expected


def download_wheels() -> None:
    expected = wheel_hashes()
    WHEELS.mkdir(exist_ok=True)
    if not wheel_cache_complete(WHEELS, expected):
        # The lock includes Windows-only requirements such as colorama. Do not
        # resolve environment markers against the Linux build host.
        subprocess.run([
            sys.executable, "-m", "pip", "download", "-d", str(WHEELS),
            "--no-deps", "--require-hashes", "--only-binary=:all:",
            "--platform", "win_amd64", "--python-version", "312",
            "--implementation", "cp", "-r", str(LOCK),
        ], check=True)
        if not wheel_cache_complete(WHEELS, expected):
            raise RuntimeError("Incomplete Windows wheel set")


def prepare_python() -> Path:
    folder = Path(os.getenv("PYNSIST_CACHE_DIR") or ROOT / "build/python-cache").resolve()
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / f"python-{PYTHON}-embed-amd64.zip"
    if not target.is_file():
        url = f"https://www.python.org/ftp/python/{PYTHON}/{target.name}"
        with tempfile.TemporaryDirectory(dir=folder) as work:
            tmp = Path(work) / target.name
            with urllib.request.urlopen(url, timeout=120) as response, tmp.open("wb") as out:
                shutil.copyfileobj(response, out)
            if sha256(tmp) != EMBED_SHA:
                raise ValueError("Embedded Python download failed SHA-256 verification")
            tmp.replace(target)
    if sha256(target) != EMBED_SHA:
        raise ValueError(f"Unverified Python cache entry: {target}")
    return folder


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--check", action="store_true")
    mode.add_argument("--wheels-only", action="store_true")
    args = parser.parse_args()
    name = preflight()
    print(f"{name}: {len(wheel_hashes())} locked Windows wheels", flush=True)
    if args.check:
        return
    download_wheels()
    if args.wheels_only:
        return

    env = dict(os.environ, PYNSIST_CACHE_DIR=str(prepare_python()))
    subprocess.run([sys.executable, "-m", "nsist", "packaging/installer.cfg"],
                   cwd=ROOT, env=env, check=True)
    built = ROOT / "build/pynsist" / name
    with built.open("rb") as fh:
        if fh.read(2) != b"MZ":
            raise ValueError("NSIS did not produce a Windows executable")
    dist = ROOT / "dist"
    dist.mkdir(exist_ok=True)
    result = dist / name
    shutil.copy2(built, result)
    digest = sha256(result)
    (dist / "SHA256SUMS.txt").write_bytes(f"{digest}  {name}\n".encode("ascii"))
    print(f"{result}\nSHA256 {digest}")


if __name__ == "__main__":
    main()
