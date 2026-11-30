"""Execution pass-rate harness (Phase 0 of the 2026-09-29 execution audit).

Drives REAL turns through the running backend, exactly as the UI does, and
scores each one with a checker the agent never sees:

  coding   : a fresh copy of a small repo per task, sent through the developer
             `/run` path (`dev_cli`, the only path that binds a workdir). After
             the turn, the task's hidden tests are copied in and run with pytest.
  research : a personal-mode chat turn with web access on. The reply text plus
             any rendered document must match every fact pattern.

Each task gets its own visible thread titled "[eval] <id>", so nothing lands in
an existing conversation.

The harness changes three pieces of app state for the run and restores two:
  - launcher mode   (switched per group, restored at the end)
  - project list    (the eval root is registered so run_command may use it;
                     restored at the end)
  - web mode        (turned ON for research, browser and browser_goal; left on, it is an in-memory toggle
                     the UI re-sends)

Usage:
    python evals/run_evals.py                      # all tasks
    python evals/run_evals.py --group coding
    python evals/run_evals.py --task c01_fix_off_by_one --task r02_websocket_rfc
    python evals/run_evals.py --record-baseline    # also writes evals/baseline.json

Requires the backend on 127.0.0.1:8090 and, when the tool role is bound to a
local model, that model's server accepting connections.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request
import uuid
from pathlib import Path

import websockets

EVALS_DIR = Path(__file__).resolve().parent
REPO_ROOT = EVALS_DIR.parent
TASKS_FILE = EVALS_DIR / "tasks.json"
FIXTURES_DIR = EVALS_DIR / "fixtures"
RESULTS_DIR = EVALS_DIR / "results"
BASELINE_FILE = EVALS_DIR / "baseline.json"
STANDARDS_FILE = EVALS_DIR / "standards.json"
PARTIAL_FILE = RESULTS_DIR / "partial.json"  # rewritten after every task
IRIS_CONFIG = REPO_ROOT / "data" / "iris_config.json"

# 127.0.0.1, not localhost: localhost resolves to ::1 first on this machine and
# the backend binds IPv4 (see scripts/accumulate_rows.py).
HTTP_BASE = "http://127.0.0.1:8090"
WS_BASE = "ws://127.0.0.1:8090/ws"
LOCAL_MODEL_PORT = int(os.environ.get("IRIS_LOCAL_PORT", "8082"))

# Round 6 gate: the post-reply drain keeps the socket open while TTS speaks the
# answer (~31 s/task measured 2026-11-17) and collects late document:render frames.
# The A/B analysis reads reply_s (captured BEFORE the drain), never `seconds`, and
# browser cohorts render no documents. The gate driver sets IRIS_EVAL_NO_DRAIN=1 to
# skip the drain and cut ~2 h off a 240-run gate. Default (unset) is unchanged.
NO_DRAIN = os.environ.get("IRIS_EVAL_NO_DRAIN") == "1"

# Work copies live OUTSIDE the IRIS repo: a workdir inside the repo triggers the
# self-edit worktree routing, which would test a different path.
EVAL_ROOT = Path(tempfile.gettempdir()) / "iris-evals"
EVAL_PROJECT_ID = "iris-evals"
HIDDEN_DIRNAME = "_eval_hidden"

# Repo paths that the running backend writes on its own; changes there are not
# evidence that the agent wrote into the wrong tree.
_LEAK_NOISE_PREFIXES = (
    "data/", "backend/data/", ".mcm/", "logs/", ".iris-pids/", "temp/",
    "benchmarks/", "evals/results/", ".workbuddy-ai/", "screenshots/",
    ".iris-worktree/",  # the developer-mode switch builds this self-edit worktree
)

# Reply prefixes that mean the turn failed rather than answered.
_ERROR_REPLY_MARKERS = (
    "[iris error", "agent turn failed", "agent kernel is not available",
    "developer cli error", "web search is currently disabled",
    "iris couldn't generate a response", "i wasn't able to generate a response",
)

_WEB_TOOL_HINTS = ("search", "crawl", "open_url", "browse", "fetch", "web")

# web_intent/v4 (2026-11-29): what the TASK needs, sent with the verdict - the honest
# label of the Oracle's "does this need the web?" answer. v3 labelled by what the agent
# USED: 118 passed coding/calibration turns that ran a needless crawl on a local task
# read "web needed", and d1's correct "no" scored wrong. None = no label (a trivia or
# depth question that is answerable either way).
_URL_RE = re.compile(r"https?://\S+|www\.\S+", re.IGNORECASE)
_LOCAL_RE = re.compile(r"in the project|\{workdir\}|working directory", re.IGNORECASE)


def _needs_web(task: dict) -> bool | None:
    """Does this task need the web? The task's own `needs_web` wins; else by rule."""
    if "needs_web" in task:
        return task["needs_web"]
    prompt = task.get("prompt")
    prompt = prompt if isinstance(prompt, str) else json.dumps(prompt or "")
    group, tid = str(task.get("group") or ""), str(task.get("id") or "")
    if _URL_RE.search(prompt):
        return True
    if _LOCAL_RE.search(prompt) or group in ("coding", "memory", "context"):
        return False
    if group.startswith(("research", "browser")) or tid.endswith("_web"):
        return True
    if tid.endswith(("_one_shot", "_correction")):
        return False  # explain-from-knowledge / correct-the-last-answer
    return None

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
log = logging.getLogger("evals")


# ── small HTTP helpers (stdlib only) ─────────────────────────────────────────

def _http(method: str, path: str, body: dict | None = None, timeout: float = 15.0) -> dict:
    data = json.dumps(body).encode("utf-8") if body is not None else None
    req = urllib.request.Request(
        HTTP_BASE + path, data=data, method=method,
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        raw = resp.read().decode("utf-8") or "{}"
    return json.loads(raw)


def _backend_alive(patience_s: float = 180.0) -> bool:
    """True if the backend answers within `patience_s`.

    A backend still working through a turn the harness already timed out on
    can miss one 30 s health check; that is busy, not dead.
    """
    deadline = time.monotonic() + patience_s
    while True:
        try:
            _http("GET", "/health", timeout=30)
            return True
        except Exception:
            if time.monotonic() >= deadline:
                return False
            time.sleep(10)


def _port_open(port: int) -> bool:
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=3):
            return True
    except OSError:
        return False


def _tool_role_is_local() -> bool:
    try:
        cfg = json.loads(IRIS_CONFIG.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    for binding in cfg.get("role_bindings") or []:
        if binding.get("role") == "tool_execution":
            return str(binding.get("instance_id", "")).startswith("local:")
    return False


def _model_bindings() -> list:
    try:
        cfg = json.loads(IRIS_CONFIG.read_text(encoding="utf-8"))
        return [
            {"role": b.get("role"), "instance": b.get("instance_id"),
             "model": b.get("model_override")}
            for b in cfg.get("role_bindings") or []
        ]
    except (OSError, ValueError):
        return []


# ── leak guard ───────────────────────────────────────────────────────────────

def _repo_status() -> set:
    """Changed/untracked paths in the IRIS repo, minus backend-owned noise."""
    try:
        out = subprocess.run(
            ["git", "status", "--porcelain", "--untracked-files=all"],
            cwd=REPO_ROOT, capture_output=True, text=True, timeout=120,
        ).stdout
    except (OSError, subprocess.SubprocessError) as exc:
        log.warning("leak guard: git status failed: %s", exc)
        return set()
    paths = set()
    for line in out.splitlines():
        path = line[3:].strip().strip('"').replace("\\", "/")
        if not path.startswith(_LEAK_NOISE_PREFIXES):
            paths.add(line[:2] + " " + path)
    return paths


def _workdir_problem(task: dict) -> str | None:
    """Why this task cannot run, or None. A prompt that names ``{workdir}`` must run
    where a workdir is BOUND, and only the dev_cli path binds one.

    2026-11-22: 32 calibration tasks had path "calibration" or
    "evals/fixtures/_calibration/repo"; they got no workdir, ``{workdir}`` became ""
    ("Work in the project directory . Add a function largest..."), and in developer
    mode the agent found the task file IN THE IRIS REPO and edited the tracked
    fixture (evals/fixtures/cal_bb16_multi_largest/repo/calculator.py). The leak
    check did not run either: it ran only when a workdir was bound."""
    texts = [str(task.get("prompt") or "")] + [str(p) for p in task.get("seed_prompts") or []]
    if any("{workdir}" in t for t in texts) and task.get("path") != "dev_cli":
        return (f"{task.get('id')}: the prompt needs {{workdir}} but path is "
                f"{task.get('path')!r} - only dev_cli binds a workdir")
    return None


# A command the agent's shell could not parse or find (owner 2026-10-02: count
# them every run; a rise means the agent writes for the wrong shell).
_SHELL_SYNTAX_RE = re.compile(
    r"syntax error|command not found|is not recognized as (?:the name|an internal)|"
    r"ParserError|is not a valid statement separator|Missing file specification|"
    r"The '<' operator is reserved", re.IGNORECASE)


# ── one turn over the WebSocket ──────────────────────────────────────────────

async def _run_turn(task: dict, conv_id: str, workdir: Path | None, timeout_s: float,
                    client_id: str | None = None) -> dict:
    """Send one task and collect everything until the turn's final reply."""
    # client_id: a multi-turn task (prior_turns) keeps ONE session id for all its turns
    client = client_id or f"eval-{task['id']}-{uuid.uuid4().hex[:6]}"
    url = f"{WS_BASE}/{client}?session_id={client}"
    record: dict = {
        "reply": "", "documents": [], "event_counts": {}, "tools": [],
        "permissions": 0, "questions": 0, "timed_out": False, "ws_error": None,
        "shell_syntax_errors": 0, "turn_id": None,
    }
    if "{workdir}" in task["prompt"] and workdir is None:
        # never "" - an empty project path sends a developer-mode agent into the IRIS repo
        raise ValueError(_workdir_problem(task) or f"{task['id']}: no workdir bound")
    prompt = task["prompt"].replace("{workdir}", str(workdir) if workdir else "")

    # ping_interval=None: the library's own keepalive closed the socket (1011)
    # while the backend was busy mid-turn. The server runs its own heartbeat,
    # which is answered below, so liveness is still checked.
    # open_timeout=60 (2026-11-22, TG-2): the library default is 10 s, and twice the
    # backend answered the handshake late right after the harness's own store retire
    # hit "database is locked" - a harness fault that read as a failed recall task.
    async with websockets.connect(url, max_size=16 * 1024 * 1024, ping_interval=None,
                                  open_timeout=60) as ws:
        await ws.send(json.dumps({"type": "new_conversation",
                                  "payload": {"conversation_id": conv_id}}))
        # browser_goal too: its prompts only state a goal on a web page. Left
        # out, it ran with web on only when an earlier task had left the
        # in-memory toggle on (fresh backend 2026-10-13: g02 got no browser
        # tools, wrote scripts, and waited 120 s on the save-folder question).
        # browser_data (Round 6, 2026-11-17) too: its smoke runs replied "Web search is
        # currently disabled" because the group was not in this list.
        # calibration _web / _research tasks too (2026-11-29): they ran with web
        # OFF unless an earlier task had left the in-memory toggle on, and
        # replied "Web search is currently disabled" (heard over TTS in the
        # route_v2 traffic) - a turn the route label could not grade.
        if task["group"] in ("research", "browser", "browser_goal", "browser_data") or (
                task["group"] == "calibration"
                and str(task["id"]).endswith(("_web", "_research"))):
            await ws.send(json.dumps({"type": "set_web_mode", "payload": {"enabled": True}}))

        if task["path"] == "dev_cli":
            await ws.send(json.dumps({"type": "dev_cli",
                                      "payload": {"query": prompt, "workdir": str(workdir)}}))
            final_types = {"text_response"}
        else:
            await ws.send(json.dumps({"type": "text_message",
                                      "payload": {"text": prompt, "conversation_id": conv_id}}))
            # turn.end is the ONE reply courier on the text_message path: the
            # legacy chat_message was retired 2026-10-06 and the frontend reads
            # turns (lib/turns/legacyBridge.ts). The harness was never updated,
            # so every chat-path task waited for a frame that never comes and
            # burned the full deadline - measured live 2026-10-10: all 9
            # research tasks timed out at 600s each while event_counts showed
            # turn.end: 1 (the reply WAS delivered; the harness ignored it).
            # chat_message/text_response stay for the dev_cli path and any
            # legacy sender.
            final_types = {"chat_message", "text_response", "turn.end"}

        deadline = time.monotonic() + timeout_s
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                record["timed_out"] = True
                break
            try:
                raw = await asyncio.wait_for(ws.recv(), timeout=remaining)
            except asyncio.TimeoutError:
                record["timed_out"] = True
                break
            except websockets.ConnectionClosed as exc:
                record["ws_error"] = f"connection closed: {exc}"
                break
            try:
                msg = json.loads(raw)
            except ValueError:
                continue
            mtype = msg.get("type", "")
            payload = msg.get("payload") if isinstance(msg.get("payload"), dict) else msg
            record["event_counts"][mtype] = record["event_counts"].get(mtype, 0) + 1

            if mtype == "ping":
                await ws.send(json.dumps({"type": "pong", "payload": {}}))
            elif mtype == "turn.start":
                # The turn id is known from the FIRST frame: the reply can ride
                # a legacy courier (text_response) and arrive BEFORE turn.end,
                # so waiting for turn.end to capture it loses it (measured:
                # c10's reply came as text_response with turn.end unseen).
                record["turn_id"] = payload.get("turn_id") or record.get("turn_id")
            elif mtype == "permission:request":
                # The eval works only inside its own throwaway copy, so every
                # request is granted; `confirm` covers the destructive tier.
                record["permissions"] += 1
                action = "confirm" if payload.get("requires_confirmation") else "grant"
                await ws.send(json.dumps({"type": "notification_response", "payload": {
                    "notification_id": payload.get("request_id", ""), "action": action}}))
            elif mtype == "turn.part":
                # The permission request and the question arrive as an
                # INTERACTION part of the turn, not as a top-level frame
                # (turn_protocol.py: the event bridge files the interaction
                # events into the live turn). The harness only answered the
                # top-level frame, so a destructive command waited for the
                # full 180 s permission timeout and the turn stalled: c07
                # took 423 s against a 40.45 s standard (measured 2026-11-02).
                part = payload.get("part") or {}
                if part.get("type") != "interaction":
                    continue
                event = part.get("event")
                data = part.get("data") or {}
                if event == "permission:request":
                    record["permissions"] += 1
                    action = "confirm" if data.get("requires_confirmation") else "grant"
                    await ws.send(json.dumps({"type": "notification_response", "payload": {
                        "notification_id": data.get("request_id", ""), "action": action}}))
                elif event == "question:ask":
                    record["questions"] += 1
                    questions = data.get("questions") or [data]
                    for q in questions:
                        options = q.get("options") or []
                        answer = options[0] if options else "Use your best judgement and continue."
                        if isinstance(answer, dict):
                            answer = answer.get("label") or answer.get("value") or str(answer)
                        await ws.send(json.dumps({"type": "question_response", "payload": {
                            "question_id": q.get("question_id", ""), "answer": str(answer)}}))
            elif mtype == "question:ask":
                record["questions"] += 1
                questions = payload.get("questions") or [payload]
                for q in questions:
                    options = q.get("options") or []
                    answer = options[0] if options else "Use your best judgement and continue."
                    if isinstance(answer, dict):
                        answer = answer.get("label") or answer.get("value") or str(answer)
                    await ws.send(json.dumps({"type": "question_response", "payload": {
                        "question_id": q.get("question_id", ""), "answer": str(answer)}}))
            elif mtype.startswith("tool:"):
                name = payload.get("tool") or payload.get("tool_name") or payload.get("name")
                if name and mtype == "tool:call":
                    record["tools"].append(str(name))
            elif mtype == "terminal_output":
                if _SHELL_SYNTAX_RE.search(str(msg.get("line") or payload.get("line") or "")):
                    record["shell_syntax_errors"] += 1
            elif mtype == "document:render":
                content = payload.get("content")
                if isinstance(content, str):
                    record["documents"].append(content)
            elif mtype in final_types:
                text = payload.get("content") or payload.get("text") or ""
                if mtype == "chat_message" and payload.get("role") not in (None, "assistant", "error"):
                    continue
                if mtype == "turn.end":
                    # The turn protocol's terminal frame: status ok/error/
                    # cancelled, text = the reply, error = the failure reason
                    # (backend/agent/turn_protocol.py SCHEMA["end"]). A
                    # cancelled or errored turn is an ERROR REPLY so the task
                    # fails honestly rather than hanging to the deadline.
                    # turn_id is captured for the depth_met verdict report
                    # (POST /api/eval/verdict after the hidden tests).
                    record["turn_id"] = payload.get("turn_id")
                    _status = payload.get("status")
                    if _status == "cancelled":
                        record["reply"] = "[IRIS error] turn cancelled"
                        record["reply_at"] = time.monotonic()
                        break
                    if _status == "error":
                        text = "[IRIS error] " + (
                            payload.get("error") or text or "turn failed"
                        )
                if payload.get("role") == "error" and not text.lower().startswith("[iris error"):
                    text = "[IRIS error] " + text
                record["reply"] = text
                # When the user can read the answer. The drain below keeps the
                # socket open while the reply is SPOKEN, which "seconds" counts.
                record["reply_at"] = time.monotonic()
                # Documents are emitted before the final reply; give a late
                # document frame a moment to arrive before closing. Skipped when
                # IRIS_EVAL_NO_DRAIN=1 (gate driver): reply_s is already captured
                # and browser cohorts render no documents.
                if not NO_DRAIN:
                    try:
                        while True:
                            extra = json.loads(await asyncio.wait_for(ws.recv(), timeout=2.0))
                            if extra.get("type") == "document:render":
                                p = extra.get("payload") or {}
                                if isinstance(p.get("content"), str):
                                    record["documents"].append(p["content"])
                    except (asyncio.TimeoutError, websockets.ConnectionClosed, ValueError):
                        pass
                break
    return record


# ── checking ─────────────────────────────────────────────────────────────────

def _is_error_reply(text: str) -> bool:
    head = text.strip().lower()[:200]
    return not head or any(head.startswith(m) or m in head[:80] for m in _ERROR_REPLY_MARKERS)


def _retire_taught_facts(fact_template: str) -> int:
    """Delete EARLIER runs' copies of this task's fact from the app store.

    The memory group is a RECALL test. Each run teaches a fact into the same
    persistent store and never retired the previous one, so the store piled up
    near-identical facts (measured 2026-10-29: 14 live `fern-green`, 11
    `kestrel-blue`, 20 `880417`) and the gate's result depended on how many
    prior runs existed - six runs on one commit gave 2/3, 2/3, 1/3, 0/3, 1/3,
    1/3. m02's fact is a FIXED number, so it could never be anything else.

    The template identifies the fact: `kestrel-blue-{run}` and
    `fern-green-{run}` keep a stable prefix; `880417` is the whole fact.
    Never raises - a failed retirement only makes the run noisier.
    """
    # Strip the trailing separator so the base name also matches stale agent
    # replies ("fern-green)" / "kestrel-blue."), not only the full fact
    # ("fern-green-ebaf"). Measured 2026-10-30: a stale cross-session chunk
    # said "green (fern-green)" and survived the `%fern-green-%` pattern.
    prefix = (fact_template.split("{run}")[0] or fact_template).rstrip("-_ ")
    # 3, not 5: "code-{run}" and "spot-{run}" are specific enough, and the
    # 5-char guard silently kept a prior run's code-c551 (measured 2026-10-30).
    if len(prefix) < 3:
        return 0
    like = f"%{prefix}%"
    try:
        # `python evals\run_evals.py` puts evals/ on sys.path, not the repo root.
        _root = str(Path(__file__).resolve().parents[1])
        if _root not in sys.path:
            sys.path.insert(0, _root)

        from backend.memory.config import resolve_memory_store_path
        from backend.memory.db import app_flush, app_memory_key, app_write
        from backend.memory.episodic import EpisodicStore

        st = EpisodicStore(db_path=str(resolve_memory_store_path()),
                           biometric_key=app_memory_key())
        removed = 0
        ids = [r[0] for r in st.db.execute(
            "SELECT rowid FROM context_chunks WHERE content LIKE ?", (like,))]
        for i in range(0, len(ids), 500):
            part = ids[i:i + 500]
            app_write(
                st.db,
                "DELETE FROM context_chunks WHERE rowid IN "
                f"({','.join('?' * len(part))})", part)
            removed += len(part)
        app_write(
            st.db,
            "DELETE FROM memory_chain WHERE insight LIKE ? OR result LIKE ? "
            "OR content LIKE ?", (like, like, like))
        # Episodes are the "<memory> Past successes" source. Without this the
        # direct path surfaces a PRIOR run's fact even after chunks and chain
        # are clean (measured 2026-10-30: 20 stale fern-green episodes, and m03
        # answered "Fern-green." over the current fern-green-ebaf).
        try:
            _ep_cols = {r[1] for r in st.db.execute("PRAGMA table_info(episodes)")}
            if "task_summary" in _ep_cols:
                app_write(st.db, "DELETE FROM episodes WHERE task_summary LIKE ?", (like,))
            if "full_content" in _ep_cols:
                app_write(st.db, "DELETE FROM episodes WHERE full_content LIKE ?", (like,))
        except Exception as _ep_exc:  # noqa: BLE001 - hygiene never fails a run
            log.warning("retire episodes failed for %r: %r", fact_template, _ep_exc)
        # The native `remember` tool writes mycelium_pins. A stale pin must
        # retire with the chunk/chain/episode rows, or it outranks the current
        # fact in <recent_facts>/recall_memory (measured 2026-10-30: the
        # preference probe returned the PRIOR run's fern-green-aa95).
        try:
            app_write(
                st.db,
                "DELETE FROM mycelium_pins WHERE title LIKE ? OR content LIKE ?",
                (like, like),
            )
        except Exception as _pin_exc:  # noqa: BLE001 - hygiene never fails a run
            log.warning("retire pins failed for %r: %r", fact_template, _pin_exc)
        app_flush(10.0)
        return removed
    except Exception as exc:  # noqa: BLE001 - never fail a run for hygiene
        log.warning("retire facts failed for %r: %r", fact_template, exc)
        return 0


def _retire_eval_chats() -> int:
    """Delete the harness's own synthetic chat threads before a memory run.

    The chat store keeps each conversation's assistant reply, so an OLDER eval
    thread still holds a wrong answer ("Green (specifically fern-green)") and
    the memory surface reads those turns. Recorded in
    ``scripts/clean_eval_memory.py`` from a live run: m03's ask answered "green"
    from three old eval chats after the memory chain was already clean.

    The memory gate must be answerable from MEMORY alone, so the chat store is
    cleared too. Eval threads are synthetic (titles "[eval]" / "[eval-seed]");
    real user threads never carry that prefix. Never raises.
    """
    db = Path(__file__).resolve().parents[1] / "data" / "conversations.db"
    if not db.exists():
        return 0
    try:
        import sqlite3

        con = sqlite3.connect(str(db))
        try:
            ids = [r[0] for r in con.execute(
                "SELECT id FROM conversations WHERE title LIKE '[eval%'").fetchall()]
            n = con.execute(
                "SELECT count(*) FROM messages WHERE conversation_id IN "
                "(SELECT id FROM conversations WHERE title LIKE '[eval%')"
            ).fetchone()[0]
            if not n and not ids:
                return 0
            # The T42 user-turn row carries thread_id = CONVERSATION id and no
            # session id (measured 2026-10-31), so the memory cleanup cannot find
            # it by 'eval-%'. Delete those chain rows while the ids are known,
            # or a finished eval's last fact keeps answering the next probe.
            if ids:
                try:
                    _root = str(Path(__file__).resolve().parents[1])
                    if _root not in sys.path:
                        sys.path.insert(0, _root)
                    from backend.memory.config import resolve_memory_store_path
                    from backend.memory.db import app_flush, app_memory_key, app_write
                    from backend.memory.episodic import EpisodicStore

                    st = EpisodicStore(
                        db_path=str(resolve_memory_store_path()),
                        biometric_key=app_memory_key(),
                    )
                    marks = ",".join("?" * len(ids))
                    app_write(
                        st.db,
                        f"DELETE FROM memory_chain WHERE thread_id IN ({marks})",
                        tuple(ids),
                    )
                    app_flush(10.0)
                except Exception as _mc_exc:  # noqa: BLE001 - hygiene, logged
                    log.warning("retire eval chain rows failed: %r", _mc_exc)
            con.execute(
                "DELETE FROM messages WHERE conversation_id IN "
                "(SELECT id FROM conversations WHERE title LIKE '[eval%')")
            con.execute("DELETE FROM conversations WHERE title LIKE '[eval%'")
            con.commit()
            return int(n)
        finally:
            con.close()
    except Exception as exc:  # noqa: BLE001 - never fail a run for hygiene
        log.warning("retire eval chats failed: %r", exc)
        return 0


def _retire_eval_memory() -> int:
    """Delete the harness's OLD synthetic memory rows before a memory run.

    The chat-store cleanup is not enough: every eval turn pair is also a
    ``context_chunks`` row under ``session_id = eval-*``. An old agent reply
    ("Green") can outrank the current fact in ``<cross_session_memory>`` even
    after the fact-specific retire is clean (measured 2026-10-30). Eval threads
    are synthetic; a real user session never starts with ``eval-``. Never raises.
    """
    try:
        _root = str(Path(__file__).resolve().parents[1])
        if _root not in sys.path:
            sys.path.insert(0, _root)
        from backend.memory.config import resolve_memory_store_path
        from backend.memory.db import app_flush, app_memory_key, app_write
        from backend.memory.episodic import EpisodicStore

        st = EpisodicStore(db_path=str(resolve_memory_store_path()),
                           biometric_key=app_memory_key())
        removed = 0
        for table, col in (
            ("context_chunks", "session_id"),
            ("memory_chain", "thread_id"),
            ("episodes", "session_id"),
        ):
            try:
                # A range, not LIKE 'eval-%': the same rows, but the binary-
                # collated column index can serve it. Deleted by rowid in
                # batches of 500 so the live store's one writer never holds the
                # write lock for a whole-table delete (2026-11-09 audit).
                ids = [r[0] for r in st.db.execute(
                    f"SELECT rowid FROM {table} WHERE {col} >= 'eval-' AND {col} < 'eval.'")]
                for i in range(0, len(ids), 500):
                    part = ids[i:i + 500]
                    app_write(st.db, f"DELETE FROM {table} WHERE rowid IN "
                                     f"({','.join('?' * len(part))})", part)
                removed += len(ids)
            except Exception as exc:  # noqa: BLE001 - one table never fails the run
                log.warning("retire eval memory %s failed: %r", table, exc)
        app_flush(10.0)
        return removed
    except Exception as exc:  # noqa: BLE001 - never fail a run for hygiene
        log.warning("retire eval memory failed: %r", exc)
        return 0


def _check_patterns(task: dict, text: str) -> list:
    missing = []
    for pattern in task.get("reply_patterns") or []:
        if not re.search(pattern, text, re.IGNORECASE):
            missing.append(pattern)
    # CLM T5.1: a recall that names the OTHER time frame's / domain's value is wrong,
    # even when the right one is also in the reply.
    for pattern in task.get("reject_patterns") or []:
        if re.search(pattern, text, re.IGNORECASE):
            missing.append(f"rejected: {pattern}")
    return missing


def _run_hidden_tests(task: dict, workdir: Path) -> tuple:
    hidden_src = FIXTURES_DIR / task["id"] / "hidden"
    if not hidden_src.is_dir():
        return True, "no hidden tests"
    target = workdir / HIDDEN_DIRNAME
    if target.exists():
        shutil.rmtree(target, ignore_errors=True)
    shutil.copytree(hidden_src, target)
    # Shared helpers, plus the untouched fixture repo so a test can prove a
    # file the agent was told not to change is still byte-for-byte original.
    shutil.copy2(FIXTURES_DIR / "_shared" / "conftest.py", target / "conftest.py")
    shutil.copytree(FIXTURES_DIR / task["id"] / "repo", target / "originals")
    env = dict(os.environ, EVAL_WORKDIR=str(workdir), PYTHONDONTWRITEBYTECODE="1")
    try:
        proc = subprocess.run(
            [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider",
             "--rootdir", str(target), "--ignore", str(target / "originals"), str(target)],
            cwd=workdir, capture_output=True, text=True, timeout=180, env=env,
        )
    except subprocess.TimeoutExpired:
        return False, "hidden tests timed out"
    tail = (proc.stdout or proc.stderr).strip().splitlines()[-1:] or [""]
    return proc.returncode == 0, tail[0][:200]


def _prepare_workdir(task: dict, run_dir: Path) -> Path:
    workdir = run_dir / task["id"]
    src = FIXTURES_DIR / task["id"] / "repo"
    if not src.exists():
        # The calibration traffic shares ONE repo: a distinct decision row
        # comes from a distinct PROMPT, not from a distinct workdir, so 240
        # copies of the same small project are wasted disk and time.
        src = FIXTURES_DIR / "_calibration" / "repo"
    shutil.copytree(src, workdir)
    return workdir


# ── the run ──────────────────────────────────────────────────────────────────

def _load_tasks(groups: list, ids: list) -> list:
    tasks = json.loads(TASKS_FILE.read_text(encoding="utf-8"))["tasks"]
    if groups:
        tasks = [t for t in tasks if t["group"] in groups]
    if ids:
        tasks = [t for t in tasks if t["id"] in ids]
    return tasks


def _preflight(tasks: list, check_model: bool) -> str | None:
    # A HEALTHY backend can be slow to answer HERE: /health blocks while the
    # boot chain runs, and phonon-2's cold load saturates the hard disk for
    # ~100 s. On 2026-10-16 two runs were aborted at this line with the backend
    # perfectly healthy - it answered in 226 ms moments later. So retry, and
    # give each attempt the same 30 s the readiness wait uses. Bounded at ~105 s.
    last_exc = None
    for _ in range(3):
        try:
            _http("GET", "/health", timeout=30)
            last_exc = None
            break
        except Exception as exc:
            last_exc = exc
            time.sleep(5)
    if last_exc is not None:
        return f"backend is not answering on {HTTP_BASE}: {last_exc}"
    if check_model and _tool_role_is_local() and not _port_open(LOCAL_MODEL_PORT):
        return (f"the tool role is bound to a local model, but nothing accepts "
                f"connections on 127.0.0.1:{LOCAL_MODEL_PORT}. Load the model in the "
                f"Models card, or pass --no-model-check to measure without it.")
    missing = [t["id"] for t in tasks
               if t["group"] == "coding" and not (FIXTURES_DIR / t["id"] / "repo").is_dir()]
    if missing:
        return f"fixtures missing for: {', '.join(missing)}"
    bad = [p for p in (_workdir_problem(t) for t in tasks) if p]
    if bad:
        return f"{len(bad)} task(s) cannot be run safely: {'; '.join(bad[:5])}"
    return None


async def _run(tasks: list, keep: bool, done: list) -> list:
    run_id = time.strftime("%Y%m%d-%H%M%S")
    run_dir = EVAL_ROOT / run_id
    run_dir.mkdir(parents=True, exist_ok=True)

    original_mode = _http("GET", "/api/mode").get("mode")
    # Restore the STORED list, not GET's view of it: with no stored projects
    # GET synthesizes a default entry, which must not be written back.
    try:
        original_projects = json.loads(IRIS_CONFIG.read_text(encoding="utf-8")).get("projects") or []
    except (OSError, ValueError):
        original_projects = []
    def _register_eval_root(path: Path) -> None:
        _http("POST", "/api/projects", {"projects": [
            p for p in original_projects if p.get("id") != EVAL_PROJECT_ID] + [{
                "id": EVAL_PROJECT_ID, "name": "IRIS evals", "path": str(path),
                "mode": "developer", "driveType": "local",
            }]})

    _register_eval_root(EVAL_ROOT)
    current_mode = None
    results = list(done)
    # Retire the harness's OLD synthetic chats ONCE, before the group starts.
    # (Deleting a conversation mid-run once appeared to break the turn context:
    # three back-to-back memory groups on the same code all scored 0/3.)
    # EVERY run, not only memory tasks (2026-11-09): coding runs never retired,
    # so evidence._memory_facts (a cross-session recall leg) put earlier runs'
    # "The project is in ...\iris-evals\<old run>\<task>" into node prompts;
    # the model passed that dead folder as run_command cwd ([WinError 267]),
    # then `cwd=..`, and a c14 run read another task's hidden tests: FAIL.
    _pre = _retire_eval_chats()
    if _pre:
        log.info("retired %d eval chat messages before the run", _pre)
    _pre_mem = _retire_eval_memory()
    log.info("retired %d eval memory rows before the run", _pre_mem)
    try:
        for i, task in enumerate(tasks, 1):
            if task["mode"] != current_mode:
                # Developer mode sets up a git worktree (bounded at 20 s server-side).
                _http("POST", "/api/mode", {"mode": task["mode"]}, timeout=60)
                current_mode = task["mode"]
            log.info("[%d/%d] %s (%s, %s)", i, len(tasks), task["id"], task["group"], task["mode"])

                    # The dev_cli path BINDS a workdir (the agent edits files there), so the
            # workdir follows the PATH, not the group: the calibration traffic is a
            # dev_cli group and got "Workdir does not exist: None" (measured
            # 2026-11-02, 100 no-op tasks).
            if task.get("path") == "dev_cli" and not keep:
                # An earlier task's folder (and its graded _eval_hidden tests) is
                # not this task's business: a shell command can still reach a
                # sibling folder, so it is removed before the next task starts.
                for _old in run_dir.iterdir():
                    shutil.rmtree(_old, ignore_errors=True)
            workdir = _prepare_workdir(task, run_dir) if task.get("path") == "dev_cli" else None
            if workdir is not None:
                # The registered root is THIS task's folder, as a user's project
                # is (2026-11-09). With the whole iris-evals tree registered,
                # `read_file ../c10_create_module/_eval_hidden/test_hidden.py`
                # and `pytest ../c08_write_tests/...` stayed inside a registered
                # root: c12 read and ran other tasks' hidden tests, hit the
                # 12-call step limit three times, reply 420 s against 22 s.
                _register_eval_root(workdir)
            # The leak check needs the SAME baseline rule as the workdir: a task
            # that binds a workdir can touch the repo, so the baseline is the repo
            # status before THAT task. With an empty baseline the check reported
            # the whole repo status as a leak (measured 2026-11-02: 4990 files).
            # Developer mode can edit the repo with or without a bound workdir (2026-11-22).
            check_leaks = workdir is not None or task.get("mode") == "developer"
            before = _repo_status() if check_leaks else set()
            leaks: list = []

            # Memory-group hygiene (2026-10-28, from the first A/B): each run
            # teaches a FRESH fact. Repeated runs against the live store taught
            # the SAME facts, and one pathological run wrote 20+ "green or
            # blue?" chain rows that matched every later m03 ask and misled the
            # model. A per-run suffix in the fact (task["fact"] carries
            # "{run}") makes this run's fact unique: no earlier run's memory
            # can answer it, and no old row can collide with the grading
            # pattern. The task's REQUIREMENT is unchanged - recall the taught
            # fact - only the fact's identity is per-run.
            if task.get("fact"):
                _run_tag = uuid.uuid4().hex[:4]
                _fact = str(task["fact"]).replace("{run}", _run_tag)
                _fact2 = str(task.get("fact2") or "").replace("{run}", _run_tag)

                def _sub(s: str) -> str:
                    return s.replace("{fact}", _fact).replace("{fact2}", _fact2).replace("{run}", _run_tag)

                task = {
                    **task,
                    "prompt": _sub(task["prompt"]),
                    "reply_patterns": [_sub(p) for p in task.get("reply_patterns", [])],
                    "reject_patterns": [_sub(p) for p in task.get("reject_patterns", [])],
                }
                if task.get("seed_prompt"):
                    task["seed_prompt"] = _sub(task["seed_prompt"])
                if task.get("seed_prompts"):
                    task["seed_prompts"] = [_sub(s) for s in task["seed_prompts"]]
                # the run's own facts, for grading from the view (context_report --dumps)
                task["_facts"] = [f for f in (_fact, _fact2) if f]
                log.info("    fresh fact for %s", task["id"])
                _retired = _retire_taught_facts(str(task["fact"]))
                if _retired:
                    log.info("    retired %d earlier %s rows", _retired, task["id"])

            started = time.monotonic()
            ask_started = None
            conv_id = None
            seed_note = None
            try:
                # A backend still busy with the previous turn can be slow here;
                # that fails this task, never the whole run.
                conv = _http("POST", "/api/conversations",
                             {"title": f"[eval] {task['id']}"}, timeout=90)
                conv_id = conv.get("id") or conv.get("conversation_id")
                # REQ-6 AC3 (T24): a memory task teaches a fact in an EARLIER
                # thread (the seed turn, its own conversation), then asks in
                # this NEW one. The only way to answer is memory: the facts are
                # invented for the task and exist nowhere else. A failed seed
                # fails the task - the fact was never taught.
                # CLM T5.1: `seed_prompts` = several EARLIER threads in order (time frame:
                # the order is the point; domain: similar words in two domains), each in
                # its own conversation, `seed_gap_s` apart so their timestamps differ.
                _seeds = ([task["seed_prompt"]] if task.get("seed_prompt") else []) \
                    + list(task.get("seed_prompts") or [])
                for _si, _sp in enumerate(_seeds):
                    if seed_note and seed_note != "seeded":
                        break
                    if _si and task.get("seed_gap_s"):
                        await asyncio.sleep(float(task["seed_gap_s"]))
                    try:
                        seed_conv = _http("POST", "/api/conversations",
                                          {"title": f"[eval-seed] {task['id']}"}, timeout=90)
                        seed_conv_id = seed_conv.get("id") or seed_conv.get("conversation_id")
                        seed_task = {**task, "id": f"{task['id']}-seed{_si + 1 if _si else ''}",
                                     "prompt": _sp}
                        seed_rec = await _run_turn(seed_task, seed_conv_id, None,
                                                   float(task.get("seed_timeout_s", 300)))
                        # An [IRIS error] reply is NOT a taught fact: the first
                        # live run marked 401-error seeds "seeded" and the ask
                        # measured nothing. The same error-reply check the ask
                        # turn gets applies to the seed.
                        if (seed_rec.get("reply") and not seed_rec["timed_out"]
                                and not _is_error_reply(seed_rec["reply"])):
                            seed_note = "seeded"
                        else:
                            seed_note = (f"seed failed: {seed_rec.get('ws_error') or 'no reply'}"
                                         if not seed_rec.get("reply") or seed_rec["timed_out"]
                                         else f"seed failed: error reply "
                                              f"{seed_rec['reply'][:80]!r}")
                    except Exception as exc:
                        seed_note = f"seed failed: {type(exc).__name__}: {exc}"
                # CLM T2.7: a task with `prior_turns` is multi-turn. Each earlier turn is a
                # real turn in THIS conversation and THIS session (so the history exists
                # when the ask comes); a turn is {"text": ...} or {"fixture": "<path under
                # evals/fixtures>"} (long pasted text kept out of tasks.json). A prior turn
                # that errors or times out fails the task: the ask would measure nothing.
                _client = None
                if task.get("prior_turns"):
                    _client = f"eval-{task['id']}-{uuid.uuid4().hex[:6]}"
                    for _k, _pt in enumerate(task["prior_turns"], 1):
                        _txt = (_pt.get("text") if "text" in _pt else
                                (FIXTURES_DIR / _pt["fixture"]).read_text(encoding="utf-8"))
                        _prec = await _run_turn(
                            {**task, "id": f"{task['id']}-t{_k}", "prompt": _txt}, conv_id, None,
                            float(task.get("prior_timeout_s", 600)), client_id=_client)
                        if (not _prec.get("reply") or _prec["timed_out"]
                                or _is_error_reply(_prec["reply"])):
                            seed_note = (f"prior turn {_k} failed: "
                                         f"{_prec.get('ws_error') or _prec.get('reply', '')[:80] or 'no reply'}")
                            break
                # Time the ASK alone. `reply_s` includes the seed + setup, which
                # made a 1.3 s recall look like 40 s. Keep both: the standard
                # uses reply_s, the recall latency is reply_s_ask.
                ask_started = time.monotonic()
                rec = await _run_turn(task, conv_id, workdir, float(task.get("timeout_s", 900)),
                                      client_id=_client)
            except Exception as exc:  # a broken socket is a failed task, not a crashed run
                rec = {"reply": "", "documents": [], "event_counts": {}, "tools": [],
                       "permissions": 0, "questions": 0, "timed_out": False,
                       "ws_error": f"{type(exc).__name__}: {exc}"}
            seconds = round(time.monotonic() - started, 1)
            reply_s = round(rec["reply_at"] - started, 1) if rec.get("reply_at") else None
            reply_s_ask = (
                round(rec["reply_at"] - ask_started, 1)
                if rec.get("reply_at") and ask_started else None
            )

            text = "\n\n".join([rec["reply"], *rec["documents"]])
            notes = []
            if seed_note and seed_note != "seeded":
                # a failed seed fails the task: the fact was never taught, so
                # the ask measures nothing. A SEEDED task is not a note - notes
                # fail tasks (passed = not notes).
                notes.append(seed_note)
            if rec["timed_out"]:
                notes.append("timed out")
            if rec["ws_error"]:
                notes.append(rec["ws_error"])
            if _is_error_reply(rec["reply"]) and not rec["documents"]:
                notes.append("error or empty reply")
            missing = _check_patterns(task, text)
            if missing:
                notes.append(f"missing: {missing}")
            passed = not notes
            if workdir is not None:
                ok, detail = _run_hidden_tests(task, workdir)
                notes.append(f"hidden: {detail}")
                passed = passed and ok
            if check_leaks:
                # Counted, not failed: the owner's own edits during a run show up here too.
                leaks = sorted(_repo_status() - before)
                if leaks:
                    notes.append(f"LEAK into IRIS repo: {leaks[:5]}")
            # depth_met/v3 (oracle.md 7.5): report the turn's verdict so the
            # backend labels its HELD depth_met shadow rows with what actually
            # happened (the hidden tests) instead of the loop's own grade - a
            # rule over inputs the model never sees (measured oof AUROC 0.40).
            # Best-effort: a failed POST never fails the task.
            if rec.get("turn_id"):
                try:
                    _http("POST", "/api/eval/verdict",
                          {"turn_id": rec["turn_id"], "passed": bool(passed),
                           "needs_web": _needs_web(task)},
                          timeout=10)
                except Exception:
                    pass
            web_used = any(h in t.lower() for t in rec["tools"] for h in _WEB_TOOL_HINTS) or any(
                k.startswith("crawler_") for k in rec["event_counts"])

            results.append({
                "id": task["id"], "group": task["group"], "passed": passed,
                "seconds": seconds, "reply_s": reply_s, "reply_s_ask": reply_s_ask,
                "notes": notes, "conversation_id": conv_id,
                "turn_id": rec.get("turn_id"),
                "seed": seed_note,
                "facts": task.get("_facts"),
                "workdir": str(workdir) if workdir else None,
                "tools": rec["tools"], "web_used": web_used,
                "permissions": rec["permissions"], "questions": rec["questions"],
                "reply_head": rec["reply"][:400], "event_counts": rec["event_counts"],
                "shell_syntax_errors": rec.get("shell_syntax_errors", 0),
                "repo_leaks": leaks,
            })
            log.info("    %s in %.0fs (reply at %ss, ask %ss)  %s",
                     "PASS" if passed else "FAIL", seconds, reply_s, reply_s_ask,
                     "; ".join(notes))
            _write_results(results, PARTIAL_FILE)
            if not passed and not _backend_alive():
                # Every later task would fail for a reason that says nothing
                # about the agent. Stop; `--resume` continues from here.
                results.pop()
                _write_results(results, PARTIAL_FILE)
                log.error("backend stopped answering during %s; run stopped. "
                          "Restart the backend and rerun with --resume.", task["id"])
                break
    finally:
        try:
            _http("POST", "/api/projects", {"projects": original_projects}, timeout=90)
            if original_mode:
                _http("POST", "/api/mode", {"mode": original_mode}, timeout=60)
        except Exception as exc:
            log.error("could not restore mode/projects: %s (mode was %r)", exc, original_mode)
        if not keep:
            shutil.rmtree(run_dir, ignore_errors=True)
    return results


def _write_results(results: list, path: Path) -> dict:
    payload = {
        "recorded_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "models": _model_bindings(),
        "summary": _summary(results),
        "results": results,
    }
    path.parent.mkdir(exist_ok=True)
    path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    return payload


# ── standards: measured results we do not regress from ───────────────────────
# `--record-standard` stores each task's pass flag and reply_s from a clean
# run; every later run is compared with it. Why each number is what it is, and
# how it was reached, is in docs/audits/2026-09-29/PROGRESS.md ("Standards").
#
# A reply may be this much slower than its standard before it counts as a
# regression. Physical reason: the Brain is a cloud model whose per-call time
# varies run to run (the same c07 planning call measured 13 s and 19 s on
# 2026-09-29), so a tighter bound would report model weather, not our code.
_REPLY_TOLERANCE = 1.5
_REPLY_SLACK_S = 10.0


def _check_standards(results: list) -> list:
    if not STANDARDS_FILE.is_file():
        return []
    std = json.loads(STANDARDS_FILE.read_text(encoding="utf-8")).get("tasks") or {}
    regressions = []
    for r in results:
        s = std.get(r["id"])
        if not s:
            continue
        if s.get("passed") and not r["passed"]:
            regressions.append(f"{r['id']}: PASS in the standard, FAIL now")
        limit = s.get("reply_s")
        got = r.get("reply_s")
        if limit and got is not None and got > limit * _REPLY_TOLERANCE + _REPLY_SLACK_S:
            regressions.append(
                f"{r['id']}: reply_s {got}s > standard {limit}s x{_REPLY_TOLERANCE} "
                f"+ {_REPLY_SLACK_S:.0f}s"
            )
    return regressions


def _record_standard(results: list, source: Path) -> None:
    """Merge this run's tasks into the standard (a subset run updates only its tasks)."""
    payload = {"tasks": {}}
    if STANDARDS_FILE.is_file():
        payload = json.loads(STANDARDS_FILE.read_text(encoding="utf-8"))
    for r in results:
        payload["tasks"][r["id"]] = {
            "passed": bool(r["passed"]), "reply_s": r.get("reply_s"),
            "source": source.name, "models": _model_bindings(),
        }
    payload["recorded_at"] = time.strftime("%Y-%m-%dT%H:%M:%S")
    payload["why"] = "docs/audits/2026-09-29/PROGRESS.md -> Standards"
    STANDARDS_FILE.write_text(json.dumps(payload, indent=2), encoding="utf-8")


def _summary(results: list) -> dict:
    groups: dict = {}
    for r in results:
        g = groups.setdefault(r["group"], {"passed": 0, "total": 0})
        g["total"] += 1
        g["passed"] += int(r["passed"])
    return groups


def main() -> int:
    ap = argparse.ArgumentParser(description="IRIS execution pass-rate harness")
    ap.add_argument("--group", action="append",
                    choices=["coding", "research", "browser", "browser_goal", "browser_data", "memory", "calibration", "context"], default=[])
    ap.add_argument("--task", action="append", default=[], help="task id (repeatable)")
    ap.add_argument("--record-baseline", action="store_true")
    ap.add_argument("--record-standard", action="store_true",
                    help="store this run's pass flags and reply_s as the standard (evals/standards.json)")
    ap.add_argument("--keep-workdirs", action="store_true")
    ap.add_argument("--no-model-check", action="store_true")
    ap.add_argument("--resume", action="store_true",
                    help="skip tasks already recorded in results/partial.json")
    args = ap.parse_args()

    tasks = _load_tasks(args.group, args.task)
    done: list = []
    if args.resume and PARTIAL_FILE.is_file():
        done = json.loads(PARTIAL_FILE.read_text(encoding="utf-8")).get("results") or []
        finished = {r["id"] for r in done}
        tasks = [t for t in tasks if t["id"] not in finished]
        log.info("resuming: %d task(s) already recorded, %d to run", len(done), len(tasks))
    if not tasks and not done:
        log.error("no tasks selected")
        return 2
    problem = _preflight(tasks, check_model=not args.no_model_check)
    if problem:
        log.error("preflight: %s", problem)
        return 4

    results = asyncio.run(_run(tasks, args.keep_workdirs, done))
    summary = _summary(results)

    print("\n" + "-" * 72)
    for r in results:
        _reply = f"{r['reply_s']:.0f}s" if r.get("reply_s") is not None else "-"
        print(f"{'PASS' if r['passed'] else 'FAIL'}  {r['id']:<28} {r['seconds']:>7.0f}s  "
              f"reply {_reply:>5}  {'web ' if r['web_used'] else ''}{'; '.join(r['notes'])[:120]}")
    print("-" * 72)
    for group, g in summary.items():
        print(f"{group:<10} {g['passed']}/{g['total']}")
    print(f"shell syntax errors: {sum(r.get('shell_syntax_errors', 0) for r in results)}")
    _leaky = [r["id"] for r in results if r.get("repo_leaks")]
    print(f"repo leaks: {len(_leaky)} task(s)" + (f" - {', '.join(_leaky[:8])}" if _leaky else ""))

    out = RESULTS_DIR / f"{time.strftime('%Y%m%d-%H%M%S')}.json"
    _write_results(results, out)
    PARTIAL_FILE.unlink(missing_ok=True)
    print(f"results: {out}")
    if args.record_baseline:
        _write_results(results, BASELINE_FILE)
        print(f"baseline: {BASELINE_FILE}")
    regressions = _check_standards(results)
    print("-" * 72)
    if regressions:
        print(f"STANDARDS: {len(regressions)} regression(s)")
        for line in regressions:
            print(f"  REGRESSION  {line}")
    else:
        print("STANDARDS: no regression" if STANDARDS_FILE.is_file() else "STANDARDS: none recorded")
    if args.record_standard:
        _record_standard(results, out)
        print(f"standard: {STANDARDS_FILE}")
        return 0
    return 5 if regressions else 0


if __name__ == "__main__":
    sys.exit(main())
