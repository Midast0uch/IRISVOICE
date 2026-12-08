"""Graph expansion (2026-12-07, owner: "DER shouldn't be constricted to add steps only on
failure ... our DAG is dynamic, not forced to be linear").

Measured on promo gate A13: the plan grew only through failure repairs (3 RESOLVE
amendments); a step that learned "the board is empty" had no way to add "stage the board"
before the filming steps, and the creative direction was fixed at plan time, before any
exploration. These pins hold the seams:
  - soft (order-only) dependencies: wait for a step to SETTLE, never die with it;
  - der_expand_graph: after/before edges, pending deps allowed, cycle + duplicate refusal,
    its own bounds, refused once the turn ended;
  - a creative turn starts with a direction node the planned roots wait for;
  - plan_expand is recorded by the node and grafted on the loop thread when it settles;
  - the friction fixes: tool_help, media deadlines, board content warnings, the Workbench
    interpreter that can import the app's packages.
"""
from __future__ import annotations

import sys
from types import SimpleNamespace

from backend.agent.der_loop import DirectorQueue, QueueItem


def _q(*items):
    return DirectorQueue(objective="make a promo video of the whiteboard", items=list(items))


def _it(sid, deps=(), soft=()):
    return QueueItem(step_id=sid, step_number=0, description=f"goal {sid} of the work",
                     depends_on=list(deps), soft_depends_on=list(soft))


def _kernel():
    return SimpleNamespace(conversation_id="t-exp", _current_turn_id="turn-1",
                           _der_card_terminal_emitted=set(), _der_expansion_count=0)


# ── soft dependencies ──────────────────────────────────────────────────────────

def test_a_soft_dependency_waits_for_settle_and_survives_failure():
    q = _q(_it("stage"), _it("film", soft=["stage"]))
    assert q.next_ready().step_id == "stage"
    assert q.next_ready(exclude={"stage"}) is None           # film waits while stage runs
    q.mark_failed("stage")
    assert q.abort_descendants("stage") == []                # a soft edge never aborts
    assert q.next_ready().step_id == "film"                  # settled (failed) -> film runs
    assert [i.step_id for i in q.all_ready_items()] == ["film"]


def test_a_hard_dependency_still_aborts():
    q = _q(_it("a"), _it("b", deps=["a"]))
    q.mark_failed("a")
    assert q.abort_descendants("a") == ["b"]


# ── der_expand_graph ───────────────────────────────────────────────────────────

def test_expansion_grafts_after_and_before_edges_on_pending_work():
    from backend.agent.kernel.der.run import der_expand_graph

    q = _q(_it("direction"), _it("s1", soft=["direction"]), _it("s2", deps=["s1"]))
    k = _kernel()
    new = der_expand_graph(k, q, [{"goal": "Stage real content on the board before filming it",
                                   "before": ["s1"], "why": "the board is empty"}],
                           proposer="direction", proposer_ok=True, inflight={"direction"})
    assert len(new) == 1
    x = next(i for i in q.items if i.step_id == new[0])
    assert x.depends_on == ["direction"] and x.critical is False
    assert new[0] in q.items[1].soft_depends_on              # s1 now waits for it
    assert x._expansion["why"] == "the board is empty" and x._expansion["proposer"] == "direction"
    # a goal may wait on a PENDING step (the failure-only amend path refused this)
    new2 = der_expand_graph(k, q, [{"goal": "Review the cut and push its weakest part", "after": ["s2"]}],
                            proposer="direction", inflight={"direction"})
    assert next(i for i in q.items if i.step_id == new2[0]).depends_on == ["s2"]
    assert k._der_expansion_count == 2


def test_expansion_refuses_cycles_duplicates_and_bounds():
    from backend.agent.kernel.der import run as r

    q = _q(_it("a"), _it("b", deps=["a"]))
    k = _kernel()
    # new goal after b, before a: a is an ancestor of b -> the before edge is dropped
    new = r.der_expand_graph(k, q, [{"goal": "Polish the result of step b", "after": ["b"], "before": ["a"]}],
                             proposer="b")
    assert new and q.items[0].soft_depends_on == []
    # the same goal again is a duplicate
    assert r.der_expand_graph(k, q, [{"goal": "polish the result of step b!"}], proposer="b") == []
    many = [{"goal": f"Make distinct part number {n} of the piece"} for n in range(10)]
    assert len(r.der_expand_graph(k, q, many, proposer="b")) == r._DER_EXPAND_PER_STEP
    k._der_expansion_count = r._DER_EXPAND_PER_TURN
    assert r.der_expand_graph(k, q, [{"goal": "One more goal after the bound"}], proposer="b") == []
    k2 = _kernel()
    k2._der_card_terminal_emitted = {"turn-1"}
    assert r.der_expand_graph(k2, q, [{"goal": "A goal after the turn ended"}], proposer="b") == []


def test_settled_proposals_graft_and_direction_brief_reaches_open_steps():
    from backend.agent.kernel.der.run import der_settle_proposals

    d = _it("direction")
    d._origin_kind = "direction"
    d.proposed_goals = [{"goal": "Design a gradient background on the image plate", "before": ["s1"]}]
    s1 = _it("s1", soft=["direction"])
    q = _q(d, s1)
    der_settle_proposals(_kernel(), q, d, "Concept: a fast tour of the studio.", True, {"direction"}, None)
    assert d.proposed_goals == [] and len(q.items) == 3
    assert "CREATIVE BRIEF" in s1.approach and "fast tour" in s1.approach
    assert "CREATIVE BRIEF" not in (d.approach or "")


# ── the direction node ─────────────────────────────────────────────────────────

def test_a_creative_turn_starts_with_direction_and_a_plain_turn_does_not():
    from backend.agent.kernel.der.run import der_seed_direction

    plan = SimpleNamespace(original_task="Make a product promo video of the whiteboard workspace")
    q = _q(_it("s1"), _it("s2", deps=["s1"]))
    der_seed_direction(_kernel(), q, plan)
    assert q.items[0].step_id == "direction" and q.items[0].critical is False
    assert q.items[1].soft_depends_on == ["direction"] and q.items[2].soft_depends_on == []
    plain = SimpleNamespace(original_task="Fix the failing import in backend/utils/x.py")
    q2 = _q(_it("s1"), _it("s2"))
    der_seed_direction(_kernel(), q2, plain)
    assert [i.step_id for i in q2.items] == ["s1", "s2"]


def test_the_loop_seeds_direction_and_settles_proposals():
    from backend.tests._kernel_source import kernel_source

    src = kernel_source()
    assert "der_seed_direction(self, queue, plan)" in src
    assert "der_settle_proposals(self, queue, _fin[0]" in src
    assert 'if name == "plan_expand":' in src


# ── plan_expand / tool_help ────────────────────────────────────────────────────

def test_plan_expand_is_recorded_on_the_step_and_bounded():
    from backend.agent.kernel.der.node import _der_note_proposal

    it = _it("s1")
    out = _der_note_proposal(it, {"goals": [{"goal": f"goal number {n} for the plan"} for n in range(6)]})
    assert out["success"] and out["result"]["accepted"] == 4 and len(it.proposed_goals) == 4
    assert _der_note_proposal(it, {"goals": []})["success"] is False


def test_every_step_has_plan_expand_and_tool_help():
    from backend.agent.node_executor import NODE_TOOLS
    from backend.agent.tool_bridge import AgentToolBridge
    from backend.agent.tool_registry import resolve_tool

    assert {"plan_expand", "tool_help"} <= set(NODE_TOOLS)
    assert resolve_tool("plan_expand") and resolve_tool("tool_help")
    h = AgentToolBridge._execute_tool_help({"name": "video_edit"})
    assert h["success"] and h["result"]["parameters"]["op"]["required"] is True
    miss = AgentToolBridge._execute_tool_help({"name": "video_plate"})   # A14: a guessed name
    assert miss["success"] and miss["result"]["found"] is False and "video_edit" in miss["result"]["same_family"]
    assert AgentToolBridge._execute_tool_help("video_edit")["result"]["name"] == "video_edit"


# ── friction ───────────────────────────────────────────────────────────────────

def test_long_running_media_tools_get_a_media_deadline():
    from backend.agent.agent_kernel import AgentKernel

    assert AgentKernel._der_tool_deadline(SimpleNamespace(), "video_export") >= 900
    assert AgentKernel._der_tool_deadline(SimpleNamespace(), "board_film") >= 900
    assert AgentKernel._der_tool_deadline(SimpleNamespace(), "crawler_query") == 240


def test_a_picture_of_a_thin_board_says_so():
    from backend.workspace.video_tools import _board_says

    r = _board_says({"ok": True}, {"content_plates": 1, "kinds": {"note": 1}, "empty_regions": ["build", "run"]})
    assert "warning_board" in r and r["board"]["content_plates"] == 1
    full = _board_says({"ok": True}, {"content_plates": 9, "kinds": {"document": 9}, "empty_regions": []})
    assert "warning_board" not in full and full["board"]["content_plates"] == 9


def test_the_workbench_prefers_the_apps_interpreter_over_path_python(tmp_path, monkeypatch):
    from backend.agent.workbench import client

    monkeypatch.setattr(client.shutil, "which", lambda n: r"C:\Python314\python.exe")
    assert client.resolve_interpreter(str(tmp_path)) == sys.executable
