"""The user's verdict on one Oracle decision: "right" or "wrong" (Oracle tab, design 2026-11-30 section 4.3).

The Oracle learned almost only from eval runs: an ordinary user turn gets no verdict. Here the user labels a decision
they saw in the Oracle tab. The label is its OWN cohort - `label_source = "user"` - and is never pooled with eval,
outcome or parity labels (oracle.md section 0); whether it may feed the bar is a later owner decision.

  * table oracle_user_labels(event_id PRIMARY KEY, verdict, at, prev) in the app store; the ledger row
    (system_events) is never edited;
  * every write through db.app_write (the one writer), on the memory interface's connection;
  * undo within UNDO_WINDOW_S, once: it restores the previous verdict (or removes the label).
"""
from __future__ import annotations

import json
import time
from typing import Any, Iterable, Optional

from backend.memory import surface_queries as sq
from backend.memory.db import app_flush, app_write

VERDICTS = ("right", "wrong")
UNDO_WINDOW_S = 600
_SCHEMA = ("CREATE TABLE IF NOT EXISTS oracle_user_labels (event_id TEXT PRIMARY KEY, verdict TEXT NOT NULL, "
           "at REAL NOT NULL, prev TEXT)")


def _ensure(conn: Any) -> None:
    app_write(conn, _SCHEMA)


def _decision_of(event_id: str) -> Optional[dict]:
    # PLAN  SELECT interaction_payload FROM system_events WHERE event_id = ?
    #       -> SEARCH system_events USING INDEX sqlite_autoindex_system_events_1 (event_id=?)
    with sq.read_only(sq.memory_db_path()) as con:
        r = con.execute("SELECT interaction_payload FROM system_events WHERE event_id = ?", (event_id,)).fetchone()
    if r is None:
        return None
    try:
        d = (json.loads(r[0] or "{}") or {}).get("decision")
    except (TypeError, ValueError):
        return None
    return d if isinstance(d, dict) and d.get("consumer_id") else None


def _row(conn: Any, event_id: str) -> Optional[tuple]:
    try:
        return conn.execute("SELECT verdict, at, prev FROM oracle_user_labels WHERE event_id = ?", (event_id,)).fetchone()
    except Exception:  # noqa: BLE001 - no table yet
        return None


def label(conn: Any, event_id: Any, verdict: Any) -> dict:
    """Record the user's verdict on one decision row. BadRequest for a bad verdict, NotFound for an unknown row."""
    if verdict not in VERDICTS:
        raise sq.BadRequest(f"verdict must be one of {', '.join(VERDICTS)}")
    if not isinstance(event_id, str) or not event_id:
        raise sq.BadRequest("an event_id is required")
    d = _decision_of(event_id)
    if d is None:
        raise sq.NotFound(event_id)
    _ensure(conn)
    app_flush()
    prior = _row(conn, event_id)
    now = time.time()
    app_write(conn, "INSERT OR REPLACE INTO oracle_user_labels (event_id, verdict, at, prev) VALUES (?, ?, ?, ?)",
              (event_id, verdict, now, prior[0] if prior else None))
    return {"event_id": event_id, "consumer": d.get("consumer_id"), "verdict": verdict, "at": now,
            "undo_until": now + UNDO_WINDOW_S}


def undo(conn: Any, event_id: Any) -> dict:
    """Undo the last verdict within UNDO_WINDOW_S, once (the previous verdict comes back, or the label goes)."""
    if not isinstance(event_id, str) or not event_id:
        raise sq.BadRequest("an event_id is required")
    app_flush()
    r = _row(conn, event_id)
    if r is None:
        raise sq.NotFound(event_id)
    verdict, at, prev = r
    if time.time() > float(at) + UNDO_WINDOW_S:
        raise sq.BadRequest("too late to undo: the window is 10 minutes")
    if prev is None:
        app_write(conn, "DELETE FROM oracle_user_labels WHERE event_id = ?", (event_id,))
    else:   # the restored verdict cannot be undone again (its own undo window is spent)
        app_write(conn, "UPDATE oracle_user_labels SET verdict = ?, prev = NULL, at = 0 WHERE event_id = ?",
                  (prev, event_id))
    return {"event_id": event_id, "verdict": prev, "undone": verdict}


def labels_for(event_ids: Iterable[str]) -> dict:
    """{event_id: verdict} for the given rows (read-only connection; absent table = no labels)."""
    ids = [e for e in event_ids if e]
    if not ids:
        return {}
    app_flush()
    try:
        with sq.read_only(sq.memory_db_path()) as con:
            qs = ",".join("?" * len(ids))
            return {r[0]: r[1] for r in con.execute(
                f"SELECT event_id, verdict FROM oracle_user_labels WHERE event_id IN ({qs})", ids).fetchall()}
    except Exception:  # noqa: BLE001 - no table yet, or the store is resting: no labels shown
        return {}
