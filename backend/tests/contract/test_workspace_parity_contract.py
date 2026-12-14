"""Agent independence (owner 2026-12-14): every meaningful Workspace capability is reachable
through both the interface and the agent's tools, with the same rules. Each case pins one gap
found by the parity map (pin_1334834479f8) and fails on the code before the fix.

  - The user's whole-body saves (POST /objects) pass the same validators as the agent's tools.
  - The agent can restore a plate version (the user's version list could; no tool could).
  - The agent never writes a new version onto a plate the user is holding.
  - The agent's comments carry an anchor and refuse a plate that moved on (as the UI's do).
  - The critic counts a missing vision model instead of failing silently.
"""
import json

import pytest

from backend.workspace import board_service as bs
from backend.workspace import board_tools as bt


@pytest.fixture
def svc(tmp_path, monkeypatch):
    s = bs.BoardService(base_dir=tmp_path)
    monkeypatch.setattr(bs, "_service", s)
    return s


def _ctx(turn="t1"):
    return bt.BoardToolContext(project_id="shop", turn_id=turn)


@pytest.fixture
def client(svc):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from backend.api.board import router

    app = FastAPI()
    app.include_router(router)
    return TestClient(app)


def _save(client, kind, body, oid=None):
    payload = {"kind": kind, "title": "T", "body": body, **({"object_id": oid} if oid else {})}
    return client.post("/api/board/shop/objects", json=payload)


def test_user_saves_pass_the_same_validators_as_the_agent(svc, client):
    good = {"image": 1, "w": 200, "h": 120, "layers": [
        {"id": "l1", "type": "shape", "shape": "rect", "x": .5, "y": .5, "w": 1, "h": 1, "fill": "#2561df"}]}
    assert "error" not in _save(client, "image", json.dumps(good)).json()
    bad = dict(good, layers=[{"id": "l1", "type": "shape", "shape": "star"}])
    assert "break the design" in _save(client, "image", json.dumps(bad)).text
    assert "viewBox" in _save(client, "image", "<svg><g data-layer='a'/></svg>").text
    assert "break the scene" in _save(client, "model3d", json.dumps({"objects": [{"id": "o1", "shape": "nope"}]})).text
    assert "not valid JSON" in _save(client, "video", "{not json").text


def test_the_agent_can_restore_a_plate_version_as_one_undo(svc):
    add = bt.run("board_add", {"kind": "note", "title": "Plan", "body": "v1"}, _ctx("t0"))
    bt.run("board_update", {"object_id": add["address"], "edits": [{"old": "v1", "new": "v2"}]}, _ctx("t0"))
    out = bt.run("board_snapshot", {"action": "restore_version", "object_id": add["address"], "version": 1},
                 _ctx("t1"))
    assert out["ok"] and out["version"] == 1
    oid = bt._oid(add["address"], _ctx())
    assert svc.read("shop")["heads"][oid]["body"] == "v1"
    svc.undo("shop")
    assert svc.read("shop")["heads"][oid]["body"] == "v2", "one undo reverses the restore"
    assert bt.run("board_snapshot", {"action": "restore_version", "object_id": add["address"]}, _ctx())["ok"] is False


def test_the_agent_waits_while_the_user_holds_a_plate(svc):
    add = bt.run("board_add", {"kind": "note", "title": "Plan", "body": "v1"}, _ctx())
    oid = bt._oid(add["address"], _ctx())
    svc.hold("shop", oid)
    held = bt.run("board_update", {"object_id": add["address"], "edits": [{"old": "v1", "new": "v2"}]}, _ctx())
    assert held["ok"] is False and "held by the user" in str(held)
    restore = bt.run("board_snapshot", {"action": "restore_version", "object_id": add["address"], "version": 1},
                     _ctx())
    assert restore["ok"] is False and "held" in str(restore)
    svc.upsert("shop", object_id=oid, kind="note", title="Plan", body="mine", by="user")
    assert svc.read("shop")["heads"][oid]["body"] == "mine", "the user's own edit is never blocked"


def test_agent_comments_carry_an_anchor_and_refuse_a_moved_plate(svc):
    add = bt.run("board_add", {"kind": "code", "title": "app.js", "body": "a\nb\nc"}, _ctx())
    ok = bt.run("board_comment", {"object_id": add["address"], "text": "Line 2 is unused",
                                  "anchor": {"type": "line", "value": 2}, "version": 1}, _ctx())
    assert ok["ok"]
    thread = svc.read("shop")["comments"][0]
    assert thread["anchor"] == {"type": "line", "value": 2}
    bt.run("board_update", {"object_id": add["address"], "edits": [{"old": "b", "new": "B"}]}, _ctx())
    stale = bt.run("board_comment", {"object_id": add["address"], "text": "Line 2", "version": 1}, _ctx())
    assert stale["ok"] is False


def test_the_critic_counts_a_missing_vision_model(monkeypatch, tmp_path):
    from backend.agent.inference import router
    from backend.workspace.media import review

    def no_vision():
        raise RuntimeError("no vision model is free")

    monkeypatch.setattr(router, "resolve_vision_client", no_vision)
    before = review.VISION_UNAVAILABLE
    assert review.vision_critique(str(tmp_path / "sheet.png")) is None
    assert review.VISION_UNAVAILABLE == before + 1
