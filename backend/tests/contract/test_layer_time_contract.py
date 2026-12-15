"""When a video layer plays is never a secret (live iris-513, 2026-12-15).

"Add the caption Visit us to the last second": the caption was bound to the shot (on: s1,
length 1) and played in the FIRST second. The tool ignored `at` on a bound layer, its answer
gave no time, the step closed beside the edit without reading it, and the reply said "in the
last second". Real board service, real video tool, real node loop.
"""
from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from backend.workspace import board_tools as bt


@pytest.fixture()
def video(tmp_path, monkeypatch):
    from PIL import Image

    from backend.workspace import board_service as bs

    monkeypatch.setattr(bs, "_service", bs.BoardService(base_dir=tmp_path / "boards"))
    ctx = bt.BoardToolContext(project_id="shop", turn_id="t1", session_id="sess", project_root=str(tmp_path))
    Image.new("RGB", (640, 360), "#1b293b").save(tmp_path / "record.png")
    clip = bt.run("video_import", {"path": "record.png"}, ctx)["media"]
    plate = bt.run("video_edit", {"op": "create", "size": "640x360", "title": "Ident"}, ctx)["address"]

    def edit(**kw):
        return bt.run("video_edit", {"object_id": plate, **kw}, ctx)

    for seconds in (4, 2):                    # the default transition overlaps 0.5 s: s2 = 3.5-5.5 s
        assert edit(op="add", clip=clip, seconds=seconds)["ok"]
    return SimpleNamespace(plate=plate, edit=edit, ctx=ctx)


def test_an_edit_says_when_its_layer_plays_and_honours_at_inside_a_shot(video):
    add = lambda **kw: video.edit(op="layer_add", type="text", text="Visit us", length=1, **kw)  # noqa: E731
    first = add(on="s1")
    assert first["placed"] == ['l3 "Visit us" plays 0-1 s of 5.5 s'], first
    assert add(on="s1", at=3)["placed"] == ['l4 "Visit us" plays 3-4 s of 5.5 s']
    assert add(on="s2", at=4.5)["placed"] == ['l5 "Visit us" plays 4.5-5.5 s of 5.5 s']   # a time on the video
    assert add(on="s2", at=1)["placed"] == ['l6 "Visit us" plays 4.5-5.5 s of 5.5 s']   # seconds into the shot
    moved = video.edit(op="layer_update", layer="l3", at=3)
    assert moved["placed"] == ['l3 "Visit us" plays 3-4 s of 5.5 s'], moved
    assert video.edit(op="layer_update", layer="l3", text="Visit")["placed"] == ['l3 "Visit" plays 3-4 s of 5.5 s']
    out = add(on="s1", at=9)
    assert not out["ok"] and "outside shot s1 (0-4 s)" in out["error"], out


def test_a_css_word_for_weight_is_a_number_and_a_bad_one_is_refused_at_the_edit(video):
    ok = video.edit(op="layer_add", type="text", text="Hi", at=0, style={"weight": "bold", "size": "40px"})
    assert ok["ok"], ok
    from backend.workspace.media.layers import _content, normalize_layer

    layer = normalize_layer({"type": "text", "text": "Hi", "style": {"weight": "bold", "size": "40px"}})
    assert layer["style"] == {"weight": 700, "size": 40} and "font-weight:700" in _content(layer, 640, 360, "#fff")
    bad = video.edit(op="layer_add", type="text", text="Hi", at=0, style={"weight": "chunky"})
    assert not bad["ok"] and "style.weight" in bad["error"], bad


def test_a_step_reads_when_its_layer_plays_before_it_closes(video):
    from backend.agent.node_executor import NodeContext, run_node

    def call(i, **args):
        return [{"id": f"c{i}", "type": "function", "function": {"name": "video_edit", "arguments": json.dumps(
            {"object_id": video.plate, **args, "step_done": True, "step_summary": "Caption added."})}}]

    seen = []
    replies = [("", "", call(1, op="layer_add", type="text", text="Visit us", on="s2", length=1)),
               ("", "", call(2, op="layer_update", layer="l3", at=4.5)), ("Caption on the last second.\nSTATUS: done", "", [])]

    def generate(role, messages, **kw):
        seen.append(json.dumps(messages, default=str))
        return replies.pop(0)

    tools = [{"type": "function", "function": {"name": "video_edit", "description": "edit", "parameters": {
        "type": "object", "properties": {}}}}]
    result = run_node("Add the caption Visit us to the last second", NodeContext(
        generate=generate, execute=lambda n, p: bt.run(n, p, video.ctx),
        format_result=lambda n, raw: json.dumps(raw), tools=tools))
    assert result.success and len(result.calls) == 2, result
    assert "plays 3.5-4.5 s of 5.5 s" in seen[1], "the model never saw when its caption plays"


def test_the_reply_writer_reads_when_each_layer_plays(video):
    from backend.agent.kernel.der.report import _der_plate_states

    assert video.edit(op="layer_add", type="text", text="Visit us", on="s1", length=1)["ok"]
    step = SimpleNamespace(step_id="s2", node_call_log=[
        {"tool": "video_edit", "ok": True, "target": video.plate, "args": {"object_id": video.plate}}])
    row, = _der_plate_states(SimpleNamespace(_session_project_ids={"sess": "shop"}), "sess", [step],
                             SimpleNamespace(items=[step]))
    assert '"Visit us" plays 0-1 s of 5.5 s' in row, row


def _node_kernel(video, calls, results):
    """The REAL _der_run_node over the real board; the model is a script of tool calls."""
    from backend.agent.agent_kernel import AgentKernel

    k = object.__new__(AgentKernel)
    k.conversation_id, k._der_turn_id, k._der_turn_active = "conv-fill", "turn-1", True
    k._der_stop_requested, k._tool_bridge, k._memory_interface = False, None, None
    script = [("", "", [{"id": f"c{i}", "type": "function", "function": {"name": n, "arguments": json.dumps(a)}}])
              for i, (n, a) in enumerate(calls)]

    def dispatch(decision, **kw):
        raw = bt.run(decision.tool, decision.params, video.ctx)
        results.append((decision.tool, decision.params.get("object_id"), raw))
        return SimpleNamespace(result=raw, error="")

    k._router = SimpleNamespace(
        last_usage=None, resolve=lambda role: SimpleNamespace(id="m", model="m"),
        generate=lambda role, messages, **kw: script.pop(0) if script else ("Done.\nSTATUS: done", "", []))
    k._get_tool_box = lambda: SimpleNamespace(dispatch=dispatch, record_shadow_tool_choice=lambda **kw: None,
                                              record_tool_call=lambda *a, **kw: None)
    k._get_openai_tools = lambda: [{"type": "function", "function": {
        "name": n, "description": n, "parameters": {"type": "object", "properties": {}}}}
        for n in ("board_open", "video_edit", "video_export")]
    k._accrue_tokens = lambda *a, **kw: None
    k._der_tool_deadline = lambda name: 30.0
    k._format_tool_result_for_step = lambda raw, name: json.dumps(raw)[:2000]
    return k


def _step(goal):
    return SimpleNamespace(description=goal, objective_anchor="", expected_output="", parent_description="",
                           review_feedback="", step_id="s2", node_calls=[], node_call_log=[])


def test_an_edit_without_an_id_goes_to_the_plate_the_step_works_on(video, monkeypatch):
    monkeypatch.setenv("IRIS_WORKBENCH", "0")
    results = []
    k = _node_kernel(video, [("board_open", {"object_id": video.plate}),
                             ("video_edit", {"object_id": "obj:", "op": "layer_add", "type": "text", "text": "Visit us",
                                             "at": 4, "length": 1})], results)
    item = _step("Add the caption Visit us to my video on the Workspace board")
    k._der_run_node(item, "sess", "turn-1", [], task=item.description)
    tool, plate, raw = results[1]
    assert raw["ok"] and plate == video.plate, results[1]
    assert item.node_call_log[1]["target"] == video.plate, "the call record names the plate it changed"


def test_two_plates_in_one_step_are_never_guessed_between(video, monkeypatch):
    monkeypatch.setenv("IRIS_WORKBENCH", "0")
    other = bt.run("video_edit", {"op": "create", "size": "640x360", "title": "Other"}, video.ctx)["address"]
    results = []
    k = _node_kernel(video, [("board_open", {"object_id": video.plate}), ("board_open", {"object_id": other}),
                             ("video_edit", {"op": "layer_add", "type": "text", "text": "Hi", "at": 1})], results)
    item = _step("Add a caption to a video on the Workspace board")
    k._der_run_node(item, "sess", "turn-1", [], task=item.description)
    assert results[2][0] == "video_edit" and not results[2][2].get("ok"), results[2]


def test_a_step_never_closes_beside_the_plate_it_just_opened(video, monkeypatch):
    """Live iris-519 (2026-12-15): "Set the poster background to dark green" called board_open with
    step_done and closed - a short plate has no stored reference, so the read-first rule skipped it."""
    monkeypatch.setenv("IRIS_WORKBENCH", "0")
    results = []
    k = _node_kernel(video, [
        ("board_open", {"object_id": video.plate, "step_done": True, "step_summary": "Caption added."}),
        ("video_edit", {"op": "layer_add", "type": "text", "text": "Visit us", "at": 4, "length": 1})], results)
    item = _step("Add the caption Visit us to my video on the Workspace board")
    k._der_run_node(item, "sess", "turn-1", [], task=item.description)
    assert [r[0] for r in results] == ["board_open", "video_edit"], results


def test_no_answer_to_what_is_next_never_ends_an_open_request():
    """Live iris-519: the consult came back empty and "None" read as "no next step"."""
    from backend.agent.agent_kernel import AgentKernel

    from backend.agent.der_loop import ExecutionMode

    fact = "Make the background of my Night desk poster dark green"
    k = object.__new__(AgentKernel)
    k.conversation_id = "conv-next"
    k.infer = lambda *a, **kw: SimpleNamespace(raw_text="")
    k._goal_contract_state = {"contract": SimpleNamespace(required=[fact], ceiling=[]), "covered": [], "blocked": [],
                              "results": []}
    done = [SimpleNamespace(step_id="s1", step_number=1, description="Find the poster", result="obj:x", tool=None)]
    step = k._der_plan_next_step(fact, done, ExecutionMode.AGENTIC, "t1", step_outputs=["obj:x"])
    assert step and "background" in step["description"], step
    k._goal_contract_state["covered"] = [fact]
    assert k._der_plan_next_step(fact, done, ExecutionMode.AGENTIC, "t1", step_outputs=["obj:x"]) is None
