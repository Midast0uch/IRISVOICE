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
           key: Optional[str] = None, source: str = "system") -> Optional[Dict[str, Any]]:
    """Make one notification row, store it and push it. Returns the row, or None when nothing was made
    (alerts switched off, an unknown kind, an empty title, or a key already stored). Never raises, never blocks.

    ``source`` names who raised it (turn, crash, system, security, oracle, client, mcp:<server>). The row starts at
    the RULE's level (alert_triage.rule_level); the triage lane then asks the Oracle, may change the level (when the
    Oracle decides), pushes "notification:update" and hands the row to delivery (notification_delivery)."""
    try:
        if kind not in KINDS or not str(title or "").strip():
            logger.warning("[notifications] refused kind=%r title=%r", kind, title)
            return None
        from backend import notification_delivery  # noqa: PLC0415 - lazy: no import cycle, light module
        from backend.agent import alert_triage  # noqa: PLC0415

        if not notification_delivery.enabled():
            logger.info("[notifications] alerts are switched off: %r not made", title)
            return None
        source = str(source or "system")[:60]
        row = {"id": uuid.uuid4().hex[:12], "type": kind, "title": str(title)[:160],
               "message": str(message or "")[:600], "timestamp": time.time(), "read": False,
               "source": source, "level": alert_triage.apply_floor(alert_triage.rule_level(kind, source), source),
               "level_by": "rule"}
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
        logger.info("[notifications] id=%s kind=%s source=%s level=%s key=%s title=%r",
                    row["id"], kind, source, row["level"], key, row["title"])
        _submit_triage(row)
        return row
    except Exception as exc:  # noqa: BLE001
        logger.warning("[notifications] notify failed: %r", exc)
        return None


def _submit_triage(row: Dict[str, Any]) -> None:
    """Queue the Oracle's look at this alert on the ``alert_triage`` lane (a model call: never the caller's path).
    Lane full -> the rule's level stands and delivery runs at once (logged)."""
    try:
        from backend.utils.durability_queue import lane

        if lane("alert_triage").submit(f"triage:{row['id']}", _triage, dict(row)):
            return
        logger.warning("[notifications] id=%s triage lane full: the rule's level stands", row["id"])
    except Exception as exc:  # noqa: BLE001
        logger.warning("[notifications] id=%s triage not queued (%r): the rule's level stands", row["id"], exc)
    from backend import notification_delivery  # noqa: PLC0415

    notification_delivery.deliver(row)


def _triage(row: Dict[str, Any]) -> None:
    """The lane job: decide the level (alert_triage.decide_level), store the ledger row, update + push the
    notification when the level changed, then deliver. Never raises."""
    from backend import notification_delivery  # noqa: PLC0415
    from backend.agent import alert_triage  # noqa: PLC0415

    try:
        res = alert_triage.decide_level(row["type"], row.get("source", "system"), row["title"], row.get("message", ""))
        alert_triage.write_row(res.get("row"))
        upd = {"level": res["level"], "level_by": res["by"], "oracle_level": res.get("oracle"),
               "oracle_confidence": res.get("confidence")}
        if res.get("oracle") is None and res["level"] == row.get("level") and res["by"] == row.get("level_by"):
            # no Oracle answer (no engine / no score) and nothing changed: no store write, no push
            logger.info("[notifications] id=%s triage: no Oracle answer, the rule's level %s stands", row["id"], row.get("level"))
            notification_delivery.deliver(row)
            return
        with _lock:
            for r in _load():
                if r.get("id") == row["id"]:
                    r.update(upd)
                    row = dict(r)
                    _persist_locked()
                    break
            else:
                row = {**row, **upd}       # cleared meanwhile: deliver what it was
        try:
            from backend.utils.memory_live import ws_broadcast

            ws_broadcast({"type": "notification:update", "payload": dict(row)})
        except Exception as exc:  # noqa: BLE001
            logger.warning("[notifications] update push failed id=%s: %r", row["id"], exc)
        logger.info("[notifications] id=%s triage level=%s by=%s rule=%s oracle=%s conf=%s",
                    row["id"], res["level"], res["by"], res["rule"], res.get("oracle"), res.get("confidence"))
    except Exception as exc:  # noqa: BLE001 - the rule's level stands
        logger.warning("[notifications] id=%s triage failed (%r): the rule's level stands", row.get("id"), exc)
    notification_delivery.deliver(row)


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


def notify_keeper_restart() -> Optional[Dict[str, Any]]:
    """At start: did the KEEPER (scripts/backend_watchdog.py) restart this backend? Its record last_exit.json says
    why (a hang, a vanished process - cases with no fatal trace for notify_last_crash). One notification per record,
    then the record is marked notified. Never raises."""
    import json as _json

    keeper_dir = Path(os.environ.get("IRIS_KEEPER_DIR") or (
        r"D:\IRIS\keeper" if Path(r"D:\IRIS").is_dir() else str(Path(__file__).resolve().parents[1] / "data" / "keeper")))
    path = keeper_dir / "last_exit.json"
    try:
        if not path.exists():
            return None
        rec = _json.loads(path.read_text(encoding="utf-8"))
        if rec.get("notified"):
            return None
        rec["notified"] = True
        path.write_text(_json.dumps(rec, indent=1), encoding="utf-8")
        return notify("error", "IRIS restarted itself", source="crash", message=(
            f"At {rec.get('at')} the keeper restarted the backend: {rec.get('why')} "
            f"(restart {rec.get('restart')} in 10 min). Details: {path}"), key=f"keeper:{rec.get('at')}")
    except Exception as exc:  # noqa: BLE001 - a restart check never fails startup
        logger.warning("[notifications] keeper record check failed: %r", exc)
        return None


CRASH_LOG = Path(__file__).resolve().parents[1] / "logs" / "crash_traceback.log"
_CRASH_MARKS = ("Windows fatal exception", "Fatal Python error")


def notify_last_crash(log_path: Path = CRASH_LOG, tail_bytes: int = 262_144) -> Optional[Dict[str, Any]]:
    """At start: did the LAST run crash? scripts/start-backend.py appends "=== backend start <ts> pid <n> ===" per
    start and faulthandler appends a fatal dump under it. The block before this process's header (or the
    last block when this process wrote none, e.g. a bare uvicorn start) holding a fatal mark = a crash ->
    one "error" row, keyed by that block's header, so a restart never repeats it. Reads only the tail."""
    try:
        if not log_path.exists():
            return None
        with open(log_path, "rb") as fh:
            fh.seek(max(0, log_path.stat().st_size - tail_bytes))
            text = fh.read().decode("utf-8", errors="replace")
        blocks = text.split("=== backend start ")[1:]          # each: "<date> <time> pid <n> ===\n<dump>"
        if blocks and (blocks[-1].splitlines() or [""])[0].rstrip().endswith(f" pid {os.getpid()} ==="):
            blocks = blocks[:-1]                                   # this process's own header: look one back
        if not blocks:
            return None
        block = "=== backend start " + blocks[-1]
        if not any(m in block for m in _CRASH_MARKS):
            return None
        header = block.splitlines()[0].strip("= ").strip()        # "backend start <date> <time> pid <n>"
        mark = next(ln.strip() for ln in block.splitlines() if any(m in ln for m in _CRASH_MARKS))
        return notify("error", "IRIS stopped unexpectedly", source="crash", message=
                      f"The run from {header.replace('backend start ', '')} crashed: {mark[:120]}. "
                      f"Details: logs/crash_traceback.log", key=f"crash:{header}")
    except Exception as exc:  # noqa: BLE001 - a crash check never fails startup
        logger.warning("[notifications] crash check failed: %r", exc)
        return None
