"""
IRIS Backend Startup Script
Uses uvicorn programmatically to avoid subprocess Python path issues
"""
import os
import sys
import io
import signal
import asyncio
from pathlib import Path

# ── Force UTF-8 stdout/stderr BEFORE any other imports or logging ──
# On Windows a non-TTY / piped stdout uses a 'charmap' codec that cannot
# encode non-ASCII (e.g. the '→' arrow in some log lines). That raises
# UnicodeEncodeError and aborts backend startup depending on how the
# process was launched. Reconfiguring the streams to UTF-8 (errors="replace")
# makes startup reliable from any shell.
try:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    else:  # Python <3.7 fallback
        sys.stdout = io.TextIOWrapper(
            sys.stdout.buffer, encoding="utf-8", errors="replace"
        )
except Exception:
    pass
try:
    if hasattr(sys.stderr, "reconfigure"):
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    else:
        sys.stderr = io.TextIOWrapper(
            sys.stderr.buffer, encoding="utf-8", errors="replace"
        )
except Exception:
    pass

# The repository root, one level above this script. This file moved into
# scripts/ during the repository cleanup; resolving only its own parent made
# every repo-relative path point at scripts/ and left `backend` off sys.path.
base_dir = Path(__file__).resolve().parents[1]
os.chdir(base_dir)
if str(base_dir) not in sys.path:
    sys.path.insert(0, str(base_dir))

# Per-user data for a SHARE build. Every store path in the backend is anchored
# to <bundle>/_internal/data (REPO_ROOT / "data"), which is inside the install
# folder. A share build ships NO data folder (scripts/build/build_backend.py
# --release), so on first start this links <bundle>/_internal/data to a
# per-user folder and seeds it from <bundle>/_internal/seed/data. One link
# moves every data path at once; the app never reads the build owner's files.
# A private build (data folder present) is left exactly as it is.
# The bundle's code root is sys._MEIPASS (<bundle>/_internal), NOT base_dir
# (<bundle>): backend/memory/config.py anchors REPO_ROOT there.
_bundle_root = Path(getattr(sys, "_MEIPASS", base_dir))
if getattr(sys, "frozen", False) and not (_bundle_root / "data").exists():
    _seed = _bundle_root / "seed" / "data"
    _home = Path(
        os.environ.get("IRIS_DATA_HOME")
        or (Path(os.environ.get("LOCALAPPDATA") or Path.home()) / "IRIS" / "data")
    )
    try:
        _home.mkdir(parents=True, exist_ok=True)
        if _seed.is_dir():
            import shutil as _shutil

            for _src in _seed.iterdir():
                _dst = _home / _src.name
                if _src.is_file() and not _dst.exists():
                    _shutil.copy2(_src, _dst)
        if sys.platform == "win32":
            import _winapi

            _winapi.CreateJunction(str(_home), str(_bundle_root / "data"))
        else:
            os.symlink(str(_home), str(_bundle_root / "data"), target_is_directory=True)
        print(f"[start-backend] user data folder: {_home}")
    except Exception as _exc:  # noqa: BLE001 - fail closed: no data folder, no start
        print(f"[start-backend] could not set up the user data folder {_home}: {_exc!r}")
        raise SystemExit(3)

# Frozen one-directory builds have no Python interpreter to run `-m module`.
# Child processes (TTS worker, crawler worker) still spawn `sys.executable -m`
# with the frozen backend exe, so dispatch that module here before the server
# starts. Without this, the child runs a second backend, fails to bind port
# 8090, and the parent reports "worker exited during startup".
if getattr(sys, "frozen", False) and "-m" in sys.argv:
    _m_index = sys.argv.index("-m")
    if _m_index + 1 < len(sys.argv):
        _module_name = sys.argv[_m_index + 1]
        sys.argv = [sys.argv[0], *sys.argv[_m_index + 2:]]
        import runpy

        runpy.run_module(_module_name, run_name="__main__", alter_sys=True)
        raise SystemExit(0)

# A native crash (an access violation in a C extension) leaves NO traceback:
# the process dies with 0xC0000005 and the log has nothing (measured
# 2026-11-02, the backend died during the eval and the cause was unknown).
# faulthandler catches Windows fatal exceptions and writes the stack of every
# thread to a file, so the next crash says WHERE it happened.
try:
    import faulthandler

    _fh_path = base_dir / "logs" / "faulthandler_backend.log"
    _fh_path.parent.mkdir(parents=True, exist_ok=True)
    faulthandler.enable(
        file=_fh_path.open("a", encoding="utf-8"), all_threads=True
    )
    # NOTE: faulthandler.enable() keeps ONE file handler. The crash handler
    # further down (logs/crash_traceback.log) replaces this one, so this file
    # stays empty. The confirmation print lives with the crash handler.
except Exception:  # noqa: BLE001 - a missing dump must never block the start
    pass

# ── Boot clock (2026-11-04) ─────────────────────────────────────────────────
# Set once and INHERITED across the venv re-exec below, so the startup-complete
# log can report the FULL boot. The owner's standard is 5 min; without a number
# in the log a slow start is invisible (it looked like "14 min" with no phase).
os.environ.setdefault("IRIS_PROCESS_START_EPOCH", str(__import__("time").time()))

# ── The memory store needs SQLCipher ─────────────────────────────────────────
# The live store (D:/IRIS/store/memory.db) is encrypted and can only be opened
# with the `sqlcipher3` module. The SYSTEM python on this machine does not have
# it; the project venv does. Started on the system python the backend runs
# WITHOUT memory: every ledger row is refused ("ffi_init_engine() was never
# called, so there is no engine at all") and the Oracle calibration rows
# cannot be read by the tooling either.
#
# So: if this interpreter cannot import sqlcipher3 and the project venv can,
# run the backend under the venv. One re-exec, then the real interpreter runs.
if not os.environ.get("IRIS_BACKEND_REEXEC_DONE"):
    try:
        import sqlcipher3  # noqa: F401

        _HAS_SQLCIPHER = True
    except Exception:
        _HAS_SQLCIPHER = False
    if not _HAS_SQLCIPHER:
        _venv_py = base_dir / ".venv" / "Scripts" / "python.exe"
        if _venv_py.exists():
            import subprocess

            os.environ["IRIS_BACKEND_REEXEC_DONE"] = "1"
            print(
                "[start-backend] sqlcipher3 is missing in this interpreter; "
                "re-running under the project venv (%s) so the encrypted "
                "memory store can be opened." % _venv_py,
                flush=True,
            )
            # No console window: a detached helper must not add a taskbar button.
            _proc = subprocess.Popen(
                [str(_venv_py), str(Path(__file__).resolve()), *sys.argv[1:]],
                creationflags=subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0,
            )
            try:
                _code = _proc.wait()
            except KeyboardInterrupt:
                _proc.terminate()
                _code = 130
            # A Windows exit code can be UNSIGNED (0xC0000005 = an access
            # violation = 3221225477) and os._exit takes a C int: passing the
            # raw code raised OverflowError and the wrapper died with a
            # traceback instead of the child's status.
            #
            # The exit code is also RECORDED: the manager detaches, so nobody
            # sees the status, and three crashes left no trace at all
            # (measured 2026-11-02, 00:00 / 03:38 / 09:02).
            try:
                import json as _json
                import time as _time

                _exit_file = base_dir / "logs" / "backend_exit.json"
                _exit_file.parent.mkdir(parents=True, exist_ok=True)
                _exit_file.write_text(
                    _json.dumps(
                        {
                            "exit_code": _code,
                            "at": _time.strftime("%Y-%m-%dT%H:%M:%S"),
                        },
                        indent=2,
                    ),
                    encoding="utf-8",
                )
            except Exception:  # noqa: BLE001 - the record never blocks the exit
                pass
            os._exit(_code if 0 <= _code < 256 else 1)


# ── Optional: periodic all-thread stack dump for diagnosing silent hangs ─────
# Off unless IRIS_FAULTHANDLER_DUMP is set to a positive number of seconds.
# A wedged worker thread (e.g. a DER step blocked inside asyncio.run, or an
# await that never returns) is otherwise INVISIBLE: the process stays alive,
# the gateway keeps answering pings, and no log line is ever emitted. This
# writes every thread's stack to faulthandler_dump.log on an interval so the
# blocking frame can be identified instead of inferred.
#   Usage:  set IRIS_FAULTHANDLER_DUMP=20  (dump every 20s)
try:
    _fh_every = float(os.environ.get("IRIS_FAULTHANDLER_DUMP", "0") or 0)
    if _fh_every > 0:
        # GIL-holding sampler (2026-11-09): faulthandler.dump_traceback_later
        # crashed the process it watched (backend/utils/stack_sampler.py).
        from backend.utils.stack_sampler import start as _start_sampler

        # PER-PID, APPEND (2026-10-19): the old fixed name was opened with
        # "w", so every backend start TRUNCATED the previous process's dumps -
        # the pre-death evidence of the silent crashes (2026-10-18: three
        # backend deaths, the periodic dumps of each lost at the next start).
        # A per-pid file survives the restart and keeps the last seconds.
        _fh_path = base_dir / f"faulthandler_dump_{os.getpid()}.log"
        _fh_file = open(_fh_path, "w", encoding="utf-8", errors="replace")
        _start_sampler(_fh_file, _fh_every, name="faulthandler-dump-sampler")
        print(f"   Faulthandler: dumping all thread stacks every {_fh_every:g}s -> {_fh_path}")
except Exception as _fh_exc:  # never let a diagnostic block startup
    print(f"   Faulthandler setup skipped: {_fh_exc}")

# ── Always: a native crash leaves the Python stacks behind ───────────────────
# The backend died 3 times (2026-09-30 11:21, 2026-10-01 13:10 and 15:18) with
# an access violation (0xc0000005) inside python314.dll at the SAME offset, and
# left no traceback: nothing had called faulthandler.enable(). With it, a fatal
# signal writes every thread's Python stack to logs/crash_traceback.log
# (appended, timestamped). Standard library, no cost until a crash.
try:
    import faulthandler as _fh_crash
    import time as _fh_time

    _crash_fh = open(base_dir / "logs" / "crash_traceback.log", "a",
                     encoding="utf-8", errors="replace")
    _crash_fh.write(f"\n=== backend start {_fh_time.strftime('%Y-%m-%d %H:%M:%S')} "
                    f"pid {os.getpid()} ===\n")
    _crash_fh.flush()
    _fh_crash.enable(file=_crash_fh, all_threads=True)
    # Say so: a crash leaves an EMPTY dump file when the handler was never
    # installed, and the two cases look the same from the outside.
    print(
        "[start-backend] crash dump handler -> logs/crash_traceback.log (pid %s)"
        % os.getpid(),
        flush=True,
    )
except Exception as _fh_crash_exc:  # never let a diagnostic block startup
    print(f"   Crash traceback handler skipped: {_fh_crash_exc}")

# ── Never trust or write stale bytecode ──────────────────────────────────────
# A prior incident had a running backend (PID 15768) executing OLD .pyc bytecode
# from __pycache__ while the source on disk already carried a fix — the edit was
# invisible at runtime. To make that structurally impossible:
#   1. Disable bytecode writing for this process (no .pyc is ever produced).
#   2. Export the env var so any subprocess/importlib cache is also disabled.
#   3. Purge any pre-existing __pycache__ so stale .pyc from before this guard
#      can never be served on the next launch (self-healing).
#
# HASH-CHECKED BYTECODE (2026-10-12): with no cache at all, every boot compiled
# all ~1,330 backend modules - the largest part of a 42 s pre-startup on this
# 2-core machine. A CHECKED-HASH .pyc keeps the guard's promise more strictly
# than "no cache": Python compares it with the SOURCE'S HASH on every import
# and ignores it when the source differs, so stale bytecode can never run (an
# mtime/size check is what the incident above slipped past). So:
#   - import still never WRITES bytecode (sys.dont_write_bytecode);
#   - the purge removes every .pyc that is NOT hash-checked;
#   - a background job, started late so it never competes with startup,
#     writes hash-checked .pyc for the next boot (compileall, one worker).
sys.dont_write_bytecode = True
os.environ["PYTHONDONTWRITEBYTECODE"] = "1"
_PYC_ROOTS = ("backend", "scripts")


def _is_checked_hash_pyc(path) -> bool:
    """PEP 552 header: flags (bytes 4-8) == 0b11 means hash-based + checked."""
    try:
        with open(path, "rb") as fh:
            header = fh.read(8)
        return len(header) == 8 and int.from_bytes(header[4:8], "little") == 0b11
    except OSError:
        return False


_PYC_STAMP = Path(base_dir) / "logs" / "pyc_scan.json"


def _pycache_signature() -> dict:
    """Cheap fingerprint of every project `__pycache__` dir: (mtime_ns, .pyc
    count). SCOPED to the project's own Python — an rglob from base_dir walked
    the WHOLE repo (node_modules, .next, models/) and did not finish in 300 s.

    WHY A STAT, NOT AN OPEN (measured 2026-11-04): the old guard opened all
    3,154 .pyc on EVERY boot. That is 1.4 s once Defender has scanned them and
    144 s on a cold first access — a fixed tax that made a warm boot 2-3 min
    and a cold boot 5-14 min. CPython writes a .pyc atomically (temp +
    os.replace), so a changed dir mtime is the signal that something appeared
    or was replaced. Only those dirs are opened.
    """
    sig = {}
    for _root in _PYC_ROOTS:
        _dir = Path(base_dir) / _root
        if not _dir.is_dir():
            continue
        for _dirpath, _dirnames, _files in os.walk(_dir):
            if os.path.basename(_dirpath) != "__pycache__":
                continue
            try:
                _st = os.stat(_dirpath)
                _count = sum(
                    1 for _e in os.scandir(_dirpath) if _e.name.endswith(".pyc")
                )
            except OSError:
                continue
            sig[str(Path(_dirpath).relative_to(base_dir))] = [
                _st.st_mtime_ns, _count,
            ]
            _dirnames[:] = []  # a __pycache__ has no subdirs of interest
    return sig


def _purge_stale_bytecode() -> int:
    """Delete non-hash-checked .pyc ONLY in dirs changed since the last pass.

    The guard's promise is unchanged: a stale .pyc can never be served, because
    every dir that changed is still inspected before the next boot imports it.
    The cost is no longer paid by the ~3,000 files that did not change.
    """
    import json

    try:
        _prev = json.loads(_PYC_STAMP.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        _prev = {}
    _sig = _pycache_signature()
    _purged = 0
    for _rel, _fingerprint in _sig.items():
        if _prev.get(_rel) == _fingerprint:
            continue
        try:
            for _pyc in (Path(base_dir) / _rel).glob("*.pyc"):
                if _is_checked_hash_pyc(_pyc):
                    continue
                try:
                    _pyc.unlink()
                    _purged += 1
                except OSError:
                    pass
        except OSError:
            pass
    # Re-read the dirs we touched, then stamp: the NEXT boot can skip them.
    for _rel in _sig:
        if _prev.get(_rel) == _sig[_rel]:
            continue
        try:
            _st = os.stat(Path(base_dir) / _rel)
            _count = sum(
                1 for _e in os.scandir(Path(base_dir) / _rel)
                if _e.name.endswith(".pyc")
            )
            _sig[_rel] = [_st.st_mtime_ns, _count]
        except OSError:
            pass
    try:
        _PYC_STAMP.parent.mkdir(parents=True, exist_ok=True)
        _tmp = _PYC_STAMP.with_suffix(".tmp")
        _tmp.write_text(json.dumps(_sig), encoding="utf-8")
        os.replace(_tmp, _PYC_STAMP)
    except OSError:
        pass
    return _purged


try:
    _purged = _purge_stale_bytecode()
    if _purged:
        print(f"   Purged {_purged} non-hash-checked .pyc file(s)")
except Exception:
    pass


def _write_checked_hash_bytecode() -> None:
    """Write hash-checked .pyc for the NEXT boot. Late and single-worker: it
    must not take CPU from startup or from the first turns."""
    import time as _t

    _t.sleep(180.0)
    try:
        import importlib.util
        import py_compile

        _written = 0
        for _root in _PYC_ROOTS:
            for _src in (Path(base_dir) / _root).rglob("*.py"):
                try:
                    _pyc = Path(importlib.util.cache_from_source(str(_src)))
                    _data = _src.read_bytes()
                    if _pyc.exists() and _is_checked_hash_pyc(_pyc):
                        with open(_pyc, "rb") as _fh:
                            _fh.seek(8)
                            if _fh.read(8) == importlib.util.source_hash(_data):
                                continue  # current: nothing to do
                    py_compile.compile(
                        str(_src), cfile=str(_pyc), doraise=True,
                        invalidation_mode=py_compile.PycInvalidationMode.CHECKED_HASH,
                    )
                    _written += 1
                    _t.sleep(0.005)  # one small file at a time; never hog a core
                except Exception:  # a file that does not compile is imported from source
                    continue
        if _written:
            print(f"   Bytecode warm-up: {_written} hash-checked .pyc written for the next boot")
        # The warm-up replaced .pyc, so the dir mtimes moved: re-stamp now or
        # the next boot re-opens every dir we just wrote (the old 144 s tax).
        _purge_stale_bytecode()
    except Exception as _pyc_exc:  # never let a cache warm-up hurt the backend
        print(f"   Bytecode warm-up skipped: {_pyc_exc}")


import threading as _pyc_threading

_pyc_threading.Thread(
    target=_write_checked_hash_bytecode, daemon=True, name="iris-pyc-warm",
).start()

# Add project root to Python path BEFORE any imports
sys.path.insert(0, str(base_dir))

# Set PYTHONPATH environment variable for subprocesses
os.environ['PYTHONPATH'] = str(base_dir) + os.pathsep + os.environ.get('PYTHONPATH', '')

# Load environment variables from .env file
from dotenv import load_dotenv
# Load .env (defaults), then .env.local (secrets override)
load_dotenv(base_dir / ".env")
load_dotenv(base_dir / ".env.local", override=True)

# Set HF_HUB_DISABLE_SYMLINKS_WARNING for HuggingFace
os.environ.setdefault('HF_HUB_DISABLE_SYMLINKS_WARNING', '1')

# Ensure a CA bundle is configured for outbound HTTPS (httpx/requests).
# This machine's OpenSSL ships with no system CA bundle (cafile=None on
# Windows), which broke every cloud LLM call with CERTIFICATE_VERIFY_FAILED.
# If .env.local didn't already set these, resolve the certifi bundle here.
# Done before importing uvicorn/app so every outbound client picks it up.
# A set value that names a missing file is worse than none: every HTTPS call
# then fails with FileNotFoundError (2026-12-06: .env.local still named the old
# `venv` folder after the move to `.venv`, and the Hugging Face lists, web
# search and cloud calls all broke). Such a value is replaced, loudly.
for _ca_var in ('SSL_CERT_FILE', 'REQUESTS_CA_BUNDLE'):
    _ca_val = os.environ.get(_ca_var)
    if _ca_val and not os.path.isfile(_ca_val):
        print(f"   WARNING: {_ca_var} names a missing file ({_ca_val}); using certifi instead")
        del os.environ[_ca_var]
if not os.environ.get('SSL_CERT_FILE') or not os.environ.get('REQUESTS_CA_BUNDLE'):
    try:
        import certifi
        _ca = certifi.where()
        os.environ.setdefault('SSL_CERT_FILE', _ca)
        os.environ.setdefault('REQUESTS_CA_BUNDLE', _ca)
        print(f"   TLS CA bundle resolved via certifi: {_ca}")
    except Exception as _ca_exc:
        print(f"   WARNING: could not resolve certifi CA bundle ({_ca_exc})")

# Now import and run uvicorn
import uvicorn

# ---------------------------------------------------------------------------
# Harden uvicorn's loggers against non-UTF-8 stdout (Windows charmap).
# Uvicorn installs its own "uvicorn"/"uvicorn.error"/"uvicorn.access"
# StreamHandlers that emit non-ASCII (e.g. the '→' arrow in port logs).
# On a piped/non-TTY stdout this raises UnicodeEncodeError. Reconfigure
# those handlers to UTF-8 so startup is clean from any shell.
# ---------------------------------------------------------------------------
def _harden_uvicorn_loggers() -> None:
    import logging

    for _name in ("uvicorn", "uvicorn.error", "uvicorn.access"):
        _log = logging.getLogger(_name)
        for _h in _log.handlers:
            _stream = getattr(_h, "stream", None)
            if _stream is None:
                continue
            try:
                _stream.reconfigure(encoding="utf-8", errors="replace")
            except Exception:
                pass


_harden_uvicorn_loggers()

# Read backend port from config (env var override: IRIS_BACKEND_PORT)
try:
    from backend.iris_config import load_config
    _cfg = load_config()
    BACKEND_PORT: int = _cfg.ports.backend_port
except Exception as _exc:
    print(f"   Warning: could not load port config ({_exc}), using default port 8090")
    BACKEND_PORT = int(os.environ.get("IRIS_BACKEND_PORT", 8090))

# ---------------------------------------------------------------------------
# Port cleanup: kill any existing process holding our port so we never
# see "error while attempting to bind on address".
# ---------------------------------------------------------------------------
def _port_occupied(port: int) -> bool:
    """Return True if any process is LISTENING on *port* (TCP)."""
    import subprocess
    try:
        result = subprocess.run(
            ["netstat", "-ano", "-p", "TCP"],
            capture_output=True, text=True
        )
        for line in result.stdout.splitlines():
            if f":{port} " in line and "LISTENING" in line:
                return True
    except Exception:
        pass
    return False


def _kill_port(port: int) -> None:
    """Terminate any process listening on *port* (Windows + Unix).

    Kills the whole process tree (uvicorn + workers) and verifies the port is
    actually freed, escalating to PowerShell if taskkill alone doesn't release
    it. We deliberately do NOT fall back to a different port: the backend must
    stay on the configured port (8090) so the frontend — which is hardcoded to
    8090 — can reach it. Silently drifting to 8091 is exactly what left the orb
    in a permanent "reconnecting" state (and produced the phantom inner glow).
    """
    import subprocess
    try:
        if sys.platform == "win32":
            result = subprocess.run(
                ["netstat", "-ano", "-p", "TCP"],
                capture_output=True, text=True
            )
            for line in result.stdout.splitlines():
                if f":{port} " in line and "LISTENING" in line:
                    parts = line.split()
                    pid = int(parts[-1])
                    if pid and pid != os.getpid():
                        # /T kills the process tree so uvicorn + child workers die.
                        subprocess.run(["taskkill", "/F", "/T", "/PID", str(pid)],
                                       capture_output=True)
                        # taskkill can be flaky from some shells — verify and
                        # escalate to PowerShell Stop-Process if still held.
                        if _port_occupied(port):
                            subprocess.run(
                                ["powershell", "-Command",
                                 f"Stop-Process -Id {pid} -Force -Confirm:$false"],
                                capture_output=True)
                        print(f"   Killed stale process PID {pid} on port {port}")
        else:
            result = subprocess.run(
                ["lsof", "-ti", f":{port}"],
                capture_output=True, text=True
            )
            for pid_str in result.stdout.strip().splitlines():
                pid = int(pid_str)
                if pid and pid != os.getpid():
                    os.kill(pid, signal.SIGTERM)
                    print(f"   Killed stale process PID {pid} on port {port}")
    except Exception as exc:
        print(f"   Warning: could not clear port {port}: {exc}")

_kill_port(BACKEND_PORT)

# A killed backend keeps its LISTENING socket for a few seconds while Windows
# tears the process tree down; checking at once failed two restarts on
# 2026-10-01 although the port was free seconds later. Wait for the release.
import time as _time
_release_deadline = _time.monotonic() + 15.0
while _port_occupied(BACKEND_PORT) and _time.monotonic() < _release_deadline:
    _time.sleep(0.5)

# Verify the configured port is actually free. We must NOT silently fall back
# to another port (e.g. 8091): the frontend is hardcoded to 8090, so a drift
# would leave the UI in a permanent "reconnecting" state. If the port is still
# occupied after the kill above, fail loudly so the operator can free it:
#   netstat -ano -p TCP | findstr :8090   -> note the PID -> taskkill /F /PID <pid>
if _port_occupied(BACKEND_PORT):
    print(f"   ERROR: port {BACKEND_PORT} is still occupied after kill attempt.")
    print(f"   Free it manually, then restart the backend.")
    print(f"     netstat -ano -p TCP | findstr :{BACKEND_PORT}")
    sys.exit(1)

# Global flag for graceful shutdown
shutdown_flag = False

def signal_handler(signum, frame):
    """Handle shutdown signals gracefully"""
    global shutdown_flag
    print(f"\nReceived signal {signum}, shutting down...")
    shutdown_flag = True
    sys.exit(0)

async def run_server():
    """Run the uvicorn server asynchronously"""
    host = os.environ.get("IRIS_BACKEND_HOST", "0.0.0.0")
    config = uvicorn.Config(
        "backend.main:app",
        host=host,
        port=BACKEND_PORT,
        reload=False,  # Disabled for Windows compatibility
        log_level="info"
    )
    server = uvicorn.Server(config)

    # Setup signal handlers
    signal.signal(signal.SIGINT, signal_handler)
    signal.signal(signal.SIGTERM, signal_handler)

    print(f"Starting uvicorn server on http://{host}:{BACKEND_PORT}")
    print(f"  (If tailscale is active, your phone can reach this at http://<machine>.<tailnet>.ts.net:{BACKEND_PORT})")
    await server.serve()

def main():
    """Start the IRIS backend server"""
    print(">> Starting IRIS Backend...")
    print(f"   Python: {sys.executable}")
    print(f"   Base dir: {base_dir}")
    print(f"   Python path: {sys.path[0]}")
    print(f"   PYTHONPATH: {os.environ.get('PYTHONPATH', 'not set')}")
    print()
    
    # TEMP DIAGNOSTIC (2026-09-29, remove after the idle-gap hunt): in-process
    # thread-stack dump every N s. External samplers crashed the backend.
    if os.environ.get("IRIS_STACK_DUMP_S"):
        # A GIL-holding sampler, not faulthandler.dump_traceback_later: that
        # native watchdog walked live frames without the GIL and caused most
        # of the "native 0xC0000005 every ~30 min" deaths (measured
        # 2026-11-09; see backend/utils/stack_sampler.py).
        from backend.utils.stack_sampler import start as _start_sampler
        _dump_fh = open(os.path.join(base_dir, "logs", "stackdump.log"), "w")
        _dump_fh.write(f"start_epoch {__import__('time').time():.3f}\n")
        _dump_fh.flush()
        _start_sampler(_dump_fh, os.environ["IRIS_STACK_DUMP_S"])
    try:
        print("Starting async server...")
        asyncio.run(run_server())
        print("Server stopped normally")
    except KeyboardInterrupt:
        print("\n\n[OK] Server stopped by user")
    except Exception as e:
        print(f"\n[ERROR] Error starting server: {e}")
        import traceback
        traceback.print_exc()
        sys.exit(1)

if __name__ == "__main__":
    main()
