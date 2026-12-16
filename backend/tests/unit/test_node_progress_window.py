"""The node progress window (owner 2026-12-08: "why a timed budget - progress towards the goal
... seems limiting to the DAG").

A node runs while its calls PRODUCE; it stops after `stall_calls` calls with no producing call
(not a productive stop - no continuation loop), and hands over to a fresh continuation when
its context fills to `fold_at` of the window (a productive stop). max_calls / budget_s remain
only as the runaway backstop. Before: every node stopped at 12 calls / 300 s, and a part that
was producing well ran 3-6 continuations (promo gates B5-B12), each re-reading its context.
"""
from __future__ import annotations

from backend.agent.node_executor import run_node
from backend.tests.unit.test_node_executor import _call, _ctx


def test_a_producing_node_runs_past_the_old_twelve_call_cap():
    edits = [("", [_call("edit_file", {"path": f"m{i}.py", "old": f"a{i}", "new": f"b{i}"})]) for i in range(20)]
    ctx, _seen, executed = _ctx(edits + [("All twenty edits made.\nSTATUS: done", [])],
                                {"edit_file": {"success": True}}, max_calls=80, stall_calls=8)
    r = run_node("Rename the twenty symbols", ctx)
    assert len(executed) == 20 and r.success


def test_a_node_that_stops_producing_stalls_and_does_not_continue():
    reads = [("", [_call("read_file", {"path": f"f{i}.py"})]) for i in range(30)]
    ctx, _seen, executed = _ctx(reads + [("STATUS: failed: still looking", [])],
                                {"read_file": {"success": True, "content": "x"}}, max_calls=80, stall_calls=8)
    r = run_node("Find where the bug is", ctx)
    assert len(executed) == 8 and not r.success
    assert r.bound_stop is False, "a stall must not count as a productive stop (it would loop)"
    assert "no progress" in r.error


def test_a_full_context_folds_into_a_continuation():
    edits = [("", [_call("edit_file", {"path": "m.py", "old": "a", "new": "b" * 50})]) for _ in range(10)]
    ctx, _seen, executed = _ctx(edits + [("STATUS: failed: more to do", [])],
                                {"edit_file": {"success": True, "diff": "x" * 4000}},
                                max_calls=80, stall_calls=8, fold_at=0.6)
    ctx.window = 3000
    r = run_node("Rewrite the module", ctx)
    assert 1 <= len(executed) < 10 and r.bound_stop is True and "context is full" in r.error


def test_every_dag_node_runs_on_the_progress_window():
    from types import SimpleNamespace

    from backend.agent.kernel.der.node import _der_node_budget
    from backend.tests._kernel_source import kernel_source

    b = _der_node_budget(SimpleNamespace(_origin_kind=""))
    assert b["stall_calls"] > 0 and 0 < b["fold_at"] < 1 and b["max_calls"] >= 60
    src = kernel_source()
    assert "der_note_progress(self)" in src and "NODE_PRODUCING_TOOLS" in src


def test_a_converging_plan_revision_is_turn_progress():
    """B15 (2026-12-08): a refused blueprint write with a fix list is an iteration on a kept
    artifact - the first attempt and each attempt with FEWER fixes resets the turn's
    stagnation window; the same or more fixes does not (a loop stays bounded)."""
    from types import SimpleNamespace

    from backend.agent.kernel.der.node import _der_iteration_progress

    k = SimpleNamespace()
    r = lambda n: {"ok": False, "error": "fix these", "fix": ["x"] * n}  # noqa: E731
    assert _der_iteration_progress(k, "t1", "board_blueprint", r(3))
    assert not _der_iteration_progress(k, "t1", "board_blueprint", r(3))
    assert _der_iteration_progress(k, "t1", "board_blueprint", r(1))
    assert not _der_iteration_progress(k, "t1", "board_blueprint", r(2))
    assert not _der_iteration_progress(k, "t1", "board_blueprint", {"ok": False, "error": "crash"})
    assert _der_iteration_progress(k, "t2", "board_blueprint", r(5)), "a new turn starts fresh"
    nested = lambda n: {"success": False, "error": "x", "result": {"ok": False, "fix": ["f"] * n}}  # noqa: E731
    assert _der_iteration_progress(k, "t2", "board_blueprint", nested(4)), "the bridge nests the result (B16)"


def test_a_fix_list_refusal_does_not_spend_the_tool_failure_budget():
    """B16 (2026-12-08): three refused blueprint writes - each a fix list - tripped the per-tool
    consecutive failure budget (3) and banned board_blueprint for the turn."""
    from backend.agent.tool_decision import _input_feedback

    assert _input_feedback({"success": False, "error": "x", "result": {"ok": False, "fix": ["a"]}})
    assert _input_feedback({"success": False, "fix": ["a"]})
    assert not _input_feedback({"success": False, "error": "crashed"})
    assert not _input_feedback({"success": False, "result": {"ok": False, "fix": []}})
    assert "_der_iteration_progress(self, _turn_id, name, raw)" in __import__(
        "backend.tests._kernel_source", fromlist=["kernel_source"]).kernel_source()


def test_a_code_call_is_progress_only_when_its_result_is_new():
    """2026-12-09 (B21): code mode ran on a flat 6-call cap. A repeated identical result
    teaches nothing; a new one restarts the progress window."""
    from backend.agent.node_executor import _code_call_produced

    assert _code_call_produced("stdout: 12 frames", "") is True
    assert _code_call_produced("stdout: 12 frames", "stdout: 12 frames") is False
    assert _code_call_produced("   ", "x") is False


def test_the_code_mode_budget_is_a_backstop_not_a_flat_six():
    from backend.agent.kernel.der import node as der_node
    from backend.tests._kernel_source import kernel_source

    assert der_node._CODE_BACKSTOP_CALLS >= 10
    src = kernel_source()
    assert "_CODE_BACKSTOP_CALLS)," in src and "else 6)" not in src


def test_the_closing_call_keeps_the_tool_block_so_the_prompt_cache_holds():
    """Live iris-507 (Inkling, 2026-12-15): the closing summary went out with tools=None. Inkling's
    chat template declares the tools FIRST, so the prompt changed at token 2 and llama-server read
    the whole history again - 10,237 tokens in 81 s for a 193-token summary. The closing call
    sends the node's same tool block with tool_choice="none" (no tool may be called)."""
    reads = [("", [_call("read_file", {"path": f"f{i}.py"})]) for i in range(8)]   # the stall window
    ctx, _seen, _executed = _ctx(reads + [("Looked in eight files.\nSTATUS: failed: still looking", [])],
                                 {"read_file": {"success": True, "content": "x"}}, max_calls=80, stall_calls=8)
    sent = []
    inner = ctx.generate

    def gen(role, messages, **k):
        sent.append(k)
        return inner(role, messages, **k)

    ctx.generate = gen
    r = run_node("Find where the bug is", ctx)
    assert len(sent) == 9 and not r.success, "8 stalled work calls, then ONE closing call"
    work, closing = sent[-2], sent[-1]
    assert closing.get("tools") and closing["tools"] == work["tools"], "same tool block as the work calls"
    assert closing.get("tool_choice") == "none"
    assert r.summary.startswith("Looked in eight files")


def test_tool_choice_none_and_auto_go_out_as_words():
    from backend.agent.inference.transport import _tool_choice_field

    assert _tool_choice_field("none") == "none" and _tool_choice_field("auto") == "auto"
    assert _tool_choice_field("read_file") == {"type": "function", "function": {"name": "read_file"}}


def test_several_calls_in_one_answer_are_one_look():
    """iris-546 (2026-12-16): nine materials looked up in two answers counted as nine calls without
    progress, and the step ended before it made anything. A model that looks one by one still stops."""
    looks = [("", [_call("read_file", {"path": f"f{n}-{i}.py"}) for i in range(5)]) for n in range(3)]
    ctx, _seen, executed = _ctx(looks + [("", [_call("edit_file", {"path": "m.py", "old": "a", "new": "b"})]),
                                         ("Done.\nSTATUS: done", [])],
                                {"read_file": {"success": True, "content": "x"}, "edit_file": {"success": True}},
                                max_calls=80, stall_calls=8)
    r = run_node("Rename the symbol", ctx)
    assert len(executed) == 16 and r.success
