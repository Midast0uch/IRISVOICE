"""CT-3, CT-6 and the B-2 core for the workspace-hub agent board tools (T4.4/T4.6).

Real BoardService on a temp folder (the module singleton is pointed at it).
  CT-3: every board_* schema converts to a valid provider-agnostic function
        schema; every agent write returns the new version (or address) and is
        by IRIS, grouped by the turn (one undo removes a turn's board work).
  CT-6: only open comments of the ACTIVE project enter the prompt, capped,
        as references (thread + plate address), never the other project's.
  B-2 core: a user comment -> the agent reads it, writes a new version and
        replies on the thread; undo restores the previous version.
"""
import pytest

from backend.agent.tool_registry import get_all_specs, to_function_schema
from backend.workspace import board_service as bs
from backend.workspace import board_tools as bt


@pytest.fixture
def svc(tmp_path, monkeypatch):
    s = bs.BoardService(base_dir=tmp_path)
    monkeypatch.setattr(bs, "_service", s)
    return s


def _ctx(project="shop", turn="t1"):
    return bt.BoardToolContext(project_id=project, turn_id=turn)


def test_ct3_board_schemas_are_provider_agnostic_and_registered():
    specs = {s.name: s for s in get_all_specs() if s.category == "board"}
    from backend.workspace import image_tools, page_tools, video_tools

    assert set(specs) == (set(bt.HANDLERS) | set(video_tools.HANDLERS) | set(image_tools.HANDLERS)
                          | set(page_tools.HANDLERS)), \
        "a board tool without a handler, or a handler without a spec"
    for spec in specs.values():
        entry = to_function_schema([{"name": spec.name, "description": spec.description,
                                     "parameters": spec.parameters}])[0]
        fn = entry["function"]
        assert fn["parameters"]["type"] == "object"
        for prop in fn["parameters"]["properties"].values():
            assert isinstance(prop.get("description", ""), str)
            assert "optional" not in prop, f"{spec.name}: a non-schema key reached the provider"


def test_ct3_every_agent_write_returns_its_version_and_is_one_undo(svc):
    add = bt.run("board_add", {"kind": "note", "title": "Plan", "body": "v1"}, _ctx())
    assert add["ok"] and add["version"] == 1 and add["address"].startswith("obj:")
    upd = bt.run("board_update", {"object_id": add["address"], "edits": [{"old": "v1", "new": "v2"}]}, _ctx())
    assert upd["ok"] and upd["version"] == 2
    lay = bt.run("board_layout", {"action": "fold", "object_ids": [add["address"]]}, _ctx())
    assert lay["ok"]
    obj = svc.read("shop")["objects"][0]
    assert obj["source"]["by"] == "agent" and obj["layout"]["folded"] is True
    undone = svc.undo("shop")                 # the whole turn t1 at once
    assert undone["entries"] == 3
    assert svc.read("shop")["objects"] == []


def test_ct3_bad_calls_come_back_as_readable_errors_not_raises(svc):
    assert bt.run("board_add", {"kind": "spaceship", "title": "x", "body": "b"}, _ctx())["ok"] is False
    assert bt.run("board_update", {"object_id": "obj:nope", "body": "b"}, _ctx())["ok"] is False
    add = bt.run("board_add", {"kind": "note", "title": "n", "body": "aa aa"}, _ctx())
    bad = bt.run("board_update", {"object_id": add["address"], "edits": [{"old": "aa", "new": "b"}]}, _ctx())
    assert bad["ok"] is False and "exactly once" in bad["error"]
    # iris-491: edits as strings crashed board_update with AttributeError.
    strs = bt.run("board_update", {"object_id": add["address"], "edits": ["aa aa -> bb"]}, _ctx())
    assert strs["ok"] is False and '"old"' in strs["error"]


def test_board_read_is_a_map_with_addresses_keel_and_user_context(svc):
    a = bt.run("board_add", {"kind": "code", "title": "cart.ts", "body": "export const t = 1"}, _ctx())
    bt.run("board_task", {"action": "add", "title": "review the cart"}, _ctx())
    svc.add_comment("shop", a["address"], "why 1?", by="user")
    svc.set_view_report("shop", {"selected": [a["address"]]})
    m = bt.run("board_read", {}, _ctx())
    assert m["ok"] and m["plates"] == 2
    plates = [p for ps in m["regions"].values() for p in ps]
    assert all(p["address"].startswith("obj:") for p in plates)
    assert any("comment on" in w for w in m["keel"]["keel:waits"])
    assert m["keel"]["keel:plan"]
    assert m["user_context"]["hub"] == "open" and m["user_context"]["selected"] == [a["address"]]
    assert bt.run("board_find", {"query": "cart"}, _ctx())["total"] == 2


def test_ct3_layout_is_refused_on_a_plate_the_user_holds(svc):
    a = bt.run("board_add", {"kind": "note", "title": "n", "body": "b"}, _ctx())
    svc.hold("shop", a["address"], "user")
    r = bt.run("board_layout", {"action": "move", "object_ids": [a["address"]], "dx": 50}, _ctx())
    assert r["ok"] is False and "held" in r["error"]


def test_ct6_only_open_comments_of_the_active_project_enter_context_capped(svc):
    from backend.agent.kernel.context import OPEN_COMMENTS_MAX, _open_comment_refs

    a = bt.run("board_add", {"kind": "note", "title": "n", "body": "b"}, _ctx("shop"))
    b = bt.run("board_add", {"kind": "note", "title": "n", "body": "b"}, _ctx("other"))
    for i in range(OPEN_COMMENTS_MAX + 3):
        svc.add_comment("shop", a["address"], f"shop comment {i}", by="user")
    svc.add_comment("other", b["address"], "SECRET other project", by="user")
    done = svc.add_comment("shop", a["address"], "already answered", by="user")
    svc.reply("shop", done["id"], "ok", by="agent")

    block = _open_comment_refs("shop")
    assert block.count("- thread:") == OPEN_COMMENTS_MAX
    assert "more: board_comments" in block
    assert "SECRET" not in block and "already answered" not in block
    assert f"on {a['address']}" in block
    assert _open_comment_refs("empty-project") == ""


def test_b2_core_comment_read_new_version_reply_and_undo_restores(svc):
    a = bt.run("board_add", {"kind": "code", "title": "cart.ts", "body": "return total"}, _ctx(turn="t1"))
    oid = a["address"]
    t = svc.add_comment("shop", oid, "add the tax", anchor={"type": "line", "value": 1}, by="user")

    seen = bt.run("board_comments", {}, _ctx(turn="t2"))
    assert seen["threads"][0]["address"] == f"thread:{t['id']}"
    opened = bt.run("board_open", {"object_id": a["address"]}, _ctx(turn="t2"))
    assert opened["body"] == "return total"
    upd = bt.run("board_update", {"object_id": a["address"], "body": "return total + tax",
                                  "base_version": opened["version"]}, _ctx(turn="t2"))
    rep = bt.run("board_reply", {"thread_id": f"thread:{t['id']}", "text": "added the tax"}, _ctx(turn="t2"))
    assert upd["version"] == 2 and rep["state"] == "answered"

    svc.undo("shop")                                         # undo turn t2's board write
    assert svc.read("shop")["heads"][oid]["body"] == "return total"
    assert [v["body"] for v in svc.versions("shop", oid)] == ["return total", "return total + tax"]


# ── the step menu (measured gap, promo gate run A 2026-12-07) ──────────────
# Run A's real plan steps: with file tools only, the agent searched the disk with
# run_python for "whiteboard data" nine times. These texts must open the family.
RUN_A_STEPS = [
    "Inventory the whiteboard workspace - list the boards that exist and the capabilities visible in them",
    "Capture visual footage of the whiteboard workspace in action",
    "Assemble the promo edit",
]


def test_board_family_joins_steps_about_the_board_or_a_video():
    from backend.agent.node_executor import board_relevant

    assert all(board_relevant(s) for s in RUN_A_STEPS)
    # the turn decides too: a music step of a promo turn
    assert board_relevant("Make a professional product promo video of the IRIS whiteboard")
    assert not any(board_relevant(s) for s in ("fix the keyboard handler", "copy it to the clipboard",
                                                 "write tests for cart.ts", "run the build"))


def test_every_family_tool_is_registered_and_the_node_menu_uses_the_family():
    from backend.agent.node_executor import NODE_BOARD_TOOLS
    from backend.tests._kernel_source import kernel_function_source

    names = {s.name for s in get_all_specs()}
    assert set(NODE_BOARD_TOOLS) <= names, set(NODE_BOARD_TOOLS) - names
    from backend.workspace import image_tools, page_tools, video_tools
    assert set(NODE_BOARD_TOOLS) == (set(bt.HANDLERS) | set(video_tools.HANDLERS) | set(image_tools.HANDLERS)
                                     | set(page_tools.HANDLERS))
    src = kernel_function_source("_der_run_node")
    assert "NODE_BOARD_TOOLS" in src and "board_relevant(task)" in src


def test_stage_moves_in_the_shapes_models_write_are_accepted():
    """Run A3 (2026-12-07): moves came as strings and as dicts keyed `move`; three
    refusals locked board_film for the turn. Every shape below is one move list."""
    from backend.workspace.video_tools import _norm_moves

    want = [("fit", None), ("zoom", 0.4)]
    shapes = [
        [{"at": 0, "do": "fit"}, {"at": 2, "do": "zoom", "arg": 0.4}],
        ["fit", "zoom:0.4"],
        [{"move": "fit"}, {"action": "zoom", "value": "0.4"}],
        '[{"at": 0, "do": "fit"}, {"at": 2, "do": "zoom", "arg": 0.4}]',
        "fit; zoom 0.4",
        [[0, "fit"], [2, "zoom", 0.4]],
    ]
    for raw in shapes:
        got = _norm_moves(raw)
        assert [(m["do"], m["arg"]) for m in got] == want, (raw, got)
        assert [m["at"] for m in got] == [0.0, 2.0]


def test_the_words_models_reach_for_map_to_stage_moves():
    """Run A5 (2026-12-07): reset, focus, open, hover and zoom_out were refused one by one."""
    from backend.workspace.media.capture import STAGE_ACTIONS
    from backend.workspace.video_tools import _norm_moves

    got = _norm_moves(["reset", "focus obj:a", "open obj:a", "hover obj:a", "zoom_out", "pan", "exit"])
    assert [m["do"] for m in got] == ["fit", "reveal", "inside", "pointer", "zoom", "pan", "out"]
    assert all(m["do"] in STAGE_ACTIONS for m in got)


def test_media_tools_take_a_file_path_too(svc, tmp_path):
    """Run A5: video_beats('assets/music.mp3') was refused - a path is stored on first use."""
    from backend.workspace.video_tools import _media_path

    f = tmp_path / "assets" / "music.wav"
    f.parent.mkdir()
    f.write_bytes(b"RIFF0000WAVEdata")
    ctx = bt.BoardToolContext(project_id="shop", project_root=str(tmp_path))
    p = _media_path(ctx, "assets/music.wav")
    assert p.is_file() and p.read_bytes() == f.read_bytes()
    with pytest.raises(bs.BoardError):
        _media_path(ctx, "assets/missing.wav")


def test_the_turn_budget_follows_graph_progress_not_age():
    """Owner 2026-12-07: progress through the graph, not a clock. A5/A6 stopped at
    609/635 s while steps completed steadily. Now the budget is a stagnation window:
    a completed step resets it; a stuck turn still stops; the backstop bounds the rest."""
    import time as _t
    from types import SimpleNamespace

    from backend.agent.kernel.der import run as der_run
    from backend.tests._kernel_source import kernel_function_source

    W, B = der_run._DER_TURN_BUDGET_S, der_run._DER_TURN_BACKSTOP_S
    k = SimpleNamespace()
    start = _t.perf_counter() - (W + 300)                 # an old turn ...
    k._der_last_progress = _t.perf_counter() - 60         # ... whose last step finished 60 s ago
    assert der_run.der_turn_elapsed(k, start) == pytest.approx(60, abs=2)   # keeps working
    k._der_last_progress = start                          # a stuck turn: nothing completed
    assert der_run.der_turn_elapsed(k, start) >= W        # stops as before
    der_run.der_note_progress(k)
    assert der_run.der_turn_elapsed(k, _t.perf_counter() - (B + 1)) >= W   # the backstop
    assert "der_note_progress(self)" in kernel_function_source("_der_finalize_step")


def test_code_mode_steps_are_told_the_media_tools_their_words_need():
    """A6 (2026-12-07): the music step's code never heard of tools.video_beats, wrote its own
    tracker, needed librosa and hit the 512 MB worker cap (~5 min lost)."""
    from backend.agent.node_executor import NODE_BOARD_TOOLS, board_tools_for_goal
    from backend.tests._kernel_source import kernel_function_source

    allowed = set(NODE_BOARD_TOOLS)
    assert "video_beats" in board_tools_for_goal("Analyse the supplied NCS track so the cuts land on the beat", allowed)
    assert "board_film" in board_tools_for_goal("Capture footage of the workspace", allowed)
    assert "video_export" in board_tools_for_goal("Export the finished promo and verify it plays", allowed)
    assert len(board_tools_for_goal(" ".join(w for ws, _ in __import__(
        "backend.agent.node_executor", fromlist=["_BOARD_NEED"])._BOARD_NEED for w in ws), allowed)) <= 5
    assert "board_tools_for_goal(goal, _wb_allowed)" in kernel_function_source("_der_run_node")


def test_media_files_land_where_the_plan_wants_them(svc, tmp_path):
    """A8 (2026-12-07): ten stills took ten calls plus copies into assets/stills; the step hit
    its call limit three times. save_as writes the file in the same call - inside the project only."""
    from backend.workspace import video_tools as vt

    ctx = bt.BoardToolContext(project_id="shop", project_root=str(tmp_path))
    f = tmp_path / "made.png"
    f.write_bytes(b"\x89PNG....")
    out = vt._store(ctx, f, "image/png", "assets/stills/01_field.png")
    assert out["file"] == str(tmp_path / "assets" / "stills" / "01_field.png")
    assert (tmp_path / "assets" / "stills" / "01_field.png").read_bytes() == b"\x89PNG...."
    g = tmp_path / "made2.png"
    g.write_bytes(b"x")
    bad = vt._store(ctx, g, "image/png", "../outside.png")
    assert "file" not in bad and "inside the project" in bad["save_error"]


def test_every_board_and_media_tool_has_an_envelope_family():
    """Owner 2026-12-07: the envelopes were not wired into the whiteboard tools - they fell
    to `direct` and a good result read `unclear` (promo gate A6)."""
    from backend.agent.node_executor import NODE_BOARD_TOOLS
    from backend.agent.tool_envelope import derive_match, tool_family

    fams = {t: tool_family(t) for t in NODE_BOARD_TOOLS}
    assert "direct" not in fams.values(), {t: f for t, f in fams.items() if f == "direct"}
    ok = '{"success": true, "result": {"ok": true, "media": "media:ab12", "seconds": 9.0}}'
    assert derive_match(tool_family("board_film"), ok, "footage of the board", "") == "matched"
    assert derive_match(tool_family("board_read"), '{"success": true, "result": {"ok": true, "regions": {"region:build": ['
                        + '{"address": "obj:1"}' * 5 + ']}}}', "the map", "") == "matched"


def test_many_shots_in_one_edit_and_short_media_names(svc, tmp_path, monkeypatch):
    """A9 (2026-12-07): 22 shots needed 22 video_edit calls (step limit) and the 64-char media
    names came back shortened by the result digest, so the edit could not name its clips."""
    from backend.workspace import video_tools as vt

    ctx = bt.BoardToolContext(project_id="shop", turn_id="t1")
    sha = svc.put_blob("shop", b"\x89PNG still", "image/png")["sha256"]
    name = vt._mname(sha)
    assert len(name) == len("media:") + vt.MEDIA_NAME_LEN
    assert vt._media_path(ctx, name).read_bytes() == b"\x89PNG still"
    monkeypatch.setattr(vt, "_is_still", lambda c, r: True)
    monkeypatch.setattr(vt, "_has_alpha", lambda c, r: False)
    plate = vt.video_edit({"op": "create", "title": "Promo"}, ctx)["address"]
    r = vt.video_edit({"object_id": plate, "items": [{"clip": name, "seconds": 3, "caption": f"Shot {i}"}
                                                     for i in range(22)]}, ctx)
    assert r["ok"] and len(r["program"]["items"]) == 22
    assert svc.versions("shop", bt._oid(plate, ctx))[-1]["n"] == 2          # ONE version for the batch
    bad = vt.video_edit({"object_id": plate, "items": [{"clip": name, "seconds": 3}, {"clip": "media:ffffffffffffffff"}]}, ctx)
    assert bad["ok"] is False and "items[1]" in bad["error"]
    assert len(vt._load(ctx, bt._oid(plate, ctx))[1]["items"]) == 22          # nothing saved


def test_a_productive_bound_stop_folds_into_a_same_depth_continuation():
    """Owner 2026-12-07: long-horizon work continues through the DAG (fold / couple), not
    through a private counter in a node. A node that stopped at its bound WHILE PRODUCING
    gets one continuation at the SAME depth; a non-producing stop (the wandering browser
    node) stays an ordinary split; the chain has its own backstop."""
    from types import SimpleNamespace

    from backend.agent.kernel.der import physics as ph
    from backend.tests._kernel_source import kernel_function_source

    stop = "Made 9 pictures.\n[node error: step call limit reached (12 calls)]"
    made = SimpleNamespace(step_id="s2", depth_layer=3, node_calls=[("board_view", True)] * 9)
    clicked = SimpleNamespace(step_id="s2", depth_layer=1, node_calls=[("browser_act", True)] * 12)
    assert ph._der_productive_stop(made, "verify_failed", stop) is True
    assert ph._der_productive_stop(clicked, "verify_failed", stop) is False
    assert ph._der_productive_stop(made, "verify_failed", "STATUS: failed: wrong page") is False
    made.continuation_n = ph.DER_CONTINUATIONS_MAX
    assert ph._der_productive_stop(made, "verify_failed", stop) is False
    src = kernel_function_source("_split_step")
    assert "item.depth_layer + (0 if _continuation else 1)" in src
    assert "elif width < 1 or item.depth_layer >= MAX_DEPTH" in src


def test_a_design_plate_exports_its_layers_at_size(svc, tmp_path, monkeypatch):
    """T8.2 (REQ-25 AC1): a layered design plate exports a picture of its canvas size, each
    edit a version; a bad layer is refused by name."""
    from PIL import Image

    monkeypatch.setenv("IRIS_IMAGE_EXPORT_DIR", str(tmp_path))
    ctx = bt.BoardToolContext(project_id="shop", turn_id="t1")
    plate = bt.run("image_edit", {"op": "create", "title": "Post", "size": [640, 400],
                                  "bg": {"gradient": ["#000000", "#334499"]}}, ctx)["address"]
    r = bt.run("image_edit", {"object_id": plate, "layers": [
        {"type": "text", "text": "Hello", "x": .5, "y": .5, "w": .6, "h": .2, "effects": {"glow": .5}},
        {"type": "shape", "shape": "circle", "x": .2, "y": .3, "w": .2, "h": .3, "fill": "#ff00aa", "blend": "screen"}]}, ctx)
    assert r["ok"] and [l["type"] for l in r["design"]["layers"]] == ["text", "shape"]
    assert bt.run("image_edit", {"object_id": plate, "op": "layer_add", "type": "shape", "shape": "star"}, ctx)["ok"] is False
    ex = bt.run("image_export", {"object_id": plate}, ctx)
    assert ex["ok"] and Image.open(ex["path"]).size == (640, 400)


def test_a_design_plate_takes_a_size_written_as_list_text(svc, tmp_path, monkeypatch):
    """B17 (2026-12-08): size arrived as the text "[640, 400]" (create) and crashed the
    settings op on int('['); a correctable refusal carries a fix list, so it does not
    spend the tool's failure budget."""
    monkeypatch.setenv("IRIS_IMAGE_EXPORT_DIR", str(tmp_path))
    ctx = bt.BoardToolContext(project_id="shop", turn_id="t1")
    r = bt.run("image_edit", {"op": "create", "title": "Post", "size": "[640, 400]"}, ctx)
    assert r["ok"] and r["design"]["canvas"] == [640, 400]
    r2 = bt.run("image_edit", {"object_id": r["address"], "op": "settings", "size": "[800, 600]"}, ctx)
    assert r2["ok"] and r2["design"]["canvas"] == [800, 600]
    bad = bt.run("image_edit", {"object_id": r["address"], "op": "layer_add", "type": "shape",
                                "shape": "star"}, ctx)
    assert bad["ok"] is False and bad["fix"]


def test_a_moving_picture_is_never_a_still(svc, tmp_path):
    """B20 (2026-12-08): an 18 s h264 blob was marked still, so the Reel used -loop 1 and
    FFmpeg failed with 'Option loop not found'."""
    import subprocess

    from backend.workspace import video_tools as vt
    from backend.workspace.media import ffmpeg as ff

    ctx = bt.BoardToolContext(project_id="shop", turn_id="t1",
                                project_root=str(tmp_path))  # imports come from the project folder (owner 2026-12-14)
    mp4 = tmp_path / "move.mp4"
    subprocess.run([ff.ffmpeg_bin(), "-v", "error", "-y", "-f", "lavfi", "-i",
                    "testsrc2=s=160x90:r=30:d=1", "-pix_fmt", "yuv420p", str(mp4)], check=True)
    assert vt._is_still(ctx, str(mp4)) is False
    png = tmp_path / "still.png"
    subprocess.run([ff.ffmpeg_bin(), "-v", "error", "-y", "-i", str(mp4), "-frames:v", "1", str(png)], check=True)
    assert vt._is_still(ctx, str(png)) is True
    # the caller's still=true must not override the file: the item is a shot, not a hold
    plate = bt.run("video_edit", {"op": "create", "title": "Cut", "size": "landscape"}, ctx)["address"]
    r = bt.run("video_edit", {"object_id": plate, "op": "add", "clip": str(mp4), "still": True,
                              "seconds": 2}, ctx)
    assert r["ok"] and not r["program"]["items"][0].get("still")
    # a cut previews as a storyboard from its sources - no export, no render
    from pathlib import Path

    sb = bt.run("video_inspect", {"object_id": plate}, ctx)
    assert sb["ok"] and sb["shots"] == 1 and Path(sb["storyboard"]).is_file()
    sb2 = bt.run("video_edit", {"object_id": plate, "op": "storyboard"}, ctx)
    assert sb2["ok"] and sb2["shots"] == 1 and Path(sb2["storyboards"][0]).is_file()
    # the COMPOSITE at a time: one real frame, not a full export
    pv = bt.run("video_edit", {"object_id": plate, "op": "preview", "at": 0.5}, ctx)
    assert pv["ok"] and Path(pv["frames"][0]["image_path"]).is_file()


def test_a_shot_can_name_a_look_and_it_reaches_the_render(svc, tmp_path):
    """2026-12-08: a look was prose in the blueprint and never reached the video program -
    B20 had three named looks and one global grade."""
    import subprocess

    from backend.workspace import video_tools as vt
    from backend.workspace.media import ffmpeg as ff

    ctx = bt.BoardToolContext(project_id="shop", turn_id="t1",
                                project_root=str(tmp_path))  # imports come from the project folder (owner 2026-12-14)
    mp4 = tmp_path / "clip.mp4"
    subprocess.run([ff.ffmpeg_bin(), "-v", "error", "-y", "-f", "lavfi", "-i",
                    "testsrc2=s=160x90:r=30:d=2", "-pix_fmt", "yuv420p", str(mp4)], check=True)
    plate = bt.run("video_edit", {"op": "create", "title": "Cut"}, ctx)["address"]
    bad = bt.run("video_edit", {"object_id": plate, "op": "add", "clip": str(mp4), "look": "ink"}, ctx)
    assert bad["ok"] is False and "no look" in bad["error"]
    assert bt.run("video_edit", {"object_id": plate, "op": "settings",
                                 "looks": {"ink": {"grade": "teal_orange", "contrast": 8}}}, ctx)["ok"]
    r = bt.run("video_edit", {"object_id": plate, "op": "add", "clip": str(mp4), "look": "ink"}, ctx)
    assert r["ok"], r
    assert r["program"]["items"][-1]["look"] == "ink"
    _obj, prog = vt._load(ctx, plate)
    run = vt._resolved(ctx, prog, render=False)
    assert run["items"][-1]["color"]["grade"] == "teal_orange" and run["items"][-1]["color"]["contrast"] == 8


def test_a_page_plate_is_edited_by_its_dom_and_checked_at_three_sizes(svc):
    """T8.3 (REQ-25 AC2): edits by selector touch exactly the elements named; a bad selector
    saves nothing; page_check opens the page at three sizes and finds overflow and a11y issues."""
    ctx = bt.BoardToolContext(project_id="shop", turn_id="t1")
    page = bt.run("board_add", {"kind": "page", "title": "Landing", "body":
                                "<!doctype html><html><head></head><body><h1>Old</h1><button>A</button><button>B</button>"
                                "<img src='data:image/gif;base64,R0lGODlhAQABAAAAACw='><div style='width:1400px'>wide</div></body></html>"}, ctx)["address"]
    r = bt.run("page_edit", {"object_id": page, "edits": [
        {"op": "set_text", "selector": "h1", "text": "IRIS Workspace"},
        {"op": "set_text", "selector": "button", "index": 1, "text": "Start free"},
        {"op": "set_style", "selector": "h1", "style": {"color": "#123456"}},
        {"op": "insert", "selector": "body", "position": "append", "html": "<p class='note'>hi</p>"},
        {"op": "set_title", "text": "IRIS"}]}, ctx)
    assert r["ok"] and r["version"] == 2 and r["touched"] == [1, 1, 1, 1, 1]
    body = svc.read("shop")["heads"][bt._oid(page, ctx)]["body"]
    assert "IRIS Workspace" in body and ">A</button><button>Start free<" in body and "color: #123456" in body
    bad = bt.run("page_edit", {"object_id": page, "edits": [{"op": "set_text", "selector": "h1", "text": "x"},
                                                            {"op": "remove", "selector": ".nope"}]}, ctx)
    assert bad["ok"] is False and "edits[1]" in bad["error"]
    chk = bt.run("page_check", {"object_id": page, "sizes": ["phone", "desktop"]}, ctx)
    assert chk["ok"] and [v["size"] for v in chk["views"]] == ["phone", "desktop"]
    assert any("wider than the screen" in p for p in chk["problems"])
    assert any("image without alt" in i for i in chk["accessibility"])


def test_page_check_says_its_measurement_in_words_that_survive_the_step_excerpt(svc):
    """Live iris-475 (2026-12-14): a passed page_check reached the step result only as a
    300-character head+tail of its dict, the per-size views were cut, and "It must fit a phone
    without sideways scrolling" stayed open (C=0.833, status error). The measurement is a plain
    `output` line that the excerpt keeps whole: fit, script errors and each click per size."""
    from backend.agent.node_executor import _output_excerpt

    ctx = bt.BoardToolContext(project_id="shop", turn_id="t1")
    page = bt.run("board_add", {"kind": "page", "title": "Night desk", "body":
                                "<!doctype html><html><body><h1>Night desk</h1><button id='go'>Reserve</button>"
                                "<p id='n'></p><script>go.onclick=()=>{n.textContent='Seat reserved'}</script>"
                                "</body></html>"}, ctx)["address"]
    chk = bt.run("page_check", {"object_id": page, "sizes": ["phone", "desktop"], "click": "#go",
                                "observe": "#n", "expected_text": "Seat reserved"}, ctx)
    assert chk["ok"] and chk["problems"] == []
    ex = _output_excerpt(chk)
    for size in ("phone", "desktop"):
        assert f"{size}: fits the width, no sideways scrolling" in ex, ex
    assert 'showed "Seat reserved"' in ex, ex


def test_every_craft_notebook_has_a_glossary_lenses_critique_and_stays_small():
    """D29, changed by the owner 2026-12-08: the instructional GRAMMAR (rules like "cut on the
    beat" made every promo the same) became a GLOSSARY - every artist's terms in families, each
    term pointing at the tool or library kind that realizes it; lenses (Feels like) and a critique
    stay; every answer stays under the bound. (Was: grammar topics with "Levers:" and lens keys
    Pushes / Levers / Branch off.)"""
    import json as _j

    from backend.workspace import craft

    assert {"video", "audio", "image", "page", "board", "scene"} <= set(craft.media())
    for m in craft.media():
        g = craft.guide(m)
        assert g["ok"] and g["glossary"] and g["toolbox"] and g["critique"] and g["lenses"], m
        assert "ingredient" in g["seeds"].lower(), m
        assert len(_j.dumps(g)) <= craft.OUT_MAX + 1500, m
        assert len(g["glossary"]) >= 8, (m, len(g["glossary"]))
        for fam in g["glossary"]:
            body = craft.guide(m, topic=fam)["text"]
            assert body.count("- **") >= 5 and "->" in body, (m, fam)
            assert len(body) <= craft.OUT_MAX
        for name in g["lenses"]:
            body = craft.guide(m, name, turn_id="t-craft")["text"]
            assert "Feels like" in body, (m, name)
    assert "video/product-minimal" in craft.lenses_used("t-craft")


def test_a_user_verdict_is_kept_on_the_plate_without_a_version(svc):
    """D29 lineage: the user's verdict is outside evidence for reuse; it never adds a version."""
    ctx = bt.BoardToolContext(project_id="shop", turn_id="t1")
    a = bt.run("board_add", {"kind": "note", "title": "Cut", "body": "x"}, ctx)["address"]
    v = bt.run("board_verdict", {"object_id": a, "verdict": "good", "note": "best so far"}, ctx)
    assert v["ok"] and v["verdict"] == "good" and v["by"] == "user"
    assert bt.run("board_verdict", {"object_id": a, "verdict": "amazing"}, ctx)["ok"] is False
    o = svc.read("shop")["objects"][0]
    assert o["verdict"]["verdict"] == "good" and o["head_version"] == 1
    assert bt.run("board_read", {}, ctx)["regions"]["region:build"][0]["verdict"] == "good"


def test_the_critic_calls_a_thin_cut_generic_and_a_crafted_cut_rich():
    """D29 step 2: the critic pushes against generic. Stills of an empty board, no layers,
    no sound -> generic, with notes on content, sources and layers. Board footage of a staged
    board + designed parts + mixed layers + sound + a look + varied rhythm -> rich."""
    from backend.workspace.media import review

    thin = {"items": [{"id": f"s{i}", "clip": f"media:v{i}", "in": 0, "out": 5, "still": True} for i in range(8)]}
    idx = {f"media:v{i}": {"tool": "board_view", "content_plates": 1} for i in range(8)}
    r = review.review_program(thin, idx, 40.0)
    assert r["level"] == "generic", r
    areas = {n["area"] for n in r["notes"]}
    assert {"content", "sources", "layers", "motion", "sound"} <= areas

    rich = {"look": "tech", "music": {"src": "media:m"}, "beat_s": 0.47,
            "items": [{"id": "s1", "clip": "media:f1", "in": 0, "out": 2.8, "effects": ["punch"]},
                      {"id": "s2", "clip": "media:g1", "in": 0, "out": 1.4},
                      {"id": "s3", "clip": "media:f2", "in": 0, "out": 5.6, "motion": {"to": {"zoom": 1.1}}},
                      {"id": "s4", "clip": "media:i1", "in": 0, "out": 1.9, "still": True, "motion": {"to": {"zoom": 1.2}}},
                      {"id": "s5", "clip": "media:f3", "in": 0, "out": 3.75}],
            "layers": [{"type": "text", "on": "s1"}, {"type": "shape", "at": 3}, {"type": "image", "src": "media:i2", "at": 6},
                       {"type": "html", "at": 9}, {"type": "text", "on": "s5"}, {"type": "shape", "at": 12},
                       {"type": "text", "on": "s3"}, {"type": "image", "src": "media:i2", "at": 13}],
            "audio": [{"src": "media:h1"}, {"src": "media:h2"}]}
    idx2 = {"media:f1": {"tool": "board_film", "content_plates": 9}, "media:f2": {"tool": "board_record", "content_plates": 7},
            "media:f3": {"tool": "board_film", "content_plates": 9}, "media:g1": {"tool": "video_graphic"},
            "media:i1": {"tool": "image_export"}, "media:i2": {"tool": "image_export"},
            "media:h1": {"tool": "video_sound"}, "media:h2": {"tool": "video_sound"}}
    r2 = review.review_program(rich, idx2, 15.5, purpose="social")
    assert r2["level"] == "rich", r2


def test_a_bare_or_json_argument_reaches_the_tool_as_its_parameters(svc):
    """A13 (2026-12-07): tools.video_export("obj:...") from a script failed on str.get after a
    good draft. Bare values, JSON strings and one-dict lists all arrive as parameters."""
    ctx = bt.BoardToolContext(project_id="shop", turn_id="t1")
    a = bt.run("board_add", '{"kind": "note", "title": "n", "body": "x"}', ctx)
    assert a["ok"], a
    assert bt.run("board_open", a["address"], ctx)["ok"]                    # bare value -> object_id
    assert bt.run("board_open", [{"object_id": a["address"]}], ctx)["ok"]
    assert bt.run("craft_guide", "video", ctx)["ok"]                         # bare value -> medium


def test_every_export_carries_the_pixel_lints(svc, tmp_path):
    """B22 (2026-12-09): the lints ran only in video_review; the review step did not complete,
    so the agent never learned that 100 % of its frames were almost black and that the whole
    film was one look. video_export now measures the file it just wrote."""
    import inspect
    import subprocess

    from backend.workspace import video_tools as vt
    from backend.workspace.media import ffmpeg as ff

    out = tmp_path / "dark.mp4"
    subprocess.run([ff.ffmpeg_bin(), "-v", "error", "-y", "-f", "lavfi", "-i", "color=c=black:s=320x180:r=30:d=3",
                    "-f", "lavfi", "-i", "color=c=black:s=320x180:r=30:d=3",
                    "-filter_complex", "[0][1]concat=n=2:v=1:a=0,format=yuv420p", str(out)], check=True)
    ctx = bt.BoardToolContext(project_id="shop", turn_id="t1")
    prog = {"reel": 1, "fps": 30, "size": [1920, 1080], "items": [{"id": "s1", "clip": "media:a", "in": 0, "out": 6}]}
    notes = vt._export_lints(ctx, prog, out)
    assert any("almost black" in f for f in notes["findings"]), notes
    assert notes["measured"]["luma_median"] < 16 and notes["measured"]["longest_take_pct"] == 1.0
    # T17.5 (9317c638) passes the export purpose as a 4th argument; the pin stays "lints the file it wrote".
    assert "_export_lints(ctx, prog, out, " in inspect.getsource(vt.video_export)


def test_a_color_in_a_shape_style_is_refused_not_saved_as_a_no_op(svc):
    """Live iris-496 (T17 image gate on DeepSeek): "make the background dark green" saved
    style.fill on the Background shape; the renderer paints a shape from fill, the poster
    stayed #2a2a2a and the reply said it was done. The edit is refused with the fix."""
    ctx = _ctx()
    oid = bt.run("image_edit", {"op": "create", "title": "P", "size": [200, 200]}, ctx)["address"]
    assert bt.run("image_edit", {"object_id": oid, "layers": [
        {"type": "shape", "shape": "rect", "name": "Background", "x": .5, "y": .5, "w": 1, "h": 1,
         "fill": "#2a2a2a"}]}, ctx)["ok"]
    bad = bt.run("image_edit", {"object_id": oid, "op": "layer_update", "layer": "Background",
                                "style": {"fill": "#0b3d2e"}}, ctx)
    assert bad["ok"] is False and "set fill instead" in bad["error"]
    good = bt.run("image_edit", {"object_id": oid, "op": "layer_update", "layer": "Background",
                                 "fill": "#0b3d2e"}, ctx)
    assert good["ok"], good


def test_an_image_edit_result_shows_the_paint_it_saved(tmp_path, monkeypatch):
    """Live iris-499 (2026-12-15): the background was set to dark green, but no tool result named
    any fill - the design summary carried only boxes - and the reply said the change was not
    confirmed. The summary names each layer's fill and stroke and a text layer's colour."""
    from backend.workspace import board_service as bs

    monkeypatch.setattr(bs, "_service", bs.BoardService(base_dir=tmp_path))
    ctx = bt.BoardToolContext(project_id="shop", turn_id="t1")
    plate = bt.run("image_edit", {"op": "create", "title": "Poster", "size": [480, 300]}, ctx)["address"]
    r = bt.run("image_edit", {"object_id": plate, "layers": [
        {"type": "shape", "name": "Background", "shape": "rect", "fill": "#0e3b2a", "stroke": "#ffffff",
         "x": 0, "y": 0, "w": 1, "h": 1},
        {"type": "text", "name": "Title", "text": "NIGHT DESK", "style": {"color": "#f5e6c8"},
         "x": .1, "y": .3, "w": .8, "h": .25}]}, ctx)
    assert r["ok"], r
    layers = {l.get("name"): l for l in r["design"]["layers"]}
    assert layers["Background"]["fill"] == "#0e3b2a" and layers["Background"]["stroke"] == "#ffffff"
    assert layers["Title"]["color"] == "#f5e6c8"


def test_a_scene_update_or_remove_without_a_top_level_id_says_the_exact_form(tmp_path, monkeypatch):
    """Live iris-507 (2026-12-15): "no object, light or rig ''" came back 18 times in one step - the
    model put the id inside objects=[...] and the message never said id is a top-level argument.
    The miss names the form and lists the ids, for update AND remove."""
    from backend.workspace import scene_tools as st

    monkeypatch.setattr(bs, "_service", bs.BoardService(base_dir=tmp_path))
    ctx = bt.BoardToolContext(project_id="shop", turn_id="t1")
    made = bt.run("scene_edit", {"op": "create", "title": "Sign"}, ctx)
    assert made.get("ok"), made
    plate = made["address"]
    assert bt.run("scene_edit", {"object_id": plate, "op": "add",
                                 "objects": [{"id": "caption", "shape": "text", "text": "Open daily"}]}, ctx)["ok"]
    # Since 2026-12-16 update takes objects=[{id, ...}] (iris-548), so its miss is a batch item with no id.
    for op, item in (("remove", {"id": "caption"}), ("update", {"position": [0, 1, 0]})):
        r = bt.run("scene_edit", {"object_id": plate, "op": op, "objects": [item]}, ctx)
        msg = str(r.get("error") or r)
        assert not r.get("ok") and "top-level argument id" in msg and "'caption'" in msg, (op, msg)
        assert f"op='{op}'" in msg
    assert st._missing_id("remove", "nope", {"objects": [{"id": "a"}]}).startswith("no object, light or rig 'nope'")


@pytest.mark.parametrize("tool, module", [("image_edit", "image_tools"), ("video_edit", "video_tools")])
def test_every_layer_field_the_tool_reads_is_declared_to_the_model(tool, module):
    """Live iris-496, 518 and 520 (2026-12-14/15): image_edit's refusals said "set fill", but `fill` was
    only in the prose, not in the parameters; a model that sends declared fields only could never
    recolour a shape (4 refused edits in a row) and the poster stayed grey."""
    import importlib

    from backend.agent.tool_registry import get_registry_tools

    mod = importlib.import_module(f"backend.workspace.{module}")
    keys = set(mod.LAYER_KEYS)
    if tool == "video_edit":       # `looks`: its refusal names it. `still` is read from the file, never sent.
        keys |= (set(mod.ITEM_KEYS) | set(mod.OVERLAY_KEYS) | {"looks"}) - {"still"}
    spec = next(t for t in get_registry_tools() if t["name"] == tool)["parameters"]
    declared = set(spec.get("properties", spec))
    assert not keys - declared, sorted(keys - declared)


def test_a_film_fills_its_frame_and_an_empty_one_is_refused(tmp_path, monkeypatch):
    """iris-569 (Inkling, 2026-12-16): a program with its own 1280x720 canvas covered two thirds of a 1920x1080
    film, and two films of flat white were stored as good clips."""
    from PIL import Image

    from backend.workspace import video_tools as vt

    monkeypatch.setattr(bs, "_service", bs.BoardService(base_dir=tmp_path))
    ctx = bt.BoardToolContext(project_id="shop", turn_id="t1")

    def film(js):
        code = bt.run("board_add", {"kind": "code", "title": "F", "body": js}, ctx)["address"]
        return bt.run("video_graphic", {"object_id": code, "seconds": 0.4, "size": "512x288", "transparent": False}, ctx)

    try:
        good = film("const c=document.createElement('canvas');c.width=256;c.height=144;document.body.append(c);"
                    "const g=c.getContext('2d');window.render=t=>{g.fillStyle='#204060';g.fillRect(0,0,256,144);"
                    "g.fillStyle='#fff';g.fillRect(20+t*99,20,30,30)}")
        empty = film("window.render = t => {}")
    except Exception as exc:  # noqa: BLE001
        if "Executable doesn't exist" in str(exc):
            pytest.skip("no headless browser here")
        raise
    assert good["ok"], good
    with Image.open(good["contact_sheet"]) as im:
        w, h = im.width // 3, im.height // 3
        r, g_, b = im.convert("RGB").getpixel((w - 6, h - 6))
    assert b > r + 30 and r < 80, f"the corner of the frame is not painted: {(r, g_, b)}"
    assert not empty["ok"] and "drew nothing" in empty["error"]
