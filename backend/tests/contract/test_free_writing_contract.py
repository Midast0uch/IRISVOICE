"""Free writing: the model writes the program as plain text; IRIS places it, draws it and hands it over.

MEASURED 2026-12-16 (Inkling): inside a JSON tool argument its first program took 16 s and was tiny; asked for
plain text it wrote for more than 200 s and drew a better poster than the app made (iris-574).
"""
import json

import pytest

from backend.agent.free_writing import frame_of, program_in, title_of
from backend.agent.node_executor import NodeContext, run_node

PROGRAM = ("const W = iris.width, H = iris.height\nconst g = iris.layer('Ground').getContext('2d')\n"
           "window.render = t => {\n  g.fillStyle = `rgb(${40 + t * 10}, 60, 90)`\n  g.fillRect(0, 0, W, H)\n"
           + "  g.fillRect(W * .1, H * .1, W * .2, H * .2)\n" * 8 + "}")
TASK = ("Make a 10 second teaser video for Night desk, a late-night reading room, on the Workspace board. It opens at 8 pm "
        "and is open daily. Landscape, no music. Export it.")


def test_the_program_is_read_from_the_answer():
    body, around, cut = program_in(f"Plan: a lamp.\n```js\n{PROGRAM}\n```\nSTATUS: done")
    assert body == PROGRAM and not cut and "Plan: a lamp." in around and "```" not in around
    assert program_in(f"```javascript\n{PROGRAM}")[2] is False, "only the closing fence is missing"
    assert program_in(f"```js\n{PROGRAM[:-30]}")[2] is True, "the program itself is cut"
    assert program_in("```js\nlet a = 1\n```")[0] == "" and program_in("STATUS: done")[0] == ""
    assert program_in("```python\n" + "print('iris.')\n" * 60 + "```")[0] == ""


def test_the_frame_and_name_come_from_the_request():
    assert frame_of(TASK) == "landscape" and title_of(TASK, "Film") == "Night desk"
    assert frame_of("a poster, size 1080 x 1350") == "1080x1350" and frame_of("a vertical clip") == "vertical"
    assert title_of("Draw it. Call the plate Night desk poster and export it.", "x") == "Night desk poster"
    assert title_of("make a film on the board", "Film") == "Film"


def _run(answers, required, task, tmp_path, errors=()):
    """Run a step with a fake model; returns (result, calls made, what the model was offered, what it read)."""
    from PIL import Image

    sheet = tmp_path / "sheet.png"
    Image.new("RGB", (640, 360), "#223344").save(sheet)
    made, offered, read, errors = [], [], [], list(errors)

    def gen(role, messages, tools=None, **k):
        offered.append(tools)
        read.append(json.dumps(messages[-1].get("content")))
        return answers.pop(0), "", []

    def execute(name, p):
        made.append((name, p))
        if name in ("video_graphic", "image_edit") and errors:
            return {"success": False, "error": errors.pop(0)}
        n = sum(1 for m, _ in made if m == name)
        return {"board_add": {"ok": True, "address": "obj:c", "version": 1},
                "board_update": {"ok": True, "address": "obj:c", "version": n + 1},
                "video_graphic": {"ok": True, "media": f"media:{n}", "contact_sheet": str(sheet)},
                "video_edit": {"ok": True, "address": "obj:v", "version": n},
                "video_export": {"ok": True, "path": "film.mp4"},
                "image_edit": {"ok": True, "address": "obj:i", "version": n, "media": "media:i"},
                "image_export": {"ok": True, "path": "p.png", "plate": "obj:r", "bytes": 9, "size": [8, 8]}}[name]

    names = ("board_add", "board_update", "board_read", "video_graphic", "video_edit", "video_export", "image_edit", "image_export")
    r = run_node(task, NodeContext(
        generate=gen, execute=execute, format_result=lambda n, raw: json.dumps(raw), required_output=required, task=task,
        tools=[{"type": "function", "function": {"name": n, "parameters": {}}} for n in names], sees=lambda role: True))
    return r, made, offered, read


def test_a_film_is_written_as_text_and_iris_does_the_rest(tmp_path):
    better = PROGRAM.replace("60, 90", "20, 30")
    answers = [f"Plan.\n```js\n{PROGRAM}\n```", f"The lamp is weak.\n```js\n{better}\n```", "Good light now.\nSTATUS: done"]
    r, made, offered, read = _run(answers, "short_film", TASK, tmp_path)
    assert r.success and not answers, "three answers of the model make the whole film"
    assert [n for n, _ in made] == ["board_add", "video_graphic", "board_update", "video_graphic",
                                    "video_edit", "video_edit", "video_export"]
    assert made[0][1]["body"] == PROGRAM and made[2][1] == {"object_id": "obj:c", "body": better}
    assert made[1][1] == {"object_id": "obj:c", "seconds": 10, "size": "landscape", "transparent": False}
    assert made[5][1]["clip"] == "media:2", "the film delivered is the corrected one"
    assert not offered[0] and offered[1], "the first answer has no form around it; corrections may use tools"
    assert [c["image_png"]["path"] for c in r.calls if c.get("image_png")] == ["film.mp4"]


def test_a_picture_is_written_as_text_and_exported(tmp_path):
    answers = [f"```js\n{PROGRAM}\n```", "STATUS: done"]
    r, made, _, _ = _run(answers, "code_image", "Design a poster for Night desk on the board. Size 1080 x 1350.", tmp_path)
    assert r.success and [n for n, _ in made] == ["board_add", "image_edit", "image_export"]
    assert made[1][1]["size"] == "1080x1350" and made[1][1]["op"] == "from_code"


def test_a_program_that_fails_goes_back_to_its_writer(tmp_path):
    answers = [f"```js\n{PROGRAM}\n```", f"```js\n{PROGRAM} // fixed\n```", "STATUS: done"]
    r, made, _, read = _run(answers, "short_film", TASK, tmp_path, errors=["g is not defined"])
    assert r.success and "g is not defined" in read[1]
    assert [n for n, _ in made][:4] == ["board_add", "video_graphic", "board_update", "video_graphic"]


def test_a_cut_program_is_never_placed(tmp_path):
    answers = [f"```js\n{PROGRAM[:-30]}", f"```js\n{PROGRAM}\n```", "STATUS: done"]
    r, made, _, read = _run(answers, "short_film", TASK, tmp_path)
    assert r.success and "stopped in the middle" in read[1] and made[0][1]["body"] == PROGRAM


def test_a_request_that_names_material_can_look_first(tmp_path):
    answers = [f"```js\n{PROGRAM}\n```", "STATUS: done"]
    _, _, offered, _ = _run(answers, "code_image", "Design a poster on the board with my logo.", tmp_path)
    assert offered[0], "it needs the tools to find the logo"


def test_a_program_draws_a_picture_plate(tmp_path, monkeypatch):
    """Your own picture inside a drawn piece: before this, a program could load nothing at all."""
    import io

    from PIL import Image

    import backend.workspace.board_service as bs
    import backend.workspace.board_tools as bt
    from backend.workspace import video_tools as vt

    monkeypatch.setattr(bs, "_service", bs.BoardService(base_dir=tmp_path))
    ctx = bt.BoardToolContext(project_id="shop", turn_id="t")
    png = io.BytesIO()
    Image.new("RGB", (40, 20), "#e03010").save(png, "PNG")
    ref = vt._mname(bs._service.put_blob("shop", png.getvalue(), "image/png")["sha256"])
    body = ("const g = iris.layer('Logo').getContext('2d'), logo = iris.picture('REF')\n"
            "window.render = t => g.drawImage(logo, 0, 0, logo.width, logo.height)").replace("REF", ref)
    code = bt.run("board_add", {"kind": "code", "title": "P", "body": body}, ctx)["address"]
    made = bt.run("image_edit", {"op": "from_code", "object_id": code, "size": [64, 64], "title": "P"}, ctx)
    assert made.get("ok"), made
    layer = next(p for p in (tmp_path.rglob("*")) if p.is_file() and p.read_bytes()[:4] == b"\x89PNG"
                 and Image.open(p).size == (64, 64))
    im = Image.open(layer).convert("RGBA")
    assert im.getpixel((20, 10)) == (224, 48, 16, 255) and im.getpixel((50, 50))[3] == 0

    bad = bt.run("board_add", {"kind": "code", "title": "B", "body": body.replace(ref, "obj:nothing")}, ctx)["address"]
    said = bt.run("image_edit", {"op": "from_code", "object_id": bad, "size": [64, 64], "title": "B"}, ctx)
    assert not said.get("ok") and "nothing" in json.dumps(said)


@pytest.mark.parametrize("silent_first", [False, True])
def test_a_long_cloud_answer_is_read_piece_by_piece(monkeypatch, silent_first):
    """iris-566 and 573: one blocking request of 900 s, no answer, and nothing to tell dead from busy."""
    import httpx

    from backend.agent.inference import transport as tmod

    monkeypatch.setattr(tmod, "_record_attempt", lambda *a, **kw: None)
    monkeypatch.setattr(tmod, "_record_call_time", lambda *a, **kw: None)
    asked = []
    chunks = [{"choices": [{"delta": {"content": "```js "}}]}, {"choices": [{"delta": {"content": "ok"}, "finish_reason": "stop"}]}]

    def handler(request):
        asked.append((json.loads(request.content), request.extensions["timeout"]["read"]))
        if silent_first and len(asked) == 1:
            raise httpx.ReadTimeout("silence", request=request)
        return httpx.Response(200, text="".join(f"data: {json.dumps(c)}\n\n" for c in chunks) + "data: [DONE]\n\n")

    monkeypatch.setattr(tmod, "_api_transport", lambda base: httpx.MockTransport(handler))
    t = tmod.ApiHttpxTransport("https://api.long.test/v1", "k")
    text = t.generate("m", [{"role": "user", "content": "x"}], None, max_tokens=12000, timeout_s=900)[0]
    assert text == "```js ok" and len(asked) == (2 if silent_first else 1)
    assert all(body["stream"] and read == tmod._STREAM_SILENCE_S for body, read in asked)
