"""Oracle notifications (owner, 2026-11-30: "however a new job surfaces, it needs to be part of notifications").

One daemon thread checks, at start (after a delay) and every WATCH_INTERVAL_S, never while a turn runs:

  * a NEW job: a declared consumer this machine has not announced yet -> "New Oracle job: <word>";
  * a READY job: one that may now be switched on from the Oracle tab (the API's own readiness check) and was not
    ready at the last check -> "<word> is ready to decide".

Both link to the job's sector ("memory:oracle:<consumer>"). What was announced is kept in
data/oracle_known_consumers.json; the FIRST run seeds it silently (the jobs that exist today are not "new").
The work is two small file reads plus one bounded ledger read (oracle_summary, ~0.3 s warm), off the answer path.
"""
from __future__ import annotations

import json
import logging
import os
import threading
import time
from pathlib import Path
from typing import Callable, Optional

logger = logging.getLogger(__name__)

STATE_PATH = Path(__file__).resolve().parents[2] / "data" / "oracle_known_consumers.json"
WATCH_DELAY_S = 60.0
WATCH_INTERVAL_S = 600.0
TURN_WAIT_S = 300.0


def _load() -> Optional[dict]:
    try:
        d = json.loads(STATE_PATH.read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else None
    except FileNotFoundError:
        return None
    except (OSError, ValueError) as exc:
        logger.warning("[oracle_watch] state unreadable, reseeding: %r", exc)
        return None


def _save(d: dict) -> None:
    STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
    tmp = STATE_PATH.with_name(STATE_PATH.name + ".tmp")
    tmp.write_text(json.dumps(d, indent=1, sort_keys=True), encoding="utf-8")
    tmp.replace(STATE_PATH)


def check(summary: Optional[Callable[[], dict]] = None) -> list:
    """One check; returns the notification rows it made. Never raises."""
    try:
        from backend import notifications
        from backend.agent import decision_engine as de

        if summary is None:
            from backend.api.memory import oracle_summary as summary  # noqa: PLC0415
        rows = [c for c in summary()["consumers"] if not c.get("retired")]
        declared = sorted(c["consumer"] for c in rows if c["consumer"] in de.CONSUMER_DECLARATIONS)
        ready = sorted(c["consumer"] for c in rows if c.get("ready"))
        prev = _load()
        if prev is None:                     # first run on this machine: today's jobs are not "new"
            _save({"known": declared, "ready": ready, "seeded_at": time.time()})
            logger.info("[oracle_watch] seeded %d jobs, %d ready", len(declared), len(ready))
            return []
        made = []
        by = {c["consumer"]: c for c in rows}
        for cid in declared:
            if cid not in prev.get("known", []):
                c = by[cid]
                made.append(notifications.notify(
                    "alert", f"New Oracle job: {c.get('word') or cid}",
                    f"{(c.get('job_question') or '').rstrip('?')}? It starts by watching, and learns from your use.",
                    link=f"memory:oracle:{cid}", key=f"oracle:new:{cid}", source="oracle"))
        for cid in ready:
            if cid not in prev.get("ready", []):
                c = by[cid]
                made.append(notifications.notify(
                    "alert", f"{c.get('word') or cid} is ready to decide",
                    c.get("ready_why") or "It earned every part of the bar.",
                    link=f"memory:oracle:{cid}", key=f"oracle:ready:{cid}:{c.get('stamp')}", source="oracle"))
        first_seen = dict(prev.get("first_seen") or {})
        for cid in declared:
            if cid not in prev.get("known", []):
                first_seen[cid] = time.time()
        _save({"known": sorted(set(prev.get("known", [])) | set(declared)), "ready": ready,
               "seeded_at": prev.get("seeded_at"), "first_seen": first_seen})
        return [m for m in made if m]
    except Exception as exc:  # noqa: BLE001 - a watcher never breaks anything
        logger.warning("[oracle_watch] check failed: %r", exc)
        return []


NEW_FOR_S = 7 * 86400


def new_since() -> dict:
    """{consumer: first_seen} for the jobs announced in the last 7 days (the tab's "new" mark). Seeded jobs never."""
    d = _load() or {}
    now = time.time()
    return {c: t for c, t in (d.get("first_seen") or {}).items() if isinstance(t, (int, float)) and now - t < NEW_FOR_S}


def _loop(delay_s: float, interval_s: float, turn_running: Callable[[], bool]) -> None:
    time.sleep(delay_s)
    while True:
        deadline = time.monotonic() + TURN_WAIT_S
        while turn_running() and time.monotonic() < deadline:   # no store read while a turn runs
            time.sleep(2.0)
        check()
        time.sleep(interval_s)


def start(turn_running: Callable[[], bool]) -> Optional[threading.Thread]:
    """Start the daemon thread. Off with IRIS_ORACLE_WATCH=0. Never raises."""
    try:
        if os.environ.get("IRIS_ORACLE_WATCH", "1").strip() == "0":
            logger.info("[oracle_watch] off (IRIS_ORACLE_WATCH=0)")
            return None
        t = threading.Thread(target=_loop, args=(WATCH_DELAY_S, WATCH_INTERVAL_S, turn_running), daemon=True,
                             name="iris-oracle-watch")
        t.start()
        return t
    except Exception as exc:  # noqa: BLE001
        logger.warning("[oracle_watch] not started: %r", exc)
        return None
