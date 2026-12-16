"""One conversation on every surface (workspace hub REQ-20 AC1, AC2, AC7; REQ-6).

Found 2026-12-16: the chat never said which project a message was about, a new strand forgot its
thread's project, a restart forgot all of them, and a board comment's "send now" was stored and read
by nothing. Pins the seam from the comment box to the strand, the agent and back to the plate.
"""
import importlib

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

import backend.workspace.board_service as bs
from backend.workspace import projects as pj


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("IRIS_CONVERSATIONS_DB", str(tmp_path / "conversations.db"))
    import backend.conversation_store as cs

    importlib.reload(cs)
    for name in ("alpha", "beta"):
        (tmp_path / name).mkdir()
    cfg = {"active_project": "alpha", "projects": [
        {"id": n, "name": n.title(), "path": str(tmp_path / n)} for n in ("alpha", "beta")]}

    def service():      # a new one is an app restart
        return pj.ProjectService(lambda: cfg, cfg.update, cs.board_project_of, cs.bind_board_project)

    monkeypatch.setattr(pj, "_service", service())
    monkeypatch.setattr(bs, "_service", bs.BoardService(base_dir=tmp_path / "boards", emit=lambda e, p: None))
    from backend.api.board import router

    app = FastAPI()
    app.include_router(router)
    return cs, service, bs._service, TestClient(app)


def test_a_thread_keeps_its_project_and_its_strands_inherit_it(env):
    cs, service, _svc, _client = env
    svc = service()
    root = cs.create_conversation(title="Tea shop")["id"]
    assert svc.resolve_for_turn(root)["id"] == "alpha"                        # nobody chose: the default ...
    assert cs.board_project_of(root) is None                                  # ... is not a choice
    assert svc.resolve_for_turn(root, viewed="beta")["id"] == "beta"          # the board on screen binds it
    assert svc.resolve_for_turn(root, viewed="alpha")["id"] == "beta"         # looking elsewhere does not move it
    helper = cs.create_strand(root, "helper", ["swarm"], reports_to=root)["id"]
    again = service()
    assert again.resolve_for_turn(root)["id"] == "beta", "a restart forgot the thread's project"
    assert again.resolve_for_turn(helper, viewed="alpha")["id"] == "beta", "a strand works in its thread's project"
    side = cs.create_strand(root, "side")["id"]
    assert again.resolve_for_turn(side, "alpha")["id"] == "alpha"             # said so: this strand only
    assert again.resolve_for_turn(root)["id"] == "beta"


def _plate(svc, pid="beta"):
    return svc.upsert(pid, kind="image", title="Night desk", body="{}", by="user")["object"]["id"]


def test_a_comment_sent_now_goes_to_the_projects_strand_with_its_plate(env):
    cs, _service, svc, client = env
    oid = _plate(svc)
    chat = cs.create_conversation(title="Poster work")["id"]
    cs.bind_board_project(chat, "beta")
    helper = cs.create_strand(chat, "helper", reports_to=chat)["id"]
    cs.add_message(helper, role="user", text="newer, but a helper's")
    t = client.post("/api/board/beta/comments", json={"object_id": oid, "text": "make this darker", "send_now": True,
                                                      "anchor": {"type": "part", "value": "Title"}}).json()
    assert t["conversation_id"] == chat
    assert "Night desk" in t["turn_text"] and f"{oid}, version 1" in t["turn_text"] and "part Title" in t["turn_text"]
    assert t["turn_text"].endswith("make this darker")
    waiting = client.post("/api/board/beta/comments", json={"object_id": oid, "text": "later"}).json()
    assert waiting["conversation_id"] is None
    # No chat for the project yet: a thread named after it.
    made = client.post("/api/board/alpha/comments", json={"object_id": _plate(svc, "alpha"), "text": "x",
                                                          "send_now": True}).json()["conversation_id"]
    assert cs.get_strand(made)["title"] == "Alpha" and cs.board_project_of(made) == "alpha"


def test_the_turn_takes_the_comment_and_its_answer_lands_on_the_plate_once(env):
    cs, _service, svc, client = env
    from backend.agent.kernel.context import _open_comment_refs
    from backend.iris_gateway import _answer_board_comment, _take_board_comment

    oid = _plate(svc)
    post = lambda **k: client.post("/api/board/beta/comments", json={"object_id": oid, **k}).json()
    t = post(text="make this darker", send_now=True)
    chat, other = t["conversation_id"], cs.create_conversation(title="other")["id"]
    assert "make this darker" in _open_comment_refs("beta", chat)
    assert _open_comment_refs("beta", other) == "", "two strands would answer one comment"
    svc.upsert("beta", object_id=oid, kind="image", title="Night desk", body="{1}", by="user")

    took = _take_board_comment("beta", t["id"], chat)
    assert "now v2" in took["block"] and _open_comment_refs("beta", chat) == ""
    _answer_board_comment(took, "ok", "The poster is darker now.", "turn-1")
    done = svc.comment("beta", t["id"])
    assert done["state"] == "answered" and [m["by"] for m in done["messages"]] == ["user", "agent"]
    _answer_board_comment(took, "ok", "again", "turn-1")
    assert len(svc.comment("beta", t["id"])["messages"]) == 2

    # A stopped turn gives it back; nothing the user wrote is lost (AC7).
    lost = _take_board_comment("beta", post(text="and bigger", send_now=True)["id"], chat)
    _answer_board_comment(lost, "cancelled", "", "turn-2")
    assert "and bigger" in _open_comment_refs("beta", chat)
    assert _take_board_comment("beta", "no-such", chat) is None and _take_board_comment("beta", None, chat) is None
