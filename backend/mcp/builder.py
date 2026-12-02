"""Connect or build an MCP server - the agent's path for ANY app (a game, Blender, another program). Owner, 2026-12-01:
"no skill dependency": the order lives HERE, in code and in the tools' own answers, not in a separate text file.

THE ORDER (enforced, not advised):
  1. mcp_search      - look in the official MCP registry (registry.modelcontextprotocol.io) first. Each result carries
                       a ready setup (a package command or a remote address), its plain settings and its secrets.
  2. mcp_add_server  - REFUSED unless a search ran in the last SEARCH_WINDOW_S (custom_servers.run_agent_tool):
                       the agent cannot skip looking for an existing server. Always asks the owner (destructive).
  3. mcp_scaffold_server - ONLY when nothing fits: writes a working server from the template below (also refused
                       without a recent search). The agent fills in each tool's function, then step 2.
  Every add answers with NEXT_STEPS: a plug-in inside the app, secrets in Automate > Integrations, test one tool.

THE TEMPLATE is in this file (TEMPLATE): Python standard library only, the MCP stdio protocol done right
(initialize, notifications/initialized, ping, tools/list, tools/call, errors as isError results, logs to stderr).
backend/tests/contract/test_mcp_builder_contract.py starts a scaffolded server for real.
"""
from __future__ import annotations

import json
import logging
import re
import shutil
import sys
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

logger = logging.getLogger(__name__)

REGISTRY = "https://registry.modelcontextprotocol.io/v0/servers"
SEARCH_WINDOW_S = 1800
SRC_DIR = Path(__file__).resolve().parents[2] / "data" / "mcp_servers_src"
NAME_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,39}$")
TOOL_RE = re.compile(r"^[a-z][a-z0-9_]{0,47}$")
_last_search = {"at": 0.0, "query": ""}

NEXT_STEPS = (
    "Tell the user, in plain words: (1) if the app needs an add-on or plug-in INSIDE it (Blender, a game mod), how to "
    "install and turn it on; (2) any API key, token or password goes in Settings > Automate > Integrations, on this "
    "server (you cannot set secrets); (3) then test one tool with mcp_call.")


def searched_recently() -> bool:
    return time.time() - _last_search["at"] <= SEARCH_WINDOW_S


def _setup(srv: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """A ready mcp_add_server spec for a registry entry (prefers a local package, then a remote address)."""
    full = str(srv.get("name") or "").lower()
    last = full.split("/")[-1]
    if last in ("mcp", "server", "mcp-server", "mcp_server") and "." in full.split("/")[0]:
        last = full.split("/")[0].split(".")[1]  # "com.notion/mcp" -> "notion", not "mcp" (2026-12-02)
    name = re.sub(r"[^a-z0-9_-]", "-", last)[:40].strip("-") or "server"
    for pkg in srv.get("packages") or []:
        transport = (pkg.get("transport") or {}).get("type", "stdio")
        if transport != "stdio":
            continue
        hint = pkg.get("runtimeHint") or {"npm": "npx", "pypi": "uvx", "oci": "docker"}.get(pkg.get("registryType"), "")
        if not hint:
            continue
        ident = pkg.get("identifier") or ""
        version = pkg.get("version")
        target = f"{ident}@{version}" if version and hint == "npx" else (f"{ident}=={version}" if version and hint == "uvx" else ident)
        args = [str(a.get("value")) for a in (pkg.get("runtimeArguments") or []) if a.get("value") is not None]
        if hint == "docker":
            args = ["run", "-i", "--rm", *args]
        args.append(target)
        args += [str(a.get("value")) for a in (pkg.get("packageArguments") or []) if a.get("value") is not None]
        envs = pkg.get("environmentVariables") or []
        return {"how": "package", "available": bool(shutil.which(hint)),
                "add_with": {"name": name, "type": "stdio", "command": hint, "args": args,
                             "env": {e["name"]: "" for e in envs if not e.get("isSecret") and e.get("isRequired")}},
                "settings": [{"name": e["name"], "required": bool(e.get("isRequired")), "what": e.get("description")}
                             for e in envs if not e.get("isSecret")],
                "secrets": [{"name": e["name"], "required": bool(e.get("isRequired")), "what": e.get("description")}
                            for e in envs if e.get("isSecret")]}
    for rem in srv.get("remotes") or []:
        if rem.get("type") in ("streamable-http", "http") and rem.get("url"):
            return {"how": "remote", "available": True, "add_with": {"name": name, "type": "http", "url": rem["url"]},
                    "settings": [], "secrets": [{"name": h.get("name"), "what": h.get("description")}
                                                for h in (rem.get("headers") or []) if h.get("isSecret")]}
    return None


def search(query: str, limit: int = 8, record: bool = True) -> Dict[str, Any]:
    """The newest version of each matching server in the official registry, with a ready setup. Never raises.
    record=False for the user's library view: only the AGENT's search opens the build-your-own step."""
    import httpx

    query = str(query or "").strip()[:100]
    if not query:
        return {"success": False, "error": "say what to search for (an app or a service name)"}
    if record:
        _last_search.update(at=time.time(), query=query)
    try:
        r = httpx.get(REGISTRY, params={"search": query, "limit": 60}, timeout=20,
                      headers={"user-agent": "IRIS-Voice/1.0"})
        r.raise_for_status()
        rows = r.json().get("servers") or []
    except Exception as exc:  # noqa: BLE001 - the search can fail; the agent may still build its own
        return {"success": False, "error": f"the MCP registry did not answer ({type(exc).__name__}); you may build "
                                           f"a server with mcp_scaffold_server"}
    out, seen = [], set()
    for item in rows:
        srv = item.get("server") or {}
        meta = (item.get("_meta") or {}).get("io.modelcontextprotocol.registry/official") or {}
        if meta.get("isLatest") is False or meta.get("status") not in (None, "active") or srv.get("name") in seen:
            continue
        seen.add(srv.get("name"))
        setup = _setup(srv)
        if setup is None:
            continue
        out.append({"name": srv.get("name"), "title": srv.get("title"), "what": (srv.get("description") or "")[:200],
                    "website": srv.get("websiteUrl"), "source": (srv.get("repository") or {}).get("url"),
                    "version": srv.get("version"), **setup})
        if len(out) >= limit:
            break
    return {"success": True, "query": query, "servers": out,
            "next": ("Pick the server that fits; prefer one with a source repository or a known publisher. Add it with "
                     "mcp_add_server using `add_with` (the user approves). If none fits, build one with "
                     "mcp_scaffold_server.") if out else
                    "Nothing in the registry fits: build one with mcp_scaffold_server, then mcp_add_server."}


# ── the server template ─────────────────────────────────────────────────────────────────────────────────────────────
TEMPLATE = '''"""MCP server "{name}" - {description}

Made by IRIS (backend/mcp/builder.py template). Python standard library only. Fill in each tool_* function below:
it gets the tool's arguments as a dict and returns text (or anything JSON can hold). Raise an exception to report an
error. Logs go to stderr (stdout carries the MCP protocol - never print() to it).
"""
import json
import sys
import traceback

SERVER = {{"name": {name!r}, "version": "0.1.0"}}

# One entry per tool: what the agent sees (description + input schema) and the function that runs it.
TOOLS = {tools_json}


def log(*parts):
    print(*parts, file=sys.stderr, flush=True)

{functions}

HANDLERS = {{{handlers}}}


def send(obj):
    sys.stdout.write(json.dumps(obj) + "\\n")
    sys.stdout.flush()


def answer(mid, result=None, error=None):
    if mid is None:
        return
    send({{"jsonrpc": "2.0", "id": mid, **({{"error": error}} if error else {{"result": result}})}})


def main():
    for line in sys.stdin:
        try:
            msg = json.loads(line)
        except ValueError:
            continue
        mid, method, params = msg.get("id"), msg.get("method"), msg.get("params") or {{}}
        try:
            if method == "initialize":
                answer(mid, {{"protocolVersion": params.get("protocolVersion", "2024-11-05"),
                             "capabilities": {{"tools": {{}}}}, "serverInfo": SERVER}})
            elif method == "ping":
                answer(mid, {{}})
            elif method == "tools/list":
                answer(mid, {{"tools": [dict(name=n, **t) for n, t in TOOLS.items()]}})
            elif method == "tools/call":
                name = params.get("name")
                if name not in HANDLERS:
                    answer(mid, error={{"code": -32602, "message": f"unknown tool {{name}}"}})
                    continue
                try:
                    out = HANDLERS[name](params.get("arguments") or {{}})
                    text = out if isinstance(out, str) else json.dumps(out, ensure_ascii=False, default=str)
                    answer(mid, {{"content": [{{"type": "text", "text": text}}]}})
                except Exception as exc:  # the tool failed: an MCP error RESULT, the server keeps running
                    log(traceback.format_exc())
                    answer(mid, {{"content": [{{"type": "text", "text": f"{{type(exc).__name__}}: {{exc}}"}}], "isError": True}})
            elif mid is not None:
                answer(mid, error={{"code": -32601, "message": f"no method {{method}}"}})
            # a notification (no id, e.g. notifications/initialized) needs no answer
        except Exception as exc:
            log(traceback.format_exc())
            answer(mid, error={{"code": -32603, "message": str(exc)}})


if __name__ == "__main__":
    main()
'''

_FUNC = '''

def tool_{name}(args):
    """{description}"""
    # FILL IN: what this tool does. `args` holds: {params}. Return text (or a dict/list).
    raise NotImplementedError("tool_{name} is not written yet")
'''


def scaffold(name: str, description: str, tools: List[Dict[str, Any]], overwrite: bool = False) -> Dict[str, Any]:
    """Write data/mcp_servers_src/<name>/server.py from TEMPLATE. ValueError on a bad spec."""
    name = str(name or "").strip().lower()
    if not NAME_RE.match(name):
        raise ValueError("name: lowercase letters, digits, '-' or '_', at most 40")
    if not isinstance(tools, list) or not 1 <= len(tools) <= 40:
        raise ValueError("tools: a list of 1 to 40 tools")
    defs, funcs, handlers = {}, [], []
    for t in tools:
        tname = str((t or {}).get("name") or "").strip().lower()
        if not TOOL_RE.match(tname) or tname in defs:
            raise ValueError(f"tool name {tname!r}: lowercase letters, digits and '_', unique")
        props = (t.get("parameters") or {})
        if not isinstance(props, dict):
            raise ValueError(f"{tname}: parameters must be an object of name -> {{type, description}}")
        schema = {"type": "object",
                  "properties": {k: {"type": (v or {}).get("type", "string"), "description": (v or {}).get("description", "")}
                                 for k, v in props.items()},
                  "required": [r for r in (t.get("required") or []) if r in props]}
        desc = str(t.get("description") or tname)[:300]
        defs[tname] = {"description": desc, "inputSchema": schema}
        funcs.append(_FUNC.format(name=tname, description=desc.replace('"""', "'"), params=", ".join(props) or "nothing"))
        handlers.append(f"{tname!r}: tool_{tname}")
    folder = SRC_DIR / name
    path = folder / "server.py"
    if path.exists() and not overwrite:
        raise ValueError(f"{path} exists already (pass overwrite=true to replace it)")
    folder.mkdir(parents=True, exist_ok=True)
    path.write_text(TEMPLATE.format(name=name, description=str(description or name).replace('"""', "'")[:300],
                                    tools_json=json.dumps(defs, indent=4), functions="".join(funcs),
                                    handlers=", ".join(handlers)), encoding="utf-8")
    logger.info("[mcp_builder] scaffolded %s (%d tools) at %s", name, len(defs), path)
    return {"success": True, "path": str(path), "tools": list(defs),
            "add_with": {"name": name, "type": "stdio", "command": sys.executable, "args": [str(path)]},
            "next": (f"Fill in each tool_<name> function in {path} with edit_file (read it first). Then add it with "
                     "mcp_add_server using `add_with` (the user approves), and test a tool with mcp_call.")}
