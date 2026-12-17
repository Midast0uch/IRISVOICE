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
from types import SimpleNamespace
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


PAGE = ('<main><h1>Night desk</h1><p>Desk opens at 8 pm.</p><button id="reserve">Reserve</button>'
        '<output id="notice">Available</output></main><script>n.textContent="Waitlisted"</script>')


def test_keep_allows_only_the_visible_text_the_request_names():
    """A "keep" clause protects visible text, but text the user asked for literally is
    the requested change. Without this, the rollback would undo a correct fix."""
    from backend.agent.node_executor import unrequested_text_change as extra

    task = 'Make the button say Book now and show Seat reserved. Keep the opening hours unchanged.'
    script_only = PAGE.replace("Waitlisted", "Seat reserved")
    assert extra(PAGE, script_only, task) == [], "script text is not visible text"
    asked = PAGE.replace(">Reserve<", ">Book now<")
    assert extra(PAGE, asked, task) == []
    hours = asked.replace("8 pm", "9 pm")
    assert extra(PAGE, hours, task) == ["9"], "an unrequested visible change is named"
    removed = PAGE.replace("<p>Desk opens at 8 pm.</p>", "")
    assert extra(PAGE, removed, task), "a removal is never requested by omission"


def test_a_correction_routes_to_repair_whatever_its_word_order():
    """Live iris-455-label (2026-12-14): "On my Night desk Workspace page, rename the Reserve
    button ..." went down the creative direction path (66.8 s) with no repair checker,
    because the verb had to open the sentence and "rename" was not a repair verb."""
    from backend.agent.node_executor import workspace_output

    label = ("On my Night desk Workspace page, rename the Reserve button to Book now and make clicking it "
             "show Seat reserved instead of Waitlisted. Keep the opening hours unchanged. Check it on phone and desktop.")
    assert workspace_output("", (), label) == "repair"
    for known in (TASK,
                  "Fix the Reserve button on my Night desk Workspace page. It should show Seat reserved.",
                  "Change the audio mix on my Studio ident Workspace video to -18 LUFS.",
                  "Change the water in my Pelagia illustration on the Workspace board from blue to deep violet."):
        assert workspace_output("", (), known) == "repair", known
    assert workspace_output("", (), "On my Workspace board, make a new poster about tea. Export the PNG.") != "repair"


def test_a_requested_label_is_measured_not_assumed():
    """Live iris-456-label: the click showed Seat reserved, the button said "Book" for the
    requested "Book now", and the turn still reported Verified. A literal label the request
    names must be on the page with whole words."""
    from backend.agent.node_executor import requested_labels, visible_words
    import re

    task = ("On my Night desk Workspace page, rename the Reserve button to Book now and make clicking it "
            "show Seat reserved instead of Waitlisted. Keep the opening hours unchanged.")
    assert requested_labels(task) == ["Book now"]
    assert requested_labels("Retitle the poster to “Blue Hour”.") == ["Blue Hour"]
    assert requested_labels(TASK) == [], "a recolor names no label"

    def shows(html, label):
        return bool(re.search(r"(?<!\w)" + re.escape(label) + r"(?!\w)", visible_words(html), re.I))

    assert not shows(PAGE.replace(">Reserve<", ">Book<"), "Book now")
    assert shows(PAGE.replace(">Reserve<", ">Book now<"), "Book now")


def test_a_request_the_check_cannot_measure_is_unverified_not_refuted(svc):
    """Two named layers exceed the one-layer recolor check. Correct work there must not be
    rolled back as a regression; the reply names what stays unverified."""
    oid = _poster()
    task = "Recolor the Wall layer to orange and the Caption layer to black in my Pavilion poster. Export the PNG."
    repair = WorkspaceRepair(task, "shop")
    _agent(repair, "image_edit", {"object_id": oid, "op": "layer_update", "layer": "Wall", "fill": "#ff8c00"})
    _agent(repair, "image_export", {"object_id": oid})
    assert repair.refuted == 0, "half of a two-layer request is not a regression"
    assert not repair.stalled, "Caption is still to do: the step must not end yet"
    # A text layer's color lives in style.color (live iris-458 refuted exactly this edit).
    _agent(repair, "image_edit", {"object_id": oid, "op": "layer_update", "layer": "Caption",
                                  "style": {"color": "#000000"}})
    _agent(repair, "image_export", {"object_id": oid})
    assert not repair.current() and repair.refuted == 0
    assert "Wall" in repair.hint and "Caption" in repair.hint and "unverified" in repair.hint
    note = repair.settle()
    assert "restored" not in note and _head(svc, oid) == repair.edited
    assert repair.stalled, "more edits cannot make it measurable, so the step ends"


def test_an_unclear_repair_target_is_answered_before_any_plan():
    """Performance (live iris-454-ambig): 38.7 s of a 42.9 s turn went to planning steps
    that could not edit anything. The checker decides an unclear target first."""
    from backend.tests._kernel_source import kernel_function_source

    src = kernel_function_source("process_text_message")
    assert 0 <= src.index("WorkspaceRepair(") < src.index("self._plan_task("), \
        "the unclear-target answer must come before the planner call"


def test_a_repair_node_closes_without_a_self_summary():
    """Performance (live iris-460/462): the closing self-summary took 35-74 s and the repair
    checker owns both the verdict and the reply, so a repair node returns before it."""
    import inspect

    from backend.agent import node_executor as ne

    src = inspect.getsource(ne.run_node)
    assert src.index("repair closed without summary") < src.index("Stop here:")


def test_a_workspace_change_is_covered_by_a_board_write_not_a_read():
    """Live iris-464 (2026-12-14): a board_read whose output named "Promo" and "Pavilion"
    covered the whole request, C read 1.0, the turn ended ok with nothing made, and the
    agent's honest "not done" reply was rewritten. A Workspace change needs a board write."""
    from backend.agent.goal_contract import Contract, mark_coverage

    fact = ("In my Promo video on the Workspace board, add the Caption layer of my Pavilion poster "
            "as a 3 second shot.")
    contract = Contract(required=(fact,))
    read = ("Read the board.\nActions:\n- board_read Promo video Pavilion poster -> ok\n"
            "- board_open obj:abc -> ok\nOutput: Promo (video) Pavilion (image) Caption layer")
    assert mark_coverage(contract, ["UNVERIFIED"], [read]).C == 0.0
    assert mark_coverage(contract, ["VERIFIED"], [read]).C == 0.0
    peek = read + "\n- video_edit obj:abc (read) -> ok"
    assert mark_coverage(contract, ["VERIFIED"], [peek]).C == 0.0, "a read op of a write tool is no change"
    wrote = read + "\n- video_edit obj:abc -> ok"
    assert mark_coverage(contract, ["UNVERIFIED"], [wrote]).C == 1.0
    assert mark_coverage(contract, ["FAILED"], [wrote]).C == 0.0


def test_a_verified_mix_repair_still_tells_a_serious_mark_it_did_not_change(svc, tmp_path):
    """Live iris-493 (T17 video gate): the mix repair verified (-18 LUFS, only the mix changed)
    but the same export measured the title past the left safe edge - a reading defect - and
    the reply said nothing. A repair does not revise it (only what was asked changes); it
    tells it."""
    from PIL import Image

    ctx = bt.BoardToolContext(project_id="shop", turn_id="setup", project_root=str(tmp_path))
    Image.new("RGB", (640, 360), "#1b293b").save(tmp_path / "record.png")
    clip = bt.run("video_import", {"path": "record.png"}, ctx)
    if not clip.get("ok"):
        pytest.skip(f"no media tools here: {clip.get('error')}")
    tone = bt.run("video_sound", {"kind": "chime", "seconds": 2}, ctx)["media"]
    oid = bt.run("video_edit", {"op": "create", "size": "640x360", "title": "Studio ident"}, ctx)["address"]
    bt.run("video_edit", {"object_id": oid, "op": "add", "clip": clip["media"], "seconds": 4}, ctx)
    bt.run("video_edit", {"object_id": oid, "op": "audio_add", "src": tone, "at": .25, "gain_db": -8}, ctx)
    bt.run("video_edit", {"object_id": oid, "op": "layer_add", "type": "text", "text": "Studio ident",
                          "at": 0, "length": 4, "x": .15, "y": .5, "w": .4, "h": .15}, ctx)
    bt.run("video_edit", {"object_id": oid, "op": "settings", "lufs": -24}, ctx)
    assert bt.run("video_export", {"object_id": oid}, ctx)["ok"]
    repair = WorkspaceRepair("Change the audio mix on my Studio ident video on the Workspace board "
                             "to -18 LUFS, then export it.", "shop")
    assert repair.target == oid
    turn = bt.BoardToolContext(project_id="shop", turn_id="turn", project_root=str(tmp_path))
    for name, params in (("video_edit", {"object_id": oid, "op": "settings", "lufs": -18}),
                         ("video_export", {"object_id": oid})):
        repair.observe(name, params, bt.run(name, params, turn))
    assert repair.current(), repair.hint
    assert "Only the mix settings changed" in repair.hint
    assert "Also measured, not changed" in repair.hint and "safe" in repair.hint, repair.hint


def test_one_new_still_is_drawn_whole_and_everything_else_keeps_its_plan():
    """2026-12-15: a poster was planned as a film. 0 of 3 DeepSeek posters were finished in 25 min, while the
    same model asked once finished 3 of 3. The one-image route existed, but opened only for a request that
    said "code" and "PNG", and closed when it said "reference"."""
    from backend.agent.kernel.der.run import der_turn_elapsed
    from backend.agent.node_executor import workspace_output

    for goal in ("Design a finished poster for Night desk, a late-night reading room, on the Workspace board. Size "
                 "1080 x 1350. The Reference poster plate on the board shows the craft I want: open it.",
                 "Make a poster for my tea shop on the Workspace board.",
                 "Make my tea shop a new poster on the Workspace board.",
                 "On the board, design a logo for Night desk.",
                 "Can you draw an illustration of a fox on the board?"):
        assert workspace_output("", (), goal) == "code_image", goal
    for goal in ("Make the background of my Night desk poster on the Workspace board dark green.",
                 "Draw a red line on my poster on the board.",
                 "Make a promo video on the Workspace board about our tea shop.",
                 "Create three posters on the board.",
                 "Create a landing page with a banner on the board.",
                 "Design a poster and an animation on the board.",
                 "Add a poster to my video on the board.",
                 "Use the attached photo to make a poster on the board."):
        assert workspace_output("", (), goal) != "code_image", goal
    part = "Make a poster image plate on the board"
    assert workspace_output("blueprint", ("image_edit",), part) == "asset"      # a film's part keeps its route

    # A program that is still being written is progress; the turn backstop still holds.
    import time
    now = time.perf_counter()
    kernel = SimpleNamespace(_der_last_progress=now - 700, _der_drawing=1)
    assert der_turn_elapsed(kernel, now - 700) == 0.0
    assert der_turn_elapsed(kernel, now - 4000) >= 3600
    kernel._der_drawing = 0
    assert der_turn_elapsed(kernel, now - 700) >= 600


def test_one_new_3d_scene_is_one_step_and_a_moving_one_keeps_its_plan():
    """iris-544 (2026-12-16): a table with three books was planned as a film - 1,500 s, 27 versions, no reply."""
    from backend.agent.node_executor import workspace_output

    for goal in ("Create a 3D scene on the Workspace board called Reading corner: a wooden table with a stack of "
                 "three books and a glass of water, in front of a brick wall. Render a still at 0.5 s.",
                 "Can you make a small 3D diorama of a harbour on the board?",
                 "On my board, create a cozy 3d render of a desk lamp."):
        assert workspace_output("", (), goal) == "scene_still", goal
    for goal in ("Create a 3D scene on the board and spin it for 6 seconds.",
                 "Create a 3D scene for my promo video on the Workspace board.",
                 "Create three 3D scenes on the board.",
                 "Add the text Open daily below the sign in my Night desk sign scene on the Workspace board, then "
                 "render a still at 0.5 s.",
                 "Create a 3D scene of a chair."):
        assert workspace_output("", (), goal) != "scene_still", goal
    assert workspace_output("blueprint", ("scene_render",), "Create a 3D scene on the board") == "asset"


def test_a_scene_step_ends_only_on_a_still_of_its_latest_version():
    import json

    from backend.agent.node_executor import NodeContext, run_node

    def call(i, name, **args):
        return ("", [{"id": f"c{i}", "type": "function", "function": {"name": name, "arguments": json.dumps(args)}}])

    script = [call(0, "scene_edit", op="create", title="T"), call(1, "scene_render", object_id="obj:s", still_at=0.5),
              call(2, "scene_edit", op="update", object_id="obj:s", id="cup"), ("Finished.", []),
              call(3, "scene_render", object_id="obj:s", still_at=0.5), ("Finished.", [])]
    versions, notes = iter((1, 2)), []

    def gen(role, messages, **k):
        notes.append(str(messages[-1].get("content")))
        text, calls = script.pop(0)
        return text, "", calls

    def execute(name, params):
        if name == "scene_edit":
            return {"ok": True, "address": "obj:s", "version": next(versions)}
        return {"ok": True, "media": "media:1", "file": "s.png", "preview_current": True}

    tools = [{"type": "function", "function": {"name": n, "parameters": {}}} for n in ("scene_edit", "scene_render")]
    r = run_node("Create a 3D scene on the board", NodeContext(
        generate=gen, execute=execute, format_result=lambda n, raw: json.dumps(raw), tools=tools,
        required_output="scene_still"))
    assert not script, "the step closed on a still of an older version"
    assert r.success and any("scene_render object_id=obj:s" in n for n in notes)
    assert [c.get("image_png", {}).get("path") for c in r.calls] == [None, None, None, "s.png"]


def test_edits_of_one_answer_run_in_order_and_reads_side_by_side():
    """iris-548 (2026-12-16): seven scene edits of one answer ran at the same time; five were refused
    with "changed since v8" and the step closed as stuck."""
    from backend.agent.kernel.der.node import _node_call_parallel_ok as together

    for name, params in (("scene_edit", {"op": "update"}), ("image_edit", {"op": "layer_add"}), ("scene_render", {}),
                         ("board_update", {}), ("image_export", {})):
        assert not together(name, params), name
    assert together("board_library", {"op": "list"}) and together("board_open", {}) and together("craft_guide", {})


def test_a_scene_step_stops_after_three_corrected_stills(tmp_path):
    """iris-548 (2026-12-16): with eyes the model found one more thing each time - a good picture at minute
    10, still editing at minute 17."""
    import json

    from PIL import Image

    from backend.agent.node_executor import NodeContext, run_node

    shot = tmp_path / "s.png"
    Image.new("RGB", (64, 36), "#336644").save(shot)
    made = {"n": 0, "renders": 0}

    def gen(role, messages, **k):
        made["n"] += 1
        name, args = (("scene_edit", {"op": "update", "object_id": "obj:s", "id": f"o{made['n']}"}) if made["n"] % 2
                      else ("scene_render", {"object_id": "obj:s", "still_at": 0.5}))
        return "", "", [{"id": f"c{made['n']}", "type": "function", "function": {"name": name, "arguments": json.dumps(args)}}]

    def execute(name, params):
        if name == "scene_edit":
            return {"ok": True, "address": "obj:s", "version": made["n"]}
        made["renders"] += 1
        return {"ok": True, "media": f"media:{made['n']}", "file": "s.png", "preview_current": True, "image_path": str(shot)}

    tools = [{"type": "function", "function": {"name": n, "parameters": {}}} for n in ("scene_edit", "scene_render")]
    r = run_node("Create a 3D scene on the board", NodeContext(
        generate=gen, execute=execute, format_result=lambda n, raw: json.dumps(raw), tools=tools, max_calls=40,
        required_output="scene_still", sees=lambda role: True))
    assert r.success and made["renders"] == 4 and r.calls[-1]["image_png"]["design"] == "obj:s"


def test_a_finished_one_step_piece_gets_no_extra_step():
    """iris-541 drew the same poster twice and iris-552 opened a finished scene again (explorer_2)."""
    from backend.agent.kernel.der.finalize import _one_piece_made

    scene = SimpleNamespace(original_task="Create a 3D scene of a desk on the board.")
    made = [SimpleNamespace(node_call_log=[{"tool": "scene_render", "image_png": {"path": "s.png"}}])]
    unfinished = [SimpleNamespace(node_call_log=[{"tool": "scene_edit"}])]
    assert _one_piece_made(scene, made) and not _one_piece_made(scene, unfinished)
    assert not _one_piece_made(SimpleNamespace(original_task="Make a promo video on the board."), made)


def test_a_close_written_beside_the_render_waits_for_the_look(tmp_path):
    """iris-552: the render call carried step_done, so the step closed on a picture nobody had seen."""
    import json

    from PIL import Image

    from backend.agent.node_executor import NodeContext, run_node

    shot = tmp_path / "s.png"
    Image.new("RGB", (64, 36), "#336644").save(shot)
    script = [[("scene_edit", {"op": "create", "title": "T"})],
              [("scene_render", {"object_id": "obj:s", "still_at": 0.5, "step_done": True, "step_summary": "Done."})], None]
    seen = []

    def gen(role, messages, **k):
        seen.append(messages)
        calls = script.pop(0)
        return ("Looks right.\nSTATUS: done" if calls is None else ""), "", [
            {"id": f"c{len(seen)}", "type": "function", "function": {"name": n, "arguments": json.dumps(a)}} for n, a in calls or []]

    execute = lambda name, p: ({"ok": True, "address": "obj:s", "version": 1} if name == "scene_edit" else
                               {"ok": True, "media": "media:1", "file": "s.png", "preview_current": True, "image_path": str(shot)})
    tools = [{"type": "function", "function": {"name": n, "parameters": {}}} for n in ("scene_edit", "scene_render")]
    r = run_node("Create a 3D scene on the board", NodeContext(
        generate=gen, execute=execute, format_result=lambda n, raw: json.dumps(raw), tools=tools,
        required_output="scene_still", sees=lambda role: True))
    assert r.success and not script and "image_url" in str(seen[-1][-1]["content"])


def test_a_follow_up_step_can_prove_the_picture_an_earlier_step_drew():
    """iris-561 (2026-12-16): the first step handed over, the next ones rebuilt and exported a good poster eight
    times, and the turn ended with "I couldn't verify": only the step that made the code plate could prove it."""
    import json

    from backend.agent.node_executor import NodeContext, run_node

    def run(this_turn=True, current=True):
        script = [("image_export", {"object_id": "obj:i", "format": "png"}), None, None]

        def gen(role, messages, **k):
            c = script.pop(0)
            return ("Done.\nSTATUS: done" if c is None else ""), "", (
                [] if c is None else [{"id": "c", "type": "function", "function": {"name": c[0], "arguments": json.dumps(c[1])}}])

        raw = {"ok": True, "path": "p.png", "plate": "obj:i-render", "bytes": 9, "size": [8, 8],
               "drawn_from": {"code": "obj:c", "current": current, "this_turn": this_turn}}
        tools = [{"type": "function", "function": {"name": "image_export", "parameters": {}}}]
        return run_node("Make a poster on the board", NodeContext(
            generate=gen, execute=lambda n, p: raw, format_result=lambda n, r: json.dumps(r), tools=tools,
            required_output="code_image"))

    good = run()
    assert good.success and good.calls[0]["image_png"] == {"path": "p.png", "design": "obj:i", "code": "obj:c", "size": [8, 8]}
    for bad in (run(this_turn=False), run(current=False)):      # another's picture, or code that moved on
        assert not bad.success and "image_png" not in bad.calls[0]


def test_an_image_says_which_code_it_was_drawn_from(tmp_path, monkeypatch):
    import backend.workspace.board_service as bs
    import backend.workspace.board_tools as bt
    from backend.workspace import image_tools as it

    monkeypatch.setattr(bs, "_service", bs.BoardService(base_dir=tmp_path))
    ctx = bt.BoardToolContext(project_id="shop", turn_id="t1")
    code = bt.run("board_add", {"kind": "code", "title": "P", "body": "let a = 1"}, ctx)["address"]
    oid = bt._oid(code, ctx)
    say = lambda turn, version: it._drawn_from(bt.BoardToolContext(project_id="shop", turn_id=turn), {
        "code_plate": oid, "code_version": version}, bs._service.read("shop"))["drawn_from"]
    assert say("t1", 1) == {"code": code, "current": True, "this_turn": True}
    assert not say("t2", 1)["this_turn"] and not say("t1", 0)["current"]


def test_a_short_film_made_from_the_request_alone_is_one_step():
    """iris-563, 566, 567 (2026-12-16): a 10 s teaser was split into 4 to 9 parts; no film in 19 to 25 minutes."""
    from backend.agent.node_executor import workspace_output

    for goal in ("Make a 10 second teaser video for Night desk, a late-night reading room, on the Workspace board. It "
                 "opens at 8 pm and is open daily. Landscape, no music. Export it.",
                 "Create a short 8s animation for my tea shop on the board, silent.",
                 # CHANGED 2026-12-16 (owner's promo): one program films 60 s, and the harness adds the music.
                 "Make a 45 second promo video for our app on the board.",
                 "Make a 10 second teaser video on the board with music."):
        assert workspace_output("", (), goal) == "short_film", goal
    for goal in ("Make a 90 second promo video for our app on the board.",
                 "Make a promo video on the board.",
                 "Make a 10 second teaser video on the board with a voice-over.",
                 "Make a 10 second video on the board from the attached footage.",
                 "Create a 12 second video tour of the features on the board.",
                 "Add a 3 second clip to my video on the board."):
        assert workspace_output("", (), goal) != "short_film", goal
    assert workspace_output("blueprint", ("video_graphic",), "Make a 5 second clip on the board") == "asset"


def test_a_short_film_ends_only_on_an_export_of_its_latest_clip(tmp_path):
    import json

    from PIL import Image

    from backend.agent.node_executor import NodeContext, run_node

    sheet = tmp_path / "sheet.png"
    Image.new("RGB", (1280, 720), "#223344").save(sheet)
    # IRIS films every change itself and, once the model accepts the frames, edits and exports the film.
    script = [("board_add", {"kind": "code", "title": "F", "body": "x"}), ("board_update", {"object_id": "obj:c", "edits": []}),
              ("video_export", {"object_id": "obj:old"}), None]
    clips, seen = iter(("media:1", "media:2")), []

    def gen(role, messages, **k):
        seen.append(messages[-1].get("content"))
        c = script.pop(0)
        return ("Done.\nSTATUS: done" if c is None else ""), "", (
            [] if c is None else [{"id": f"c{len(seen)}", "type": "function", "function": {"name": c[0], "arguments": json.dumps(c[1])}}])

    def execute(name, p):
        if name == "video_graphic":
            return {"ok": True, "media": next(clips), "contact_sheet": str(sheet)}
        if name == "video_export":
            return {"ok": True, "path": p["object_id"][4:] + ".mp4"}
        return {"ok": True, "address": "obj:v" if name == "video_edit" else "obj:c", "version": 1}

    names = ("board_add", "board_update", "video_graphic", "video_edit", "video_export")
    r = run_node("Make a film", NodeContext(
        generate=gen, execute=execute, format_result=lambda n, raw: json.dumps(raw), required_output="short_film",
        tools=[{"type": "function", "function": {"name": n, "parameters": {}}} for n in names], sees=lambda role: True))
    assert r.success and not script, "it closed on a film that is not the latest"
    assert [c["image_png"]["path"] for c in r.calls if c.get("image_png")] == ["v.mp4"]
    looked = [m for m in seen if isinstance(m, list)]
    assert len(looked) == 2 and "in time order" in looked[0][0]["text"], "each filming shows its frames"


def test_a_measured_framing_fault_is_worked_on_before_the_scene_closes():
    """iris-575 (Inkling, 2026-12-16): the render said "move closer: position=..." and the step closed beside it."""
    import json

    from backend.agent.node_executor import NodeContext, run_node

    script = [("scene_edit", {"op": "create"}), ("scene_render", {"object_id": "obj:s", "still_at": 0.5}), None,
              ("scene_edit", {"op": "camera", "object_id": "obj:s", "position": [0, 1, 2]}),
              ("scene_render", {"object_id": "obj:s", "still_at": 0.5}), None]
    advice, asked = iter((["Move closer: position=[0, 1, 2]."], [])), []

    def gen(role, messages, **k):
        asked.append(str(messages[-1].get("content")))
        c = script.pop(0)
        return ("Done.\nSTATUS: done" if c is None else ""), "", (
            [] if c is None else [{"id": f"c{len(asked)}", "type": "function", "function": {"name": c[0], "arguments": json.dumps(c[1])}}])

    def execute(name, p):
        if name == "scene_edit":
            return {"ok": True, "address": "obj:s", "version": len(asked)}
        return {"ok": True, "media": "m", "file": "s.png", "preview_current": True, "framing": next(advice)}

    tools = [{"type": "function", "function": {"name": n, "parameters": {}}} for n in ("scene_edit", "scene_render")]
    r = run_node("Create a 3D scene on the board", NodeContext(
        generate=gen, execute=execute, format_result=lambda n, raw: json.dumps(raw), tools=tools, required_output="scene_still"))
    assert r.success and not script and "Move closer" in asked[3]
