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


def test_a_film_corrected_after_its_cut_replaces_itself(tmp_path):
    """iris-576: the model changed the film after the first export; the export then held both, 19.5 s for 10."""
    from PIL import Image

    sheet = tmp_path / "s.png"
    Image.new("RGB", (640, 360), "#223344").save(sheet)
    call = lambda n, p: [{"id": n + str(len(made)), "type": "function", "function": {"name": n, "arguments": json.dumps(p)}}]
    made, shown = [], []
    script = [f"```js\n{PROGRAM}\n```", ("video_edit", {"op": "create", "title": "N"}),
              ("video_edit", {"op": "add", "object_id": "obj:v", "clip": "media:1"}),
              ("board_update", {"object_id": "obj:c", "edits": []}), "STATUS: done"]

    def gen(role, messages, tools=None, **k):
        shown.append({t["function"]["name"] for t in tools or ()})
        c = script.pop(0)
        return (c, "", []) if isinstance(c, str) else ("", "", call(*c))

    def execute(name, p):
        made.append((name, p))
        n = sum(1 for m, _ in made if m == name)
        return {"video_graphic": {"ok": True, "media": f"media:{n}", "contact_sheet": str(sheet)},
                "video_export": {"ok": True, "path": "film.mp4"}}.get(name) or {
                    "ok": True, "address": "obj:v" if name == "video_edit" else "obj:c", "version": n}

    names = ("board_add", "board_update", "video_graphic", "video_edit", "video_export")
    r = run_node(TASK, NodeContext(
        generate=gen, execute=execute, format_result=lambda n, raw: json.dumps(raw), required_output="short_film", task=TASK,
        tools=[{"type": "function", "function": {"name": n, "parameters": {}}} for n in names], sees=lambda role: True))
    assert r.success
    edits = [p for n, p in made if n == "video_edit"]
    assert [e["op"] for e in edits] == ["create", "add", "update"] and edits[-1]["clip"] == "media:2" and edits[-1]["index"] == 0
    assert all(not s & {"video_graphic", "video_edit", "video_export"} for s in shown), "those calls follow by themselves"


BLUEPRINT = {"concept": "A desk lamp wakes a dark reading room at eight.",
             "look": {"palette": ["#10131f", "#e8b15a"], "light": "one brass lamp", "type": "a large serif"},
             "facts": ["Night desk", "Opens at 8 pm", "Open daily"],
             "beats": [{"seconds": [0, 3], "shows": "the dark room", "moves": "a slow push in"},
                       {"seconds": [3, 8], "shows": "the lamp lights the books", "moves": "light spreads"}],
             "materials": [{"id": "set", "kind": "scene", "make": "A reading room at night: oak desk, brass lamp, three books."}]}


@pytest.fixture
def board(tmp_path, monkeypatch):
    import backend.workspace.board_service as bs
    import backend.workspace.board_tools as bt

    monkeypatch.setattr(bs, "_service", bs.BoardService(base_dir=tmp_path))
    return bt.BoardToolContext(project_id="shop", turn_id=f"t-{tmp_path.name}")


def test_the_short_blueprint_is_materials_first_then_one_film(board):
    """The long form made a 10 s film into 4 to 9 parts and no film (iris-563, 566, 567)."""
    import backend.workspace.board_tools as bt
    from backend.workspace import blueprint

    blueprint.expect_film(board.turn_id, seconds=10, size="landscape", title="Night desk")
    refused = bt.run("board_blueprint", {"op": "write", "blueprint": {**BLUEPRINT, "beats": []}}, board)
    assert not refused["ok"] and len(refused["fix"]) == 1 and refused["fix"][0].startswith("beats")
    saved = bt.run("board_blueprint", {"op": "write", "blueprint": {"beats": BLUEPRINT["beats"]}}, board)
    assert saved["ok"] and saved["order"] == ["set", "film"], saved
    (material, film), _ = blueprint.pop_pending(board.turn_id)
    assert material["output"] == "scene_still" and not material["critical"] and "oak desk" in material["goal"]
    assert film["output"] == "short_film" and film["after"] == ["set"] and film["soft"]
    assert "Opens at 8 pm" in film["goal"] and "- 3.8 to 10 s:" in film["goal"], "the beats fill the whole film"
    assert film["spec"].items() >= {"part": "film", "seconds": 10, "size": "landscape", "title": "Night desk"}.items()
    assert film["spec"]["score"] == {}, "no music was asked for"


def test_a_plate_the_user_has_is_used_as_it_is(board):
    import io

    from PIL import Image

    import backend.workspace.board_service as bs
    import backend.workspace.board_tools as bt
    from backend.workspace import blueprint
    from backend.workspace import video_tools as vt

    png = io.BytesIO()
    Image.new("RGB", (40, 20), "#e03010").save(png, "PNG")
    ref = vt._mname(bs._service.put_blob("shop", png.getvalue(), "image/png")["sha256"])
    blueprint.expect_film(board.turn_id, seconds=10, size="landscape", title="N")
    logo = {"id": "logo", "kind": "picture", "make": "the logo", "use": ref}
    bad = bt.run("board_blueprint", {"op": "write", "blueprint": {**BLUEPRINT, "materials": [{**logo, "use": "obj:nothing"}]}}, board)
    assert not bad["ok"] and "logo" in bad["fix"][0]
    assert bt.run("board_blueprint", {"op": "write", "blueprint": {**BLUEPRINT, "materials": [logo]}}, board)["order"] == ["film"]
    assert blueprint.turn_record(board.turn_id)["made"]["logo"]["ref"] == ref


def test_a_word_in_place_of_an_address_means_make_it(board):
    """iris-581 wrote use "obj:new" for every material; the whole plan was refused."""
    import backend.workspace.board_tools as bt
    from backend.workspace import blueprint

    blueprint.expect_film(board.turn_id, seconds=10, size="landscape", title="N")
    new = [dict(BLUEPRINT["materials"][0], use=w, id=f"m{i}") for i, w in enumerate(("obj:new", "none"))]
    saved = bt.run("board_blueprint", {"op": "write", "blueprint": {**BLUEPRINT, "materials": new}}, board)
    assert saved["ok"] and saved["order"] == ["m0", "m1", "film"], saved


def test_the_logo_is_never_made_again(board):
    """iris-581 drew its own XurOrb, with coloured leaves. The real one is ready in every film (iris.xurorb)."""
    import backend.workspace.board_tools as bt
    from backend.workspace import blueprint

    blueprint.expect_film(board.turn_id, seconds=10, size="landscape", title="N")
    orb, other = dict(BLUEPRINT["materials"][0], id="xurorb", kind="picture"), dict(BLUEPRINT["materials"][0], id="shop-logo")
    saved = bt.run("board_blueprint", {"op": "write", "blueprint": {**BLUEPRINT, "materials": [orb, other]}}, board)
    assert saved["ok"] and saved["order"] == ["shop-logo", "film"], "somebody else's logo is made as usual"


def test_the_film_waits_for_its_materials_and_gets_them(board):
    from types import SimpleNamespace

    import backend.workspace.board_tools as bt
    from backend.agent.der_loop import DirectorQueue, QueueItem
    from backend.agent.kernel.der.node import _film_materials, _note_material
    from backend.agent.kernel.der.run import _der_graft_blueprint, der_seed_direction

    plan = SimpleNamespace(original_task=TASK)
    queue = DirectorQueue(objective=TASK, items=[QueueItem(step_id="s1", step_number=1, description=TASK, tool=None, params={})])
    kernel = SimpleNamespace(_current_turn_id=board.turn_id, conversation_id="c", _der_card_terminal_emitted=None)
    der_seed_direction(kernel, queue, plan)
    first = queue.items[0]
    assert first.step_id == "direction" and first._part_output == "film_plan" and "MEDIA TOOLS" not in (first.approach or "")
    assert bt.run("board_blueprint", {"op": "write", "blueprint": BLUEPRINT}, board)["ok"]
    assert _der_graft_blueprint(kernel, queue, first, (), plan)
    material, film = queue.items[-2:]
    assert "s1" in queue.vetoed_ids, "the planned sketch gives way to the blueprint"
    assert film.soft_depends_on == [material.step_id] and not film.depends_on, "a failed material does not stop the film"
    _note_material(material, board.turn_id, [{"image_png": {"path": "set.png", "media": "media:abc", "design": "obj:s"}}])
    (got,) = _film_materials(film, board.turn_id)
    assert got["id"] == "set" and got["ref"] == "media:abc" and got["path"] == "set.png"
    assert _film_materials(material, board.turn_id) == []


def test_the_film_step_sees_its_materials(tmp_path, caplog):
    from PIL import Image

    path = tmp_path / "set.png"
    Image.new("RGB", (640, 360), "#402010").save(path)
    for sees in (True, False):
        read = []

        def gen(role, messages, **k):
            read.extend(messages)
            raise RuntimeError("enough")

        run_node("Make the film", NodeContext(
            generate=gen, execute=lambda n, p: {}, format_result=lambda n, r: "", task=TASK, required_output="short_film",
            tools=[{"type": "function", "function": {"name": "board_add", "parameters": {}}}], spec={"part": "film"},
            materials=[{"id": "set", "ref": "media:abc", "path": str(path), "make": "a room"}],
            sees=lambda role: sees, look=lambda shot, q, **k: "lamp, 0.62 to 0.70 wide"))
        assert "iris.picture('media:abc'), 640 x 360" in read[1]["content"]
        assert ("0.62 to 0.70" in read[1]["content"]) is (not sees)
        assert any(isinstance(m["content"], list) for m in read) is sees
        assert "iris.flight(" in read[0]["content"], "a tool nobody is told about is never used"
    assert "context view failed" not in caplog.text, "iris-579: the pictures were not in the step's memory view"


def test_a_material_is_not_yet_the_film():
    from types import SimpleNamespace

    from backend.agent.kernel.der.finalize import _one_piece_made

    plan = SimpleNamespace(original_task=TASK)
    item = lambda path: SimpleNamespace(node_call_log=[{"image_png": {"path": path}}])
    assert not _one_piece_made(plan, [item("set.png")]) and _one_piece_made(plan, [item("set.png"), item("Night desk.mp4")])


def test_only_a_long_program_without_tools_thinks_less(monkeypatch):
    """DeepSeek, films, 3 tries each: thinking 0 programs, low effort 2 (and 0 of 4 for a long film), off 3 of 3."""
    import httpx

    from backend.agent.inference import transport as tmod

    monkeypatch.setattr(tmod, "_record_attempt", lambda *a, **kw: None)
    monkeypatch.setattr(tmod, "_record_call_time", lambda *a, **kw: None)
    sent = []

    def handler(request):
        body = json.loads(request.content)
        sent.append((body.get("thinking") or {}).get("type"))
        if body.get("stream"):
            return httpx.Response(200, text='data: {"choices": [{"delta": {"content": "ok"}, "finish_reason": "stop"}]}\n\n')
        return httpx.Response(200, json={"choices": [{"message": {"content": "ok"}, "finish_reason": "stop"}]})

    monkeypatch.setattr(tmod, "_api_transport", lambda base: httpx.MockTransport(handler))
    tool = [{"type": "function", "function": {"name": "t", "parameters": {"type": "object"}}}]
    for provider, tools, timeout in (("opencodego", None, 900), ("opencodego", tool, 900), ("opencodego", None, 60), ("other", None, 900)):
        t = tmod.ApiHttpxTransport("https://api.effort.test/v1", "k")
        t._provider_id = provider
        t.generate("m", [{"role": "user", "content": "x"}], tools, max_tokens=100, timeout_s=timeout)
    assert sent == ["disabled", None, None, None]


def test_the_film_orb_is_the_orb_of_the_app():
    """The logo is never redrawn: the film helper and the app's own drawing code share their numbers (owner 2026-12-16)."""
    import re
    from pathlib import Path

    root = Path(__file__).resolve().parents[3]
    app = (root / "components/iris/orb/OrbCanvas.tsx").read_text(encoding="utf-8")
    film = (root / "lib/workspace/motion/iris-film.js").read_text(encoding="utf-8")
    shells = lambda text: [[float(v) for v in re.findall(r"(?:scale|speed|count|alpha|size): ?([\d.]+)", row)]
                           for row in re.findall(r"\{ scale: [^}]+\}", text)][:3]
    assert len(shells(app)) == 3 and shells(app) == shells(film)
    number = lambda name: float(re.search(rf"{name} = ([\d.]+)", app).group(1))
    for name, short in (("BLOOM_ALPHA", "BLOOM_ALPHA"), ("BLOOM_RADIUS", "BLOOM_RADIUS")):
        assert number(name) == float(re.search(rf"{short} = ([\d.]+)", film).group(1))
    assert number("PULSE_DURATION") / 1000 == float(re.search(r"PULSE_S = ([\d.]+)", film).group(1))
    assert number("DEFAULT_ORBIT_PERIOD_MS") / 1000 == float(re.search(r"ORBIT_S = ([\d.]+)", film).group(1))


def test_a_dive_lands_on_the_next_world_and_a_clip_plays_inside(board, tmp_path):
    import subprocess

    from PIL import Image

    import backend.workspace.board_service as bs
    import backend.workspace.board_tools as bt
    from backend.workspace import video_tools as vt
    from backend.workspace.media import ffmpeg as ff
    from backend.workspace.media import imagecomp

    clip = tmp_path / "c.mp4"
    subprocess.run([ff.ffmpeg_bin(), "-v", "error", "-y", "-f", "lavfi", "-i", "color=red:s=64x36:d=1:r=15", "-f", "lavfi",
                    "-i", "color=blue:s=64x36:d=1:r=15", "-filter_complex", "concat=n=2", "-pix_fmt", "yuv420p", str(clip)], check=True)
    ref = vt._mname(bs._service.put_blob("shop", clip.read_bytes(), "video/mp4")["sha256"])
    body = ("const W=iris.width,H=iris.height,g=iris.layer('F').getContext('2d'),film=iris.clip('REF')\n"
            "const worlds=[{door:{x:.8,y:.3,w:.1,turn:20},draw:g=>{g.fillStyle='#00ff00';g.fillRect(0,0,W,H)}},\n"
            "{draw:g=>g.drawImage(film.at(1.5),0,0,W,H)}]\n"
            "window.render=t=>{g.clearRect(0,0,W,H);iris.flight(g,worlds,iris.keys(t,[[0,0],[1,1,'dive']]))}").replace("REF", ref)
    frame = lambda t: Image.open(__import__("io").BytesIO(vt._run_async(imagecomp.code_layers(
        body, 160, 90, t, {}, vt.program_clips(board, body)))["F"][0])).convert("RGB")
    start, end = frame(0), frame(1)
    assert start.getpixel((5, 5))[1] > 200 and start.getpixel((128, 27))[2] > 150, "the next world waits behind its door"
    corners = [end.getpixel(p) for p in ((1, 1), (158, 1), (1, 88), (158, 88), (80, 45))]
    assert all(b > 150 and g < 90 for _, g, b in corners), corners


def test_a_film_with_music_puts_its_drop_where_the_plan_can_use_it(board, monkeypatch):
    import backend.workspace.board_service as bs
    import backend.workspace.board_tools as bt
    from backend.agent.free_writing import wants_music
    from backend.workspace import blueprint
    from backend.workspace import video_tools as vt
    from backend.workspace.media import beats

    assert wants_music("16:9, with music and no narration") and not wants_music("Landscape, no music.")
    grid = {"duration": 200.0, "bpm": 120.0, "beat_seconds": 0.5, "bars": [i * 2.0 for i in range(100)], "drops": [60.0],
            "sections": [{"start": 0, "end": 60, "energy": "quiet", "start_bar": 0.0},
                         {"start": 60, "end": 200, "energy": "full", "start_bar": 60.0}]}
    monkeypatch.setattr(beats, "analyze", lambda path: grid)
    track = vt._mname(bs._service.put_blob("shop", b"ID3 a track", "audio/mpeg")["sha256"])
    bs._service.upsert("shop", kind="audio", title="Song", blob=bs._service.put_blob("shop", b"ID3 a track", "audio/mpeg"), by="user")
    blueprint.expect_film(board.turn_id, seconds=40, size="landscape", title="Flight", music=True)
    six = [dict(BLUEPRINT["materials"][0], id=f"m{i}") for i in range(8)]
    assert bt.run("board_blueprint", {"op": "write", "blueprint": {**BLUEPRINT, "materials": six}}, board)["ok"]
    goals, _ = blueprint.pop_pending(board.turn_id)
    score = goals[-1]["spec"]["score"]
    assert score["src"] == track and score["drop_at"] == 10.0 and score["in"] == 50.0, "a quarter of the way in"
    assert "drops at 10 s" in goals[-1]["goal"] and len(goals) == 7, "a long film visits up to six places"
    assert "4k" in goals[0]["goal"] and "animated feature" in goals[0]["goal"]


def test_the_music_is_in_the_cut_before_the_export(tmp_path):
    from PIL import Image

    sheet = tmp_path / "s.png"
    Image.new("RGB", (640, 360), "#223344").save(sheet)
    for broken in (False, True):
        answers, made = [f"```js\n{PROGRAM}\n```", "STATUS: done"], []

        def execute(name, p):
            made.append((name, p))
            if p.get("op") == "audio_add" and broken:
                return {"success": False, "error": "no such track"}
            return {"video_graphic": {"ok": True, "media": "media:1", "contact_sheet": str(sheet)},
                    "video_export": {"ok": True, "path": "film.mp4"}}.get(name) or {
                        "ok": True, "address": "obj:v" if name == "video_edit" else "obj:c", "version": 1}

        names = ("board_add", "board_update", "video_graphic", "video_edit", "video_export")
        r = run_node("Make the film", NodeContext(
            generate=lambda *a, **k: (answers.pop(0), "", []), execute=execute, format_result=lambda n, raw: json.dumps(raw),
            required_output="short_film", task=TASK, sees=lambda role: True,
            tools=[{"type": "function", "function": {"name": n, "parameters": {}}} for n in names],
            spec={"part": "film", "seconds": 40, "size": "landscape", "title": "F", "score": {"src": "media:s", "in": 50.0}}))
        assert r.success and [p.get("op") or n for n, p in made][-4:] == ["create", "add", "audio_add", "video_export"]
        assert made[-2][1]["out"] == 90.0


# ── iris-581: DeepSeek's own promo, 5 good places, an excellent plan and no film (2026-12-16) ─────────────────
def test_the_whole_plan_of_a_long_film_reaches_its_step(board):
    """The goal was cut at 3,200 characters: no plan after second 26 of 45, and the logo stood still for 20 s."""
    from types import SimpleNamespace

    import backend.workspace.board_tools as bt
    from backend.agent.der_loop import DirectorQueue, QueueItem
    from backend.agent.kernel.der.run import _der_graft_blueprint
    from backend.workspace import blueprint

    blueprint.expect_film(board.turn_id, seconds=45, size="landscape", title="Flight")
    beats = [{"seconds": [i * 4.5, i * 4.5 + 4.5], "shows": f"beat {i} " + "x" * 280, "moves": "y" * 290} for i in range(10)]
    assert bt.run("board_blueprint", {"op": "write", "blueprint": {**BLUEPRINT, "beats": beats}}, board)["ok"]
    item = QueueItem(step_id="direction", step_number=0, description="plan", tool=None, params={})
    queue = DirectorQueue(objective="x", items=[item])
    kernel = SimpleNamespace(_current_turn_id=board.turn_id, conversation_id="c", _der_card_terminal_emitted=None)
    assert _der_graft_blueprint(kernel, queue, item, (), SimpleNamespace(original_task="x"))
    assert all(f"beat {i} " in queue.items[-1].description for i in range(10))

    # iris-582 was ended after one hour, in the minute its film began
    from backend.agent.kernel.der import run as der_run

    assert der_run.der_backstop(kernel) == 2 * der_run._DER_TURN_BACKSTOP_S
    assert der_run.der_backstop(SimpleNamespace()) == der_run._DER_TURN_BACKSTOP_S


def test_a_long_empty_answer_is_not_asked_for_again_as_it_is(monkeypatch):
    """The same request went out three times, 8 minutes each, and ended the same way three times."""
    import httpx

    from backend.agent.inference import transport as tmod

    monkeypatch.setattr(tmod, "_record_attempt", lambda *a, **kw: None)
    sent = []

    def handler(request):
        sent.append(json.loads(request.content))
        return httpx.Response(200, text='data: {"choices": [{"delta": {"reasoning_content": "hm"}, "finish_reason": "length"}]}\n\n')

    monkeypatch.setattr(tmod, "_api_transport", lambda base: httpx.MockTransport(handler))
    t = tmod.ApiHttpxTransport("https://api.empty.test/v1", "k")
    with pytest.raises(tmod.EmptyModelResponseError):
        t.generate("m", [{"role": "user", "content": "x"}], None, max_tokens=100, timeout_s=900)
    assert len(sent) == 1

    # the next try of the step changes something: it writes without hidden thinking, once, tools or not
    t._provider_id, tool = "opencodego", [{"type": "function", "function": {"name": "t", "parameters": {"type": "object"}}}]
    tmod._THOUGHT_TOO_LONG.last = False
    for _ in range(3):
        with pytest.raises(tmod.EmptyModelResponseError):
            t.generate("m", [{"role": "user", "content": "x"}], tool, max_tokens=100, timeout_s=900)
    tmod._THOUGHT_TOO_LONG.last = False
    assert [bool(b.get("thinking")) for b in sent[1:]] == [False, True, True]


def test_a_film_part_tried_again_is_the_same_part():
    """The second try of iris-581 had neither the plan nor the materials; it browsed the library."""
    from backend.agent.agent_kernel import AgentKernel
    from backend.agent.der_loop import QueueItem

    k = object.__new__(AgentKernel)
    k.session_id, k.conversation_id, k._memory_interface = "s", "c", None
    item = QueueItem(step_id="x8", step_number=8, description="Make the film, beat by beat", tool=None, params={}, critical=True)
    item._origin_kind, item._part_output, item._part_spec = "blueprint", "short_film", {"part": "film", "seconds": 45}
    child = k._split_step(item, "verify_failed", {"x": 0, "y": 0, "xi": 0, "u": 0}, 50, "failed")[0]
    assert child.description == item.description and child._part_output == "short_film" and child._part_spec == item._part_spec


def test_the_camera_frame_runs_as_it_is_and_lands_on_each_place(board, tmp_path):
    """Asked to work out doors and zooms itself, DeepSeek thought 98,000 characters and wrote nothing."""
    import io

    from PIL import Image

    import backend.workspace.board_service as bs
    from backend.agent.node_executor import _flight_frame
    from backend.workspace import video_tools as vt
    from backend.workspace.media import imagecomp

    materials = []
    for name, size, color in (("red", (640, 360), "#ff0000"), ("blue", (640, 360), "#0000ff"), ("note", (600, 200), "#ffffff")):
        path = tmp_path / f"{name}.png"
        Image.new("RGB", size, color).save(path)
        materials.append({"id": name, "path": str(path), "ref": vt._mname(bs._service.put_blob("shop", path.read_bytes(), "image/png")["sha256"])})
    ctx = NodeContext(generate=None, execute=None, format_result=None, tools=[], task="a film for IRIS", materials=materials,
                      spec={"seconds": 30, "score": {"beat": .5, "drop_at": 8.0}})
    text = _flight_frame(ctx)
    program, _, cut = program_in(text[text.index("```js"):])
    assert program and not cut and "name: 'note'" not in program and "card(g" in program and "iris.xurorb(" in program
    frame = lambda t: Image.open(io.BytesIO(vt._run_async(imagecomp.code_layers(
        program, 320, 180, t, vt.program_pictures(board, program)))["Film"][0])).convert("RGB")
    start, end = frame(0), frame(20)
    assert start.getpixel((10, 10))[0] > 200 and start.getpixel((160, 90))[2] > 150, "the next place waits in its door"
    assert all(end.getpixel(p)[2] > 200 and end.getpixel(p)[0] < 60 for p in ((1, 1), (318, 1), (1, 178), (318, 178), (160, 90)))
    assert _flight_frame(NodeContext(generate=None, execute=None, format_result=None, tools=[], materials=materials[:1],
                                     spec={"seconds": 10})) == "", "a film in one place needs no flight"


def test_a_film_does_not_wait_for_endless_polishing(monkeypatch):
    """iris-582: one of five places was edited for 56 minutes while the film stood still."""
    from backend.agent import node_executor as ne

    for limit, ends in ((600.0, False), (0.0, True)):
        monkeypatch.setattr(ne, "MATERIAL_S", limit)
        made = []

        def gen(role, messages, **k):
            if len(made) > 11:
                raise RuntimeError("it never stopped")
            call = ("scene_edit", {"op": "update", "object_id": "obj:s", "n": len(made)})
            return "", "", [{"id": f"c{len(made)}", "type": "function", "function": {"name": call[0], "arguments": json.dumps(call[1])}}]

        def execute(name, p):
            made.append(name)
            return ({"ok": True, "address": "obj:s", "version": len(made)} if name == "scene_edit" else
                    {"ok": True, "media": "media:a", "file": "s.png", "preview_current": True})

        r = run_node("Build the place", NodeContext(
            generate=gen, execute=execute, format_result=lambda n, raw: json.dumps(raw), required_output="scene_still",
            tools=[{"type": "function", "function": {"name": n, "parameters": {}}} for n in ("scene_edit", "scene_render")],
            spec={"part": "harbour", "size": "4k"}))
        assert r.success is ends
        if ends:
            assert made == ["scene_edit", "scene_render"] and r.calls[-1]["image_png"]["media"] == "media:a"
