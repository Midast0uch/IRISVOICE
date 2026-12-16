"""CT-2 (durable resolver) + CT-3 (expand by reference) + CT-4 (events on the lane)
for the CLM Wave 2 wiring (docs/specs/clm-memory): the kernel's node hooks write a long
tool result to the chat record, the reference resolves to the WHOLE text, and
recall_memory(expand=<ref>) returns it byte for byte, one page at a time, or a
NAMED failure - never an empty block.

Real store in a temp file (IRIS_CONVERSATIONS_DB + reload), the real kernel hook
builder and the real recall_memory expand function.
"""
from __future__ import annotations

import importlib
import time
from types import SimpleNamespace

import pytest


@pytest.fixture()
def cs(tmp_path, monkeypatch):
    monkeypatch.setenv("IRIS_CONVERSATIONS_DB", str(tmp_path / "conversations.db"))
    import backend.conversation_store as store

    importlib.reload(store)
    yield store
    lane = store._tr_lane()
    deadline = time.monotonic() + 10.0
    while lane.pending() and time.monotonic() < deadline:
        time.sleep(0.01)
    lane.flush(10.0)
    try:
        store._conn.close()
    except Exception:  # noqa: BLE001
        pass


class _Kernel:
    conversation_id = "conv-clm"
    _DER_READ_TOOLS = {"get_rendered_documents"}

    def resolve_context_window_with_source(self, role="reasoning"):
        return SimpleNamespace(tokens=8000, source="test")


def _hooks(monkeypatch, events):
    from backend.agent.kernel import base
    from backend.agent.kernel.der import node

    monkeypatch.setattr(base, "_emit_event",
                        lambda owner, label, **kw: events.append((label, kw.get("payload"))))
    return node._clm_node_hooks(_Kernel(), SimpleNamespace(step_id="s1"), "turn-1")


def test_a_long_result_is_recorded_and_resolves_whole(cs, monkeypatch):
    events = []
    h = _hooks(monkeypatch, events)
    text = "first line\n" + "é" * 9000 + "\nlast line"
    rid = h["record_result"]("read_file", {"path": "big.txt"}, text, 0)
    assert rid
    assert h["ref_readable"](rid) is True          # waits for its own queued write
    row = cs.get_tool_result(rid)
    assert row["content"] == text and row["tool"] == "read_file" and row["target"] == "big.txt"
    assert row["conversation_id"] == "conv-clm" and row["turn_id"] == "turn-1"
    assert h["window"] == 8000


def test_short_results_store_reads_and_expands_are_never_recorded(cs, monkeypatch):
    h = _hooks(monkeypatch, [])
    assert h["record_result"]("read_file", {"path": "a"}, "short", 0) == ""
    assert h["record_result"]("get_rendered_documents", {}, "d" * 9000, 1) == ""
    assert h["record_result"]("recall_memory", {"expand": "x"}, "r" * 9000, 2) == ""


def test_a_cut_row_is_not_readable_for_exact_return(cs, monkeypatch):
    h = _hooks(monkeypatch, [])
    rid = h["record_result"]("read_file", {"path": "huge"}, "h" * (cs.TOOL_RESULT_MAX_CHARS + 10), 0)
    assert rid
    assert h["ref_readable"](rid) is False         # the gate must not offload it


def test_expand_returns_the_exact_text_page_by_page(cs, monkeypatch):
    from backend.agent import tool_bridge as tb

    h = _hooks(monkeypatch, [])
    text = "".join(f"{i:05d}\n" for i in range(3000))   # 18,000 chars, every char distinct by position
    rid = h["record_result"]("run_command", {"command": "ls"}, text, 0)
    assert h["ref_readable"](rid)
    bridge = SimpleNamespace(_active_conversation_id={"s": "conv-clm"})
    got, offset = "", 0
    while True:
        out = tb._expand_tool_result(bridge, "s", {"expand": f"tool_result:{rid}", "offset": offset})
        assert out["success"] and out["chars"] == len(text)
        assert len(out["content"]) <= tb._EXPAND_PAGE_CHARS
        got += out["content"]
        if "next_offset" not in out:
            break
        offset = out["next_offset"]
    assert got == text                              # byte for byte, not a summary


@pytest.mark.parametrize("ref,case", [
    ("tool_result:nope", "not_found"),
    ("chunk:abc", "malformed_ref"),
    ("tool_result:", "malformed_ref"),
])
def test_expand_names_its_failure_and_never_returns_an_empty_block(cs, ref, case):
    from backend.agent import tool_bridge as tb

    out = tb._expand_tool_result(SimpleNamespace(_active_conversation_id={}), "s", {"expand": ref})
    assert out["success"] is False and out["case"] == case and out.get("error")
    assert "content" not in out


def test_expand_emits_restretched_off_the_caller_thread(cs, monkeypatch):
    """CT-4: the event goes through event_emit (the memory-events lane), never
    an inline store write on the caller's thread."""
    from backend.agent import event_emit
    from backend.agent import tool_bridge as tb

    seen = []
    monkeypatch.setattr(event_emit, "emit", lambda owner, label, **kw: seen.append((label, kw)))
    h = _hooks(monkeypatch, [])
    rid = h["record_result"]("read_file", {"path": "x"}, "x" * 4000, 0)
    assert h["ref_readable"](rid)
    tb._expand_tool_result(SimpleNamespace(_active_conversation_id={"s": "conv-clm"}), "s",
                           {"expand": f"tool_result:{rid}"})
    assert [label for label, _ in seen] == ["RESTRETCHED"]
    payload = seen[0][1]["payload"]
    assert payload["ref"] == f"tool_result:{rid}" and "content" not in payload


def test_the_node_event_hook_carries_step_and_turn(cs, monkeypatch):
    events = []
    h = _hooks(monkeypatch, events)
    h["on_clm_event"]("OFFLOADED", {"refs": ["tool_result:a"], "saving": 900})
    assert events == [("OFFLOADED", {"refs": ["tool_result:a"], "saving": 900,
                                     "step": "s1", "turn": "turn-1"})]


def test_the_recall_menu_offers_expand_and_does_not_require_query():
    from backend.agent.kernel.der import node

    full = [{"type": "function", "function": {"name": "recall_memory", "parameters": {
        "type": "object", "properties": {"query": {"type": "string"}}, "required": ["query"]}}},
            {"type": "function", "function": {"name": "read_file", "parameters": {"type": "object"}}}]
    narrowed = [full[1]]                               # the Oracle narrowing dropped recall_memory
    menu = node._clm_recall_menu(narrowed, full)
    rm = next(t for t in menu if t["function"]["name"] == "recall_memory")
    assert "expand" in rm["function"]["parameters"]["properties"]
    assert "query" not in rm["function"]["parameters"]["required"]
    assert full[0]["function"]["parameters"]["required"] == ["query"]   # the source is not mutated


def test_ct8_no_view_mark_reaches_a_displayed_or_spoken_reply():
    from backend.agent.artifact_policy import strip_context_marks

    reply = ("The answer is 32.\n[[SET ASIDE tool_result:abc123 | this run | read_file | read_file]]\n"
             "Codes: E1, E2 [ref tool_result:00ff]\n[view 6.1k / 8.0k tokens | 2 set aside]\n"
             "[the view is filling: recall_memory set_aside=<ref> leaves a one-line slip]\n"
             "... [400 chars cut; full text: recall_memory expand=tool_result:beef] ...")
    out = strip_context_marks(reply)
    for mark in ("SET ASIDE", "[ref tool_result", "tokens |", "view is filling", "expand=tool_result"):
        assert mark not in out
    assert "The answer is 32." in out and "Codes: E1, E2" in out
    plain = "A [view] of the 3k / 8k problem, set aside for now."
    assert strip_context_marks(plain) == plain           # prose is never touched


def test_the_node_menu_fits_its_share_of_a_small_window_and_keeps_the_core_tools():
    from backend.agent.context_gauge import estimate_tokens
    from backend.agent.kernel.der import node

    def tool(name, words):
        return {"type": "function", "function": {"name": name, "description": "d " * words,
                "parameters": {"type": "object", "properties": {}}}}

    core = [tool(n, 40) for n in ("read_file", "edit_file", "run_command")]
    extra = [tool(f"x{i}", 400) for i in range(12)]
    menu = extra[:6] + core + [tool("recall_memory", 60)] + extra[6:]
    small = node._clm_menu_budget(menu, 8192)
    names = [t["function"]["name"] for t in small]
    assert {"read_file", "edit_file", "run_command", "recall_memory"} <= set(names)
    assert estimate_tokens([], small) <= int(8192 * node._MENU_SHARE) + 64
    assert names == [t["function"]["name"] for t in menu if t in small]   # menu order kept
    assert node._clm_menu_budget(menu, 128000) == menu                    # a big window keeps all
    assert node._clm_menu_budget(menu, 0) == menu                         # no window = no change


def test_the_next_node_menu_keeps_the_turn_order_as_its_prefix():
    """Live iris-507 (Inkling, 2026-12-15): every node start re-read ~9k tokens (~85 s at
    110 tok/s) - the chat template declares the tools FIRST and each node's menu was a new
    selection in a new order. The next node keeps the previous menu's order as its prefix,
    still carries its own board tools, and stays inside the budget."""
    from backend.agent.context_gauge import estimate_tokens
    from backend.agent.kernel.der import node

    def tool(name, words):
        return {"type": "function", "function": {"name": name, "description": "d " * words,
                "parameters": {"type": "object", "properties": {}}}}

    core = [tool(n, 40) for n in ("read_file", "edit_file", "run_command")]
    board = [tool(n, 60) for n in ("board_open", "scene_edit", "scene_render", "image_edit", "image_export")]
    extra = [tool(f"x{i}", 200) for i in range(10)]
    menu = board + core + [tool("recall_memory", 60)] + extra
    names = lambda ts: [t["function"]["name"] for t in ts]  # noqa: E731
    one = node._clm_menu_budget(menu, 8192, frozenset({"board_open", "scene_edit"}))
    two = node._clm_menu_budget(menu, 8192, frozenset({"board_open", "image_edit", "image_export"}),
                                previous=tuple(names(one)))
    shared = 0
    for a, b in zip(names(one), names(two)):
        if a != b:
            break
        shared += 1
    assert {"image_edit", "image_export", "board_open"} <= set(names(two)), names(two)
    assert estimate_tokens([], two) <= int(8192 * node._MENU_SHARE) + 64
    assert shared >= len(one) - 2, (names(one), names(two))


@pytest.mark.parametrize("goal,must", [
    ("Export the edited video", {"video_export"}),
    ("Build the promo video", {"video_edit", "video_import"}),
    ("Create a poster for the night desk", {"image_edit"}),
    ("Change the background of the Night desk poster to dark green", {"image_edit"}),     # iris-520
])
def test_a_step_that_owes_an_output_keeps_the_menu_budget(monkeypatch, goal, must):
    """Live iris-494 and iris-511 (Inkling, 2026-12-15): "Export the edited video" carried all 60
    tools (a 29,677-token prompt, 242 s of reading, the parallel step waiting behind it) because
    a step that owes an output skipped the budget. The REAL node runs here; the menu its model
    receives fits the budget and still holds the tool that makes the output."""
    import types

    from backend.agent.agent_kernel import AgentKernel
    from backend.agent.context_gauge import estimate_tokens
    from backend.agent.kernel.der import node
    from backend.agent.tool_registry import get_registry_tools, to_function_schema

    monkeypatch.setenv("IRIS_CLM_OFFLOAD", "1")
    monkeypatch.setenv("IRIS_WORKBENCH", "0")
    seen = []

    class _Router:
        def generate(self, role, messages, tools=None, **kw):
            seen.append(list(tools or []))
            return "STATUS: done", "", []

        def resolve(self, role):
            return SimpleNamespace(id="m", model="m")

    k = object.__new__(AgentKernel)
    k.conversation_id, k._der_turn_id, k._der_turn_active = "conv-menu", "turn-1", True
    k._der_stop_requested, k._tool_bridge, k._memory_interface = False, None, None
    k._router = _Router()
    k._get_tool_box = lambda: SimpleNamespace(record_shadow_tool_choice=lambda **kw: None)
    k._get_openai_tools = lambda: to_function_schema(get_registry_tools())
    k._accrue_tokens = lambda *a, **kw: None
    k._der_tool_deadline = lambda name: 30.0
    k._format_tool_result_for_step = lambda raw, name: str(raw)
    k.resolve_context_window_with_source = lambda role: SimpleNamespace(tokens=32768, source="test")
    item = SimpleNamespace(description=goal, objective_anchor="", expected_output="", parent_description="",
                           review_feedback="", step_id="s3", node_calls=[], node_call_log=[])
    k._der_run_node(item, "sess", "turn-1", [], task=goal + " on my Workspace board")
    # CHANGED 2026-12-16: a picture's first answer is the program itself and carries no tools (free writing);
    # the menu under test is the first one the model gets.
    seen[:] = [tools for tools in seen if tools]
    assert seen, "the node made no model call with tools"
    names = {t["function"]["name"] for t in seen[0]}
    assert must <= names, sorted(names)
    used = sum(estimate_tokens([], [t]) for t in seen[0])
    # The node loop adds its own close fields to each schema after the cut (~50 tokens a tool):
    # measured 5,462-6,009 here, 21,702 with all 58 tools on the old code.
    assert used <= int(32768 * node._MENU_SHARE) * 1.3, (used, len(names))
