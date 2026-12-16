"""D41 revision loop, first slice (owner 2026-12-14: the top priority).

The board already measured defects (page_check problems, video_export problems, scene
inspection) but nothing turned them into a correction: lint findings, page problems and
scene status had no consumer (inventory pin_598604340189). These cases pin the loop's
rules on the real result shapes:

  - a measurement becomes defect records with where, observed and expected;
  - the LATEST measurement of a plate decides (a clean re-check closes the defects);
  - open defects propose ONE revision goal per plate when the step settles;
  - at most 2 rounds, and a round that did not reduce the defects earns no next one;
  - a repair turn keeps its own checker (no second loop).
"""
from types import SimpleNamespace

import pytest

from backend.workspace import defects as d

PAGE_BROKEN = {"ok": True, "version": 3, "interactions": {"phone": False, "desktop": True}, "views": [
    {"size": "phone", "errors": ["TypeError: x is null"], "overflow_x": True,
     "interaction": {"observe": "#notice", "expected": "Seat reserved", "after": "Waitlisted", "passed": False}},
    {"size": "desktop", "errors": [], "overflow_x": False,
     "interaction": {"observe": "#notice", "expected": "Seat reserved", "after": "Seat reserved", "passed": True}}],
    "problems": ["phone: click on #reserve did not verify #notice"], "accessibility": ["img without alt"]}
PAGE_CLEAN = {"ok": True, "version": 4, "views": [{"size": "phone", "errors": [], "overflow_x": False,
                                                    "interaction": {"passed": True}}], "accessibility": []}


def _call(tool, result, plate="obj:page1"):
    # The shape node_executor records: object_id is NOT kept in args (only _ID_KEYS); the
    # plate is in the call's target (live iris-472: matching on args.object_id saw nothing).
    return {"tool": tool, "target": plate, "args": {},
            "defects": d.from_tool(tool, {"object_id": plate}, result)}


def test_a_page_measurement_becomes_marked_defects():
    found = d.from_tool("page_check", {"object_id": "obj:page1"}, PAGE_BROKEN)
    by = {x["measure"]: x for x in found}
    assert by["interaction"]["where"] == {"viewport": "phone", "selector": "#notice"}
    assert by["interaction"]["observed"] == "Waitlisted" and by["interaction"]["expected"] == "Seat reserved"
    assert by["interaction"]["severity"] == "high" and by["script_errors"]["severity"] == "high"
    assert by["horizontal_overflow"]["severity"] == "medium" and by["accessibility"]["severity"] == "low"
    assert all(x["plate"] == "obj:page1" and x["version"] == 3 for x in found)


def test_video_export_problems_and_scene_status_are_defects():
    video = d.from_tool("video_export", {"object_id": "obj:v1"},
                        {"ok": False, "version": 2, "problems": ["duration 3.0 s, the program says 4.0 s",
                                                                 "loudness -24 LUFS, target -16"]})
    assert [(x["measure"], x["severity"]) for x in video] == [("duration", "high"), ("loudness", "medium")]
    scene = d.from_tool("scene_render", {"object_id": "obj:s1"}, {"ok": True, "status": "incomplete"})
    assert scene[0]["measure"] == "inspection" and scene[0]["severity"] == "medium"


def test_the_latest_measurement_decides_and_advice_alone_opens_nothing():
    open_now = d.open_defects([_call("page_check", PAGE_BROKEN)])
    assert sorted(x["measure"] for x in open_now["obj:page1"]) == ["horizontal_overflow", "interaction",
                                                                   "script_errors"]
    assert d.open_defects([_call("page_check", PAGE_BROKEN), _call("page_check", PAGE_CLEAN)]) == {}
    advice = {"ok": True, "version": 1, "views": [], "accessibility": ["img without alt"]}
    assert d.open_defects([_call("page_check", advice)]) == {}


def test_rounds_are_bounded_and_must_improve():
    found = d.open_defects([_call("page_check", PAGE_BROKEN)])["obj:page1"]
    first = d.revision_goal("obj:page1", found, "Build the Night desk page")
    assert first.startswith("Revise obj:page1 (round 1 of 2): 3 defect(s) measured on v3")
    assert "observed Waitlisted; expected Seat reserved" in first and "page_check again" in first
    second = d.revision_goal("obj:page1", found[:2], first)
    assert second and "(round 2 of 2)" in second, "fewer defects: one more round"
    assert d.revision_goal("obj:page1", found, first) is None, "no improvement: stop"
    assert d.revision_goal("obj:page1", found[:1], second) is None, "two rounds at most"


def test_a_settled_step_proposes_one_revision_and_a_repair_turn_does_not():
    from backend.agent.kernel.der.node import _der_propose_revision

    item = SimpleNamespace(step_id="s2", description="Build the Night desk page", proposed_goals=[],
                           node_call_log=[_call("page_check", PAGE_BROKEN)])
    proposed = _der_propose_revision(item, None)
    assert len(proposed) == 1 and item.proposed_goals == proposed and proposed[0]["after"] == "this"
    again = SimpleNamespace(step_id="s3", description="x", proposed_goals=[],
                            node_call_log=[_call("page_check", PAGE_BROKEN)])
    assert _der_propose_revision(again, object()) == [] and again.proposed_goals == []


def test_the_engine_inspects_a_page_the_step_made_and_opens_a_revision(tmp_path, monkeypatch):
    """Live iris-471: the check step never measured the page. The engine now runs page_check
    (phone, desktop) on a page the step made or changed without checking it, for any model."""
    from backend.agent.kernel.der.node import _der_auto_inspect, _der_propose_revision
    from backend.workspace import board_service as bs
    from backend.workspace import board_tools as bt

    monkeypatch.setattr(bs, "_service", bs.BoardService(base_dir=tmp_path))
    wide = ('<!doctype html><html lang="en"><head><title>Night desk</title>'
            '<meta name="viewport" content="width=device-width,initial-scale=1"></head><body>'
            '<h1>Night desk</h1><div style="width:2000px">Desk opens at 8 pm</div></body></html>')
    page = bt.run("board_add", {"kind": "page", "title": "Night desk", "body": wide},
                  bt.BoardToolContext(project_id="shop", turn_id="t1"))["address"]
    bridge = SimpleNamespace(_session_project_ids={"s": "shop"}, _session_projects={})
    item = SimpleNamespace(step_id="s1", description="Create a landing page", proposed_goals=[],
                           node_call_log=[{"tool": "board_add", "ok": True, "plate": page, "args": {}}])
    result = SimpleNamespace(calls=[])
    added = _der_auto_inspect(bridge, "s", item, None, "t1", result)
    if added and not added[0]["ok"]:
        pytest.skip("no headless browser here")
    assert added and added[0]["auto"] and any(x["measure"] == "horizontal_overflow" for x in added[0]["defects"])
    # Live iris-472: a clean engine check stayed invisible and the reply said it never ran.
    assert result.calls and "engine check" in result.calls[0]["out"], "the measurement is step evidence"
    assert _der_propose_revision(item, None)[0]["goal"].startswith(f"Revise {page} (round 1 of 2)")
    checked = SimpleNamespace(step_id="s2", description="x", proposed_goals=[], node_call_log=[
        {"tool": "board_add", "ok": True, "plate": page, "args": {}},
        {"tool": "page_check", "ok": True, "target": page, "args": {}, "defects": []}])
    assert _der_auto_inspect(bridge, "s", checked, None, "t1") == [], "a checked page is not checked twice"


def test_making_a_board_piece_keeps_its_creation_tools():
    """Live iris-471: the menu cut dropped board_add for "Create a one-screen landing page"."""
    from backend.agent.node_executor import NODE_BOARD_TOOLS, board_tools_for_goal

    page = board_tools_for_goal("Create a one-screen landing page for Night desk on the Workspace board",
                                set(NODE_BOARD_TOOLS))
    assert {"board_add", "page_check"} <= page
    poster = board_tools_for_goal("Make a poster for the tea shop on the board", set(NODE_BOARD_TOOLS))
    assert {"image_edit", "image_export"} <= poster


def test_parts_present_in_a_written_plate_are_evidence_and_absent_ones_are_not(tmp_path, monkeypatch):
    """Live iris-472: "a heading", "a Reserve button" and "a notice that shows Seat reserved"
    stayed open (C=0.25, turn ended error) although the page held all three - report-fact
    evidence reads tool output, never the plate body. Presence only; correctness stays with
    the measured checks."""
    from backend.agent.goal_contract import plate_content_facts
    from backend.workspace import board_service as bs
    from backend.workspace import board_tools as bt

    monkeypatch.setattr(bs, "_service", bs.BoardService(base_dir=tmp_path))
    html = ('<!doctype html><html><body><h1>Night desk</h1><p>Desk opens at 8 pm</p>'
            '<button id="reserve">Reserve</button><output id="notice"></output><script>'
            'reserve.onclick=()=>notice.textContent="Seat reserved"</script></body></html>')
    page = bt.run("board_add", {"kind": "page", "title": "Night desk", "body": html},
                  bt.BoardToolContext(project_id="shop", turn_id="t1"))["address"]
    facts = ["a heading", "a Reserve button", "a notice that shows Seat reserved after the button is clicked",
             'the line "Desk opens at 8 pm"', "a pricing table with three plans"]
    present = plate_content_facts(facts, [page], "shop")
    # Live iris-476: the click fact is behavior - its words in the body are not evidence
    # (no click was measured and the reply said it worked). Only a measured check covers it.
    assert set(present) == {facts[0], facts[1], facts[3]} and all(present.values())
    assert plate_content_facts(["It must fit a phone without sideways scrolling",
                                "Check it on phone and desktop", "a testimonials section"],
                               [page], "shop") == {}, "fit and check facts need a measurement"
    assert plate_content_facts(facts, [page], "nowhere") == {}, "an unreadable board gives no credit"


def test_a_list_tail_does_not_swallow_the_next_sentences():
    """Live iris-473: the last list item took in "It must fit a phone ..." and "Check it on
    phone and desktop", so the fact had too many terms to match and stayed open. A lead-in
    sentence followed by its question stays one fact (test_goal_fact_whole_question_contract)."""
    from backend.agent.goal_contract import extract_required

    facts = extract_required('Create a one-screen landing page for Night desk on the Workspace board: a heading, '
                             'the line "Desk opens at 8 pm", a Reserve button, and a notice that shows Seat reserved '
                             'after the button is clicked. It must fit a phone without sideways scrolling. '
                             'Check it on phone and desktop.')
    assert facts[-3:] == ("a notice that shows Seat reserved after the button is clicked",
                          "It must fit a phone without sideways scrolling", "Check it on phone and desktop")


def test_a_code_mode_check_feeds_the_revision_loop_like_a_menu_call():
    """Code mode (run_python callbacks) recorded neither defects nor the plate a call made,
    so the agent's own checks there never reached the revision loop."""
    from backend.agent.kernel.der.node import _wb_callback_handler

    calls = []
    handler = _wb_callback_handler(lambda tool, args: {"success": True, "result": PAGE_BROKEN},
                                   {"page_check"}, calls, lambda: None)
    handler("page_check", {"object_id": "obj:page1"})
    assert calls and calls[0]["via"] == "run_python"
    assert any(x["measure"] == "interaction" for x in calls[0]["defects"])
    assert "obj:page1" in d.open_defects(calls)


def test_a_call_that_did_not_run_and_was_retried_is_not_reported_as_open():
    """Live iris-477: a page_check on a mistyped address did not run, the next page_check
    passed, and the reply said the check "is not fully verified". The step result says the
    failed call was retried; a call that RAN and failed, or has no later good call, stays open."""
    from backend.agent.goal_contract import _ACTION_RE
    from backend.agent.node_executor import NodeResult

    def call(target, ok, ran=None):
        return {"tool": "page_check", "target": target, "ok": ok, "ok_call": ok if ran is None else ran}

    text = NodeResult(True, "Checked.", [call("obj:e2", False), call("obj:e5", True)]).as_step_result()
    assert "Retried: page_check" in text
    assert [a[2] for a in _ACTION_RE.findall(text)] == ["FAILED", "ok"], "the Actions lines keep their format"
    assert "Retried" not in NodeResult(True, "x", [call("obj:e5", True), call("obj:e2", False)]).as_step_result()
    assert "Retried" not in NodeResult(True, "x", [call("obj:e5", False, ran=True),
                                                   call("obj:e5", True)]).as_step_result()

def test_an_image_export_marks_a_collision_and_an_edit_that_changed_no_pixels():
    # The shape image_tools.image_export returns: plate/version name the RENDER copy,
    # export_pixels.to_design names the design version the marks belong to.
    def export(delta, overlap=None):
        return {"ok": True, "plate": "obj:poster-render", "version": 7,
                "export_pixels": delta, **({"overlap": overlap} if overlap else {})}
    hit = {"layers": ["Caption", "Logo"], "front": "Logo", "pixels": 900,
           "bounds_xyxy": [10, 10, 40, 40], "layer_pixels": [3000, 12000]}
    found = d.from_tool("image_export", {"object_id": "obj:poster"},
                        export({"status": "changed", "from_design": 2, "to_design": 3}, hit))
    assert [(x["measure"], x["severity"], x["plate"], x["version"]) for x in found] == [
        ("overlap_pixels", "medium", "obj:poster", 3)]
    assert found[0]["where"]["layers"] == ["Caption", "Logo"] and found[0]["expected"] == 0
    touch = dict(hit, pixels=5)        # an anti-aliased touch, not a collision: advice only
    assert [x["severity"] for x in d.from_tool("image_export", {"object_id": "obj:poster"},
                                               export({"status": "changed"}, touch))] == ["low"]
    still = d.from_tool("image_export", {"object_id": "obj:poster"},
                        export({"status": "identical", "from_design": 3, "to_design": 4}))
    assert [(x["measure"], x["observed"], x["severity"]) for x in still] == [
        ("pixel_change", "identical", "medium")]
    assert d.from_tool("image_export", {"object_id": "obj:poster"},
                       export({"status": "identical", "from_design": 4, "to_design": 4})) == []
    calls = [_call("image_export", export({"status": "changed"}, hit), plate="obj:poster")]
    assert list(d.open_defects(calls)) == ["obj:poster"]
    calls.append(_call("image_export", export({"status": "changed"}, dict(hit, pixels=0)), plate="obj:poster"))
    assert d.open_defects(calls) == {}
    from backend.agent.node_executor import _MEASURE_TOOLS
    assert "image_export" in _MEASURE_TOOLS   # a clean export is recorded, so it closes the mark


def test_a_blueprint_part_check_naming_image_export_runs_it_on_the_named_pair(tmp_path, monkeypatch):
    """T17.2: a blueprint part's check reaches the step (item._part_check; item.check is the
    workbench's Python expression) and the engine runs the look tool it names on the image
    plate the step made and did not export, measuring the two layers the check names."""
    from backend.agent.kernel.der.node import _der_auto_inspect, _der_propose_revision
    from backend.workspace import board_service as bs
    from backend.workspace import board_tools as bt

    monkeypatch.setattr(bs, "_service", bs.BoardService(base_dir=tmp_path))
    monkeypatch.setenv("IRIS_IMAGE_EXPORT_DIR", str(tmp_path))
    ctx = bt.BoardToolContext(project_id="shop", turn_id="t1")
    plate = bt.run("image_edit", {"op": "create", "title": "Poster", "size": [320, 200]}, ctx)["address"]
    assert bt.run("image_edit", {"object_id": plate, "layers": [
        {"type": "shape", "shape": "rect", "name": "Caption", "x": .4, "y": .5, "w": .4, "h": .4, "fill": "#ff0000"},
        {"type": "shape", "shape": "rect", "name": "Logo", "x": .6, "y": .5, "w": .4, "h": .4, "fill": "#0000ff"}]},
        ctx)["ok"]
    check = "Caption does not overlap Logo: 0 shared pixels (look with image_export)"
    item = SimpleNamespace(step_id="s1", description="Make the poster", proposed_goals=[], _part_check=check,
                           node_call_log=[{"tool": "image_edit", "ok": True, "plate": plate, "args": {}}])
    bridge = SimpleNamespace(_session_project_ids={"s": "shop"}, _session_projects={})
    added = _der_auto_inspect(bridge, "s", item, None, "t1", SimpleNamespace(calls=[]))
    if added and not added[0]["ok"] and "browser" in str(added[0]["out"]).lower():
        pytest.skip("no headless browser here")
    assert [a["tool"] for a in added] == ["image_export"] and added[0]["ok"], added
    lap = [x for x in added[0]["defects"] if x["measure"] == "overlap_pixels"]
    assert lap and lap[0]["severity"] == "medium" and lap[0]["where"]["layers"] == ["Caption", "Logo"]
    assert _der_propose_revision(item, None)[0]["goal"].startswith(f"Revise {plate} (round 1 of 2)")
    plain = SimpleNamespace(step_id="s2", description="x", proposed_goals=[], _part_check="",
                            node_call_log=[{"tool": "image_edit", "ok": True, "plate": plate, "args": {}}])
    assert _der_auto_inspect(bridge, "s", plain, None, "t1") == [], "no check named it: no engine export"
    # The grafted step carries the part check (run.py dropped it before T17.2).
    from backend.agent.kernel.der.run import der_expand_graph
    import inspect
    assert "_part_check" in inspect.getsource(der_expand_graph)
    import backend.workspace.blueprint as blueprint_mod
    assert '"check": p["check"]' in inspect.getsource(blueprint_mod.write), "the pending goal keeps the check"


def test_a_revision_step_edits_from_the_version_it_measured(tmp_path, monkeypatch):
    """T17.3: the revision goal names the measured version; the step's edits on that plate
    carry it as expected_head, so a concurrent edit is refused, not overwritten. Video and
    scene marks name the PROGRAM version, not the export copy's."""
    from backend.agent.kernel.der.node import _plate_key, _REVISION_EDIT_TOOLS
    from backend.tests._kernel_source import kernel_source
    from backend.workspace import board_service as bs
    from backend.workspace import board_tools as bt

    goal = d.revision_goal("obj:page1", d.from_tool("page_check", {"object_id": "obj:page1"}, PAGE_BROKEN), "")
    assert d.revision_pin(goal) == ["obj:page1", 3]
    assert d.revision_pin("Make a landing page") is None
    assert _plate_key("obj:page1@v3") == _plate_key("page1") == "page1"
    assert {"page_edit", "image_edit", "video_edit", "scene_edit", "board_update"} <= _REVISION_EDIT_TOOLS
    src = kernel_source()
    assert "_repair_head=_revision[1]" in src and '_revision[1] = raw["version"]' in src
    video = d.from_tool("video_export", {"object_id": "obj:v1"},
                        {"ok": False, "version": 9, "from_version": 4, "problems": ["duration 3.0 s, the program says 4.0 s"]})
    assert video[0]["version"] == 4
    scene = d.from_tool("scene_render", {"object_id": "obj:s1"}, {"ok": True, "status": "incomplete", "scene_version": 2})
    assert scene[0]["version"] == 2
    # The tool side: a page edit pinned to a version the user has since changed is refused.
    monkeypatch.setattr(bs, "_service", bs.BoardService(base_dir=tmp_path))
    ctx = bt.BoardToolContext(project_id="shop", turn_id="t1")
    page = bt.run("board_add", {"kind": "page", "title": "Desk", "body": "<h1>Desk</h1>"}, ctx)["address"]
    bs.get_board_service().upsert("shop", object_id=bt._oid(page, ctx), kind="page", title="Desk",
                                  body="<h1>Desk by the user</h1>", by="user")
    edit = {"object_id": page, "op": "set_text", "selector": "h1", "text": "Night desk"}
    out = bt.run("page_edit", dict(edit, _repair_head=1), ctx)
    assert out.get("ok") is not True and "changed since v1" in str(out.get("error")), out
    assert bt.run("page_edit", dict(edit, _repair_head=2), ctx)["ok"] is True, "the current head edits"


def test_a_revision_shows_before_and_after_and_a_worse_one_is_rolled_back(tmp_path, monkeypatch):
    """T17.4: the revision step's re-measurement is compared with the marks it was given.
    Better -> the pairs (pinned versions, both values) reach the step result. Worse (new
    marks, none fixed) -> the plate goes back to the measured version."""
    from backend.agent.kernel.der.node import _der_auto_inspect, _der_propose_revision, _der_revision_outcome
    from backend.workspace import board_service as bs
    from backend.workspace import board_tools as bt

    monkeypatch.setattr(bs, "_service", bs.BoardService(base_dir=tmp_path))
    head = ('<!doctype html><html lang="en"><head><title>Night desk</title>'
            '<meta name="viewport" content="width=device-width,initial-scale=1"></head><body><h1>Night desk</h1>')
    wide = head + '<div id="w" style="width:2000px">Desk opens at 8 pm</div></body></html>'
    ctx = bt.BoardToolContext(project_id="shop", turn_id="t1")
    page = bt.run("board_add", {"kind": "page", "title": "Night desk", "body": wide}, ctx)["address"]
    oid = bt._oid(page, ctx)
    bridge = SimpleNamespace(_session_project_ids={"s": "shop"}, _session_projects={})
    first = SimpleNamespace(step_id="s1", description="Create a landing page", proposed_goals=[],
                            node_call_log=[{"tool": "board_add", "ok": True, "plate": page, "args": {}}])
    added = _der_auto_inspect(bridge, "s", first, None, "t1")
    if added and not added[0]["ok"]:
        pytest.skip("no headless browser here")
    proposal = _der_propose_revision(first, None)[0]
    assert proposal["revision"]["version"] == 1 and proposal["revision"]["plate"] == page

    def revise(body, step):
        v = bs.get_board_service().upsert("shop", object_id=oid, kind="page", title="Night desk", body=body,
                                          by="agent", expected_head=1)["version"]
        item = SimpleNamespace(step_id=step, description=proposal["goal"], proposed_goals=[],
                               _revision_before=proposal["revision"],
                               node_call_log=[{"tool": "page_edit", "ok": True, "plate": page, "args": {}}])
        result = SimpleNamespace(calls=[])
        _der_auto_inspect(bridge, "s", item, None, "t1", result)       # the same measurement again
        return v, _der_revision_outcome(bridge, "s", item, "t1", result), result

    v2, out, result = revise(head + '<p>Desk opens at 8 pm</p></body></html>', "x1")
    assert out["verdict"] == "better" and out["before_version"] == 1 and out["after_version"] == v2
    line = result.calls[-1]["out"]
    assert f"{page}@v1 -> {page}@v{v2}" in line and "horizontal_overflow" in line and "fixed" in line
    # Worse: the overflow stays and a script error is new. The head goes back to v1 first, so
    # this second revision also starts from the measured version.
    bs.get_board_service().restore_version("shop", oid, 1, by="agent")
    v3, out, result = revise(wide.replace("</body>", "<script>null.x()</script></body>"), "x2")
    assert out["verdict"] == "worse", out
    assert "Rolled back" in result.calls[-1]["out"]
    assert next(o for o in bs.get_board_service().read("shop")["objects"] if o["id"] == oid)["head_version"] == 1


def test_export_lints_use_the_real_purpose_and_type_size_and_reading_lints_are_defects(monkeypatch):
    """T17.5: video_export ran its lints as a "promo" with no filmed type size, so a social
    clip got promo advice and type too small to read was never measured at export. Lints
    that stop a viewer reading the words are defects; taste lints stay advice."""
    from pathlib import Path
    from backend.workspace import video_tools as vt
    from backend.workspace.media import lints

    seen = {}

    def fake_lint(ffmpeg, path, prog, source_frame=None, purpose="promo", native_fps=30.0, ui_px=None):
        seen.update(purpose=purpose, ui_px=ui_px)
        return {"findings": [{"area": "legibility", "finding": "the plate type is 9 px on screen", "fix": "film closer"},
                             {"area": "looks", "finding": "4 shots share 1 look(s)", "fix": "vary the picture"}]}

    monkeypatch.setattr(lints, "lint", fake_lint)
    monkeypatch.setattr(vt, "_source_frame_fn", lambda ctx: None)
    monkeypatch.setattr(vt, "_ui_px", lambda ctx, prog: 9.0)
    notes = vt._export_lints(SimpleNamespace(), {"fps": 30, "items": []}, Path("x.mp4"), "social")
    assert seen == {"purpose": "social", "ui_px": 9.0}
    assert [n["area"] for n in notes["areas"]] == ["legibility", "looks"]
    found = d.from_tool("video_export", {"object_id": "obj:v1"},
                        {"ok": True, "from_version": 5, "critic": {"lint_areas": notes["areas"]}})
    assert [(x["where"], x["severity"], x["version"]) for x in found] == [
        ({"area": "legibility"}, "medium", 5), ({"area": "looks"}, "low", 5)]
    assert list(d.open_defects([_call("video_export", {"ok": True, "from_version": 5,
                                                         "critic": {"lint_areas": notes["areas"]}},
                                      plate="obj:v1")])) == ["obj:v1"]


def test_blueprint_diff_rows_are_defects_on_the_video_not_the_blueprint():
    """T17.5: board_blueprint op=diff rows were read only by the model. A missing or changed
    row is a mark against the VIDEO plate the diff names (the call names the blueprint),
    and a later clean diff closes it."""
    from backend.agent.node_executor import _MEASURE_TOOLS

    params = {"op": "diff", "object_id": "obj:bp1"}
    rows = [{"claim": "export plate", "planned": "one export of this cut", "found": "none", "status": "missing"},
            {"claim": "loudness", "planned": -14, "found": -21.5, "status": "changed"},
            {"claim": "size", "planned": [1920, 1080], "found": [1920, 1080], "status": "aligned"}]
    result = {"ok": True, "blueprint": "obj:bp1", "plate": "obj:cut", "version": 6, "rows": rows}
    found = d.from_tool("board_blueprint", params, result)
    assert [(x["plate"], x["version"], x["where"]["claim"], x["severity"]) for x in found] == [
        ("obj:cut", 6, "export plate", "high"), ("obj:cut", 6, "loudness", "medium")]
    assert d.from_tool("board_blueprint", {"op": "write"}, result) == [], "only a diff measures"
    assert d.is_measurement("board_blueprint", params) and not d.is_measurement("board_blueprint", {"op": "read"})
    assert d.measured_plate("board_blueprint", params, result) == "obj:cut"
    assert _MEASURE_TOOLS is d.MEASURE_TOOLS

    def call(res):
        return {"tool": "board_blueprint", "target": "obj:bp1", "args": {},
                "measured_plate": d.measured_plate("board_blueprint", params, res),
                "defects": d.from_tool("board_blueprint", params, res)}
    assert list(d.open_defects([call(result)])) == ["obj:cut"]
    clean = dict(result, rows=[dict(r, status="aligned") for r in rows])
    assert d.open_defects([call(result), call(clean)]) == {}
    goal = d.revision_goal("obj:cut", d.open_defects([call(result)])["obj:cut"], "")
    assert d.revision_pin(goal) == ["obj:cut", 6] and "board_blueprint again" in goal


def test_a_revision_that_made_no_new_version_is_unchanged_and_earns_no_next_round():
    """Live iris-483: the revision step edited nothing, re-checked the same v3 without the
    click probe, saw 2 marks instead of 5 and was called "better" - then a round 2 started.
    No new version means no edit: the verdict is "unchanged" and no next round is proposed."""
    from backend.agent.kernel.der.node import _der_propose_revision, _der_revision_outcome

    found = d.open_defects([_call("page_check", PAGE_BROKEN)])["obj:page1"]
    goal = d.revision_goal("obj:page1", found, "Add a line to the page")
    before = {"plate": "obj:page1", "version": 3, "defects": found}
    recheck = dict(_call("page_check", PAGE_BROKEN), measured_version=3, measured_plate="obj:page1")
    recheck["defects"] = found[1:]                              # the probe mark was not re-run
    assert 0 < len(recheck["defects"]) < len(found), "the re-check sees fewer marks on the same v3"
    out = d.revision_outcome("obj:page1", before, recheck["defects"], True, 3)
    assert out["verdict"] == "unchanged" and "fixed" not in out["text"], out
    item = SimpleNamespace(step_id="x3", description=goal, proposed_goals=[], _revision_before=before,
                           node_call_log=[recheck])
    result = SimpleNamespace(calls=[])
    assert _der_revision_outcome(None, "s", item, "t1", result)["verdict"] == "unchanged"
    assert result.calls[-1]["ok"] is False
    assert _der_propose_revision(item, None) == [], "no edit: no round 2"


def test_a_click_check_whose_observe_selector_matches_several_elements_is_a_probe_fault(tmp_path, monkeypatch):
    """Live iris-484: the model probed observe "p" on a page with two paragraphs. The check
    could not measure the claim, yet it became a HIGH interaction defect and opened a revision
    of a page that was right. Several matches -> a low probe_selector mark, no revision."""
    from backend.workspace import board_service as bs
    from backend.workspace import board_tools as bt

    monkeypatch.setattr(bs, "_service", bs.BoardService(base_dir=tmp_path))
    ctx = bt.BoardToolContext(project_id="shop", turn_id="t1")
    body = ('<!doctype html><html lang="en"><head><title>Night desk</title><meta name="viewport" '
            'content="width=device-width,initial-scale=1"></head><body><h1>Night desk</h1>'
            '<p>Open daily</p><p>Desk opens at 8 pm</p></body></html>')
    page = bt.run("board_add", {"kind": "page", "title": "Night desk", "body": body}, ctx)["address"]
    params = {"object_id": page, "click": "h1", "observe": "p", "expected_text": "Open daily"}
    raw = bt.run("page_check", params, ctx)
    if not raw.get("ok"):
        pytest.skip("no headless browser here")
    probes = [v["interaction"] for v in raw["views"] if v.get("interaction")]
    assert probes and all(p.get("matches") == 2 for p in probes), probes
    found = d.from_tool("page_check", params, raw)
    assert {x["measure"] for x in found if x["tool"] == "page_check"} >= {"probe_selector"}
    assert all(x["severity"] == "low" for x in found if x["measure"] == "probe_selector")
    assert "interaction" not in {x["measure"] for x in found}
    assert d.open_defects([{"tool": "page_check", "target": page, "args": {}, "defects": found}]) == {}


def test_an_image_step_gets_the_engine_look_at_text_on_text_and_each_pair_counts(tmp_path, monkeypatch):
    """T17.2 beyond blueprints (image gate prep): an image the step changed gets the engine's
    image_export on each pair of visible TEXT layers - the one collision that is always a
    defect. A clean later pair must not close the collision of an earlier pair (open_defects
    keyed on plate+tool only did)."""
    from backend.agent.kernel.der.node import _der_auto_inspect, _der_propose_revision
    from backend.workspace import board_service as bs
    from backend.workspace import board_tools as bt

    monkeypatch.setattr(bs, "_service", bs.BoardService(base_dir=tmp_path))
    monkeypatch.setenv("IRIS_IMAGE_EXPORT_DIR", str(tmp_path))
    ctx = bt.BoardToolContext(project_id="shop", turn_id="t1")
    plate = bt.run("image_edit", {"op": "create", "title": "Poster", "size": [480, 300]}, ctx)["address"]
    assert bt.run("image_edit", {"object_id": plate, "layers": [
        {"type": "shape", "shape": "rect", "name": "Back", "x": 0, "y": 0, "w": 1, "h": 1, "fill": "#123"},
        {"type": "text", "name": "Title", "text": "NIGHT DESK", "x": .1, "y": .3, "w": .8, "h": .25},
        {"type": "text", "name": "Hours", "text": "OPEN 8 PM", "x": .1, "y": .35, "w": .8, "h": .25}]},
        ctx)["ok"]
    item = SimpleNamespace(step_id="s1", description="Make the background darker", proposed_goals=[],
                           node_call_log=[{"tool": "image_edit", "ok": True, "plate": plate, "args": {}}])
    bridge = SimpleNamespace(_session_project_ids={"s": "shop"}, _session_projects={})
    added = _der_auto_inspect(bridge, "s", item, None, "t1", SimpleNamespace(calls=[]))
    if added and not added[0]["ok"] and "browser" in str(added[0]["out"]).lower():
        pytest.skip("no headless browser here")
    assert [a["tool"] for a in added] == ["image_export"] and added[0]["ok"], added
    lap = [x for x in added[0]["defects"] if x["measure"] == "overlap_pixels"]
    assert lap and lap[0]["severity"] == "medium", added[0]
    assert _der_propose_revision(item, None)[0]["goal"].startswith(f"Revise {plate} (round 1 of 2)")
    # Each pair is its own measurement.
    clean = {"tool": "image_export", "target": plate, "measured_plate": plate, "measure_scope": "overlap:A|B",
             "defects": []}
    assert d.open_defects(item.node_call_log + [clean]), "a clean other pair closed the collision"
    assert d.measure_scope("image_export", {"overlap": ["Title", "Hours"]}) == added[0]["measure_scope"]


def test_a_full_export_does_not_hide_a_collision_and_an_unseen_mark_is_not_fixed(tmp_path, monkeypatch):
    """Live iris-488 (T17 image gate): the revision step exported the poster itself with no
    overlap pair; the engine skipped the plate because it was "exported", and the outcome
    called the 516-pixel collision fixed although nothing looked at the pair again."""
    from backend.agent.kernel.der.node import _der_auto_inspect
    from backend.workspace import board_service as bs
    from backend.workspace import board_tools as bt

    monkeypatch.setattr(bs, "_service", bs.BoardService(base_dir=tmp_path))
    monkeypatch.setenv("IRIS_IMAGE_EXPORT_DIR", str(tmp_path))
    ctx = bt.BoardToolContext(project_id="shop", turn_id="t1")
    plate = bt.run("image_edit", {"op": "create", "title": "Poster", "size": [480, 300]}, ctx)["address"]
    assert bt.run("image_edit", {"object_id": plate, "layers": [
        {"type": "text", "name": "Title", "text": "NIGHT DESK", "x": .1, "y": .3, "w": .8, "h": .25},
        {"type": "text", "name": "Hours", "text": "OPEN 8 PM", "x": .1, "y": .35, "w": .8, "h": .25}]},
        ctx)["ok"]
    full = {"tool": "image_export", "ok": True, "target": plate, "args": {}, "defects": [],
            "measured_plate": plate, "measure_scope": ""}
    item = SimpleNamespace(step_id="x4", description="Revise", proposed_goals=[],
                           node_call_log=[{"tool": "image_edit", "ok": True, "plate": plate, "args": {}}, full])
    bridge = SimpleNamespace(_session_project_ids={"s": "shop"}, _session_projects={})
    added = _der_auto_inspect(bridge, "s", item, None, "t1")
    if added and not added[0]["ok"] and "browser" in str(added[0]["out"]).lower():
        pytest.skip("no headless browser here")
    assert [a.get("measure_scope") for a in added] == ["overlap:Hours|Title"], added
    # The comparison: a mark whose pair was not measured again is not "fixed".
    mark = {"plate": plate, "version": 4, "tool": "image_export", "where": {"layers": ["Title", "Hours"]},
            "measure": "overlap_pixels", "observed": 516, "expected": 0, "severity": "medium"}
    out = d.revision_outcome(plate, {"version": 4, "defects": [mark]}, [], True, 5,
                             measured_scopes={("image_export", "")})
    assert out["verdict"] == "unmeasured" and "fixed" not in out["text"], out
    seen = d.revision_outcome(plate, {"version": 4, "defects": [mark]}, [], True, 5,
                              measured_scopes={("image_export", "overlap:Hours|Title")})
    assert seen["verdict"] == "better"


def test_a_revision_compares_the_unmarked_layers_with_the_pinned_version(tmp_path, monkeypatch):
    """D41 step 4 / T17.4: after a correction, the layers no mark named are compared with the
    pinned version. Moving the marked Hours keeps "unmarked layers unchanged"; recoloring the
    unmarked Background too is reported and is not plain "better"."""
    from backend.agent.kernel.der.node import _der_revision_outcome
    from backend.workspace import board_service as bs
    from backend.workspace import board_tools as bt

    monkeypatch.setattr(bs, "_service", bs.BoardService(base_dir=tmp_path))
    ctx = bt.BoardToolContext(project_id="shop", turn_id="t1")
    plate = bt.run("image_edit", {"op": "create", "title": "Poster", "size": [480, 300]}, ctx)["address"]
    v1 = bt.run("image_edit", {"object_id": plate, "layers": [
        {"type": "shape", "shape": "rect", "name": "Background", "x": 0, "y": 0, "w": 1, "h": 1, "fill": "#123"},
        {"type": "text", "name": "Title", "text": "NIGHT DESK", "x": .1, "y": .3, "w": .8, "h": .25},
        {"type": "text", "name": "Hours", "text": "OPEN 8 PM", "x": .1, "y": .35, "w": .8, "h": .25}]},
        ctx)["version"]
    mark = {"plate": plate, "version": v1, "tool": "image_export", "where": {"layers": ["Title", "Hours"]},
            "measure": "overlap_pixels", "observed": 516, "expected": 0, "severity": "medium"}
    bridge = SimpleNamespace(_session_project_ids={"s": "shop"}, _session_projects={})

    def outcome(step, version):
        clean = {"tool": "image_export", "ok": True, "target": plate, "args": {}, "defects": [],
                 "measured_plate": plate, "measured_version": version, "measure_scope": "overlap:Hours|Title"}
        item = SimpleNamespace(step_id=step, description="Revise", proposed_goals=[],
                               _revision_before={"plate": plate, "version": v1, "defects": [mark]},
                               node_call_log=[clean])
        return _der_revision_outcome(bridge, "s", item, "t1")

    v2 = bt.run("image_edit", {"object_id": plate, "op": "layer_update", "layer": "Hours", "y": .6}, ctx)["version"]
    kept = outcome("x1", v2)
    assert kept["verdict"] == "better" and "unmarked layers unchanged" in kept["text"], kept
    v3 = bt.run("image_edit", {"object_id": plate, "op": "layer_update", "layer": "Background",
                               "fill": "#0b3d2e"}, ctx)["version"]
    both = outcome("x2", v3)
    assert both["verdict"] == "mixed" and "also changed, not marked: Background" in both["text"], both
    # A mark that names no layer (a page overflow): nothing to compare by layer.
    assert d.named_layers([{"where": {"viewport": "phone"}}]) is None


def test_a_stretched_scene_texture_is_a_defect():
    """Owner 2026-12-15: texture stretch is a scene defect. One texel over 2+ screen pixels is
    plainly soft (medium, it opens a revision); between 1 and 2 it is advice."""
    def render(ppt):
        return {"ok": True, "scene_version": 3, "inspection": {"status": "review_required", "peak": {
            "object_id": "wall", "field": "map", "source": [64, 64], "pixels_per_texel": ppt, "xy": [10, 10]}}}
    soft = d.from_tool("scene_render", {"object_id": "obj:s1"}, render(5.31))
    assert [(x["measure"], x["severity"], x["observed"], x["version"]) for x in soft] == [
        ("texture_stretch", "medium", 5.31, 3)]
    assert soft[0]["where"] == {"object": "wall", "map": "map"}
    assert [x["severity"] for x in d.from_tool("scene_render", {"object_id": "obj:s1"}, render(1.4))] == ["low"]
    assert d.from_tool("scene_render", {"object_id": "obj:s1"}, render(0.8)) == []
    assert list(d.open_defects([_call("scene_render", render(5.31), plate="obj:s1")])) == ["obj:s1"]


def test_a_revision_that_edited_nothing_and_measured_nothing_leaves_every_mark_open(tmp_path, monkeypatch):
    """Live iris-501 (2026-12-15): the revision step for a stretched scene texture explored files,
    made no edit, never re-rendered and closed; the outcome said "not measured again" (unknown)
    and the reply said "No open issues". No new version means no edit, so every mark is still
    open - measured again or not. A step that measured nothing reads the plate's real head: an
    edit it made without measuring stays "unmeasured"."""
    from backend.agent.kernel.der.node import _der_revision_outcome
    from backend.workspace import board_service as bs, board_tools as bt

    monkeypatch.setattr(bs, "_service", bs.BoardService(base_dir=tmp_path))
    ctx = bt.BoardToolContext(project_id="shop", turn_id="t1")
    made = bt.run("image_edit", {"op": "create", "title": "Sign", "size": [320, 200]}, ctx)
    plate, v0 = made["address"], made["version"]
    mark = {"plate": plate, "version": v0, "tool": "scene_render", "where": {"object": "sign", "map": "image"},
            "measure": "texture_stretch", "observed": 3.4, "expected": 1, "severity": "medium"}
    before = {"plate": plate, "version": v0, "defects": [mark]}
    out = d.revision_outcome(plate, before, [], False, v0)
    assert out["verdict"] == "unchanged" and "still open" in out["text"], out
    bridge = SimpleNamespace(_session_project_ids={"s": "shop"}, _session_projects={})
    item = SimpleNamespace(step_id="x3", description="Revise", proposed_goals=[], _revision_before=before,
                           node_call_log=[{"tool": "run_command", "ok": True, "args": {"command": "ls"}}])
    assert _der_revision_outcome(bridge, "s", item, "t1")["verdict"] == "unchanged"
    assert "still open" in item.node_call_log[-1]["out"]
    # An edit without a re-measurement is not "no edit".
    assert bt.run("image_edit", {"object_id": plate, "layers": [
        {"type": "text", "name": "Title", "text": "OPEN", "x": .1, "y": .3, "w": .8, "h": .25}]}, ctx)["ok"]
    item2 = SimpleNamespace(step_id="x4", description="Revise", proposed_goals=[], _revision_before=before,
                            node_call_log=[])
    assert _der_revision_outcome(bridge, "s", item2, "t1")["verdict"] == "unmeasured"


class _ReplyKernel:
    """The few kernel parts the success synthesis reads (a stand-in, module level)."""

    conversation_id = "conv"

    def __init__(self, replies, contract=None):
        self.replies, self.seen = list(replies), []
        if contract is not None:
            self._goal_contract_state = contract

    def _der_node_record_evidence(self, ci):
        return str(getattr(ci, "result", "") or "")

    def _synthesize_response(self, task, step_results):
        self.seen.append([dict(r) for r in step_results])
        return self.replies.pop(0) if self.replies else ""


def _synthesize(kernel, completed, queue):
    from backend.agent.kernel.der.report import DerReportMixin

    plan = SimpleNamespace(original_task="Add the text Open daily below the sign, then render a still")
    return DerReportMixin._der_synthesize_success_outcome(kernel, plan, completed, queue, "sess")


def test_an_unfinished_revision_step_still_tells_the_reply_its_marks():
    """Live iris-501: x3 (the revision) closed without settling, so only s1/s2 reached the reply
    and it said "No open issues" while the texture stretch stayed open. The revision outcome of
    a step that did not finish is evidence too, marked as not successful."""
    s1 = SimpleNamespace(step_id="s1", description="Add the caption", result="caption added, v7")
    x3 = SimpleNamespace(step_id="x3", description="Revise obj:s (round 1 of 2)", result="", node_call_log=[
        {"tool": "revision", "auto": True, "ok": False,
         "out": "revision obj:s@v7 -> obj:s@v7: unchanged. texture_stretch (object=sign, map=image): "
                "still open, v7 observed 3.4; no edit made"}])
    kernel = _ReplyKernel(["Done - the caption is below the sign and the still is rendered at 0.5 s."])
    _synthesize(kernel, [s1], SimpleNamespace(items=[s1, x3], failed_ids=["x3"]))
    rows = kernel.seen[0]
    rev = [r for r in rows if r["tool"] == "revision"]
    assert rev and rev[0]["success"] is False and "still open" in rev[0]["result"], rows


def test_a_second_write_that_still_claims_a_gap_does_not_replace_the_first():
    """Live iris-499: every asked fact had evidence; the first draft said "Done - ... changed to
    dark green" with one "not returned" clause, so it was written again - and the second draft
    ("the results do **not** confirm") reached the user. Emphasis marks hid its gap claim from
    the check, and the second write replaced the first without being checked."""
    from backend.agent.kernel.der.report import _claims_missing

    assert _claims_missing("The results do **not** confirm that its background was made dark green.")
    first = ("Done - the Background layer is now dark green #0e3b2a and the poster was re-exported. "
             "The canvas bg value was not returned.")
    second = "I found the poster, but the results do **not** confirm that its background was made dark green."
    contract = {"C": 1.0, "contract": SimpleNamespace(required=["background dark green"])}
    s1 = SimpleNamespace(step_id="s1", description="Recolor the poster", result="l1 fill #0e3b2a")
    kernel = _ReplyKernel([first, second], contract)
    out = _synthesize(kernel, [s1], SimpleNamespace(items=[s1], failed_ids=[]))
    assert len(kernel.seen) == 2, "the gap claim earns one more write"
    assert out.startswith("Done - the Background layer is now dark green"), out


def _soft_render(ppt=5.31, source=(64, 64)):
    return {"ok": True, "scene_version": 3, "inspection": {"status": "review_required", "peak": {
        "object_id": "sign", "field": "map", "source": list(source), "pixels_per_texel": ppt, "xy": [10, 10]}}}


def test_a_texture_no_edit_can_sharpen_is_reported_with_the_size_and_never_revised():
    """Owner 2026-12-15: report it. iris-501/502: the revision for a 32x32 sign texture explored
    files, made no edit and closed - no scene edit adds detail a small picture lacks. The mark
    names the source size that would be sharp and opens no revision round."""
    from backend.agent.kernel.der.node import _der_propose_revision

    mark = d.from_tool("scene_render", {"object_id": "obj:s1"}, _soft_render())[0]
    assert mark["needs"] == "a source image of at least 340x340 px (now 64x64)", mark
    item = SimpleNamespace(step_id="s1", description="Add a caption", proposed_goals=[],
                           node_call_log=[_call("scene_render", _soft_render(), plate="obj:s1")])
    assert _der_propose_revision(item, None) == [], "a user mark opens no revision"
    marks = d.final_marks([item.node_call_log, item.node_call_log])
    assert len(marks) == 1 and "340x340" in marks[0]["say"] and "sign" in marks[0]["say"], marks


def test_every_final_reply_names_a_mark_only_the_user_can_resolve():
    """iris-501/502: both scene replies said the work was done with no open issue while the
    texture stretch stayed open. The writer gets the mark as evidence, and a reply that still
    leaves it out gets one plain sentence appended; a reply that names it is left alone."""
    from backend.agent.kernel.der.report import _with_open_marks

    s1 = SimpleNamespace(step_id="s1", description="Add the caption and render", result="caption added, v3",
                         node_call_log=[_call("scene_render", _soft_render(), plate="obj:s1")])
    queue = SimpleNamespace(items=[s1], failed_ids=[])
    out = _with_open_marks("Done - the caption is below the sign. No open issues.", [s1], queue)
    assert out.count("Still open:") == 1 and "340x340" in out, out
    named = "Done. The sign picture is soft; send one of at least 340 x 340 px."
    assert _with_open_marks(named, [s1], queue) == named
    kernel = _ReplyKernel(["Done - the caption is below the sign and the still is rendered at 0.5 s."])
    reply = _synthesize(kernel, [s1], queue)
    rows = [r for r in kernel.seen[0] if r["tool"] == "open_mark"]
    assert rows and "340x340" in rows[0]["result"] and rows[0]["success"] is False, kernel.seen[0]
    assert reply.startswith("Done - the caption")


def test_a_mark_the_engine_left_open_is_named_and_a_later_fix_closes_it():
    """Live iris-504 (2026-12-15): s2 measured Title/Hours overlapping, the revision x3 failed on a
    provider rate limit and made no edit, and the reply said only "Done". Every serious mark still
    open at the end is named - not only the ones the user must resolve. The steps' logs are read
    together in plan order: a mark a later step re-measured clean is not reported."""
    from backend.agent.kernel.der.report import _with_open_marks

    plate = "obj:poster"
    mark = {"plate": plate, "version": 7, "tool": "image_export", "where": {"layers": ["Title", "Hours"]},
            "measure": "overlap_pixels", "observed": 516, "expected": 0, "severity": "medium"}

    def export(defects):
        return {"tool": "image_export", "ok": True, "target": plate, "args": {}, "measured_plate": plate,
                "measure_scope": "overlap:Hours|Title", "defects": defects}

    s2 = SimpleNamespace(step_id="s2", description="Make the background dark green", result="done",
                         node_call_log=[export([mark])])
    x3 = SimpleNamespace(step_id="x3", description="Revise obj:poster (round 1 of 2)", result="",
                         node_call_log=[])
    queue = SimpleNamespace(items=[s2, x3], failed_ids=["x3"])
    out = _with_open_marks("Done - the background is now dark green.", [s2], queue)
    assert "Title and Hours still overlap (516 shared pixels)" in out, out
    x3.node_call_log = [export([])]                      # the revision re-measured it clean
    assert _with_open_marks("Done - the background is now dark green.", [s2], queue) == \
        "Done - the background is now dark green."


def test_the_reply_reads_each_edited_plate_from_the_board_not_from_a_step_story(tmp_path, monkeypatch):
    """Live iris-505 (2026-12-15): sub-step s2_s0 made the poster green (v3); the winning sub-step
    s2_s0_s0 only saw "unchanged result", the evidence carried the winner alone, and the reply
    said the change could not be confirmed - while every exported pixel was dark green. The reply
    writer gets each edited plate's FINAL saved state from the board, whatever a step reported."""
    from backend.workspace import board_service as bs, board_tools as bt

    monkeypatch.setattr(bs, "_service", bs.BoardService(base_dir=tmp_path))
    ctx = bt.BoardToolContext(project_id="shop", turn_id="t1", session_id="sess")
    plate = bt.run("image_edit", {"op": "create", "title": "Poster", "size": [480, 300]}, ctx)["address"]
    assert bt.run("image_edit", {"object_id": plate, "layers": [
        {"type": "shape", "name": "Background", "shape": "rect", "fill": "#0e3b2a",
         "x": .5, "y": .5, "w": 1, "h": 1}]}, ctx)["ok"]
    edit = {"tool": "image_edit", "ok": True, "target": plate, "args": {"object_id": plate}}
    maker = SimpleNamespace(step_id="s2_s0", description="Recolor", result="", node_call_log=[edit])
    winner = SimpleNamespace(step_id="s2_s0_s0", description="Recolor", node_call_log=[dict(edit)],
                             result="image_edit: unchanged result (nothing new saved)")
    kernel = _ReplyKernel(["Done - the background is dark green."])
    kernel._tool_bridge = SimpleNamespace(_session_project_ids={"sess": "shop"})
    _synthesize(kernel, [winner], SimpleNamespace(items=[maker, winner], failed_ids=[]))
    rows = [r for r in kernel.seen[0] if r["tool"] == "board_state"]
    assert len(rows) == 1 and "#0e3b2a" in rows[0]["result"] and "Background" in rows[0]["result"], kernel.seen[0]


def test_a_scene_plate_state_lists_its_objects_and_carries_no_instruction_text(tmp_path, monkeypatch):
    """Live iris-507 (Inkling, 2026-12-15): scene plates are kind "model3d", so the state row had
    no objects; and its instruction sentence ("outranks any step's own report") was quoted to the
    user and made the reply doubt a still that was rendered. The row is the plain saved state."""
    from backend.agent.kernel.der.report import _der_plate_states
    from backend.workspace import board_service as bs, board_tools as bt

    monkeypatch.setattr(bs, "_service", bs.BoardService(base_dir=tmp_path))
    ctx = bt.BoardToolContext(project_id="shop", turn_id="t1", session_id="sess")
    made = bt.run("board_add", {"kind": "model3d", "title": "Sign scene",
                                "body": '{"objects": [{"id": "caption", "shape": "text", "text": "Open daily",'
                                        ' "position": [0, -0.4, 0]}]}'}, ctx)
    assert made.get("ok"), made
    plate = made["address"]
    step = SimpleNamespace(step_id="s1", node_call_log=[{"tool": "board_add", "ok": True, "target": plate,
                                                        "args": {"object_id": plate}}])
    rows = _der_plate_states(SimpleNamespace(_session_project_ids={"sess": "shop"}), "sess", [step],
                             SimpleNamespace(items=[step]))
    assert len(rows) == 1 and "Open daily" in rows[0] and "outranks" not in rows[0], rows


def test_a_good_render_does_not_call_itself_unreviewed(tmp_path, monkeypatch):
    """Live iris-503 and iris-508 (2026-12-15): scene_render returned the constant status
    "review_required" on every render, and both replies quoted it as a doubt ("not confirmed as
    final") over a good still. The status says whether the checks ran: "complete", or "incomplete"
    when one could not."""
    from PIL import Image
    from backend.workspace import board_service as bs, board_tools as bt, scene_tools

    monkeypatch.setattr(bs, "_service", bs.BoardService(base_dir=tmp_path))
    ctx = bt.BoardToolContext(project_id="shop", turn_id="t1", session_id="sess")
    made = bt.run("scene_edit", {"op": "create", "title": "Sign", "size": "960x540", "seconds": 1,
                                  "objects": [{"id": "sign", "shape": "plane", "size": [4, 2]}]}, ctx)
    assert made.get("ok"), made
    scene = made["address"]

    def shot(seen):
        async def still(page, at, out, size, transparent):
            Image.new("RGB", size, "#224466").save(out)
            return dict(seen)
        monkeypatch.setattr(scene_tools, "_still", still)
        return bt.run("scene_render", {"object_id": scene, "still_at": 0.5}, ctx)

    good = shot({"time": 0.5})
    assert good["ok"] and good["inspection"]["status"] == "complete", good
    assert d.from_tool("scene_render", {"object_id": scene}, good) == []
    blind = shot({"unavailable": "no depth buffer"})
    assert blind["inspection"]["status"] == "incomplete", blind
    assert [m["measure"] for m in d.from_tool("scene_render", {"object_id": scene}, blind)] == ["inspection"]


def test_the_reply_knows_which_exported_file_holds_the_final_version(tmp_path, monkeypatch):
    """Live iris-509 (2026-12-15): the first export (v6) had the title on the frame edge, the
    revision fixed it and exported v7 to a second file (an export never overwrites), and the
    reply sent the user to the v6 file. The board row names the file of the final version, and
    says so when the last export is older than the last change."""
    from backend.agent.kernel.der.report import _der_plate_states
    from backend.workspace import board_service as bs, board_tools as bt

    monkeypatch.setattr(bs, "_service", bs.BoardService(base_dir=tmp_path))
    monkeypatch.setenv("IRIS_IMAGE_EXPORT_DIR", str(tmp_path / "out"))
    (tmp_path / "out").mkdir()
    ctx = bt.BoardToolContext(project_id="shop", turn_id="t1", session_id="sess")
    plate = bt.run("image_edit", {"op": "create", "title": "Poster", "size": [480, 300]}, ctx)["address"]
    step = SimpleNamespace(step_id="s1", node_call_log=[
        {"tool": "image_edit", "ok": True, "target": plate, "args": {"object_id": plate}}])

    def row():
        return _der_plate_states(SimpleNamespace(_session_project_ids={"sess": "shop"}), "sess", [step],
                                 SimpleNamespace(items=[step]))[0]

    def export(name, version):
        bs.get_board_service().upsert(
            "shop", object_id=bt._oid(plate, ctx) + "-render", kind="image", title="Poster (render)", by="agent",
            blob={**bs.get_board_service().put_blob("shop", name.encode(), "image/png"), "name": name},
            meta={"path": str(tmp_path / "out" / name), "from_version": version})

    def edit(fill):
        return bt.run("image_edit", {"object_id": plate, "layers": [
            {"type": "shape", "name": "Background", "shape": "rect", "fill": fill,
             "x": .5, "y": .5, "w": 1, "h": 1}]}, ctx)["version"]

    assert "exported file" not in row()
    v1 = edit("#224466")
    export("Poster.png", v1)
    v2 = edit("#0e3b2a")
    assert f'"Poster.png" is from v{v1}, before the last change' in row(), row()
    export("Poster 2026-12-15 121056.png", v2)
    assert f'the exported file of v{v2} is "Poster 2026-12-15 121056.png"' in row() and '"Poster.png"' not in row(), row()


def test_the_reply_writer_asks_a_local_model_for_no_long_thinking():
    """Live iris-494 and iris-511 (Inkling, 2026-12-15): the reply call sent no thinking choice, the
    template default spent 3,000 tokens of hidden reasoning, the 120 s deadline passed and the user
    got the raw step dump over finished work. Every write asks for the same bounded thinking a node
    call gets, the retry after an empty answer too."""
    from backend.agent.agent_kernel import AgentKernel
    from backend.agent.agent_kernel import TaskContext

    calls = []

    class Router:
        last_usage = None

        def health_check_provider(self, role):
            return {"ok": True}

        def generate(self, role, messages, **kw):
            calls.append(kw)
            return ("" if len(calls) == 1 else "The caption is on the last second.", "", [])

    k = object.__new__(AgentKernel)
    k._router, k._model_router, k.conversation_id = Router(), None, None
    k._accrue_tokens = lambda *a, **kw: None
    k.response_max_tokens = lambda: 8192
    task = TaskContext(task_id="t", user_message="Add the caption", session_id="s", conversation_history=[],
                       plan={"original_task": "Add the caption"}, step_results=[])
    assert k._synthesize_response(task, []) == "The caption is on the last second."
    assert len(calls) == 2 and all(c.get("thinking") is False and c["call_kind"] == "synth" for c in calls), calls


@pytest.mark.parametrize("proposer", ["s2", "s2_s0"])
def test_the_final_export_waits_for_the_revision_of_the_step_it_builds_on(proposer):
    """Live iris-511 and iris-512 (Inkling video, 2026-12-15): s2 added the caption and measured a
    title on the frame edge; the revision and the planned "Export the edited video" started
    together, so the last file held the version BEFORE the fix (v11 of v12, v6 of v8). A planned
    step that builds on the revised step waits until the revision settles - done or failed. An
    unrelated step does not wait."""
    from backend.agent.der_loop import DirectorQueue, QueueItem
    from backend.agent.kernel.der.run import der_expand_graph

    def step(sid, deps=()):
        return QueueItem(step_id=sid, step_number=0, description=f"goal {sid} of the work", depends_on=list(deps))

    items = [step("s2"), step("s3", ["s2"]), step("other")]
    if proposer != "s2":
        items.append(step(proposer))
    q = DirectorQueue(objective="caption and export", items=items)
    for sid in {"s2", proposer}:
        q.mark_complete(sid)
    kernel = SimpleNamespace(conversation_id="t", _current_turn_id="turn-1", _der_card_terminal_emitted=set(),
                             _der_expansion_count=0)
    new, = der_expand_graph(kernel, q, [{"goal": "Revise obj:x (round 1 of 2): 1 defect(s) measured on v6",
                                         "after": "this", "revision": {"plate": "obj:x", "version": 6}}],
                            proposer=proposer)
    assert {i.step_id for i in q.all_ready_items()} == {new, "other"}
    q.mark_failed(new)
    assert "s3" in {i.step_id for i in q.all_ready_items()}, "a failed revision must not block the export"


def test_letters_that_reach_into_each_other_collide_even_with_few_shared_pixels():
    """Live iris-523 (2026-12-15): the last round moved "Opens at 8 pm" onto "NIGHT DESK". They shared
    105 pixels, 0.97 % of the smaller text, so no mark was opened and the reply called it fixed."""
    from backend.workspace.media.imagecomp import _ink_depth

    def lap(pixels, depth):
        return {"ok": True, "export_pixels": {"status": "changed", "to_design": 5}, "overlap": {
            "layers": ["Title", "Hours"], "front": "Hours", "pixels": pixels, "bounds_xyxy": [164, 396, 490, 404],
            "layer_pixels": [10893, 10849], "depth": depth}}

    def severity(raw):
        return [x["severity"] for x in d.from_tool("image_export", {"object_id": "obj:p"}, raw)]

    assert severity(lap(105, .212)) == severity(lap(65, .096)) == ["medium"]
    assert severity(lap(5, .01)) == ["low"] and severity(lap(0, .3)) == []
    line = d.final_marks([[_call("image_export", lap(105, .212), plate="obj:p")]])[0]
    assert line["say"] == "Title and Hours still overlap (105 shared pixels)."
    # Depth is the SMALLER reach: side by side with touching edges is a touch, stacked lines are not.
    assert _ink_depth((0, 0, 400, 50), (398, 0, 700, 50)) == .04
    assert _ink_depth((0, 0, 400, 50), (20, 40, 420, 100)) == .2
    assert _ink_depth((0, 0, 400, 50), (0, 60, 400, 110)) == _ink_depth(None, (0, 0, 9, 9)) == 0


def test_a_pair_export_also_measures_cut_text_again():
    """iris-523 x4 fixed the cut text; the engine exported with an overlap pair and the result said
    "unmeasured ... not measured again", which also hid the new collision."""
    cut = {"plate": "obj:p", "version": 4, "tool": "image_export", "where": {"layers": ["Hours"]},
           "measure": "cut_text", "observed": "the left edge cuts 'Opens at 8 pm'", "expected": "", "severity": "medium"}
    hit = {"plate": "obj:p", "version": 5, "tool": "image_export", "where": {"layers": ["Title", "Hours"]},
           "measure": "overlap_pixels", "observed": 105, "expected": 0, "severity": "medium"}
    before, scopes = {"version": 4, "defects": [cut]}, {("image_export", "overlap:Hours|Title")}
    assert d.revision_outcome("obj:p", before, [], True, 5, scopes)["verdict"] == "better"
    out = d.revision_outcome("obj:p", before, [hit], True, 5, scopes)
    assert out["verdict"] == "mixed" and "fixed" in out["text"] and "NEW on v5" in out["text"]
    # Another tool's look still says nothing about it, and a pair is only seen by its own export.
    assert d.revision_outcome("obj:p", before, [], True, 5, {("page_check", "")})["verdict"] == "unmeasured"
    assert d.revision_outcome("obj:p", {"version": 4, "defects": [hit]}, [], True, 5,
                              {("image_export", "")})["verdict"] == "unmeasured"


def test_scene_text_another_object_covers_is_a_defect_with_places_that_show_it(tmp_path):
    """Live iris-508 (Inkling scene, passed on its numbers 2026-12-15, failed by eye): "Open daily" lay in
    the plane of the sign, which covered 79 % of its letters, and the inspection said complete."""
    import asyncio

    from PIL import Image

    from backend.workspace import scene_tools as st
    from backend.workspace.board_tools import BoardToolContext
    from backend.workspace.media import scene3d

    picture = tmp_path / "sign.png"
    Image.new("RGB", (32, 32), "#cc3333").save(picture)

    def look(position, sign=("box", [4, 2.25, .01]), **extra):
        prog = {"scene": 1, "w": 960, "h": 540, "fps": 30, "seconds": 1.0, "background": "#0b0e14",
                "camera": {"fov": 40, "position": [0, 1.6, 6], "target": [0, .4, 0]}, "rigs": [],
                "lights": [{"id": "fill", "type": "hemisphere", "color": "#ffffff", "intensity": 2}],
                "objects": [{"id": "sign", "shape": sign[0], "size": sign[1], "position": [0, 1.2, 0],
                             "material": {"color": "#cc3333"}},
                            {"id": "o1", "shape": "text", "text": "Open daily", "position": position, **extra}]}
        page = st._scene_page(BoardToolContext("t", "t", project_root=str(tmp_path)), prog)
        view = asyncio.run(st._still(page, .5, str(tmp_path / "s.png"), (960, 540)))
        return view["texts"][0], [x for x in d.from_tool("scene_render", {"object_id": "obj:s"}, {
            "ok": True, "scene_version": 3, "inspection": dict(view, status="complete")}) if x["measure"] == "hidden_text"]

    row, marks = look([0, .1, 0])
    assert row["visible"] < .6 and [(m["severity"], m["where"]) for m in marks] == [("medium", {"object": "o1"})]
    assert str(row["clear_at"]) in marks[0]["expected"] and str(row["in_front_at"]) in marks[0]["expected"]
    for place in (row["clear_at"], row["in_front_at"]):   # the cure works when it is followed
        again, none = look(place)
        assert again["visible"] >= .97 and none == [], (place, again)
    assert look([0, 1.2, -2])[0]["visible"] == 0
    # iris-534: every letter shows, but only because the text is drawn last in the sign's own plane.
    plane = ("plane", [4, 2.25])
    flush, found = look([0, 0, 0], plane)
    assert flush["visible"] >= .97 and flush["flush"] and "same plane" in found[0]["observed"]
    for place in (flush["clear_at"], flush["in_front_at"]):
        assert look(place, plane)[1] == [], place
    line = d.final_marks([[{"tool": "scene_render", "target": "obj:s", "defects": marks}]])[0]
    assert line["say"].startswith("In the scene, only") and line["word"] in line["say"]


def _revise(plate, version, marks=1):
    return {"goal": f"Revise {plate} (round 1 of 2): {marks} defect(s) measured on v{version}", "after": "this",
            "revision": {"plate": plate, "version": version}}


def _turn(*ids):
    from backend.agent.der_loop import DirectorQueue, QueueItem

    q = DirectorQueue(objective="green", items=[
        QueueItem(step_id=s, step_number=n, description=f"goal {s} of the work") for n, s in enumerate(ids)])
    return q, SimpleNamespace(conversation_id="t", _current_turn_id="turn-1", _der_card_terminal_emitted=set(),
                              _der_expansion_count=0)


def test_a_step_that_is_tried_again_does_not_leave_its_revision_beside_the_retry():
    """Live iris-521 (Inkling image, 2026-12-15): s2 failed on its time limit after measuring v3. Its
    revision x3 and its retry s2_s0 started together on one plate, then s2_s0 opened x5 beside x3; the
    two refused each other's edits and x5 cost 430 s for nothing."""
    from backend.agent.der_loop import QueueItem
    from backend.agent.kernel.der.run import der_expand_graph

    q, kernel = _turn("s2")
    q.mark_failed("s2")
    x3, = der_expand_graph(kernel, q, [_revise("obj:p", 3)], proposer="s2", proposer_ok=False)
    assert x3 in {i.step_id for i in q.all_ready_items()}, "without a retry the revision runs"
    q.add_item(QueueItem(step_id="s2_s0", step_number=2, description="the retry", is_subloop=True))
    q.hold_split_parent("s2", ["s2_s0"], [])
    assert [i.step_id for i in q.all_ready_items()] == ["s2_s0"]
    # The retry measured the same marks on the same version: the same goal is not a duplicate now.
    q.mark_complete("s2_s0")
    q.settle_split("s2_s0", True)
    new, = der_expand_graph(kernel, q, [_revise("obj:p", 3)], proposer="s2_s0")
    assert [i.step_id for i in q.all_ready_items()] == [new]


def test_one_plate_has_one_open_revision():
    """Two revisions of one plate refuse each other's edits; another plate, and the next round after
    the first has settled, are not held back."""
    from backend.agent.kernel.der.run import der_expand_graph

    q, kernel = _turn("s1", "s2")
    q.mark_complete("s1")
    q.mark_complete("s2")
    first, = der_expand_graph(kernel, q, [_revise("obj:p", 3)], proposer="s1")
    assert der_expand_graph(kernel, q, [_revise("obj:p", 4)], proposer="s2") == []
    assert len(der_expand_graph(kernel, q, [_revise("obj:other", 1)], proposer="s2")) == 1
    q.mark_complete(first)
    assert len(der_expand_graph(kernel, q, [_revise("obj:p", 5)], proposer=first)) == 1


def test_a_revision_goal_with_many_marks_reaches_its_step_whole():
    """2026-12-15: der_expand_graph cut every goal at 600 characters; a revision with two marks
    lost "run video_export again", and later marks never reached the step."""
    from backend.agent.der_loop import DirectorQueue, QueueItem
    from backend.agent.kernel.der.run import der_expand_graph

    marks = [{"plate": "obj:f18b1adb28df", "version": 7, "tool": "video_export", "where": {"area": "safe"},
              "measure": "lint", "observed": f"'Line {i}' touches the left frame edge", "severity": "medium",
              "expected": f"keep text and banners inside 0.08..0.92: layer l{i} fits at x=0.29 (x, y = the CENTRE "
                          f"of its box), or make the bleed deliberate"} for i in range(d.DEFECTS_MAX)]
    goal = d.revision_goal("obj:f18b1adb28df", marks, "Add the captions")
    q = DirectorQueue(objective="captions", items=[QueueItem(step_id="s2", step_number=2, description="Add the captions")])
    q.mark_complete("s2")
    kernel = SimpleNamespace(conversation_id="t", _current_turn_id="turn-1", _der_card_terminal_emitted=set(),
                             _der_expansion_count=0)
    new, = der_expand_graph(kernel, q, [{"goal": goal, "revision": {"plate": "obj:f18b1adb28df", "version": 7}}],
                            proposer="s2")
    assert next(i for i in q.items if i.step_id == new).description == goal


def test_a_page_too_wide_names_the_element_and_the_reason(tmp_path, monkeypatch):
    """Live iris-516 (Inkling page, 2026-12-15): "the page is wider than the screen" named no element;
    the revision guessed six times (545 s) and shrank the heading and the strip text on the way. Real
    browser: the check says which element, how far, and why - and is quiet once that is fixed."""
    from backend.workspace import board_service as bs, board_tools as bt

    monkeypatch.setattr(bs, "_service", bs.BoardService(base_dir=tmp_path))
    ctx = bt.BoardToolContext(project_id="shop", turn_id="t1", session_id="sess")

    def check(head, strip):
        body = ('<!doctype html><html lang="en"><head><title>Night desk</title><meta name="viewport" '
                f'content="width=device-width,initial-scale=1"><style>{head}</style></head><body><h1>Night desk</h1>'
                f'<p>Open daily</p><div class="strip" style="{strip}">Seats by the window</div></body></html>')
        page = bt.run("board_add", {"kind": "page", "title": "Night desk", "body": body}, ctx)["address"]
        raw = bt.run("page_check", {"object_id": page, "sizes": ["phone"]}, ctx)
        if not raw.get("ok"):
            pytest.skip(f"no browser here: {raw.get('error')}")
        return page, raw, d.from_tool("page_check", {"object_id": page}, raw)

    _, raw, marks = check("body{min-width:1400px}", "width:1400px;padding:8px")
    said = marks[0]["expected"]
    assert "body is 1400px wide" in said and "min-width 1400px" in said and "div.strip is 1416px wide" in said, said
    assert "h1" not in said and "div.strip" in raw["output"], raw["output"]
    _, _, marks = check("", "width:100%;padding:8px")       # v4 of the live page
    assert "div.strip" in marks[0]["expected"] and "border-box fits it and keeps the padding" in marks[0]["expected"], marks   # iris-517 deleted it
    page, _, marks = check("", "width:100%;padding:8px;box-sizing:border-box")
    assert not [m for m in marks if m["measure"] == "horizontal_overflow"], marks

    from backend.agent.kernel.der.report import _der_plate_states
    step = SimpleNamespace(step_id="s1", node_call_log=[{"tool": "page_edit", "ok": True, "target": page,
                                                        "args": {"object_id": page}}])
    row, = _der_plate_states(SimpleNamespace(_session_project_ids={"sess": "shop"}), "sess", [step],
                             SimpleNamespace(items=[step]))
    assert "Night desk | Open daily | Seats by the window" in row, "the reply writer reads the page's words"


@pytest.fixture()
def poster(tmp_path, monkeypatch):
    """The T17 poster: a full-size Background layer, the title's box centred near the left edge."""
    from backend.workspace import board_service as bs, board_tools as bt

    monkeypatch.setattr(bs, "_service", bs.BoardService(base_dir=tmp_path))
    monkeypatch.setenv("IRIS_IMAGE_EXPORT_DIR", str(tmp_path / "out"))
    (tmp_path / "out").mkdir()
    ctx = bt.BoardToolContext(project_id="shop", turn_id="t1", session_id="sess")
    plate = bt.run("image_edit", {"op": "create", "title": "Night desk poster", "size": [1080, 1350]}, ctx)["address"]

    def edit(**kw):
        return bt.run("image_edit", {"object_id": plate, **kw}, ctx)

    assert edit(layers=[
        {"type": "shape", "shape": "rect", "name": "Background", "x": .5, "y": .5, "w": 1, "h": 1, "fill": "#2a2a2a"},
        {"type": "text", "name": "Title", "text": "NIGHT DESK", "x": .08, "y": .30, "w": .84, "h": .14}])["ok"]
    return SimpleNamespace(plate=plate, edit=edit, export=lambda: bt.run("image_export", {"object_id": plate}, ctx))


def test_a_canvas_colour_no_one_can_see_is_refused_with_the_edit_that_shows(poster):
    """Live iris-518 (Inkling, 2026-12-15): "make the background dark green" set the canvas colour under
    a full-size grey layer; the poster stayed grey and the reply said it is dark green. The tool says
    nothing would change and gives the call that does; the board row tells the reply writer too."""
    from backend.agent.kernel.der.report import _der_plate_states

    out = poster.edit(op="settings", bg="#0d3b1e")
    assert not out["ok"] and "layer_update layer=l1 fill='#0d3b1e'" in out["error"], out
    wrong = poster.edit(op="layer_update", layer="l1", style={"background": "#0d3b1e"})
    assert not wrong["ok"] and "fill='#0d3b1e'" in wrong["error"], wrong
    step = SimpleNamespace(step_id="s1", node_call_log=[{"tool": "image_edit", "ok": True, "target": poster.plate,
                                                        "args": {"object_id": poster.plate}}])
    row, = _der_plate_states(SimpleNamespace(_session_project_ids={"sess": "shop"}), "sess", [step],
                             SimpleNamespace(items=[step]))
    assert "bg_not_visible" in row and "covers the whole canvas with #2a2a2a" in row, row
    assert poster.edit(op="layer_update", layer="l1", fill="#0d3b1e")["ok"]
    assert poster.edit(op="layer_update", layer="l1", w=.5)["ok"]
    assert poster.edit(op="settings", bg="#224466")["ok"], "a canvas that shows may be painted"


def test_text_the_picture_edge_cuts_is_a_defect_with_the_position_that_fits(poster):
    """Found by eye in iris-518: every T17 poster showed "K" of "NIGHT DESK" and nothing said so."""
    import re

    raw = poster.export()
    if not raw.get("ok"):
        pytest.skip(f"no renderer here: {raw.get('error')}")
    first = d.from_tool("image_export", {"object_id": poster.plate}, raw)
    mark, = [m for m in first if m["measure"] == "cut_text"]
    assert mark["severity"] == "medium" and "left edge cuts 'NIGHT DESK'" in mark["observed"], mark
    assert d.revision_goal(poster.plate, [mark], "Make the background green")
    x = float(re.search(r"fits at x=([0-9.]+)", mark["expected"]).group(1))
    assert poster.edit(op="layer_update", layer="l2", x=x)["ok"]
    clean = d.from_tool("image_export", {"object_id": poster.plate}, poster.export())
    assert not [m for m in clean if m["measure"] == "cut_text"], clean
    pair = {"tool": "image_export", "ok": True, "target": poster.plate, "args": {}, "defects": first,
            "measure_scope": "overlap:Hours|Title"}
    whole = {**pair, "defects": clean, "measure_scope": ""}
    assert not [m for m in d.open_defects([pair, whole]).get(poster.plate, []) if m["measure"] == "cut_text"]
