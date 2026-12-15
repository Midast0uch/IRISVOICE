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
