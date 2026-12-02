"""Resume tickets - the agent continues its task after a restart (self-heal step 2, owner 2026-12-02: "the agent
continues at all times"; design docs/plans/2026-12-02-self-heal-keeper-design.md section 6).

A user turn writes a ticket when it starts (TurnEmitter with notify_end) and removes it when it ends - ANY end: done,
failed or cancelled. A ticket that survives means the backend died mid-turn (a crash, a hang the keeper restarted,
an update). At the next start ``resume_all`` puts ONE turn into that conversation: why IRIS restarted (the keeper's
last_exit.json), what was asked, and "check what is already done, then finish" - so a send is not repeated.

Bounded: at most MAX_TICKETS live tickets, a ticket older than MAX_AGE_S is dropped, and a task resumed
MAX_RESUMES times without finishing is not resumed again (a task that kills the backend every time would loop
forever) - the owner gets a notification instead. The file is tiny and written in place (os.replace) at turn start
and end: it must be on disk BEFORE a crash, so it is not on a lane.
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import threading
import time
from pathlib import Path
from typing import Any, Dict, List

logger = logging.getLogger("resume_ticket")

MAX_TICKETS = 10
MAX_AGE_S = 6 * 3600
MAX_RESUMES = 3
START_DELAY_S = 20.0   # let the models and the connections come up first
RESUME_MARK = re.compile(r"^\[IRIS restarted - resume (\d+)\]")
_lock = threading.Lock()


def keeper_dir() -> Path:
    env = os.environ.get("IRIS_KEEPER_DIR")
    if env:
        return Path(env)
    return Path(r"D:\IRIS\keeper") if Path(r"D:\IRIS").is_dir() else Path(__file__).resolve().parents[2] / "data" / "keeper"


def _path() -> Path:
    return keeper_dir() / "resume.json"


def _load() -> Dict[str, Dict[str, Any]]:
    try:
        data = json.loads(_path().read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as exc:
        logger.warning("[resume] tickets unreadable (%r): starting empty", exc)
        return {}


def _save(tickets: Dict[str, Dict[str, Any]]) -> None:
    p = _path()
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(tickets, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, p)


def write(turn_id: str, conversation_id: str, prompt: str) -> None:
    """A user turn started. Never raises (a ticket never blocks a turn)."""
    try:
        if not (prompt or "").strip() or not conversation_id:
            return
        m = RESUME_MARK.match(prompt.strip())
        resumes = int(m.group(1)) if m else 0
        original = _original(prompt) if m else prompt
        with _lock:
            t = _load()
            t[str(turn_id)] = {"conversation_id": str(conversation_id), "prompt": original[:2000],
                               "resumes": resumes, "at": time.time()}
            while len(t) > MAX_TICKETS:
                t.pop(min(t, key=lambda k: t[k].get("at", 0)))
            _save(t)
    except Exception as exc:  # noqa: BLE001
        logger.warning("[resume][%s] ticket not written: %r", turn_id, exc)


def clear(turn_id: str) -> None:
    """The turn ended (any status). Never raises."""
    try:
        with _lock:
            t = _load()
            if t.pop(str(turn_id), None) is not None:
                _save(t)
    except Exception as exc:  # noqa: BLE001
        logger.warning("[resume][%s] ticket not cleared: %r", turn_id, exc)


def mark_restart_requested(reason: str) -> int:
    """The agent asked the keeper for a restart (scripts/keeper_request.py): mark the live tickets, so the resumed turn
    is told the restart is DONE and does not ask again. Returns how many were marked. Never raises."""
    try:
        with _lock:
            t = _load()
            for v in t.values():
                v["restart_requested"] = str(reason)[:300]
            if t:
                _save(t)
            return len(t)
    except Exception as exc:  # noqa: BLE001
        logger.warning("[resume] restart mark failed: %r", exc)
        return 0


def _original(prompt: str) -> str:
    """The user's request inside a resume prompt."""
    m = re.search(r"The request was: «(.*)»", prompt, re.S)
    return m.group(1) if m else prompt


def resume_prompt(ticket: Dict[str, Any], why: str) -> str:
    n = int(ticket.get("resumes", 0)) + 1
    asked = ticket.get("restart_requested")
    cause = (f"YOU asked for this restart ({asked}) and it is DONE - do not request it again" if asked
             else f"the backend restarted ({why})")
    return (f"[IRIS restarted - resume {n}] Your previous turn in this conversation stopped because {cause}. "
            f"The request was: «{ticket.get('prompt', '')}». Check what was already done - do not repeat an action "
            f"that already happened, such as sending a message - then finish the request.")


def _why() -> str:
    try:
        rec = json.loads((keeper_dir() / "last_exit.json").read_text(encoding="utf-8"))
        return str(rec.get("why") or "a restart")
    except (OSError, ValueError):
        return "a restart"


def take_pending() -> List[Dict[str, Any]]:
    """The tickets to resume now (removed from the file), newest last. Stale ones are dropped."""
    with _lock:
        t = _load()
        if not t:
            return []
        now = time.time()
        out = [dict(v, turn_id=k) for k, v in sorted(t.items(), key=lambda kv: kv[1].get("at", 0))
               if now - float(v.get("at", 0)) <= MAX_AGE_S]
        _save({})
    return out


def _healthy() -> bool:
    import http.client

    try:
        conn = http.client.HTTPConnection("127.0.0.1", int(os.environ.get("IRIS_BACKEND_PORT", "8090")), timeout=3)
        try:
            conn.request("GET", "/health")
            return conn.getresponse().status == 200
        finally:
            conn.close()
    except OSError:
        return False


async def resume_all() -> int:
    """At backend start: run one resume turn per surviving ticket, one after another. Returns how many ran.
    It starts as soon as the backend answers /health (2026-12-02: a fixed 20 s wait was 20 s of a 1 min 42 s
    recovery); START_DELAY_S is only the upper bound."""
    if not await asyncio.to_thread(lambda: _path().exists()):
        return 0
    waited = 0.0
    while waited < START_DELAY_S * 3 and not await asyncio.to_thread(_healthy):
        await asyncio.sleep(1.0)
        waited += 1.0
    tickets = await asyncio.to_thread(take_pending)
    if not tickets:
        return 0
    why = _why()
    ran = 0
    for tk in tickets:
        if int(tk.get("resumes", 0)) >= MAX_RESUMES:
            try:
                from backend import notifications

                notifications.notify("error", "A task stopped IRIS again and again", source="crash", message=(
                    f"It was resumed {MAX_RESUMES} times and never finished, so IRIS stopped resuming it: "
                    f"{str(tk.get('prompt', ''))[:200]}"), key=f"resume-stop:{tk.get('turn_id')}")
            except Exception as exc:  # noqa: BLE001
                logger.warning("[resume] stop notice failed: %r", exc)
            continue
        try:
            from backend.api.chat import ChatRequest, chat

            logger.info("[resume][%s] resuming in conv=%s (resume %d): %s", tk.get("turn_id"),
                        tk.get("conversation_id"), int(tk.get("resumes", 0)) + 1, why)
            await chat(ChatRequest(text=resume_prompt(tk, why), thread_id=tk["conversation_id"], speak=False))
            ran += 1
        except Exception as exc:  # noqa: BLE001 - one ticket never stops the next
            logger.warning("[resume][%s] resume failed: %r", tk.get("turn_id"), exc)
    return ran
