"""App notifications: the rows the chat view's and the dashboard's notification panel show.

The panel (components/chat/NotificationsPanel.tsx) was built with nothing behind it (2026-11-30):
the only rows were two client-made notices, and the gateway's own {"type": "notification"} sends
were dropped by the frontend. This module is the backend half:

  notify(kind, title, message, link=, key=)   make one row, persist it, push it
  list_rows / mark_read / clear               what the REST routes (backend/api/notifications.py) serve

  * Push: {"type": "notification:new", "payload": row} through the one any-thread WebSocket sender
    (memory_live.ws_broadcast). No client connected = the row still lands in the store; the panel
    loads it on the next start.
  * Store: data/notifications.json, newest first, at most MAX_ROWS rows, written atomically (temp +
    rename) by ONE writer, the "notifications" lane - notify() never blocks and never raises.
  * key: a row with a key that is already stored is not made again (an event that is re-detected,
    e.g. "oracle:new:<consumer>" on every backend start, notifies once).
  * kind: the panel's closed set minus "permission" (PermissionCard owns permission prompts; a
    second place to answer one would race it).
"""
from __future__ import annotations

import json
import logging
import os
import threading
import time
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional

logger = logging.getLogger(__name__)

KINDS = frozenset({"alert", "error", "task", "completion"})
MAX_ROWS = 200
STORE_PATH = Path(__file__).resolve().parents[1] / "data" / "notifications.json"

_lock = threading.Lock()
_rows: Optional[List[Dict[str, Any]]] = None     # newest first; None = not loaded yet


def _load() -> List[Dict[str, Any]]:
    """The rows, loaded once. An unreadable or missing file is an empty list (logged), never an error."""
    global _rows
    if _rows is None:
        try:
            data = json.loads(STORE_PATH.read_text(encoding="utf-8"))
            _rows = [r for r in data if isinstance(r, dict) and r.get("id")][:MAX_ROWS] if isinstance(data, list) else []
        except FileNotFoundError:
            _rows = []
        except (OSError, ValueError) as exc:
            logger.warning("[notifications] store unreadable, starting empty: %r", exc)
            _rows = []
    return _rows


def _write(snapshot: List[Dict[str, Any]]) -> None:
    """The lane job: replace the file with this snapshot (temp + rename)."""
    try:
        STORE_PATH.parent.mkdir(parents=True, exist_ok=True)
        tmp = STORE_PATH.with_name(STORE_PATH.name + ".tmp")
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(snapshot, fh, ensure_ascii=False)
            fh.flush()
            os.fsync(fh.fileno())
        tmp.replace(STORE_PATH)
    except OSError as exc:
        logger.warning("[notifications] store write failed: %r", exc)


_write_pending = False   # one write waits in the lane at most; it writes the rows as they are when it runs


def _write_latest() -> None:
    """The lane job: take the rows as they are NOW and write them (a burst of notify() = one write)."""
    global _write_pending
    with _lock:
        _write_pending = False
        snapshot = [dict(r) for r in _load()]
    _write(snapshot)


def _persist_locked() -> None:
    """Ask the writer for one write (called with _lock held). Measured 2026-11-30: one write per row
    (each with an fsync) could not drain 205 rows in 10 s; coalesced, a burst costs one write."""
    global _write_pending
    if _write_pending:
        return
    try:
        from backend.utils.durability_queue import lane

        if lane("notifications").submit("notifications:write", _write_latest):
            _write_pending = True
        else:
            logger.warning("[notifications] write dropped (lane full)")
    except Exception as exc:  # noqa: BLE001 - a notification never breaks its caller
        logger.warning("[notifications] write not queued: %r", exc)


def notify(kind: str, title: str, message: str = "", *, link: Optional[str] = None,
           key: Optional[str] = None) -> Optional[Dict[str, Any]]:
    """Make one notification row, store it and push it. Returns the row, or None when nothing was made
    (an unknown kind, an empty title, or a key already stored). Never raises, never blocks."""
    try:
        if kind not in KINDS or not str(title or "").strip():
            logger.warning("[notifications] refused kind=%r title=%r", kind, title)
            return None
        row = {"id": uuid.uuid4().hex[:12], "type": kind, "title": str(title)[:160],
               "message": str(message or "")[:600], "timestamp": time.time(), "read": False}
        if link:
            row["link"] = str(link)[:200]
        if key:
            row["key"] = str(key)[:200]
        with _lock:
            rows = _load()
            if key and any(r.get("key") == row["key"] for r in rows):
                return None
            rows.insert(0, row)
            del rows[MAX_ROWS:]
            _persist_locked()
        try:
            from backend.utils.memory_live import ws_broadcast

            ws_broadcast({"type": "notification:new", "payload": dict(row)})
        except Exception as exc:  # noqa: BLE001 - the row is stored; the panel loads it on the next start
            logger.warning("[notifications] push failed id=%s: %r", row["id"], exc)
        logger.info("[notifications] id=%s kind=%s key=%s title=%r", row["id"], kind, key, row["title"])
        return row
    except Exception as exc:  # noqa: BLE001
        logger.warning("[notifications] notify failed: %r", exc)
        return None


def list_rows(limit: int = 50) -> List[Dict[str, Any]]:
    """Newest first, at most ``limit`` (1..MAX_ROWS) rows; copies."""
    with _lock:
        return [dict(r) for r in _load()[:max(1, min(int(limit), MAX_ROWS))]]


def mark_read(ids: Optional[List[str]] = None) -> int:
    """Mark the given rows read (None = all). Returns how many changed."""
    with _lock:
        want = None if ids is None else set(map(str, ids))
        n = 0
        for r in _load():
            if not r.get("read") and (want is None or r["id"] in want):
                r["read"] = True
                n += 1
        if n:
            _persist_locked()
        return n


def clear() -> int:
    """Remove every row; the dedupe keys go with them. Returns how many were removed."""
    with _lock:
        rows = _load()
        n = len(rows)
        rows.clear()
        _persist_locked()
        return n
