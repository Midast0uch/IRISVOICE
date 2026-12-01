"""Messages INTO IRIS from an integration server (owner, 2026-12-01: the Discord bot two-way, like Telegram).

The Discord server (integrations/servers/discord/index.js) is a separate node process. When someone mentions the
bot (or sends it a direct message) it POSTs the message to this backend and replies with the answer.

  * The route is local and LOCKED: a random key made at every backend start, handed only to the server process in
    its environment (IRIS_INBOX_URL / IRIS_INBOX_TOKEN, lifecycle_manager._spawn_process). A request without it is
    refused - another program on this computer cannot make IRIS act through it.
  * Only people the owner allowed are answered. Anyone else gets no answer, is listed (switched off) in
    Automate > Integrations so the owner can allow them, and raises ONE security alert.
  * One IRIS conversation per Discord channel (a direct message is its own channel); each message reaches IRIS with
    where it was written ("[Discord - #support on My Server - from ana]"), so IRIS knows the channel it answers in.
    speak=False: a Discord message never makes the computer talk.
  * State (who is allowed, the channel conversations) lives in the alert settings file (notification_delivery).
"""
from __future__ import annotations

import hmac
import logging
import os
import secrets
import time
from typing import Any, Dict, Optional

logger = logging.getLogger(__name__)

TOKEN = secrets.token_urlsafe(32)        # this backend process only
MAX_USERS = 200
MAX_TEXT = 4000


def env_for(integration_id: str) -> Dict[str, str]:
    """The environment values a server needs to send messages in. Only the Discord server gets them."""
    if integration_id != "discord":
        return {}
    port = os.environ.get("IRIS_BACKEND_PORT", "8090")
    return {"IRIS_INBOX_URL": f"http://127.0.0.1:{port}/api/channels/discord/message", "IRIS_INBOX_TOKEN": TOKEN}


def check(key: Optional[str]) -> bool:
    return bool(key) and hmac.compare_digest(str(key), TOKEN)


def _settings() -> Dict[str, Any]:
    from backend import notification_delivery

    return notification_delivery.settings()


def _save(patch: Dict[str, Any]) -> None:
    from backend import notification_delivery

    notification_delivery.save({**_settings(), **patch})


def users() -> Dict[str, Dict[str, Any]]:
    return dict(_settings().get("discord_users") or {})


def set_allowed(user_id: str, allowed: bool) -> Dict[str, Dict[str, Any]]:
    u = users()
    if user_id not in u:
        raise KeyError(user_id)
    u[user_id] = {**u[user_id], "allowed": bool(allowed)}
    _save({"discord_users": u})
    return u


def _thread_for(channel_id: str, title: str) -> str:
    threads = dict(_settings().get("discord_threads") or {})
    tid = threads.get(channel_id)
    if not tid:
        from backend.agent.immortus import generate_thread_id

        tid = generate_thread_id(prefix="disc")
        threads[channel_id] = tid
        _save({"discord_threads": threads})
        try:
            from backend.conversation_store import create_conversation, get_conversation

            if get_conversation(tid) is None:
                create_conversation(title=title[:40], conv_id=tid)
        except Exception as exc:  # noqa: BLE001 - the chat route makes it anyway
            logger.debug("[integration_inbox] conversation not pre-made: %r", exc)
    return tid


async def discord_message(m: Dict[str, Any]) -> Dict[str, Any]:
    """One message from the Discord server -> {reply: text or None, why?}. Never raises."""
    author_id = str(m.get("author_id") or "")
    author = str(m.get("author_name") or author_id)[:80]
    text = str(m.get("content") or "").strip()[:MAX_TEXT]
    if not author_id or not text:
        return {"reply": None, "why": "empty"}
    u = users()
    entry = u.get(author_id)
    if not entry or not entry.get("allowed"):
        if author_id not in u and len(u) < MAX_USERS:
            u[author_id] = {"name": author, "allowed": False, "first_seen": time.time()}
            _save({"discord_users": u})
        try:
            from backend import notifications

            notifications.notify("alert", "Someone not allowed asked IRIS on Discord",
                                 f"{author}: {text[:200]} (not answered; allow them in Automate > Integrations)",
                                 source="security", key=f"discord:stranger:{author_id}")
        except Exception as exc:  # noqa: BLE001
            logger.warning("[integration_inbox] alert failed: %r", exc)
        logger.info("[integration_inbox] discord message from a user not allowed (%s) ignored", author_id)
        return {"reply": None, "why": "not allowed"}
    where = ("a direct message" if m.get("is_dm") else
             f"#{m.get('channel_name') or m.get('channel_id')} on {m.get('guild_name') or 'a server'}")
    tid = _thread_for(str(m.get("channel_id") or f"dm-{author_id}"), f"Discord {where}")
    from backend.api.chat import ChatRequest, chat

    res = await chat(ChatRequest(text=f"[Discord - {where} - from {author}] {text}", thread_id=tid, speak=False))
    body = getattr(res, "body", None)          # an error comes back as a JSONResponse
    if body is not None:
        import json

        return {"reply": f"IRIS could not answer: {json.loads(body).get('message') if body else 'an error'}"}
    return {"reply": getattr(res, "content", "") or "(no answer)"}
