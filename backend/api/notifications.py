"""REST for the notification panel (backend/notifications.py holds the rows).

  GET  /api/notifications?limit=50     newest first
  POST /api/notifications/read {ids?}  mark read (no ids = all); returns {changed}
  POST /api/notifications/clear        remove every row; returns {removed}
  GET  /api/notifications/settings     the owner's alert settings + what can be offered (backend/notification_delivery)
  PUT  /api/notifications/settings     replace them (cleaned); returns the stored settings
  POST /api/notifications/test {id}    send a test alert to ONE destination now; returns {ok, error}
  POST /api/notifications/incoming {source, title, message?, kind?}
                                       an outside sender (an MCP server, a bridge, a script) raises an alert. Refused
                                       (403) unless the owner switched that source on; a refused source is listed in
                                       the card so it can be. The alert goes through the triage like any other.
  GET    /api/notifications/telegram          the bot setup state (never the token)
  POST   /api/notifications/telegram {token}  check the token with Telegram, store it in the OS keyring
  GET    /api/notifications/telegram/chats    the chats that wrote to the bot (send /start first) - to find the chat id
  POST   /api/notifications/telegram/chat {chat_id}   store the chat id
  DELETE /api/notifications/telegram          forget the token and the chat id

Plain `def` handlers: FastAPI runs them on its worker pool (the store is a small in-process list).
"""
from __future__ import annotations

import re
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from backend import notification_delivery, notifications

router = APIRouter(prefix="/api/notifications", tags=["notifications"])


class ReadBody(BaseModel):
    ids: Optional[List[str]] = None


@router.get("")
def list_notifications(limit: int = 50):
    return {"notifications": notifications.list_rows(limit)}


@router.post("/read")
def read_notifications(body: Optional[ReadBody] = None):
    return {"changed": notifications.mark_read(body.ids if body else None)}


@router.post("/clear")
def clear_notifications():
    return {"removed": notifications.clear()}


@router.get("/settings")
def get_settings():
    s = notification_delivery.settings()
    asked = notification_delivery.asked_sources()
    return {"settings": s, "available": notification_delivery.available(),
            "asked": sorted(k for k in asked if k not in s["incoming"])}


@router.put("/settings")
def put_settings(body: Dict[str, Any]):
    return {"settings": notification_delivery.save(body)}


class TestBody(BaseModel):
    id: str


@router.post("/test")
def test_destination(body: TestBody):
    if not any(d["id"] == body.id for d in notification_delivery.settings()["destinations"]):
        raise HTTPException(404, "no such destination")
    row = {"id": "test", "level": "important", "title": "Test alert from IRIS",
           "message": "If you read this, alerts reach you here."}
    res = notification_delivery.deliver_now(row, only=body.id)
    return res[0] if res else {"ok": False, "error": "not sent"}


class IncomingBody(BaseModel):
    source: str
    title: str
    message: str = ""
    kind: str = "alert"


_SOURCE_RE = re.compile(r"^[a-z0-9][a-z0-9_.-]{0,59}$")


@router.post("/incoming")
def incoming(body: IncomingBody):
    src = body.source.strip().lower()
    if not _SOURCE_RE.match(src):
        raise HTTPException(400, "source: lowercase letters, digits, '_', '-', '.' (max 60)")
    if body.kind not in ("alert", "task", "completion"):   # an outside sender never raises an IRIS "error"
        raise HTTPException(400, "kind: alert, task or completion")
    if not notification_delivery.incoming_allowed(src):
        raise HTTPException(403, f"source '{src}' is not switched on: allow it in Settings > Customize > Notifications")
    row = notifications.notify(body.kind, body.title, body.message, source=f"mcp:{src}")
    return {"made": row is not None, "id": (row or {}).get("id"), "level": (row or {}).get("level")}


# ── The Telegram bot, set up in the app (backend/channels/telegram_notifier: the OS keyring) ─────────────────────
class TokenBody(BaseModel):
    token: str


class ChatBody(BaseModel):
    chat_id: str


@router.get("/telegram")
def telegram_state():
    from backend.channels import telegram_inbox, telegram_notifier as tn

    return {**tn.setup_state(), "inbox": telegram_inbox.status()}


@router.post("/telegram")
def telegram_token(body: TokenBody):
    from backend.channels import telegram_notifier as tn

    r = tn.save_token(body.token)
    if not r["ok"]:
        raise HTTPException(400, r["error"])
    return {**r, **tn.setup_state()}


@router.get("/telegram/chats")
def telegram_chats():
    from backend.channels import telegram_notifier as tn

    return tn.recent_chats()


@router.post("/telegram/chat")
def telegram_chat(body: ChatBody):
    from backend.channels import telegram_notifier as tn

    r = tn.save_chat_id(body.chat_id)
    if not r["ok"]:
        raise HTTPException(400, r["error"])
    # the first time the bot is ready, it becomes a destination for critical alerts (the owner can change or remove it)
    s = notification_delivery.settings()
    if not any(d["via"] == "telegram_bot" for d in s["destinations"]):
        s["destinations"].append({"label": "Telegram bot", "via": "telegram_bot", "min_level": "critical", "on": True})
        notification_delivery.save(s)
    return tn.setup_state()


@router.delete("/telegram")
def telegram_forget():
    from backend.channels import telegram_notifier as tn

    tn.forget()
    return tn.setup_state()
