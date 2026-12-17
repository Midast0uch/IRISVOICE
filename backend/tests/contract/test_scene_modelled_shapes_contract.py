"""Shapes that are modelled: lathe, extrude, tube, blob, soft box, copies, fade.

Owner, 2026-12-16, of a promo whose castle, whale and ship were flat drawings: "they look more like svg clip art
than detailed disney assets". A box of primitives cannot show a curved roof, a sail or an animal.
"""
import json

import pytest

from backend.workspace import board_service as bs
from backend.workspace import board_tools as bt
from backend.workspace.media import scene3d

SHAPES = [
    {"id": "roof", "shape": "lathe", "profile": [[.6, 0], [.3, .5], [0, 1.2]], "smooth": True, "position": [-3, 0, 0],
     "material": {"fade": ["#7a1f5c", "#ff6f91"]}},
    {"id": "sail", "shape": "extrude", "outline": [[0, 0], [1, 0], [.8, 1.2]], "depth": .1, "bevel": .03, "position": [-1.5, 0, 0]},
    {"id": "rope", "shape": "tube", "path": [[0, 0, 0], [.3, .6, 0], [0, 1.2, 0]], "radius": .12, "radius_end": .03},
    {"id": "fish", "shape": "blob", "balls": [[0, .5, 0, .5, .35, .3], [-.6, .5, 0, .2]], "blend": .5, "position": [1.5, 0, 0]},
    {"id": "soft", "shape": "box", "size": [.8, .8, .8], "bevel": .2, "position": [3, .4, 0]},
    {"id": "stones", "shape": "sphere", "size": [.1], "copies": [[i * .3 - 3, -.3, 0, 0, 1] for i in range(20)]}]


@pytest.fixture
def ctx(tmp_path, monkeypatch):
    monkeypatch.setattr(bs, "_service", bs.BoardService(base_dir=tmp_path))
    monkeypatch.setenv("IRIS_EXPORT_DIR", str(tmp_path))
    return bt.BoardToolContext(project_id="shop", turn_id="t", project_root=str(tmp_path))


def test_each_modelled_shape_is_drawn_whole(ctx):
    from PIL import Image

    made = bt.run("scene_edit", {"op": "create", "title": "Shapes", "size": "960x540", "seconds": 1, "background": "#000000",
                                 "objects": SHAPES, "lights": [{"type": "ambient", "color": "#ffffff", "intensity": 3}],
                                 "camera": {"fov": 30, "position": [0, .8, 9], "target": [0, .6, 0]}}, ctx)
    assert made["ok"], made
    assert "ignored" not in made
    still = bt.run("scene_render", {"object_id": made["address"], "still_at": .5}, ctx)
    assert still["ok"], still
    im = Image.open(still["file"]).convert("L")
    unit = 540 / (2 * 9 * .2679)              # pixels per metre at the objects' distance
    seen = lambda x, y: im.getpixel((int(480 + x * unit), int(270 - (y - .6) * unit)))
    for name, x, y in (("roof", -3, .3), ("sail", -.95, .3), ("rope", .22, .5), ("fish", 1.5, .5), ("soft", 3, .4), ("stone", -2.4, -.3)):
        assert seen(x, y) > 25, f"{name} is not there"
    assert seen(3.39, .79) < 25, "the corner of the soft box is round"
    assert seen(-2.6, 1.1) < 25 and seen(.62, 1.0) < 25


def test_a_field_no_object_has_is_named_not_dropped_in_silence(ctx):
    made = bt.run("scene_edit", {"op": "create", "title": "S", "objects": [
        {"id": "a", "shape": "box", "colour": "#ff0000"}]}, ctx)
    assert made["ok"] and "colour" in made["ignored"]


def test_a_part_sticks_to_a_curved_body_where_it_is_seen(ctx):
    """2026-12-16: a whale's mouth was inside its head and its eye beside it: a surface was guessed in numbers."""
    from PIL import Image

    body = {"id": "body", "shape": "blob", "balls": [[0, 0, 0, 1.2, .9, .8]], "material": {"color": "#0000ff"}}
    lit = lambda c: {"color": c, "emissive": c, "emissive_intensity": 1}
    parts = [{"id": "eye", "shape": "sphere", "size": [.12], "stick": {"to": "body", "at": [.7, .3]}, "material": lit("#ff0000")},
             {"id": "mouth", "shape": "tube", "path": [[-.6, -.2, 0], [0, -.45, 0], [.6, -.2, 0]], "radius": .05,
              "stick": {"to": "body"}, "material": lit("#00ff00")},
             {"id": "lost", "shape": "sphere", "size": [.12], "position": [-.7, .3, 0], "material": lit("#ff0000")}]
    made = bt.run("scene_edit", {"op": "create", "title": "Face", "size": "960x540", "seconds": 1, "background": "#000000",
                                 "objects": [body, *parts], "lights": [{"type": "ambient", "color": "#ffffff", "intensity": 2}],
                                 "camera": {"fov": 30, "position": [0, 0, 9], "target": [0, 0, 0]}}, ctx)
    assert made["ok"], made
    im = Image.open(bt.run("scene_render", {"object_id": made["address"], "still_at": .5}, ctx)["file"]).convert("RGB")
    unit = 540 / (2 * 8.3 * .2679)
    at = lambda x, y: im.getpixel((int(480 + x * unit), int(270 - y * unit)))
    assert at(.7, .3)[0] > 120 > at(.7, .3)[2] and at(0, -.42)[1] > 120, "the eye and the mouth are on the skin"
    assert at(-.7, .3)[2] > at(-.7, .3)[0], "the guessed one is inside the body, where nobody sees it"


def test_a_picture_on_a_soft_box_is_not_stretched(ctx):
    from PIL import Image

    half = Image.new("RGB", (100, 100), "#ff0000")
    half.paste("#00ff00", (0, 0, 100, 30))
    half.save(ctx.project_root + "/half.png")
    made = bt.run("scene_edit", {"op": "create", "title": "Sail", "size": "600x600", "seconds": 1, "background": "#000000", "objects": [
        {"id": "s", "shape": "box", "size": [2, 2, .06], "bevel": .03, "bulge": .3, "taper": .8, "image": "half.png"}],
        "lights": [{"type": "ambient", "color": "#ffffff", "intensity": 3}],
        "camera": {"fov": 20, "position": [0, 0, 9], "target": [0, 0, 0]}}, ctx)
    assert made["ok"], made
    im = Image.open(bt.run("scene_render", {"object_id": made["address"], "still_at": .5}, ctx)["file"]).convert("RGB")
    column = [im.getpixel((300, y)) for y in range(600)]
    green, red = sum(g > 90 and r < 60 for r, g, b in column), sum(r > 90 and g < 60 for r, g, b in column)
    assert .25 < green / (green + red) < .36, (green, red)


@pytest.mark.parametrize("wrong,says", [
    ({"shape": "lathe", "profile": [[-1, 0], [0, 1]]}, "profile"), ({"shape": "extrude", "outline": [[0, 0]]}, "outline"),
    ({"shape": "tube"}, "path"), ({"shape": "blob", "balls": [[0, 0, 0, 0]]}, "balls"),
    ({"shape": "sphere", "copies": [[0, 0, 0]] * 2001}, "copies"), ({"shape": "box", "material": {"fade": ["red"]}}, "fade"),
    ({"shape": "box", "stick": {"to": "x", "at": [0, 0]}}, "stick")])
def test_a_wrong_shape_is_answered_with_what_it_needs(wrong, says):
    prog = scene3d.new_program(640, 360, 1, "#000000")
    prog["objects"] = [{"id": "x", **wrong}]
    assert any(says in e for e in scene3d.validate(prog))


def test_the_tool_text_names_every_shape_the_engine_has():
    from backend.agent.tool_registry import get_registry_tools, to_function_schema

    text = json.dumps([t for t in to_function_schema(get_registry_tools()) if t["function"]["name"] == "scene_edit"])
    assert not [s for s in scene3d.SHAPES if s not in text], "a shape nobody is told about is never used"


def test_what_hangs_in_the_air_is_named_and_standing_on_top_cures_it(ctx):
    """iris-581 (DeepSeek): crates, balls and planks floated over its harbour; no model sees that in its numbers."""
    table = [{"id": "top", "shape": "box", "size": [3, .1, 2], "position": [0, .75, 0]},
             {"id": "legs", "shape": "box", "size": [.1, .7, .1], "copies": [[x, .35, z] for x in (-1.4, 1.4) for z in (-.9, .9)]}]
    loose = [{"id": "cup", "shape": "cylinder", "size": [.1, .1, .2], "position": [.5, 1.4, 0]},
             {"id": "moon", "shape": "sphere", "size": [.3], "position": [2, 4, -3]}]
    scene = {"op": "create", "title": "Table", "size": "640x360", "seconds": 1, "ground": {"color": "#333333"},
             "camera": {"fov": 40, "position": [0, 1.6, 5], "target": [0, .8, 0]}}

    def advice(objects):
        made = bt.run("scene_edit", {**scene, "objects": objects}, ctx)
        assert made["ok"], made
        return " ".join(bt.run("scene_render", {"object_id": made["address"], "still_at": .5}, ctx).get("framing") or [])

    said = advice(table + loose)
    assert "cup" in said and "stick" in said and "moon" not in said and "legs" not in said and "top" not in said.split("Stand")[0]
    cup = {"id": "cup", "shape": "cylinder", "size": [.1, .1, .2], "stick": {"to": "top", "side": "top", "at": [.5, 0]}}
    assert "hang in the air" not in advice(table + [cup, loose[1]])
