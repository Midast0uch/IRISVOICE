"""Connect or build an MCP server for any app (backend/mcp/builder.py; owner, 2026-12-01: "no skill dependency").

Each test pins a decision or a defect found that day, and fails on the old state:
  * the order lives in code: mcp_add_server and mcp_scaffold_server are REFUSED without a recent mcp_search;
  * the template makes a server that really works (a real process: listed tools, a filled tool answers, an unfilled
    one is an error RESULT and the server keeps running);
  * the client never sent `notifications/initialized` - SDK-built servers refuse requests until it arrives;
  * Streamable HTTP: the client posted to <url>/mcp, sent no Accept header, kept no session, read no SSE;
  * the registry search keeps the newest version only and hands a ready setup, secrets apart from settings.
"""
from __future__ import annotations

import asyncio
import json
import sys
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from types import SimpleNamespace

import pytest

from backend.mcp import builder, custom_servers
from backend.mcp.server_manager import ServerConfig, get_server_manager

FIX = Path(__file__).resolve().parents[1] / "fixtures"


@pytest.fixture
def store(tmp_path, monkeypatch):
    import keyring

    keys = {}
    monkeypatch.setattr(keyring, "get_password", lambda s, a: keys.get((s, a)))
    monkeypatch.setattr(keyring, "set_password", lambda s, a, v: keys.__setitem__((s, a), v))
    monkeypatch.setattr(keyring, "delete_password", lambda s, a: keys.pop((s, a), None))
    monkeypatch.setattr(custom_servers, "PATH", tmp_path / "mcp_servers.json")
    monkeypatch.setattr(builder, "SRC_DIR", tmp_path / "src")
    monkeypatch.setattr(custom_servers, "integration_status", lambda: [])
    return tmp_path


def _run(coro):
    return asyncio.run(coro)


def test_adding_or_building_is_refused_without_a_search_first(store, monkeypatch):
    monkeypatch.setitem(builder._last_search, "at", 0.0)
    add = _run(custom_servers.run_agent_tool("mcp_add_server", {"name": "x", "command": "python"}))
    build = _run(custom_servers.run_agent_tool("mcp_scaffold_server", {"name": "x", "tools": [{"name": "a"}]}))
    assert not add["success"] and "mcp_search" in add["error"]
    assert not build["success"] and "mcp_search" in build["error"]
    assert custom_servers.servers() == []


def test_a_scaffolded_server_works_for_real(store, monkeypatch):
    """Template -> a filled tool answers, an unfilled tool is an isError result, the server keeps running, and the
    add answers with the next steps (a plug-in inside the app, secrets in the card, test a tool)."""
    import time

    monkeypatch.setitem(builder._last_search, "at", time.time())
    made = _run(custom_servers.run_agent_tool("mcp_scaffold_server", {
        "name": "scene", "description": "a test app",
        "tools": [{"name": "add_cube", "description": "Add a cube", "parameters": {"size": {"type": "number"}}},
                  {"name": "render", "description": "Render the scene"}]}))
    assert made["success"] and made["tools"] == ["add_cube", "render"]
    path = Path(made["path"])
    src = path.read_text(encoding="utf-8")
    src = src.replace('    raise NotImplementedError("tool_add_cube is not written yet")',
                      '    return f"cube of size {args.get(\'size\')}"')
    path.write_text(src, encoding="utf-8")

    async def go():
        try:
            added = await custom_servers.run_agent_tool("mcp_add_server", made["add_with"])
            assert added["success"], added
            assert sorted(added["tools"]) == ["add_cube", "render"] and "Integrations" in added["next_steps"]
            ok = await custom_servers.run_agent_tool("mcp_call", {"server": "scene", "tool": "add_cube",
                                                                   "arguments": {"size": 2}})
            assert ok["success"] and "cube of size 2" in ok["result"]
            bad = await custom_servers.run_agent_tool("mcp_call", {"server": "scene", "tool": "render"})
            assert bad["success"] is False and "not written yet" in bad["result"]
            again = await custom_servers.run_agent_tool("mcp_call", {"server": "scene", "tool": "add_cube",
                                                                      "arguments": {"size": 3}})
            assert again["success"]                                         # one failing tool did not kill it
        finally:
            await custom_servers.disconnect("scene")

    _run(go())


def test_the_client_completes_the_handshake_sdk_servers_require(store):
    async def go():
        sm = get_server_manager()
        sm.register_server(ServerConfig(name="strict", type="stdio", command=sys.executable,
                                        args=[str(FIX / "strict_mcp.py")], max_restart_attempts=0))
        try:
            assert await sm.connect_server("strict")
            assert [t.name for t in sm.get_client("strict").get_tools()] == ["hello"]
        finally:
            await sm.unregister_server("strict")

    _run(go())


class _StreamableHttp(BaseHTTPRequestHandler):
    """A tiny Streamable HTTP MCP endpoint at /mcp: a session id at initialize, required afterwards; answers in SSE."""
    SESSION = "sess-123"

    def log_message(self, *a):
        pass

    def do_POST(self):
        if self.path != "/mcp":
            self.send_response(404); self.end_headers(); return
        if "text/event-stream" not in (self.headers.get("Accept") or ""):
            self.send_response(406); self.end_headers(); return
        msg = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
        method, mid = msg.get("method"), msg.get("id")
        if method != "initialize" and self.headers.get("Mcp-Session-Id") != self.SESSION:
            self.send_response(400); self.end_headers(); return
        if mid is None:                                   # a notification
            self.send_response(202); self.end_headers(); return
        result = ({"protocolVersion": "2025-06-18", "capabilities": {"tools": {}}, "serverInfo": {"name": "web"}}
                  if method == "initialize" else
                  {"tools": [{"name": "ping_site", "inputSchema": {"type": "object"}}]} if method == "tools/list" else
                  {"content": [{"type": "text", "text": "pong"}]})
        body = f"event: message\ndata: {json.dumps({'jsonrpc': '2.0', 'id': mid, 'result': result})}\n\n".encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        if method == "initialize":
            self.send_header("Mcp-Session-Id", self.SESSION)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def test_a_streamable_http_server_connects(store):
    srv = HTTPServer(("127.0.0.1", 0), _StreamableHttp)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{srv.server_address[1]}/mcp"

    async def go():
        sm = get_server_manager()
        sm.register_server(ServerConfig(name="web", type="http", url=url, max_restart_attempts=0))
        try:
            assert await sm.connect_server("web")
            assert [t.name for t in sm.get_client("web").get_tools()] == ["ping_site"]
            res = await sm.call_tool("web", "ping_site", {})
            assert res and res["content"][0]["text"] == "pong"
        finally:
            await sm.unregister_server("web")

    try:
        _run(go())
    finally:
        srv.shutdown()


def test_the_search_keeps_the_newest_version_and_hands_a_ready_setup(monkeypatch):
    import httpx

    entry = lambda v, latest: {"server": {"name": "io.github.x/blender-mcp", "description": "Blender", "version": v,  # noqa: E731
                                          "repository": {"url": "https://github.com/x/blender-mcp"},
                                          "packages": [{"registryType": "pypi", "identifier": "blender-mcp", "version": v,
                                                        "runtimeHint": "uvx", "transport": {"type": "stdio"},
                                                        "environmentVariables": [
                                                            {"name": "BLENDER_HOST", "isRequired": True},
                                                            {"name": "API_TOKEN", "isSecret": True, "isRequired": True}]}]},
                               "_meta": {"io.modelcontextprotocol.registry/official": {"status": "active", "isLatest": latest}}}
    data = {"servers": [entry("1.0.0", False), entry("1.2.0", True)]}
    monkeypatch.setattr(httpx, "get", lambda *a, **k: SimpleNamespace(json=lambda: data, raise_for_status=lambda: None))
    out = builder.search("blender")
    assert out["success"] and len(out["servers"]) == 1
    s = out["servers"][0]
    assert s["version"] == "1.2.0" and s["source"].endswith("blender-mcp")
    assert s["add_with"]["command"] == "uvx" and s["add_with"]["args"] == ["blender-mcp==1.2.0"]
    assert s["add_with"]["env"] == {"BLENDER_HOST": ""}               # a secret never goes in the plain settings
    assert [x["name"] for x in s["secrets"]] == ["API_TOKEN"]
    assert builder.searched_recently()
