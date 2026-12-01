"""
TelegramNotifier — IRIS outbound channel to a Telegram bot.

Credentials are loaded from environment variables:
  TELEGRAM_BOT_TOKEN  — bot token from @BotFather
  TELEGRAM_CHAT_ID    — the chat/user ID to send messages to

If credentials are absent, all methods return {"success": False, "error": ...}
and never raise. This ensures the agent can check `is_configured()` before
attempting to send, and fall back gracefully.

Credential request protocol:
  When IRIS needs credentials it cannot access locally, call
  request_credentials(service, what_is_needed). If Telegram is configured,
  this sends a formatted request message to the owner. If not configured,
  it returns a failure dict and the caller should record a gradient warning.
"""

import logging
import os
from typing import Optional

logger = logging.getLogger(__name__)

_TELEGRAM_API_BASE = "https://api.telegram.org/bot{token}/sendMessage"
_TELEGRAM_PHOTO_BASE = "https://api.telegram.org/bot{token}/sendPhoto"


class TelegramNotifier:
    """
    Sends notifications to a Telegram chat via the Telegram Bot API.

    All methods are synchronous and never raise — they return a dict with
    a 'success' key so callers can branch without try/except.
    """

    def __init__(self) -> None:
        # The owner's setup in the app (Settings > Customize > Notifications) lives in the OS keyring and wins;
        # the environment variables stay as the fallback (2026-12-01).
        token, chat_id = saved_credentials()
        self._token: str = token or os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
        self._chat_id: str = chat_id or os.environ.get("TELEGRAM_CHAT_ID", "").strip()

    # ── Public API ────────────────────────────────────────────────────────────

    def is_configured(self) -> bool:
        """Return True if both token and chat_id are present in the environment."""
        return bool(self._token and self._chat_id)

    def send_message(self, text: str) -> dict:
        """
        Send a plain text message to the configured Telegram chat.

        Args:
            text: The message body.

        Returns:
            {"success": True} on success.
            {"success": False, "error": reason} on failure.
        """
        if not self.is_configured():
            return {
                "success": False,
                "error": "Telegram not configured — set TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID",
            }
        return self._post(text)

    def send_update(self, title: str, body: str) -> dict:
        """
        Send a formatted progress update message.

        Args:
            title: Short title / headline.
            body:  Details / body text.

        Returns:
            {"success": True} on success, {"success": False, "error": ...} on failure.
        """
        formatted = f"[IRIS UPDATE] {title}\n\n{body}"
        return self.send_message(formatted)

    def send_photo(self, image_bytes: bytes, caption: str = "") -> dict:
        """
        Send a photo (raw PNG/JPEG bytes) to the configured Telegram chat.

        Args:
            image_bytes: Raw image bytes (PNG or JPEG).
            caption:     Optional caption text (max 1024 chars).

        Returns:
            {"success": True} on success.
            {"success": False, "error": reason} on failure.
        """
        if not self.is_configured():
            return {
                "success": False,
                "error": "Telegram not configured — set TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID",
            }
        try:
            import requests as _requests
            url = _TELEGRAM_PHOTO_BASE.format(token=self._token)
            files = {"photo": ("screenshot.png", image_bytes, "image/png")}
            data = {"chat_id": self._chat_id}
            if caption:
                data["caption"] = caption[:1024]
            response = _requests.post(url, data=data, files=files, timeout=30)
            result = response.json()
            if response.status_code == 200 and result.get("ok"):
                logger.info("[TelegramNotifier] Photo sent successfully")
                return {"success": True, "message_id": result.get("result", {}).get("message_id")}
            else:
                error = result.get("description", f"HTTP {response.status_code}")
                logger.warning(f"[TelegramNotifier] Photo API error: {error}")
                return {"success": False, "error": error}
        except Exception as exc:
            logger.warning(f"[TelegramNotifier] Failed to send photo: {exc}")
            return {"success": False, "error": str(exc)}

    def request_credentials(self, service: str, what_is_needed: str) -> dict:
        """
        Send a structured credential request to the Telegram chat owner.

        When Telegram is not configured, returns success=False. The caller
        should record a gradient warning and work on something else.

        Args:
            service:         Name of the service that needs credentials
                             (e.g. "github", "openai").
            what_is_needed:  Human-readable description of exactly what is
                             needed and why (e.g. "Personal access token for
                             reading private repos").

        Returns:
            {"success": True} if sent, {"success": False, "error": ...} otherwise.
        """
        message = (
            f"[IRIS CREDENTIAL REQUEST]\n\n"
            f"Service: {service}\n"
            f"Needed:  {what_is_needed}\n\n"
            f"Please reply with the credential so IRIS can continue."
        )
        return self.send_message(message)

    # ── Internal ─────────────────────────────────────────────────────────────

    def _post(self, text: str) -> dict:
        """POST a sendMessage request to the Telegram Bot API."""
        try:
            import requests as _requests
            url = _TELEGRAM_API_BASE.format(token=self._token)
            payload = {
                "chat_id": self._chat_id,
                "text": text,
                "parse_mode": "HTML",
            }
            response = _requests.post(url, json=payload, timeout=10)
            data = response.json()
            if response.status_code == 200 and data.get("ok"):
                logger.info("[TelegramNotifier] Message sent successfully")
                return {"success": True, "message_id": data.get("result", {}).get("message_id")}
            else:
                error = data.get("description", f"HTTP {response.status_code}")
                logger.warning(f"[TelegramNotifier] API error: {error}")
                return {"success": False, "error": error}
        except Exception as exc:
            logger.warning(f"[TelegramNotifier] Failed to send message: {exc}")
            return {"success": False, "error": str(exc)}


# ── In-app setup (2026-12-01): the bot token and the chat id in the OS keyring, never in a file ─────────────────
KEYRING_SERVICE = "iris"
_TOKEN_ACCOUNT = "telegram_bot_token"
_CHAT_ACCOUNT = "telegram_bot_chat_id"
_API = "https://api.telegram.org/bot{token}/{method}"


def saved_credentials() -> tuple:
    """(token, chat_id) from the OS keyring; ("", "") when absent or the keyring cannot be read (logged)."""
    try:
        import keyring

        return ((keyring.get_password(KEYRING_SERVICE, _TOKEN_ACCOUNT) or "").strip(),
                (keyring.get_password(KEYRING_SERVICE, _CHAT_ACCOUNT) or "").strip())
    except Exception as exc:  # noqa: BLE001 - no keyring = the environment fallback
        logger.warning("[TelegramNotifier] keyring unreadable: %r", exc)
        return "", ""


def _call(token: str, method: str, params: Optional[dict] = None) -> dict:
    """One Bot API call -> {"ok": bool, "result"?, "error"?}. The token never reaches a log line."""
    try:
        import requests as _requests

        r = _requests.get(_API.format(token=token, method=method), params=params or {}, timeout=10)
        data = r.json() if r.content else {}
        if r.status_code == 200 and data.get("ok"):
            return {"ok": True, "result": data.get("result")}
        return {"ok": False, "error": str(data.get("description") or f"HTTP {r.status_code}")}
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "error": type(exc).__name__}


def save_token(token: str) -> dict:
    """Check the token with getMe, then store it. {"ok", "bot"?: "@name", "error"?}. A rejected token is not stored."""
    token = str(token or "").strip()
    if not token or ":" not in token or len(token) > 200:
        return {"ok": False, "error": "that does not look like a bot token (it has the form 123456:ABC...)"}
    me = _call(token, "getMe")
    if not me["ok"]:
        return {"ok": False, "error": f"Telegram refused the token: {me['error']}"}
    import keyring

    keyring.set_password(KEYRING_SERVICE, _TOKEN_ACCOUNT, token)
    logger.info("[TelegramNotifier] bot token stored in the keyring (bot @%s)", (me["result"] or {}).get("username"))
    return {"ok": True, "bot": "@" + str((me["result"] or {}).get("username") or "")}


def save_chat_id(chat_id: str) -> dict:
    """Store the chat id (a number, or @channel for a public channel)."""
    cid = str(chat_id or "").strip()
    if not cid or len(cid) > 64 or not (cid.lstrip("-").isdigit() or cid.startswith("@")):
        return {"ok": False, "error": "a chat id is a number (use 'find my chat'), or @name for a public channel"}
    import keyring

    keyring.set_password(KEYRING_SERVICE, _CHAT_ACCOUNT, cid)
    return {"ok": True}


def forget() -> None:
    """Remove the stored token and chat id (absent is fine)."""
    import keyring

    for acc in (_TOKEN_ACCOUNT, _CHAT_ACCOUNT):
        try:
            keyring.delete_password(KEYRING_SERVICE, acc)
        except Exception:  # noqa: BLE001 - nothing stored
            pass


def setup_state() -> dict:
    """What the card shows - never the token: {configured, bot?, chat_id_set, chat_id_hint?, source}."""
    token, chat = saved_credentials()
    source = "app" if token else ("env" if os.environ.get("TELEGRAM_BOT_TOKEN") else None)
    token = token or os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    chat = chat or os.environ.get("TELEGRAM_CHAT_ID", "").strip()
    out = {"configured": bool(token and chat), "token_set": bool(token), "chat_id_set": bool(chat), "source": source}
    if chat:
        out["chat_id_hint"] = chat if chat.startswith("@") else f"…{chat[-4:]}"
    if token:
        me = _call(token, "getMe")
        out["bot"] = ("@" + str((me.get("result") or {}).get("username") or "")) if me["ok"] else None
        if not me["ok"]:
            out["error"] = f"Telegram refused the stored token: {me['error']}"
    return out


def recent_chats() -> dict:
    """The private chats and groups that wrote to the bot lately (getUpdates) - how the owner finds their chat id:
    send /start to the bot, then pick the chat. {"ok", "chats": [{id, name}], "error"?}."""
    token, _ = saved_credentials()
    token = token or os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    if not token:
        return {"ok": False, "error": "save the bot token first", "chats": []}
    r = _call(token, "getUpdates", {"limit": 50, "allowed_updates": '["message"]'})
    if not r["ok"]:
        return {"ok": False, "error": r["error"], "chats": []}
    seen = {}
    for u in r.get("result") or []:
        c = ((u.get("message") or u.get("channel_post") or {}).get("chat") or {})
        if "id" in c:
            name = c.get("title") or " ".join(x for x in (c.get("first_name"), c.get("last_name")) if x) or ""
            if c.get("username"):
                name = f"{name} (@{c['username']})".strip()
            seen[str(c["id"])] = {"id": str(c["id"]), "name": name or str(c["id"]), "type": c.get("type")}
    return {"ok": True, "chats": list(seen.values())}


def get_telegram_notifier() -> TelegramNotifier:
    """Return a TelegramNotifier instance (created fresh each call — reads env at init)."""
    return TelegramNotifier()
