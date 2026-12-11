"""REQ-26: the derived composition projection and its user/change ripple map."""
import json

import pytest

from backend.workspace import board_service as bs
from backend.workspace import composition

PROJECT = "shop"
OTHER = "other"


@pytest.fixture
def svc(tmp_path, monkeypatch):
    service = bs.BoardService(base_dir=tmp_path)
    monkeypatch.setattr(bs, "_service", service)
    return service


def _program(out=2.0):
    return json.dumps({
        "reel": 1, "fps": 30, "size": [1920, 1080],
        "items": [{"id": "s1", "clip": "media:a", "in": 0, "out": out},
                  {"id": "s2", "clip": "media:b", "in": 0, "out": out,
                   "transition": {"kind": "dissolve", "dur": 0.25}}],
        "layers": [{"id": "l1", "type": "text", "on": "s1", "text": "one"}],
        "overlays": [], "audio": [], "subtitles": [],
        "music": {"src": "media:m", "in": 0.25},
        "beats": [0.25, 0.75, 1.25, 1.75, 2.0, 2.25],
    })


def _video(svc, oid="obj:cut", project=PROJECT, body=None):
    return svc.upsert(project, object_id=oid, kind="video", title=oid,
                      body=body or _program(), by="agent")


def _export(svc, cut_id="obj:cut", from_version=1, project=PROJECT):
    return svc.upsert(project, object_id=f"{cut_id}-export", kind="video", title="export",
                      blob={"sha256": "a" * 64, "bytes": 100, "mime": "video/mp4"},
                      meta={"from_version": from_version,
                            "lineage": {"program": f"{cut_id}@v{from_version}"}}, by="agent")


def test_snapshot_resolves_root_timeline_media_and_revision(svc):
    _video(svc)
    state = composition.snapshot(PROJECT, root_id="obj:cut")
    assert state["project_id"] == PROJECT and state["rev"] == 1
    assert state["roots"] == [{"id": "obj:cut", "kind": "video", "head_version": 1}]
    assert state["composition"]["cuts"] == [1.75]
    assert state["composition"]["total_s"] == 3.75
    assert set(state["media"]) == {"media:a", "media:b", "media:m"}
    assert state["truncated"] is False


def test_open_comment_survives_delivery_with_object_version_and_anchor(svc):
    _video(svc)
    thread = svc.add_comment(PROJECT, "obj:cut", "hold this title",
                             anchor={"type": "timecode", "value": 1.5})
    svc.mark_delivered(PROJECT, [thread["id"]])
    state = composition.snapshot(PROJECT, root_id="obj:cut")
    comment = state["user_intent"]["open_comments"][0]
    assert comment["text"] == "hold this title" and comment["delivered"] is True
    assert comment["object_id"] == "obj:cut" and comment["version"] == 1
    assert comment["anchor"] == {"type": "timecode", "value": 1.5}


def test_layout_only_change_does_not_make_export_stale(svc):
    _video(svc)
    _export(svc)
    svc.set_layout(PROJECT, {"obj:cut": {"x": 100, "w": 640}}, by="user")
    state = composition.snapshot(PROJECT, root_id="obj:cut")
    assert state["exports"][0]["stale"] is False
    assert state["composition"]["version"] == 1


def test_program_edit_makes_an_old_head_export_stale(svc):
    _video(svc)
    _export(svc)
    svc.upsert(PROJECT, object_id="obj:cut", kind="video", title="obj:cut",
               body=_program(out=3.0), base_version=1, by="user")
    state = composition.snapshot(PROJECT, root_id="obj:cut")
    export = state["exports"][0]
    assert state["composition"]["version"] == 2
    assert export["from_version"] == 1 and export["current_version"] == 2
    assert export["stale"] is True


def test_an_old_base_version_becomes_a_visible_branch(svc):
    _video(svc)
    svc.upsert(PROJECT, object_id="obj:cut", kind="video", title="obj:cut",
               body=_program(out=3.0), base_version=1, by="agent")
    result = svc.upsert(PROJECT, object_id="obj:cut", kind="video", title="obj:cut",
                        body=_program(out=4.0), base_version=1, by="user")
    assert result["branched"] is True
    root = composition.snapshot(PROJECT, root_id="obj:cut")["roots"][0]
    assert root["head_version"] == 3 and root["branch_of"] == 2


def test_remove_and_restore_changes_source_availability_not_old_media(svc):
    _video(svc)
    svc.upsert(PROJECT, object_id="obj:source", kind="page", title="source", body="<html/>", by="user")
    svc.link(PROJECT, "obj:cut", "obj:source", kind="depends", by="agent")
    svc.remove(PROJECT, ["obj:source"], by="user")
    state = composition.snapshot(PROJECT, root_id="obj:cut")
    assert state["sources"] == [{"id": "obj:source", "available": False}]
    assert set(state["media"]) == {"media:a", "media:b", "media:m"}
    svc.restore_removed(PROJECT, "obj:source", by="user")
    assert composition.snapshot(PROJECT, root_id="obj:cut")["sources"][0]["available"] is True


def test_blueprint_deliver_target_wins_over_other_candidates(svc, monkeypatch):
    _video(svc, "obj:old")
    _video(svc, "obj:new")
    svc.upsert(PROJECT, object_id="obj:bp", kind="note", title="blueprint",
               body='```json\n{"deliver": {"plate": "obj:new"}}\n```', by="agent")
    from backend.workspace import blueprint
    monkeypatch.setattr(blueprint, "turn_record", lambda _turn: {"plate": "obj:bp"})
    state = composition.snapshot(PROJECT, turn_id="turn-1")
    assert state["composition"]["id"] == "obj:new"


def test_turn_existing_composition_is_the_fallback_not_the_newest_plate(svc, monkeypatch):
    _video(svc, "obj:old")
    _video(svc, "obj:new")
    from backend.workspace import blueprint
    monkeypatch.setattr(blueprint, "turn_record", lambda _turn: {"composition": "obj:old"})
    state = composition.snapshot(PROJECT, turn_id="turn-1")
    assert state["composition"]["id"] == "obj:old"


def test_empty_board_returns_an_empty_state(svc):
    state = composition.snapshot(PROJECT)
    assert state["roots"] == [] and state["composition"] == {}
    assert state["truncated"] is False


def test_ambiguous_roots_are_listed_never_newest_selected(svc):
    _video(svc, "obj:old")
    _video(svc, "obj:new")
    state = composition.snapshot(PROJECT)
    assert state["composition"] == {}
    assert [r["id"] for r in state["roots"]] == ["obj:old", "obj:new"]


def test_malformed_program_is_a_root_local_error(svc):
    _video(svc, "obj:good")
    _video(svc, "obj:bad", body="not json")
    state = composition.snapshot(PROJECT, root_id="obj:bad")
    assert "not valid JSON" in state["composition"]["error"]
    assert composition.snapshot(PROJECT, root_id="obj:good")["composition"]["total_s"] == 3.75


def test_second_project_is_out_of_scope(svc):
    _video(svc)
    _video(svc, "obj:other-cut", project=OTHER)
    svc.add_comment(OTHER, "obj:other-cut", "other project only")
    state = composition.snapshot(PROJECT, root_id="obj:cut")
    assert state["user_intent"]["open_comments"] == []
    assert all(r["id"] != "obj:other-cut" for r in state["roots"])


def test_inventory_carries_a_bounded_composition_summary_and_comment(svc, monkeypatch):
    _video(svc)
    svc.add_comment(PROJECT, "obj:cut", "hold this title")
    from backend.workspace import blueprint
    monkeypatch.setattr(blueprint, "turn_record", lambda _turn: {"project": PROJECT})
    text = blueprint.inventory("turn-1")
    assert "COMPOSITION STATE" in text and "obj:cut@v1" in text
    assert "hold this title" in text and blueprint.BATCH_NOTE in text
    assert len(text) <= blueprint.INVENTORY_MAX


def test_video_read_and_snapshot_share_exact_resolution(svc):
    _video(svc)
    from backend.workspace import board_tools as bt
    from backend.workspace import video_tools as vt
    state = composition.snapshot(PROJECT, root_id="obj:cut")["composition"]
    read = vt._summary(bt.BoardToolContext(project_id=PROJECT, turn_id="turn-1"), json.loads(_program()))
    assert read["resolved"]["shots"] == state["shots"]
    assert read["resolved"]["layers"] == state["layers"]
    assert read["resolved"]["beat"] == state["beat"]


def test_diff_with_multiple_roots_requires_an_explicit_video(svc):
    _video(svc, "obj:old")
    _video(svc, "obj:new")
    from backend.workspace import blueprint, board_tools as bt
    result = blueprint.diff({}, bt.BoardToolContext(project_id=PROJECT, turn_id="turn-1"))
    assert result["ok"] is False and "video=<address>" in result["error"]


def test_overflow_is_explicit_and_bounded(svc):
    for i in range(composition.ROOT_MAX + 1):
        _video(svc, f"obj:cut-{i}")
    state = composition.snapshot(PROJECT)
    assert len(state["roots"]) == composition.ROOT_MAX
    assert state["truncated"] is True and state["omitted"]["roots"] == 1


def test_snapshot_never_renders_or_calls_ffmpeg(svc, monkeypatch):
    _video(svc)
    from backend.workspace.media import ffmpeg as ff
    from backend.workspace.media import scenes

    def forbidden(*args, **kwargs):
        raise AssertionError("render/FFmpeg called during composition read")

    monkeypatch.setattr(ff, "run", forbidden)
    monkeypatch.setattr(scenes, "render_graphic", forbidden)
    assert composition.snapshot(PROJECT, root_id="obj:cut")["composition"]["total_s"] == 3.75


def test_hold_rule_still_blocks_agent_layout_not_user_layout(svc):
    _video(svc)
    svc.hold(PROJECT, "obj:cut")
    with pytest.raises(bs.BoardError, match="held"):
        svc.set_layout(PROJECT, {"obj:cut": {"x": 50}}, by="agent")
    svc.set_layout(PROJECT, {"obj:cut": {"x": 50}}, by="user")
    assert composition.snapshot(PROJECT, root_id="obj:cut")["exports"] == []


def test_undo_recomputes_export_staleness(svc):
    _video(svc)
    _export(svc)
    svc.upsert(PROJECT, object_id="obj:cut", kind="video", title="obj:cut",
               body=_program(out=3.0), base_version=1, by="user")
    assert composition.snapshot(PROJECT, root_id="obj:cut")["exports"][0]["stale"] is True
    svc.undo(PROJECT)
    assert composition.snapshot(PROJECT, root_id="obj:cut")["exports"][0]["stale"] is False
