"""d1 server - the Oracle's own llama-server, always on (owner, 2026-12-07).

Plain picture: the Oracle used to borrow a room in someone else's house. d1 lived on the
shared server (:8082), which hosts whatever local CHAT model the user loads; when the user
loaded another model there (Inkling-2-Mini), or none, the Oracle had nowhere to live and
every decision fail-closed to its incumbent. Measured 2026-12-07: "shared server not
serving d1 ... Oracle unavailable" at every backend start that day.

Owner: "d1 should always be available even if it needs another local model - we can run
more than one local model." So d1 gets its own server, like the embedding sidecar
(:18183) and the tool model server (:8091): spawned at boot, adopted across backend
restarts, spared by LocalModelManager's orphan sweep, never replaced by a chat-model load.

Serving contract (the flags the shared server used for a d1 build, local_model_manager):
  * GPU (-ngl 99; owner 2026-12-07 "Move to GPU", replacing the earlier "Oracle stays on
    CPU" rule after measuring CPU p50 589 ms vs GPU p95 198 ms). IRIS_D1_GPU_LAYERS=0 = CPU.
  * --ctx-size 8192 and the PHYSICAL batch equal to it: the native Decision Index API
    builds one graph per prompt; a 1631-token menu failed at the default 512.
  * --cache-ram 0: Oracle prompts share ~4 tokens, the host prompt cache never paid.
  * --mmproj when present: the guard job declares an image.
The identity is the served filename (decision_backend_d1), so calibration rows measured on
d1-2B-Q4_K_M stay this backend's rows. IRIS_D1_SIDECAR=0 returns to the shared server.
"""
from __future__ import annotations

import atexit
import logging
import os
import threading
import time
from pathlib import Path
from typing import Optional

logger = logging.getLogger("d1_server")

D1_PORT = int(os.environ.get("IRIS_D1_PORT", "8094"))
_DEFAULT_MODEL_NAME = "d1-2B-Q4_K_M.gguf"
_CTX = int(os.environ.get("IRIS_D1_CTX", "8192"))
# GPU by default (owner 2026-12-07, "Move to GPU"): measured on this machine, CPU scoring p50
# 589 ms / p95 697 ms vs the GPU baseline p95 198 ms (scripts/bench_decision_engine.py), with
# 1.3 of 8 GB VRAM in use. IRIS_D1_GPU_LAYERS=0 puts it back on the CPU.
_NGL = os.environ.get("IRIS_D1_GPU_LAYERS", "99")

_proc = None
_lock = threading.Lock()
_disabled = False
_failed = 0


def enabled() -> bool:
    return os.environ.get("IRIS_D1_SIDECAR", "1") != "0"


def _binary() -> Optional[str]:
    try:
        from backend.tools.vision_provider import _find_llama_server_binary

        return _find_llama_server_binary()
    except Exception:  # noqa: BLE001 - no binary: the Oracle stays unavailable, logged
        return None


def _model_path() -> Optional[str]:
    env = os.environ.get("IRIS_D1_MODEL_PATH")
    if env and Path(env).exists():
        return env
    try:
        from backend.agent.local_model_manager import LocalModelManager

        for cand in (LocalModelManager.MODELS_DIR, Path.home() / ".lmstudio" / "models"):
            hits = sorted(Path(cand).rglob(_DEFAULT_MODEL_NAME))
            if hits:
                return str(hits[0])
    except Exception as exc:  # noqa: BLE001
        logger.warning("[d1Server] model search failed: %r", exc)
    return None


def _mmproj_for(model: str) -> Optional[str]:
    hits = sorted(Path(model).parent.glob("mmproj-*.gguf"))
    return str(hits[0]) if hits else None


def _health_ok(timeout_s: float = 2.0) -> bool:
    try:
        import httpx

        return httpx.get(f"http://127.0.0.1:{D1_PORT}/health", timeout=timeout_s).status_code == 200
    except Exception:
        return False


def serves_d1(timeout_s: float = 3.0) -> bool:
    """The server on the port SERVES a d1 build (/v1/models), not merely answers /health."""
    try:
        import httpx

        from backend.agent.decision_backend_d1 import is_d1_build

        r = httpx.get(f"http://127.0.0.1:{D1_PORT}/v1/models", timeout=timeout_s)
        if r.status_code != 200:
            return False
        return any(is_d1_build(str(m.get("id", ""))) for m in (r.json().get("data") or []))
    except Exception:
        return False


def _spawn() -> bool:
    global _proc
    binary, model = _binary(), _model_path()
    if not binary or not model:
        logger.warning("[d1Server] cannot start: binary=%s model=%s", bool(binary), bool(model))
        return False
    import subprocess

    cmd = [binary, "-m", model, "--port", str(D1_PORT), "-ngl", _NGL,
           "--ctx-size", str(_CTX), "--batch-size", str(_CTX), "--ubatch-size", str(_CTX),
           "--cache-ram", "0", "--parallel", "1"]
    mmproj = _mmproj_for(model)
    if mmproj:
        cmd += ["--mmproj", mmproj]
    try:
        _proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                 creationflags=getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0))
    except Exception as exc:  # noqa: BLE001
        logger.warning("[d1Server] spawn failed: %r", exc)
        return False
    deadline = time.time() + 180.0
    while time.time() < deadline:
        if _proc.poll() is not None:
            logger.warning("[d1Server] llama-server exited during startup (code=%s); port %d held by "
                           "another server?", _proc.returncode, D1_PORT)
            _proc = None
            return False
        if _health_ok() and serves_d1():
            logger.info("[d1Server] up on port %d serving %s (pid %s, %s%s)", D1_PORT, Path(model).name,
                        _proc.pid, "cpu" if _NGL == "0" else "gpu", ", mmproj" if mmproj else "")
            return True
        time.sleep(1.0)
    logger.warning("[d1Server] did not become healthy in 180 s")
    return False


def ensure_running() -> bool:
    """Idempotent; adopts a healthy server on the port that serves d1. Never raises."""
    global _disabled, _failed
    if not enabled():
        return False
    with _lock:
        if _disabled:
            return False
        if _health_ok() and (_proc is not None or serves_d1()):
            return True
        if _failed >= 2:
            _disabled = True
            logger.error("[d1Server] %d consecutive spawn failures - the Oracle stays unavailable "
                         "this process (consumers fail closed)", _failed)
            return False
        ok = _spawn()
        _failed = 0 if ok else _failed + 1
        return ok


def _shutdown() -> None:
    """atexit: stop only the process WE spawned. A backend restart re-adopts nothing it did
    not start; the next boot spawns again (CPU start is seconds)."""
    global _proc
    if _proc is not None:
        try:
            _proc.terminate()
            _proc.wait(timeout=5)
        except Exception:
            try:
                _proc.kill()
            except Exception:
                pass
        _proc = None


atexit.register(_shutdown)
