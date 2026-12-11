"""REQ-26 behavioral proof: nonlinear work folds back with user changes intact."""
import json
from concurrent.futures import ThreadPoolExecutor

import pytest

from backend.utils import durability_queue
from backend.workspace import board_service as bs
from backend.workspace import composition

PROJECT = "shop"
OTHER = "other"


@pytest.fixture
def svc(tmp_path, monkeypatch):
    service = bs.BoardService(base_dir=tmp_path)
    monkeypatch.setattr(bs, "_service", service)
    lanes = []
    original = durability_queue.lane

    def watched(name, *args, **kwargs):
        lanes.append(name)
        return original(name, *args, **kwargs)

    monkeypatch.setattr(durability_queue, "lane", watched)
    service.lanes = lanes
    return service


def _program(text):
    return json.dumps({"reel": 1, "fps": 30, "size": [1920, 1080],
                       "items": [{"id": "s1", "clip": "media:a", "in": 0, "out": 2}],
                       "layers": [{"id": "l1", "type": "text", "on": "s1", "text": text}]})


def _upsert(svc, oid, body, base=1, project=PROJECT, kind="code"):
    return svc.upsert(project, object_id=oid, kind=kind, title=oid, body=body,
                      base_version=base, by="agent")


def test_nonlinear_edits_comment_and_old_export_fold_back_without_new_infrastructure(svc):
    _upsert(svc, "obj:cut", _program("start"), kind="video")
    _upsert(svc, "obj:page-a", "alpha", kind="page")
    _upsert(svc, "obj:page-b", "beta", kind="page")
    svc.link(PROJECT, "obj:cut", "obj:page-a", kind="depends", by="agent")
    svc.link(PROJECT, "obj:cut", "obj:page-b", kind="depends", by="agent")
    _upsert(svc, "obj:cut-export", "not an mp4", kind="video")
    # Give the export its real head lineage, as video_export does.
    svc.upsert(PROJECT, object_id="obj:cut-export", kind="video", title="obj:cut-export",
               blob={"sha256": "b" * 64, "bytes": 100, "mime": "video/mp4"},
               meta={"from_version": 1, "lineage": {"program": "obj:cut@v1"}}, by="agent")

    # Two independent nodes work at once; a shared root is also edited from the same base.
    with ThreadPoolExecutor(max_workers=2) as pool:
        independent = list(pool.map(
            lambda args: _upsert(svc, args[0], args[1], args[2], kind="page"),
            [("obj:page-a", "<html>alpha 2</html>", 1),
             ("obj:page-b", "<html>beta 2</html>", 1)]))
        shared = list(pool.map(
            lambda body: _upsert(svc, "obj:cut", body, 1, kind="video"),
            [_program("agent A"), _program("agent B")]))
    assert all(r["version"] == 2 for r in independent)
    assert any(r["branched"] for r in shared)

    # A user comment arrives during assembly and is delivered to an earlier reader.
    thread = svc.add_comment(PROJECT, "obj:cut", "hold the opening title",
                             anchor={"type": "timecode", "value": 0.0})
    svc.mark_delivered(PROJECT, [thread["id"]])
    state = composition.snapshot(PROJECT, root_id="obj:cut")
    data = svc.read(PROJECT)
    bodies = {o["id"]: (data["heads"][o["id"]].get("body") or "") for o in data["objects"]}
    assert bodies["obj:page-a"] == "<html>alpha 2</html>"
    assert bodies["obj:page-b"] == "<html>beta 2</html>"
    assert state["roots"][0]["head_version"] == 3
    assert state["roots"][0]["branch_of"] == 2
    assert state["user_intent"]["open_comments"][0]["text"] == "hold the opening title"
    assert state["user_intent"]["open_comments"][0]["delivered"] is True
    assert state["exports"][0]["from_version"] == 1
    assert state["exports"][0]["current_version"] == 3
    assert state["exports"][0]["stale"] is True

    # The second project is isolated, and no new scheduler or writer lane appeared.
    _upsert(svc, "obj:other-cut", _program("other"), project=OTHER, kind="video")
    svc.add_comment(OTHER, "obj:other-cut", "other project only")
    assert composition.snapshot(PROJECT, root_id="obj:cut")["user_intent"]["open_comments"] == [
        state["user_intent"]["open_comments"][0]]
    assert set(svc.lanes) <= {"board:shop", "board:other"}


def test_user_hold_and_restore_survive_the_concurrent_view(svc):
    _upsert(svc, "obj:cut", _program("start"), kind="video")
    svc.hold(PROJECT, "obj:cut")
    with pytest.raises(bs.BoardError, match="held"):
        svc.set_layout(PROJECT, {"obj:cut": {"x": 100}}, by="agent")
    svc.set_layout(PROJECT, {"obj:cut": {"x": 100}}, by="user")
    svc.remove(PROJECT, ["obj:cut"], by="user")
    assert composition.snapshot(PROJECT, root_id="obj:cut")["composition"]["error"] == (
        "the composition root is removed")
    svc.restore_removed(PROJECT, "obj:cut", by="user")
    state = composition.snapshot(PROJECT, root_id="obj:cut")
    assert state["composition"]["version"] == 1
    assert state["composition"]["total_s"] == 2.0
