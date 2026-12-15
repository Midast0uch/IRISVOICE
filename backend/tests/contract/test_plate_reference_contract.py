"""D40 plate references: one plate uses another plate's output by address, version and part.

Real BoardService on a temp folder, the real compositor and the real Reel tools. Each case
pins one rule of backend/workspace/plateref.py:

  - a reference saves PINNED (exact version, stable layer id) and reports it;
  - the consumer renders the pinned version even after the source moves on, and
    board_open / composition say "changed" with the re-pin text, never silently follow;
  - a removed source keeps rendering its pinned version and reads "unavailable";
    a NEW reference to it is refused;
  - unclear, missing or impossible references are refused with the choices;
  - a reference never reaches a file path, other projects, or non-media fields;
  - a render is cached by (plate, version, part) and the cache index is bounded;
  - a too-deep chain is stopped by the depth guard.
"""
import json

import pytest

from backend.workspace import board_service as bs
from backend.workspace import board_tools as bt
from backend.workspace import plateref


@pytest.fixture
def svc(tmp_path, monkeypatch):
    s = bs.BoardService(base_dir=tmp_path)
    monkeypatch.setattr(bs, "_service", s)
    monkeypatch.setenv("IRIS_IMAGE_EXPORT_DIR", str(tmp_path))
    monkeypatch.setenv("IRIS_EXPORT_DIR", str(tmp_path))
    return s


def _ctx(project="shop", turn="t1"):
    return bt.BoardToolContext(project_id=project, turn_id=turn)


def _run(tool, ctx=None, **params):
    out = bt.run(tool, params, ctx or _ctx())
    assert out.get("ok"), out
    return out


def _poster(title="Pavilion", project="shop"):
    ctx = _ctx(project)
    oid = _run("image_edit", ctx, op="create", title=title, size=[200, 120])["address"]
    _run("image_edit", ctx, object_id=oid, op="layer_add", type="shape", shape="rect", name="Wall",
         x=.5, y=.5, w=1, h=1, fill="#2561df")
    _run("image_edit", ctx, object_id=oid, op="layer_add", type="shape", shape="circle", name="Sun",
         x=.3, y=.4, w=.3, h=.5, fill="#ffcc00")
    return oid


def _design(svc, address):
    oid = bt._oid(address, _ctx())
    head = svc.read("shop")["heads"][oid]
    return json.loads(bt._text_head(_ctx(), head))


def test_a_layer_reference_saves_pinned_and_renders_that_layer(svc):
    from PIL import Image

    source = _poster()
    host = _run("image_edit", op="create", title="Kiosk", size=[200, 120])["address"]
    out = _run("image_edit", object_id=host, op="layer_add", type="image", name="Borrowed sun",
               src=f"{source}#Sun", x=.5, y=.5, w=1, h=1)
    pinned = f"{source}@v3#l2"
    assert out["references_pinned"] == [pinned], "the name resolves to the stable layer id at the head"
    assert _design(svc, host)["layers"][0]["src"] == pinned
    png = Image.open(_run("image_export", object_id=host)["path"]).convert("RGBA")
    assert png.getpixel((60, 48))[:3] == (255, 204, 0), "the Sun layer is drawn"
    assert png.getpixel((190, 110))[:3] != (37, 97, 223), "the Wall layer is not: one layer only"


def test_the_consumer_keeps_its_version_and_reports_the_change(svc):
    source = _poster()
    host = _run("image_edit", op="create", title="Kiosk", size=[200, 120])["address"]
    _run("image_edit", object_id=host, op="layer_add", type="image", src=f"{source}#Sun", x=.5, y=.5, w=1, h=1)
    before = _run("image_export", object_id=host)["path"]
    _run("image_edit", object_id=source, op="layer_update", layer="Sun", fill="#ff0000")
    after = _run("image_export", object_id=host)["path"]
    assert open(before, "rb").read() == open(after, "rb").read(), "a pinned use never follows the head"
    ref = _run("board_open", object_id=host)["references"][0]
    assert ref["status"] == "changed" and ref["current_version"] == 4 and ref["part_name"] == "Sun"
    assert ref["part_at_head"] == "changed" and ref["refresh"] == f"{source}@v4#l2"
    _run("image_edit", object_id=host, op="layer_update", layer="l1", src=ref["refresh"])
    assert _run("board_open", object_id=host)["references"][0]["status"] == "current"


def test_a_removed_source_keeps_rendering_and_refuses_new_uses(svc):
    source = _poster()
    host = _run("image_edit", op="create", title="Kiosk", size=[200, 120])["address"]
    _run("image_edit", object_id=host, op="layer_add", type="image", src=f"{source}#Sun", x=.5, y=.5, w=1, h=1)
    svc.remove("shop", [bt._oid(source, _ctx())])
    assert _run("board_open", object_id=host)["references"][0]["status"] == "unavailable"
    assert _run("image_export", object_id=host)["ok"], "the pinned version still renders"
    refused = bt.run("image_edit", {"object_id": host, "op": "layer_add", "type": "image",
                                    "src": f"{source}#Sun"}, _ctx())
    assert refused["ok"] is False and "removed" in str(refused)


@pytest.mark.parametrize("ref, says", [
    ("{source}#Nope", "no layer #Nope"),
    ("{source}@v9#Sun", "no v9"),
    ("obj:../../windows/win.ini", "no plate"),
])
def test_impossible_references_are_refused_with_the_choices(svc, ref, says):
    source = _poster()
    host = _run("image_edit", op="create", title="Kiosk", size=[200, 120])["address"]
    out = bt.run("image_edit", {"object_id": host, "op": "layer_add", "type": "image",
                                "src": ref.format(source=source)}, _ctx())
    assert out["ok"] is False and says in str(out)


def test_an_ambiguous_layer_name_lists_the_ids(svc):
    source = _poster()
    _run("image_edit", object_id=source, op="layer_add", type="shape", shape="rect", name="Sun",
         x=.8, y=.2, w=.1, h=.1, fill="#ffffff")
    with pytest.raises(bs.BoardError, match=r"names 2 layers.*\(l2\).*\(l3\)"):
        plateref.pin("shop", f"{source}#Sun")


def test_kinds_without_media_and_parts_on_files_are_refused(svc):
    code = _run("board_add", kind="code", title="Sketch", body="draw()")["address"]
    with pytest.raises(bs.BoardError, match="from_code"):
        plateref.pin("shop", code)
    source = _poster()
    render = _run("image_export", object_id=source)["plate"]
    assert plateref.pin("shop", render).startswith(render + "@v")
    with pytest.raises(bs.BoardError, match="no parts"):
        plateref.resolve(_ctx(), plateref.pin("shop", render) + "#l1")


def test_references_stay_inside_their_project(svc):
    other = _poster(project="elsewhere")
    with pytest.raises(bs.BoardError, match="no plate"):
        plateref.pin("shop", other)


def test_only_media_fields_are_pinned():
    prog = {"items": [{"clip": "media:abc"}], "graphic_source": {"code_plate": "obj:feedface"},
            "lineage": {"program": "obj:x@v2"}}
    assert plateref.pin_program("shop", prog) == []
    assert plateref.refs_in(prog) == []


def test_a_render_is_cached_by_version_and_the_index_is_bounded(svc, monkeypatch):
    from backend.workspace.media import imagecomp

    source = _poster()
    calls = []
    real = imagecomp.render

    async def counted(*args, **kwargs):
        calls.append(args[1])
        return await real(*args, **kwargs)

    monkeypatch.setattr(imagecomp, "render", counted)
    first = plateref.resolve(_ctx(), f"{source}@v3#Sun")
    again = plateref.resolve(_ctx(), f"{source}@v3#l2")
    assert first == again and len(calls) == 1, "same version and part: rendered once"
    monkeypatch.setattr(plateref, "CACHE_MAX", 2)
    for part in ("l1", "l2", None):
        plateref.resolve(_ctx(), f"{source}@v3" + (f"#{part}" if part else ""))
    cache = json.loads(plateref._cache_file("shop").read_text())
    assert len(cache) == 2


def test_a_reel_uses_a_layer_and_composition_reports_it(svc):
    from backend.workspace import composition

    source = _poster()
    reel = _run("video_edit", op="create", title="Promo", size="square")["address"]
    out = _run("video_edit", object_id=reel, op="add", clip=f"{source}#Sun", seconds=2)
    assert out["references_pinned"] == [f"{source}@v3#l2"]
    state = composition.snapshot("shop", root_id=bt._oid(reel, _ctx()))
    assert state["references"][0]["status"] == "current"
    assert f"{source}@v3#l2" in state["media"]
    _run("image_edit", object_id=source, op="layer_update", layer="Sun", fill="#ff0000")
    state = composition.snapshot("shop", root_id=bt._oid(reel, _ctx()))
    assert state["references"][0]["status"] == "changed"
    from backend.workspace import blueprint
    brief = blueprint._composition_summary(None, "shop")      # the one Reel is the root
    assert f"uses {source}@v3#l2: source changed (now v4)" in brief


def test_a_reel_program_is_used_through_its_export_only(svc):
    reel = _run("video_edit", op="create", title="Promo", size="square")["address"]
    with pytest.raises(bs.BoardError, match="no export yet"):
        plateref.resolve(_ctx(), reel)


def test_a_chain_deeper_than_the_guard_is_stopped(svc, monkeypatch):
    first = _poster()
    second = _run("image_edit", op="create", title="Two", size=[200, 120])["address"]
    _run("image_edit", object_id=second, op="layer_add", type="image", src=f"{first}#Sun", x=.5, y=.5, w=1, h=1)
    third = _run("image_edit", op="create", title="Three", size=[200, 120])["address"]
    _run("image_edit", object_id=third, op="layer_add", type="image", src=second, x=.5, y=.5, w=1, h=1)
    monkeypatch.setattr(plateref, "DEPTH_MAX", 1)
    monkeypatch.setattr(plateref, "_cache_get", lambda *a: None)
    with pytest.raises(bs.BoardError, match="too deep or circular"):
        plateref.resolve(_ctx(), plateref.pin("shop", third))


def test_a_scene_texture_keeps_a_layer_reference(svc):
    """Textures are pictures too: a design layer stays a pinned reference on the scene and
    the scene page receives its pixels; board_open reports its staleness."""
    from backend.workspace import scene_tools as st

    source = _poster()
    scene = _run("scene_edit", op="create", title="Stage", size="480x270", seconds=1)["address"]
    _run("scene_edit", object_id=scene, op="add", objects=[{"id": "panel", "shape": "box", "image": f"{source}#Sun"}])
    head = svc.read("shop")["heads"][bt._oid(scene, _ctx())]
    prog = json.loads(bt._text_head(_ctx(), head))
    assert prog["objects"][0]["image"] == f"{source}@v3#l2"
    assert "data:image/png;base64," in st._scene_page(_ctx(), prog)
    _run("image_edit", object_id=source, op="layer_update", layer="Sun", fill="#ff0000")
    ref = _run("board_open", object_id=scene)["references"][0]
    assert ref["status"] == "changed" and ref["refresh"] == f"{source}@v4#l2"


def test_a_user_edit_through_the_api_saves_pinned_and_refuses_bad_references(svc):
    """The user's path (POST /api/board/{project}/objects) writes bodies without the agent
    tools. A reference written there saves pinned too, and an impossible one is refused."""
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from backend.api.board import router

    source = _poster()
    app = FastAPI()
    app.include_router(router)
    client = TestClient(app)
    host = _run("image_edit", op="create", title="Kiosk", size=[200, 120])["address"]
    prog = _design(svc, host)
    prog["layers"].append({"id": "l1", "type": "image", "src": f"{source}#Sun", "x": .5, "y": .5, "w": 1, "h": 1})
    oid = bt._oid(host, _ctx())
    saved = client.post("/api/board/shop/objects", json={"kind": "image", "title": "Kiosk", "object_id": oid,
                                                         "body": json.dumps(prog)}).json()
    assert "error" not in saved, saved
    assert _design(svc, host)["layers"][-1]["src"] == f"{source}@v3#l2"
    prog["layers"][-1]["src"] = f"{source}#Nope"
    refused = client.post("/api/board/shop/objects", json={"kind": "image", "title": "Kiosk", "object_id": oid,
                                                           "body": json.dumps(prog)})
    assert "no layer #Nope" in refused.text


def test_a_step_that_puts_a_plate_into_an_edit_keeps_video_edit():
    """Live iris-464: the 60 -> 23 tool menu cut dropped video_edit for "add the Caption layer
    of my Pavilion poster as a 3 second shot" in a Promo video, and the step could not act."""
    from backend.agent.node_executor import NODE_BOARD_TOOLS, board_tools_for_goal

    goal = ("In my Promo video on the Workspace board, add the Caption layer of my Pavilion poster as a "
            "3 second shot. Keep it linked to the poster layer instead of exporting a copy.")
    need = board_tools_for_goal(goal, set(NODE_BOARD_TOOLS))
    assert "video_edit" in need and "board_open" in need
    assert "video_edit" not in board_tools_for_goal("Edit the poster and add a Sun layer.", set(NODE_BOARD_TOOLS))


def test_a_query_naming_several_plates_still_maps_them(svc):
    _poster()
    _run("video_edit", op="create", title="Promo", size="square")
    out = _run("board_read", query="Promo video Pavilion poster")
    titles = {p["title"] for plates in out["regions"].values() for p in plates}
    assert {"Pavilion", "Promo"} <= titles and "query_note" in out
    exact = _run("board_read", query="Pavilion")
    assert "query_note" not in exact


def test_putting_existing_parts_into_a_plate_is_an_edit_not_a_new_piece():
    """Live iris-465: 5 min 51 s of creative direction ran before an assembly edit. Putting
    the/my existing parts into an existing plate skips direction; a new piece keeps it."""
    from backend.agent.kernel.der.run import creative_turn

    assert not creative_turn("In my Promo video on the Workspace board, add the Caption layer of my "
                             "Pavilion poster as a 3 second shot.")
    assert not creative_turn("Put my logo plate at the end of the Promo video on the board.")
    assert creative_turn("Add a new intro scene to my Promo video on the Workspace board.")
    assert creative_turn("Make a promo video on the Workspace board about our tea shop.")


def test_changing_a_property_of_an_existing_plate_is_an_edit_not_a_new_piece():
    """Live iris-488/490 (T17 image gate): "Make the background of my Night desk poster ... dark
    green" ran a 359-452 s direction node with four rejected blueprints before a one-colour
    change. Changing the/my existing plate skips direction; a new piece keeps it."""
    from backend.agent.kernel.der.run import creative_turn

    assert not creative_turn("Make the background of my Night desk poster on the Workspace board dark green.")
    assert not creative_turn("Change the title of my landing page on the Workspace board to Night desk.")
    assert creative_turn("Make my tea shop a new poster on the Workspace board.")
    assert creative_turn("Make a poster for my tea shop on the Workspace board.")


def test_a_short_step_goal_does_not_hide_the_request_tools():
    """Live iris-465: the step goal "Open the Promo video plate" gave board_open only, so the
    request's video_edit never reached the menu."""
    from backend.tests._kernel_source import kernel_function_source

    src = kernel_function_source("_der_run_node")
    assert "board_tools_for_goal(goal, _menu) | board_tools_for_goal(task, _menu)" in src


def test_schema_bracket_notation_is_read_as_the_reference():
    """Live iris-466: the model copied the schema's optional-part brackets literally,
    "obj:x[@v3][#l2]", and two video_edit calls failed before it dropped them."""
    assert plateref.parse("obj:dfa74a1c4877[@v3][#l2]") == ("obj:dfa74a1c4877", 3, "l2")
    assert plateref.parse("obj:dfa74a1c4877[@v3]#l2") == ("obj:dfa74a1c4877", 3, "l2")
    assert plateref.parse("obj:dfa74a1c4877@v3#l2") == ("obj:dfa74a1c4877", 3, "l2")


def test_a_scene_goal_keeps_the_scene_tools_on_the_menu():
    """Live iris-498 (T17 scene gate): the scene step's menu had image tools and board_view but
    no scene_edit, so it could not edit the scene. "scene" names the scene tools; in a video
    goal "scene" is a shot and does not."""
    from backend.agent.node_executor import board_tools_for_goal

    allowed = {"board_open", "board_read", "board_view", "scene_edit", "scene_render", "image_edit",
               "image_export", "video_edit", "video_text", "board_add"}
    need = board_tools_for_goal("Add the text Open daily below the sign in my Night desk sign scene "
                                "on the Workspace board, then render a still at 0.5 s.", allowed)
    assert {"scene_edit", "scene_render", "board_open"} <= need, need
    video = board_tools_for_goal("Add a new intro scene to my Promo video on the Workspace board.", allowed)
    assert "scene_edit" not in video, video
