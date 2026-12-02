"""The owner sorts their own emails - the true labels for the Oracle's mail_triage job (owner, 2026-12-02: option A).

  GET  /api/oracle/mail-sort          ~120 recent emails (read-only gmail_search through the running Gmail connection)
                                      with the level the owner already gave, if any
  POST /api/oracle/mail-sort {id, level}   save the owner's level (critical / important / info, or "" to clear)

The labels live in data/oracle_bench/mail_labels.json (git-ignored, never the app store) together with the line the
Oracle reads (mail_triage.statement), so the bench never fetches the email again. scripts/bench_mail_triage.py
--source owner scores them (label_source "user"). Nothing here sends, moves or marks an email.
"""
from __future__ import annotations

import json
import logging
import threading
from pathlib import Path
from typing import Any, Dict, List

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

logger = logging.getLogger("mail_sort")
router = APIRouter(prefix="/api/oracle/mail-sort", tags=["oracle"])

LABELS_PATH = Path(__file__).resolve().parents[2] / "data" / "oracle_bench" / "mail_labels.json"
_lock = threading.Lock()
# A mix, so all three levels can appear: the owner's starred and read mail beside the usual unread flood.
_QUERIES = (("-in:sent -in:chats -in:drafts newer_than:60d", 90), ("is:starred", 15),
            ("-in:sent -is:unread newer_than:120d", 25),
            # the primary inbox, where "needs action" mail lives (the first listing: 102 of 113 were ads / updates)
            ("category:primary -in:sent newer_than:120d", 40))
# The emails the page last listed (id -> message), so a label stores the Oracle's input without a second fetch.
# Bounded: replaced on every listing.
_listed: Dict[str, dict] = {}


def _load() -> Dict[str, Any]:
    try:
        return json.loads(LABELS_PATH.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as exc:
        logger.warning("[mail_sort] labels unreadable: %r", exc)
        return {}


def _save(labels: Dict[str, Any]) -> None:
    LABELS_PATH.parent.mkdir(parents=True, exist_ok=True)
    tmp = LABELS_PATH.with_suffix(".tmp")
    tmp.write_text(json.dumps(labels, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(LABELS_PATH)


async def _search(sm: Any, query: str, limit: int) -> List[dict]:
    res = await sm.call_tool("gmail", "gmail_search", {"query": query, "maxResults": limit})
    if not isinstance(res, dict) or res.get("isError"):
        return []
    text = "".join(p.get("text", "") for p in res.get("content") or [] if isinstance(p, dict))
    try:
        return json.loads(text or "{}").get("messages") or []
    except ValueError:
        return []


@router.get("")
async def list_mail():
    from backend.agent import mail_triage as mt
    from backend.mcp.server_manager import get_server_manager

    sm = get_server_manager()
    if not sm.is_connected("gmail"):
        raise HTTPException(409, "Gmail is not connected: turn it on in Automate > Connections")
    labels = _load()
    listed: Dict[str, dict] = {}
    out = []
    for query, limit in _QUERIES:
        for m in await _search(sm, query, limit):
            mid = str(m.get("id") or "")
            if not mid or mid in listed:
                continue
            listed[mid] = m
            out.append({"id": mid, "from": m.get("from", ""), "subject": m.get("subject", ""),
                        "snippet": m.get("snippet", ""), "date": m.get("date", ""),
                        "category": mt.category(m.get("labels") or []),
                        "level": (labels.get(mid) or {}).get("level", "")})
    _listed.clear()
    _listed.update(listed)
    return {"emails": out, "labelled": sum(1 for v in labels.values() if v.get("level")), "target": 120}


class LabelBody(BaseModel):
    id: str
    level: str


@router.post("")
def save_label(body: LabelBody):
    from backend.agent import mail_triage as mt

    if body.level not in (*mt.LABELS, ""):
        raise HTTPException(400, f"level must be one of {mt.LABELS} or empty")
    with _lock:
        labels = _load()
        if not body.level:
            labels.pop(body.id, None)
        else:
            entry = labels.get(body.id) or {}
            m = _listed.get(body.id)
            if not entry.get("statement"):
                if m is None:
                    raise HTTPException(409, "reload the list first (this email is not in it)")
                entry["statement"] = mt.statement(m.get("from", ""), m.get("subject", ""), m.get("snippet", ""),
                                                  m.get("labels") or [])
                entry["from"] = m.get("from", "")
                entry["rule"] = mt.rule_level(m.get("labels") or [])
            entry["level"] = body.level
            labels[body.id] = entry
        _save(labels)
        n = sum(1 for v in labels.values() if v.get("level"))
    return {"ok": True, "labelled": n}
