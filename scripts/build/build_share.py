"""Build the SHARE installer: a fresh IRIS that carries none of the owner's data.

Usage:
    python scripts/build/build_share.py

Steps:
    1. build_backend.py --release: git-tracked backend source only, no .env, no
       data/ (a seed set instead), and a scan that fails on secrets, databases
       or owner paths.
    2. Stage llama-server: only its .exe and .dll files (the Release folder also
       holds the owner's benchmark logs).
    3. tauri build with tauri.share.conf.json: one per-user NSIS installer (no
       admin prompt), backend + llama-server as resources.

On first start the installed backend links its data folder to
%LOCALAPPDATA%\\IRIS\\data (scripts/start-backend.py), so every user starts
with an empty memory store and default settings.

Output: the NSIS setup .exe path, printed at the end.
"""

import hashlib
import json
import shutil
import time
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
LLAMA_SRC = ROOT / "llama.cpp" / "build" / "bin" / "Release"
STAGE = ROOT / "build_pyinstaller" / "share"
SHARE_CONF = ROOT / "src-tauri" / "tauri.share.conf.json"


def run(cmd: list[str], **kw) -> None:
    print(f">> {' '.join(cmd)}", flush=True)
    result = subprocess.run(cmd, cwd=str(ROOT), **kw)
    if result.returncode != 0:
        print(f"[ERROR] step failed with code {result.returncode}")
        sys.exit(result.returncode)


def stage_llama() -> None:
    for source, name in ((LLAMA_SRC, "llama-server"), (ROOT / "llama.cpp-upstream", "llama.cpp-upstream")):
        dest = STAGE / name
        if dest.resolve() != dest:
            raise RuntimeError(f"Unexpected staging path: {dest}")
        binaries = [source / "llama-server.exe", *source.glob("*.dll")]
        if len(binaries) < 2 or not binaries[0].is_file():
            raise FileNotFoundError(f"Missing llama runtime: {source}")
        if dest.exists():
            shutil.rmtree(dest)
        dest.mkdir(parents=True)
        for path in binaries:
            shutil.copy2(path, dest / path.name)
        print(f"   staged {len(binaries)} binaries for {name}")


def check_resources() -> None:
    from build_backend import scan_share_bundle

    base = SHARE_CONF.with_name("tauri.conf.json")
    resources = json.loads(base.read_text("utf8"))["bundle"]["resources"]
    resources.update(json.loads(SHARE_CONF.read_text("utf8"))["bundle"]["resources"])
    expected = {"llama-server", "llama.cpp-upstream", "iris-backend"}
    if STAGE.resolve() != STAGE:
        raise RuntimeError("Unexpected share staging path")
    for src, name in resources.items():
        if name is None:
            continue
        if name not in expected or src != "../build_pyinstaller/share/" + name:
            raise ValueError(f"Unverified resource: {src}")
        expected.remove(name)
        folder = STAGE / name
        if name != "iris-backend" and any(
            not f.is_file() or (f.name != "llama-server.exe" and f.suffix.lower() != ".dll")
            for f in folder.iterdir()
        ):
            raise ValueError(f"Unexpected files in {folder}")
        problems = scan_share_bundle(folder)
        if problems:
            raise ValueError(f"Resource scan failed for {name}: {problems[:20]}")
    if expected:
        raise ValueError(f"Missing resources: {expected}")


def main() -> None:
    py = ROOT / ".venv" / "Scripts" / "python.exe"
    run([str(py if py.exists() else sys.executable), "scripts/build/build_backend.py", "--release"])
    stage_llama()
    check_resources()
    started = time.time()
    npx = "npx.cmd" if sys.platform == "win32" else "npx"
    run([npx, "tauri", "build", "--config", str(SHARE_CONF)])

    target = Path(r"C:\temp\tauri-build")  # src-tauri/.cargo/config.toml target-dir
    found = sorted((target / "release" / "bundle" / "nsis").glob("*.exe"),
                   key=lambda p: p.stat().st_mtime)
    if not found or found[-1].stat().st_mtime < started:
        print("[ERROR] no NSIS installer found")
        sys.exit(1)
    out = found[-1]
    shutil.copy2(Path(__file__).with_name("BETA-TESTING.txt"), out.parent)
    with out.open("rb") as installer:
        print(f"SHA-256: {hashlib.file_digest(installer, 'sha256').hexdigest()}")
    print(f"\n[OK] share installer: {out} ({out.stat().st_size / 1024 / 1024:.0f} MB)")


if __name__ == "__main__":
    main()
