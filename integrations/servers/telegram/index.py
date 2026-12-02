#!/usr/bin/env python3
"""Telegram BOT MCP server (stdio, JSON-RPC one message per line). Standard library only.

Owner, 2026-12-02: every integration is "bring your token and connect". Telegram is the BOT a user makes with
@BotFather - not an account login (the old MTProto/telethon server here was never wired and needed an api id from
my.telegram.org). The token arrives in IRIS_CREDENTIAL (the integration's credential store); the owner's chat id is
read from the OS keyring at each send (found in-app with "find my chat", backend/channels/telegram_notifier).

This server only SENDS. It never calls getUpdates: the two-way inbox (backend/channels/telegram_inbox.py) is the one
reader, and Telegram allows one getUpdates consumer per bot.
"""
import json
import os
import sys
import urllib.error
import urllib.request

MCP_VERSION = "2024-11-05"
API = "https://api.telegram.org/bot{token}/{method}"


def _token() -> str:
    try:
        cred = json.loads(os.environ.get("IRIS_CREDENTIAL") or "{}")
    except ValueError:
        cred = {}
    inner = cred.get("credentials") if isinstance(cred.get("credentials"), dict) else {}
    return str(cred.get("bot_token") or inner.get("bot_token") or "").strip()


TOKEN = _token()


def owner_chat() -> str:
    """The owner's chat id, read at each call so a chat picked after this server started still works: the OS keyring
    entry the app writes (telegram_notifier._CHAT_ACCOUNT), else TELEGRAM_CHAT_ID."""
    try:
        import keyring  # present in IRIS's Python; absent elsewhere -> the environment

        cid = (keyring.get_password("iris", "telegram_bot_chat_id") or "").strip()
        if cid:
            return cid
    except Exception:  # noqa: BLE001 - no keyring backend
        pass
    return os.environ.get("TELEGRAM_CHAT_ID", "").strip()


def call(method: str, params: dict) -> dict:
    req = urllib.request.Request(API.format(token=TOKEN, method=method), data=json.dumps(params).encode(),
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=15) as r:
            return json.loads(r.read().decode())
    except urllib.error.HTTPError as e:
        try:
            return json.loads(e.read().decode())
        except ValueError:
            return {"ok": False, "description": f"HTTP {e.code}"}
    except (urllib.error.URLError, OSError, ValueError) as e:
        return {"ok": False, "description": f"no answer from Telegram: {e}"}


TOOLS = [
    {"name": "telegram_send_message",
     "description": "Send a text message through the user's Telegram bot. Goes to the user's own chat unless chat_id is given.",
     "inputSchema": {"type": "object", "properties": {
         "text": {"type": "string", "description": "the message (up to 4096 characters)"},
         "chat_id": {"type": "string", "description": "optional; default = the user's chat"}},
         "required": ["text"]}},
    {"name": "telegram_bot_info",
     "description": "Which bot this is, and whether the user's chat is set.",
     "inputSchema": {"type": "object", "properties": {}}},
]


def run_tool(name: str, args: dict) -> tuple:
    """(text, is_error)"""
    if name == "telegram_bot_info":
        me = call("getMe", {})
        if not me.get("ok"):
            return f"the bot token did not work: {me.get('description')}", True
        u = me.get("result") or {}
        return json.dumps({"bot": "@" + str(u.get("username")), "chat_set": bool(owner_chat())}), False
    if name == "telegram_send_message":
        chat = str(args.get("chat_id") or owner_chat()).strip()
        text = str(args.get("text") or "").strip()
        if not chat:
            return "no chat set: open Automate > Integrations > Telegram and press 'find my chat'", True
        if not text:
            return "text is empty", True
        r = call("sendMessage", {"chat_id": chat, "text": text[:4096]})
        if not r.get("ok"):
            return f"not sent: {r.get('description')}", True
        return f"sent (message {(r.get('result') or {}).get('message_id')})", False
    return f"no tool {name}", True


def send(obj: dict) -> None:
    sys.stdout.write(json.dumps(obj) + "\n")
    sys.stdout.flush()


def main() -> None:
    if not TOKEN:
        sys.stderr.write("Error: no bot_token in IRIS_CREDENTIAL\n")
        sys.exit(1)
    for line in sys.stdin:
        try:
            msg = json.loads(line)
        except ValueError:
            continue
        mid, method = msg.get("id"), msg.get("method")
        if mid is None:
            continue  # a notification (notifications/initialized ...): never answered
        if method == "initialize":
            send({"jsonrpc": "2.0", "id": mid, "result": {
                "protocolVersion": MCP_VERSION, "capabilities": {"tools": {}},
                "serverInfo": {"name": "iris-mcp-telegram", "version": "2.0.0"}}})
        elif method == "tools/list":
            send({"jsonrpc": "2.0", "id": mid, "result": {"tools": TOOLS}})
        elif method == "tools/call":
            p = msg.get("params") or {}
            text, is_error = run_tool(str(p.get("name") or ""), p.get("arguments") or {})
            send({"jsonrpc": "2.0", "id": mid, "result": {"content": [{"type": "text", "text": text}], "isError": is_error}})
        elif method == "ping":
            send({"jsonrpc": "2.0", "id": mid, "result": {}})
        else:
            send({"jsonrpc": "2.0", "id": mid, "error": {"code": -32601, "message": f"no method {method}"}})


if __name__ == "__main__":
    main()
