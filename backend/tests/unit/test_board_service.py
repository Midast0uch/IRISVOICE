"""Unit tests for the workspace-hub board service (T2.1; REQ-2 AC4, REQ-5, REQ-10,
REQ-17 AC6-AC7, REQ-21 AC2/AC6; design.md Key Decision 6, CT-12/CT-19/CT-20 parts).

Each test drives the real BoardService on a temp folder and its real lane.
"""
import json

import pytest

from backend.workspace.board_service import BoardError, BoardService


@pytest.fixture
def svc(tmp_path):
    events = []
    s = BoardService(base_dir=tmp_path, emit=lambda e, p: events.append((e, p)))
    s.events = events
    return s


def test_edit_appends_a_version_and_dedupes_by_id(svc):
    a = svc.upsert("p1", kind="code", title="cart.ts", object_id="art:1", body="v1", by="agent")
    b = svc.upsert("p1", kind="code", title="cart.ts", object_id="art:1", body="v2", by="agent")
    same = svc.upsert("p1", kind="code", title="cart.ts", object_id="art:1", body="v2", by="agent")
    assert a["created"] and not b["created"]
    assert (a["version"], b["version"], same["version"]) == (1, 2, 2)  # identical body: no new version
    board = svc.read("p1")
    assert len(board["objects"]) == 1
    assert board["heads"]["art:1"]["body"] == "v2"
    assert [v["n"] for v in svc.versions("p1", "art:1")] == [1, 2]


def test_edit_on_an_old_version_branches_never_overwrites(svc):
    svc.upsert("p1", kind="code", title="f", object_id="o", body="base")
    svc.upsert("p1", kind="code", title="f", object_id="o", body="agent edit", by="agent", base_version=1)
    r = svc.upsert("p1", kind="code", title="f", object_id="o", body="user edit", base_version=1)
    assert r["branched"] is True
    bodies = [v["body"] for v in svc.versions("p1", "o")]
    assert bodies == ["base", "agent edit", "user edit"]   # both edits kept
    assert svc.versions("p1", "o")[-1]["branch_of"] == 2


def test_large_body_goes_to_a_blob(svc, tmp_path):
    big = "x" * 200_001
    r = svc.upsert("p1", kind="document", title="big", body=big)
    head = svc.read("p1")["heads"][r["object"]["id"]]
    assert "body" not in head and head["blob"]["bytes"] == 200_001
    assert (tmp_path / "p1" / head["blob"]["path"]).read_text(encoding="utf-8") == big


def test_blob_budget_refuses_loudly(tmp_path):
    s = BoardService(base_dir=tmp_path, blob_budget_bytes=10)
    s.put_blob("p1", b"12345", "application/octet-stream")
    with pytest.raises(BoardError, match="budget"):
        s.put_blob("p1", b"abcdefgh", "application/octet-stream")


def test_soft_remove_keeps_history_and_undo_restores(svc):
    r = svc.upsert("p1", kind="note", title="n", body="hello")
    oid = r["object"]["id"]
    svc.add_comment("p1", oid, "keep this")
    svc.remove("p1", [oid])
    assert svc.read("p1")["objects"] == []
    assert [o["id"] for o in svc.removed("p1")] == [oid]
    assert svc.versions("p1", oid)[0]["body"] == "hello"
    svc.undo("p1")
    assert [o["id"] for o in svc.read("p1")["objects"]] == [oid]
    assert len(svc.read("p1")["comments"]) == 1


def test_one_agent_turn_is_one_undo_entry(svc):
    ids = [svc.upsert("p1", kind="note", title=f"n{i}", body=str(i))["object"]["id"] for i in range(12)]
    for i, oid in enumerate(ids):
        svc.set_layout("p1", {oid: {"x": 100.0 + i}}, by="agent", group="turn-7")
    r = svc.undo("p1")
    assert r["entries"] == 12
    assert all(o["layout"]["x"] == 0.0 for o in svc.read("p1")["objects"])
    svc.redo("p1")
    xs = sorted(o["layout"]["x"] for o in svc.read("p1")["objects"])
    assert xs == [100.0 + i for i in range(12)]


def test_redo_replays_a_group_in_order(svc):
    oid = svc.upsert("p1", kind="note", title="n", body="a")["object"]["id"]
    svc.set_layout("p1", {oid: {"x": 1.0}}, by="agent", group="g")
    svc.set_layout("p1", {oid: {"x": 2.0}}, by="agent", group="g")
    svc.undo("p1")
    assert svc.read("p1")["objects"][0]["layout"]["x"] == 0.0
    svc.redo("p1")
    assert svc.read("p1")["objects"][0]["layout"]["x"] == 2.0


def test_agent_cannot_move_a_held_plate(svc):
    oid = svc.upsert("p1", kind="note", title="n", body="a")["object"]["id"]
    svc.hold("p1", oid)
    with pytest.raises(BoardError, match="held"):
        svc.set_layout("p1", {oid: {"x": 5.0}}, by="agent")
    svc.set_layout("p1", {oid: {"x": 5.0}}, by="user")   # the holder itself may move it
    svc.release("p1", oid)
    svc.set_layout("p1", {oid: {"x": 9.0}}, by="agent")
    assert svc.read("p1")["objects"][0]["layout"]["x"] == 9.0


def test_view_state_survives_a_reload_and_is_not_undone(svc, tmp_path):
    oid = svc.upsert("p1", kind="video", title="clip", body="ref")["object"]["id"]
    svc.set_view_state("p1", oid, {"playhead": 14.3})
    svc.set_layout("p1", {oid: {"parked": True}})
    assert svc.flush("p1")
    fresh = BoardService(base_dir=tmp_path)
    obj = fresh.read("p1")["objects"][0]
    assert obj["view_state"]["playhead"] == 14.3 and obj["layout"]["parked"] is True
    fresh.undo("p1")   # undoes the park, not the playhead
    obj = fresh.read("p1")["objects"][0]
    assert obj["view_state"]["playhead"] == 14.3 and obj["layout"]["parked"] is False


def test_save_state_is_saved_only_after_the_lane_wrote(svc, tmp_path):
    svc.upsert("p1", kind="note", title="n", body="a")
    assert svc.save_state("p1")["state"] in ("saving", "saved")
    assert svc.flush("p1")
    st = svc.save_state("p1")
    assert st["state"] == "saved" and st["saved_rev"] == st["rev"]
    on_disk = json.loads((tmp_path / "p1" / "board.json").read_text(encoding="utf-8"))
    assert on_disk["rev"] == st["rev"]
    assert ("board:saved", {"project_id": "p1", "rev": st["rev"]}) in svc.events


def test_history_survives_a_reload(svc, tmp_path):
    oid = svc.upsert("p1", kind="note", title="n", body="a")["object"]["id"]
    svc.set_layout("p1", {oid: {"x": 40.0}})
    assert svc.flush("p1")
    fresh = BoardService(base_dir=tmp_path)
    assert fresh.read("p1")["can_undo"]
    fresh.undo("p1")
    assert fresh.read("p1")["objects"][0]["layout"]["x"] == 0.0


def test_corrupt_board_is_kept_and_reported(tmp_path):
    d = tmp_path / "p1"
    d.mkdir()
    (d / "board.json").write_text("{not json", encoding="utf-8")
    s = BoardService(base_dir=tmp_path)
    st = s.save_state("p1")
    assert st["load_error"] and "corrupt" in st["load_error"]
    assert any(p.name.startswith("board.json.corrupt-") for p in d.iterdir())
    assert s.read("p1")["objects"] == []


def test_newer_schema_opens_read_only(tmp_path):
    d = tmp_path / "p1"
    d.mkdir()
    (d / "board.json").write_text(json.dumps({"schema": 99, "objects": {}}), encoding="utf-8")
    s = BoardService(base_dir=tmp_path)
    assert s.save_state("p1")["read_only"] is True
    with pytest.raises(BoardError):
        s.upsert("p1", kind="note", title="n", body="a")


def test_comment_waits_until_delivered_and_agent_reply_answers(svc):
    oid = svc.upsert("p1", kind="code", title="f", body="x")["object"]["id"]
    t = svc.add_comment("p1", oid, "fix line 18", anchor={"type": "line", "value": 18})
    assert [c["id"] for c in svc.pending_comments("p1")] == [t["id"]]
    svc.mark_delivered("p1", [t["id"]])
    assert svc.pending_comments("p1") == []
    r = svc.reply("p1", t["id"], "fixed", by="agent", turn_id="turn-1")
    assert r["state"] == "answered" and r["messages"][-1]["turn_id"] == "turn-1"
    assert any(e == "board:comment_answered" for e, _ in svc.events)


def test_snapshot_restore_is_one_undoable_operation(svc):
    a = svc.upsert("p1", kind="note", title="a", body="a")["object"]["id"]
    snap = svc.snapshot_save("p1", "before")
    svc.set_layout("p1", {a: {"x": 50.0}})
    b = svc.upsert("p1", kind="note", title="b", body="b")["object"]["id"]
    svc.snapshot_restore("p1", snap["id"])
    board = svc.read("p1")
    assert [o["id"] for o in board["objects"]] == [a] and board["objects"][0]["layout"]["x"] == 0.0
    svc.undo("p1")
    board = svc.read("p1")
    assert {o["id"] for o in board["objects"]} == {a, b}


@pytest.mark.parametrize("bad", ["../x", "", "a/b", "x" * 65, None])
def test_project_id_cannot_escape_the_store(svc, bad):
    with pytest.raises(BoardError):
        svc.read(bad)
