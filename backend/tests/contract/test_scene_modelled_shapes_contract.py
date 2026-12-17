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


@pytest.mark.parametrize("wrong,says", [
    ({"shape": "lathe", "profile": [[-1, 0], [0, 1]]}, "profile"), ({"shape": "extrude", "outline": [[0, 0]]}, "outline"),
    ({"shape": "tube"}, "path"), ({"shape": "blob", "balls": [[0, 0, 0, 0]]}, "balls"),
    ({"shape": "sphere", "copies": [[0, 0, 0]] * 2001}, "copies"), ({"shape": "box", "material": {"fade": ["red"]}}, "fade")])
def test_a_wrong_shape_is_answered_with_what_it_needs(wrong, says):
    prog = scene3d.new_program(640, 360, 1, "#000000")
    prog["objects"] = [{"id": "x", **wrong}]
    assert any(says in e for e in scene3d.validate(prog))


def test_the_tool_text_names_every_shape_the_engine_has():
    from backend.agent.tool_registry import get_registry_tools, to_function_schema

    text = json.dumps([t for t in to_function_schema(get_registry_tools()) if t["function"]["name"] == "scene_edit"])
    assert not [s for s in scene3d.SHAPES if s not in text], "a shape nobody is told about is never used"
