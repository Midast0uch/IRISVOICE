"""REST for MCP servers in Automate > Integrations (owner, 2026-12-01: the Marketplace surface moved there).

  GET    /api/mcp/servers                  custom servers (record, connected, tools, last error) + IRIS's built-in servers
  POST   /api/mcp/servers {name, type, command?, args?, url?, env?, secrets?, enabled?}
                                           store (backend/mcp/custom_servers; secrets in the OS keyring) and connect
  DELETE /api/mcp/servers/{name}           stop and forget a custom server (and its secrets)
  POST   /api/mcp/servers/{name}/connect   reconnect a custom server
  POST   /api/mcp/servers/{name}/enabled {enabled}   switch it on (connect) or off (stop; kept)
  GET    /api/mcp/library?q=               the server library: the official MCP registry, searched (backend/mcp/builder),
                                           each with a ready setup and the keys it needs - the user fills them and adds
  POST   /api/mcp/import {json}            add every server of a pasted {"mcpServers": {...}} block (Claude Code's
                                           .mcp.json format); env values that look secret go to the keyring

A server added here is the owner's own action (the agent's path, tool mcp_add_server, always asks first).
"""
from __future__ import annotations

import logging
from typing import Any, Dict

from fastapi import APIRouter, HTTPException

from backend.mcp import custom_servers

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/mcp", tags=["mcp"])


def _builtin() -> list:
    """IRIS's own in-process servers (always on): name and tool count. Never raises."""
    try:
        from backend.agent.tool_bridge import get_agent_tool_bridge

        out = []
        for name, srv in (getattr(get_agent_tool_bridge(), "_mcp_servers", None) or {}).items():
            try:
                tools = srv.get_tools() if hasattr(srv, "get_tools") else []
                out.append({"name": name, "tools": len(tools or [])})
            except Exception:  # noqa: BLE001
                out.append({"name": name, "tools": None})
        return out
    except Exception as exc:  # noqa: BLE001
        logger.warning("[mcp_api] built-in servers unreadable: %r", exc)
        return []


@router.get("/library")
def library(q: str = "", limit: int = 20):
    """Plain def: FastAPI runs it on the worker pool (one HTTP call to the registry, 20 s bound)."""
    from backend.mcp import builder

    out = builder.search(q, limit=max(1, min(int(limit), 40)), record=False)
    # The service's OWN server first: a registry name is reverse-domain ("com.notion/mcp"), so the publisher whose
    # domain is the searched word ranks above third parties (2026-12-02: Notion's official server came fifth).
    word = q.strip().lower().split()[0] if q.strip() else ""

    def own(item: Dict[str, Any]) -> int:
        publisher = str(item.get("name") or "").split("/")[0].lower().split(".")
        return 0 if word and word in publisher[1:2] else 1

    if out.get("success"):
        out["servers"] = sorted(out.get("servers") or [], key=own)  # stable: registry order inside each group
    return out


@router.get("/servers")
def list_servers():
    return {"custom": custom_servers.status(), "integrations": custom_servers.integration_status(), "builtin": _builtin()}


@router.post("/servers")
async def add_server(body: Dict[str, Any]):
    secrets = body.get("secrets") if isinstance(body.get("secrets"), dict) else {}
    try:
        rec = custom_servers.add(body, secrets=secrets, added_by="owner")
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    if rec.get("enabled", True):
        await custom_servers.connect(rec["name"])
    return next((s for s in custom_servers.status() if s["name"] == rec["name"]), rec)


@router.delete("/servers/{name}")
async def delete_server(name: str):
    await custom_servers.disconnect(name)
    if not custom_servers.remove(name):
        raise HTTPException(404, "no such custom server")
    return {"removed": name}


@router.post("/servers/{name}/connect")
async def reconnect_server(name: str):
    if not any(s["name"] == name for s in custom_servers.servers()):
        raise HTTPException(404, "no such custom server")
    ok = await custom_servers.connect(name)
    return {"connected": ok, **next(s for s in custom_servers.status() if s["name"] == name)}


@router.post("/servers/{name}/enabled")
async def enable_server(name: str, body: Dict[str, Any]):
    on = bool(body.get("enabled"))
    if custom_servers.set_enabled(name, on) is None:
        raise HTTPException(404, "no such custom server")
    if on:
        await custom_servers.connect(name)
    else:
        await custom_servers.disconnect(name)
    return next(s for s in custom_servers.status() if s["name"] == name)


@router.post("/import")
async def import_servers(body: Dict[str, Any]):
    try:
        items = custom_servers.parse_import(str(body.get("json") or ""))
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    done = []
    for it in items:
        rec = custom_servers.add(it["spec"], secrets=it["secrets"], added_by="owner")
        ok = await custom_servers.connect(rec["name"]) if rec.get("enabled", True) else False
        done.append({"name": rec["name"], "connected": ok, "secrets": sorted(it["secrets"])})
    return {"added": done}
