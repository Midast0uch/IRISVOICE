"""CT-2, CT-4 and a B-1 core for the workspace-hub board feed (T3.2/T3.3).

Real EventBus, real BoardService on a temp folder, the real "board-feed" lane.
  CT-2: every artifact kind/format maps to one board kind; an unknown one still
        lands (as a document), never dropped; a new version of the same artifact
        is a version, not a duplicate.
  CT-4: a turn's emit never waits on a board write (the handler only queues).
  B-1 core: plan -> BACKLOG -> IN PROGRESS -> LEARNED, diffs linked to their
        step; a failed step goes to REVIEW with its reason - never a success the
        ledger does not hold.
"""
import time

import pytest

from backend.agent.event_bus import EventBus, IRISStreamEvent as E
from backend.workspace.board_feed import BoardFeed
from backend.workspace.board_service import BoardService


class _Projects:
    def project_of_conversation(self, conv):
        return {"c-shop": "shop"}.get(conv)


@pytest.fixture
def rig(tmp_path):
    bus = EventBus()
    board = BoardService(base_dir=tmp_path)
    feed = BoardFeed(board=board, projects=_Projects())
    feed.install(bus)
    return bus, board, feed


def _objs(board, project):
    return {o["id"]: o for o in board.read(project)["objects"]}


@pytest.mark.parametrize("fmt,kind,expect", [
    ("markdown", "document", "document"), ("html", "page", "page"), ("json", "data", "data"),
    ("csv", "data", "data"), ("code", "code", "code"), ("mermaid", "diagram", "diagram"),
    ("svg", "image", "image"), ("weird-new-format", "", "document"),
])
def test_ct2_every_artifact_maps_to_one_kind_and_is_never_dropped(rig, fmt, kind, expect):
    bus, board, feed = rig
    bus.emit(E.DOCUMENT_RENDER, data={"title": "T", "kind": kind, "format": fmt, "content": "body",
                                      "document_id": "d1", "partial": False}, conversation_id="c-shop", turn_id="t1")
    assert feed.flush()
    objs = _objs(board, "shop")
    assert objs["art:d1"]["kind"] == expect
    assert objs["art:d1"]["source"]["by"] == "agent"


def test_ct2_a_new_version_of_an_artifact_is_a_version_not_a_duplicate(rig):
    bus, board, feed = rig
    for body in ("v1", "v2"):
        bus.emit(E.DOCUMENT_RENDER, data={"title": "Plan", "format": "markdown", "content": body,
                                          "document_id": "d9", "partial": False}, conversation_id="c-shop")
    bus.emit(E.DOCUMENT_RENDER, data={"title": "Plan", "format": "markdown", "content": "partial",
                                      "document_id": "d9", "partial": True}, conversation_id="c-shop")
    assert feed.flush()
    assert [o for o in board.read("shop")["objects"] if o["id"] == "art:d9"][0]["head_version"] == 2
    assert [v["body"] for v in board.versions("shop", "art:d9")] == ["v1", "v2"]   # partial never a version


def test_ct2_unknown_conversation_files_to_personal(rig):
    bus, board, feed = rig
    bus.emit(E.DOCUMENT_RENDER, data={"title": "x", "format": "markdown", "content": "b", "document_id": "dx"},
             conversation_id="unknown")
    assert feed.flush()
    assert "art:dx" in _objs(board, "personal")


def test_ct4_the_emit_never_waits_on_a_board_write(rig, monkeypatch):
    bus, board, feed = rig
    real = board.upsert

    def slow_upsert(*a, **k):
        time.sleep(0.8)                                  # a slow disk / a big board
        return real(*a, **k)

    monkeypatch.setattr(board, "upsert", slow_upsert)
    t0 = time.perf_counter()
    bus.emit(E.DOCUMENT_RENDER, data={"title": "x", "format": "markdown", "content": "b", "document_id": "slow"},
             conversation_id="c-shop", turn_id="t1")
    bus.emit(E.TASK_START, data={"card_id": "k", "plan_title": "P", "project_id": "shop",
                                 "steps": [{"stepNumber": 1, "description": "a"}]}, turn_id="t1")
    elapsed = time.perf_counter() - t0
    assert elapsed < 0.15, f"the answer path waited {elapsed:.2f}s on a board write"
    assert feed.flush(10)
    assert "art:slow" in _objs(board, "shop")


def test_b1_plan_moves_through_the_states_and_never_shows_a_phantom_success(rig):
    bus, board, feed = rig
    steps = [{"stepNumber": 1, "description": "write cart.ts"}, {"stepNumber": 2, "description": "run tests"}]
    bus.emit(E.TASK_START, data={"card_id": "card1", "plan_title": "Tax line", "project_id": "shop",
                                 "steps": steps}, turn_id="t7")
    assert feed.flush()
    objs = _objs(board, "shop")
    assert {objs["task:card1:1"]["status"], objs["task:card1:2"]["status"]} == {"backlog"}
    assert objs["task:card1:1"]["source"]["plan_title"] == "Tax line"

    bus.emit(E.TOOL_CALL, data={"card_id": "card1", "step_number": 1}, turn_id="t7")
    assert feed.flush()
    assert _objs(board, "shop")["task:card1:1"]["status"] == "in_progress"

    diff = {"path": "cart.ts", "old": "return total", "new": "return { total, tax }"}
    bus.emit(E.TOOL_RESULT, data={"card_id": "card1", "step_number": 1, "diff": diff}, turn_id="t7")
    bus.emit(E.TOOL_CALL, data={"card_id": "card1", "step_number": 2}, turn_id="t7")
    bus.emit(E.TOOL_ERROR, data={"card_id": "card1", "step_number": 2, "error": "2 tests failed"}, turn_id="t7")
    bus.emit(E.TOOL_CALL, data={"card_id": "card1", "step_number": 1}, turn_id="t7")   # late call: no un-learn
    assert feed.flush()
    objs = _objs(board, "shop")
    assert objs["task:card1:1"]["status"] == "learned"
    assert objs["task:card1:2"]["status"] == "review"                          # not a success
    assert board.versions("shop", "task:card1:2")[-1]["meta"]["reason"] == "2 tests failed"
    assert objs["diff:card1:1"]["kind"] == "diff"
    assert {"to": "diff:card1:1", "kind": "produced"} in objs["task:card1:1"]["links"]

    # one turn = one undo group: undo removes the turn's board work at once
    undone = board.undo("shop")
    assert undone["entries"] > 1


def test_b1_a_revised_plan_supersedes_steps_it_dropped(rig):
    bus, board, feed = rig
    bus.emit(E.TASK_START, data={"card_id": "c2", "project_id": "shop", "steps": [
        {"stepNumber": 1, "description": "a"}, {"stepNumber": 2, "description": "b"}]}, turn_id="t1")
    bus.emit(E.TASK_START, data={"card_id": "c2", "project_id": "shop", "origin": "sub_loop_split", "steps": [
        {"stepNumber": 1, "description": "a"}, {"stepNumber": 3, "description": "c"}]}, turn_id="t1")
    assert feed.flush()
    objs = _objs(board, "shop")
    assert objs["task:c2:2"]["status"] == "superseded"                         # kept, not deleted
    assert objs["task:c2:3"]["status"] == "backlog"
