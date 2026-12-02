"""Where an alert goes, by its LEVEL (owner, 2026-12-01).

The level comes from alert_triage (the rule, or the Oracle once it decides). This module holds the owner's settings
and sends the alert out:

  * settings: data/notification_settings.json (one set for the app, not per session), written temp + rename.
      enabled      - False: no new alert is made at all (notifications.notify returns None)
      panel_min    - the panel lists rows at this level and above (the rows below are still stored)
      destinations - [{id, label, via, server, tool, to, min_level, on}]; via "telegram_bot" (the built-in
                     notifier, TELEGRAM_BOT_TOKEN / TELEGRAM_CHAT_ID) or "mcp" (a connected MCP server's send tool)
      incoming     - {source: bool}; a sender that is not switched on is REFUSED and listed (asked) so the owner
                     can switch it on. Default: none allowed.
  * deliver(row): on the "alert_delivery" lane (never the triage lane, never a caller's path); one send per
    destination whose min_level the row reaches; the outcome is stored on the destination (last_ok / last_error)
    for the card. A failed send never makes a new alert (no loop).
"""
from __future__ import annotations

import json
import logging
import os
import threading
import time
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

logger = logging.getLogger(__name__)

PATH = Path(__file__).resolve().parents[1] / "data" / "notification_settings.json"
LEVELS = ("info", "important", "critical")
RANK = {lv: i for i, lv in enumerate(LEVELS)}
SEND_TIMEOUT_S = 30.0
MAX_DESTINATIONS = 20
MAX_SOURCES = 50

# The send tools IRIS knows how to fill: tool -> (address argument, shape). "email" = to/subject/body.
SEND_TOOLS: Dict[str, Tuple[str, str]] = {
    "gmail_send": ("to", "email"),
    "email_send": ("to", "email"),
    "telegram_send_message": ("chat_id", "chat"),
    "discord_send_message": ("channelId", "chat"),
}

# replies_to_telegram: also forward IRIS's spoken replies to the Telegram bot (agent/tools/speak_broadcaster). OFF by
# default: that path was dormant while no bot was set up, and setting the bot up for ALERTS must not switch it on.
DEFAULTS: Dict[str, Any] = {"enabled": True, "panel_min": "info", "destinations": [], "incoming": {},
                            "replies_to_telegram": False, "telegram_two_way": True, "telegram_thread_id": "",
                            "discord_users": {}, "discord_threads": {}}

_lock = threading.Lock()
_cache: Optional[Dict[str, Any]] = None
_asked: Dict[str, float] = {}      # refused senders, for the card (in memory; bounded by MAX_SOURCES)


def _clean(raw: Any) -> Dict[str, Any]:
    """A settings dict with only known keys and sane values (a hand-edited or old file never breaks delivery)."""
    s = dict(DEFAULTS)
    if not isinstance(raw, dict):
        return s
    s["enabled"] = bool(raw.get("enabled", True))
    s["replies_to_telegram"] = raw.get("replies_to_telegram") is True
    # the two-way bot (channels/telegram_inbox): answer the owner's messages to the bot; on unless switched off
    s["telegram_two_way"] = raw.get("telegram_two_way") is not False
    s["telegram_thread_id"] = str(raw.get("telegram_thread_id") or "")[:80]
    # the Discord bot (channels/integration_inbox): who may talk to IRIS, one conversation per channel
    du = raw.get("discord_users") if isinstance(raw.get("discord_users"), dict) else {}
    s["discord_users"] = {str(k)[:30]: {"name": str((v or {}).get("name") or k)[:80], "allowed": bool((v or {}).get("allowed")),
                                        "first_seen": (v or {}).get("first_seen")}
                          for k, v in list(du.items())[:200] if isinstance(v, dict)}
    dt = raw.get("discord_threads") if isinstance(raw.get("discord_threads"), dict) else {}
    s["discord_threads"] = {str(k)[:40]: str(v)[:80] for k, v in list(dt.items())[:500]}
    s["panel_min"] = raw.get("panel_min") if raw.get("panel_min") in RANK else "info"
    dests = []
    for d in (raw.get("destinations") or [])[:MAX_DESTINATIONS]:
        if not isinstance(d, dict) or d.get("via") not in ("telegram_bot", "mcp"):
            continue
        if d["via"] == "mcp" and (d.get("tool") not in SEND_TOOLS or not str(d.get("server") or "").strip()):
            continue
        dests.append({
            "id": str(d.get("id") or uuid.uuid4().hex[:8])[:16],
            "label": str(d.get("label") or d.get("server") or "Telegram")[:60],
            "via": d["via"],
            "server": str(d.get("server") or "")[:60],
            "tool": str(d.get("tool") or "")[:60],
            "to": str(d.get("to") or "")[:200],
            "min_level": d.get("min_level") if d.get("min_level") in RANK else "critical",
            "on": bool(d.get("on", True)),
            "last_ok": d.get("last_ok"), "last_error": d.get("last_error"),
        })
    s["destinations"] = dests
    inc = raw.get("incoming") if isinstance(raw.get("incoming"), dict) else {}
    s["incoming"] = {str(k)[:60]: bool(v) for k, v in list(inc.items())[:MAX_SOURCES]}
    return s


def settings() -> Dict[str, Any]:
    """The current settings (a copy). Absent file = the defaults; an unreadable one is logged and = the defaults."""
    global _cache
    with _lock:
        if _cache is None:
            try:
                _cache = _clean(json.loads(PATH.read_text(encoding="utf-8")))
            except FileNotFoundError:
                _cache = _clean(None)
            except (OSError, ValueError) as exc:
                logger.warning("[alert_delivery] settings unreadable, using defaults: %r", exc)
                _cache = _clean(None)
        return json.loads(json.dumps(_cache))


def _save_locked(s: Dict[str, Any]) -> None:
    PATH.parent.mkdir(parents=True, exist_ok=True)
    tmp = PATH.with_name(PATH.name + ".tmp")
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(s, fh, indent=2)
        fh.flush()
        os.fsync(fh.fileno())
    tmp.replace(PATH)


def save(new: Dict[str, Any]) -> Dict[str, Any]:
    """Replace the settings (cleaned). The send outcomes of a kept destination survive an edit."""
    global _cache
    s = _clean(new)
    with _lock:
        old = {d["id"]: d for d in (_cache or {}).get("destinations", [])}
        for d in s["destinations"]:
            if d["id"] in old and d.get("last_ok") is None and d.get("last_error") is None:
                d["last_ok"], d["last_error"] = old[d["id"]].get("last_ok"), old[d["id"]].get("last_error")
        _save_locked(s)
        _cache = s
    logger.info("[alert_delivery] settings saved: enabled=%s panel_min=%s destinations=%d incoming_on=%d",
                s["enabled"], s["panel_min"], len(s["destinations"]), sum(s["incoming"].values()))
    return settings()


def enabled() -> bool:
    return bool(settings().get("enabled", True))


def reaches(level: str, min_level: str) -> bool:
    return RANK.get(level, 0) >= RANK.get(min_level, 2)


# ── incoming ────────────────────────────────────────────────────────────────────────────────────────────────────
def incoming_allowed(source: str) -> bool:
    """A sender may raise alerts only when the owner switched it on. A refused sender is remembered for the card."""
    src = str(source or "")[:60]
    if settings()["incoming"].get(src) is True:
        return True
    with _lock:
        if src in _asked or len(_asked) < MAX_SOURCES:
            _asked[src] = time.time()
    logger.info("[alert_delivery] incoming refused source=%s (not switched on)", src)
    return False


def asked_sources() -> Dict[str, float]:
    with _lock:
        return dict(_asked)


# ── where an alert can go ───────────────────────────────────────────────────────────────────────────────────────
def available() -> Dict[str, Any]:
    """What the card can offer: the Telegram bot (configured or not) and each connected MCP server with a known send
    tool. Never raises."""
    out: Dict[str, Any] = {"telegram_bot": False, "mcp": [], "mcp_servers": []}
    try:
        from backend.channels.telegram_notifier import get_telegram_notifier

        out["telegram_bot"] = bool(get_telegram_notifier().is_configured())
    except Exception as exc:  # noqa: BLE001
        logger.warning("[alert_delivery] telegram check failed: %r", exc)
    try:
        from backend.mcp.server_manager import get_server_manager

        sm = get_server_manager()
        out["mcp_servers"] = sorted(sm.get_connected_servers())
        for t in sm.get_all_tools():
            name = str(t.get("name") or "")
            server = str(t.get("server") or t.get("server_name") or "")
            # IRIS's own Telegram integration is the "Telegram bot" choice already (same bot, same chat): offering
            # its MCP send tool too showed one bot twice (2026-12-02)
            if name in SEND_TOOLS and server and server != "telegram":
                out["mcp"].append({"server": server, "tool": name, "to_field": SEND_TOOLS[name][0],
                                   "shape": SEND_TOOLS[name][1]})
    except Exception as exc:  # noqa: BLE001
        logger.warning("[alert_delivery] MCP listing failed: %r", exc)
    return out


def _text(row: Dict[str, Any]) -> str:
    head = f"IRIS - {str(row.get('level') or 'info').upper()}: {row.get('title', '')}"
    msg = str(row.get("message") or "").strip()
    return f"{head}\n{msg}" if msg else head


def _send(dest: Dict[str, Any], row: Dict[str, Any]) -> Tuple[bool, str]:
    """One send. (ok, error). Blocking (up to SEND_TIMEOUT_S): runs on the delivery lane only."""
    if dest["via"] == "telegram_bot":
        from backend.channels.telegram_notifier import get_telegram_notifier

        import html

        # the notifier sends with parse_mode HTML: a raw "<" or "&" in an alert makes Telegram refuse the message
        r = get_telegram_notifier().send_message(html.escape(_text(row), quote=False))
        return bool(r.get("success")), str(r.get("error") or "")
    to_field, shape = SEND_TOOLS[dest["tool"]]
    if not dest.get("to"):
        return False, f"no {to_field} set"
    if shape == "email":
        args = {to_field: dest["to"], "subject": _text(row).split("\n", 1)[0][:150], "body": _text(row)}
    else:
        args = {to_field: dest["to"], "message": _text(row)}
    import asyncio

    from backend.mcp.server_manager import get_server_manager

    gw = getattr(__import__("sys").modules.get("backend.iris_gateway"), "_iris_gateway", None)
    loop = getattr(gw, "_main_loop", None)
    if loop is None or not loop.is_running():
        return False, "the app's event loop is not running"
    fut = asyncio.run_coroutine_threadsafe(get_server_manager().call_tool(dest["server"], dest["tool"], args), loop)
    res = fut.result(timeout=SEND_TIMEOUT_S)
    if res is None:
        return False, f"{dest['server']} did not answer (not connected?)"
    if isinstance(res, dict) and (res.get("isError") or res.get("error")):
        return False, str(res.get("error") or res.get("content") or "the tool reported an error")[:200]
    return True, ""


def _record(dest_id: str, ok: bool, err: str) -> None:
    global _cache
    with _lock:
        s = _cache if _cache is not None else None
        if s is None:
            return
        for d in s["destinations"]:
            if d["id"] == dest_id:
                d["last_ok" if ok else "last_error"] = time.time() if ok else f"{time.strftime('%H:%M')} {err}"[:220]
                if ok:
                    d["last_error"] = None
        try:
            _save_locked(s)
        except OSError as exc:
            logger.warning("[alert_delivery] outcome not saved: %r", exc)


def deliver_now(row: Dict[str, Any], only: Optional[str] = None) -> List[Dict[str, Any]]:
    """Send ``row`` to every switched-on destination its level reaches (or to ``only``, a test - any level).
    Returns [{id, ok, error}]. Never raises."""
    results = []
    for d in settings()["destinations"]:
        if only is not None and d["id"] != only:
            continue
        if only is None and (not d["on"] or not reaches(str(row.get("level") or "info"), d["min_level"])):
            continue
        try:
            ok, err = _send(d, row)
        except Exception as exc:  # noqa: BLE001 - one destination never stops the next
            ok, err = False, f"{type(exc).__name__}: {exc}"[:200]
        _record(d["id"], ok, err)
        (logger.info if ok else logger.warning)(
            "[alert_delivery] id=%s level=%s dest=%s via=%s ok=%s %s",
            row.get("id"), row.get("level"), d["id"], d["via"], ok, err)
        results.append({"id": d["id"], "ok": ok, "error": err})
    return results


def deliver(row: Dict[str, Any]) -> bool:
    """Queue the sends on the ``alert_delivery`` lane. Never blocks, never raises."""
    try:
        if not any(d["on"] and reaches(str(row.get("level") or "info"), d["min_level"])
                   for d in settings()["destinations"]):
            return False
        from backend.utils.durability_queue import lane

        ok = bool(lane("alert_delivery").submit(f"deliver:{row.get('id')}", deliver_now, dict(row)))
        if not ok:
            logger.warning("[alert_delivery] id=%s dropped (lane full)", row.get("id"))
        return ok
    except Exception as exc:  # noqa: BLE001
        logger.warning("[alert_delivery] id=%s not queued: %r", row.get("id"), exc)
        return False
