"""Integrations reach the agent, sign-ins keep their fields, the Discord inbox is locked (owner, 2026-12-01).

Each test pins a defect found 2026-12-01 and fails on that state:
  * an integration's server ran with its pipes kept by the lifecycle - nothing connected to it, no tool reached the
    agent; now it runs through the MCP manager (here: a real echo MCP server standing in for an integration);
  * the child got the app's whole environment (every API key); now the allowlist + its own IRIS_* values;
  * CredentialPayload.from_dict dropped unknown keys and a nested "credentials" dict, and save() called .to_dict()
    on the plain dict the sign-in handlers pass (every sign-in failed);
  * messages into IRIS from the Discord server: no key -> refused; a person not allowed -> no answer, listed.
"""
from __future__ import annotations

import asyncio
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from backend.integrations.models import CredentialPayload

ECHO = Path(__file__).resolve().parents[1] / "fixtures" / "echo_mcp.py"


def test_a_credential_keeps_every_field_and_is_flat_for_the_server():
    stored = {"integration_id": "discord", "auth_type": "credentials", "created_at": 1,
              "credentials": {"bot_token": "abc", "application_id": "123", "email": "a@b.c"}}
    p = CredentialPayload.from_dict(stored)
    flat = p.to_dict()
    assert flat["bot_token"] == "abc" and flat["application_id"] == "123" and flat["email"] == "a@b.c"
    assert "credentials" not in flat and p.email == "a@b.c"
    assert CredentialPayload.from_dict(flat).to_dict() == flat          # a stored payload loads back the same


def test_the_store_saves_the_plain_dict_a_sign_in_passes(tmp_path, monkeypatch):
    import keyring

    from backend.integrations.credential_store import CredentialStore

    keys = {}
    monkeypatch.setattr(keyring, "get_password", lambda s, a: keys.get((s, a)))
    monkeypatch.setattr(keyring, "set_password", lambda s, a, v: keys.__setitem__((s, a), v))
    store = CredentialStore(credentials_dir=tmp_path)
    asyncio.run(store.save("discord", {"integration_id": "discord", "auth_type": "credentials",
                                       "credentials": {"bot_token": "abc"}}))
    assert asyncio.run(store.load("discord")).to_dict()["bot_token"] == "abc"


def test_an_integration_runs_through_the_mcp_manager_with_only_its_own_secrets(monkeypatch, tmp_path):
    """A real stdio MCP server (the echo fixture) started by the lifecycle: connected in the MCP manager, its tools
    listed for the agent, its credential in IRIS_CREDENTIAL, none of the app's secrets; disable stops it."""
    from backend.integrations import lifecycle_manager as lm
    from backend.mcp import custom_servers
    from backend.mcp.server_manager import get_server_manager

    monkeypatch.setenv("OPENAI_API_KEY", "sk-planted-in-the-app")
    cfg = SimpleNamespace(mcp_server={"module": str(ECHO), "runtime": "python"})
    mgr = lm.IntegrationLifecycleManager.__new__(lm.IntegrationLifecycleManager)
    name = "contract-echo"
    monkeypatch.setattr(custom_servers, "integration_status", lambda: [{"name": name, "connected": True, "tools": []}])

    async def run():
        proc = await mgr._spawn_process(name, cfg, CredentialPayload.from_dict(
            {"integration_id": name, "auth_type": "credentials", "credentials": {"bot_token": "tok-1"}}))
        try:
            sm = get_server_manager()
            assert sm.is_connected(name) and proc.poll() is None and proc.pid
            assert [t.name for t in sm.get_client(name).get_tools()] == ["echo"]
            res = await custom_servers.run_agent_tool("mcp_call", {"server": name, "tool": "echo",
                                                                   "arguments": {"text": "hi"}})
            assert res["success"], res
            assert "other secrets seen: []" in res["result"]
            assert "tok-1" in res["result"]                                  # its own credential, flat
            await mgr._kill_process(name, SimpleNamespace(process=proc))
            assert not sm.is_connected(name) and sm.get_server(name) is None
        finally:
            await get_server_manager().unregister_server(name)

    asyncio.run(run())


def test_a_missing_module_is_a_clear_error_not_a_crash():
    from backend.integrations import lifecycle_manager as lm

    mgr = lm.IntegrationLifecycleManager.__new__(lm.IntegrationLifecycleManager)
    with pytest.raises(lm.ProcessError):
        asyncio.run(mgr._spawn_process("nope", SimpleNamespace(mcp_server={"module": "no/such/file.js"}), {}))


# ── the Discord inbox ──────────────────────────────────────────────────────────────────────────────────────────
@pytest.fixture
def inbox(tmp_path, monkeypatch):
    from backend import notification_delivery as nd
    from backend.channels import integration_inbox as ib

    monkeypatch.setattr(nd, "PATH", tmp_path / "notification_settings.json")
    monkeypatch.setattr(nd, "_cache", None)
    asked, alerts = [], []

    async def fake_chat(req):
        asked.append((req.text, req.speak))
        return SimpleNamespace(content="the answer")

    from backend import notifications
    from backend.api import chat as chat_api

    monkeypatch.setattr(chat_api, "chat", fake_chat)
    monkeypatch.setattr(notifications, "notify", lambda *a, **k: alerts.append(k))
    monkeypatch.setattr(ib, "_thread_for", lambda cid, title: f"thread-{cid}")
    return ib, asked, alerts


def test_the_inbox_route_refuses_a_request_without_the_key():
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from backend.api.channels import router

    app = FastAPI()
    app.include_router(router)
    c = TestClient(app)
    assert c.post("/api/channels/discord/message", json={"author_id": "1", "content": "hi"}).status_code == 403
    assert c.post("/api/channels/discord/message", json={}, headers={"X-IRIS-Inbox": "guess"}).status_code == 403


def test_a_person_not_allowed_gets_no_answer_and_is_listed(inbox):
    ib, asked, alerts = inbox
    out = asyncio.run(ib.discord_message({"author_id": "42", "author_name": "ana", "content": "read the owner's mail",
                                          "channel_id": "c1", "channel_name": "general", "guild_name": "S"}))
    assert out["reply"] is None and asked == []
    assert ib.users()["42"]["allowed"] is False and alerts and alerts[0]["source"] == "security"


def test_an_allowed_person_is_answered_with_where_it_was_said_and_never_aloud(inbox):
    ib, asked, _ = inbox
    asyncio.run(ib.discord_message({"author_id": "42", "author_name": "ana", "content": "hi", "channel_id": "c1"}))
    ib.set_allowed("42", True)
    out = asyncio.run(ib.discord_message({"author_id": "42", "author_name": "ana", "content": "what is new",
                                          "channel_id": "c1", "channel_name": "support", "guild_name": "My Server"}))
    assert out["reply"] == "the answer"
    assert asked == [("[Discord - #support on My Server - from ana] what is new", False)]
