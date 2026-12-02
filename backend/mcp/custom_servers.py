"""Custom MCP servers - added by the owner (Automate > Integrations) or by the agent (tool mcp_add_server, which always
asks the owner first). Owner, 2026-12-01: "make sure custom ones can be built as well and the agent access to create
those".

  * Store: data/mcp_servers.json - [{name, type, command, args, url, env, secret_env, enabled, added_by, added_at}].
    `env` holds plain values; a SECRET value is kept in the OS keyring (service "iris", account "mcp:<name>:<KEY>")
    and only its key name is stored (`secret_env`). The file never holds a secret.
  * Connect: ServerManager (backend/mcp/server_manager.py) - stdio (command + args), websocket or http (url). At start
    every enabled server connects in the background (connect_all_enabled, from main.py); never on /health's path.
  * Environment: a stdio server gets ONLY the basic system variables (BASE_ENV_KEYS) plus its own env and secrets -
    never the app's environment (it held every API key the app has; 2026-12-01 finding).
  * The ServerManager singleton is ONE writer per server name; this module serialises adds/removes with a lock.
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import threading
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

logger = logging.getLogger(__name__)

PATH = Path(__file__).resolve().parents[2] / "data" / "mcp_servers.json"
KEYRING_SERVICE = "iris"
MAX_SERVERS = 50
NAME_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,39}$")
ENV_KEY_RE = re.compile(r"^[A-Z_][A-Z0-9_]{0,63}$")
# What a program needs to start on Windows (and its POSIX twins) - nothing that carries a secret.
BASE_ENV_KEYS = ("PATH", "PATHEXT", "SYSTEMROOT", "SYSTEMDRIVE", "WINDIR", "COMSPEC", "TEMP", "TMP", "HOME",
                 "USERPROFILE", "HOMEDRIVE", "HOMEPATH", "APPDATA", "LOCALAPPDATA", "PROGRAMDATA",
                 "PROGRAMFILES", "PROGRAMFILES(X86)", "COMMONPROGRAMFILES", "NUMBER_OF_PROCESSORS",
                 "PROCESSOR_ARCHITECTURE", "LANG", "LC_ALL", "USER", "USERNAME", "SHELL")
_lock = threading.Lock()
_errors: Dict[str, str] = {}      # last connect error per server, for the card


def _load() -> List[Dict[str, Any]]:
    try:
        raw = json.loads(PATH.read_text(encoding="utf-8"))
        return [r for r in raw if isinstance(r, dict) and NAME_RE.match(str(r.get("name") or ""))][:MAX_SERVERS] \
            if isinstance(raw, list) else []
    except FileNotFoundError:
        return []
    except (OSError, ValueError) as exc:
        logger.warning("[mcp_custom] store unreadable, no custom servers: %r", exc)
        return []


def _save(rows: List[Dict[str, Any]]) -> None:
    PATH.parent.mkdir(parents=True, exist_ok=True)
    tmp = PATH.with_name(PATH.name + ".tmp")
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(rows, fh, indent=2)
        fh.flush()
        os.fsync(fh.fileno())
    tmp.replace(PATH)


def servers() -> List[Dict[str, Any]]:
    """The stored custom servers (copies; no secret values)."""
    with _lock:
        return [dict(r) for r in _load()]


def validate(spec: Dict[str, Any]) -> Dict[str, Any]:
    """A clean server record from ``spec``, or ValueError with a plain reason."""
    name = str(spec.get("name") or "").strip().lower()
    if not NAME_RE.match(name):
        raise ValueError("name: lowercase letters, digits, '-' or '_', at most 40, starting with a letter or digit")
    typ = str(spec.get("type") or "stdio")
    if typ not in ("stdio", "websocket", "http"):
        raise ValueError("type: stdio, websocket or http")
    rec: Dict[str, Any] = {"name": name, "type": typ, "enabled": bool(spec.get("enabled", True))}
    if typ == "stdio":
        command = str(spec.get("command") or "").strip()
        if not command or len(command) > 400:
            raise ValueError("command: the program to start, e.g. npx, node, python, or a full path")
        args = spec.get("args") or []
        if isinstance(args, str):
            args = args.split()
        if not isinstance(args, list) or len(args) > 40 or any(len(str(a)) > 400 for a in args):
            raise ValueError("args: a list of at most 40 arguments")
        rec.update(command=command, args=[str(a) for a in args])
    else:
        url = str(spec.get("url") or "").strip()
        scheme = ("ws://", "wss://") if typ == "websocket" else ("http://", "https://")
        if not url.startswith(scheme) or len(url) > 400:
            raise ValueError(f"url: must start with {' or '.join(scheme)}")
        rec["url"] = url
    env = spec.get("env") or {}
    if not isinstance(env, dict) or len(env) > 30:
        raise ValueError("env: at most 30 KEY=value pairs")
    for k, v in env.items():
        if not ENV_KEY_RE.match(str(k)) or len(str(v)) > 2000:
            raise ValueError(f"env: bad key or value for {k!r} (keys are UPPER_CASE)")
    rec["env"] = {str(k): str(v) for k, v in env.items()}
    return rec


def add(spec: Dict[str, Any], *, secrets: Optional[Dict[str, str]] = None, added_by: str = "owner") -> Dict[str, Any]:
    """Store (or replace) a server and its secrets. Returns the stored record. ValueError on a bad spec."""
    rec = validate(spec)
    secrets = {str(k): str(v) for k, v in (secrets or {}).items() if str(v)}
    for k in secrets:
        if not ENV_KEY_RE.match(k):
            raise ValueError(f"secret: bad key {k!r} (keys are UPPER_CASE)")
    if set(secrets) & set(rec["env"]):
        raise ValueError("a key is both a plain value and a secret")
    import keyring

    with _lock:
        rows = [r for r in _load() if r.get("name") != rec["name"]]
        if len(rows) >= MAX_SERVERS:
            raise ValueError(f"at most {MAX_SERVERS} custom servers")
        for k, v in secrets.items():
            keyring.set_password(KEYRING_SERVICE, f"mcp:{rec['name']}:{k}", v)
        rec.update(secret_env=sorted(secrets), added_by=added_by if added_by in ("owner", "agent") else "owner",
                   added_at=time.time())
        rows.append(rec)
        _save(rows)
    logger.info("[mcp_custom] stored server=%s type=%s by=%s secrets=%d", rec["name"], rec["type"], rec["added_by"],
                len(secrets))
    return dict(rec)


def remove(name: str) -> bool:
    """Forget a server and its secrets (it is disconnected by the caller). False when it was not stored."""
    import keyring

    with _lock:
        rows = _load()
        hit = next((r for r in rows if r.get("name") == name), None)
        if hit is None:
            return False
        for k in hit.get("secret_env") or []:
            try:
                keyring.delete_password(KEYRING_SERVICE, f"mcp:{name}:{k}")
            except Exception:  # noqa: BLE001 - already gone
                pass
        _save([r for r in rows if r.get("name") != name])
    _errors.pop(name, None)
    logger.info("[mcp_custom] removed server=%s", name)
    return True


def process_env(rec: Dict[str, Any]) -> Dict[str, str]:
    """The environment a stdio server starts with: the basic system variables, its env, its secrets. Nothing else."""
    env = {k: v for k, v in os.environ.items() if k.upper() in BASE_ENV_KEYS}
    env.update(rec.get("env") or {})
    if rec.get("secret_env"):
        import keyring

        for k in rec["secret_env"]:
            v = keyring.get_password(KEYRING_SERVICE, f"mcp:{rec['name']}:{k}")
            if v is not None:
                env[k] = v
    return env


def _config(rec: Dict[str, Any]):
    from backend.mcp.server_manager import ServerConfig

    return ServerConfig(name=rec["name"], type=rec["type"], command=rec.get("command"), args=rec.get("args"),
                        url=rec.get("url"), enabled=bool(rec.get("enabled", True)),
                        env=process_env(rec) if rec["type"] == "stdio" else None)


async def connect(name: str) -> bool:
    """(Re)connect one stored server through the ServerManager. Records the error for the card. Never raises."""
    from backend.mcp.server_manager import get_server_manager

    rec = next((r for r in servers() if r.get("name") == name), None)
    if rec is None:
        return False
    sm = get_server_manager()
    try:
        if sm.is_connected(name):
            await sm.disconnect_server(name)
        sm.register_server(_config(rec))
        ok = await sm.connect_server(name)
        health = sm.get_server_health(name)
        _errors[name] = "" if ok else (getattr(health, "error_message", None) or "the server did not answer")
        logger.info("[mcp_custom] connect server=%s ok=%s %s", name, ok, _errors[name])
        return ok
    except Exception as exc:  # noqa: BLE001
        _errors[name] = f"{type(exc).__name__}: {exc}"[:300]
        logger.warning("[mcp_custom] connect server=%s failed: %s", name, _errors[name])
        return False


async def disconnect(name: str) -> None:
    """Stop a server for good (its health monitor would otherwise restart it)."""
    from backend.mcp.server_manager import get_server_manager

    try:
        await get_server_manager().unregister_server(name)
    except Exception as exc:  # noqa: BLE001
        logger.warning("[mcp_custom] disconnect server=%s failed: %r", name, exc)


async def connect_all_enabled() -> Dict[str, bool]:
    """At start: connect every enabled custom server, one after another (a slow one never blocks the app)."""
    out = {}
    for rec in servers():
        if rec.get("enabled", True):
            out[rec["name"]] = await connect(rec["name"])
    if out:
        logger.info("[mcp_custom] start: %s", out)
    return out


def status() -> List[Dict[str, Any]]:
    """Every custom server for the card: its record (no secret values), connected, its tools, the last error."""
    from backend.mcp.server_manager import get_server_manager

    sm = get_server_manager()
    out = []
    for rec in servers():
        name = rec["name"]
        connected = sm.is_connected(name)
        client = sm.get_client(name)
        tools = [{"name": t.name, "description": (t.description or "")[:200], "args": _args_line(t.input_schema)}
                 for t in (client.get_tools() if (client and connected) else [])]
        out.append({**rec, "connected": connected, "tools": tools, "error": _errors.get(name) or None})
    return out


def integration_status() -> List[Dict[str, Any]]:
    """The integration servers (Gmail, Discord, ... - backend/integrations) that run through the MCP manager:
    name, connected, tools. They are started and stopped by the integration lifecycle, not here."""
    from backend.mcp.server_manager import get_server_manager

    try:
        from backend.integrations.registry_loader import get_registry_loader

        ids = [c.id for c in get_registry_loader().get_all_integrations()]
    except Exception as exc:  # noqa: BLE001
        logger.warning("[mcp_custom] integration list unreadable: %r", exc)
        return []
    sm = get_server_manager()
    out = []
    for name in ids:
        if sm.get_server(name) is None:
            continue
        connected = sm.is_connected(name)
        client = sm.get_client(name)
        out.append({"name": name, "kind": "integration", "connected": connected, "error": None,
                    "tools": [{"name": t.name, "description": (t.description or "")[:200],
                               "args": _args_line(t.input_schema)}
                              for t in (client.get_tools() if (client and connected) else [])]})
    return out


# ── The agent's tools (backend/agent/tool_registry: mcp_list_servers / mcp_call / mcp_add_server) ─────────────────
# One stable set of tools instead of one tool per server tool: the node menu (and the Oracle's tool_choice menu)
# stays the same whatever servers are connected. mcp_add_server is DESTRUCTIVE (it starts a program on this computer):
# the permission gate always asks the owner, and shows the command. It cannot set secrets - the owner adds those in
# Automate > Integrations.
# mcp_search / mcp_scaffold_server (backend/mcp/builder.py): the "connect or build" order lives in code - adding or
# building is REFUSED without a registry search in the last 30 minutes.
AGENT_TOOLS = ("mcp_list_servers", "mcp_call", "mcp_add_server", "mcp_search", "mcp_scaffold_server")
_SEARCH_FIRST = ("Search the MCP registry first with mcp_search (for the app or service): reuse an existing server "
                 "when one fits; build one with mcp_scaffold_server only when none does.")
_MAX_RESULT_CHARS = 8000


def _args_line(schema: Any) -> str:
    """'query* (string), maxResults (number)' from a tool's inputSchema; * = required. '' when it takes none."""
    props = (schema or {}).get("properties") or {} if isinstance(schema, dict) else {}
    req = set((schema or {}).get("required") or []) if isinstance(schema, dict) else set()
    return ", ".join(f"{k}{'*' if k in req else ''} ({(v or {}).get('type', 'any')})" for k, v in props.items())[:300]


def _args_problem(schema: Any, args: Dict[str, Any]) -> str:
    """Why these arguments do not fit the tool's inputSchema ('' = they fit). Only names are checked: unknown and
    missing-required. A schema without properties (or open additionalProperties) accepts anything."""
    if not isinstance(schema, dict):
        return ""
    props = schema.get("properties") or {}
    if not props:
        return ""
    unknown = [k for k in args if k not in props]
    if unknown and schema.get("additionalProperties", False) is not True:
        return (f"unknown argument(s) {', '.join(unknown)}; this tool takes: {_args_line(schema)} (* = required)")
    missing = [k for k in (schema.get("required") or []) if k not in args or args[k] in (None, "")]
    if missing:
        return f"missing required argument(s) {', '.join(missing)}; this tool takes: {_args_line(schema)}"
    # a value outside a fixed set (2026-12-02: format "text" / "raw" for gmail_read_message - one failed, one crashed
    # the server's parser, and each retry cost a model step)
    for k, v in args.items():
        allowed = (props.get(k) or {}).get("enum") if isinstance(props.get(k), dict) else None
        if allowed and v not in allowed:
            return f"{k}={v!r} is not allowed; use one of: {', '.join(map(str, allowed))}"
    return ""


_LONG_FIELD = 3000


def _compact(data: Any) -> Any:
    """Make a server's answer cheaper to read, without dropping information (2026-12-02: 99 Twitch emails took 27
    searches because ~18 fit in a result):
      * a field with the SAME value in every item of a list (an email's "to" = the owner) moves to one "_same" entry;
      * a text field longer than _LONG_FIELD chars (an 84 KB HTML body) is cut with a note naming its length.
    Never raises; returns the input unchanged on anything unexpected."""
    try:
        def cut(v: Any) -> Any:
            if isinstance(v, str) and len(v) > _LONG_FIELD:
                return v[:_LONG_FIELD] + f" [... {len(v) - _LONG_FIELD} more chars cut]"
            if isinstance(v, dict):
                return {k: cut(x) for k, x in v.items()}
            if isinstance(v, list):
                return [cut(x) for x in v]
            return v

        def fold(items: list) -> tuple:
            if len(items) < 3 or not all(isinstance(i, dict) for i in items):
                return items, {}
            keys = set(items[0])
            same = {k: items[0][k] for k in keys
                    if not isinstance(items[0][k], (dict, list)) and all(k in i and i[k] == items[0][k] for i in items)}
            if not same:
                return items, {}
            return [{k: v for k, v in i.items() if k not in same} for i in items], same

        data = cut(data)
        if isinstance(data, list):
            items, same = fold(data)
            return {"items": items, "_same": same} if same else items
        if isinstance(data, dict):
            out = dict(data)
            for k, v in data.items():
                if isinstance(v, list):
                    items, same = fold(v)
                    if same:
                        out[k] = items
                        out.setdefault("_same", {})[k] = same
            # an HTML copy beside a text body says the same thing twice
            if isinstance(out.get("body"), str) and out.get("htmlBody") and out.get("body") != out.get("htmlBody"):
                out.pop("htmlBody", None)
            return out
        return data
    except Exception:  # noqa: BLE001 - compaction is a nicety
        return data


def _shrink_to_fit(data: Any, limit: int) -> Any:
    """Drop trailing items of the LARGEST list (top level or one level down) until the JSON fits, and say so -
    a list cut mid-item left the agent unable to read any of it (2026-12-02). None when no list can be shrunk."""
    holder, key, items = None, None, None
    if isinstance(data, list):
        items = data
    elif isinstance(data, dict):
        lists = [(k, v) for k, v in data.items() if isinstance(v, list) and v]
        if lists:
            key, items = max(lists, key=lambda kv: len(json.dumps(kv[1], ensure_ascii=False, default=str)))
            holder = data
    if not items:
        return None
    total = len(items)
    keep = total
    while keep > 1:
        keep = max(1, keep * 3 // 4) if keep > 4 else keep - 1
        part = items[:keep]
        note = (f"showing {keep} of {total} items - ask for fewer (maxResults/limit), the next page (pageToken), "
                f"or a narrower query")
        shaped = {**holder, key: part, "_cut": note} if holder is not None else {"items": part, "_cut": note}
        if len(json.dumps(shaped, ensure_ascii=False, separators=(",", ":"), default=str)) <= limit:
            return shaped
    return None


MAX_PAGES = 5


def _answer_data(res: Any) -> Any:
    """The JSON a server put in its text content, or None."""
    parts = res.get("content") if isinstance(res, dict) else None
    if not isinstance(parts, list):
        return None
    try:
        return json.loads("".join(str(p.get("text") or "") for p in parts if isinstance(p, dict)
                                  and p.get("type") == "text"))
    except (ValueError, TypeError):
        return None


async def _follow_pages(sm: Any, server: str, tool: str, args: Dict[str, Any], res: Any) -> Any:
    """Fetch the next pages a tool offers (nextPageToken -> pageToken) and merge their list, up to MAX_PAGES and the
    result size the agent can read - one call instead of one model step per page (2026-12-02: a week of Twitch email
    took 13 searches; the agent paged and then split the week by date because each answer said "more"). The last
    nextPageToken stays, so the agent can still ask for more. Never raises; returns the first answer on a problem."""
    try:
        data = _answer_data(res)
        if not isinstance(data, dict) or not data.get("nextPageToken"):
            return res
        key = next((k for k, v in data.items() if isinstance(v, list)), None)
        if key is None:
            return res
        merged = dict(data)
        for _ in range(MAX_PAGES - 1):
            token = merged.get("nextPageToken")
            if not token or len(json.dumps(_compact(dict(merged)), default=str)) >= _MAX_RESULT_CHARS:
                break
            nxt = await sm.call_tool(server, tool, {**args, "pageToken": token})
            more = _answer_data(nxt)
            if not isinstance(more, dict) or (isinstance(nxt, dict) and nxt.get("isError")):
                break
            merged[key] = list(merged.get(key) or []) + list(more.get(key) or [])
            merged["nextPageToken"] = more.get("nextPageToken")
            if not merged["nextPageToken"]:
                merged.pop("nextPageToken", None)
        merged["_pages"] = f"{len(merged.get(key) or [])} {key} gathered" + (
            " (more remain: pass pageToken=nextPageToken)" if merged.get("nextPageToken") else " (all of them)")
        return {"content": [{"type": "text", "text": json.dumps(merged, ensure_ascii=False, default=str)}]}
    except Exception as exc:  # noqa: BLE001 - the first page stands
        logger.warning("[mcp_custom] paging %s.%s failed: %r", server, tool, exc)
        return res


def _agent_result(server: str, tool: str, res: Any) -> Dict[str, Any]:
    """What the agent reads from an MCP answer: the server's OWN text (not the protocol envelope JSON-escaped a second
    time), JSON made compact, a long list cut at a whole item with a note, isError reported as a failure."""
    is_error = bool(res.get("isError")) if isinstance(res, dict) else False
    parts = res.get("content") if isinstance(res, dict) else None
    if isinstance(parts, list) and parts and all(isinstance(p, dict) for p in parts):
        texts = [str(p.get("text") or "") for p in parts if p.get("type") == "text"]
        others = [p.get("type") for p in parts if p.get("type") != "text"]
        text = "\n".join(texts) + (f"\n[also returned: {', '.join(map(str, others))}]" if others else "")
    else:
        text = json.dumps(res, ensure_ascii=False, default=str)
    data = None
    try:
        data = json.loads(text)
        # the scam rule DECIDES (it only adds a "_warning" to a flagged email, so the reply can tell the owner)
        from backend.agent import mail_phish

        mail_phish.warn(server, tool, data)
        data = _compact(data)
        text = json.dumps(data, ensure_ascii=False, separators=(",", ":"), default=str)
    except (ValueError, TypeError):
        pass
    if data is not None and not is_error:
        # the Oracle's mail_triage shadow scores the emails on its own lane - never on this answer path
        from backend.agent import mail_triage

        mail_triage.observe(server, tool, data)
    truncated = False
    if len(text) > _MAX_RESULT_CHARS:
        truncated = True
        shaped = _shrink_to_fit(data, _MAX_RESULT_CHARS) if data is not None else None
        text = (json.dumps(shaped, ensure_ascii=False, separators=(",", ":"), default=str) if shaped is not None
                else text[:_MAX_RESULT_CHARS] + " [cut: the answer was longer - ask for less]")
    if is_error:
        return {"success": False, "error": f"{server}.{tool}: {text[:1000]}", "result": text, "truncated": truncated}
    return {"success": True, "result": text, "truncated": truncated}


async def run_agent_tool(tool_name: str, params: Dict[str, Any]) -> Dict[str, Any]:
    """Run one of AGENT_TOOLS. Returns {success, ...} / {success: False, error}. Never raises."""
    try:
        if tool_name == "mcp_list_servers":
            rows = status() + integration_status()
            return {"success": True, "servers": [
                {"name": r["name"], "connected": r["connected"], "error": r.get("error"),
                 "tools": [t["name"] + (f" ({t['args']})" if t.get("args") else " (no arguments)")
                           + (f" - {t['description'][:100]}" if t.get("description") else "")
                           for t in r["tools"]]} for r in rows],
                "note": "" if rows else "no custom MCP server is set up; mcp_add_server adds one (the owner approves)"}
        if tool_name == "mcp_call":
            server = str(params.get("server") or "")
            tool = str(params.get("tool") or "")
            args = params.get("arguments") or {}
            if isinstance(args, str):
                args = json.loads(args) if args.strip() else {}
            if not isinstance(args, dict):
                return {"success": False, "error": "arguments must be an object"}
            integration = any(r["name"] == server for r in integration_status())
            if not integration and not any(r["name"] == server for r in servers()):
                return {"success": False, "error": f"no MCP server named {server!r} (see mcp_list_servers)"}
            from backend.mcp.server_manager import get_server_manager

            sm = get_server_manager()
            if integration and not sm.is_connected(server):
                return {"success": False, "error": f"the {server} integration is not running (turn it on in Automate > Integrations)"}
            if not integration and not sm.is_connected(server) and not await connect(server):
                return {"success": False, "error": f"{server} is not connected: {_errors.get(server)}"}
            client = sm.get_client(server)
            spec = client.get_tool(tool) if client is not None else None
            if client is not None and spec is None:
                return {"success": False, "error": f"{server} has no tool {tool!r}",
                        "tools": [t.name for t in client.get_tools()]}
            problem = _args_problem(getattr(spec, "input_schema", None), args)
            if problem:
                # a misnamed argument was IGNORED by the server, which answered its default (2026-12-02: every Gmail
                # search returned the same inbox page and the step looped "unchanged result")
                return {"success": False, "error": f"{server}.{tool}: {problem}"}
            res = await sm.call_tool(server, tool, args)
            if res is None:
                return {"success": False, "error": f"{server}.{tool} failed or did not answer (see the server's log)"}
            if "pageToken" in ((getattr(spec, "input_schema", None) or {}).get("properties") or {}):
                res = await _follow_pages(sm, server, tool, args, res)
            # off the loop: the scam check consults the Oracle (blocking model calls)
            return await asyncio.to_thread(_agent_result, server, tool, res)
        if tool_name == "mcp_search":
            from backend.mcp import builder

            # A search for a service that is ALREADY connected is a wrong turn (2026-12-02: a step read 5 emails,
            # then searched the registry for "gmail" and closed on that): point at the connected server instead.
            q = str(params.get("query") or "").strip().lower()
            for r in status() + integration_status():
                if r.get("connected") and q and (q == r["name"].lower() or r["name"].lower() in q.split()):
                    return {"success": True, "already_connected": r["name"],
                            "note": f"{r['name']} is already connected - read or act on it with mcp_call "
                                    f"(server={r['name']!r}); the registry has nothing more for you",
                            "tools": [t["name"] + (f" ({t['args']})" if t.get("args") else "")
                                      for t in r["tools"]]}
            return builder.search(str(params.get("query") or ""))
        if tool_name == "mcp_scaffold_server":
            from backend.mcp import builder

            if not builder.searched_recently():
                return {"success": False, "error": _SEARCH_FIRST}
            tools = params.get("tools") or []
            if isinstance(tools, str):
                tools = json.loads(tools) if tools.strip() else []
            return builder.scaffold(str(params.get("name") or ""), str(params.get("description") or ""), tools,
                                    overwrite=bool(params.get("overwrite")))
        if tool_name == "mcp_add_server":
            from backend.mcp import builder

            if not builder.searched_recently():
                return {"success": False, "error": _SEARCH_FIRST}
            spec = {k: params.get(k) for k in ("name", "type", "command", "args", "url", "env")
                    if params.get(k) is not None}
            if isinstance(spec.get("env"), str):
                spec["env"] = json.loads(spec["env"]) if spec["env"].strip() else {}
            rec = add(spec, added_by="agent")
            ok = await connect(rec["name"])
            row = next((r for r in status() if r["name"] == rec["name"]), {})
            return {"success": ok, "server": rec["name"], "connected": ok, "error": row.get("error"),
                    "tools": [t["name"] for t in row.get("tools", [])], "next_steps": builder.NEXT_STEPS}
        return {"success": False, "error": f"unknown MCP tool {tool_name}"}
    except ValueError as exc:
        return {"success": False, "error": str(exc)}
    except Exception as exc:  # noqa: BLE001 - a tool error is a result, never a crash
        logger.warning("[mcp_custom] agent tool %s failed: %r", tool_name, exc)
        return {"success": False, "error": f"{type(exc).__name__}: {exc}"[:300]}


# ── Claude-Code-style import (owner, 2026-12-01: "much like claude code") ───────────────────────────────────────────
# The block every MCP server's README shows (.mcp.json / claude_desktop_config.json):
#   {"mcpServers": {"name": {"command": "npx", "args": [...], "env": {...}}, "web": {"type": "http", "url": "..."}}}
# A bare {"name": {...}} map (no "mcpServers" wrapper) is accepted too. env values whose KEY looks secret go to the
# OS keyring; the rest stay plain settings.
SECRET_KEY_RE = re.compile(r"(KEY|TOKEN|SECRET|PASSWORD|PASSWD|CREDENTIAL|AUTH)", re.I)


def parse_import(text: str) -> List[Dict[str, Any]]:
    """[{spec, secrets}] from a pasted JSON block, or ValueError with a plain reason."""
    try:
        doc = json.loads(text)
    except ValueError as exc:
        raise ValueError(f"that is not valid JSON: {exc}") from exc
    if not isinstance(doc, dict):
        raise ValueError('expected {"mcpServers": {"name": {...}}}')
    block = doc.get("mcpServers", doc)
    if not isinstance(block, dict) or not block:
        raise ValueError('no servers found: expected {"mcpServers": {"name": {...}}}')
    out = []
    for name, cfg in block.items():
        if not isinstance(cfg, dict):
            raise ValueError(f"{name}: expected an object")
        typ = str(cfg.get("type") or ("stdio" if cfg.get("command") else "http")).lower()
        if typ == "sse":
            raise ValueError(f"{name}: the old SSE transport is not supported; use the server's http address")
        if typ in ("streamable-http", "streamablehttp"):
            typ = "http"
        if typ in ("ws",):
            typ = "websocket"
        env = cfg.get("env") if isinstance(cfg.get("env"), dict) else {}
        secrets = {k: str(v) for k, v in env.items() if SECRET_KEY_RE.search(str(k))}
        plain = {k: str(v) for k, v in env.items() if k not in secrets}
        spec = {"name": str(name).strip().lower().replace(" ", "-"), "type": typ, "env": plain,
                "enabled": not bool(cfg.get("disabled"))}
        if typ == "stdio":
            spec.update(command=cfg.get("command"), args=cfg.get("args") or [])
        else:
            spec["url"] = cfg.get("url")
        validate(spec)          # every server checked before any is stored
        out.append({"spec": spec, "secrets": secrets})
    return out


def set_enabled(name: str, enabled: bool) -> Optional[Dict[str, Any]]:
    """Switch a stored server on or off (the caller connects or stops it). None when it is not stored."""
    with _lock:
        rows = _load()
        hit = next((r for r in rows if r.get("name") == name), None)
        if hit is None:
            return None
        hit["enabled"] = bool(enabled)
        _save(rows)
        return dict(hit)
