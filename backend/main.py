# main.py
# IRISVOICE/backend/main.py - Audio Engine Initialization Diagnostic Logging

import asyncio
import json
import logging
import os
import sys
import time
import uuid
from contextlib import asynccontextmanager
from datetime import datetime
from typing import Optional, Any, Dict, Set

# Add parent directory to path to allow absolute imports
sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

# ═══════════════════════════════════════════════════════════════════════
# Load .env.local BEFORE any other imports so real API keys
# (Picovoice, HuggingFace, etc.) are in os.environ before modules
# that read them at import time (porcupine_detector, etc.).
# .env is loaded second with override=False so local keys win.
# ═══════════════════════════════════════════════════════════════════════
from dotenv import load_dotenv
load_dotenv(".env.local", override=True)
load_dotenv()  # .env — placeholders, won't override existing real keys

# Configure structured logging
from backend.core.logging_config import setup_backend_logging
from backend.utils.log_redaction import redact as redact_log

logger = setup_backend_logging(log_level=os.environ.get("IRIS_LOG_LEVEL", "INFO"))

"""
IRIS FastAPI Backend Server (Session-Aware)
Main application entry point with WebSocket endpoint and session management.

This server provides:
- WebSocket-based real-time communication
- Session management with state isolation
- Dual-LLM agent system (lfm2-8b reasoning + lfm2.5-1.2b-instruct execution)
- Voice pipeline with wake word detection
- MCP tool integration
- Structured logging
"""

logger.info("Starting IRIS Backend initialization...")
logger.info("  - Importing FastAPI and middleware...")

# CORS configuration for Next.js and Tauri
# In development: Allow localhost origins
# In production: Restrict to specific origins
ALLOWED_ORIGINS = os.environ.get(
    "ALLOWED_ORIGINS",
    # port 3000/3001 = Next.js dev; 8080 = iris-launcher dev; tauri = packaged app
    # *.ts.net = Tailscale MagicDNS; 100.* = Tailscale direct CGNAT IPs
    "http://localhost:3000,http://localhost:3001,http://localhost:8080,http://127.0.0.1:3000,http://127.0.0.1:8080,tauri://localhost,http://tauri.localhost,https://tauri.localhost,http://*.ts.net,https://*.ts.net,http://100.*",
).split(",")

from fastapi import FastAPI, WebSocket, WebSocketDisconnect, Query, HTTPException
from fastapi.middleware.cors import CORSMiddleware

logger.info("  - Importing session-aware managers...")
# Session-aware managers
from backend.sessions import get_session_manager
from backend.state_manager import get_state_manager
from backend.ws_manager import get_websocket_manager
from backend.git_ops import (
    get_git_status,
    get_git_log,
    commit_all,
    rollback,
    get_pending_writes,
    approve_write,
    reject_write,
    get_worktree_status,
    ensure_worktree,
    remove_worktree,
    commit_worktree,
    merge_worktree,
    reset_worktree,
)
from backend.github_ops import (
    connect_with_pat,
    is_connected,
    disconnect as github_disconnect,
    get_user as github_get_user,
    get_repos,
    generate_ssh_key,
    list_ssh_keys,
    delete_ssh_key,
)
from backend.network_ops import (
    get_tailscale_status,
    get_iris_urls,
    generate_qr_png,
    start_tailscale_service,
)

logger.info("  - Importing models...")
from backend.models import (
    Category,
    IRISState,
    ColorTheme,
    get_sections_for_category,
    SECTION_CONFIGS,
)

logger.info("  - Importing audio components...")
# ... other imports remain the same ...
from backend.audio import get_audio_engine
from backend.audio.pipeline import AudioPipeline
from backend.audio.voice_command import VoiceCommandHandler, VoiceState

logger.info("  - Importing agent components...")
from backend.agent import (
    get_personality_engine,
    get_tts_manager,
    get_conversation_memory,
    get_wake_config,
)

logger.info("  - Importing MCP components...")
from backend.mcp import (
    get_server_manager,
    get_tool_registry,
    ServerConfig,
    BrowserServer,
    AppLauncherServer,
    SystemServer,
    FileManagerServer,
    GUIAutomationServer,
)

logger.info("  - Importing system components...")
from backend.system import (
    get_power_manager,
    get_display_manager,
    get_storage_manager,
    get_network_manager,
)

logger.info("  - Importing customize components...")
from backend.customize import (
    get_startup_manager,
    get_behavior_manager,
    get_notification_manager,
)

logger.info("  - Importing IRIS Gateway...")
from backend.iris_gateway import get_iris_gateway, IRISGateway

logger.info("  - Importing monitor components...")
from backend.monitor import (
    get_analytics_manager,
    get_log_manager,
    get_diagnostics_manager,
    get_update_manager,
)

logger.info("Finished backend.main imports.")


def _after_tts_ready(max_wait_s: float = 300.0) -> None:
    """Block (call it on a worker thread) until the TTS worker has left "loading" /
    "not_started", at most `max_wait_s`. /health waits for TTS, and the TTS worker's import
    reads from the C: hard disk: a boot warm-up that reads the disk in the same window
    starves it (the Phonon-2 warm learned this on 2026-10-11; the browser pool and the
    embedding warm on 2026-11-17 - cold start 226 s). Bounded, so a TTS that never loads
    never blocks a warm-up forever. Never raises."""
    deadline = time.monotonic() + max_wait_s
    while time.monotonic() < deadline:
        try:
            if get_tts_manager().readiness().get("status") not in ("loading", "not_started"):
                return
        except Exception:  # noqa: BLE001 - a probe never blocks a warm-up
            return
        time.sleep(1.0)


# ============================================================================
# Lifespan Management (Startup & Shutdown) - AUDIO ENGINE INITIALIZATION LOGGING
# ============================================================================


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Manage startup and shutdown events."""
    import time as _time

    app.state.ready = False  # set True only after full startup
    app.state._started_at = _time.time()
    logger.info("IRIS Backend starting up...")

    # ==========================================================================
    # TTS STARTS FIRST (2026-10-12). /health waits for the TTS worker, and its
    # imports are the longest single load at boot. Measured: the port check
    # (config + 2,316 stored conversations) and the cleanups ran first and the
    # worker spawned 12 s into startup. The orphan kill must come first - it
    # matches workers by command line and would kill the new one.
    # TTS LOADS WITH THE BACKEND (owner 2026-09-30; replaces REQ-5 lazy load):
    # lazy loading put the cold load inside turns (2026-09-29: 5 min 6 s on the
    # hard disk, a coding step's pytest ~2 s -> ~110 s). /health + /ready report
    # not-ready until it is ready, so no turn starts during it. Memory stays
    # bounded by the worker growth recycle (TTSManager._max_growth_mb).
    # ==========================================================================
    try:
        from .agent.tts import kill_orphan_tts_workers

        await asyncio.to_thread(kill_orphan_tts_workers)
        logger.info("  - [CLEANUP] Orphaned TTS worker processes killed")
    except Exception:
        pass
    try:
        get_tts_manager().prewarm()
        logger.info("  - TTS loading in the background (backend ready when TTS is ready)")
    except Exception as _tts_boot_exc:  # noqa: BLE001 — a load failure is reported by /health
        logger.error(f"  - TTS boot load could not start: {_tts_boot_exc}")

    # ── Port availability check at startup ────────────────────────────
    try:
        from backend.iris_config import load_config as _pc_load
        from backend.utils.port_checker import resolve_ports as _pc_resolve

        _cfg = _pc_load()
        # docs/specs/vision-single-server: no vision port — tier 3 borrows the
        # shared multimodal server; there is no IRIS-owned vision listener.
        _ports = _pc_resolve("0.0.0.0", {
            "backend": _cfg.ports.backend_port,
            "brain": _cfg.ports.brain_port,
        })
        for _name, _actual in _ports.items():
            _expected = {
                "backend": _cfg.ports.backend_port,
                "brain": _cfg.ports.brain_port,
            }
            if _actual != _expected[_name]:
                logger.warning(
                    f"[Ports] {_name} was configured for port {_expected[_name]} "
                    f"but it is in use — using port {_actual} instead"
                )
        logger.info(
            f"[Ports] Backend → 0.0.0.0:{_ports['backend']} | "
            f"Brain → 0.0.0.0:{_ports['brain']}"
        )
    except Exception as _pc_exc:
        logger.warning(f"[Ports] Port availability check unavailable: {_pc_exc}")

    try:
        # Prune stale UUID session directories older than 7 days.
        # Keeps session_iris* dirs — removes only auto-generated UUID dirs.
        # On a thread, NOT awaited: it ran inline on the event loop and took
        # 5.7 s on a cold boot (directory walk + rmtree on the hard disk),
        # holding back everything after it - the TTS worker spawn included,
        # and the worker's start is what gates /health. Nothing reads these
        # directories at boot.
        def _prune_stale_session_dirs() -> None:
            try:
                import shutil as _shutil
                import time as _cleanup_time
                from pathlib import Path as _Path

                _sessions_root = _Path(__file__).parent / "sessions"
                if _sessions_root.is_dir():
                    _cutoff = _cleanup_time.time() - 7 * 86400
                    _removed = 0
                    for _entry in _sessions_root.iterdir():
                        if _entry.name.startswith("_") or _entry.name.startswith(
                            "session_iris"
                        ):
                            continue
                        if _entry.is_dir() and _entry.stat().st_mtime < _cutoff:
                            _shutil.rmtree(_entry, ignore_errors=True)
                            _removed += 1
                    if _removed:
                        logger.info(f"  - [CLEANUP] Removed {_removed} stale session dirs")
            except Exception as _ce:
                logger.warning(
                    f"  - [CLEANUP] Session dir cleanup failed (non-fatal): {_ce}"
                )

        import threading as _cleanup_threading

        _cleanup_threading.Thread(
            target=_prune_stale_session_dirs, daemon=True, name="iris-session-prune",
        ).start()

        # Kill any orphaned llama-server from previous crashes
        try:
            from .agent.local_model_manager import kill_orphan_servers

            # Subprocess (tasklist/taskkill) — off the event loop.
            await asyncio.to_thread(kill_orphan_servers)
            logger.info("  - [CLEANUP] Orphaned llama-server processes killed")
        except Exception:
            pass

        # Session-331: orphaned Pocket-TTS workers (a ~2 GB-commit python
        # subprocess a crashed backend leaves behind) are killed at the TOP of
        # the lifespan, right before the new worker spawns (see there).

        logger.info("  - Starting session manager...")
        session_manager = get_session_manager()
        await session_manager.start()

        logger.info("  - Initializing state manager...")
        state_manager = get_state_manager()

        # ==========================================================================
        # AUDIO ENGINE INITIALIZATION WITH COMPREHENSIVE DIAGNOSTIC LOGGING
        # ==========================================================================
        logger.info("  - Initializing audio engine...")
        start_time = datetime.now()

        # Step 1: Get AudioEngine instance via factory function
        try:
            audio_engine = get_audio_engine()
            logger.info(f"    [+] [AUDIO ENGINE] Instance created successfully")
        except Exception as e:
            logger.error(f"    [x] [AUDIO ENGINE] Failed to create instance: {e}")
            raise

        # Step 2: Log initialization progress with timestamps
        elapsed = (datetime.now() - start_time).total_seconds()
        logger.info(f"  - [AUDIO ENGINE] Instance created in {elapsed:.3f}s")

        # ==========================================================================
        # VOICE COMMAND HANDLER INITIALIZATION WITH DIAGNOSTIC LOGGING
        # ==========================================================================
        logger.info("  - Initializing voice command handler...")
        start_time = datetime.now()
        try:
            from backend.audio.voice_command import VoiceCommandHandler, VoiceState

            voice_handler = VoiceCommandHandler(audio_engine)
            app.state.voice_handler = voice_handler
            logger.info(f"    [+] [VOICE HANDLER] Created successfully")
        except Exception as e:
            logger.error(f"    [x] [VOICE HANDLER] Failed to create: {e}")
            raise

        # REQ-1 AC1.2 said: NO Parakeet model load at boot (it added ~4.2 GB to the
        # idle footprint), so the recognizer built lazily at the first wake word
        # and idle-released after 20 min.
        # History: 2026-09-03..10-04 a background faster-whisper warm-up covered
        # the first utterance (cold `import ctranslate2` ~126 s on this HDD hit
        # the 60 s watchdog); it waited for 90 s + 20 s idle (eval c01 lost
        # 220 s to it once) and pre-read its files in a low-priority child.
        # 2026-10-05 (owner): Whisper is the FALLBACK only - no warm-up.
        # 2026-10-07 (owner): the STT engine warms WITH the backend, like TTS. The
        # 25 s wait could not cover a ~56 s cold build on this disk, so the
        # fallback fired while the engine was 0.14 s from ready. That 90 s + idle
        # file pre-read is deleted: building the recognizer reads the files too,
        # and doing it at boot is what keeps the STT engine off the reply path.
        # WHAT THIS UNDOES: REQ-1 AC1.2's ~4.2 GB idle footprint. It is now the
        # owner's to accept (TTS already holds 1-2 GB resident by the same
        # decision); the engine idles out after 20 min and respawns.
        # PHONON-2 WARMS AT BOOT (Wave 1, docs/specs/phonon2-d1-model-swap): the
        # fermion server (STT engine, CPU) is spawned in a SUBPROCESS during
        # startup, so the first utterance streams instead of falling back to
        # whisper. Same rationale as the retired Parakeet boot warm it replaces
        # (owner 2026-10-07): a cold engine that resolves AFTER the first
        # utterance's bounded wait forces a CPU-whisper turn (measured live
        # 2026-10-07: 16.7 s recognition, rtf 3.39x, false watchdog breach).
        #
        # The server runs as its own process on a daemon thread: it never
        # blocks the event loop, and `/health` is NOT gated on it (TTS
        # readiness still is). Whisper stays the FINAL-segment fallback only
        # and is not warmed. The server idles out after 20 min
        # (IRIS_PHONON2_IDLE_EXIT_S) and respawns on the next utterance.
        def _phonon2_boot_warm():
            # AFTER the TTS worker (2026-10-11): both are big Python imports
            # from the hard disk, and /health waits for TTS. Spawned together
            # they starved each other - TTS imports took 169 s and Phonon-2
            # missed its own 300 s health deadline at every measured boot. The
            # STT engine still warms WITH the backend (owner 2026-10-07), just
            # off the path to /health. Bounded: after 300 s it spawns anyway.
            try:
                import time as _time

                _deadline = _time.monotonic() + 300.0
                while _time.monotonic() < _deadline:
                    if get_tts_manager().readiness().get("status") not in ("loading", "not_started"):
                        break
                    _time.sleep(2.0)
                # The same rule the retired Whisper warm-up learned the hard
                # way (2026-10-01: a 351 s turn - the warm-up's HDD import held
                # the turn's first pytest for 220 s): no disk work while a turn
                # runs. Bounded: after the deadline it spawns anyway - a boot
                # warm must not be starved forever by a long session.
                _idle_deadline = _time.monotonic() + 300.0
                while _time.monotonic() < _idle_deadline:
                    try:
                        from backend.core.idle_tracker import get_idle_tracker

                        if get_idle_tracker().is_idle():
                            break
                    except Exception:  # noqa: BLE001 - a probe never blocks the warm
                        break
                    _time.sleep(2.0)
            except Exception:  # noqa: BLE001 - a probe never blocks the warm
                pass
            try:
                voice_handler._phonon2_warm_up()
            except Exception as _w_exc:
                logger.warning(f"    [x] [PHONON2] Boot warm failed (non-fatal): {_w_exc}")
            # Whisper tiny is no longer only the final fallback: it judges every
            # wake clip before the pipeline opens (voice_command._judge_wake_clip).
            # Live 2026-10-25 22:14 the first real "Hey Iris" waited on its cold
            # import + load (~35 s) and was rejected at 20 s. Same idle-gated
            # slot as Phonon-2 (no disk work while a turn runs); ~75 MB int8.
            try:
                voice_handler.warm_up()
            except Exception as _w_exc:
                logger.warning(f"    [x] [WHISPER] Boot warm failed (non-fatal): {_w_exc}")

        import threading as _threading
        _threading.Thread(
            target=_phonon2_boot_warm, daemon=True, name="iris-phonon2-boot-warm"
        ).start()
        logger.info(
            "    [+] [PHONON2] STT server spawn started at boot (subprocess, "
            "non-blocking); faster-whisper remains the final fallback only"
        )

        # WAVE 2 (docs/specs/phonon2-d1-model-swap T2.5): the TOOL model server —
        # a second llama-server (port 8091) hosting the local LFM2.5-2.6B for
        # the tool_execution role, while reasoning stays on hosted Mercury
        # and d1 holds the shared :8082 server (vision + Oracle). Warmed at
        # boot so the first tool call of a session does not pay the graph
        # compile. Best-effort: a fault leaves tool_execution on the
        # incumbent provider (the role binding is config, the server is not).
        # The d1 Oracle server (backend/agent/d1_server.py, owner 2026-12-07: "d1 should
        # always be available"): its own CPU llama-server, started at boot whatever chat
        # model is loaded. Best-effort: a fault leaves the Oracle unavailable (consumers
        # fail closed), logged - never a blocked boot.
        def _d1_server_boot():
            try:
                from backend.agent import d1_server as _d1s

                if not _d1s.enabled():
                    logger.info("    [-] [D1] own server off (IRIS_D1_SIDECAR=0): the Oracle uses "
                                "the shared chat-model server")
                    return
                if _d1s.ensure_running():
                    logger.info(f"    [+] [D1] Oracle server up on :{_d1s.D1_PORT} (cpu)")
                else:
                    logger.warning("    [x] [D1] Oracle server unavailable - consumers fail closed")
            except Exception as _d_exc:
                logger.warning(f"    [x] [D1] boot start failed (non-fatal): {_d_exc}")

        _threading.Thread(target=_d1_server_boot, daemon=True, name="iris-d1-server-boot").start()

        def _tool_server_boot_warm():
            try:
                from backend.agent import tool_model_server as _tms

                # Only when a role is bound to it (2026-10-11): with every role
                # on hosted models the server is dormant, and warming it loaded
                # a GGUF + scanned the model dirs on the hard disk during boot.
                if not _tms.role_bound():
                    logger.info(
                        "    [-] [TOOLSERVER] dormant - no role is bound to the "
                        "local tool server; not started at boot"
                    )
                    return
                if _tms.ensure_running():
                    logger.info(
                        f"    [+] [TOOLSERVER] LFM2.5-2.6B warm on :{_tms.TOOL_MODEL_PORT} "
                        f"(tool_execution role)"
                    )
                else:
                    logger.warning(
                        "    [x] [TOOLSERVER] unavailable — tool_execution "
                        "stays on the incumbent provider"
                    )
            except Exception as _t_exc:
                logger.warning(f"    [x] [TOOLSERVER] boot warm failed (non-fatal): {_t_exc}")

        _threading.Thread(
            target=_tool_server_boot_warm, daemon=True, name="iris-toolserver-boot-warm"
        ).start()

        # ==========================================================================
        # IRIS GATEWAY INITIALIZATION WITH DIAGNOSTIC LOGGING
        # ==========================================================================
        logger.info("  - Initializing IRIS Gateway...")
        start_time = datetime.now()
        try:
            from backend.iris_gateway import get_iris_gateway, IRISGateway

            iris_gateway = get_iris_gateway()
            app.state.iris_gateway = iris_gateway
            logger.info(f"    [+] [IRIS GATEWAY] Instance created successfully")
        except Exception as e:
            logger.error(f"    [x] [IRIS GATEWAY] Failed to create: {e}")
            raise

        # Step 6: Capture the running event loop for background task dispatch
        try:
            iris_gateway.set_main_loop(asyncio.get_running_loop())
            logger.info("    [+] [IRIS GATEWAY] Event loop captured")
        except Exception as e:
            logger.error(f"    [x] [IRIS GATEWAY] Failed to capture event loop: {e}")
            raise

        # Step 7: Wire VoiceCommandHandler → iris_gateway for 4-pillar voice processing
        try:
            iris_gateway.set_voice_handler(voice_handler)
            logger.info("    [+] [IRIS GATEWAY] Voice handler wired")
        except Exception as e:
            logger.error(f"    [x] [IRIS GATEWAY] Failed to wire voice handler: {e}")
            raise

        # v2 (Phase 7): wire the active session_id for the ConversationKernel.
        # The kernel reads this via session_id_getter() in iris_gateway.
        # Default to "session_iris" if no other ID is set (matches the
        # legacy hardcoded behavior in ws_manager.py).
        try:
            iris_gateway._caducean_session_id = "session_iris"
        except Exception as exc:  # noqa: BLE001
            logger.warning(f"[main] could not set default session_id: {exc}")

        # ── Reset stale local-model status on boot ────────────────────────────
        # The in-process Llama dies with the backend, so `local_model_status`
        # can never be "loaded" at startup — that value is stale from the
        # previous process. Reset it to "unloaded" so the config is truthful
        # and the frontend never shows a phantom "loading model" / "loaded"
        # state for a model that is not resident. The model loads ONLY when
        # the user clicks Load (pin_8e40f54a98dc: dropdown is load-only).
        try:
            from backend.iris_config import load_config as _boot_load
            from backend.iris_config import save_config as _boot_save

            _boot_cfg = _boot_load()
            if _boot_cfg.inference.local_model_status != "unloaded":
                _boot_cfg.inference.local_model_status = "unloaded"
                _boot_save(_boot_cfg)
                logger.info(
                    "[Boot] Reset stale local_model_status='loaded' -> 'unloaded' "
                    "(in-process model does not survive a backend restart)"
                )
        except Exception as _boot_exc:
            logger.warning(f"[Boot] local_model_status reset skipped: {_boot_exc}")

        # ==========================================================================
        # WAKE WORD CALLBACK REGISTRATION WITH DIAGNOSTIC LOGGING
        # ==========================================================================
        logger.info("  - Registering wake word callback...")
        try:
            _main_loop = asyncio.get_running_loop()
            global _main_event_loop
            _main_event_loop = _main_loop
            audio_engine.set_main_loop(_main_loop)  # needed for device hot-plug broadcasts
            try:  # workspace hub: board:* events to every client (T2.5, CT-1)
                from backend.api.board import install_board_events

                install_board_events(_main_loop)
                from backend.workspace.board_feed import install_board_feed

                install_board_feed()      # agent work -> its project's board (T3.2/T3.3)
            except Exception as _board_exc:  # noqa: BLE001 - the hub degrades to REST only
                logger.error(f"[Boot] board events not installed: {_board_exc}")
            audio_engine.set_wake_word_callback(lambda word: _on_wake_word_sync(word))
            logger.info("    [+] [WAKE WORD] Callback registered")
        except Exception as e:
            logger.error(f"    [x] [WAKE WORD] Failed to register callback: {e}")
            raise


        # MOVED EARLY (2026-10-11): d1's boot load used to be scheduled at the END
        # of startup, behind the synchronous wake-word init - measured: d1 began
        # loading at 56 s warm and 400 s under disk contention. It depends only on
        # the config and the local model manager, so it starts here, right after
        # the TTS spawn, and loads in parallel with the rest of startup.
        # ── d1 boot load (owner 2026-10-08, Wave 3) ─────────────────────────
        # d1 goes on the GPU at STARTUP, like the old Parakeet boot warm:
        # vision AND the Oracle find it resident instead of racing a manual
        # Models-card load. The pinned vision model IS the d1 build (the
        # only model this boot will auto-load — an arbitrary future pin is
        # refused with a log, never silently loaded). The load is async on
        # the main loop; the engine warm below retries until it lands
        # (decision_backend_d1.retry_load).
        async def _boot_load_d1():
            from pathlib import Path as _P

            def _read_vision_pin() -> str:
                # The pin lives at field_values.vision.vision_model — a nested
                # dict in the JSON and possibly an object on the loaded config;
                # tolerate both, then fall back to the file.
                try:
                    from backend.iris_config import load_config as _load_cfg

                    _fv = getattr(_load_cfg(), "field_values", None)
                    _vis = (
                        _fv.get("vision") if isinstance(_fv, dict)
                        else getattr(_fv, "vision", None)
                    )
                    _pin = (
                        _vis.get("vision_model") if isinstance(_vis, dict)
                        else getattr(_vis, "vision_model", "")
                    )
                    if _pin:
                        return str(_pin)
                except Exception:
                    pass
                try:
                    import json as _json

                    _cfgp = _P(__file__).resolve().parents[1] / "data" / "iris_config.json"
                    return str(
                        _json.loads(_cfgp.read_text(encoding="utf-8"))
                        .get("field_values", {})
                        .get("vision", {})
                        .get("vision_model", "") or ""
                    )
                except Exception:
                    return ""

            try:
                from backend.agent.decision_backend_d1 import is_d1_build

                _pin = _read_vision_pin()
                if not _pin or not is_d1_build(_pin):
                    logger.warning(
                        f"    [x] [D1BOOT] pinned vision model is not the d1 "
                        f"build ({_P(_pin).name or 'no pin'}) — skipping the "
                        f"boot load; load d1 from the Models card"
                    )
                    return
                # SSD TWIN (owner 2026-10-08, "68s is long"): the C: copy is a
                # PHYSICAL file on the 7200rpm HDD (~80 MB/s measured,
                # SESSION-2026-08-27), not the symlink the handoff pin claimed
                # (fsutil: not a reparse point). The same bytes sit on the D:
                # SSD (~1675 MB/s) under a DIFFERENT directory layout — find
                # them by filename, not by mirroring the C: path. Loading from
                # there cuts the 2.52 GB read from ~32 s to ~2 s. The
                # registry/scan keep serving the C: path; only the BOOT load
                # prefers the faster twin.
                _load_path = _pin
                try:
                    _hits = list(
                        (_P("D:/lmstudio/models")).rglob(_P(_pin).name)
                    )
                    if _hits:
                        _load_path = str(_hits[0])
                        logger.info(
                            f"    [+] [D1BOOT] loading from the D: SSD twin "
                            f"({_hits[0]}) instead of the C: HDD copy"
                        )
                except Exception:
                    pass
                from backend.agent.local_model_manager import get_local_model_manager

                _mgr = get_local_model_manager()
                _st = _mgr.get_status()
                if _st.get("loaded") and is_d1_build(
                    str(_st.get("model_path", ""))
                ):
                    logger.info(
                        f"    [+] [D1BOOT] d1 already resident on "
                        f"{_st.get('endpoint', '8082')} — nothing to do"
                    )
                    await _warm_vision_verdict()
                    return
                logger.info(
                    "    [+] [D1BOOT] loading d1 (+mmproj) on the shared "
                    "server at boot (vision + Oracle resident, like the old "
                    "Parakeet boot warm)",
                )
                # ctx from the REGISTRY entry (8192): the deriver's default
                # picked d1's NATIVE 32768, and the 32k KV build was a large
                # slice of the 68 s. 8192 is the owner's VRAM budget entry.
                _nctx = 8192
                try:
                    import json as _json

                    _reg = _json.loads(
                        (_P(__file__).resolve().parents[1]
                         / "models" / "gguf" / ".iris_model_settings.json"
                         ).read_text(encoding="utf-8")
                    )
                    _nctx = int(
                        _reg.get(_P(_pin).name, {}).get("last_ctx", 8192) or 8192
                    )
                except Exception:
                    pass
                # The projector lives BESIDE the model. Pass it explicitly so
                # the boot load reads it from the same (fast) drive as the
                # model instead of the registry's C: HDD copy — the scanner
                # matches projectors by stem across directories, and its pick
                # is not guaranteed to be the twin we just chose.
                _mmproj = None
                try:
                    _sibs = sorted(_P(_load_path).parent.glob("mmproj*.gguf"))
                    _mmproj = str(_sibs[0]) if _sibs else None
                except Exception:
                    _mmproj = None
                _ok = await _mgr.load_model(
                    _load_path, with_projector=True,
                    custom_params={"n_ctx": _nctx},
                    projector_path=_mmproj,
                )
                if _ok:
                    logger.info("    [+] [D1BOOT] d1 resident — vision + Oracle warm")
                    await _warm_vision_verdict()
                else:
                    logger.warning(
                        "    [x] [D1BOOT] d1 boot load failed — vision and "
                        "the Oracle stay borrow-only until a Models-card load"
                    )
            except Exception as _d1_exc:
                logger.warning(
                    f"    [x] [D1BOOT] boot load failed (non-fatal): {_d1_exc}"
                )

        async def _warm_vision_verdict():
            # Prove the shared server multimodal NOW (one 1x1-PNG round trip,
            # which also warms its image encoder) so no turn pays it: inside a
            # turn the probe held the one d1 slot 13.6 s while the node's
            # Oracle tool decision waited (live g04 2026-10-13). Never raises.
            try:
                from backend.tools import vision_provider as _vp

                _t0 = time.monotonic()
                _url = await asyncio.to_thread(_vp._discover_reusable_vision_server, "")
                logger.info(
                    f"    [+] [D1BOOT] vision verdict {'proved' if _url else 'none'} "
                    f"in {time.monotonic() - _t0:.1f}s"
                )
            except Exception as _vv_exc:  # noqa: BLE001 - a warm-up is a bonus
                logger.info(f"    [D1BOOT] vision verdict warm-up skipped: {_vv_exc}")

        asyncio.create_task(_boot_load_d1())

        # ==========================================================================
        # WAKE WORD MODEL DISCOVERY AND CONFIGURATION WITH DIAGNOSTIC LOGGING
        # ==========================================================================
        logger.info("  - Discovering wake word model...")
        try:
            from backend.agent.wake_config import get_wake_config as _get_wake_cfg

            _wake_cfg = _get_wake_cfg()
            if not _wake_cfg.get_custom_model_path():
                from backend.voice.wake_word_discovery import WakeWordDiscovery

                _model = WakeWordDiscovery().resolve_onnx_model()
                if _model:
                    _wake_cfg.config["custom_model_path"] = _model.path
                    _wake_cfg.config["wake_phrase"] = _model.display_name
                    logger.info(
                        f"    [+] [WAKE WORD] Auto-configured: '{_model.display_name}' -> {_model.path}"
                    )
                else:
                    logger.warning("    [~] [WAKE WORD] No ONNX wake model found")
            else:
                logger.debug(
                    f"    - [WAKE WORD] Using custom config: {_wake_cfg.get_custom_model_path()}"
                )
        except Exception as e:
            logger.warning(f"    [~] [WAKE WORD] Discovery failed (non-fatal): {e}")

        # ==========================================================================
        # WAKE WORD DETECTOR INITIALIZATION WITH DIAGNOSTIC LOGGING
        # Wake word failure is NON-FATAL — app still works, just no wake word.
        # A bad model, missing dependency, or audio driver issue must never crash
        # the entire backend. The agent kernel, chat, and TTS all work without it.
        # ==========================================================================
        # OFF THE STARTUP PATH (2026-10-11): the detector init is synchronous
        # (ONNX + the Silero VAD gate) and ran ON the event loop, so the rest of
        # startup - and uvicorn's first /health answer - waited for it.
        # Measured: 41 s warm (7.6 -> 48.9 s) and 381 s under disk contention
        # (13.1 -> 394.0 s), with d1's boot load queued behind it. Wake word is
        # NON-FATAL by contract (the app works without it), so it runs on its
        # own thread and reports when it is done.
        def _init_wake_and_audio() -> None:
            _t0 = datetime.now()
            # IRIS_AUDIO_INPUT=0 disables the microphone path for measurement
            # runs (2026-10-23). Measured: the owner's speech during an eval
            # was processed as wake-word input (~50 frames/s), and a TTS
            # worker recycle added a multi-minute model load on top - the
            # combined disk/CPU load stalled the event loop until /health
            # timed out and the pass aborted ("backend stopped answering").
            # The Oracle's review decisions do not depend on the mic, so the
            # measurement runs with the input path OFF. Default ("1") keeps
            # the normal voice behaviour for the app.
            if os.environ.get("IRIS_AUDIO_INPUT", "1").strip() == "0":
                logger.info(
                    "    [~] [WAKE] Microphone input disabled "
                    "(IRIS_AUDIO_INPUT=0) - wake word and voice capture OFF"
                )
                return
            try:
                if audio_engine.initialize_detector():  # reads phrase + sensitivity from WakeConfig
                    logger.info("    [+] [WAKE] Initialized with wake word config")
                else:
                    logger.error(
                        "    [x] [WAKE] Initialization FAILED — "
                        "wake word detection disabled. Check the ONNX model path."
                    )
            except Exception as e:
                logger.warning(
                    f"    [~] [WAKE] Wake word init failed (non-fatal — voice activation disabled): {e}"
                )
                # Do NOT raise — the app is fully usable without wake word detection.

            # Register live-update callback for dynamic wake word changes
            try:
                from backend.agent.wake_config import get_wake_config

                get_wake_config().register_change_callback(
                    audio_engine.reinitialize_detector
                )
                logger.info("    [+] [WAKE] Live wake-word updates registered")
            except Exception as e:
                logger.warning(
                    f"    [~] [WAKE] Wake-word update callback failed (non-fatal): {e}"
                )

            # Start the AudioEngine so wake frame detection runs
            try:
                start_time = datetime.now()
                if not audio_engine.start():
                    elapsed = (datetime.now() - start_time).total_seconds()
                    logger.warning(
                        f"    [x] [AUDIO ENGINE] Failed to start in {elapsed:.3f}s (mic may be unavailable)"
                    )
                else:
                    elapsed = (datetime.now() - start_time).total_seconds()
                    logger.info(
                        f"    [+] [AUDIO ENGINE] Started successfully in {elapsed:.3f}s — wake word detection active"
                    )
                logger.info(
                    f"  - [AUDIO SUBSYSTEM] Initialization complete in "
                    f"{(datetime.now() - _t0).total_seconds():.3f}s (background)"
                )
                logger.info(
                    f"  - [AUDIO DIAG] Wake word: {'READY' if audio_engine._wake_detector_initialized else 'DISABLED'} | "
                    f"Pipeline: {'RUNNING' if audio_engine._is_running else 'STOPPED'} | "
                    f"Voice handler: {'WIRED' if voice_handler.is_recording is False else 'RECORDING'} | "
                    f"Phonon-2: {'READY' if voice_handler._phonon2 is not None else 'SPAWNS AT BOOT'} | "
                    f"Whisper: {'READY' if voice_handler._whisper is not None else 'FALLBACK (not loaded)'}"
                )
            except Exception as e:  # noqa: BLE001 - audio never blocks or crashes startup
                logger.warning(f"    [~] [AUDIO ENGINE] start failed (non-fatal): {e}")

        logger.info("  - Initializing wake word detector (Violawake) in the background...")
        _threading.Thread(
            target=_init_wake_and_audio, daemon=True, name="iris-wake-audio-init"
        ).start()

        # ==========================================================================
        # AGENT KERNEL INITIALIZATION WITH DIAGNOSTIC LOGGING
        # ==========================================================================
        logger.info("  - Initializing agent kernel...")
        try:
            from backend.agent import get_agent_kernel
            from backend.agent.tool_bridge import initialize_agent_tools

            agent_kernel = get_agent_kernel()

            # Initialize tool bridge (async — calls bridge.initialize() which wires
            # all MCP servers: vision, file_manager, browser, etc.).
            # get_agent_tool_bridge() alone only creates the instance but never calls
            # initialize(), leaving _mcp_servers empty and all tool calls failing.
            tool_bridge = await initialize_agent_tools()
            agent_kernel._tool_bridge = tool_bridge

            # Capture main loop so background threads can dispatch WS broadcasts.
            agent_kernel.set_main_loop(asyncio.get_running_loop())

            app.state.agent_kernel = agent_kernel

            logger.info("    [+] [AGENT KERNEL] Initialized successfully")
            logger.info("    [+] [TOOL BRIDGE] MCP servers initialized")
            logger.info(
                "  - LAZY LOADING ACTIVE: Models will NOT be loaded automatically"
            )
            logger.info(
                "  - Models will load only when user selects Local Model inference mode"
            )
        except Exception as e:
            logger.warning(f"  - Warning: Failed to initialize agent kernel: {e}")
            logger.info("  - Agent functionality will be unavailable.")

        # ==========================================================================
        # MEMORY SYSTEM INITIALIZATION WITH DIAGNOSTIC LOGGING
        # ==========================================================================
        logger.info("  - Initializing memory system...")
        try:
            from backend.memory import initialise_memory

            # Use agent kernel's model router as adapter if available
            adapter = None
            if hasattr(app.state, "agent_kernel") and app.state.agent_kernel:
                adapter = app.state.agent_kernel._model_router

            if adapter:
                memory = await initialise_memory(adapter=adapter)
                app.state.memory = memory

                # Wire memory to agent kernel
                if hasattr(app.state, "agent_kernel") and app.state.agent_kernel:
                    app.state.agent_kernel.set_memory_interface(memory)

                logger.info("    [+] [MEMORY SYSTEM] Initialized successfully")
            else:
                logger.warning(
                    "  - Memory system: no model adapter available, skipping."
                )
                app.state.memory = None
        except Exception as e:
            logger.warning(
                f"  - Warning: Memory system init failed (non-critical): {e}"
            )
            app.state.memory = None

        # Apply persisted launch mode (set by iris-launcher before first run)
        try:
            cfg = _load_iris_config()
            persisted_mode = cfg.get("mode", "personal")
            if hasattr(app.state, "agent_kernel") and app.state.agent_kernel:
                app.state.agent_kernel.set_launcher_mode(persisted_mode)
                logger.info(
                    f"    [Mode] Launch mode loaded from config: {persisted_mode}"
                )
        except Exception as exc:
            logger.warning(f"  - Could not apply persisted launch mode: {exc}")

        # Apply persisted model configuration from iris_config.json
        try:
            _mc = _load_iris_config()
            # Config lives under the "inference" block (cerebras/qwen by
            # default). The legacy top-level keys (active_provider, etc.) no
            # longer exist in iris_config.json, so reading them returned ""
            # and silently skipped model restoration — leaving the kernel
            # "uninitialized" and breaking DER tool calls.
            _inf = (_mc.get("inference") or {}) if isinstance(_mc, dict) else {}
            _provider = _inf.get("provider", "")
            _reasoning = _inf.get("reasoning_model", "")
            _tool_exec = _inf.get("tool_execution_model", "")
            _api_key = _inf.get("api_key", "")
            _api_base_url = _inf.get("api_base_url", "")
            _thinking_style = _inf.get("thinking_style", "")
            _response_length = _inf.get("response_length", "")
            _tool_mode = _inf.get("tool_mode", "")
            # Authority stamps (docs/specs/model-selection-authority T3/REQ-3):
            # the flat provider record and the role_bindings record share one
            # clock (T1/T2). Newer record wins at boot, either direction.
            def _epoch(v: object) -> float:
                try:
                    return float(v or 0.0)  # type: ignore[arg-type]
                except (TypeError, ValueError):
                    return 0.0

            _flat_stamp = _epoch(_inf.get("provider_selected_at", 0.0))
            try:
                _bind_stamps = [
                    _epoch(b.get("selected_at", 0.0))
                    for b in (_inf.get("role_bindings") or [])
                    if isinstance(b, dict)
                ]
            except Exception:
                _bind_stamps = []
            _bindings_stamp = max(_bind_stamps) if _bind_stamps else 0.0
            if _provider and _reasoning and hasattr(app.state, "agent_kernel"):

                def _configure_kernel(kernel):
                    # CRITICAL: pass api_base_url and api_key here so the
                    # InferenceRouter's ProviderInstance gets the CORRECT
                    # endpoint and key. Without these, set_model_selection
                    # creates a provider with api_base_url="" which falls
                    # back to self._api_base_url (default = OpenAI).
                    # The old `if _provider == "api"` branch was dead code
                    # because _provider is "cerebras" (or another named
                    # provider), never the literal "api".
                    #
                    # preserve_bindings: this call reads the LEGACY FLAT config
                    # fields (inference.provider / reasoning_model), which are a
                    # denormalised copy of the role bindings. InferenceRouter.
                    # _apply_config has already seeded the roles from
                    # inference.role_bindings — the authoritative record — by the
                    # time we get here. Rebinding from the flat copy overwrote
                    # that seed and lost the user's choice across a restart:
                    # observed 2026-08-16, role_bindings said cohere, the flat
                    # provider said cerebras, and the process came up on
                    # cerebras. Worse, the wrong binding was then persisted back
                    # over inference.provider, so the staleness reinforced itself
                    # on every subsequent boot.
                    #
                    # So: register the provider, credentials and endpoint (which
                    # is what this call is really for) and bind ONLY the roles
                    # that nothing has claimed — a genuinely fresh config with no
                    # role_bindings still gets working roles below.
                    #
                    # Authority (T3): when BOTH records carry stamps, the newer
                    # wins either direction. Flat-newer (explicit switch
                    # persisted flat + bindings, then bindings went stale)
                    # forces a rebind from flat even though the table is
                    # already seeded — this is the 09-03 inversion of the
                    # 08-16 case the old heuristic guessed wrong. Both-zero
                    # (pre-migration) keeps the legacy preserve-if-bound
                    # heuristic + warning below.
                    _r = getattr(kernel, "_router", None)
                    _already_bound = False
                    if _r is not None:
                        try:
                            _already_bound = _r.roles.is_bound("reasoning")
                        except Exception:
                            _already_bound = False
                    _flat_newer = bool(
                        _flat_stamp > 0.0 and _flat_stamp > _bindings_stamp
                    )
                    _preserve = _already_bound and not _flat_newer
                    kernel.set_model_selection(
                        reasoning_model=_reasoning,
                        tool_execution_model=_tool_exec or _reasoning,
                        model_provider=_provider,
                        api_base_url=_api_base_url or "",
                        api_key=_api_key or "",
                        preserve_bindings=_preserve,
                    )
                    if _flat_newer:
                        # One message per call: this StructuredLogger takes no
                        # %-args - a %-style call raised TypeError and aborted the
                        # whole restore block (session_iris kernel left unconfigured,
                        # API windows never prefetched; found 2026-10-02).
                        logger.info(
                            f"[Authority] source=restore winner=flat provider={_provider!r} "
                            f"prev=bindings reason=flat-newer "
                            f"(flat={_flat_stamp:.3f} bindings={_bindings_stamp:.3f})"
                        )
                    elif _already_bound:
                        if _flat_stamp == 0.0 and _bindings_stamp == 0.0:
                            logger.warning(
                                "[Authority] source=restore winner=bindings "
                                "reason=legacy-heuristic-no-stamps "
                                "(pre-migration config; flat treated as stale copy)"
                            )
                        else:
                            logger.info(
                                f"[Authority] source=restore winner=bindings "
                                f"reason=bindings-newer-or-equal "
                                f"(flat={_flat_stamp:.3f} bindings={_bindings_stamp:.3f})"
                            )
                    if _already_bound and not _flat_newer:
                        logger.info(
                            f"    [Model] Roles already seeded from "
                            f"inference.role_bindings — registered provider "
                            f"{_provider!r} without rebinding (legacy flat fields are a "
                            f"stale copy, not the authority)"
                        )

                try:
                    # Configure the default kernel (used during startup)
                    _configure_kernel(app.state.agent_kernel)

                    # ALSO configure the session_iris kernel (used by WebSocket clients)
                    # The ws_manager maps client_id "iris" to session_id "session_iris"
                    # which has its own separate kernel instance.
                    from backend.agent.agent_kernel import get_agent_kernel as _get_ak

                    _iris_kernel = _get_ak("session_iris")
                    if _iris_kernel is not app.state.agent_kernel:
                        _configure_kernel(_iris_kernel)
                        logger.info(f"    [Model] Also configured session_iris kernel")

                    # The global `_model_config_snapshot` stash that used to sit
                    # here is gone (2026-08-16). Lazily-created kernels no longer
                    # hydrate from a stored copy of this config — they read the
                    # process-wide role-binding table, which the
                    # `_configure_kernel` calls above have just seeded. Config
                    # seeds the router once, at startup; from then on the router
                    # is the authority and this block would only have been a
                    # second, diverging copy of it.

                    logger.info(
                        f"    [Model] Restored provider={_provider} "
                        f"reasoning={_reasoning} tool={_tool_exec}"
                    )
                    # The bound API models' real windows, read from their
                    # providers on a daemon thread (unknown = 8192 budget).
                    try:
                        from backend.agent.inference.provider_catalog import prefetch_api_windows

                        _wr = app.state.agent_kernel._router
                        # every registered provider, not only the two bound ones: the model
                        # switcher states each model's window before it is picked (2026-11-23)
                        prefetch_api_windows(_wr.registry.list())
                    except Exception as _pw:
                        logger.warning(f"  - API window prefetch skipped: {_pw}")
                except Exception as _me:
                    logger.warning(
                        f"  - Could not restore model config to kernel: {_me}"
                    )
        except Exception as e:
            logger.warning(f"  - Could not load persisted model config: {e}")

        # ==========================================================================
        # MEMORY SEEDING [5.3] — transfer bootstrap landmarks to runtime Mycelium
        # ==========================================================================
        # SESSION 366 (owner): the BUILD memory must stay OUT of backend startup
        # until a deliberate full migration. This step pulls landmarks out of
        # bootstrap/coordinates.db (the MCM build DB) at every boot. Set
        # IRIS_BOOTSTRAP_TRANSFER=1 when the migration is actually being done.
        import os as _os
        if _os.environ.get("IRIS_BOOTSTRAP_TRANSFER", "0") == "1":
            try:
                from backend.memory.bootstrap_seed import seed_mycelium_from_bootstrap

                n = seed_mycelium_from_bootstrap()
                if n > 0:
                    logger.info(
                        f"    [BootstrapSeed] Seeded {n} permanent landmarks into Mycelium"
                    )
            except Exception as _seed_err:
                logger.debug(f"  - Bootstrap seed skipped: {_seed_err}")
        else:
            logger.info(
                "  - Bootstrap landmark seed DISABLED "
                "(IRIS_BOOTSTRAP_TRANSFER != 1; build memory is out of startup)"
            )

        app.state.ready = True
        # The owner's standard is <= 5 min. The epoch is set in scripts/start-backend.py
        # and survives the venv re-exec; fall back to the lifespan start when the
        # process was launched another way (tests, uvicorn CLI).
        try:
            _boot_s = time.time() - float(
                os.environ.get("IRIS_PROCESS_START_EPOCH") or app.state._started_at
            )
        except (TypeError, ValueError):
            _boot_s = time.time() - app.state._started_at
        # StructuredLogger.info() takes only the message (no %-args); an
        # f-string keeps the measured boot number in ONE log line.
        logger.info(
            f"IRIS Backend startup completed successfully in {_boot_s:.1f}s"
        )

        # Memory surface: fill the snapshot cache once, in the background, after a delay and when no turn runs
        # (measured 2026-10-21: the first GET /api/memory/snapshot after a start took > 300 s on the cold
        # hard disk). One daemon thread; IRIS_MEMORY_SNAPSHOT_WARMUP=0 turns it off. Never blocks /health.
        try:
            from backend.api.memory import start_snapshot_warmup

            start_snapshot_warmup()
        except Exception as _mw_err:  # noqa: BLE001 - a warm-up never fails startup
            logger.warning(f"  - [WARM] memory snapshot warm-up not started: {_mw_err}")

        # The two-way Telegram bot (backend/channels/telegram_inbox): one long-poll task; it idles until the bot is set up.
        try:
            from backend.channels import telegram_inbox as _tg_inbox

            _tg_inbox.start()
        except Exception as _tg_err:  # noqa: BLE001 - the bot never fails startup
            logger.warning(f"  - [WARM] Telegram inbox not started: {_tg_err}")

        # Custom MCP servers (backend/mcp/custom_servers): connect the enabled ones in the BACKGROUND - a slow or broken
        # server never holds the start or /health. One task, servers one after another.
        try:
            from backend.mcp import custom_servers as _mcp_custom

            asyncio.get_running_loop().create_task(_mcp_custom.connect_all_enabled())
        except Exception as _mcp_err:  # noqa: BLE001 - a server never fails startup
            logger.warning(f"  - [WARM] custom MCP servers not started: {_mcp_err}")

        # Integrations (Gmail, Discord, Telegram ...): start every one with a stored credential that the user did not
        # switch off - in the BACKGROUND, so a slow server never holds the start (2026-12-02: after a restart they were
        # all stopped until toggled again).
        try:
            from backend.integrations.lifecycle_manager import get_lifecycle_manager as _get_lcm

            asyncio.get_running_loop().create_task(_get_lcm().start_saved())
            # self-heal step 2: a task that a restart cut off continues (backend/agent/resume_ticket.py)
            from backend.agent import resume_ticket as _resume

            asyncio.get_running_loop().create_task(_resume.resume_all())
        except Exception as _int_err:  # noqa: BLE001 - an integration never fails startup
            logger.warning(f"  - [WARM] integrations not started: {_int_err}")

        # The last run crashed -> one "error" notification (logs/crash_traceback.log tail; never fails start).
        try:
            from backend import notifications as _notif

            _notif.notify_last_crash()
            _notif.notify_keeper_restart()  # a hang / vanished process the keeper restarted (no fatal trace)
        except Exception as _nc_err:  # noqa: BLE001
            logger.warning(f"  - [WARM] crash notification check failed: {_nc_err}")

        # Oracle notifications: a new job or a job ready to decide becomes a notification (owner, 2026-11-30).
        # One daemon thread, every 10 min, never while a turn runs; IRIS_ORACLE_WATCH=0 turns it off.
        try:
            from backend.agent import oracle_watch
            from backend.api.memory import _turn_running

            oracle_watch.start(_turn_running)
        except Exception as _ow_err:  # noqa: BLE001 - a watcher never fails startup
            logger.warning(f"  - [WARM] oracle watch not started: {_ow_err}")

        # ── REQ-6 AC6.2: post-boot working-set reclamation ────────────────
        # Startup imports (FastAPI routers, agent kernel, audio engine) leave
        # transient heap pages resident in the Uvicorn process's working set.
        # Trim it now that all lifecycle routers are bound so the main process
        # idles well under its 1.0 GB target. Best-effort; never blocks startup.
        try:
            from backend.utils.memory_trim import trim_working_set

            await asyncio.to_thread(trim_working_set)
            logger.info("  - [MEMORY] Uvicorn working set trimmed post-boot")
        except Exception as _trim_err:
            logger.debug(f"  - [MEMORY] Post-boot working set trim skipped: {_trim_err}")

        # ── Warm the pooled vision browser ─────────────────────────────────
        # browser_pool exists to "eliminate the per-URL cold browser launch",
        # but it starts LAZILY — and nothing ever pre-started it, so the cost
        # landed inside the first budgeted operation instead of before it.
        #
        # Measured consequence: the first websearch after a restart spent
        # 76,495 ms against search_discovery's 30,000 ms wall-clock budget
        # (REQ-19 AC8) and was killed, so crawler_query got "no candidate urls"
        # and the run failed with no browser animations — nothing had reached
        # the page-event stage. Later searches, with the pool warm, are fine.
        #
        # This moves the one-time Playwright import + Chromium launch OUT of
        # the measured window rather than widening the budget to hide it. It is
        # deliberately fire-and-forget: startup must not block on Chromium, and
        # a machine that never searches simply has the pool's own idle watchdog
        # reclaim it.
        async def _warm_browser_pool() -> None:
            # AFTER the TTS worker (2026-11-17, owner: "it shouldnt be taking longer than
            # 100s"): the Chromium launch reads ~200 MB from the C: hard disk; started in
            # the TTS window it starved the TTS import (cold start 226 s, the TTS worker
            # began loading only at +140 s). /health waits for TTS, not for the browser.
            await asyncio.to_thread(_after_tts_ready)
            try:
                from backend.vision.browser_pool import acquire_browser

                # Returns (browser, lease) — NOT a context manager. The lease
                # must be released on every path or the pool's idle watchdog
                # defers forever and the browser is never reclaimed.
                _browser, lease = await acquire_browser()
                try:
                    logger.info("  - [WARM] Pooled vision browser ready")
                finally:
                    lease.release()
            except Exception as warm_err:  # noqa: BLE001 — best effort by design
                # Never fatal. A missing Playwright/Chromium degrades the crawl
                # path on its own terms (browser_session.available() == False);
                # it must not stop the backend from serving everything else.
                logger.info(f"  - [WARM] Vision browser warm-up skipped ({warm_err})")

        asyncio.create_task(_warm_browser_pool())

        # ── REQ-6 AC6.1: warm the shared EmbeddingService ───────────────────
        # The embedder is lazy-loaded on first encode (embedding.py:791-793),
        # so a cold first encode burns the rerank breaker's 20s budget
        # (rerank.py:133-182) and the WHOLE semantic layer silently falls back
        # to BM25 for the cooldown (conv-99 proof). One background
        # encode("warmup") before serving traffic closes the breaker for the
        # shared singleton (get_embedding_service, embedding.py:957) that
        # serves rerank + SemanticVerifier + episodic in one fix.
        #
        # Fire-and-forget by design (KD-5): startup must NOT block on a
        # GPU/CPU model load. If the sidecar is cold/dead the warm fails fast
        # and the breaker remains the safety net (AC6.2).
        async def _warm_embedding_service() -> None:
            import time as _warm_time

            # After the TTS worker and OFF the event loop (2026-11-17): the model load ran
            # inside this coroutine and blocked the loop (a "loop stall" in the boot log)
            # while it read from the hard disk in the TTS window.
            await asyncio.to_thread(_after_tts_ready)
            _t0 = _warm_time.perf_counter()
            try:
                from backend.memory.embedding import get_embedding_service

                def _load_and_encode():
                    get_embedding_service().encode("warmup")

                await asyncio.to_thread(_load_and_encode)
                _elapsed_ms = int((_warm_time.perf_counter() - _t0) * 1000)
                # NOTE: StructuredLogger.info() takes a single formatted
                # string — printf-style lazy args crash the call (caught by
                # the live gate, T11). f-strings are the main.py convention.
                logger.info(
                    f"  - [WARM] EmbeddingService warmed ({_elapsed_ms}ms)"
                )
            except Exception as _warm_err:  # noqa: BLE001 — best effort by design
                _elapsed_ms = int((_warm_time.perf_counter() - _t0) * 1000)
                logger.info(
                    f"  - [WARM] EmbeddingService warm-up skipped after "
                    f"{_elapsed_ms}ms ({_warm_err}) — breaker path unchanged"
                )

        asyncio.create_task(_warm_embedding_service())

        # docs/specs/tool-decision-engine AC1.1: pre-warm the decision engine so the
        # FIRST turn pays no lazy-load spike (session-344 ledger showed 32-37 s
        # cold-start outliers on the first decision after every backend restart).
        # A no-op when the engine is not configured (missing model file — the
        # box degrades to the legacy ladder). Runs off the async loop.

        async def _warm_decision_engine():
            import asyncio as _asyncio

            def _do():
                try:
                    from backend.agent.decision_engine import (
                        get_decision_engine,
                    )

                    eng = get_decision_engine()
                    if eng is not None:
                        # AC30.4 (T41): warm at the EFFECTIVE candidate width,
                        # not a 2-option menu. The encoder's cost is dominated
                        # by the label-set structure length, so warming with
                        # ["NONE","DELEGATE"] left the first real 6-label menu
                        # paying the build — exactly the spike this warm-up
                        # exists to remove. The label VALUES are irrelevant;
                        # only the width is.
                        _cap = int(
                            getattr(
                                getattr(eng, "_cfg", None), "candidate_cap", 6
                            ) or 6
                        )
                        _menu = [
                            f"WARM_LABEL_{i}" for i in range(max(2, _cap - 2))
                        ] + ["NONE", "DELEGATE"]
                        eng.decide("tool_choice", _menu, {"goal": "warm"})
                except Exception:
                    pass

            await _asyncio.to_thread(_do)

        asyncio.create_task(_warm_decision_engine())

        # ── Memory watchdog ────────────────────────────────────────────────
        # Graduated response to RSS growth: soft cap → GC + mycelium maint;
        # hard cap → also unload active local LLM.
        try:
            from backend.core.memory_watchdog import watchdog_loop

            async def _on_soft():
                import gc as _gc

                _gc.collect()
                try:
                    from backend.memory.interface import get_memory_interface

                    mem = get_memory_interface()
                    if mem and hasattr(mem, "_mycelium") and mem._mycelium:
                        mem._mycelium.run_maintenance()
                except Exception:
                    pass

            async def _on_hard():
                await _on_soft()
                try:
                    from backend.agent.local_model_manager import (
                        get_local_model_manager,
                    )

                    mgr = get_local_model_manager()
                    if hasattr(mgr, "unload_active_model"):
                        mgr.unload_active_model()
                except Exception:
                    pass

            app.state.watchdog_task = asyncio.create_task(
                watchdog_loop(on_soft=_on_soft, on_hard=_on_hard),
                name="iris-memory-watchdog",
            )
            logger.info("  [Watchdog] Memory watchdog started")
        except Exception as _wd_err:
            logger.warning(
                f"  [Watchdog] Could not start watchdog (non-fatal): {_wd_err}"
            )

        # ── Status broadcast loop ──────────────────────────────────────────────
        # Broadcast system status updates to all connected WebSocket clients
        # at adaptive intervals (fast when active, slow when idle).
        try:

            async def _status_broadcast_loop():
                from backend.api.status_snapshot import build_snapshot
                from backend.core.idle_tracker import get_idle_tracker

                last_payload: dict | None = None
                while True:
                    try:
                        tracker = get_idle_tracker()
                        # Fast interval (1s) when user is active, slow (30s) when idle
                        interval = (
                            1.0 if not tracker.is_idle(threshold_s=30.0) else 30.0
                        )
                        await asyncio.sleep(interval)
                        snap = await build_snapshot()
                        # Only broadcast if changed
                        if snap != last_payload:
                            last_payload = snap
                            ws_mgr = get_websocket_manager()
                            await ws_mgr.broadcast(
                                {"type": "system_status", "payload": snap}
                            )
                    except asyncio.CancelledError:
                        return
                    except Exception as e:
                        logger.warning(f"[status_broadcast] error: {e}")

            app.state.status_broadcast_task = asyncio.create_task(
                _status_broadcast_loop(),
                name="iris-status-broadcast",
            )
            logger.info("  [StatusBroadcast] System status broadcast loop started")
        except Exception as _sb_err:
            logger.warning(
                f"  [StatusBroadcast] Could not start status broadcast (non-fatal): {_sb_err}"
            )

        # Pre-warm the GGUF file metadata cache in the background (filesystem
        # scan only — no model weights loaded, no CUDA initialization).
        # This means the first ModelsScreen open returns instantly instead of
        # re-parsing GGUF binary headers on demand.
        #
        # INTENTIONALLY does NOT call get_hardware_info() here — that function
        # can trigger CUDA driver init (via torch or llama_cpp) which causes a
        # visible memory spike on startup before the user has done anything.
        # Hardware info is fetched lazily when the user first opens ModelsScreen.
        #
        # NOTE: The 30-second background GGUF scan was REMOVED (Domain 16 optimization).
        # scan_models() now runs lazily on first ModelsScreen open via get_available_models().
        # This eliminates the RSS spike at t=30s on every cold start.
        logger.info(
            "  [LocalModel] GGUF scan deferred to first ModelsScreen open (no startup pre-warm)"
        )

    except Exception as e:
        app.state.ready = False
        logger.error(f"[ERROR] Failed to initialize backend: {e}")
        import traceback

        traceback.print_exc()

    yield

    logger.info("IRIS Backend shutting down...")
    try:
        # Cancel status broadcast and memory watchdog first so they don't log spurious errors during teardown
        if (
            hasattr(app.state, "status_broadcast_task")
            and app.state.status_broadcast_task
        ):
            app.state.status_broadcast_task.cancel()
            try:
                await app.state.status_broadcast_task
            except asyncio.CancelledError:
                pass
        if hasattr(app.state, "watchdog_task") and app.state.watchdog_task:
            app.state.watchdog_task.cancel()
            try:
                await app.state.watchdog_task
            except asyncio.CancelledError:
                pass
        logger.info("  - Stopping session manager...")
        session_manager = get_session_manager()
        await session_manager.stop()

        logger.info("  - Cleaning up audio engine...")
        audio_engine = get_audio_engine()
        audio_engine.cleanup()

        logger.info("  - Stopping all servers...")
        server_manager = get_server_manager()
        server_manager.stop_all_servers()

        # Free the in-process decision engine context (docs/specs/tool-decision-engine
        # REQ-7 AC7.4). Ordered with the model teardown, not after it.
        try:
            from backend.agent.decision_engine import shutdown_decision_engine

            shutdown_decision_engine()
        except Exception:
            pass

        # Kill any orphaned llama-server processes before shutdown
        try:
            from .agent.local_model_manager import kill_orphan_servers

            # Subprocess (tasklist/taskkill) — off the event loop.
            await asyncio.to_thread(kill_orphan_servers)
            logger.info("  - [CLEANUP] Orphaned llama-server processes killed")
        except Exception:
            pass

        # Close the pooled vision browser. Its idle watchdog handles the normal
        # case, but on shutdown there is no later tick to fire — without this an
        # owned Chromium survives the backend as an orphan. Ownership-gated
        # inside the pool: it only ever closes a browser it started itself.
        try:
            from backend.vision.browser_pool import shutdown_browser_pool

            await shutdown_browser_pool()
            logger.info("  - [CLEANUP] Pooled vision browser closed")
        except Exception:
            pass

        logger.info("IRIS Backend shutdown completed successfully!")
    except Exception as e:
        logger.error(f"[ERROR] Error during shutdown: {e}")
        import traceback

        traceback.print_exc()


# ============================================================================
# Capability gating helper
# ============================================================================

from fastapi import Request, HTTPException, Depends
from backend.capabilities import CapabilitySet


def require_developer_mode(request: Request) -> None:
    """FastAPI dependency that raises 403 when mode != developer."""
    try:
        CapabilitySet.require(CapabilitySet.REPO_ACCESS)
    except PermissionError:
        raise HTTPException(
            status_code=403,
            detail="This endpoint is only available in developer mode",
        )


# Re-usable Depends() wrapper for decorator usage
_require_dev = Depends(require_developer_mode)


# ============================================================================
# FastAPI App Initialization
# ============================================================================

app = FastAPI(
    title="IRIS Backend API",
    description="WebSocket-based backend for IRISVOICE with dual-LLM agent system",
    version="1.0.0",
    lifespan=lifespan,
)

# Configure CORS middleware for Next.js and Tauri integration
app.add_middleware(
    CORSMiddleware,
    allow_origins=ALLOWED_ORIGINS,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["*"],
)

logger.info(f"CORS configured with allowed origins: {ALLOWED_ORIGINS}")

# Register status snapshot router
from backend.api.status_snapshot import router as status_snapshot_router
from backend.api.chat import router as chat_router
from backend.api.crawl_stream import router as crawl_stream_router
# Kept web research: history list + one record (spec research-memory REQ-3).
from backend.api.research import router as research_router
# Read-only Caducean introspection (GET /api/debug/caducean). The phase scheduler
# and multi-session coupling ship DISABLED, and their metrics are otherwise
# in-process only — this is how a live run is verified by hand.
from backend.api.caducean_debug import router as caducean_debug_router
# In-app browser surface: capture replay (REQ-1) + fetch proxy (REQ-2/REQ-5).
from backend.api.browser_surface import router as browser_surface_router
# Structured frontend logs. Was a Next.js route handler; moved here because the
# packaged widget is a static export with no Next.js server to run one.
from backend.api.frontend_logs import router as frontend_logs_router
# Turn verdict reporting (oracle.md 7.5, depth_met/v3): the OUTSIDE label for
# held shadow rows - the eval harness POSTs a turn's hidden-test verdict here.
from backend.api.eval_verdict import router as eval_verdict_router
# Read-only Memory surface API (/api/memory/*): overview, claims, threads, strand, turn, oracle.
from backend.api.memory import router as memory_surface_router
# The notification panel's rows (/api/notifications; backend/notifications.py).
from backend.api.notifications import router as notifications_router
from backend.api.mail_sort import router as mail_sort_router
# MCP servers, custom ones included (/api/mcp; Automate > Integrations, 2026-12-01).
from backend.api.mcp_servers import router as mcp_servers_router
# Integration sign-in (OAuth from the app, loopback redirect; 2026-12-01).
from backend.api.integrations_auth import router as integrations_auth_router
# Messages into IRIS from integration servers (the Discord bot; 2026-12-01).
from backend.api.channels import router as channels_router

app.include_router(status_snapshot_router)
from backend.api.board import router as board_router  # workspace hub (T2.5)
app.include_router(board_router)
app.include_router(chat_router)
app.include_router(crawl_stream_router)
app.include_router(research_router)
app.include_router(caducean_debug_router)
app.include_router(browser_surface_router)
app.include_router(frontend_logs_router)
app.include_router(eval_verdict_router)
app.include_router(memory_surface_router)
app.include_router(notifications_router)
app.include_router(mail_sort_router)  # the owner's email labels for the Oracle's mail_triage (2026-12-02)
app.include_router(mcp_servers_router)
app.include_router(integrations_auth_router)
app.include_router(channels_router)


# ── Idle tracker middleware ────────────────────────────────────────────────
# Touch the idle tracker on every HTTP request so background workers
# (distillation, memory maintenance) know the user is interacting.
# Excludes health-check polls so they don't mask real idle periods.
from backend.core.idle_tracker import get_idle_tracker as _get_idle_tracker
from starlette.middleware.base import BaseHTTPMiddleware as _BaseHTTPMiddleware
from starlette.requests import Request as _Request


class _IdleTrackerMiddleware(_BaseHTTPMiddleware):
    _SKIP_PATHS = frozenset({"", "/", "/health", "/api/status"})

    async def dispatch(self, request: _Request, call_next):
        if request.url.path not in self._SKIP_PATHS:
            try:
                _get_idle_tracker().touch()
            except Exception:
                pass
        return await call_next(request)


app.add_middleware(_IdleTrackerMiddleware)


# ============================================================================
# Health Check Endpoint
# ============================================================================


@app.get("/")
@app.get("/debug/stacks")
async def debug_thread_stacks():
    """Dump every live thread's Python stack. DIAGNOSTIC — read-only.

    Added 2026-08-17 to locate a reproducible stall: a DER turn stops producing
    log lines after the final step's TOOL_DISPATCH and never returns from
    process_text_message, with the process blocked rather than spinning (0.2 s
    CPU over 5 s). Logs alone cannot say which call is parked, and a sampling
    profiler is not installed — but sys._current_frames() is stdlib and answers
    it directly: hit this endpoint while the turn is hung and read the frame.

    Localhost-only surface, no arguments, mutates nothing.
    """
    import sys as _sys
    import threading as _threading
    import traceback as _traceback

    names = {t.ident: t.name for t in _threading.enumerate()}
    frames = _sys._current_frames()
    out = []
    for tid, frame in frames.items():
        out.append({
            "thread_id": tid,
            "name": names.get(tid, "?"),
            "stack": [
                f"{fs.filename}:{fs.lineno} in {fs.name}"
                for fs in _traceback.extract_stack(frame)
            ][-25:],
        })
    return {"thread_count": len(out), "threads": out}


@app.get("/health")
async def health_check():
    """Health check endpoint — used by the frontend WS hook before opening the socket.
    Returns 200 so the hook proceeds to connect immediately instead of retrying.

    Phase 4.1: also reports the model-runner supervisor state + worker memory
    metric when a supervisor is registered on app.state (otherwise omitted).
    """
    payload: dict = {"status": "ok", "service": "IRIS Backend"}
    sup = getattr(app.state, "model_runner_supervisor", None)
    if sup is not None:
        try:
            payload["model_runner"] = sup.health()
        except Exception as exc:
            payload["model_runner"] = {"status": "error", "error": str(exc)}
    # Owner 2026-09-30: the backend is not ready until TTS is. While the worker
    # loads, answer 503 so the frontend hook (and the eval preflight) wait
    # instead of starting a turn during the load. A FAILED load is reported
    # with 200 — never waited on forever.
    tts = _tts_readiness()
    payload["tts"] = tts
    if tts.get("status") == "loading":
        from fastapi.responses import JSONResponse

        payload["status"] = "starting"
        return JSONResponse(content=payload, status_code=503)
    return payload


def _tts_readiness() -> dict:
    try:
        return get_tts_manager().readiness()
    except Exception as exc:  # noqa: BLE001 — a probe never raises
        return {"status": "error", "error": str(exc)}


@app.get("/ready")
async def readiness_check():
    """Readiness probe — returns 200 only after full startup (agent + memory initialized).
    Frontend or health monitors can poll this before sending the first WS message."""
    is_ready = getattr(app.state, "ready", False)
    if is_ready and _tts_readiness().get("status") != "loading":
        return {"status": "ready", "service": "IRIS Backend"}
    from fastapi import Response

    return Response(
        content='{"status":"starting","service":"IRIS Backend"}',
        status_code=503,
        media_type="application/json",
    )


@app.get("/first_run")
async def first_run_check():
    """Returns whether this is a first-run install (no model configured yet).
    The frontend shows the setup wizard when first_run=true."""
    try:
        if hasattr(app.state, "agent_kernel") and app.state.agent_kernel:
            provider = getattr(
                app.state.agent_kernel, "_model_provider", "uninitialized"
            )
            is_first_run = provider in (None, "uninitialized")
        else:
            is_first_run = True
        return {"first_run": is_first_run}
    except Exception:
        return {"first_run": True}


# ============================================================================
# Launcher Mode API — integration with iris-launcher
# ============================================================================

# One path authority (backend.iris_config): under pytest it is a private copy,
# so this second writer cannot reach the owner's real file either (2026-11-11).
from backend.iris_config import _IRIS_CONFIG_PATH as _iris_config_path_obj

_IRIS_CONFIG_PATH = str(_iris_config_path_obj)


def _load_iris_config() -> dict:
    """Load persisted IRIS config from data/iris_config.json."""
    try:
        if os.path.exists(_IRIS_CONFIG_PATH):
            with open(_IRIS_CONFIG_PATH, "r", encoding="utf-8") as f:
                return json.load(f)
    except Exception:
        pass
    return {}


def _save_iris_config(data: dict) -> None:
    """Persist IRIS config to data/iris_config.json."""
    try:
        os.makedirs(os.path.dirname(_IRIS_CONFIG_PATH), exist_ok=True)
        with open(_IRIS_CONFIG_PATH, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2)
    except Exception as exc:
        logger.warning(f"[Config] Failed to save iris_config.json: {exc}")


@app.post("/api/mode")
async def set_launcher_mode(request: dict):
    """
    Called by iris-launcher after mode selection.

    Body: { "mode": "personal" | "developer" }

    personal  — standard agent, curated skills, no source code access
    developer — full source access, git integration, diff review, rebuild pipeline
    """
    from fastapi import Response as FastAPIResponse

    mode = (request.get("mode") or "").strip().lower()
    if mode not in ("personal", "developer"):
        return FastAPIResponse(
            content=json.dumps(
                {"error": f"Invalid mode: {mode!r}. Must be 'personal' or 'developer'."}
            ),
            status_code=422,
            media_type="application/json",
        )

    # Persist to disk so the mode survives restarts
    cfg = _load_iris_config()
    cfg["mode"] = mode

    # Manage developer worktree isolation.
    # BUGFIX (session 259, pin_3bf7b4344f56): dev_worktree.setup()/teardown()
    # run git subprocesses and were called inline on the event loop — a slow
    # git op (fsmonitor/index rebuild on a large dirty tree) wedged the whole
    # backend. Off-loop via to_thread; the endpoint stays responsive.
    #
    # Session-331: to_thread alone was not enough — a git op that HANGS (lock
    # contention, huge dirty tree) left the request open until the browser
    # timed out and reported a 500 on the Tools card. Bound the worktree work
    # so the MODE CHANGE (the thing the user asked for) always returns: the
    # config is saved regardless, and a worktree timeout is logged, not fatal.
    wt_info = None
    try:
        import asyncio as _asyncio
        from backend import dev_worktree

        _WT_TIMEOUT_S = 20.0
        if mode == "developer":
            # Owner 2026-10-01: NEVER create the agent sandbox on a mode switch -
            # ask before every creation. The switch ran `git worktree add` of the
            # whole repo (13-17 min of hard-disk checkout, unbounded, every time;
            # it ran across eval tasks). The sandbox is to become a SEPARATE repo
            # (.mcm/GOALS.md); until then an existing one is reused, none is made.
            existing = dev_worktree.get_worktree_path()
            if existing:
                cfg["worktree_path"] = existing
                cfg["worktree_branch"] = dev_worktree._branch_name()
                logger.info(f"[Mode] Reusing existing worktree at {existing}")
            else:
                logger.info("[Mode] developer mode: no agent sandbox created (ask first)")
        elif mode == "personal":
            teardown = await _asyncio.wait_for(
                _asyncio.to_thread(dev_worktree.teardown, merge=False),
                timeout=_WT_TIMEOUT_S,
            )
            cfg.pop("worktree_path", None)
            cfg.pop("worktree_branch", None)
            logger.info(f"[Mode] Worktree teardown: {teardown.get('status')}")
    except Exception as exc:
        # Includes asyncio.TimeoutError — the mode change still succeeds below.
        logger.warning(f"[Mode] Worktree management error (non-fatal): {exc}")

    _save_iris_config(cfg)

    # Apply to live agent kernel if running
    try:
        if hasattr(app.state, "agent_kernel") and app.state.agent_kernel:
            app.state.agent_kernel.set_launcher_mode(mode)
    except Exception as exc:
        logger.warning(f"[Mode] Could not apply mode to agent kernel: {exc}")

    logger.info(f"[Mode] Launch mode set to: {mode}")

    # Broadcast mode_changed to all connected WebSocket clients so the
    # IRISVOICE frontend can react immediately without polling.
    try:
        ws_manager = get_websocket_manager()
        await ws_manager.broadcast({"type": "mode_changed", "mode": mode})
    except Exception as exc:
        logger.debug(f"[Mode] WS broadcast skipped (no clients?): {exc}")

    return {"mode": mode, "status": "ok"}


# Round 6 gate: the workbench and baseline flags are read at CALL TIME from
# os.environ (kernel/planning.py:73, kernel/der/node.py:197,
# inference/clm_baseline.py:59). The gate driver toggles them between arms in one
# backend process instead of restarting 10 times. Whitelisted to these two flags
# and to "1"/"0" only - never a general env setter. Test/eval tooling only.
_EVAL_FLAG_NAMES = frozenset({"IRIS_WORKBENCH", "IRIS_CLM_BASELINE", "IRIS_WB_PAGE_SEED", "IRIS_WB_SELF_VERIFY", "IRIS_WB_TWO_CALL", "IRIS_WB_SEE_GATHER", "IRIS_CLM_OFFLOAD"})


@app.post("/api/eval-flag")
async def set_eval_flag(request: dict):
    """Set a whitelisted eval flag at runtime. Body: {"name": ..., "value": "1"|"0"}."""
    from fastapi import Response as FastAPIResponse

    name = request.get("name")
    value = request.get("value")
    if name not in _EVAL_FLAG_NAMES or str(value) not in ("1", "0"):
        return FastAPIResponse(
            content=json.dumps({"error": "name must be one of " + ", ".join(sorted(_EVAL_FLAG_NAMES)) + "; value 1 or 0"}),
            status_code=422, media_type="application/json",
        )
    os.environ[name] = str(value)
    logger.info(f"[EvalFlag] {name}={value}")
    return {"name": name, "value": str(value), "status": "ok"}


@app.get("/api/eval-flag")
async def get_eval_flag():
    """Read the current value of the whitelisted eval flags."""
    return {name: os.environ.get(name, "") for name in sorted(_EVAL_FLAG_NAMES)}


@app.post("/api/auto-approve")
async def set_auto_approve(request: dict):
    """Persist the Auto-approve consent toggle (goal-contract T19, KD-12).

    Body: { "auto_approve": true | false }

    Consent (whether the agent asks first) is SEPARATE from mode/capability
    (which tools exist). Toggle ON auto-approves reads, writes, shell
    commands, and GUI actions in both modes; the DESTRUCTIVE tier and
    deletion/removal commands stay gated at all times (T18, AC9.4/AC9.6).
    Default OFF (fail closed — ask first) when absent.
    """
    from fastapi import Response as FastAPIResponse

    raw = request.get("auto_approve", None)
    if not isinstance(raw, bool):
        return FastAPIResponse(
            content=json.dumps(
                {"error": "Invalid auto_approve: must be true or false."}
            ),
            status_code=422,
            media_type="application/json",
        )
    cfg = _load_iris_config()
    cfg["auto_approve"] = raw
    _save_iris_config(cfg)
    logger.info(f"[Permissions] Auto-approve toggle set to: {raw}")
    try:
        ws_manager = get_websocket_manager()
        await ws_manager.broadcast({"type": "auto_approve_changed", "auto_approve": raw})
    except Exception as exc:
        logger.debug(f"[Permissions] WS broadcast skipped (no clients?): {exc}")
    return {"auto_approve": raw, "status": "ok"}


@app.post("/api/approved-tools")
async def api_save_approved_tools(request: dict = {}):
    """Persist the user's standing approved-tools list (REQ-19 AC3).

    Body: { "approved_tools": ["write_file", "git_commit", ...] }
    ALWAYS_ASK tools are rejected (they can never be pre-approved, AC4/AC8).
    """
    from fastapi import Response as FastAPIResponse
    from backend.agent.permissions import approval_class, ApprovalClass

    raw = request.get("approved_tools")
    if not isinstance(raw, list):
        return FastAPIResponse(
            content=json.dumps({"error": "approved_tools must be a list of tool names"}),
            status_code=422,
            media_type="application/json",
        )
    validated = []
    seen = set()
    for name in raw:
        if not isinstance(name, str) or not name.strip():
            continue
        low = name.strip().lower()
        if low in seen:
            continue
        if approval_class(low) == ApprovalClass.ALWAYS_ASK:
            return FastAPIResponse(
                content=json.dumps(
                    {"error": f"Tool '{low}' is ALWAYS_ASK and cannot be pre-approved"}
                ),
                status_code=422,
                media_type="application/json",
            )
        seen.add(low)
        validated.append(low)

    cfg = _load_iris_config()
    cfg["approved_tools"] = validated
    _save_iris_config(cfg)
    return {"status": "ok", "approved_tools": validated}


@app.get("/api/mode")
async def get_launcher_mode():
    """Returns the currently configured launch mode."""
    cfg = _load_iris_config()
    mode = cfg.get("mode", None)
    return {"mode": mode}


@app.get("/api/config")
async def get_config():
    """Single source of truth for the permissions UI (REQ-16 AC2, REQ-19 AC3/AC5).

    Returns the EFFECTIVE mode (not just the stored value) plus the standing
    approved-tools list and the set of tools the user is allowed to pre-approve.
    The UI reflects `effective_mode` immediately after a toggle (REQ-19 AC5).

    Both `mode` and `effective_mode` are read from the SAME config source that
    `CapabilitySet.get_mode()` consults, so they can never diverge even if the
    two path constants (`_IRIS_CONFIG_PATH` vs `_CFG_PATH`) ever drift.
    """
    from backend.agent.permissions import get_approvable_tools, get_auto_approve
    from backend.capabilities import CapabilitySet, _CFG_PATH

    effective_mode = CapabilitySet.get_mode()
    stored_mode = None
    approved: list = []
    auto_approve = False
    try:
        with open(_CFG_PATH, encoding="utf-8") as _f:
            _cfg = json.load(_f)
        stored_mode = _cfg.get("mode")
        _raw = _cfg.get("approved_tools") or []
        if isinstance(_raw, list):
            approved = [t for t in _raw if isinstance(t, str)]
        # T19 (AC12.4): surface the effective consent state alongside mode.
        try:
            auto_approve = bool(_cfg.get("auto_approve", False))
        except Exception:
            auto_approve = False
    except Exception:
        try:
            auto_approve = get_auto_approve()
        except Exception:
            auto_approve = False
    return {
        "mode": stored_mode,
        "effective_mode": effective_mode,
        "approved_tools": approved,
        "available_tools": get_approvable_tools(),
        "auto_approve": auto_approve,
    }


@app.get("/api/worktree/status", dependencies=[_require_dev])
async def get_worktree_status():
    """Returns developer worktree isolation status."""
    from backend import dev_worktree

    return dev_worktree.status()


# REQ-0 AC4: IRIS's own dev command surface — the single source of truth the
# slash menu reads (REQ-7 AC1 initial surface). The external CLI registry
# (cli_tools.yaml) was removed with D7; these commands execute inside IRIS.
IRIS_DEV_COMMANDS = [
    {
        "name": "run",
        "display_name": "/run",
        "when_to_use": "Run a task on IRIS's own agent in the active project workdir.",
        "available": True,
        "reason": None,
    },
    {
        "name": "help",
        "display_name": "/help",
        "when_to_use": "Show the developer-mode command surface and usage hints.",
        "available": True,
        "reason": None,
    },
    {
        "name": "review",
        "display_name": "/review",
        "when_to_use": "Audit the current diff for over-engineering and return a delete-list.",
        "available": True,
        "reason": None,
    },
    {
        "name": "debt",
        "display_name": "/debt",
        "when_to_use": "Scan the workdir for deferred-work markers and render them as cards.",
        "available": True,
        "reason": None,
    },
    {
        "name": "term",
        "display_name": "/term",
        "when_to_use": "Toggle the terminal panel.",
        "available": True,
        "reason": None,
    },
    {
        "name": "clear",
        "display_name": "/clear",
        "when_to_use": "Clear the terminal scrollback.",
        "available": True,
        "reason": None,
    },
]


@app.get("/api/dev/cli-tools", dependencies=[_require_dev])
async def get_cli_tools():
    """
    Expose IRIS's own dev command surface to the UI.

    REQ-0 AC4: this is the single source of truth the slash menu reads —
    not a second hardcoded list in the frontend. Built-in commands are always
    available; the field set matches the historical shape so the frontend
    contract is unchanged.
    """
    try:
        return {"tools": [dict(cmd) for cmd in IRIS_DEV_COMMANDS]}
    except Exception as exc:  # pragma: no cover - defensive: help must never break
        logger.error("[api/dev/cli-tools] failed to load command surface: %s", exc)
        return {"tools": []}


@app.get("/api/launcher/status")
async def get_launcher_status():
    """
    Returns live agent status for iris-launcher's dashboard.

    Every field is measured. sourceValid, driveConnected, pendingWrites and
    version used to be literals (True, True, 0, "0.3.0-alpha") that the Home
    window showed as status. driveConnected and version are gone: there is no
    drive check, and the app version comes from Tauri, not from the backend.
    """
    import time as _time

    cfg = _load_iris_config()
    mode = cfg.get("mode", "personal")
    agent_active = getattr(app.state, "ready", False)

    # Uptime since backend started
    started_at = getattr(app.state, "_started_at", None)
    if started_at is None:
        uptime_str = "unknown"
    else:
        elapsed = int(_time.time() - started_at)
        h, m = divmod(elapsed // 60, 60)
        uptime_str = f"{h}h {m:02d}m" if h else f"{m}m"

    # The agent's source is valid when it is a git checkout git can read.
    from backend import git_ops as _git_ops

    try:
        source_valid = _git_ops._find_git_root(_git_ops._get_project_root()) is not None
    except Exception as exc:  # noqa: BLE001 - a status probe never raises
        logger.warning("[api/launcher/status] source check failed: %r", exc)
        source_valid = False
    pending = len(_git_ops.get_pending_writes().get("writes", []))

    return {
        "mode": mode,
        "sourceValid": source_valid,
        "agentActive": agent_active,
        "pendingWrites": pending,
        "uptime": uptime_str,
        "uptimeSeconds": int(_time.time() - started_at) if started_at else None,
    }


@app.get("/api/projects")
async def get_projects():
    """
    Returns the list of IRIS projects known to this backend.

    iris-launcher's ProjectsPage reads this to populate the project cards.
    Projects are stored in data/iris_config.json under the "projects" key.
    If no projects are configured, returns a default entry for the current install.
    """
    cfg = _load_iris_config()
    projects = cfg.get("projects", None)

    if not projects:
        # Default: the current IRIS installation
        project_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        mode = cfg.get("mode", "personal")
        projects = [
            {
                "id": "iris-main",
                "name": "IRIS",
                "path": project_root,
                "mode": "developer" if mode == "developer" else "personal",
                "driveType": "local",
            }
        ]

    return {"projects": projects, "active_project": cfg.get("active_project")}


@app.post("/api/projects/active")
async def set_active_project(request: dict):
    """Persist the project the user selected in the launcher.

    This records the choice; it does not move the backend's own checkout. The
    agent's runtime source is the directory the backend was started from.
    """
    project_id = request.get("id", "")
    if not isinstance(project_id, str) or not project_id.strip():
        from fastapi import Response as FastAPIResponse

        return FastAPIResponse(
            content=json.dumps({"error": "id required"}),
            status_code=422,
            media_type="application/json",
        )
    cfg = _load_iris_config()
    projects = cfg.get("projects") or []
    # "iris-main" is the default entry GET /api/projects returns when none are
    # saved; selecting it must not 404.
    known = {p.get("id") for p in projects if isinstance(p, dict)} or {"iris-main"}
    if project_id not in known:
        from fastapi import Response as FastAPIResponse

        return FastAPIResponse(
            content=json.dumps({"error": "unknown project"}),
            status_code=404,
            media_type="application/json",
        )
    cfg["active_project"] = project_id
    _save_iris_config(cfg)
    return {"status": "ok", "active_project": project_id}


@app.post("/api/projects")
async def save_projects(request: dict):
    """
    Save the project list from iris-launcher.

    Body: { "projects": [ { id, name, path, mode, driveType }, ... ] }
    """
    projects = request.get("projects", [])
    if not isinstance(projects, list):
        from fastapi import Response as FastAPIResponse

        return FastAPIResponse(
            content=json.dumps({"error": "projects must be a list"}),
            status_code=422,
            media_type="application/json",
        )
    cfg = _load_iris_config()
    cfg["projects"] = projects
    _save_iris_config(cfg)
    return {"projects": projects, "status": "ok"}


# ============================================================================
# Workspace Persistence API (Phase 2 — Developer Workspace)
# ============================================================================

_WORKSPACE_DIR = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data", "workspaces"
)


def _workspace_path(conversation_id: str) -> str:
    """Return the filesystem path for a conversation's workspace state."""
    safe_id = conversation_id.replace("/", "_").replace("\\", "_")
    return os.path.join(_WORKSPACE_DIR, f"{safe_id}.json")


@app.post("/api/workspace/save")
async def api_workspace_save(request: dict):
    """
    Save workspace state keyed by conversation ID.

    Body: { "conversationId": string, "state": WorkspaceState }
    """
    conversation_id = request.get("conversationId", "").strip()
    state = request.get("state")
    if not conversation_id:
        from fastapi import Response as FastAPIResponse

        return FastAPIResponse(
            content=json.dumps({"error": "conversationId required"}),
            status_code=422,
            media_type="application/json",
        )
    if not isinstance(state, dict):
        from fastapi import Response as FastAPIResponse

        return FastAPIResponse(
            content=json.dumps({"error": "state must be an object"}),
            status_code=422,
            media_type="application/json",
        )
    try:
        os.makedirs(_WORKSPACE_DIR, exist_ok=True)
        path = _workspace_path(conversation_id)
        with open(path, "w", encoding="utf-8") as f:
            json.dump(state, f, indent=2)
        return {"status": "ok", "conversationId": conversation_id}
    except Exception as exc:
        logger.error(
            f"[Workspace] Failed to save workspace for {conversation_id}: {exc}"
        )
        from fastapi import Response as FastAPIResponse

        return FastAPIResponse(
            content=json.dumps({"error": str(exc)}),
            status_code=500,
            media_type="application/json",
        )


@app.get("/api/workspace/{conversation_id}")
async def api_workspace_get(conversation_id: str):
    """
    Restore workspace state for a given conversation ID.
    Returns 404 if no saved state exists.
    """
    path = _workspace_path(conversation_id)
    if not os.path.exists(path):
        from fastapi import Response as FastAPIResponse

        return FastAPIResponse(
            content=json.dumps({"error": "not found"}),
            status_code=404,
            media_type="application/json",
        )
    try:
        with open(path, "r", encoding="utf-8") as f:
            state = json.load(f)
        return {"status": "ok", "conversationId": conversation_id, "state": state}
    except Exception as exc:
        logger.error(
            f"[Workspace] Failed to load workspace for {conversation_id}: {exc}"
        )
        from fastapi import Response as FastAPIResponse

        return FastAPIResponse(
            content=json.dumps({"error": str(exc)}),
            status_code=500,
            media_type="application/json",
        )


# ============================================================================
# Git + Diff API (Domain 13.1 — iris-launcher developer mode)
# ============================================================================


@app.get("/api/git/status", dependencies=[_require_dev])
async def api_git_status():
    """Returns git status for the active project.

    get_git_status() shells out to `git status` and `git log` and is
    SYNCHRONOUS by contract — its own docstring requires callers to run it
    off the event loop. Calling it inline blocked the loop for the full
    duration of both git commands, and this worktree is large enough
    (node_modules/.next/models) that `git status` takes seconds — far longer
    under the disk load of a model load. Every WebSocket frame, including the
    heartbeat, stalled with it, which is what the widget experiences as a
    freeze.
    """
    return await asyncio.to_thread(get_git_status)


@app.get("/api/git/log", dependencies=[_require_dev])
async def api_git_log(limit: int = 20):
    """Returns recent commits."""
    return get_git_log(limit=limit)


@app.post("/api/git/commit", dependencies=[_require_dev])
async def api_git_commit(request: dict):
    """Stage all changes and commit."""
    message = request.get("message", "").strip()
    if not message:
        message = "user: manual commit from iris-launcher"
    return commit_all(message)


@app.post("/api/git/rollback", dependencies=[_require_dev])
async def api_git_rollback(request: dict):
    """Hard reset to target commit."""
    target = request.get("target", "").strip()
    if not target:
        from fastapi import Response as FastAPIResponse

        return FastAPIResponse(
            content=json.dumps({"error": "target commit hash required"}),
            status_code=422,
            media_type="application/json",
        )
    return rollback(target)


@app.get("/api/diff/pending", dependencies=[_require_dev])
async def api_diff_pending():
    """Returns pending agent writes awaiting diff review."""
    return get_pending_writes()


@app.post("/api/diff/approve", dependencies=[_require_dev])
async def api_diff_approve(request: dict):
    """Approve a pending write — apply to disk and commit."""
    write_id = request.get("id", "").strip()
    if not write_id:
        from fastapi import Response as FastAPIResponse

        return FastAPIResponse(
            content=json.dumps({"error": "write id required"}),
            status_code=422,
            media_type="application/json",
        )
    return approve_write(write_id)


@app.post("/api/diff/reject", dependencies=[_require_dev])
async def api_diff_reject(request: dict):
    """Reject a pending write — discard without applying."""
    write_id = request.get("id", "").strip()
    if not write_id:
        from fastapi import Response as FastAPIResponse

        return FastAPIResponse(
            content=json.dumps({"error": "write id required"}),
            status_code=422,
            media_type="application/json",
        )
    return reject_write(write_id)


# ============================================================================
# Git Worktree API (Domain 13.2)
# ============================================================================


@app.get("/api/git/worktree/status", dependencies=[_require_dev])
async def api_worktree_status():
    """Returns agent sandbox worktree status."""
    return get_worktree_status()


@app.post("/api/git/worktree/ensure", dependencies=[_require_dev])
async def api_worktree_ensure():
    """Create the agent sandbox worktree."""
    return ensure_worktree()


@app.post("/api/git/worktree/remove", dependencies=[_require_dev])
async def api_worktree_remove():
    """Remove the agent sandbox worktree."""
    return remove_worktree()


@app.post("/api/git/worktree/commit", dependencies=[_require_dev])
async def api_worktree_commit(request: dict):
    """Commit all changes in the worktree."""
    message = request.get("message", "").strip()
    if not message:
        message = "agent: sandbox commit"
    return commit_worktree(message)


@app.post("/api/git/worktree/merge", dependencies=[_require_dev])
async def api_worktree_merge(request: dict):
    """Merge sandbox into main branch."""
    strategy = request.get("strategy", "squash")
    return merge_worktree(strategy=strategy)


@app.post("/api/git/worktree/reset", dependencies=[_require_dev])
async def api_worktree_reset():
    """Hard reset worktree to main HEAD."""
    return reset_worktree()


# ============================================================================
# GitHub OAuth + API (Real Integration)
# ============================================================================


@app.get("/api/github/status", dependencies=[_require_dev])
async def api_github_status():
    """Return GitHub connection status."""
    connected = is_connected()
    user = github_get_user() if connected else {}
    return {
        "connected": connected,
        "user": user,
    }


@app.post("/api/github/connect", dependencies=[_require_dev])
async def api_github_connect(request: dict):
    """Connect using a Personal Access Token."""
    token = request.get("token", "").strip()
    if not token:
        from fastapi import Response as FastAPIResponse

        return FastAPIResponse(
            content=json.dumps({"error": "token required"}),
            status_code=422,
            media_type="application/json",
        )
    result = connect_with_pat(token)
    if result.get("status") == "ok":
        return {
            "status": "ok",
            "login": result.get("login", ""),
            "avatar_url": result.get("avatar_url", ""),
        }
    return {"status": "error", "error": result.get("error", "unknown")}


@app.post("/api/github/disconnect", dependencies=[_require_dev])
async def api_github_disconnect():
    """Disconnect GitHub and revoke token."""
    return github_disconnect()


@app.get("/api/github/repos", dependencies=[_require_dev])
async def api_github_repos():
    """Return list of user repositories."""
    return {"repos": get_repos()}


# ── Select a GitHub repo as the agent's source ───────────────────────────────
# The launcher offers one click: validate the token can read the repo, find or
# clone a local checkout in a folder the user can actually see, then point git
# and the agent's file tools at it. Cloning runs in a thread so the UI can show
# progress instead of looking frozen.

import threading as _threading

_clone_jobs: dict = {}
_clone_lock = _threading.Lock()


def _clone_repo_job(job_id: str, full_name: str, path: str) -> None:
    import subprocess as _subprocess
    from pathlib import Path as _Path

    from backend import github_ops as _gh

    job = _clone_jobs[job_id]
    try:
        job["state"] = "cloning"
        job["detail"] = "Starting clone…"
        target = _Path(path)
        job["_created_by_iris"] = not target.exists()
        target.parent.mkdir(parents=True, exist_ok=True)
        proc = _subprocess.Popen(
            ["git", "clone", "--progress", f"https://github.com/{full_name}.git", str(target)],
            stdout=_subprocess.PIPE,
            stderr=_subprocess.STDOUT,
            text=True,
            env=_gh.git_env(),
        )
        job["_proc"] = proc
        for line in proc.stdout or []:
            text = line.rstrip()
            if text:
                job["detail"] = text[:200]
        code = proc.wait()
        if code != 0:
            job["state"] = "error"
            job["error"] = "Clone failed. Check the token's repository access and your internet connection."
            return
        cfg = _load_iris_config()
        cfg["active_source_path"] = str(target)
        cfg["active_github_repo"] = full_name
        _save_iris_config(cfg)
        job["state"] = "done"
        job["detail"] = "Ready"
        job["path"] = str(target)
    except Exception as exc:  # noqa: BLE001 — the job must always reach a terminal state
        logger.warning("[github] clone job failed: %r", exc)
        job["state"] = "error"
        job["error"] = "Could not clone the repository."


@app.post("/api/github/select-repo", dependencies=[_require_dev])
async def api_github_select_repo(request: dict):
    """Validate access, then find or clone the repo and make it the agent source."""
    full_name = (request.get("full_name") or "").strip().strip("/")
    if full_name.count("/") != 1 or any(part in ("", ".", "..") for part in full_name.split("/")):
        from fastapi import Response as FastAPIResponse

        return FastAPIResponse(
            content=json.dumps({"error": "Use owner/repo."}),
            status_code=422,
            media_type="application/json",
        )
    from pathlib import Path as _Path

    # Validate local input first: a bad folder fails without a network call.
    chosen = (request.get("path") or "").strip()
    if chosen:
        target = _Path(os.path.abspath(os.path.expanduser(chosen)))
        backend_root = _Path(__file__).resolve().parent.parent
        if os.path.normcase(str(target)).startswith(os.path.normcase(str(backend_root)) + os.sep):
            from fastapi import Response as FastAPIResponse

            return FastAPIResponse(
                content=json.dumps({"error": "Choose a folder outside the IRIS install folder."}),
                status_code=422,
                media_type="application/json",
            )
        if target.exists() and not (target / ".git").is_dir():
            # A non-empty folder is fine: clone into a subfolder named after the
            # repo. Only refuse if that subfolder itself is already occupied by
            # something that is not a checkout.
            if any(target.iterdir()):
                target = target / full_name.split("/")[1]
                if target.exists() and not (target / ".git").is_dir() and any(target.iterdir()):
                    from fastapi import Response as FastAPIResponse

                    return FastAPIResponse(
                        content=json.dumps({"error": "That folder already has files in it. Choose a different folder or an empty one."}),
                        status_code=422,
                        media_type="application/json",
                    )
    else:
        base = _Path.home() / "Documents" / "IRIS" / "repos"
        target = base / full_name.split("/")[1]

    from backend import github_ops as _gh

    ok, reason = _gh.check_repo_access(full_name)
    if not ok:
        from fastapi import Response as FastAPIResponse

        return FastAPIResponse(
            content=json.dumps({"error": reason}),
            status_code=403,
            media_type="application/json",
        )

    # The selected repo is a REMOTE for the isolated worktree, not a clone
    # source. Cloning it would give the agent an empty or different repo
    # instead of the IRIS source. Create the worktree if needed, point origin
    # at the selected repo, and push the branch so it exists there too.
    from backend.source_root import get_source_root as _get_source_root

    source = _get_source_root()
    job_id = uuid.uuid4().hex[:12]
    with _clone_lock:
        _clone_jobs[job_id] = {"state": "starting", "detail": "Preparing…", "path": source, "repo": full_name}
    _threading.Thread(target=_link_remote_job, args=(job_id, full_name, source), daemon=True).start()
    return {"ok": True, "state": "starting", "job": job_id, "path": source, "repo": full_name}

    job_id = uuid.uuid4().hex[:12]
    with _clone_lock:
        _clone_jobs[job_id] = {"state": "starting", "detail": "Linking the remote…", "path": source, "repo": full_name}
    _threading.Thread(target=_link_remote_job, args=(job_id, full_name, source), daemon=True).start()
    return {"ok": True, "state": "starting", "job": job_id, "path": source, "repo": full_name}

    job_id = uuid.uuid4().hex[:12]
    with _clone_lock:
        _clone_jobs[job_id] = {"state": "starting", "detail": "", "path": str(target), "repo": full_name}
    _threading.Thread(target=_clone_repo_job, args=(job_id, full_name, str(target)), daemon=True).start()
    return {"ok": True, "state": "starting", "job": job_id, "path": str(target), "repo": full_name}


@app.get("/api/github/clone-status", dependencies=[_require_dev])
async def api_github_clone_status(job: str = ""):
    """Report clone progress. Never returns credentials."""
    with _clone_lock:
        data = {k: v for k, v in _clone_jobs.get(job, {"state": "unknown"}).items()
                if not k.startswith("_")}
    return data


@app.get("/api/source/info", dependencies=[_require_dev])
async def api_source_info():
    """Report the active agent source. Never returns credentials."""
    from backend.source_root import source_info

    return source_info()


def _link_remote_job(job_id: str, full_name: str, source: str) -> None:
    """Point the isolated worktree's origin at the selected repo and push.

    The worktree already holds the real IRIS source. Linking must never clone
    the selected repo — that would replace real source with an empty one.
    """
    import subprocess as _subprocess

    from backend import github_ops as _gh
    from backend.source_root import get_source_root as _gsr

    job = _clone_jobs[job_id]
    try:
        job["state"] = "cloning"
        # No isolated source yet? Make one first, in this same job, so the user
        # gets one click: worktree of the real source, then link the remote.
        if os.path.normcase(source) == os.path.normcase(str(_REPO_ROOT)):
            job["detail"] = "Creating an isolated worktree first…"
            root = _REPO_ROOT
            from backend import dev_worktree as _dw

            branch = _dw._branch_name()
            wt = os.path.join(root, ".iris-worktree")
            rc, out, _ = _dw._run_git(["worktree", "list", "--porcelain"], cwd=root)
            norm_wt = os.path.normcase(wt).replace("\\", "/")
            if rc == 0 and norm_wt in out.lower() and os.path.isdir(wt):
                source = wt
            else:
                proc = _subprocess.Popen(["git", "worktree", "add", "-B", branch, wt],
                                         cwd=root, stdout=_subprocess.PIPE,
                                         stderr=_subprocess.STDOUT, text=True, env=_gh.git_env())
                job["_proc"] = proc
                for line in proc.stdout or []:
                    if line.strip():
                        job["detail"] = line.strip()[:200]
                if proc.wait() != 0:
                    job["state"] = "error"
                    job["error"] = "Could not create the isolated source."
                    return
                source = wt
            cfg = _load_iris_config()
            cfg["active_source_path"] = source
            _save_iris_config(cfg)
        job["detail"] = "Linking the remote…"
        url = f"https://github.com/{full_name}.git"
        env = _gh.git_env()
        exists = _subprocess.run(["git", "-C", source, "remote", "get-url", "origin"],
                                 capture_output=True, text=True, env=env)
        if exists.returncode == 0:
            cmd = ["git", "-C", source, "remote", "set-url", "origin", url]
        else:
            cmd = ["git", "-C", source, "remote", "add", "origin", url]
        rc = _subprocess.run(cmd, capture_output=True, text=True, env=env)
        if rc.returncode != 0:
            job["state"] = "error"
            job["error"] = "Could not set the remote on the isolated source."
            return
        job["detail"] = "Pushing the branch…"
        proc = _subprocess.Popen(["git", "-C", source, "push", "-u", "origin", "HEAD"],
                                 stdout=_subprocess.PIPE, stderr=_subprocess.STDOUT,
                                 text=True, env=env)
        job["_proc"] = proc
        for line in proc.stdout or []:
            if line.strip():
                job["detail"] = line.strip()[:200]
        if proc.wait() != 0:
            job["state"] = "error"
            job["error"] = "Push failed. Check the token's repository access."
            return
        cfg = _load_iris_config()
        cfg["active_github_repo"] = full_name
        _save_iris_config(cfg)
        job["state"] = "done"
        job["detail"] = "Linked and pushed"
        job["repo"] = full_name
    except Exception as exc:  # noqa: BLE001
        logger.warning("[github] link remote failed: %r", exc)
        job["state"] = "error"
        job["error"] = "Could not link the remote."


def _source_create_job(job_id: str, custom_path: str | None = None) -> None:
    import os as _os
    import subprocess as _subprocess
    from backend import dev_worktree

    job = _clone_jobs[job_id]
    try:
        job["state"] = "cloning"
        job["detail"] = "Creating an isolated worktree…"
        root = dev_worktree._find_git_root(dev_worktree._project_root())
        if not root:
            job["state"] = "error"
            job["error"] = "The IRIS source folder is not a git repository."
            return
        branch = dev_worktree._branch_name()
        # The user may choose where the isolated checkout lives. Default is a
        # worktree inside the repo; a custom path must be outside the backend
        # repo and either empty or an existing worktree/checkout.
        if custom_path:
            wt = _os.path.abspath(_os.path.expanduser(custom_path))
            if _os.path.normcase(wt).startswith(_os.path.normcase(root) + _os.sep):
                job["state"] = "error"
                job["error"] = "Choose a folder outside the IRIS install folder."
                return
        else:
            wt = _os.path.join(root, ".iris-worktree")
        # Reuse an existing worktree; otherwise create it with a tracked process
        # so Cancel can kill the git tree instead of just marking the job.
        rc, out, _ = dev_worktree._run_git(["worktree", "list", "--porcelain"], cwd=root)
        norm_wt = _os.path.normcase(wt).replace("\\", "/")
        if rc == 0 and norm_wt in out.lower() and _os.path.isdir(wt):
            job["state"] = "done"
            job["path"] = wt
            job["branch"] = branch
            job["detail"] = "Ready"
            cfg = _load_iris_config()
            cfg["active_source_path"] = wt
            cfg.pop("active_github_repo", None)
            _save_iris_config(cfg)
            return
        job["_created_by_iris"] = not _os.path.isdir(wt)
        proc = _subprocess.Popen(
            ["git", "worktree", "add", "-B", branch, wt],
            cwd=root,
            stdout=_subprocess.PIPE,
            stderr=_subprocess.STDOUT,
            text=True,
            env=__import__("backend.github_ops", fromlist=["git_env"]).git_env(),
        )
        job["_proc"] = proc
        for line in proc.stdout or []:
            if line.strip():
                job["detail"] = line.strip()[:200]
        code = proc.wait()
        if code != 0:
            job["state"] = "error"
            job["error"] = "Could not create the isolated source."
            return
        cfg = _load_iris_config()
        cfg["active_source_path"] = wt
        cfg.pop("active_github_repo", None)
        _save_iris_config(cfg)
        job["state"] = "done"
        job["detail"] = "Ready"
        job["path"] = wt
        job["branch"] = branch
    except Exception as exc:  # noqa: BLE001 — the job must reach a terminal state
        logger.warning("[source] create job failed: %r", exc)
        job["state"] = "error"
        job["error"] = "Could not create the isolated source."


@app.post("/api/source/create", dependencies=[_require_dev])
async def api_source_create(request: dict | None = None):
    """Start an isolated worktree in the background.

    No GitHub token and no download. Worktree creation can take minutes on a
    large dirty tree, so it runs in a thread and the UI polls clone-status.
    """
    job_id = uuid.uuid4().hex[:12]
    with _clone_lock:
        _clone_jobs[job_id] = {"state": "starting", "detail": "Preparing…"}
    custom = ((request or {}).get("path") or "").strip() or None
    _threading.Thread(target=_source_create_job, args=(job_id, custom), daemon=True).start()
    return {"ok": True, "job": job_id, "state": "starting"}


@app.post("/api/source/cancel", dependencies=[_require_dev])
async def api_source_cancel(request: dict):
    """Cancel a running clone or worktree job and clean up only IRIS's folder."""
    job_id = request.get("job", "")
    with _clone_lock:
        job = _clone_jobs.get(job_id)
        proc = job.get("_proc") if job else None
    if not job:
        from fastapi import Response as FastAPIResponse

        return FastAPIResponse(
            content=json.dumps({"error": "no such job"}),
            status_code=404,
            media_type="application/json",
        )
    if proc is not None and proc.poll() is None:
        try:
            proc.kill()
        except Exception:
            pass
    job["state"] = "cancelled"
    job["detail"] = "Cancelled"
    # Only remove a folder IRIS created for this job. Never delete user files.
    path = job.get("path")
    if path and job.get("_created_by_iris"):
        import shutil

        shutil.rmtree(path, ignore_errors=True)
    return {"ok": True, "state": "cancelled"}


@app.post("/api/source/reset", dependencies=[_require_dev])
async def api_source_reset():
    """Clear the selected source; the agent returns to the IRIS install folder."""
    cfg = _load_iris_config()
    cfg.pop("active_source_path", None)
    cfg.pop("active_github_repo", None)
    _save_iris_config(cfg)
    from backend.source_root import source_info

    return {"ok": True, **source_info()}


@app.post("/api/github/ssh-keys/generate", dependencies=[_require_dev])
async def api_github_ssh_generate(request: dict):
    """Generate a new SSH key pair."""
    name = request.get("name", "").strip()
    key_type = request.get("type", "ed25519")
    if not name:
        from fastapi import Response as FastAPIResponse

        return FastAPIResponse(
            content=json.dumps({"error": "key name required"}),
            status_code=422,
            media_type="application/json",
        )
    return generate_ssh_key(name, key_type)


@app.get("/api/github/ssh-keys", dependencies=[_require_dev])
async def api_github_ssh_list():
    """List generated SSH keys."""
    return {"keys": list_ssh_keys()}


@app.post("/api/github/ssh-keys/delete", dependencies=[_require_dev])
async def api_github_ssh_delete(request: dict):
    """Delete an SSH key from the GitHub account by its numeric id."""
    try:
        key_id = int(request.get("id"))
    except (TypeError, ValueError):
        from fastapi import Response as FastAPIResponse

        return FastAPIResponse(
            content=json.dumps({"error": "numeric key id is required"}),
            status_code=422,
            media_type="application/json",
        )
    return delete_ssh_key(key_id)


# ============================================================================
# Network / Tailscale API (Domain 13.6 — Tailscale Mobile Integration)
# ============================================================================


@app.get("/api/network/status")
async def api_network_status():
    """
    Return Tailscale connection status and IRIS URLs.
    Used by the TailscalePage to show real data and QR codes.
    """
    from backend.network_ops import get_formatted_network_status

    return get_formatted_network_status()


@app.get("/api/network/qrcode")
async def api_network_qrcode(url: str):
    """
    Generate a QR code PNG for the given URL.
    Query param: url (required)
    """
    if not url:
        from fastapi import Response as FastAPIResponse

        return FastAPIResponse(
            content=json.dumps({"error": "url query param is required"}),
            status_code=422,
            media_type="application/json",
        )
    png_bytes = generate_qr_png(url)
    from fastapi import Response as FastAPIResponse

    return FastAPIResponse(content=png_bytes, media_type="image/png")


@app.post("/api/network/tailscale/start")
async def api_network_tailscale_start():
    """Start the Tailscale service so this device can join the tailnet."""
    result = start_tailscale_service()
    return {
        "started": result.get("started", False),
        "service_running": result.get("service_running", False),
        "error": result.get("error"),
        "status": get_tailscale_status(),
    }


# ============================================================================
# Model Browser API
# ============================================================================


@app.get("/api/models")
async def api_list_models():
    """List available GGUF models scanned from the configured models directory."""
    try:
        import asyncio as _asyncio

        from .agent.local_model_manager import get_local_model_manager
        from .iris_config import load_config

        mgr = get_local_model_manager()
        # scan_models() walks the models dir and parses GGUF headers — blocking
        # disk I/O that stalls the event loop (and WS heartbeats) for seconds on
        # a busy HDD, freezing the frontend dropdown + orb. Run it off the loop.
        # The frontend re-fetches this right after a model load, which is exactly
        # when the disk is busiest (session 279).
        models = await _asyncio.to_thread(mgr.scan_models)
        # REQ-10 AC2/AC3: surface the user's persisted vision fallback ladder
        # alongside the candidates it was built from, so ModelBrowserPanel can
        # seed its selection/order from the SAME fetch it already makes —
        # no extra round trip. Reading config never raises on a missing/empty
        # field (dataclass default is []), so this cannot break model listing.
        settings = {}
        try:
            from .agent.local_model_manager import CUSTOM_PARAM_KEYS
            inference = (await _asyncio.to_thread(load_config)).inference
            ladder = inference.vision_fallback_ladder or []
            settings = {"profile": inference.local_model_profile,
                        "custom_params": {k: v for k, v in inference.local_model_custom_params.items()
                                          if k in CUSTOM_PARAM_KEYS}}
        except Exception:
            ladder = []
        return {
            "models": models,
            "models_dir": str(mgr.effective_models_dir),
            **settings,
            "vision_fallback_ladder": ladder,
        }
    except Exception as e:
        from fastapi.responses import JSONResponse
        import traceback

        return JSONResponse(
            status_code=500,
            content={"error": str(e), "traceback": traceback.format_exc()},
        )


@app.get("/api/inference/state")
async def api_inference_state():
    """Return the live provider registry + role bindings.

    Single source of truth for the frontend's provider/role selection UI.
    Mirrors the unified status-snapshot pattern (replaces ad-hoc FE polling).
    """
    try:
        from backend.agent.inference.snapshot import build_inference_snapshot

        # Read the live provider registry + role bindings WITHOUT constructing
        # a kernel.  get_agent_kernel(conversation_id="default") builds a full
        # AgentKernel when absent (measured 71.81s cold), which made this
        # endpoint time out on page loads racing backend startup — the exact
        # cause of the "provider card empty until refresh" bug (root-caused
        # 2026-08-12, pin_05511443f03b).  peek_active_kernel returns None when
        # no kernel exists yet; build_inference_snapshot(None) still returns
        # the FULL key set (empty providers, static provider_presets +
        # model_catalog), so the dropdown populates even before the first WS
        # session.  The process-wide provider registry (router.py) is shared,
        # so providers registered by ANY session are always visible here.
        from backend.agent.agent_kernel import peek_active_kernel

        kernel = peek_active_kernel("session_iris")
        router = getattr(kernel, "_router", None) if kernel else None
        return build_inference_snapshot(router)
    except Exception as e:
        from fastapi.responses import JSONResponse
        import traceback

        return JSONResponse(
            status_code=500,
            content={"error": str(e), "traceback": traceback.format_exc()},
        )


# NOTE (2026-08-17): this endpoint has NO callers in the tree — the frontend
# loads over the WebSocket `load_local_model` path, which is the only one that
# also wires the kernel to the iris_local provider and registers it in the
# InferenceRouter. A model loaded through HERE is resident in VRAM but invisible
# to the Brain/Tool dropdowns and unreachable by inference.
#
# It is kept because test_local_model_load.py pins its behaviour
# (test_api_load_model_reports_error_on_failed_load /
# ..._reports_ok_on_successful_load) — those tests exist because of a real
# "false loaded" regression. Removing the endpoint means removing its tests,
# which is a deliberate decision to make explicitly, not a side effect of a
# cleanup. Do not delete one without the other.
@app.post("/api/models/load")
async def api_load_model(body: dict):
    """Load a GGUF model. Body: { path, profile? }
    Blocks until loaded; progress is broadcast via WebSocket model_load_progress events.
    """
    from .agent.local_model_manager import get_local_model_manager
    from backend.ws_manager import get_websocket_manager

    mgr = get_local_model_manager()
    ws = get_websocket_manager()
    model_path = (body.get("path") or "").strip()
    if not model_path:
        return {"status": "error", "message": "No model path provided"}
    profile = body.get("profile", "balanced")

    async def _progress_cb(event: dict):
        """Broadcast load progress to all connected WebSocket clients."""
        try:
            await ws.broadcast(
                {
                    "type": "model_load_progress",
                    "percent": event.get("pct", 0),
                    "message": event.get("msg", ""),
                    "phase": event.get("phase", ""),
                }
            )
        except Exception:
            pass

    try:
        ok = await mgr.load_model(model_path, profile=profile, progress_cb=_progress_cb)
        if not ok:
            # load_model() returned False → the model did NOT actually load.
            # Do NOT report success — the frontend must not show "loaded".
            await ws.broadcast(
                {
                    "type": "model_load_progress",
                    "percent": 100,
                    "message": "Load failed — model not loaded",
                    "phase": "error",
                }
            )
            return {"status": "error", "message": "Model failed to load"}
        # Signal completion only on a genuine successful load.
        await ws.broadcast(
            {
                "type": "model_load_progress",
                "percent": 100,
                "message": f"Model loaded ({profile})",
                "phase": "done",
            }
        )
        return {"status": "ok", "message": f"Model loaded (profile={profile})"}
    except Exception as e:
        await ws.broadcast(
            {
                "type": "model_load_progress",
                "percent": 100,
                "message": f"Error: {e}",
                "phase": "error",
            }
        )
        return {"status": "error", "message": str(e)}


@app.post("/api/models/unload")
async def api_unload_model():
    """Unload the currently loaded GGUF model."""
    from .agent.local_model_manager import get_local_model_manager

    mgr = get_local_model_manager()
    try:
        await mgr.unload_model()
        return {"status": "ok", "message": "Model unloaded"}
    except Exception as e:
        return {"status": "error", "message": str(e)}


# ============================================================================
# Hugging Face Hub bridge (cli-workspace-unification T10 / REQ-9)
# Search + streamed 1-click downloads into the scanned models/ directory.
# Error-handling contract (design.md): cancel/fail deletes the partial file;
# unsafe filenames are rejected (path-traversal guard); upstream failures are
# surfaced, never fabricated; a missing token degrades to public search.
# ============================================================================

_HF_API_BASE = "https://huggingface.co/api/models"
_HF_RESOLVE_BASE = "https://huggingface.co"
# Bounded registry of in-flight downloads (quality check: bounded footprint).
_HF_DOWNLOAD_JOBS: dict = {}
_HF_MAX_CONCURRENT_DOWNLOADS = 3


def _hf_headers() -> dict:
    """User-agent always; Authorization only when a token is configured.
    Token-absent degrades to public search (gated repos marked unavailable)."""
    import os as _os

    headers = {"user-agent": "IRIS-Voice/1.0 (+local-model-manager)"}
    token = _os.environ.get("HF_TOKEN") or _os.environ.get("HUGGING_FACE_HUB_TOKEN")
    if token:
        headers["authorization"] = f"Bearer {token}"
    return headers


def _sanitize_hf_filename(name: str) -> str:
    """REQ-9 AC7 path-traversal guard: a remote filename containing path
    separators, '..' or non-asset characters is REJECTED before anything is
    written under models/. Only .gguf weight files are accepted."""
    import re as _re

    if not name or not isinstance(name, str):
        raise HTTPException(status_code=400, detail="missing filename")
    name = name.strip()
    if "/" in name or "\\" in name or ".." in name:
        raise HTTPException(status_code=400, detail=f"unsafe filename: {name!r}")
    if not _re.fullmatch(r"[A-Za-z0-9._\- ]+", name):
        raise HTTPException(status_code=400, detail=f"unsafe filename: {name!r}")
    if not name.lower().endswith(".gguf"):
        raise HTTPException(status_code=400, detail=f"only .gguf files are downloadable, got: {name!r}")
    return name


# ── Hugging Face discovery without a search (owner, 2026-12-01: "show a list of newest models by the popular labs
# without a search and also recommended ones based on the device scan") ──────────────────────────────────────────
# Labs and the quantizers that publish their models as GGUF (the only weights IRIS runs locally).
# (bartowski converts nearly every community fine-tune: popular in "recommended", noise in "newest", so not listed)
_HF_LABS = ("Qwen", "google", "microsoft", "mistralai", "ggml-org", "unsloth", "lmstudio-community")
# Below this a quant answers badly however well it fits (IQ1/IQ2/Q3 of a big model); IQ4_XS is the floor we recommend.
_HF_MIN_BITS = 4.25
# Chat models only (text, or text + images): IRIS cannot chat with speech, TTS or embedding weights.
_HF_CHAT_TAGS = {"text-generation", "image-text-to-text", "", None}
# "gguf" = the Hub's own read of the GGUF header: exact TOTAL parameters, architecture, context length (2026-12-06:
# the name-only guess left most rows without a size, so the size filters hid them).
_HF_EXPAND = ("siblings", "downloads", "likes", "gated", "createdAt", "pipeline_tag", "gguf")
# Mixture-of-experts architectures (llama.cpp arch names). Only the ACTIVE experts run per token, so an MoE model is
# much faster than its size suggests, and its experts can sit in system RAM (llama.cpp --n-cpu-moe).
_HF_MOE_ARCHS = ("moe", "gpt-oss", "deepseek2", "deepseek3", "llama4", "dots1", "bailing", "hunyuan", "ernie4_5",
                 "qwen3next", "grovemoe", "lfm2moe", "smallthinker", "glm4moe", "minimax", "kimi")
# Active parameters (billions) of MoE families whose names do not say "A3B"
_HF_ACTIVE_B = {"gpt-oss-20b": 3.6, "gpt-oss-120b": 5.1, "mixtral-8x7b": 12.9, "mixtral-8x22b": 39.0}
_HF_SORTS = {"downloads": "downloads", "newest": "createdAt", "likes": "likes"}
# Bits per weight of the common GGUF quants (llama.cpp's own table, rounded): size ~ params(B) * bits / 8 GB.
_HF_QUANT_BITS = (
    ("IQ1_S", 1.6), ("IQ1_M", 1.8), ("IQ2_XXS", 2.1), ("IQ2_XS", 2.3), ("IQ2_S", 2.5), ("IQ2_M", 2.7), ("Q2_K", 2.6),
    ("IQ3_XXS", 3.1), ("IQ3_XS", 3.3), ("IQ3_S", 3.4), ("IQ3_M", 3.7), ("Q3_K_S", 3.5), ("Q3_K_M", 3.9),
    ("Q3_K_L", 4.3), ("IQ4_XS", 4.25), ("IQ4_NL", 4.5), ("Q4_0", 4.5), ("Q4_1", 5.0), ("Q4_K_S", 4.6),
    ("Q4_K_M", 4.85), ("Q5_0", 5.5), ("Q5_1", 6.0), ("Q5_K_S", 5.5), ("Q5_K_M", 5.7), ("Q6_K", 6.6),
    ("Q8_0", 8.5), ("BF16", 16.0), ("F16", 16.0), ("F32", 32.0),
    # unsloth's dynamic quants (UD-*_XL) and OpenAI's MXFP4 (gpt-oss): approximate averages
    ("Q2_K_XL", 3.2), ("Q3_K_XL", 4.5), ("Q4_K_XL", 5.0), ("Q5_K_XL", 6.0), ("Q6_K_XL", 7.0), ("Q8_K_XL", 9.0),
    ("MXFP4", 4.25),
)
_HF_CONTEXT_GB = 1.0          # room for the context (KV cache) and buffers beside the weights
_HF_DISCOVER_TTL_S = 3600.0   # one Hub read per hour at most (the panel opens often)
_hf_discover_cache: dict = {}


def _hf_params_b(repo_id: str) -> float | None:
    """Parameter count in billions from the repo name ("Llama-3.2-3B-Instruct" -> 3.0, "Qwen3-30B-A3B" -> 30.0:
    the TOTAL count, which is what the file holds). None when the name does not say."""
    import re as _re

    m = _re.search(r"(?<![A-Za-z0-9.])(\d+(?:\.\d+)?)\s*[Bb](?![A-Za-z])", repo_id.split("/")[-1].replace("_", "-"))
    if not m:
        return None
    v = float(m.group(1))
    return v if 0.05 <= v <= 1000 else None


def _hf_quant_bits(filename: str) -> float | None:
    up = filename.upper()
    for tok, bits in sorted(_HF_QUANT_BITS, key=lambda t: -len(t[0])):   # longest token first (Q4_K_M before Q4_K)
        if tok in up:
            return bits
    return None


def _hf_moe(rid: str, arch: str) -> tuple[bool, float | None]:
    """(is_moe, active params in billions or None). From the GGUF architecture, else the name ("30B-A3B", "8x7B")."""
    import re as _re

    name = rid.split("/")[-1].lower().replace("_", "-")
    a = (arch or "").lower()
    m = _re.search(r"(?<![a-z0-9])a(\d+(?:\.\d+)?)b(?![a-z])", name)
    active = float(m.group(1)) if m else None
    if active is None:
        for key, val in _HF_ACTIVE_B.items():
            if key in name:
                active = val
                break
    is_moe = bool(m) or active is not None or any(t in a for t in _HF_MOE_ARCHS) or bool(_re.search(r"\d+x\d+(\.\d+)?[bm]", name))
    return is_moe, active


def _hf_rows(repos: list) -> list:
    """The panel's row: repo facts + exact TOTAL params (the Hub's GGUF header read, else the name) + MoE facts + one
    entry per QUANT: a split model (`-00001-of-00003`) is one entry with all its parts, a file in a sub-folder
    (unsloth's big quants) is downloadable too. Each entry carries bits and the estimated size; real sizes are filled
    by `_hf_fill_sizes` where the Hub listed none. The panel filters and picks the fitting quant from these itself."""
    rows = []
    for repo in repos or []:
        rid = repo.get("id", "")
        meta = repo.get("gguf") if isinstance(repo.get("gguf"), dict) else {}
        total = meta.get("total")
        params = round(total / 1e9, 2) if isinstance(total, (int, float)) and total > 0 else _hf_params_b(rid)
        arch = str(meta.get("architecture") or "")
        is_moe, active = _hf_moe(rid, arch)
        names = [(str(x.get("rfilename", "")), x.get("size")) for x in (repo.get("siblings") or [])
                 if str(x.get("rfilename", "")).lower().endswith(".gguf")]
        files = _hf_group_files(names, params)
        rows.append({
            "repo_id": rid,
            "author": rid.split("/")[0] if "/" in rid else "",
            "likes": repo.get("likes", 0),
            "downloads": repo.get("downloads", 0),
            "gated": bool(repo.get("gated")),
            "created_at": repo.get("createdAt") or "",
            "pipeline_tag": repo.get("pipeline_tag"),
            "params_b": params,
            "architecture": arch or None,
            "context_length": meta.get("context_length"),
            "is_moe": is_moe,
            "active_params_b": active,
            "has_vision": any(f.get("projector") for f in files) or repo.get("pipeline_tag") == "image-text-to-text",
            "gguf_files": files,
        })
    return rows


def _hf_group_files(names: list, params) -> list:
    """[(remote path, size)] -> one entry per loadable quant (split parts grouped) + projectors, in Hub order."""
    import re as _re

    groups: dict = {}
    order = []
    for name, size in names:
        key = _re.sub(r"-\d{5}-of-\d{5}(?=\.gguf$)", "", name, flags=_re.IGNORECASE)
        if key not in groups:
            groups[key] = []
            order.append(key)
        groups[key].append((name, size))
    out = []
    for key in order:
        parts = sorted(groups[key])
        out.append(_hf_file(parts[0][0], [p[0] for p in parts], [p[1] for p in parts], params))
    return out


def _hf_file(name: str, parts: list, sizes: list, params) -> dict:
    """One quant: bits per weight, the real size when every part has one, else the estimate (params x bits / 8).
    `single` = loadable weights (a projector is not); `projector` = a vision projector (mmproj)."""
    bits = _hf_quant_bits(name.split("/")[-1]) or _hf_quant_bits(name)
    projector = "mmproj" in name.lower()
    # "mtp-<model>.gguf" / "dspark-<model>.gguf" / "draft-...": a draft head for speculative decoding, loaded beside
    # its model, never alone (a 2 GB dspark file was offered as "fits GPU" for a 1T model, 2026-12-06)
    _base = name.split("/")[-1].lower()
    draft = _base.startswith(("mtp-", "dspark-", "draft-")) or "-draft" in _base
    known = all(isinstance(x, (int, float)) and x > 0 for x in sizes)
    entry = {"filename": name, "size": int(sum(sizes)) if known else None, "bits": bits,
             "est_gb": round(params * bits / 8.0, 1) if (params and bits and not projector) else None,
             "single": not (projector or draft), "projector": projector, "draft": draft}
    if len(parts) > 1:
        entry["parts"] = parts
    return entry


# ── MoE from the GGUF header (2026-12-06: "inkling2_loop" is MoE, but neither its architecture name nor its model
# name says so). The header's `<arch>.expert_count` is the truth; it is read ONCE per architecture with a ranged GET
# of the first megabytes of one file, and the answer is remembered for every repo of that architecture.
_HF_ARCH_MOE: dict = {}          # architecture -> {"is_moe", "expert_count", "expert_used_count"}
_HF_ARCH_MOE_MAX = 512           # bounded: a few hundred architectures exist
_GGUF_HEAD_BYTES = 4 * 1024 * 1024


def _gguf_expert_keys(buf: bytes) -> dict | None:
    """Parse GGUF metadata from the first bytes of a file until the expert keys or the tokenizer section; None when
    the bytes are not GGUF or end before an answer. Arrays are skipped, never materialized."""
    import struct

    if len(buf) < 24 or buf[:4] != b"GGUF":
        return None
    pos = 4
    version = struct.unpack_from("<I", buf, pos)[0]
    pos += 4
    if version < 2:
        return None
    pos += 8                                   # tensor count
    kv_count = struct.unpack_from("<Q", buf, pos)[0]
    pos += 8
    sizes = {0: 1, 1: 1, 2: 2, 3: 2, 4: 4, 5: 4, 6: 4, 7: 1, 10: 8, 11: 8, 12: 8}
    found: dict = {}

    def read_str(p):
        n = struct.unpack_from("<Q", buf, p)[0]
        return buf[p + 8:p + 8 + n].decode("utf-8", "replace"), p + 8 + n

    try:
        for _ in range(min(kv_count, 4096)):
            key, pos = read_str(pos)
            vtype = struct.unpack_from("<I", buf, pos)[0]
            pos += 4
            if key.startswith("tokenizer."):
                break                              # the expert keys come before the (large) tokenizer section
            if vtype == 8:
                _, pos = read_str(pos)
            elif vtype == 9:
                etype = struct.unpack_from("<I", buf, pos)[0]
                count = struct.unpack_from("<Q", buf, pos + 4)[0]
                pos += 12
                if etype == 8:
                    for _i in range(count):
                        _, pos = read_str(pos)
                else:
                    pos += sizes.get(etype, 0) * count
            else:
                size = sizes.get(vtype)
                if size is None:
                    return None
                if key.rsplit(".", 1)[-1] in ("expert_count", "expert_used_count", "block_count", "embedding_length",
                                              "expert_feed_forward_length"):
                    fmt = {1: "<B", 2: "<H", 4: "<I", 8: "<Q"}[size] if vtype in (0, 2, 4, 10) else {1: "<b", 2: "<h", 4: "<i", 8: "<q"}.get(size, "<I")
                    found[key.rsplit(".", 1)[-1]] = int(struct.unpack_from(fmt, buf, pos)[0])
                pos += size
    except (struct.error, KeyError, IndexError):
        if not found:
            return None
    count = found.get("expert_count", 0)
    used = found.get("expert_used_count") or None
    # Weights NOT read per token: the idle experts' gate/up/down matrices (3 x embedding x expert ffn) in every layer.
    idle = None
    if count > 1 and used and all(found.get(k) for k in ("block_count", "embedding_length", "expert_feed_forward_length")):
        idle = (count - used) * 3 * found["embedding_length"] * found["expert_feed_forward_length"] * found["block_count"]
    return {"is_moe": count > 1, "expert_count": count or None, "expert_used_count": used, "idle_params": idle}


async def _hf_fill_moe(client, rows: list, budget_s: float = 6.0) -> None:
    """Rows whose architecture has no known MoE answer get one: one ranged header read per architecture, bounded
    (4 at a time, one time budget). Known answers are applied to every row of that architecture."""
    import asyncio as _aio

    todo: dict = {}
    for r in rows:
        arch = r.get("architecture")
        if not arch or arch in _HF_ARCH_MOE or r.get("gated"):
            continue
        f = next((f for f in r["gguf_files"] if f.get("single") and not f.get("parts") and "/" not in f["filename"]), None)
        if f and arch not in todo:
            todo[arch] = (r["repo_id"], f["filename"])
    gate = _aio.Semaphore(4)

    async def _one(arch, repo, filename):
        async with gate:
            try:
                resp = await client.get(f"{_HF_RESOLVE_BASE}/{repo}/resolve/main/{filename}",
                                        headers={**_hf_headers(), "Range": f"bytes=0-{_GGUF_HEAD_BYTES - 1}"})
                if resp.status_code not in (200, 206):
                    return
                ans = _gguf_expert_keys(resp.content[:_GGUF_HEAD_BYTES])
            except Exception as e:  # noqa: BLE001 - the row keeps the name/architecture answer; logged
                logger.info(f"[hf_moe] {repo}: header not read ({e!r})")
                return
            if ans is not None and len(_HF_ARCH_MOE) < _HF_ARCH_MOE_MAX:
                _HF_ARCH_MOE[arch] = ans

    if todo:
        try:
            await _aio.wait_for(_aio.gather(*[_one(a, r, f) for a, (r, f) in todo.items()]), timeout=budget_s)
        except _aio.TimeoutError:
            logger.info(f"[hf_moe] header budget {budget_s}s spent; {len(todo)} architectures, some unknown")
    for r in rows:
        ans = _HF_ARCH_MOE.get(r.get("architecture") or "")
        if ans and ans["is_moe"]:
            r["is_moe"] = True
            r["expert_count"] = ans["expert_count"]
            r["expert_used_count"] = ans["expert_used_count"]
            if not r.get("active_params_b") and ans.get("idle_params") and r.get("params_b"):
                active = r["params_b"] - ans["idle_params"] / 1e9
                if 0 < active < r["params_b"]:
                    r["active_params_b"] = round(active, 1)


async def _hf_fill_sizes(client, rows: list, budget_s: float = 8.0) -> None:
    """Real file sizes from each repo's file tree, for rows the list sent without sizes. Bounded: 8 repos at a time,
    one overall time budget; a repo that does not answer keeps its estimates (marked "~" in the panel)."""
    import asyncio as _aio

    need = [r for r in rows if any(f.get("size") is None for f in r["gguf_files"])]
    if not need:
        return
    gate = _aio.Semaphore(8)

    async def _one(row):
        async with gate:
            try:
                resp = await client.get(f"{_HF_API_BASE}/{row['repo_id']}/tree/main", params={"recursive": "true"},
                                        headers=_hf_headers())
                tree = resp.json() if resp.status_code == 200 else []
            except Exception as e:  # noqa: BLE001 - estimates stay; counted in the log
                logger.info(f"[hf_sizes] {row['repo_id']}: no file sizes ({e!r})")
                return
            if not isinstance(tree, list):
                return
            sizes = {t.get("path"): t.get("size") for t in tree if isinstance(t, dict)}
            for f in row["gguf_files"]:
                parts = f.get("parts") or [f["filename"]]
                got = [sizes.get(p) for p in parts]
                if all(isinstance(x, (int, float)) and x > 0 for x in got):
                    f["size"] = int(sum(got))

    try:
        await _aio.wait_for(_aio.gather(*[_one(r) for r in need]), timeout=budget_s)
    except _aio.TimeoutError:
        logger.info(f"[hf_sizes] size budget {budget_s}s spent; {len(need)} repos, some keep estimates")


@app.get("/api/models/hf/discover")
async def api_hf_discover(refresh: bool = False):
    """No search needed: {newest: the newest GGUF repos of the main labs and GGUF publishers (one row per model),
    popular: the most downloaded GGUF chat models, device: {gpu, vram_gb, ram_gb} from the device scan}. The panel
    filters both (fits the GPU / GPU + RAM / any, chat / vision, sort, hide gated) from each file's ESTIMATED size
    (params x bits: the Hub's list sends no sizes). Cached one hour."""
    import asyncio as _aio
    import time as _time

    import httpx
    from fastapi.responses import JSONResponse

    hit = _hf_discover_cache.get("v")
    if hit and not refresh and _time.time() - hit[0] < _HF_DISCOVER_TTL_S:
        return hit[1]
    try:
        from backend.agent.local_model_manager import get_local_model_manager

        hw = await _aio.to_thread(get_local_model_manager().get_hardware_info)
    except Exception as e:  # noqa: BLE001 - no scan: the lists still come, without a fit
        logger.warning(f"[hf_discover] device scan failed: {e!r}")
        hw = {}
    vram = float(hw.get("vram_total_gb") or 0.0)
    expand = list(_HF_EXPAND)
    try:
        async with httpx.AsyncClient(timeout=20.0, follow_redirects=True) as client:
            async def _get(params):
                r = await client.get(_HF_API_BASE, params={**params, "filter": "gguf", "expand[]": expand},
                                     headers=_hf_headers())
                r.raise_for_status()
                return r.json()
            lab_lists = await _aio.gather(*[_get({"author": a, "sort": "createdAt", "direction": -1, "limit": 8})
                                            for a in _HF_LABS], return_exceptions=True)
            popular = await _get({"sort": "downloads", "direction": -1, "limit": 80})
            newest = [r for lst in lab_lists if isinstance(lst, list) for r in _hf_rows(lst) if r["pipeline_tag"] in _HF_CHAT_TAGS]
            popular_rows = [r for r in _hf_rows(popular) if r["pipeline_tag"] in _HF_CHAT_TAGS]
            await _aio.gather(_hf_fill_sizes(client, newest + popular_rows), _hf_fill_moe(client, newest + popular_rows))
    except Exception as e:  # noqa: BLE001
        return JSONResponse(status_code=502, content={"error": f"Hugging Face API unreachable: {e}"})
    # one row per MODEL: the same release comes from several publishers (ggml-org, unsloth, lmstudio-community)
    def _model_key(rid: str) -> str:
        n = rid.split("/")[-1].lower()
        return n[:-5] if n.endswith("-gguf") else n
    seen = set()
    newest = [r for r in sorted(newest, key=lambda r: r["created_at"], reverse=True)
              if not (_model_key(r["repo_id"]) in seen or seen.add(_model_key(r["repo_id"])))][:24]
    out = {
        "newest": newest,
        "popular": popular_rows,
        "device": {"gpu": hw.get("gpu_name"), "vram_gb": vram or None, "ram_gb": hw.get("ram_total_gb")},
        "labs": list(_HF_LABS),
    }
    _hf_discover_cache["v"] = (_time.time(), out)
    return out


# ── The models folder, from the Models surface (owner, 2026-12-01: "available in models surfaces not just in Agent;
# the user should be able to change the folder at any time") ────────────────────────────────────────────────────
_GGUF_LIST_MAX = 5000
_GGUF_LIST_DEPTH = 4


def _gguf_files(root) -> list:
    """Every .gguf file name under the folder (the LM Studio layout is author/repo/file; downloads land at the top),
    depth- and count-bounded. Lower-case names: the Hub panel marks a file "on disk" by its name."""
    import os as _os

    out = []
    root = str(root)
    base_depth = root.rstrip("\\/").count(_os.sep)
    for dirpath, dirnames, filenames in _os.walk(root):
        if dirpath.count(_os.sep) - base_depth >= _GGUF_LIST_DEPTH:
            dirnames[:] = []
        for f in filenames:
            if f.lower().endswith(".gguf"):
                out.append(f.lower())
                if len(out) >= _GGUF_LIST_MAX:
                    return out
    return out


def _models_folder_state() -> dict:
    import os as _os

    from backend.agent.local_model_manager import get_local_model_manager

    mgr = get_local_model_manager()
    path = mgr.effective_models_dir
    source = ("app" if getattr(mgr, "_models_dir_override", None)
              else "env" if _os.environ.get("IRIS_MODELS_DIR") else "default")
    return {"path": str(path), "source": source, "exists": path.exists(), "default": str(mgr.MODELS_DIR)}


@app.get("/api/models/folder")
async def api_models_folder():
    """The models folder (where the scan looks and where Hugging Face downloads go) and the .gguf files in it."""
    import asyncio as _aio

    st = _models_folder_state()
    st["files"] = await _aio.to_thread(_gguf_files, st["path"]) if st["exists"] else []
    return st


@app.post("/api/models/folder")
async def api_models_folder_set(body: dict):
    """Change the models folder now and keep it (the same config field the Agent card writes). {"path": ""} = the
    default. A folder that does not exist is refused."""
    import asyncio as _aio
    from pathlib import Path as _Path

    from backend.iris_config import load_config, save_config

    from backend.agent.local_model_manager import get_local_model_manager

    raw = str((body or {}).get("path") or "").strip().strip('"')
    if raw:
        p = _Path(raw).expanduser()
        if not p.is_dir():
            raise HTTPException(status_code=400, detail=f"no such folder: {raw}")
        raw = str(p.resolve())
    mgr = get_local_model_manager()
    mgr.set_models_directory(raw)

    def _persist():
        cfg = load_config()
        cfg.inference.models_directory = raw
        save_config(cfg)

    await _aio.to_thread(_persist)
    logger.info(f"[models_folder] set to {raw or '(default)'}")
    st = _models_folder_state()
    st["files"] = await _aio.to_thread(_gguf_files, st["path"]) if st["exists"] else []
    return st


@app.get("/api/models/hf/search")
async def api_hf_search(q: str = "", limit: int = 20, next: str = "", sort: str = "downloads"):
    """Search the WHOLE Hugging Face Hub for models IRIS can run locally (GGUF repos), most downloaded first.
    Returns repo title, author, likes, downloads and available .gguf quant files with sizes, plus `next`: Hugging
    Face's own next-page link (pass it back as ?next= to load more). Upstream failure -> surfaced error, no
    fabricated rows. No token is needed to search; a token only unlocks gated downloads.

    2026-12-01 (owner: "search through all the local models on hugging face"): the search was a TEXT search over every
    repo, then dropped repos without a .gguf file - a search for "llama" was mostly safetensors repos, shown as
    "no .gguf files listed". `filter=gguf` asks the Hub for GGUF repos only, and the Link header pages through all."""
    import httpx
    from fastapi.responses import JSONResponse

    try:
        if next:
            # only the Hub's own pagination link (no open proxy to any URL)
            if not next.startswith(_HF_API_BASE + "?"):
                return JSONResponse(status_code=400, content={"error": "next must be a Hugging Face models page link"})
            url, params = next, None
        else:
            url = _HF_API_BASE
            params = {
                "filter": "gguf",
                "limit": max(1, min(int(limit), 50)),
                "sort": _HF_SORTS.get(sort, "downloads"),
                "direction": -1,
                # the file list (the quant buttons) only comes back with expand; the list endpoint never sends sizes
                "expand[]": list(_HF_EXPAND),
            }
            if q.strip():
                params["search"] = q.strip()
        async with httpx.AsyncClient(timeout=20.0, follow_redirects=True) as client:
            resp = await client.get(url, params=params, headers=_hf_headers())
            if resp.status_code != 200:
                return JSONResponse(
                    status_code=502,
                    content={"error": f"Hugging Face API returned {resp.status_code}"},
                )
            results = _hf_rows(resp.json())
            import asyncio as _aio

            await _aio.gather(_hf_fill_sizes(client, results), _hf_fill_moe(client, results))
    except Exception as e:
        return JSONResponse(status_code=502, content={"error": f"Hugging Face API unreachable: {e}"})

    # the Hub pages with a Link header: <https://huggingface.co/api/models?...&cursor=...>; rel="next"
    nxt = (resp.links.get("next") or {}).get("url") or ""
    return {"results": results, "next": nxt if nxt.startswith(_HF_API_BASE + "?") else ""}


async def _hf_download_job(job_id: str, repo_id: str, filename: str, dest, job: dict,
                           remote: str | None = None, extra: dict | None = None, rescan: bool = True):
    """Stream one HF file into models/ via a .part temp file. Cancel/fail
    deletes the partial; success renames atomically and triggers an
    automatic scan_models() rescan (REQ-9 AC7/AC8).

    remote = the path in the repo when it differs from the local name (a quant
    in a sub-folder); extra = fields added to every progress frame (part i of
    n of a split model); rescan=False for all but the last part."""
    import asyncio
    import time

    import httpx
    from backend.ws_manager import get_websocket_manager

    part_path = dest.with_suffix(dest.suffix + ".part")
    ws = get_websocket_manager()

    async def _broadcast(payload: dict):
        try:
            await ws.broadcast({"type": "model:download_progress", **payload, **(extra or {})})
        except Exception:
            pass  # progress is best-effort; never kill the download for it

    last_broadcast = 0.0
    try:
        url = f"{_HF_RESOLVE_BASE}/{repo_id}/resolve/main/{remote or filename}"
        async with httpx.AsyncClient(timeout=None, follow_redirects=True) as client:
            async with client.stream("GET", url, headers=_hf_headers()) as resp:
                if resp.status_code != 200:
                    raise RuntimeError(f"HF returned {resp.status_code} for {repo_id}/{filename}")
                total = int(resp.headers.get("content-length") or 0)
                job.update(status="downloading", total=total, received=0)
                dest.parent.mkdir(parents=True, exist_ok=True)
                started = time.monotonic()
                received = 0
                with open(part_path, "wb") as fh:
                    async for chunk in resp.aiter_bytes(1 << 20):
                        if job.get("cancel"):
                            raise asyncio.CancelledError()
                        fh.write(chunk)
                        received += len(chunk)
                        now = time.monotonic()
                        if now - last_broadcast >= 0.5 or received == total:
                            elapsed = max(now - started, 1e-6)
                            last_broadcast = now
                            await _broadcast(
                                {
                                    "job_id": job_id,
                                    "filename": filename,
                                    "pct": round(received * 100.0 / total, 1) if total else 0,
                                    "speed_mb": round((received / (1024 * 1024)) / elapsed, 2),
                                    "received": received,
                                    "total": total,
                                }
                            )
        # Atomic promote — a truncated weight can never appear under its real
        # name, so a later scan can never offer it for loading.
        part_path.replace(dest)
        job.update(status="done", pct=100.0)
        await _broadcast({"job_id": job_id, "filename": filename, "pct": 100.0, "speed_mb": 0, "received": job.get("total", 0), "total": job.get("total", 0)})
        # REQ-9 AC8: automatic rescan so the model appears ready to load.
        if not rescan:
            return
        try:
            from .agent.local_model_manager import get_local_model_manager

            # scan_models() walks the models directory and parses GGUF headers
            # from multi-GB files — synchronous disk I/O. Off-loop so the
            # rescan cannot stall the heartbeat right after a large download.
            await asyncio.to_thread(get_local_model_manager().scan_models)
        except Exception as scan_err:
            logger.warning(f"[HF download] post-download rescan failed: {scan_err}")
    except asyncio.CancelledError:
        job.update(status="cancelled")
        part_path.unlink(missing_ok=True)
        await _broadcast({"job_id": job_id, "filename": filename, "pct": 0, "speed_mb": 0, "cancelled": True})
    except Exception as e:
        job.update(status="failed", error=str(e))
        # Never leave a truncated weight a later scan could offer for loading.
        part_path.unlink(missing_ok=True)
        await _broadcast({"job_id": job_id, "filename": filename, "pct": 0, "speed_mb": 0, "error": str(e)})


@app.post("/api/models/hf/download")
async def api_hf_download(body: dict = {}):
    """Start a streamed download of {repo_id, filename} into models/.
    Returns {job_id}; progress streams over WS as model:download_progress."""
    import asyncio
    import uuid
    from pathlib import Path as _Path

    from .agent.local_model_manager import get_local_model_manager

    repo_id = str(body.get("repo_id", "")).strip()
    if not repo_id or "/" not in repo_id or any(c in repo_id for c in ("..", "\\")):
        raise HTTPException(status_code=400, detail=f"unsafe repo_id: {repo_id!r}")
    # 2026-12-06: a quant may sit in a sub-folder of the repo and a big model is split into parts. The REMOTE path may
    # carry folders (each segment checked); the LOCAL name is always the bare file name through the CT-3 sanitizer.
    raw_parts = body.get("parts") or [body.get("filename", "")]
    if not isinstance(raw_parts, list) or not 1 <= len(raw_parts) <= 64:
        raise HTTPException(status_code=400, detail="parts must be a list of 1-64 file paths")
    remotes = [_safe_hf_remote_path(str(p)) for p in raw_parts]
    locals_ = [_sanitize_hf_filename(r.split("/")[-1]) for r in remotes]
    filename = locals_[0]

    active = sum(1 for j in _HF_DOWNLOAD_JOBS.values() if j.get("status") == "downloading")
    if active >= _HF_MAX_CONCURRENT_DOWNLOADS:
        raise HTTPException(status_code=429, detail="too many concurrent downloads")

    mgr = get_local_model_manager()
    models_dir = mgr.effective_models_dir.resolve()
    dests = [(models_dir / name).resolve() for name in locals_]
    # Double-guard: even a sanitized name must resolve INSIDE models/.
    if any(d.parent != models_dir for d in dests):
        raise HTTPException(status_code=400, detail="destination escapes models directory")

    job_id = uuid.uuid4().hex[:12]
    job = {"status": "queued", "repo_id": repo_id, "filename": filename, "cancel": False}
    _HF_DOWNLOAD_JOBS[job_id] = job
    # The task handle lets cancel interrupt a stalled stream or a slow connect: the flag alone is only read
    # between chunks, so a cancel there could wait forever (2026-12-06, "cancel is not consistent").
    if len(remotes) == 1:
        job["task"] = asyncio.create_task(_hf_download_job(job_id, repo_id, filename, dests[0], job, remote=remotes[0]))
    else:
        job["task"] = asyncio.create_task(_hf_download_parts(job_id, repo_id, remotes, locals_, dests, job))
    return {"job_id": job_id, "status": "queued", "filename": filename, "parts": len(remotes)}


def _safe_hf_remote_path(path: str) -> str:
    """A file path inside a Hub repo: folder segments allowed, each one plain; never '..', a backslash or a
    leading slash; .gguf only."""
    import re as _re

    path = path.strip()
    segs = path.split("/")
    if (not path or "\\" in path or path.startswith("/") or len(segs) > 4
            or any(not s or s in (".", "..") or not _re.fullmatch(r"[A-Za-z0-9._\- ]+", s) for s in segs)
            or not path.lower().endswith(".gguf")):
        raise HTTPException(status_code=400, detail=f"unsafe file path: {path!r}")
    return path


async def _hf_download_parts(job_id: str, repo_id: str, remotes: list, locals_: list, dests: list, job: dict):
    """A split model: the parts one after another under one job; every frame says part i of n, the rescan runs
    once after the last part. A failed or cancelled part removes the parts already written (no half model)."""
    n = len(remotes)
    for i, (remote, name, dest) in enumerate(zip(remotes, locals_, dests), start=1):
        try:
            await _hf_download_job(job_id, repo_id, name, dest, job, remote=remote,
                                   extra={"part": i, "parts": n}, rescan=(i == n))
        except asyncio.CancelledError:  # cancelled between two parts: the part job never saw it
            job.update(status="cancelled")
        if job.get("status") != "done":
            for d in dests[:i]:
                d.unlink(missing_ok=True)
            return


@app.post("/api/models/hf/download/cancel")
async def api_hf_download_cancel(body: dict = {}):
    """Cancel an in-flight download. The partial .part file is deleted by the
    worker — never left for a later scan to offer."""
    job_id = str(body.get("job_id", ""))
    job = _HF_DOWNLOAD_JOBS.get(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="unknown job_id")
    if job.get("status") in ("done", "cancelled", "failed"):
        return {"status": job["status"], "job_id": job_id}
    job["cancel"] = True
    task = job.get("task")
    if task is not None and not task.done():
        task.cancel()  # the worker's CancelledError path deletes the partial and broadcasts "cancelled"
    return {"status": "cancelling", "job_id": job_id}


@app.get("/api/models/hf/download/status")
async def api_hf_download_status(job_id: str = ""):
    """Poll fallback for clients that missed WS progress frames."""
    job = _HF_DOWNLOAD_JOBS.get(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="unknown job_id")
    return {k: v for k, v in job.items() if k not in ("cancel", "task")}


@app.post("/api/swarm/start")
async def api_swarm_start(body: dict = {}):
    """Start swarm mode. Body: { mode?, worker_count?, director_model? }
    Delegates to SwarmInferenceManager."""
    from .agent.swarm_inference_manager import SwarmInferenceManager
    from backend.ws_manager import get_websocket_manager

    mgr = SwarmInferenceManager()
    ws = get_websocket_manager()
    mode = body.get("mode", "local_fast")
    worker_count = int(body.get("worker_count", 2))
    director_model = body.get("director_model", "")

    try:
        await mgr.start_swarm(
            director_model=director_model,
            worker_count=worker_count,
            mode=mode,
        )
        await ws.broadcast(
            {
                "type": "swarm_status",
                "title": "Swarm Started",
                "message": f"Swarm active — {worker_count} workers ({mode})",
                "status": "active",
            }
        )
        return {
            "status": "ok",
            "message": f"Swarm started (mode={mode}, workers={worker_count})",
            "status_payload": mgr.get_status(),
        }
    except Exception as e:
        import traceback

        return {
            "status": "error",
            "message": str(e),
            "traceback": traceback.format_exc(),
        }


@app.post("/api/swarm/stop")
async def api_swarm_stop():
    """Stop swarm mode and kill all worker processes."""
    from .agent.swarm_inference_manager import SwarmInferenceManager
    from backend.ws_manager import get_websocket_manager

    mgr = SwarmInferenceManager()
    ws = get_websocket_manager()
    try:
        mgr.stop_swarm()
        await ws.broadcast(
            {
                "type": "swarm_status",
                "title": "Swarm Stopped",
                "message": "All swarm workers terminated",
                "status": "inactive",
            }
        )
        return {"status": "ok", "message": "Swarm stopped"}
    except Exception as e:
        return {"status": "error", "message": str(e)}


@app.get("/api/swarm/status")
async def api_swarm_status():
    """Get current swarm status and configuration."""
    from .agent.swarm_inference_manager import SwarmInferenceManager

    mgr = SwarmInferenceManager()
    try:
        status = mgr.get_status()
        return {"status": "ok", "payload": status}
    except Exception as e:
        return {"status": "error", "message": str(e)}


# ── Config Save (HTTP fallback for APPLY button when WebSocket unavailable) ─
# ── Gate 3 T11 (REQ-6): terminal command history persistence ────────────────
# Per-conversation, backend-backed (NOT localStorage — REQ-6 AC2: the Tauri
# webview's localStorage is per-webview and cleared on some reinstall paths).
_TERMINAL_HISTORY_DIR = os.path.join(os.path.dirname(__file__), "data", "terminal_history")
_TERMINAL_HISTORY_BOUND = 200


def _terminal_history_path(conversation_id: str) -> str:
    safe = "".join(c for c in conversation_id if c.isalnum() or c in "-_")[:80]
    if not safe:
        raise HTTPException(status_code=400, detail="bad conversation_id")
    return os.path.join(_TERMINAL_HISTORY_DIR, f"{safe}.json")


@app.get("/api/terminal/history")
async def api_terminal_history_get(conversation_id: str):
    path = _terminal_history_path(conversation_id)
    try:
        import json as _json
        with open(path, "r", encoding="utf-8") as fh:
            return {"history": _json.load(fh)}
    except FileNotFoundError:
        return {"history": []}
    except Exception as exc:
        logger.warning("[terminal-history] read failed: %s", exc)
        return {"history": []}


@app.post("/api/terminal/history")
async def api_terminal_history_post(body: dict = {}):
    conversation_id = str(body.get("conversation_id", ""))
    history = body.get("history")
    if not conversation_id or not isinstance(history, list):
        return {"status": "error", "message": "conversation_id and history[] required"}
    history = [str(h)[:500] for h in history][-_TERMINAL_HISTORY_BOUND:]
    try:
        import json as _json

        os.makedirs(_TERMINAL_HISTORY_DIR, exist_ok=True)
        tmp = _terminal_history_path(conversation_id) + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            _json.dump(history, fh)
        os.replace(tmp, _terminal_history_path(conversation_id))
        return {"status": "ok"}
    except Exception as exc:
        logger.warning("[terminal-history] write failed: %s", exc)
        return {"status": "error", "message": str(exc)}


@app.post("/api/config/save")
async def api_config_save(body: dict = {}):
    """Save section card values to config.

    Body: { section_id: str, card_id: str, values: dict }

    This is the HTTP fallback for the APPLY button — used when WebSocket
    is disconnected or unavailable. Delegates to the same handler logic
    as the WebSocket confirm_card handler.
    """
    try:
        from backend.iris_config import load_config, save_config

        section_id = body.get("section_id", "")
        values = body.get("values", {})

        if not section_id or not values:
            return {"status": "error", "message": "section_id and values required"}

        cfg = load_config()

        # ── model_selection ───────────────────────────────────────────────
        if section_id == "model_selection":
            # IMPORTANT: frontend sends "model_provider", NOT "provider".
            # Check both to match the WS confirm_card handler in iris_gateway.py.
            provider = values.get("model_provider") or values.get("provider")
            if provider:
                cfg.inference.provider = provider
                # Derive api_base_url from provider — MUST override any stale
                # "api_base_url" that the frontend may have cached from a
                # previous provider selection (e.g. Cohere URL when provider
                # is now Cerebras). This matches the logic in the WS
                # confirm_card handler (iris_gateway.py line 1112).
                _provider_endpoints = {
                    "opencodego": "https://opencode.ai/zen/go/v1",
                    "cerebras": "https://api.cerebras.ai/v1",
                    "cohere": "https://api.cohere.ai/compatibility/v1",
                    "clinepass": "https://api.cline.bot/api/v1",
                    "chutes": "https://api.chutes.ai/v1",
                    "deepseek": "https://api.deepseek.com/beta",
                    "anthropic": "https://api.anthropic.com/v1",
                }
                if provider in _provider_endpoints:
                    cfg.inference.api_base_url = _provider_endpoints[provider]
            elif "api_base_url" in values:
                # Only use raw api_base_url from frontend if no provider was
                # specified (for custom/unknown endpoints).
                cfg.inference.api_base_url = values["api_base_url"]
            if "reasoning_model" in values:
                cfg.inference.reasoning_model = values["reasoning_model"]
            if "tool_execution_model" in values:
                cfg.inference.tool_execution_model = values["tool_execution_model"]
            if "lm_studio_url" in values:
                cfg.inference.lm_studio_url = values["lm_studio_url"]
            if "ollama_url" in values:
                cfg.inference.ollama_url = values["ollama_url"]
            # API keys NEVER persist in the config file. The kernel's fallback
            # (agent_kernel._resolve_effective_key) reads cfg.inference.api_key
            # and serves it to any provider whose id matches
            # cfg.inference.provider, so a stale value here cross-contaminates
            # providers (the recurring cerebras-key-sent-to-cohere 401). Route
            # the key to the OS keyring — the same store set_model_selection
            # uses — and clear the legacy field so the fallback can never serve
            # an outdated credential.
            if "api_key" in values:
                # Empty submission = the password field was blank (the
                # frontend never echoes the stored key) — NOT a delete. A
                # missing key must never clear the keyring's copy (same rule
                # as the WS confirm_card path): dashboard auto-saves were
                # blanking live credentials on every wing open.
                if provider and values["api_key"]:
                    from backend.agent.inference.keyring import set_secret

                    set_secret(provider, values["api_key"])
                cfg.inference.api_key = ""

        # ── inference_mode ───────────────────────────────────────────────
        elif section_id == "inference_mode":
            if "thinking_style" in values:
                cfg.inference.thinking_style = values["thinking_style"]
            if "response_length" in values:
                cfg.inference.response_length = values["response_length"]
            if "reasoning_effort" in values:
                cfg.inference.reasoning_effort = values["reasoning_effort"]
            if "tool_mode" in values:
                cfg.inference.tool_mode = values["tool_mode"]

        # ── local_model ───────────────────────────────────────────────────
        elif section_id == "local_model":
            path = values.get("local_model_path", "")
            profile = values.get("local_model_profile") or cfg.inference.local_model_profile
            ctx = int(values.get("local_model_ctx", cfg.inference.local_model_ctx))
            gpu = int(values.get("local_model_gpu_layers", cfg.inference.local_model_gpu_layers))
            md = values.get("models_directory", "").strip()

            if path:
                cfg.inference.local_model_path = path
            cfg.inference.local_model_profile = profile
            cfg.inference.local_model_ctx = ctx
            cfg.inference.local_model_gpu_layers = gpu
            if isinstance(values.get("local_model_custom_params"), dict):
                from backend.agent.local_model_manager import CUSTOM_PARAM_KEYS
                cfg.inference.local_model_custom_params = {
                    k: v for k, v in values["local_model_custom_params"].items()
                    if k in CUSTOM_PARAM_KEYS
                }
            if md:
                cfg.inference.models_directory = md

        # ── swarm_setup ──────────────────────────────────────────────────
        elif section_id == "swarm_setup":
            swarm_on = bool(values.get("swarm_enabled", False))
            mode = values.get("swarm_mode", "local_fast")
            worker_ctx = int(values.get("worker_context", 2048))
            worker_count = int(values.get("worker_count", 2))
            md = values.get("models_directory", "").strip()

            cfg.inference.swarm_enabled = swarm_on
            cfg.inference.swarm_mode = mode
            cfg.inference.worker_context = str(worker_ctx)
            cfg.inference.swarm_worker_count = worker_count
            if md:
                cfg.inference.models_directory = md

        # ── identity ─────────────────────────────────────────────────────
        elif section_id == "identity":
            if "agent_name" in values:
                cfg.system.agent_name = values["agent_name"]
            if "system_prompt" in values:
                cfg.system.system_prompt = values["system_prompt"]

        # ── memory ───────────────────────────────────────────────────────
        elif section_id == "memory":
            if "memory_count" in values:
                cfg.memory.max_memories = int(values["memory_count"])

        # ── field_values persistence (ALL sections) ──────────────────────
        # The dashboard's unmount save (the reliable close-path) POSTs here
        # for every populated section. Persist the raw form values so they
        # survive frontend remounts / page reloads — this mirrors the WS
        # update_field / confirm_card path (save_field_values in iris_config).
        # Without this, only cfg.inference.* (model_selection etc.) was saved
        # and every other section's settings were silently dropped on close.
        try:
            _base = dict(cfg.field_values or {})
            _base[section_id] = values
            cfg.field_values = _base
        except Exception as _fv_err:
            logger.warning(f"[Config] Failed to persist field_values for {section_id}: {_fv_err}")

        save_config(cfg)
        return {"status": "ok", "section": section_id}

    except Exception as e:
        import traceback

        return {
            "status": "error",
            "message": str(e),
            "traceback": traceback.format_exc(),
        }


# ============================================================================
# Conversation Sync API (Domain 13.8 — Cross-device chat history)
# ============================================================================

from backend.conversation_store import (
    create_conversation,
    get_conversations,
    get_conversation,
    add_message,
    delete_conversation,
    update_conversation_title,
    toggle_pin_conversation,
    truncate_conversation,
)


@app.get("/api/conversations")
async def api_conversations():
    """List all conversations (most recent first)."""
    return {"conversations": get_conversations()}


@app.post("/api/conversations")
async def api_create_conversation(request: dict):
    """Create a new conversation."""
    title = request.get("title", "").strip()
    return create_conversation(title=title)


@app.get("/api/conversations/{conversation_id}")
async def api_get_conversation(conversation_id: str):
    """Get a conversation with all its messages."""
    conv = get_conversation(conversation_id)
    if not conv:
        from fastapi import Response as FastAPIResponse

        return FastAPIResponse(
            content=json.dumps({"error": "Conversation not found"}),
            status_code=404,
            media_type="application/json",
        )
    return conv


@app.post("/api/conversations/{conversation_id}/messages")
async def api_add_message(conversation_id: str, request: dict):
    """Append a message to a conversation."""
    text = request.get("text", "").strip()
    # Accept either `role` (canonical, matches add_message()) or `sender` (legacy alias).
    role = request.get("role") or request.get("sender") or ""
    if not text or role not in ("user", "assistant", "error"):
        from fastapi import Response as FastAPIResponse

        return FastAPIResponse(
            content=json.dumps({"error": "text and valid sender required"}),
            status_code=422,
            media_type="application/json",
        )
    return add_message(
        conversation_id,
        role=role,
        text=text,
        thinking=request.get("thinking", ""),
        feedback=request.get("feedback"),
    )


@app.get("/api/documents/{document_id}/image")
async def api_document_image(document_id: str):
    """Serve a document's binary body (a screenshot) for the chat card's <img>.

    Addressed by the document's OWN id, never by a filename or a path: there is
    nothing here to traverse, and the image cannot be requested independently of
    a document that exists. Its lifetime is the document's — the store's
    eviction drops the blob with the row — so a served image can never outlive
    the card that shows it.

    A missing blob is an explicit 404, never a placeholder image: a screenshot
    that failed to store must be VISIBLY missing rather than silently blank,
    which is the failure mode this codebase keeps reproducing.
    """
    from fastapi.responses import Response as _Response

    try:
        from backend.agent.agent_kernel import get_active_kernel
        from backend.agent.document_store import DocumentDataStore

        kernel = get_active_kernel("session_iris")
        store = (
            DocumentDataStore.get_for(kernel._memory_interface)
            if kernel is not None
            else None
        )
        blob = store.get_blob(document_id) if store is not None else None
    except Exception as exc:  # noqa: BLE001 — a lookup failure is a 404, not a 500
        logger.warning("[api] document image lookup failed id=%s: %s", document_id, exc)
        blob = None

    if not blob:
        raise HTTPException(status_code=404, detail="image unavailable")

    return _Response(
        content=blob["data"],
        media_type=blob.get("mime") or "image/png",
        headers={
            # Immutable: a document id addresses exactly one set of bytes for
            # its whole life, so re-fetching on every render is pure waste.
            "Cache-Control": "private, max-age=86400, immutable",
            # The bytes are a rendered web page. Refuse to let a browser
            # re-interpret them as anything but the declared image type.
            "X-Content-Type-Options": "nosniff",
        },
    )


@app.delete("/api/conversations/{conversation_id}")
async def api_delete_conversation(conversation_id: str):
    """Delete a conversation and all its messages."""
    deleted = delete_conversation(conversation_id)
    return {"deleted": deleted}


@app.patch("/api/conversations/{conversation_id}")
async def api_patch_conversation(conversation_id: str, request: dict):
    """Update title or toggle pin."""
    if "title" in request:
        update_conversation_title(conversation_id, request["title"])
    if "toggle_pin" in request and request["toggle_pin"]:
        toggle_pin_conversation(conversation_id)
    conv = get_conversation(conversation_id)
    return conv or {"error": "not found"}


@app.post("/api/conversations/{conversation_id}/truncate")
async def api_truncate_conversation(conversation_id: str, request: dict):
    """Delete all messages after `keep_until_message_id`."""
    keep_until = request.get("keep_until_message_id", "")
    if not keep_until:
        return {"error": "keep_until_message_id is required"}, 400
    try:
        result = truncate_conversation(conversation_id, keep_until)
        return result
    except ValueError as e:
        return {"error": str(e)}, 404


# ============================================================================
# Wake Word Handler
# ============================================================================


# Last wake-word detection time — used to debounce Porcupine's repeated triggers
_last_wake_word_time: float = 0.0
_WAKE_WORD_COOLDOWN_SEC: float = 5.0
# Stored at setup so _on_wake_word_sync (called from audio thread) can schedule
# the async handler on the correct event loop without calling get_running_loop().
_main_event_loop: asyncio.AbstractEventLoop = None


async def _async_preload_tts(tts_manager) -> None:
    """Pre-load Pocket-TTS model in background to cache on first use.

    Session 244 fix (pin_1fd290307cac): ``_load_pocket_tts`` is SYNCHRONOUS and
    slow (HF hub fetch + 438MB weight load + voice-state encode — 282s cold).
    Called directly inside this coroutine it ran ON THE EVENT LOOP, starving
    everything else: uvicorn could not bind :8090 until TTS finished, so the
    whole backend appeared dead for ~5 minutes despite 'background' logging.
    Offloading to a worker thread keeps the loop free — the server binds and
    serves while the model loads.
    """
    try:
        logger.info("[TTS] Starting Pocket-TTS pre-load (worker thread)...")
        t0 = time.monotonic()
        success = await asyncio.to_thread(tts_manager._load_pocket_tts)
        elapsed = time.monotonic() - t0
        if success:
            logger.info(f"[TTS] Pocket-TTS pre-loaded in {elapsed:.1f}s")
        else:
            logger.error(
                f"[TTS] Pocket-TTS pre-load FAILED in {elapsed:.1f}s "
                f"(model=None). TTS will produce silence. "
                f"Check 'TTSManager' error logs above for the reason."
            )
        # Audit 2026-09-23 (live finding): the in-process model warm-up above
        # does NOT warm the persistent WORKER subprocess that synthesis
        # actually runs on — the first reply of the day paid the worker's
        # ~90s cold load while the playback consumer's 60s first-chunk budget
        # had already lapsed, so the answer was synthesized but skipped
        # (silent). Spawn the worker here too, off-loop.
        try:
            _wk = await asyncio.to_thread(tts_manager._ensure_worker)
            logger.info(f"[TTS] Pocket-TTS worker pre-warmed (ready={_wk})")
        except Exception as _wk_exc:
            logger.warning(f"[TTS] Worker pre-warm failed (non-fatal): {_wk_exc}")
    except Exception as e:
        logger.error(
            f"[TTS] Pocket-TTS pre-load crashed: {e}",
            exc_info=True,
        )


def _on_wake_word_sync(wake_word_name: str):
    """
    Called from the audio engine thread when Porcupine detects the wake word.

    Synchronous wrapper that debounces (cooldown) and then schedules
    ``_on_wake_word_async`` on the main event loop via
    ``asyncio.run_coroutine_threadsafe``.

    The lambda in ``set_wake_word_callback`` calls this function.
    ``_on_wake_word_async`` does the actual routing to the IRIS Gateway.
    """
    global _last_wake_word_time
    now = time.monotonic()
    if now - _last_wake_word_time < _WAKE_WORD_COOLDOWN_SEC:
        logger.info(
            f"[WakeWord] '{wake_word_name}' within cooldown ({_WAKE_WORD_COOLDOWN_SEC}s) — skipping"
        )
        return
    _last_wake_word_time = now
    logger.info(f"[WakeWord] '{wake_word_name}' PASSED cooldown — scheduling async handler")

    if _main_event_loop is None:
        logger.error("[WakeWord] _main_event_loop is None — cannot schedule async handler")
        return

    asyncio.run_coroutine_threadsafe(
        _on_wake_word_async(wake_word_name), _main_event_loop
    )


async def _on_wake_word_async(wake_word_name: str):
    """
    Async half of the wake word callback.  Scheduled by ``_on_wake_word_sync``
    on the main event loop.  Routes ``voice_command_start`` through the
    IRIS Gateway.

    NOTE: Cooldown is handled in ``_on_wake_word_sync`` (the thread-safe
    caller).  This function runs on the main event loop and should NOT
    re-check ``_last_wake_word_time`` (it was just set a few ms ago).
    """
    try:
        logger.info(
            f"[WakeWord] 'hey iris' DETECTED — "  # noqa: suppress log noise
            "firing voice_command_start via iris_gateway"
        )
        ws_manager = get_websocket_manager()

        # REQ-5: warm TTS on the FIRST voice command (not at boot). The ~55s
        # Pocket-TTS model load overlaps with the user speaking + the agent
        # thinking, so the first response is NOT delayed — while idle memory
        # stays 0 for TTS. Fire-and-forget; never blocks the wake word path.
        try:
            from backend.agent.tts import get_tts_manager

            _tts = get_tts_manager()
            if not _tts.is_loaded():
                logger.info(
                    "[WakeWord] Warming TTS on first voice command (background)..."
                )
                asyncio.get_running_loop().create_task(
                    asyncio.to_thread(_tts._load_pocket_tts)
                )
        except Exception as _warm_exc:
            logger.warning(f"[WakeWord] TTS warm-up failed (non-fatal): {_warm_exc}")

        # Resolve the conversation thread to attach the wake word to.
        # Priority 1: the most recently active session (set on connect / every
        #   message via SessionManager._mark_active). This is what makes the wake
        #   word work at STARTUP and with a freshly-created frontend thread,
        #   instead of only after a manual trigger. (REQ-1, REQ-2)
        # Priority 2: most recent active session from the WS manager.
        # Priority 3: headless mode (no browser connected).
        session_manager = getattr(ws_manager, "_session_manager", None)
        session_id = None
        resolution_source = "none"
        if session_manager is not None and hasattr(session_manager, "get_last_active_session_id"):
            session_id = session_manager.get_last_active_session_id()
            if session_id:
                resolution_source = "last_active"

        if not session_id:
            active_sessions = ws_manager.get_active_session_ids()
            if active_sessions:
                # Most recently active, not insertion order [0].
                session_id = active_sessions[-1]
                resolution_source = "active_list"

        if not session_id:
            # Priority 3: headless mode — no browser connected.
            session_id = "voice_headless"
            resolution_source = "headless"
            logger.info(
                "[WakeWord] No active sessions — entering headless voice mode "
                f"(session={session_id})"
            )

        logger.info(
            f"[WakeWord] '{wake_word_name}' -> resolved session {session_id} "
            f"(source={resolution_source})"
        )

        # Notify ALL connected UI sessions that the wake word was detected —
        # triggers the same visual feedback as double-click (flash + listening
        # state). The turn itself runs under the resolved session, but the mic
        # pipeline is singleton-global: a widget on any other session (e.g.
        # session_iris while the turn resolved to session_files via
        # last_active) must still animate, or the orb looks dead on every
        # wake turn. Broadcasting (not a single client_id) guarantees the
        # frontend reacts even if the session/client mapping was established
        # late. (REQ-1; fan-out added 2026-09-05 for the cross-session orb.)
        try:
            _wake_msg = {"type": "wake_detected", "payload": {"keyword": wake_word_name}}
            await ws_manager.broadcast_to_session(session_id, _wake_msg)
            try:
                for _sid in ws_manager.get_active_session_ids():
                    if _sid != session_id:
                        await ws_manager.broadcast_to_session(_sid, _wake_msg)
            except Exception:
                pass
        except Exception as e:
            # Headless mode has no WS clients — this is expected, not an error.
            if resolution_source != "headless":
                logger.warning(f"[WakeWord] wake_detected broadcast failed: {e}")

        iris_gateway = get_iris_gateway()
        # Resolve a concrete client_id for the voice handler (headless fallback).
        client_ids = ws_manager.get_clients_for_session(session_id)
        client_id = client_ids[0] if client_ids else "voice_headless_client"
        logger.info(
            f"[WakeWord] Routing to iris_gateway._handle_voice "
            f"(session={session_id}, client={client_id})"
        )
        await iris_gateway._handle_voice(
            session_id,
            client_id,
            {"type": "voice_command_start"},
            auto_stop=True,
            # 8.0s, not 3.0s. The wake word fires near the END of "Hey Iris",
            # then the activation chime plays and VAD spends ~0.5s calibrating.
            # Users pause before speaking; at 3.0s the VAD gave up with
            # "no speech detected" and the whole interaction died silently
            # (2026-09-01: 4 of 7 wake triggers hit pre-speech timeout).
            # 8.0s matches the conversation-mode relisten window.
            pre_speech_timeout_sec=8.0,
            # The head fires on TV speech; the take's transcript reaches the
            # agent only if the wake clip holds the name (voice_command.py,
            # wake confirm gate).
            wake_confirm=True,
        )
        logger.info(f"[WakeWord] _handle_voice returned for session={session_id}")
    except Exception as e:
        logger.error(f"[WakeWord] Error routing wake word: {e}", exc_info=True)


# ============================================================================
# WebSocket Endpoint
# ============================================================================

# Per-session message ordering locks and per-client in-flight task tracking
_session_message_locks: Dict[str, asyncio.Lock] = {}
_client_tasks: Dict[str, Set[asyncio.Task]] = {}


def _turn_task_name(conversation_id: str) -> str:
    """Name a task that runs one text turn, so a stop can find it."""
    return f"turn:{conversation_id}"


def cancel_turn_tasks(client_id: str, conversation_id: str) -> int:
    """Cancel the text turns this client has running (or queued) in a conversation.

    The gateway turns the CancelledError into turn.end status "cancelled".
    The DER loop runs in an executor thread that the cancel cannot reach, so
    the WS handler also pushes a "stop" record to the steering inbox; the loop
    reads it at its next step boundary and winds down. Returns the number of
    tasks cancelled.
    """
    name = _turn_task_name(conversation_id)
    cancelled = 0
    for task in list(_client_tasks.get(client_id, ())):
        if not task.done() and task.get_name() == name:
            task.cancel()
            cancelled += 1
    return cancelled

# Message types that are handled immediately (lightweight control frames)
_CONTROL_FRAMES = {"ping", "pong", "request_state"}

# Session 248 FIX (live conv-53): permission/question responses MUST bypass
# the per-session ordering lock. The lock is held for a turn's WHOLE
# duration, and the DER turn blocks INSIDE the permission wait — so a grant
# dispatched through the locked lane sat unread for the full 120s timeout,
# resolved nothing ("Response for unknown request"), and the card never
# acknowledged the click. These handlers are tiny and side-effect-light;
# they are exactly the messages that must arrive WHILE a turn runs.
_CONTROL_FRAMES |= {"notification_response", "question_response"}

# dev-cli-ide REQ-24: frames that must reach the backend WHILE a turn runs but
# are too slow to handle inline in the reader loop. They are dispatched as
# background tasks WITHOUT _session_message_locks.
#
# terminal_input is the case that matters: the session lock is held for a
# turn's WHOLE duration, so a user `>` command typed while the agent worked sat
# unread until the turn ended. Developer mode advertises a terminal that runs
# beside the agent; behind the lock it does not. Ordering is NOT lost by
# leaving the lock: SubprocessManager owns a per-session `_cmd_lock` ("one
# shell => serialized commands"), so two commands from one session still run in
# the order they arrived. The lock was ordering the shell against the AGENT's
# turn, which is exactly the coupling that has to go.
#
# diff_undo (edit diffs): the user reviews an edit while the agent may still be
# working; the undo must not wait for the turn to end. It does file I/O (off the
# loop, in the handler), so it is a background task, not an inline control frame.
#
# The live browser view (2026-10-12): frame acks, the panel's size, the user's
# input and Take control / Hand back act on the agent's browser WHILE the turn
# runs. Behind the lock they waited for the turn to end (measured: every ack
# and viewport message processed together ~2 min late) - the panel got ONE
# frame per turn and the user could not take control mid-turn. They have their
# own order (one frame in flight; the grant decides who writes the page).
_UNLOCKED_FRAMES = {
    "terminal_input", "diff_undo",
    "takeover_frame_ack", "takeover_input", "browser_control", "browser_viewport",
}

# REQ-15 (T25/T26): steer / pause / stop / resume ride a dedicated channel so
# they reach the RUNNING DER loop at its next step boundary instead of
# queueing behind a running turn's handle_message (_session_message_locks).
try:
    from backend.agent.steering import (
        STEERING_CHANNELS,
        CHANNEL_RESUME,
        CHANNEL_STOP,
        get_steering_inbox,
        emit_queued_ack,
        resend_stale_acks,
    )
except Exception:  # pragma: no cover — import must never break startup
    STEERING_CHANNELS = frozenset()
    CHANNEL_RESUME = "resume"
    CHANNEL_STOP = "stop"

    def get_steering_inbox(*_a, **_k):  # type: ignore[no-redef]
        return None

    def emit_queued_ack(*_a, **_k):  # type: ignore[no-redef]
        return None

    def resend_stale_acks(*_a, **_k):  # type: ignore[no-redef]
        return []


@app.websocket("/ws/{client_id}")
async def websocket_endpoint(
    websocket: WebSocket, client_id: str, session_id: Optional[str] = Query(None)
):
    """Handle WebSocket connections with session management."""
    ws_manager = get_websocket_manager()

    active_session_id = await ws_manager.connect(websocket, client_id, session_id)
    if not active_session_id:
        logger.warning(f"Failed to establish connection for client {client_id}")
        return

    # REQ-28: a connected frontend means a user is present (TTS lazy at
    # boot, so no worker exists yet). Pre-warm without blocking the
    # connect: by the time the user speaks, the ~20 s cold load is done.
    # Once-per-process; on-demand spawn covers the rest. Never breaks connect.
    try:
        from backend.agent.tts import get_tts_manager

        get_tts_manager().prewarm()
    except Exception:
        pass  # warmth is an optimization — connect must never fail for it

    # Ensure ordering lock exists for this session
    if active_session_id not in _session_message_locks:
        _session_message_locks[active_session_id] = asyncio.Lock()

    try:
        session = get_session_manager().get_session(active_session_id)
        if session and session.state_manager:

            async def state_change_callback(key: str, value: Any):
                await ws_manager.send_to_client(
                    client_id, {"type": "state_update", "key": key, "value": value}
                )

            session.state_manager.register_state_change_callback(state_change_callback)

        while True:
            data = await websocket.receive_text()
            # Redact BEFORE truncating. `data[:200]` on its own does not
            # protect anything — it publishes the first 200 characters of
            # whatever the frame contains. The settings UI sends one
            # field_update per keystroke, so this line wrote ~30 progressively
            # longer prefixes of every API key a user typed straight to disk,
            # and backend/logs was tracked in git (found 2026-08-13: a full
            # Cerebras key reached a public repo through irisvoice.log.1).
            logger.info(
                f"[WS] Received from {client_id}: {redact_log(data, limit=200)}"
            )
            try:
                message = json.loads(data)
            except json.JSONDecodeError:
                logger.warning(
                    f"[WS] Invalid JSON from {client_id}: {redact_log(data, limit=100)}"
                )
                continue

            msg_type = message.get("type", "")

            # Heartbeat hardening: treat any inbound frame as liveness
            try:
                ws_manager.mark_liveness(client_id)
            except Exception:
                pass  # never block the message loop
            logger.info(f"[WS] Processing msg_type={msg_type} from {client_id}")

            # REQ-15 AC5: any frame is a chance to re-send an unacknowledged
            # steering record's "queued" ack (cheap; off the critical path).
            try:
                if active_session_id:
                    resend_stale_acks(active_session_id)
            except Exception:
                pass

            if msg_type in _CONTROL_FRAMES:
                # Control frames: handle immediately inline
                try:
                    await handle_message(client_id, active_session_id, message)
                except Exception as exc:
                    logger.error(
                        f"[WS] Error in control frame handler for {client_id}: {exc}",
                        exc_info=True,
                    )
            elif msg_type in STEERING_CHANNELS or msg_type == CHANNEL_RESUME:
                # REQ-15 (T25/T26): steer / pause / stop / resume — push into
                # the steering inbox NOW (not behind the session lock) so the
                # RUNNING DER loop consumes them at its next step boundary
                # (AC1). AC5: acknowledge the landing immediately ("queued")
                # and re-send any still-unacknowledged (stale) records.
                try:
                    # REQ-25: the WS client wraps every frame as
                    # {type, payload, seq}, while the original REQ-15 handler
                    # read `text` from the TOP level only. A steer sent by the
                    # UI therefore arrived with text="" and revised nothing --
                    # the channel looked alive (it acked) and did nothing.
                    # Accept both shapes.
                    _sp = message.get("payload")
                    if not isinstance(_sp, dict):
                        _sp = {}
                    _rec = get_steering_inbox().push(
                        channel=msg_type,
                        session_id=active_session_id,
                        text=message.get("text") or _sp.get("text") or "",
                        message_id=(message.get("message_id")
                                    or _sp.get("message_id")),
                    )
                    emit_queued_ack(_rec)
                    # Stop IRIS (composer button): the record above stops the
                    # DER loop at its next step boundary; cancelling the turn's
                    # task ends the turn NOW ("cancelled"), so the UI does not
                    # wait on the boundary.
                    if msg_type == CHANNEL_STOP:
                        _cancelled = cancel_turn_tasks(
                            client_id,
                            _sp.get("conversation_id") or active_session_id,
                        )
                        logger.info(
                            f"[WS] stop cancelled {_cancelled} turn task(s) for "
                            f"client {client_id}"
                        )
                    # REQ-26 AC1-AC4: acknowledge RECEIPT out loud. The ack
                    # frame and the chat line are both VISIBLE signals; a
                    # voice-first user gets neither. Measured on 2026-08-26:
                    # a steer sat 136s between arriving and being applied,
                    # while narration kept describing the work the user had
                    # just asked to stop. AC2: this says HEARD, not APPLIED --
                    # the record is consumed at the next step boundary, and
                    # claiming the plan already changed would be a lie for the
                    # length of the running step. AC3/AC4: the SpeakTool
                    # singleton with priority "low" queues behind whatever is
                    # already speaking on the narration lock; it never
                    # interrupts and never opens a second audio path.
                    if msg_type == "steer" and (_rec.text or "").strip():
                        try:
                            from backend.agent.tools.speak_tool import get_speak_tool
                            from backend.agent.narration import may_narrate

                            if may_narrate():
                                get_speak_tool().speak(
                                    "Got it. I will switch after this step.",
                                    priority="low",
                                    conversation_id=active_session_id,
                                )
                        except Exception as _spk_exc:  # noqa: BLE001
                            logger.debug(
                                "[WS] steer acknowledgement speak skipped: %s",
                                _spk_exc,
                            )
                    # CONFLICT-FLAG (stash pop): stashed side pushed top-level
                    # text/message_id only; kept upstream dual-shape read +
                    # REQ-26 voice ack (fixes UI steer arriving with text="").
                    # AC5: an unacknowledged steering message SHALL be re-sent.
                    resend_stale_acks(active_session_id)
                    logger.info(
                        f"[WS] {msg_type} queued for session {active_session_id} "
                        f"(REQ-15 steering channel)"
                    )
                except Exception as exc:
                    logger.error(
                        f"[WS] Error queueing {msg_type} for {client_id}: {exc}",
                        exc_info=True,
                    )
            else:
                # Long-running: dispatch to background task, preserving per-session order
                _unlocked = msg_type in _UNLOCKED_FRAMES

                async def _dispatch(msg: dict, sid: str, cid: str,
                                    unlocked: bool = _unlocked):
                    try:
                        lock = None if unlocked else _session_message_locks.get(sid)
                        if lock:
                            async with lock:
                                await handle_message(cid, sid, msg)
                        else:
                            await handle_message(cid, sid, msg)
                    except Exception as exc:
                        logger.error(
                            f"[WS] Error in dispatched task for {cid}: {exc}",
                            exc_info=True,
                        )

                _tp = message.get("payload")
                task = asyncio.create_task(
                    _dispatch(message, active_session_id, client_id),
                    name=(
                        _turn_task_name(
                            (_tp.get("conversation_id") if isinstance(_tp, dict) else None)
                            or active_session_id
                        )
                        if msg_type == "text_message"
                        else None
                    ),
                )
                _client_tasks.setdefault(client_id, set()).add(task)
                task.add_done_callback(
                    lambda t, c=client_id: _client_tasks.get(c, set()).discard(t)
                )

    except WebSocketDisconnect:
        logger.info(f"Client {client_id} disconnected.")
    except RuntimeError as e:
        if "WebSocket is not connected" in str(e) or "accept" in str(e):
            logger.info(
                f"Client {client_id}: stale socket superseded by reconnect (normal)"
            )
        else:
            logger.error(f"Error in WebSocket for client {client_id}: {e}")
    except Exception as e:
        logger.error(f"Error in WebSocket for client {client_id}: {e}")
    finally:
        # Cancel any in-flight tasks for this client
        for task in list(_client_tasks.pop(client_id, set())):
            if not task.done():
                task.cancel()
                try:
                    await task
                except asyncio.CancelledError:
                    pass

        owns_connection = ws_manager.active_connections.get(client_id) is websocket
        if active_session_id and owns_connection:
            try:
                iris_gateway = get_iris_gateway()
                await iris_gateway.cleanup_session(active_session_id)
            except Exception as cleanup_error:
                logger.error(
                    f"Error cleaning up session {active_session_id}: {cleanup_error}"
                )
        if owns_connection:
            ws_manager.disconnect(client_id)


# ============================================================================
# Message Handler
# ============================================================================


async def handle_message(client_id: str, session_id: str, message: dict):
    """Process incoming messages — delegates to IRISGateway for unified routing."""
    msg_type = message.get("type", "")

    if msg_type.startswith("memory/"):
        await handle_memory_message(client_id, session_id, message)
        return

    iris_gateway = get_iris_gateway()
    await iris_gateway.handle_message(client_id, message, session_id=session_id)


async def handle_memory_message(client_id: str, session_id: str, message: dict):
    """Handle memory-related WebSocket messages."""
    msg_type = message.get("type", "")
    ws_manager = get_websocket_manager()

    try:
        from backend.memory import get_memory_interface

        memory = get_memory_interface()

        if memory is None:
            await ws_manager.send_to_client(
                client_id,
                {
                    "type": "memory/error",
                    "payload": {"error": "Memory system not initialized"},
                },
            )
            return

        if msg_type == "memory/get_preferences":
            entries = memory.get_user_profile_display()
            await ws_manager.send_to_client(
                client_id,
                {"type": "memory/preferences", "payload": {"entries": entries}},
            )

        elif msg_type == "memory/forget_preference":
            key = message.get("payload", {}).get("key")
            if key:
                success = memory.forget_preference(key)
                await ws_manager.send_to_client(
                    client_id,
                    {
                        "type": "memory/forget_result",
                        "payload": {"key": key, "success": success},
                    },
                )
            else:
                await ws_manager.send_to_client(
                    client_id,
                    {"type": "memory/error", "payload": {"error": "No key provided"}},
                )

        elif msg_type == "memory/get_stats":
            stats = memory.get_memory_stats()
            await ws_manager.send_to_client(
                client_id, {"type": "memory/stats", "payload": stats}
            )

        else:
            await ws_manager.send_to_client(
                client_id,
                {
                    "type": "memory/error",
                    "payload": {"error": f"Unknown memory message type: {msg_type}"},
                },
            )

    except Exception as e:
        logger.error(f"[Memory] Error handling memory message: {e}")
        await ws_manager.send_to_client(
            client_id, {"type": "memory/error", "payload": {"error": str(e)}}
        )


# ── v2: Caducean Mitochondria-to-Mycelium Endpoints (Phase 5) ───────
#
# These endpoints are thin pass-throughs to backend/gateway/iris_ffi.py.
# The Tauri Rust shell calls these via the caducean.rs commands; the
# frontend calls them indirectly via Tauri invoke() (not directly).
#
# Contract: see backend/tests/contract/caducean_api_v2.json and
# backend/tests/test_caducean_api_contract.py for the FROZEN schema.
#
# Design notes:
#   - GET endpoints take session_id as query param
#   - POST endpoints take JSON body
#   - 404 on missing session, 422 on schema violation (FastAPI default)
#   - 503 if C++ engine not live (for /state and /direction reads)
#   - 200 with {ok: false} if /params update failed (engine down)
# ────────────────────────────────────────────────────────────────────


@app.get("/api/caducean/state")
async def api_caducean_state(session_id: str = Query(...)):
    """Return full Caducean state for a session.

    Response shape (FROZEN):
      {
        "session_id": str,
        "engine_live": bool,
        "x": int, "y": int,
        "xi": float, "u": float,
        "a": float, "b": float, "s": float, "c_eff": float
      }
    """
    try:
        from backend.gateway.iris_ffi import ffi_caducean_get_state

        state = ffi_caducean_get_state(session_id)
        # Also check if engine is live for the frontend health indicator
        engine_live = False
        try:
            from backend.memory.interface import MemoryInterface

            # Check if any MemoryInterface has the engine live (cheap heuristic)
            from backend.gateway.iris_ffi import _engine

            engine_live = (
                _engine is not None and getattr(_engine, "_ffi", None) is not None
            )
        except Exception:
            pass
        if not state:
            # Empty dict = engine not live or session unknown
            return {
                "session_id": session_id,
                "engine_live": engine_live,
                "x": 0,
                "y": 0,
                "xi": 0.0,
                "u": 0.0,
                "a": 2.0,
                "b": 2.0,
                "s": 0.35,
                "c_eff": 1.0,
            }
        # FROZEN contract: x and y are integers (accumulator counts).
        # ffi_caducean_get_state() returns them as floats (c_double)
        # for FFI uniformity; coerce here to match the API contract.
        return {
            "session_id": session_id,
            "engine_live": engine_live,
            "x": int(state.get("x", 0)),
            "y": int(state.get("y", 0)),
            "xi": float(state.get("xi", 0.0)),
            "u": float(state.get("u", 0.0)),
            "a": float(state.get("a", 2.0)),
            "b": float(state.get("b", 2.0)),
            "s": float(state.get("s", 0.35)),
            "c_eff": float(state.get("c_eff", 1.0)),
        }
    except Exception as e:
        logger.warning(f"[caducean] state endpoint failed: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/api/caducean/direction")
async def api_caducean_direction(
    session_id: str = Query(...),
    balance: float = Query(1.0, ge=0.1, le=3.0),
):
    """Return the bias-free DirectionSignal for a session.

    Response shape (FROZEN — matches IrisDirectionSignal C struct):
      {
        "session_id": str,
        "target_u": float,        // +1.0 or -1.0
        "force_magnitude": float, // |F(u)| in [0, ~6]
        "u_current": float,       // in [-1, 1]
        "phase": float,           // xi in [0, 2pi)
        "balance": float          // EML-derived urgency in [0.1, 3.0]
      }
    """
    try:
        from backend.gateway.iris_ffi import ffi_caducean_get_direction_signal

        sig = ffi_caducean_get_direction_signal(session_id, balance)
        return {
            "session_id": session_id,
            "target_u": sig.target_u,
            "force_magnitude": sig.force_magnitude,
            "u_current": sig.u_current,
            "phase": sig.phase,
            "balance": sig.balance,
        }
    except Exception as e:
        logger.warning(f"[caducean] direction endpoint failed: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@app.post("/api/caducean/params")
async def api_caducean_params(body: dict = {}):
    """Update Duffing potential constants and walk speed for a session.

    Request body (FROZEN):
      {
        "session_id": str,    // required
        "a": float,            // clamped to [1, 4] in C++
        "b": float,            // clamped to [1, 4] in C++
        "s": float             // clamped to [0.1, 0.8] in C++
      }

    Response (FROZEN):
      {"ok": bool, "session_id": str, "applied": {"a": float, "b": float, "s": float}}
    """
    session_id = body.get("session_id")
    a = body.get("a")
    b = body.get("b")
    s = body.get("s")
    if not session_id or not isinstance(session_id, str):
        raise HTTPException(status_code=422, detail="session_id (str) required")
    for name, val in (("a", a), ("b", b), ("s", s)):
        if not isinstance(val, (int, float)):
            raise HTTPException(
                status_code=422,
                detail=f"{name} must be a number, got {type(val).__name__}",
            )
    try:
        from backend.gateway.iris_ffi import (
            ffi_caducean_set_params,
            ffi_caducean_get_state,
        )

        ok = ffi_caducean_set_params(session_id, float(a), float(b), float(s))
        if not ok:
            return {"ok": False, "session_id": session_id, "applied": None}
        # Read back to confirm clamping
        new_state = ffi_caducean_get_state(session_id)
        # Re-anchor the homeostat baseline to the clamped values (REQ-2 AC1).
        # Uses the FFI-read-back values, not the requested ones, so relaxation
        # targets a reachable point.
        try:
            from backend.agent.param_homeostasis import get_param_homeostasis

            get_param_homeostasis().set_baseline(
                session_id,
                new_state.get("a", a),
                new_state.get("b", b),
                new_state.get("s", s),
            )
        except Exception:
            logger.debug("[caducean] set_baseline failed for %s", session_id)
        return {
            "ok": True,
            "session_id": session_id,
            "applied": {
                "a": new_state.get("a", a),
                "b": new_state.get("b", b),
                "s": new_state.get("s", s),
            },
        }
    except Exception as e:
        logger.warning(f"[caducean] params endpoint failed: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/api/caducean/health")
async def api_caducean_health():
    """v2 health check — used by CaduceanDebugPanel to show engine state.

    Response (FROZEN):
      {"engine_live": bool, "engine_initialized_at": str | None}
    """
    try:
        from backend.gateway.iris_ffi import _engine

        engine_live = _engine is not None and getattr(_engine, "_ffi", None) is not None
        return {
            "engine_live": engine_live,
            "engine_initialized_at": None,  # placeholder for future
        }
    except Exception as e:
        return {"engine_live": False, "engine_initialized_at": None, "error": str(e)}
