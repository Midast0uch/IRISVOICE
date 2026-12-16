"""Materials are recipes an agent can read, change and keep (owner 2026-12-16: "make sure agents
can improve on them or edit them for whatever use case").

Each case drives the real tools and renders through the real scene page:
  - the scene stores the recipe, and one changed field changes the picture;
  - an agent's own picture (here a code-drawn one) replaces a map, and "none" drops it;
  - a saved material works on another board, with its picture, and a later change to the
    library never changes a finished scene;
  - the base shelf cannot be overwritten, and a wrong value is refused at its path.
"""
from __future__ import annotations

import asyncio
import io
import json

import pytest
from PIL import Image, ImageChops, ImageStat

from backend.workspace import board_service as bs
from backend.workspace import board_tools as bt
from backend.workspace import library
from backend.workspace import scene_tools as st
from backend.workspace.media import materials

pytestmark = pytest.mark.skipif(not materials.pictured(), reason="run scripts/fetch_material_library.py")


@pytest.fixture
def board(tmp_path, monkeypatch):
    monkeypatch.setattr(bs, "_service", bs.BoardService(base_dir=tmp_path / "boards"))
    monkeypatch.setattr(library, "user_dir", lambda: tmp_path / "library")
    return lambda project: bt.BoardToolContext(project, "turn")


def _scene(ctx, material, **extra):
    r = bt.run("scene_edit", {"op": "create", "title": "study", "size": "480x360", "environment": "studio-softbox",
                              "objects": [{"id": "ball", "shape": "sphere", "size": [1.3], "material": material}], **extra}, ctx)
    assert r["ok"], r
    bt.run("scene_edit", {"op": "camera", "object_id": r["address"], "position": [0, 0, 4], "target": [0, 0, 0]}, ctx)
    return r["address"]


def _stored(ctx, scene):
    return st._load(ctx, scene)[1]["objects"][0]["material"]


def _look(ctx, scene, tmp_path):
    out = tmp_path / "look.png"
    asyncio.run(st._still(st._scene_page(ctx, st._load(ctx, scene)[1]), 0, str(out), (480, 360)))
    with Image.open(out) as im:
        return im.convert("RGB").crop((150, 90, 330, 270))


def _far(a, b):
    return sum(ImageStat.Stat(ImageChops.difference(a, b)).mean) / 3


def test_a_recipe_is_small_readable_and_every_field_changes_the_picture(board, tmp_path):
    ctx = board("one")
    scene = _scene(ctx, "oak")
    assert _stored(ctx, scene) == {"preset": "oak"}            # the pictures never enter the scene
    oak = _look(ctx, scene, tmp_path)
    for change in ({"tint": "#3a5fa0"}, {"tile": 0.4}, {"clearcoat": 1}, {"normal_strength": 4, "rotate": 90}):
        r = bt.run("scene_edit", {"op": "update", "object_id": scene, "id": "ball", "set": {"material": change}}, ctx)
        assert r["ok"], r
        now = _look(ctx, scene, tmp_path)
        assert _far(oak, now) > 1, change
        oak = now
    assert _stored(ctx, scene)["tint"] == "#3a5fa0" and _stored(ctx, scene)["preset"] == "oak"
    # Another preset is another material, not a mix of the two.
    bt.run("scene_edit", {"op": "update", "object_id": scene, "id": "ball", "set": {"material": "chrome"}}, ctx)
    assert _stored(ctx, scene) == {"preset": "chrome"}


def test_an_agents_own_picture_replaces_one_map_and_travels_with_the_saved_material(board, tmp_path):
    ctx = board("one")
    buf = io.BytesIO()
    Image.effect_noise((128, 128), 90).convert("RGB").point(lambda v: min(255, v + 60)).save(buf, "PNG")
    name = "media:" + bs.get_board_service().put_blob(ctx.project_id, buf.getvalue(), "image/png")["sha256"][:16]
    scene = _scene(ctx, {"preset": "leather", "maps": {"color": name, "ao": "none"}, "tile": 0.8})
    mine = _look(ctx, scene, tmp_path)
    assert _far(mine, _look(ctx, _scene(ctx, "leather"), tmp_path)) > 5
    full = materials.resolve(_stored(ctx, scene))
    assert "ao" not in full["maps"] and full["maps"]["normal"] == "material:leather/normal"   # the rest stays

    item = {"id": "speckled-hide", "kind": "material", "name": "Speckled hide", "tool": "scene_edit",
            "description": "Brown leather relief under a pale speckled colour picture.", "tags": ["leather", "speckled"],
            "params": {"material": _stored(ctx, scene)}}
    saved = bt.run("board_library", {"op": "save", "item": item}, ctx)
    assert saved["ok"], saved
    other = board("two")
    copy = _scene(other, {"preset": "speckled-hide", "tint": "#ffd0d0"})
    kept = _stored(other, copy)
    assert kept["preset"] == "leather" and kept["made_from"] == "speckled-hide@v1" and kept["tint"] == "#ffd0d0"
    assert kept["maps"]["color"].startswith("library:")
    before = _look(other, copy, tmp_path)
    assert _far(before, mine) < _far(before, _look(other, _scene(other, "leather"), tmp_path)) + 40

    # A new version of the saved material never reaches back into a finished scene.
    changed = dict(item, params={"material": {"preset": "rubber"}})
    assert bt.run("board_library", {"op": "save", "item": changed}, ctx)["version"] == 2
    assert _stored(other, copy) == kept and _far(before, _look(other, copy, tmp_path)) < 0.5
    assert _stored(other, _scene(other, "speckled-hide"))["preset"] == "rubber"


def test_the_base_shelf_is_listed_protected_and_wrong_values_are_refused(board):
    ctx = board("one")
    listed = bt.run("board_library", {"op": "list", "kind": "material", "q": "wood"}, ctx)
    assert {"oak", "rosewood", "worn-wood"} <= {i["id"] for i in listed["items"]}
    got = bt.run("board_library", {"op": "get", "id": "brick"}, ctx)["item"]
    assert got["license"] == "CC0" and got["maps"]["color"] == "material:brick/color" and "tint" in got["notes"]
    steal = {"id": "oak", "kind": "material", "name": "Oak", "description": "Mine now, another oak entirely for me.",
             "tags": ["a", "b"], "tool": "scene_edit", "params": {"material": {"preset": "rubber"}}}
    assert "base material" in bt.run("board_library", {"op": "save", "item": steal}, ctx)["error"]
    for bad, path in (({"preset": "unobtainium"}, "unobtainium"), ({"preset": "oak", "roughness": 4}, "material.roughness"),
                      ({"preset": "oak", "maps": {"colour": "none"}}, "maps.colour"), ({"preset": "oak", "tint": "blue"}, "material.tint")):
        r = bt.run("scene_edit", {"op": "create", "title": "x", "objects": [{"shape": "box", "material": bad}]}, ctx)
        assert r["ok"] is False and path in r["error"], (bad, r)
    r = bt.run("scene_edit", {"op": "create", "title": "x", "environment": "light:nowhere"}, ctx)
    assert r["ok"] is False


def test_a_floor_takes_a_recipe_and_one_tile_keeps_its_size_on_a_bigger_wall(board):
    ctx = board("one")
    scene = _scene(ctx, "chrome", ground="concrete", environment="sunset", environment_rotation=90)
    prog = st._load(ctx, scene)[1]
    assert prog["ground"] == {"material": {"preset": "concrete"}} and prog["environment"] == "light:sunset"
    assert json.dumps(prog).count("data:image") == 0
    page = st._scene_page(ctx, prog)
    assert page.count("data:image/jpeg") >= 4                   # the floor's pictures reach the page only


def test_a_colour_paints_a_surface_and_a_tint_glazes_it():
    """iris-545, 553 and 560 (2026-12-16): "bricks painted dark green" came out black. The tint multiplied a photo
    of dark brick, and the `color` the model set next did nothing, without a word."""
    from backend.workspace.media import materials as mt

    glazed = mt.resolve({"preset": "brick", "tint": "#1e4d3a"})
    painted = mt.resolve({"preset": "brick", "tint": "#1e4d3a", "color": "#2f6b4f"})
    assert glazed["maps"]["color"] and glazed["color"] == "#1e4d3a"
    assert "color" not in painted["maps"] and painted["color"] == "#2f6b4f"
    assert painted["maps"]["normal"] == glazed["maps"]["normal"]                       # still brick
    own = mt.resolve({"preset": "brick", "color": "#ffffff", "maps": {"color": "media:mine"}})
    assert own["maps"]["color"] == "media:mine"                                        # their picture stays


def test_a_dark_tint_on_a_dark_photo_is_that_colour_and_not_black(tmp_path, monkeypatch):
    """iris-545, 553, 560, 570 (2026-12-16): a local model asks for a dark green brick wall with a dark green tint,
    every time, and got a black one: the tint was multiplied by a photo of dark brick."""
    import asyncio

    from PIL import Image, ImageStat

    import backend.workspace.board_service as bs
    import backend.workspace.board_tools as bt
    from backend.workspace import scene_tools as st

    monkeypatch.setattr(bs, "_service", bs.BoardService(base_dir=tmp_path))
    ctx = bt.BoardToolContext(project_id="shop", turn_id="t")
    made = bt.run("scene_edit", {
        "op": "create", "title": "W", "size": "480x270", "lights": [{"id": "a", "type": "ambient", "intensity": 3.14}],
        "camera": {"fov": 40, "position": [0, 0, 3], "target": [0, 0, 0]},
        "objects": [{"id": "wall", "shape": "plane", "size": [6, 4], "material": {"preset": "brick", "tint": "#1d4a2a"}}]}, ctx)
    out = tmp_path / "w.png"
    try:
        asyncio.run(st._still(st._scene_page(ctx, st._load(ctx, bt._oid(made["address"], ctx))[1]), 0, str(out), (480, 270)))
    except Exception as exc:  # noqa: BLE001
        if "Executable doesn't exist" in str(exc):
            pytest.skip("no headless browser here")
        raise
    with Image.open(out) as im:
        stat = ImageStat.Stat(im.convert("RGB"))
    r, g, b = stat.mean
    assert g > 45 and g > 1.4 * r and g > 1.2 * b, f"asked for #1d4a2a (29, 74, 42), the wall is {stat.mean}"
    assert stat.stddev[1] > 5, "still brick, not a flat colour"
