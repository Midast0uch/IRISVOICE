"""Two-way Telegram bot: a message the owner sends to IRIS's bot becomes an IRIS request, and the reply goes back to
Telegram (owner, 2026-12-01: "yes you can make it two").

  * Listening: one asyncio task long-polls the Bot API (getUpdates, 25 s) - no public server or webhook needed.
    It runs only while the bot is set up (token + chat id: telegram_notifier) and the owner's switch is on
    (notification_delivery settings "telegram_two_way", on by default).
  * Only the OWNER'S chat (the saved chat id) is answered. A message from anyone else gets no answer and raises ONE
    security alert per sender (source "security": the alert triage keeps it at important or above).
  * The request runs through the same REST chat path as any client (backend/api/chat.chat) in ONE conversation,
    "Telegram" (its id kept in the alert settings), with speak=False: a message from the phone must not make the
    computer talk. Requests run one after another.
  * A message older than MAX_AGE_S (IRIS was off) is skipped with a short note, not answered late.
  * The token never reaches a log line.
"""
from __future__ import annotations

import asyncio
import logging
import time
from typing import Any, Dict, Optional

logger = logging.getLogger(__name__)

POLL_TIMEOUT_S = 25
MAX_AGE_S = 600
REPLY_CHUNK = 4000          # Telegram's message limit is 4096 characters
_API = "https://api.telegram.org/bot{token}/{method}"
_task: Optional[asyncio.Task] = None
_stats: Dict[str, Any] = {"answered": 0, "ignored": 0, "errors": 0, "last_error": None, "running": False}


def status() -> Dict[str, Any]:
    return dict(_stats)


def _creds() -> tuple:
    import os

    from backend.channels.telegram_notifier import saved_credentials

    token, chat = saved_credentials()
    return (token or os.environ.get("TELEGRAM_BOT_TOKEN", "").strip(),
            chat or os.environ.get("TELEGRAM_CHAT_ID", "").strip())


def _enabled() -> bool:
    from backend import notification_delivery

    return notification_delivery.settings().get("telegram_two_way", True) is not False


async def _call(client, token: str, method: str, **params) -> Dict[str, Any]:
    r = await client.post(_API.format(token=token, method=method), json=params,
                          timeout=POLL_TIMEOUT_S + 10 if method == "getUpdates" else 15)
    data = r.json() if r.content else {}
    if r.status_code != 200 or not data.get("ok"):
        raise RuntimeError(f"{method}: {data.get('description') or r.status_code}")
    return data


async def _send(client, token: str, chat_id: str, text: str) -> None:
    text = text or "(no answer)"
    for i in range(0, len(text), REPLY_CHUNK):          # plain text: no parse mode, nothing to escape
        await _call(client, token, "sendMessage", chat_id=chat_id, text=text[i:i + REPLY_CHUNK])


def _thread_id() -> str:
    """The "Telegram" conversation: made once, kept in the alert settings."""
    from backend import notification_delivery

    s = notification_delivery.settings()
    tid = s.get("telegram_thread_id")
    if not tid:
        from backend.agent.immortus import generate_thread_id

        tid = generate_thread_id(prefix="tele")
        notification_delivery.save({**s, "telegram_thread_id": tid})
    return tid


async def _answer(client, token: str, chat_id: str, text: str) -> None:
    from backend.api.chat import ChatRequest, chat

    if text.strip().lower() in ("/start", "/help"):
        await _send(client, token, chat_id, "IRIS is connected. Send me a message and I answer here.")
        return
    tid = _thread_id()
    try:
        from backend.conversation_store import create_conversation, get_conversation

        if get_conversation(tid) is None:
            create_conversation(title="Telegram", conv_id=tid)
    except Exception as exc:  # noqa: BLE001 - the chat route makes it anyway
        logger.debug("[telegram_inbox] conversation not pre-made: %r", exc)
    try:
        await _call(client, token, "sendChatAction", chat_id=chat_id, action="typing")
    except Exception:  # noqa: BLE001 - only a courtesy
        pass
    res = await chat(ChatRequest(text=text, thread_id=tid, speak=False))
    body = getattr(res, "body", None)                    # an error comes back as a JSONResponse
    if body is not None:
        import json

        err = json.loads(body).get("message") if body else "an error"
        await _send(client, token, chat_id, f"IRIS could not answer: {err}")
        return
    await _send(client, token, chat_id, getattr(res, "content", "") or "(no answer)")


async def _stranger(chat: Dict[str, Any], text: str) -> None:
    from backend import notifications

    who = chat.get("username") or " ".join(x for x in (chat.get("first_name"), chat.get("last_name")) if x) or str(chat.get("id"))
    notifications.notify("alert", "A stranger wrote to IRIS's Telegram bot",
                         f"{who}: {text[:200]} (not answered)", source="security",
                         key=f"telegram:stranger:{chat.get('id')}")


async def _loop() -> None:
    import httpx

    offset = None
    backoff = 5
    async with httpx.AsyncClient() as client:
        while True:
            token, chat_id = _creds()
            if not (token and chat_id and _enabled()):
                _stats["running"] = False
                await asyncio.sleep(30)
                continue
            _stats["running"] = True
            try:
                params = {"timeout": POLL_TIMEOUT_S, "allowed_updates": ["message"]}
                if offset is not None:
                    params["offset"] = offset
                data = await _call(client, token, "getUpdates", **params)
                backoff = 5
                for u in data.get("result") or []:
                    offset = u["update_id"] + 1
                    msg = u.get("message") or {}
                    chat = msg.get("chat") or {}
                    text = (msg.get("text") or "").strip()
                    if not text:
                        continue
                    if str(chat.get("id")) != str(chat_id) and str(chat.get("username") or "") != chat_id.lstrip("@"):
                        _stats["ignored"] += 1
                        logger.info("[telegram_inbox] message from an unknown chat %s ignored", chat.get("id"))
                        await _stranger(chat, text)
                        continue
                    if time.time() - float(msg.get("date") or 0) > MAX_AGE_S:
                        await _send(client, token, chat_id,
                                    f"I was offline when you sent: \"{text[:80]}\". Send it again if you still need it.")
                        continue
                    try:
                        await _answer(client, token, chat_id, text)
                        _stats["answered"] += 1
                    except Exception as exc:  # noqa: BLE001 - one bad turn never stops the inbox
                        _stats["errors"] += 1
                        _stats["last_error"] = f"{type(exc).__name__}: {exc}"[:200]
                        logger.warning("[telegram_inbox] answer failed: %s", _stats["last_error"])
                        try:
                            await _send(client, token, chat_id, "IRIS could not answer that one. Try again.")
                        except Exception:  # noqa: BLE001
                            pass
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # noqa: BLE001 - a network error or a 409 (another poller): wait, retry
                _stats["errors"] += 1
                _stats["last_error"] = str(exc).replace(token, "<token>")[:200] if token else str(exc)[:200]
                logger.warning("[telegram_inbox] poll failed (retry in %ss): %s", backoff, _stats["last_error"])
                await asyncio.sleep(backoff)
                backoff = min(backoff * 2, 300)


def start() -> None:
    """Start the inbox once (main.py, at start-up). It idles while the bot is not set up or the switch is off."""
    global _task
    if _task is None or _task.done():
        _task = asyncio.get_running_loop().create_task(_loop())
        logger.info("[telegram_inbox] started (answers only the saved chat)")
