"""T13.2 / REQ-35: the Workspace repair checker never credits an unproven edit.

Real BoardService on a temp folder and real image tools. Each case drives the
same calls an agent makes (image_edit, image_export) and feeds the real results
to WorkspaceRepair.observe, exactly as node_executor does in a live turn.

  - The requested recolor of the named layer verifies and stays current.
  - A wrong color, or a change to a protected sibling, is REFUTED. At turn end
    the original version is restored while the refuted version is still head.
  - A newer edit by someone else is never overwritten; the reply discloses it.
  - A verified result goes stale when the head moves on.
  - An unclear target names the candidate plates instead of guessing.
"""
import pytest

from backend.agent.node_executor import WorkspaceRepair
from backend.workspace import board_service as bs
from backend.workspace import board_tools as bt

TASK = ("Recolor the Wall layer in my Pavilion poster on the Workspace board from blue to orange. "
        "Keep the Caption unchanged. Export and check the PNG.")


@pytest.fixture
def svc(tmp_path, monkeypatch):
    s = bs.BoardService(base_dir=tmp_path)
    monkeypatch.setattr(bs, "_service", s)
    monkeypatch.setenv("IRIS_IMAGE_EXPORT_DIR", str(tmp_path))
    monkeypatch.setenv("IRIS_EXPORT_DIR", str(tmp_path))
    return s


def _ctx(turn="setup"):
    return bt.BoardToolContext(project_id="shop", turn_id=turn)


def _poster(title="Pavilion"):
    ctx = _ctx()
    oid = bt.run("image_edit", {"op": "create", "title": title, "size": [320, 240]}, ctx)["address"]
    for layer in ({"type": "shape", "shape": "rect", "name": "Wall", "x": .5, "y": .5, "w": 1, "h": 1,
                   "fill": "#2561df"},
                  {"type": "text", "name": "Caption", "text": "PAVILION", "x": .5, "y": .5, "w": .9, "h": .3,
                   "fill": "#ffffff"}):
        assert bt.run("image_edit", dict(layer, op="layer_add", object_id=oid), ctx)["ok"]
    assert bt.run("image_export", {"object_id": oid}, ctx)["ok"]
    return oid


def _agent(repair, name, params):
    """One agent call: run the real tool, then let the checker observe it."""
    raw = bt.run(name, params, _ctx("turn"))
    return raw, repair.observe(name, params, raw)


def _head(svc, address):
    heads = svc.read("shop")["heads"]
    return next(v["n"] for k, v in heads.items() if bt._addr(k) == address)


def test_the_requested_recolor_verifies_and_stays_current(svc):
    oid = _poster()
    repair = WorkspaceRepair(TASK, "shop")
    assert repair.target == oid and repair.baseline, "the original head and its render are bound"
    raw, _ = _agent(repair, "image_edit", {"object_id": oid, "op": "layer_update", "layer": "Wall",
                                           "fill": "#ff8c00"})
    assert raw["ok"] and repair.edited == raw["version"]
    _agent(repair, "image_export", {"object_id": oid})
    assert repair.current(), "observe() returning True means progress; current() is the proof"
    assert "Caption" in repair.evidence
    assert "Most common changed color: #" in repair.evidence, "lightness is stated, never claimed"
    assert repair.settle() == "", "a verified repair is never rolled back"
    assert _head(svc, oid) == repair.edited


def test_a_wrong_color_is_refuted_and_the_original_is_restored(svc):
    oid = _poster()
    repair = WorkspaceRepair(TASK, "shop")
    original = repair.version
    _agent(repair, "image_edit", {"object_id": oid, "op": "layer_update", "layer": "Wall", "fill": "#22aa22"})
    _agent(repair, "image_export", {"object_id": oid})
    assert not repair.current() and repair.refuted == repair.edited
    note = repair.settle()
    assert f"restored v{original}" in note and note in repair.hint
    assert _head(svc, oid) == original
    versions = [v["n"] for v in svc.versions("shop", bt._oid(oid, _ctx()))]
    assert repair.edited in versions, "the refuted attempt stays in history"


def test_a_changed_protected_sibling_is_refuted(svc):
    oid = _poster()
    repair = WorkspaceRepair(TASK, "shop")
    _agent(repair, "image_edit", {"object_id": oid, "op": "layer_update", "layer": "Wall", "fill": "#ff8c00"})
    _agent(repair, "image_edit", {"object_id": oid, "op": "layer_update", "layer": "Caption", "text": "PAVILLION"})
    _agent(repair, "image_export", {"object_id": oid})
    assert not repair.current() and repair.refuted == repair.edited
    repair.settle()
    assert _head(svc, oid) == repair.version


def test_a_newer_edit_is_never_overwritten_by_the_rollback(svc):
    oid = _poster()
    repair = WorkspaceRepair(TASK, "shop")
    _agent(repair, "image_edit", {"object_id": oid, "op": "layer_update", "layer": "Wall", "fill": "#22aa22"})
    _agent(repair, "image_export", {"object_id": oid})
    assert repair.refuted == repair.edited
    user = bt.run("image_edit", {"object_id": oid, "op": "layer_update", "layer": "Caption", "opacity": .5},
                  _ctx("user"))
    note = repair.settle()
    assert _head(svc, oid) == user["version"]
    assert "unverified" in note and "restored" not in note


def test_a_verified_result_goes_stale_when_the_head_moves(svc):
    oid = _poster()
    repair = WorkspaceRepair(TASK, "shop")
    _agent(repair, "image_edit", {"object_id": oid, "op": "layer_update", "layer": "Wall", "fill": "#ff8c00"})
    _agent(repair, "image_export", {"object_id": oid})
    assert repair.current()
    bt.run("image_edit", {"object_id": oid, "op": "layer_update", "layer": "Caption", "opacity": .5}, _ctx("user"))
    assert not repair.current()


def test_an_unclear_target_names_the_candidates(svc):
    first, second = _poster("Pavilion"), _poster("Kiosk")
    repair = WorkspaceRepair("Recolor the Wall layer in my poster on the Workspace board from blue to orange.",
                             "shop")
    assert repair.target == ""
    assert first in repair.hint and second in repair.hint and "Name the one" in repair.hint
    assert repair.settle() == "", "nothing was edited, so nothing is restored"
