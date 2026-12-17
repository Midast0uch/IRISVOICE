"""
Build the IRIS backend for Tauri bundling.

Usage:
    python scripts/build/build_backend.py
    npm run build:backend

Output:
    src-tauri/resources/iris-backend/iris-backend.exe
    src-tauri/resources/iris-backend/_internal/...

Requirements:
    pip install pyinstaller

Notes:
    - The backend is Python, so Tauri cannot compile it into the Rust binary.
      The standard Tauri path is a bundled external executable.
    - This uses PyInstaller one-directory mode. One-file mode extracts ~900 MB
      to %TEMP% on every launch and took minutes to start.
    - Runtime files (.env, data config, models) are copied into _internal/ so
      the frozen backend resolves them from the same tree.
    - Run this script whenever backend source changes before `tauri build`.

SHARE BUILD (--release, 2026-12-06):
    The default build is PRIVATE: it copies .env files, every data/*.json and
    the whole backend/ folder from disk (logs, sessions, backend/data/*.db).
    `--release` builds a bundle that is safe to give to another person:
      - backend source = git-tracked files only (+ the native DLLs named in
        NATIVE_UNTRACKED), staged in build_pyinstaller/release_src;
      - no .env files and no data/ folder; a seed set goes to _internal/seed/data
        and scripts/start-backend.py links data/ to a per-user folder on first start;
      - a scan fails the build on secrets, databases or owner paths.
"""

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

# ── Paths ───────────────────────────────────────────────────────────────────
SCRIPT_DIR   = Path(__file__).resolve().parent
PROJECT_ROOT = SCRIPT_DIR.parents[1]
ENTRY_POINT  = PROJECT_ROOT / "scripts" / "start-backend.py"
SPEC_PATH    = SCRIPT_DIR / "iris-backend.spec"
BUILD_DIR    = PROJECT_ROOT / "build_pyinstaller"
RESOURCES_DIR = PROJECT_ROOT / "src-tauri" / "resources" / "iris-backend"
DIST_DIR     = BUILD_DIR / "dist"
WORK_DIR     = BUILD_DIR / "work"
RELEASE_SRC  = BUILD_DIR / "release_src"

# Ignored by git but required at runtime by the encrypted store.
NATIVE_UNTRACKED = ["backend/native/e_sqlcipher.dll"]

# Tracked, but development notes the runtime never reads; they hold the
# owner's local paths.
RELEASE_EXCLUDE = {"backend/memory/implementation_plan.md"}

# Generic memory config for a fresh install: a new store inside the per-user
# data folder, key from the OS keychain. Never the owner's file.
SEED_MEMORY_CONFIG = {"db_path": "data/memory.db", "encryption_enabled": True, "key_source": "keychain"}

# Anything matching these must not be in a share bundle.
_FORBIDDEN_NAMES = re.compile(r"(^\.env(\..*)?$)|(\.(db|db-wal|db-shm|sqlite|sqlite3|log|gguf|ggml|safetensors|ckpt|onnx|pt|pth)$)", re.I)
_FORBIDDEN_DIRS = {"sessions", ".iris-logs", "tts_dumps", "narration_logs", "terminal_history"}
_TEXT_EXT = {".json", ".py", ".txt", ".yaml", ".yml", ".toml", ".cfg", ".ini", ".md", ".log", ".env", ".js", ".html", ".jsonl", ".csv"}
_SECRET_PATTERNS = [
    re.compile(p) for p in (
        r"ghp_[A-Za-z0-9]{30,}", r"github_pat_[A-Za-z0-9_]{30,}", r"sk-ant-[A-Za-z0-9_-]{20,}",
        r"sk-(proj-)?[A-Za-z0-9]{32,}", r"AIza[0-9A-Za-z_-]{30,}", r"xox[bp]-[A-Za-z0-9-]{20,}",
    )
]
_OWNER_PATTERNS = [re.compile(r"D:[/\\]+IRIS[/\\]+store", re.I)]


def _python_executable() -> str:
    """Prefer the project venv so PyInstaller sees the backend dependencies."""
    if sys.platform == "win32":
        venv_python = PROJECT_ROOT / ".venv" / "Scripts" / "python.exe"
    else:
        venv_python = PROJECT_ROOT / ".venv" / "bin" / "python"
    return str(venv_python) if venv_python.exists() else sys.executable


def check_pyinstaller() -> bool:
    try:
        import PyInstaller  # noqa: F401
        return True
    except ImportError:
        return False


def _copy_runtime_files(bundle_root: Path) -> None:
    """Copy the files the frozen backend needs beside its package tree."""
    internal = bundle_root / "_internal"

    for name in (".env", ".env.local"):
        src = PROJECT_ROOT / name
        if src.exists():
            shutil.copy2(src, internal / name)

    data_dir = internal / "data"
    data_dir.mkdir(parents=True, exist_ok=True)
    for src in (PROJECT_ROOT / "data").glob("*.json"):
        if src.is_file():
            shutil.copy2(src, data_dir / src.name)

    # Pocket-TTS clones the default voice from this reference clip. It is not
    # JSON, so the glob above misses it; without it the frozen worker falls
    # back to a catalog voice (or no voice when offline).
    reference_audio = PROJECT_ROOT / "data" / "TOMV2.wav"
    if reference_audio.exists():
        shutil.copy2(reference_audio, data_dir / reference_audio.name)

    models_src = PROJECT_ROOT / "models"
    if models_src.is_dir():
        shutil.copytree(models_src, internal / "models", dirs_exist_ok=True)

    integrations_src = PROJECT_ROOT / "integrations"
    if integrations_src.is_dir():
        shutil.copytree(integrations_src, internal / "integrations", dirs_exist_ok=True)


def _stage_release_source() -> Path:
    """Copy git-tracked backend files (no tests) plus NATIVE_UNTRACKED."""
    files = subprocess.run(
        ["git", "ls-files", "-z", "backend"], cwd=PROJECT_ROOT,
        capture_output=True, text=True, check=True,
    ).stdout.split("\0")
    if RELEASE_SRC.resolve() != PROJECT_ROOT / "build_pyinstaller/release_src":
        raise RuntimeError("Unexpected staging path")
    if RELEASE_SRC.exists():
        shutil.rmtree(RELEASE_SRC)
    count = 0
    for rel in [f for f in files if f] + NATIVE_UNTRACKED:
        if rel.startswith("backend/tests/") or rel in RELEASE_EXCLUDE:
            continue
        src = PROJECT_ROOT / rel
        if not src.is_file():
            if rel in NATIVE_UNTRACKED:
                print(f"[ERROR] required native file missing: {rel}")
                sys.exit(1)
            continue  # tracked but deleted in the working tree
        dst = RELEASE_SRC / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        if rel == "backend/agent/skills/config.yaml":
            # The app persists the owner's switches in this tracked file.
            dst.write_bytes(subprocess.check_output(["git", "show", f"HEAD:{rel}"], cwd=PROJECT_ROOT))
        else:
            shutil.copy2(src, dst)
        count += 1
    print(f"   Staged {count} backend files (git-tracked only) in {RELEASE_SRC}")
    return RELEASE_SRC / "backend"


def _copy_release_files(bundle_root: Path) -> None:
    """Share build: seed data only; integrations without node_modules."""
    internal = bundle_root / "_internal"
    seed = internal / "seed" / "data"
    seed.mkdir(parents=True, exist_ok=True)
    (seed / "memory_config.json").write_text(json.dumps(SEED_MEMORY_CONFIG, indent=2), encoding="utf-8")
    reference_audio = PROJECT_ROOT / "data" / "TOMV2.wav"
    if reference_audio.exists():
        shutil.copy2(reference_audio, seed / reference_audio.name)
    tracked = subprocess.run(
        ["git", "ls-files", "-z", "integrations", "models", "lib/workspace/elements.json", "lib/workspace/modules/builtin.json",
        "lib/workspace/craft", "lib/workspace/library", "lib/workspace/motion", "resources/notices"], cwd=PROJECT_ROOT,
        capture_output=True, text=True, check=True,
    ).stdout.split("\0")
    for rel in filter(None, tracked):
        src = PROJECT_ROOT / rel
        if src.is_file():
            dst = internal / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dst)


    # Only ship the named runtime assets. The source directories may contain local work.
    from importlib.metadata import distribution

    def copy_asset(rel: str) -> None:
        src = PROJECT_ROOT / rel
        if not src.resolve().is_relative_to(PROJECT_ROOT) or ".." in Path(rel).parts:
            raise ValueError(f"Unexpected asset path: {rel}")
        dst = internal / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dst)

    for name in ("ffmpeg.exe", "ffprobe.exe", "LICENSE.txt", "SOURCE.txt", "avcodec-62.dll",
                 "avdevice-62.dll", "avfilter-11.dll", "avformat-62.dll", "avutil-60.dll",
                 "swresample-6.dll", "swscale-9.dll"):
        copy_asset("resources/ffmpeg/" + name)
    ff = internal / "resources/ffmpeg/ffmpeg.exe"
    version = subprocess.check_output([str(ff), "-version"], cwd=ff.parent, text=True, timeout=15)
    if "configuration:" not in version or "--enable-gpl" in version or "--enable-nonfree" in version:
        raise RuntimeError("Share build requires a verified LGPL FFmpeg")
    copy_asset("resources/materials/index.json")
    index = json.loads((internal / "resources/materials/index.json").read_text(encoding="utf8"))
    for material in index["materials"].values():
        for layer in material["maps"].values():
            copy_asset("resources/materials/" + layer["file"])
    for light in index["lights"].values():
        copy_asset("resources/materials/" + light["file"])
    for name in ("manifold-3d/manifold.js", "manifold-3d/manifold.wasm",
                 "three-gpu-pathtracer/build/index.umd.cjs", "three-mesh-bvh/build/index.umd.cjs",
                 "three/build/three.min.js", "three/build/three.module.min.js"):
        copy_asset("node_modules/" + name)
    for path in (PROJECT_ROOT / "node_modules/three/examples/jsm").rglob("*.js"):
        copy_asset(path.relative_to(PROJECT_ROOT).as_posix())
    notices = internal / "resources/notices"
    for name in ("SOURCES.txt", "LICENSE_LGPL_21.txt", "OCCT_LGPL_EXCEPTION.txt", "OCP-LICENSE.txt"):
        if not (notices / name).stat().st_size:
            raise ValueError(f"Empty notice: {name}")
    for name in ("three", "three-gpu-pathtracer", "three-mesh-bvh", "manifold-3d"):
        shutil.copy2(PROJECT_ROOT / "node_modules" / name / "LICENSE", notices / f"{name}-LICENSE.txt")
    manifold = distribution("manifold3d")
    for name in ("LICENSE", "AUTHORS"):
        source = next(f for f in manifold.files if f.as_posix().endswith("/licenses/" + name))
        shutil.copy2(source.locate(), notices / f"manifold3d-{name}.txt")


def scan_share_bundle(root: Path) -> list[str]:
    """Return every reason this folder must not be shared (empty = clean)."""
    problems: list[str] = []
    owner_home = str(Path.home()).lower().replace("\\", "/")
    if not root.is_dir() or root.is_symlink() or root.is_junction():
        return [f"missing or linked resource: {root}"]
    for path in root.rglob("*"):
        rel = path.relative_to(root).as_posix()
        if path.is_symlink() or path.is_junction():
            problems.append(f"linked resource: {rel}")
            continue
        if path.is_dir():
            # backend/sessions is also a code package: flag a folder with one of
            # these names only when it holds something that is not code.
            if path.name in _FORBIDDEN_DIRS and any(
                f.is_file() and f.suffix not in (".py", ".pyc") for f in path.rglob("*")
            ):
                problems.append(f"private folder: {rel}")
            continue
        if _FORBIDDEN_NAMES.search(path.name):
            problems.append(f"private file: {rel}")
            continue
        if path.suffix.lower() in _TEXT_EXT:
            try:
                text = path.read_text(encoding="utf-8", errors="ignore")
            except OSError:
                problems.append(f"unreadable: {rel}")
                continue
            for pat in _SECRET_PATTERNS:
                if pat.search(text):
                    problems.append(f"secret-like token ({pat.pattern[:12]}...): {rel}")
            for pat in _OWNER_PATTERNS:
                if pat.search(text) and not rel.startswith(("backend/", "_internal/backend/")):
                    problems.append(f"owner store path: {rel}")
            if owner_home and owner_home in text.lower().replace("\\", "/") and not rel.endswith(".py"):
                problems.append(f"owner home path: {rel}")
    return problems


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--release", action="store_true",
                        help="share build: no owner data, git-tracked source only")
    args = parser.parse_args()

    dist = BUILD_DIR / "share" if args.release else DIST_DIR
    print(">> IRIS Backend Build Script")
    print(f"   Mode:      {'SHARE (release)' if args.release else 'private'}")
    print(f"   Platform:  {sys.platform}")
    print(f"   Entry:     {ENTRY_POINT}")
    print(f"   Output:    {dist}")
    print()

    if not check_pyinstaller():
        print("[ERROR] PyInstaller not found. Run: pip install pyinstaller")
        sys.exit(1)

    if not ENTRY_POINT.exists():
        print(f"[ERROR] Entry point not found: {ENTRY_POINT}")
        sys.exit(1)

    if not SPEC_PATH.exists():
        print(f"[ERROR] Spec file not found: {SPEC_PATH}")
        sys.exit(1)

    if dist.resolve() != PROJECT_ROOT / "build_pyinstaller" / dist.name:
        raise RuntimeError(f"Unexpected build path: {dist}")
    if WORK_DIR.resolve() != PROJECT_ROOT / "build_pyinstaller/work":
        raise RuntimeError("Unexpected work path")
    BUILD_DIR.mkdir(parents=True, exist_ok=True)

    # The spec owns the full dependency/data graph. A plain --onefile invocation
    # misses the backend package and produces an exe that fails at import time.
    cmd = [
        _python_executable(), "-m", "PyInstaller",
        "--noconfirm",
        "--clean",
        "--distpath", str(dist),
        "--workpath", str(WORK_DIR),
        str(SPEC_PATH),
    ]

    print(f"Running PyInstaller from {SPEC_PATH}...")
    env = dict(os.environ)
    if args.release:
        env["IRIS_BACKEND_SRC"] = str(_stage_release_source())
    result = subprocess.run(cmd, cwd=str(PROJECT_ROOT), env=env)

    if result.returncode != 0:
        print("[ERROR] PyInstaller failed — see output above")
        sys.exit(1)

    built = dist / "iris-backend"
    exe_name = "iris-backend.exe" if sys.platform == "win32" else "iris-backend"
    if not (built / exe_name).exists():
        print(f"[ERROR] Expected PyInstaller output not found: {built / exe_name}")
        sys.exit(1)

    if args.release:
        driver = built / "_internal/playwright/driver"
        for required in ("node.exe", "package/cli.js", "package/browsers.json", "package/LICENSE"):
            if not (driver / required).is_file():
                raise FileNotFoundError(driver / required)
        subprocess.run([str(driver / "node.exe"), str(driver / "package/cli.js"), "--version"],
                       check=True, cwd=driver, timeout=30)
        _copy_release_files(built)
        problems = scan_share_bundle(built)
        if problems:
            print(f"[ERROR] share bundle is NOT clean ({len(problems)} problem(s)):")
            for p in problems[:50]:
                print(f"   - {p}")
            sys.exit(2)
        print("[OK] share scan: no secrets, databases or owner data found")
    else:
        if RESOURCES_DIR.exists():
            if RESOURCES_DIR.resolve() != PROJECT_ROOT / "src-tauri/resources/iris-backend":
                raise RuntimeError("Unexpected backend resource path")
            shutil.rmtree(RESOURCES_DIR)
        shutil.copytree(built, RESOURCES_DIR)
        _copy_runtime_files(RESOURCES_DIR)

    total = sum(p.stat().st_size for p in built.rglob("*") if p.is_file())
    print(f"\n[OK] Backend bundle: {built}")
    print(f"[OK] Build complete — {total / (1024 * 1024):.1f} MB")
    print()
    print("Next steps:")
    print("  1. npm run build:static")
    print("  2. npx tauri build")
    print("  3. Install the bundle and verify the backend starts automatically")


if __name__ == "__main__":
    main()
