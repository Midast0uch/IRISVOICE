"""The blueprint (2026-12-07, owner after promo gate A14): plan the whole piece as structured
data before any production tool runs, for any medium the goal needs, with attention to the
smallest detail - one schema for all media, not one template per medium.

Measured in A14: production steps spent calls discovering tools ("Get exact options for
board_film" x4, tool_help on guessed names), two steps hit their call limits, and the plan was
a six-line sketch made before anything was explored. These pins hold:
  - the detail standard is enforced (a vague part comes back with a fix list, not stored);
  - the taste draw is seeded, recorded and reproducible; its axes are editable markdown;
  - a written blueprint becomes DAG steps in dependency order, with its own bound; its design
    system reaches every open step as the brief; the planner's sketch steps that have not
    started give way (and so does a step that needed one of them hard);
  - the brief reaches a TOOL-calling step's prompt (before: only Workbench code steps);
  - the direction step starts with the tool catalog in its brief.
"""
from __future__ import annotations

from types import SimpleNamespace

import pytest

from backend.agent.der_loop import DirectorQueue, QueueItem
from backend.workspace import blueprint as bpm
from backend.workspace import board_service as bs
from backend.workspace import board_tools as bt


def _part(pid, after=(), tools=("video_graphic",), media="motion graphic", look="ink-hero"):
    return {"id": pid, "make": f"the {pid} scene of the promo film", "media": media, "tools": list(tools),
            "look": look,
            "details": ["headline 'Think on one canvas' in #F5F5F7 at 120 px", "enters at 0.4 s with ease-out 600 ms",
                        "cut on the beat at 2.81 s into the next part"],
            "check": "look at frames 0, 1 s and 2.8 s with video_inspect", "after": list(after)}


def _bp(**over):
    bp = {"goal": "a 45 second promo of the whiteboard for new users",
          "audience": "people who have never seen IRIS",
          "concept": "one continuous flight through a living board that builds itself",
          "design": {"palette": "#0B0B0F with accent #7C5CFF", "type": "Inter 120/48/24 px",
                     "motion": "ease-out 600 ms, springs on reveals",
                     "looks": {"ink-hero": {"palette": "#0B0B0F + #7C5CFF",
                                            "grade": {"preset": "cinematic", "contrast": 8}},
                               "paper-detail": {"palette": "#F5F5F7 + #0B0B0F",
                                                "grade": {"preset": "soft", "saturation": -10}}}},
          "parts": [_part("open"), _part("tour", after=["open"], tools=("board_film",), look="paper-detail"),
                    _part("cut", after=["open", "tour"], tools=("video_edit", "video_review", "video_export"))],
          "deliver": "cut",
          # owner 2026-12-08: a product piece names its key features and the part that shows each
          "features": [{"feature": "one field", "part": "tour", "how": "the camera flies across every plate at once"},
                       {"feature": "live code", "part": "tour", "how": "we step inside the code plate as it runs"},
                       {"feature": "the review cut", "part": "cut", "how": "the edit plays with captions on the beat"}],
          # owner 2026-12-08: a blueprint weighs every style dimension (exploration) and names its lenses
          "exploration": {
              "motion_design": "kinetic headline split by letters with a 0.035 s stagger",
              "effects": "one light leak on the reveal, nothing on the other shots",
              "transitions": "a match cut from the plate edge into the next plate",
              "camera": "slow push inside the code plate, orbit on the 3D mark",
              "elements": "a drawn highlight box around the running test",
              "three_d": "the IRIS mark as a glossy turntable for the end card",
              "images_2d": "not here: the board itself is the image, no posters needed",
              "type": "Inter 760 for headlines, mono 28 px for code labels",
              "sound": "the owner's track, one riser into the reveal, a voice line at 12 s",
              "library": "start from kinetic-title-split and hero-object-turntable, save the end card"},
          "lenses": ["product-minimal", "cinematic-trailer"]}
    bp.update(over)
    return bp


@pytest.fixture
def svc(tmp_path, monkeypatch):
    s = bs.BoardService(base_dir=tmp_path)
    monkeypatch.setattr(bs, "_service", s)
    return s


def test_the_blueprint_diff_names_a_stale_export_and_keeps_the_plan_rows():
    """Depth floor, machine half (2026-12-08): the plan against the made video. B19's export
    was built from cut v25 while the agent read v28, and the cut's sound did not match the
    plan text - a row must say that, and say which claims it cannot check."""
    bp = _bp()
    obj = {"id": "v1", "head_version": 3}
    prog = {"reel": 1, "fps": 24, "size": [1920, 1080], "music": "media:track",
            "items": [{"id": "s1", "out": 45.0, "transition": {"kind": "cut"}}],
            "overlays": [], "audio": [{"src": "media:x"}], "subtitles": [], "layers": [],
            "mix": {"loudness": -14}}
    export = {"id": "v1-export", "meta": {"from_version": 2, "duration": 44.0}}
    rows = bpm._diff_video(bp, obj, prog, export, {"size": [1920, 1080], "fps": 24.0, "lufs": -13.5})
    by = {r["claim"]: r for r in rows}
    assert by["export from version"]["status"] == "changed"
    assert by["duration"]["status"] == "changed"
    assert by["size/fps"]["status"] == "aligned"
    assert by["loudness"]["status"] == "aligned"
    assert by["sound"]["status"] == "unverifiable"
    assert by["deliver part"]["status"] == "aligned"


def test_diff_without_a_video_plate_says_so(svc):
    ctx = bt.BoardToolContext(project_id="shop", turn_id="t1")
    r = bpm.board_blueprint({"op": "diff"}, ctx)
    assert r["ok"] is False and "video plate" in r["error"]


def test_acts_are_a_gate_per_act():
    """2026-12-08: the agent commits to a critic gate per act up front - seconds, look,
    parts and a measurable check - instead of judging the whole piece at the end."""
    bp = _bp()
    bp["acts"] = [{"id": "a1", "seconds": [0, 20], "look": "ink-hero", "parts": ["open", "tour"],
                   "check": "board_view shows the tour plates in 2 named regions"},
                  {"id": "a2", "seconds": [20, 45], "look": "paper-detail", "parts": ["cut"],
                   "check": "video_inspect at 30 s shows the cut with a caption"}]
    assert bpm.validate(bp)[0] == []
    assert any("acts:" in a for a in bpm.validate(_bp())[1])            # absent: advice, not a refusal
    bad = _bp()
    bad["acts"] = [{"id": "a1", "seconds": [20, 0], "look": "nope", "parts": ["ghost"], "check": "good"}]
    text = " ".join(bpm.validate(bad)[0])
    assert "seconds - [start, end] in order" in text
    assert "look - one of design.looks" in text
    assert "parts names unknown" in text
    assert "check - measurable" in text
    assert "every part in one act" in text


def test_the_whole_design_system_reaches_every_step():
    """B20 (2026-12-08): the design was 4725 chars and the brief cut it at 1500, so the parts
    never saw the second and third looks, the cut grammar, the finish or the sound."""
    bp = _bp()
    bp["design"]["filler"] = "x" * 2000
    bp["design"]["last_key"] = "reaches the step"
    text = bpm._brief(bp, "obj:x")
    assert "looks:" in text and "last_key" in text


def test_a_visual_blueprint_names_its_looks():
    """2026-12-08: a look is a named set of choices and each part names one - one look for
    the whole piece is flat. The count comes from the structure, so this checks the floor."""
    bp = _bp()
    bp["design"].pop("looks")
    for p in bp["parts"]:
        p.pop("look")
    text = " ".join(bpm.validate(bp)[0])
    assert "design.looks" in text and "look - name the look" in text
    bad = _bp()
    bad["parts"][0]["look"] = "nope"
    assert any("not in design.looks" in f for f in bpm.validate(bad)[0])
    assert bpm.validate(_bp())[0] == []


def test_a_timed_part_says_when():
    """Depth floor (2026-12-08): in a timed piece, a part that names no in/out, hold or sync
    point leaves the timing field empty - intent without timing is not a plan."""
    bp = _bp()
    bp["parts"][0]["details"] = ["headline 'One field' in #F5F5F7 at 120 px",
                                "the ember rule under the headline",
                                "the mark drawn in 3 strokes"]
    fix, _advice, _order = bpm.validate(bp)
    assert any("part open: timing" in f for f in fix)

    poster = _bp(goal="a printed poster for the studio wall", concept="one field, printed")
    poster["parts"][0]["details"] = ["headline 'One field' in #F5F5F7 at 120 px",
                                    "the ember rule under the headline",
                                    "the mark drawn in 3 strokes"]
    assert not any("timing" in f for f in bpm.validate(poster)[0])


def test_a_vague_blueprint_comes_back_with_a_fix_list():
    vague = _bp(design={"style": "nice"}, deliver="nowhere")
    vague["parts"][1]["details"] = ["make it look good", "smooth"]
    vague["parts"][2]["tools"] = ["video_plate"]
    fix, _advice, _order = bpm.validate(vague)
    text = " ".join(fix)
    assert "design" in text and "part tour: at least 3 concrete details" in text
    assert "no tool 'video_plate'" in text and "deliver" in text
    loop = _bp()
    loop["parts"][0]["after"] = ["cut"]
    assert any("loop" in f for f in bpm.validate(loop)[0])


def test_a_concrete_blueprint_passes_in_dependency_order():
    fix, advice, order = bpm.validate(_bp())
    assert fix == [] and [p["id"] for p in order] == ["open", "tour", "cut"]


def test_the_taste_draw_is_seeded_reproducible_and_editable():
    axes = bpm.taste_axes()
    assert len(axes) >= 8 and all(len(v) >= 4 for v in axes.values())
    a = bpm.seed({"seed": 42, "media": ["video"]}, "t-seed")
    b = bpm.seed({"seed": 42, "media": ["video"]}, "t-seed-2")
    assert a["taste"] == b["taste"] and a["lenses"] == b["lenses"] and a["lenses"][0].startswith("video/")
    assert bpm.turn_record("t-seed")["seed"] == 42


def test_an_unseeded_call_offers_sparks_without_assigning_a_style():
    """Owner 2026-12-10: random palettes/openings/pacing overrode the prompt and converged runs."""
    r = bpm.seed({"media": ["video"]}, "t-goal-first")
    assert r["taste"] == {} and r["lenses"] == []
    assert 2 <= len(r["sparks"]) <= 3 and r["lens_options"]
    assert "goal first" in r["note"].lower() and "discard" in r["note"].lower()


def test_write_stores_a_plate_and_queues_the_parts_once(svc):
    ctx = bt.BoardToolContext(project_id="shop", turn_id="t-bp")
    r = bt.run("board_blueprint", {"op": "write", "blueprint": _bp()}, ctx)
    assert r["ok"] and r["new_steps"] == ["open", "tour", "cut"]
    goals, brief = bpm.pop_pending("t-bp")
    assert [g["id"] for g in goals] == ["open", "tour", "cut"] and goals[2]["after"] == ["open", "tour"]
    assert "DELIVERS" in goals[2]["goal"] and "#F5F5F7" in goals[0]["goal"]
    assert "Design system" in brief and "#7C5CFF" in brief
    again = bt.run("board_blueprint", {"op": "write", "blueprint": _bp()}, ctx)
    assert again["ok"] and again["new_steps"] == []                    # revise: same parts are not re-added
    assert bt.run("board_blueprint", {"op": "read"}, ctx)["blueprint"]["concept"].startswith("one continuous")
    bad = bt.run("board_blueprint", {"op": "write", "blueprint": _bp(design={})}, ctx)
    assert bad["ok"] is False and bad["fix"]


def test_the_first_blueprint_is_saved_and_its_open_points_reach_the_part_that_makes_it(svc):
    """iris-529 was refused about 45 times and made no poster; iris-563 wrote a 10 s film's plan twice in full,
    4.5 minutes each. Owner 2026-12-16: save the first one, and do not lose quality. So no point of the detail
    standard may disappear: each is in the goal of the step that draws the part, or in every step's brief."""
    ctx = bt.BoardToolContext(project_id="shop", turn_id="t-once")
    bp = _bp(exploration={})
    bp["parts"][0]["check"] = "reads as a calm dark room"                     # no number, no exact words
    bp["parts"][1]["details"] = ["fly over the board"]                        # thin, and no seconds
    bp["design"]["looks"]["ink-hero"]["vignette"] = 3                         # a key the looks do not have
    r = bt.run("board_blueprint", {"op": "write", "blueprint": bp}, ctx)
    assert r["ok"] and len(r["new_steps"]) == 3, r
    goals, brief = bpm.pop_pending("t-once")
    by = {g["id"]: g["goal"] for g in goals}
    assert "no number, size or exact words" in by["open"] and "concrete details (has 0)" in by["tour"]
    assert "timing" in by["tour"] and "BEFORE you make this part" in by["tour"]
    assert "left these open" not in by["cut"]
    assert "unknown keys ['vignette']" in brief and "exploration" in brief
    fix, _advice, _order = bpm.validate(_bp(exploration={}))                  # the standard itself is unchanged
    assert fix


def test_a_still_is_not_asked_for_seconds(svc):
    bp = _bp()
    bp["parts"][0].update(media="image", tools=["image_edit"], details=["#0B0B0F field", "lamp at x 0.6", "120 px type"])
    r = bt.run("board_blueprint", {"op": "write", "blueprint": bp}, bt.BoardToolContext(project_id="shop", turn_id="t-s"))
    assert r["ok"] and "open" not in r


@pytest.mark.parametrize("broken, names", [
    ({"deliver": "nowhere"}, "deliver"), ({"design": {}}, "design"), ({"parts": []}, "parts"), ({"concept": ""}, "concept")])
def test_a_plan_no_step_can_follow_is_still_refused_every_time(svc, broken, names):
    ctx = bt.BoardToolContext(project_id="shop", turn_id="t-" + names)
    for _ in range(3):
        r = bt.run("board_blueprint", {"op": "write", "blueprint": _bp(**broken)}, ctx)
        assert r["ok"] is False and [f.split(":")[0] for f in r["fix"]] == [names], r
    for change in ({"tools": []}, {"after": ["ghost"]}, {"make": ""}):
        bp = _bp()
        bp["parts"][1].update(change)
        ctx2 = bt.BoardToolContext(project_id="shop", turn_id="t-" + names + next(iter(change)))
        assert bt.run("board_blueprint", {"op": "write", "blueprint": bp}, ctx2)["ok"] is False, change


def test_a_written_blueprint_becomes_the_plan(monkeypatch):
    from backend.agent.kernel.der import run as r

    d = QueueItem(step_id="direction", step_number=0, description="direction and blueprint")
    d._origin_kind = "direction"
    s1 = QueueItem(step_id="s1", step_number=1, description="capture the board", soft_depends_on=["direction"])
    s2 = QueueItem(step_id="s2", step_number=2, description="assemble the cut", depends_on=["s1"])
    q = DirectorQueue(objective="promo", items=[d, s1, s2])
    k = SimpleNamespace(conversation_id="t", _current_turn_id="turn-bp", _der_card_terminal_emitted=set(),
                        _der_expansion_count=0, _der_blueprint_count=0, _der_blueprint_brief="")
    goals = [{"id": p["id"], "goal": f"Make blueprint part {p['id']} on the board", "after": p["after"],
              "origin": "blueprint"} for p in _bp()["parts"]]
    monkeypatch.setattr(bpm, "pop_pending", lambda turn: (goals, "BLUEPRINT obj:x - Design system: ..."))
    r.der_settle_proposals(k, q, d, "concept ...", True, {"direction"}, None)
    new = [it for it in q.items if getattr(it, "_origin_kind", "") == "blueprint"]
    assert len(new) == 3
    ids = {g["id"]: it.step_id for g, it in zip(goals, new)}
    assert new[2].depends_on == [ids["open"], ids["tour"]]
    assert set(q.vetoed_ids) == {"s1", "s2"}                           # s2 needed s1 hard: it goes too
    assert all(it.approach.startswith("BLUEPRINT") for it in new)
    assert "direction" not in q.vetoed_ids


def test_the_brief_reaches_a_tool_calling_steps_prompt():
    from backend.agent.node_executor import _user_message
    from backend.tests._kernel_source import kernel_source

    msg = _user_message("make part open", "the task", [], 4000, brief="BLUEPRINT obj:x - palette #0B0B0F")
    assert "THE BRIEF THIS STEP BUILDS TO" in msg and "#0B0B0F" in msg
    assert "brief=_der_step_brief(item, _turn_id)" in kernel_source()   # B5: approach + board inventory


def test_the_direction_step_starts_with_the_tool_catalog():
    from backend.agent.kernel.der.run import DIRECTION_GOAL, der_seed_direction

    q = DirectorQueue(objective="promo", items=[QueueItem(step_id="s1", step_number=1, description="a"),
                                                 QueueItem(step_id="s2", step_number=2, description="b")])
    k = SimpleNamespace(conversation_id="t")
    der_seed_direction(k, q, SimpleNamespace(original_task="Make a product promo video of the whiteboard"))
    d = q.items[0]
    assert d.step_id == "direction" and "board_film" in d.approach and "video_export" in d.approach
    assert "board_blueprint op=write" in DIRECTION_GOAL and "op=seed" in DIRECTION_GOAL


# ── long work continues (B2, 2026-12-07) ───────────────────────────────────────
# Measured: blueprint part x12 (stage the board) used its 13 calls, every one a board_add or
# board_task that succeeded; as a non-critical step its stop only aborted the 6 parts after
# it, and the turn ended with 2 of 8 parts made.

def _failing_kernel(monkeypatch, graft_attempts=0):
    from backend.agent.agent_kernel import AgentKernel

    k = AgentKernel.__new__(AgentKernel)
    k.conversation_id, k.session_id = "t-cont", "t-cont"
    k._der_work_units = 10_000
    seen = {}
    child = QueueItem(step_id="x12_c1", step_number=12, description="continue staging", is_subloop=True)
    monkeypatch.setattr(k, "_split_step", lambda *a, **kw: [child], raising=False)
    monkeypatch.setattr(k, "_der_live_cad_state", lambda *a, **kw: {}, raising=False)
    monkeypatch.setattr(k, "_verified_fraction", lambda *a, **kw: 0.0, raising=False)
    monkeypatch.setattr(k, "_der_consult_routing", lambda *a, **kw: None, raising=False)

    def _amend(children, *a, continuation=False, **kw):
        seen["continuation"] = continuation
        return True

    monkeypatch.setattr(k, "_der_amend_graph", _amend, raising=False)
    return k, seen, child


def _queue_with(item, graft_attempts=0):
    nxt = QueueItem(step_id="x13", step_number=13, description="lay the plates out", depends_on=[item.step_id])
    q = DirectorQueue(objective="promo", items=[item, nxt])
    q.graft_attempts = graft_attempts
    return q


def test_a_step_stopped_while_producing_continues_even_when_not_critical(monkeypatch):
    from backend.agent.der_constants import DER_MAX_GRAFTS

    k, seen, _child = _failing_kernel(monkeypatch)
    it = QueueItem(step_id="x12", step_number=12, description="stage the board", critical=False)
    it.node_calls = [("board_add", True)] * 10 + [("board_task", True)] * 3
    q = _queue_with(it, graft_attempts=DER_MAX_GRAFTS)        # the repair budget is spent
    k._der_handle_step_failure(it, q, SimpleNamespace(original_task="promo"), "t-cont", "turn",
                               None, step_result="closed (step call limit reached (13 calls))")
    assert seen.get("continuation") is True
    assert q.graft_attempts == DER_MAX_GRAFTS                  # a continuation is not a repair
    assert "x13" not in q.failed_ids                           # the next part waits, it is not aborted


def test_a_non_productive_failure_of_a_minor_step_still_aborts(monkeypatch):
    k, seen, _child = _failing_kernel(monkeypatch)
    it = QueueItem(step_id="x12", step_number=12, description="stage the board", critical=False)
    it.node_calls = [("board_read", True)] * 13
    q = _queue_with(it)
    k._der_handle_step_failure(it, q, SimpleNamespace(original_task="promo"), "t-cont", "turn",
                               None, step_result="closed (step call limit reached (13 calls))")
    assert "continuation" not in seen and "x13" in q.failed_ids


def test_continuations_do_not_spend_the_repair_bound_and_parts_are_critical():
    from backend.tests._kernel_source import kernel_function_source

    src = kernel_function_source("_der_amend_graph")
    assert "and not continuation" in src and "if not continuation:" in src
    from backend.agent.kernel.der import run as r

    q = DirectorQueue(objective="promo", items=[QueueItem(step_id="d", step_number=0, description="d")])
    k = SimpleNamespace(conversation_id="t", _current_turn_id="t-crit", _der_card_terminal_emitted=set())
    new = r.der_expand_graph(k, q, [{"goal": "Make blueprint part one on the board"}], origin="blueprint",
                             critical=True, counter="_der_blueprint_count")
    assert q.items[-1].step_id == new[0] and q.items[-1].critical is True


def test_a_blueprint_supersedes_the_same_steps_loose_goals(monkeypatch):
    """B3 (2026-12-07): the direction step proposed 3 staging goals AND a blueprint with a
    staging part; the loose goals built the content first and the blueprint part found it
    done, made nothing, and was failed and repaired twice."""
    from backend.agent.kernel.der import run as r

    d = QueueItem(step_id="direction", step_number=0, description="direction and blueprint")
    d._origin_kind = "direction"
    d.proposed_goals = [{"goal": "Stage a realistic demo project on the board"}]
    q = DirectorQueue(objective="promo", items=[d])
    k = SimpleNamespace(conversation_id="t", _current_turn_id="turn-sup", _der_card_terminal_emitted=set(),
                        _der_expansion_count=0, _der_blueprint_count=0, _der_blueprint_brief="")
    goals = [{"id": p["id"], "goal": f"Make blueprint part {p['id']} on the board", "after": p["after"],
              "origin": "blueprint"} for p in _bp()["parts"]]
    monkeypatch.setattr(bpm, "pop_pending", lambda turn: (goals, "BLUEPRINT obj:x"))
    r.der_settle_proposals(k, q, d, "concept", True, {"direction"}, None)
    kinds = [getattr(it, "_origin_kind", "") for it in q.items[1:]]
    assert kinds == ["blueprint"] * 3 and d.proposed_goals == []


def test_a_bound_stop_is_a_fact_not_words():
    """B3 (2026-12-07): part x13 made images and motion graphics, hit its 12-call limit, and
    closed with the model's own `STATUS: failed: ...` text - which replaced "step call limit
    reached" in the result, so the producing-stop check never matched and no continuation ran."""
    import inspect

    from backend.agent import node_executor as ne
    from backend.agent.kernel.der.physics import _der_productive_stop
    from backend.tests._kernel_source import kernel_source

    it = QueueItem(step_id="x13", step_number=13, description="make the graphics")
    it.node_calls = [("image_edit", True), ("video_graphic", True)]
    it.bound_stop = True
    assert _der_productive_stop(it, "verify_failed", "STATUS: failed: two cards still missing")
    it.bound_stop = False
    assert not _der_productive_stop(it, "verify_failed", "STATUS: failed: two cards still missing")
    assert 'bound_stop=(not ok) and progress["stop"] != "stall"' in inspect.getsource(ne.run_node)
    assert 'item.bound_stop = bool(getattr(result, "bound_stop", False))' in kernel_source()


def test_a_producing_stop_is_never_read_as_an_unrecoverable_cause(monkeypatch):
    """B4 (2026-12-07): part x15 made 11 plates, hit its call limit and closed with its own
    words "cut off at the tool-call limit ... still missing"; the terminal-failure reading of
    that text blocked the continuation and aborted the 6 parts after it."""
    k, seen, _child = _failing_kernel(monkeypatch)
    it = QueueItem(step_id="x15", step_number=15, description="stage the board", critical=True)
    it.node_calls = [("board_add", True)] * 11
    it.bound_stop = True
    q = _queue_with(it)
    text = ("Step was cut off at the tool-call limit. Here's what landed on the board and what's still "
            "missing.\n\nDone this step:\n- board_add x11\n\nSTATUS: failed: the diagram and the page are "
            "still missing; no such file or directory for the page asset")
    k._der_handle_step_failure(it, q, SimpleNamespace(original_task="promo"), "t-cont", "turn", None,
                               step_result=text)
    assert seen.get("continuation") is True and "x13" not in q.failed_ids



# ── B5 (2026-12-07): the board is the record ───────────────────────────────────

def test_plan_cards_are_not_content_and_a_part_sees_the_board(svc):
    """B5: 18 of 23 plates in the build region were plan cards (9 superseded); a part asked to
    arrange "every staged plate" searched for its content with board_find for four attempts."""
    from backend.agent.kernel.der.node import _der_step_brief

    ctx = bt.BoardToolContext(project_id="shop", turn_id="t-inv")
    svc.upsert("shop", kind="task", title="old sketch step", object_id="task:card_x:1", status="superseded",
               by="agent", source={"card_id": "card_x", "plan_title": "p"})
    svc.upsert("shop", kind="task", title="live plan step", object_id="task:card_x:2", status="backlog",
               by="agent", source={"card_id": "card_x", "plan_title": "p"})
    bt.run("board_add", {"kind": "code", "title": "sync.ts", "body": "export const x = 1"}, ctx)
    r = bt.run("board_read", {}, ctx)
    kinds = [p["kind"] for ps in r["regions"].values() for p in ps]
    assert kinds == ["code"] and r["keel"]["keel:plan_superseded"] == 1
    plan_lines = [x for v in r["keel"]["keel:plan"].values() for x in v]
    assert any("live plan step" in x for x in plan_lines) and not any("old sketch step" in x for x in plan_lines)
    bt.run("board_blueprint", {"op": "write", "blueprint": _bp()}, ctx)
    it = QueueItem(step_id="x1", step_number=1, description="make a part", approach="BLUEPRINT obj:y")
    it._origin_kind = "blueprint"
    brief = _der_step_brief(it, "t-inv")
    assert brief.startswith("BLUEPRINT obj:y") and "ON THE BOARD NOW" in brief and "code: sync.ts" in brief
    assert "old sketch step" not in brief and "live plan step" not in brief


def test_parts_in_any_shape_and_a_check_must_be_measurable():
    as_dict = _bp(parts={p["id"]: {k: v for k, v in p.items() if k != "id"} for p in _bp()["parts"]})
    assert bpm.validate(as_dict)[0] == []
    import json as _json

    assert bpm.validate(_bp(parts=_json.dumps(_bp()["parts"])))[0] == []
    vague = _bp()
    vague["parts"][1]["check"] = "the field reads as clean and readable"
    assert any(f.startswith("part tour: check - ") for f in bpm.validate(vague)[0])


def test_a_producing_stop_is_progress_for_the_turn_clock(monkeypatch):
    """B5: the turn ended at 20 min ("ran out of time") while a part was producing through
    continuations - only a completed step reset the stagnation window."""
    k, seen, _child = _failing_kernel(monkeypatch)
    k._der_last_progress = 0.0
    it = QueueItem(step_id="x15", step_number=15, description="compose the field", critical=True)
    it.node_calls = [("board_layout", True)] * 12
    it.bound_stop = True
    k._der_handle_step_failure(it, _queue_with(it), SimpleNamespace(original_task="promo"), "t", "turn", None,
                               step_result="STATUS: failed: two regions still overlap")
    assert seen.get("continuation") is True and k._der_last_progress > 0.0



# ── B6 (2026-12-07) ────────────────────────────────────────────────────────────

def test_a_check_names_a_look_tool_not_a_script():
    """B6: parts wrote their own checker scripts (cardcheck.py, check_shape.py) and probed for
    OCR to satisfy "measurable" checks; the look tools already show the step its result."""
    scripted = _bp()
    scripted["parts"][0]["check"] = "python tools/cardcheck.py prints 3 cards at 1920x1080"
    assert any("part open: check - name the look tool" in f for f in bpm.validate(scripted)[0])
    assert bpm.validate(_bp())[0] == []          # "... with video_inspect" passes


def test_a_size_as_text_is_a_size():
    from backend.workspace.video_tools import _size_of, parse_wh

    assert parse_wh("1920x1080") == [1920, 1080] and parse_wh("1080 x 1920") == [1080, 1920]
    assert parse_wh("banana") is None and _size_of("vertical") == [1080, 1920]


def test_a_size_written_as_a_list_text_is_a_size():
    """B17 (2026-12-08): the agent sent size as the text "[1080, 1350]"; image_edit refused
    it three times, then the failure budget banned the tool for the rest of the turn."""
    from backend.workspace.video_tools import parse_wh

    assert parse_wh("[1080, 1350]") == [1080, 1350]
    assert parse_wh("1080,1350") == [1080, 1350]
    assert parse_wh([1080, 1350]) == [1080, 1350]
    assert parse_wh("[banana]") is None


def test_board_steps_keep_the_desktop_tools_out_unless_the_goal_names_the_desktop():
    from backend.agent.kernel.der.node import _DESKTOP_RE
    from backend.tests._kernel_source import kernel_source

    assert "_menu -= set(NODE_SCREEN_TOOLS)" in kernel_source()
    assert not _DESKTOP_RE.search("Make the two cards and look at their frames")
    assert _DESKTOP_RE.search("take a screenshot of my desktop and film it")


def test_a_failed_desktop_screenshot_is_a_failure():
    import inspect

    from backend.agent.tool_bridge import AgentToolBridge

    src = inspect.getsource(AgentToolBridge._execute_tool_dispatch)
    assert '"Vision unavailable" in _head' in src and '"success": False' in src


def test_parts_are_told_to_batch_and_keep_one_plate(svc):
    """B6: the assembly part added one clip per video_edit call (19 calls, six continuations)
    and another part made a second video plate with the same title."""
    ctx = bt.BoardToolContext(project_id="shop", turn_id="t-batch")
    bt.run("board_blueprint", {"op": "write", "blueprint": _bp()}, ctx)
    inv = bpm.inventory("t-batch")
    assert inv.endswith(bpm.BATCH_NOTE) and "items=[...]" in inv and "never create a second one" in inv
    assert bpm.catalog_text().startswith("WORK IN BATCHES")


def test_a_review_of_a_draft_reviews_its_program(svc):
    """B6 (2026-12-08): video_review got "obj:<id>-draft" (the exported FILE) and refused it -
    "is a video file, not an edit program" - so the review-and-push loop stalled."""
    from backend.workspace import video_tools as vt

    ctx = bt.BoardToolContext(project_id="shop", turn_id="t-rev")
    made = bt.run("video_edit", {"op": "create", "title": "promo cut", "size": "1920x1080"}, ctx)
    assert made["ok"], made
    pid = bt._oid(made["address"], ctx)
    svc.upsert("shop", kind="video", title="promo cut (draft)", object_id=f"{pid}-draft", body="not json",
               by="agent")
    _obj, prog, *_ = vt._load(ctx, f"obj:{pid}-draft")
    assert prog.get("reel") == 1 and prog["size"] == [1920, 1080]


def test_the_stuck_gate_never_replaces_open_blueprint_parts():
    """B7 (2026-12-08): during long production the goal's facts stay uncovered until the
    export; the streak gate's coverage arm read that as stuck and its re-plan REPLACED the 9
    open blueprint parts with a fresh sketch, twice. While parts are open, no re-plan."""
    from backend.tests.contract.test_streak_gate_waits_for_plan_contract import _Kernel, _plan, _queue

    k = _Kernel()
    q = _queue(settled=3)
    part = QueueItem(step_id="x8", step_number=8, description="Make blueprint part 'stage' on the board")
    part._origin_kind = "blueprint"
    q.items.append(part)
    assert not k._der_streak_gate(_plan(), q, "sess") and k.steering_calls == []
    q.completed_ids.append("x8")                                  # the parts settled: the gate decides again
    assert k._der_streak_gate(_plan(), q, "sess") and len(k.steering_calls) == 1


def test_a_foreign_tool_name_is_advice_when_the_part_has_a_real_tool():
    """B8 (2026-12-08): a sound blueprint was refused twice over tool names ("tools mu...") and
    the direction step gave up - the turn ran on the planner's sketch."""
    bp = _bp()
    bp["parts"][0]["tools"] = ["video_graphic (custom motion)", "javascript", "tools.video_edit"]
    fix, advice, order = bpm.validate(bp)
    assert fix == [] and any("no tool 'javascript'" in a for a in advice)
    assert order[0]["tools"] == ["video_graphic", "video_edit"]
    only_foreign = _bp()
    only_foreign["parts"][0]["tools"] = ["ffmpeg", "javascript"]
    assert any("part open: tools - which IRIS tools" in f for f in bpm.validate(only_foreign)[0])


def test_a_layer_field_given_as_json_text_never_breaks_an_export(svc, tmp_path):
    """B8 (2026-12-08): layer l21 stored effects as JSON TEXT ('{"shadow": 0.6}'); the export
    read fx.get(...) and every export after that edit crashed (AttributeError) while the step
    log said "ok" - the cut was never finished."""
    import json as _json

    from backend.workspace import video_tools as vt
    from backend.workspace.media import layers as lay

    assert lay.normalize_layer({"effects": '{"shadow": 0.6}', "enter": "rise"}) == {
        "effects": {"shadow": 0.6}, "enter": {"anim": "rise"}}
    assert lay.validate_layer({"type": "text", "effects": "shadow please"}, "layer")
    ctx = bt.BoardToolContext(project_id="shop", turn_id="t-fx")
    made = bt.run("video_edit", {"op": "create", "title": "cut"}, ctx)
    pid = bt._oid(made["address"], ctx)
    card = bt.run("video_card", {"style": "title", "headline": "One field"}, ctx)
    if not card.get("ok"):
        import pytest as _pytest
        _pytest.skip(f"no renderer here: {card.get('error')}")
    bt.run("video_edit", {"op": "add", "object_id": made["address"], "clip": card["media"], "seconds": 2}, ctx)
    r = bt.run("video_edit", {"op": "layer_add", "object_id": made["address"], "type": "text", "text": "Hi",
                              "at": 0, "length": 1, "effects": '{"shadow": 0.6}'}, ctx)
    assert r["ok"], r
    data = svc.read("shop")
    prog = _json.loads(data["heads"][pid]["body"])
    assert prog["layers"][-1]["effects"] == {"shadow": 0.6}
    prog["layers"][-1]["effects"] = '{"shadow": 0.6}'            # a layer stored before the fix
    svc.upsert("shop", object_id=pid, kind="video", title="cut", body=_json.dumps(prog), by="agent")
    _obj, prog2 = vt._load(ctx, pid)
    vt._resolved(ctx, prog2, render=True, tmp=tmp_path, stills=[], graphics=[])


def test_a_write_that_sends_only_its_fixes_keeps_the_rest(svc):
    """B9 (2026-12-08): after a fix list the direction step re-sent only the corrected parts and
    the write was refused for a missing goal, concept and design it had already written."""
    ctx = bt.BoardToolContext(project_id="shop", turn_id="t-merge")
    first = _bp()
    first["parts"][1]["tools"] = []                                # refused: nothing can make it
    r1 = bt.run("board_blueprint", {"op": "write", "blueprint": first}, ctx)
    assert r1["ok"] is False and any("part tour: tools" in f for f in r1["fix"])
    fixed = dict(_bp()["parts"][1])                                 # the corrected part only
    r2 = bt.run("board_blueprint", {"op": "write", "blueprint": {"parts": [fixed]}}, ctx)
    assert r2["ok"], r2
    assert r2["order"] == ["open", "tour", "cut"]
    assert bt.run("board_blueprint", {"op": "read"}, ctx)["blueprint"]["concept"].startswith("one continuous")


def test_a_board_tool_failure_is_a_failed_call():
    """B6/B8 (2026-12-08): a board/media tool answers {"ok": false, ...}; the node's failure
    test read only "success", so failed exports were logged "-> ok", counted as producing and
    retried blind."""
    from backend.agent.node_executor import _failed

    assert _failed({"ok": False, "error": "AttributeError: 'str' object has no attribute 'get'"})
    assert not _failed({"ok": True, "media": "media:abc"})
    assert _failed({"success": False}) and not _failed({"success": True, "returncode": 0})
    assert _failed({"error": "Tool execution failed: 'error'"})          # B11: a crashed dispatch
    assert not _failed({"success": True, "error": None})


def test_parts_beside_the_blueprint_or_under_another_name_are_the_parts(svc):
    """B10 (2026-12-08): two writes were refused "2 to 12 parts" - the parts came next to the
    blueprint object or under another name; the refusal did not say what it got."""
    ctx = bt.BoardToolContext(project_id="shop", turn_id="t-alias")
    full = _bp()
    head = {k: v for k, v in full.items() if k != "parts"}
    r = bt.run("board_blueprint", {"op": "write", "blueprint": head, "parts": full["parts"]}, ctx)
    assert r["ok"], r
    ctx2 = bt.BoardToolContext(project_id="shop", turn_id="t-alias2")
    r2 = bt.run("board_blueprint", {"op": "write", "blueprint": dict(head, shots=full["parts"])}, ctx2)
    assert r2["ok"], r2
    ctx3 = bt.BoardToolContext(project_id="shop", turn_id="t-alias3")
    r3 = bt.run("board_blueprint", {"op": "write", "blueprint": head}, ctx3)
    assert r3["ok"] is False and any("the blueprint's fields" in f for f in r3["fix"])


def test_a_measurable_check_gets_its_look_tool_added():
    """B10 (2026-12-08): six parts were refused only for not naming the look tool - a round trip
    per write. A measurable check gets the tool its media needs; a script or a vague check is
    still refused."""
    bp = _bp()
    bp["parts"][0]["check"] = "the headline reads 'Think on one canvas' at 0.4 s"
    bp["parts"][0]["media"] = "page"
    fix, advice, order = bpm.validate(bp)
    assert fix == [] and order[0]["check"].endswith("(look with page_check)")
    assert any("added the look tool page_check" in a for a in advice)


def test_a_tool_that_fails_without_an_error_field_reports_why(monkeypatch):
    """B11 (2026-12-08): an export that rendered but failed its checks answered
    {"ok": false, "problems": [...]}; the bridge read out["error"], raised KeyError, and the
    step saw "Tool execution failed: 'error'" instead of the problems."""
    import asyncio
    import inspect

    from backend.agent.tool_bridge import AgentToolBridge
    from backend.workspace import board_tools as _bt
    from backend.workspace import video_tools as vt

    monkeypatch.setattr(_bt, "run", lambda *a, **k: {"ok": False, "problems": ["loudness -19.0 LUFS, target -14"]})
    b = AgentToolBridge.__new__(AgentToolBridge)
    b._session_project_ids, b._session_projects = {}, {}
    b._live_turn_id = lambda sid: "t"
    r = asyncio.run(b._execute_board_tool("video_export", {}, "s"))
    assert r["success"] is False and "loudness" in r["error"]
    assert '"exported, but the checks found problems: "' in inspect.getsource(vt.video_export)


# ── owner feedback 2026-12-08: accents, features, studio, variety ──────────────

def _prog(n, fx_on, shows=()):
    items = [{"id": f"s{i}", "clip": f"media:c{i}", "out": 3.0 + (i % 3), "motion": {"zoom": [1, 1.1]},
              **({"effects": {"shake": 0.4}} if i in fx_on else {})} for i in range(n)]
    index = {f"media:c{i}": {"tool": "board_film", "content_plates": 9,
                              **({"shows": [shows[i]]} if i < len(shows) else {})} for i in range(n)}
    return {"items": items, "look": "punch", "music": {"src": "m"}}, index


def test_effects_on_every_beat_are_wallpaper_not_style():
    """B12: a screen shake on every beat-matched clip for the whole video; the critic's style
    score rose with the share of shots carrying an effect - it paid for wallpaper."""
    from backend.workspace.media.review import review_program

    every, idx = _prog(8, set(range(8)))
    accents, idx2 = _prog(8, {0, 5})
    r_every = review_program(every, idx, 30.0)
    r_acc = review_program(accents, idx2, 30.0)
    assert r_acc["scores"]["style"] > r_every["scores"]["style"]
    assert any("wallpaper" in n["finding"] for n in r_every["notes"])
    assert not any("wallpaper" in n["finding"] for n in r_acc["notes"])


def test_the_critic_counts_features_shown_up_close():
    from backend.workspace.media.review import FEATURES_TARGET, review_program

    one, idx = _prog(8, {0}, shows=["code"] * 8)
    many, idx2 = _prog(8, {0}, shows=["code", "diff", "page", "task", "diagram", "image", "comment", "code"])
    r1, r2 = review_program(one, idx, 30.0), review_program(many, idx2, 30.0)
    assert r1["scores"]["features"] == round(1 / FEATURES_TARGET, 2) and r2["scores"]["features"] == 1.0
    assert any(n["area"] == "features" for n in r1["notes"])


def test_a_film_take_records_the_plates_it_shows(svc):
    from backend.workspace import video_tools as vt

    ctx = bt.BoardToolContext(project_id="shop", turn_id="t-show")
    code = bt.run("board_add", {"kind": "code", "title": "sync.ts", "body": "x"}, ctx)
    page = bt.run("board_add", {"kind": "page", "title": "dash", "body": "<p>hi</p>"}, ctx)
    steps = [{"at": 0, "do": "inside", "arg": vt._stage_arg(code["address"], ctx)},
             {"at": 2, "do": "region", "arg": "build"},
             {"at": 3, "do": "frame", "arg": [vt._stage_arg(page["address"], ctx)]}]
    got = vt._shown(steps, ctx)
    assert got["shows"] == ["code", "page"] and len(got["shows_plates"]) == 2


def test_a_product_blueprint_names_its_features_and_weighs_concepts():
    from backend.agent.kernel.der.run import DIRECTION_GOAL

    no_feats = _bp()
    no_feats.pop("features")
    assert any(f.startswith("features: at least") for f in bpm.validate(no_feats)[0])
    _fix, advice, _o = bpm.validate(_bp())
    assert any(a.startswith("alternatives:") for a in advice)
    with_alts = _bp(alternatives=["a fast tour across one living field of plates",
                                  "a day in the life of one developer using it"])
    assert not any(a.startswith("alternatives:") for a in bpm.validate(with_alts)[1])
    poster = _bp(goal="a calm poster for the office wall about focus", deliver="cut")
    poster.pop("features")
    assert not any(f.startswith("features") for f in bpm.validate(poster)[0])   # not a product piece
    assert "alternatives" in DIRECTION_GOAL and "key features" in DIRECTION_GOAL and "studio" in DIRECTION_GOAL


def test_a_rewrite_with_new_part_ids_replaces_the_parts():
    """B13 (2026-12-08): a rewrite whose parts were renamed was appended to the old ones
    (13 -> 24 -> 32 parts) and refused again and again."""
    prev = _bp()
    renamed = [dict(p, id=f"n-{p['id']}") for p in _bp()["parts"][:2]]
    merged = bpm._merge_attempt({"parts": renamed}, prev)
    assert [p["id"] for p in merged["parts"]] == ["n-open", "n-tour"]
    fixed_one = [dict(_bp()["parts"][1], check="board_film shows 3 plates")]
    merged2 = bpm._merge_attempt({"parts": fixed_one}, prev)
    assert [p["id"] for p in merged2["parts"]] == ["open", "tour", "cut"]


def test_a_failed_turns_reply_names_steps_in_short_lines():
    """B6/B12 (2026-12-08): a failed turn's reply quoted the direction goal and the blueprint
    part goals verbatim - paragraphs of instructions instead of what was done."""
    from backend.agent.agent_kernel import AgentKernel
    from backend.agent.kernel.der.report import _step_label
    from backend.agent.kernel.der.run import DIRECTION_GOAL

    d = QueueItem(step_id="direction", step_number=0, description=DIRECTION_GOAL)
    d._origin_kind = "direction"
    part = QueueItem(step_id="x9", step_number=9,
                     description="Make blueprint part 'open' on the board (video): the hook\nEvery detail, exactly:\n- a\n- b")
    q = DirectorQueue(objective="promo", items=[d, part])
    reply = AgentKernel._der_deterministic_success_summary(SimpleNamespace(original_task="promo"), [], q)
    assert "You run a whole studio" not in reply and "Every detail, exactly" not in reply
    assert "Planned the piece" in reply and "Make blueprint part 'open'" in reply
    assert len(_step_label(QueueItem(step_id="s", step_number=1, description="x" * 400))) <= 160


def test_a_blueprint_part_gets_a_departments_budget():
    """B5-B12: parts ran 3-6 continuations under the general 12-call cap."""
    from backend.agent.kernel.der.node import _der_node_budget
    from backend.tests._kernel_source import kernel_source

    part = QueueItem(step_id="x1", step_number=1, description="cut the film")
    part._origin_kind = "blueprint"
    assert _der_node_budget(part)["max_calls"] >= 24 and _der_node_budget(part)["budget_s"] >= 600
    # owner 2026-12-08: every node runs on the progress window, not only blueprint parts
    assert _der_node_budget(QueueItem(step_id="s1", step_number=1, description="read a file"))["stall_calls"] > 0
    assert "**_der_node_budget(item)" in kernel_source()


def test_a_feature_may_name_its_part_loosely():
    """B14 (2026-12-08): 15 refusals - features named parts by a longer name or a description."""
    bp = _bp()
    bp["features"][0]["part"] = "tour - the camera flight"
    bp["features"][1]["part"] = ["tour", "the cut of the promo film"]
    fix, _a, _o = bpm.validate(bp)
    assert fix == [], fix
    assert bp["features"][0]["part"] == "tour" and bp["features"][1]["part"] == ["tour", "cut"]
    bad = _bp()
    bad["features"][0]["part"] = "nothing like any part"
    assert any("features 'one field': part" in f for f in bpm.validate(bad)[0])


def test_a_blueprint_weighs_every_style_dimension_without_forcing_one():
    """Owner 2026-12-08: no medium is hard-coded (a 3D-required rule was rejected); the blueprint
    instead shows every style dimension was CONSIDERED - motion design, effects, transitions,
    camera, elements, 3D, 2D images, type, sound, library - and "not here: why" is an answer."""
    bp = _bp()
    del bp["exploration"]
    fix, _a, _o = bpm.validate(bp)
    assert any(f.startswith("exploration:") and "three_d" in f and "motion_design" in f for f in fix)
    thin = _bp()
    thin["exploration"]["camera"] = "yes"
    assert any("camera" in f for f in bpm.validate(thin)[0] if f.startswith("exploration:"))
    ok = _bp()
    ok["exploration"]["three_d"] = "not here: the piece is a voice memo with no picture"
    assert not [f for f in bpm.validate(ok)[0] if f.startswith("exploration:")]
    as_list = _bp(exploration=[{"dimension": k, "idea": v} for k, v in _bp()["exploration"].items()])
    assert not [f for f in bpm.validate(as_list)[0] if f.startswith("exploration:")]


def test_a_check_that_names_a_look_tool_is_not_a_script_for_a_file_name():
    """B22 (2026-12-09): the demo project was a code file `atlas/retry.py`. The part's check named
    board_view and was refused as a checker script five times (the `.py` of the file name
    matched the script rule before the look tool was read); the direction step closed and the
    film ran with NO blueprint. A word that RUNS a checker is still refused whatever else the
    check says, and the refusal names the word that triggered it."""
    named = _bp()
    named["parts"][0]["check"] = "board_view shows the retry.py plate beside the diff plate, 2 plates at 1.0 s"
    assert not [f for f in bpm.validate(named)[0] if "check" in f], bpm.validate(named)[0]
    runs = _bp()
    runs["parts"][0]["check"] = "board_view shows 3 cards after run_command python tools/cardcheck.py"
    refused = [f for f in bpm.validate(runs)[0] if "check - name the look tool" in f]
    assert refused and "'run_command'" in refused[0], refused


def test_exploration_in_a_nested_shape_is_read():
    """B22 (2026-12-09): the exploration came as a nested map; every dimension read "missing or
    thin" in the last two refusals. The shape is not the standard (B5, B13)."""
    flat = _bp()["exploration"]
    nested = _bp(exploration={"dimensions": {k: {"idea": v} for k, v in flat.items()}})
    assert not [f for f in bpm.validate(nested)[0] if f.startswith("exploration:")], bpm.validate(nested)[0]
    inner = _bp(exploration={k: {"choice": v} for k, v in flat.items()})
    assert not [f for f in bpm.validate(inner)[0] if f.startswith("exploration:")]
    strings = _bp(exploration=[f"{k}: {v}" for k, v in flat.items()])
    assert not [f for f in bpm.validate(strings)[0] if f.startswith("exploration:")]
    missing = _bp(exploration={"dimensions": {k: v for k, v in flat.items() if k != "camera"}})
    assert any("camera" in f for f in bpm.validate(missing)[0] if f.startswith("exploration:"))


def test_the_delivery_comes_last_when_the_plan_forgets_to_say_so():
    """iris-567 (Inkling): the delivery named no part before it, ran first and exported an empty cut."""
    bp = _bp()
    bp["parts"] = [dict(bp["parts"][2], after=[]), dict(bp["parts"][0]), dict(bp["parts"][1], after=["open"])]
    fix, _advice, order = bpm.validate(bp)
    assert not fix and [p["id"] for p in order] == ["open", "tour", "cut"]
