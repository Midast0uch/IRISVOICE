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

import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
LLAMA_SRC = ROOT / "llama.cpp" / "build" / "bin" / "Release"
LLAMA_STAGE = ROOT / "src-tauri" / "resources" / "llama-server"
SHARE_CONF = ROOT / "src-tauri" / "tauri.share.conf.json"


def run(cmd: list[str], **kw) -> None:
    print(f">> {' '.join(cmd)}", flush=True)
    result = subprocess.run(cmd, cwd=str(ROOT), **kw)
    if result.returncode != 0:
        print(f"[ERROR] step failed with code {result.returncode}")
        sys.exit(result.returncode)


def stage_llama() -> None:
    if LLAMA_STAGE.exists():
        shutil.rmtree(LLAMA_STAGE)
    LLAMA_STAGE.mkdir(parents=True)
    if not LLAMA_SRC.is_dir():
        print(f"[WARN] {LLAMA_SRC} missing: the installer will have no llama-server")
        return
    n = 0
    for f in LLAMA_SRC.iterdir():
        if f.is_file() and f.suffix.lower() in (".exe", ".dll"):
            shutil.copy2(f, LLAMA_STAGE / f.name)
            n += 1
    print(f"   staged {n} llama-server binaries")


def main() -> None:
    py = ROOT / ".venv" / "Scripts" / "python.exe"
    run([str(py if py.exists() else sys.executable), "scripts/build/build_backend.py", "--release"])
    stage_llama()
    npx = "npx.cmd" if sys.platform == "win32" else "npx"
    run([npx, "tauri", "build", "--config", str(SHARE_CONF)])

    target = Path(r"C:\temp\tauri-build")  # src-tauri/.cargo/config.toml target-dir
    found = sorted((target / "release" / "bundle" / "nsis").glob("*.exe"),
                   key=lambda p: p.stat().st_mtime)
    if not found:
        print("[ERROR] no NSIS installer found")
        sys.exit(1)
    out = found[-1]
    print(f"\n[OK] share installer: {out} ({out.stat().st_size / 1024 / 1024:.0f} MB)")


if __name__ == "__main__":
    main()
