"""IRIS Scene - the 3D scene plate (workspace hub T8.5, REQ-25 AC4; owner: our own 3D generation,
rigging and scene creation, no Blender).

The turntable gate: a scene with a torus knot, a text panel and a two-bone rig that reaches a
moving target by IK, under an orbiting camera, films frame-exact into a clip of the asked
length whose frames change over time and show the object (not only the background); one still
renders; an invalid program is refused with its JSON path. Measured 2026-12-08: the headless
shell rendered a blank WebGL canvas without software GL (SwiftShader) - the gate catches it.
"""
from __future__ import annotations

import subprocess

import pytest

from backend.workspace import board_service as bs
from backend.workspace import board_tools as bt
from backend.workspace.media import scene3d


@pytest.fixture
def svc(tmp_path, monkeypatch):
    s = bs.BoardService(base_dir=tmp_path)
    monkeypatch.setattr(bs, "_service", s)
    return s


def _frame_stats(path: str, t: float):
    """Mean and max of a frame's grey levels (96x54)."""
    from backend.workspace.media import ffmpeg as ff

    raw = subprocess.run([ff.ffmpeg_bin(), "-v", "error", "-ss", f"{t:.2f}", "-i", path, "-frames:v", "1",
                          "-vf", "scale=96:54", "-f", "rawvideo", "-pix_fmt", "gray", "-"],
                         capture_output=True, timeout=60).stdout
    return (sum(raw) / max(1, len(raw)), max(raw or b"\0")), raw


def test_an_invalid_scene_is_refused_with_its_path():
    prog = scene3d.new_program(640, 360, 2)
    prog["objects"] = [{"id": "a", "shape": "blob"}, {"id": "a", "shape": "box", "keys": {"position": [[0, 1]]}},
                       {"id": "t", "shape": "text"}]
    prog["rigs"] = [{"bones": [], "ik": {"target": "there"}}]
    errs = " | ".join(scene3d.validate(prog))
    for part in ("objects[0].shape", "objects[1].id", "objects[1].keys.position", "objects[2].text",
                 "rigs[0].bones", "rigs[0].ik.target"):
        assert part in errs, part


def test_the_turntable_gate(svc):
    ctx = bt.BoardToolContext(project_id="shop", turn_id="t-scene")
    made = bt.run("scene_edit", {"op": "create", "title": "turntable", "size": "480x270", "seconds": 2,
                                 "background": "#0b0e14"}, ctx)
    assert made["ok"], made
    r = bt.run("scene_edit", {"op": "add", "object_id": made["address"], "objects": [
        {"id": "knot", "shape": "torusknot", "size": [0.8, 0.26], "material": {"color": "#6ee7b7", "metalness": 0.4},
         "position": [0, 0.9, 0], "spin": {"axis": "y", "turns": 0.5}},
        {"id": "label", "shape": "text", "text": "IRIS", "height": 0.4, "position": [0, 2.1, 0]}],
        "rigs": [{"id": "arm", "base": [1.6, 0, 0], "bones": [0.7, 0.6],
                  "ik": {"target": [[0, [1.2, 1.0, 0.4]], [2, [2.0, 0.6, -0.3]]]}}]}, ctx)
    assert r["ok"], r
    cam = bt.run("scene_edit", {"op": "camera", "object_id": made["address"],
                                "orbit": {"turns": 1, "radius": 5, "height": 1.6}, "target": [0, 0.9, 0]}, ctx)
    assert cam["ok"], cam
    film = bt.run("scene_render", {"object_id": made["address"]}, ctx)
    if not film.get("ok") and "Executable doesn't exist" in str(film.get("error")):
        pytest.skip("no headless browser here")
    assert film["ok"], film
    from backend.workspace import video_tools as vt
    from backend.workspace.media import ffmpeg as ff

    path = str(vt._media_path(ctx, film["media"]))
    assert abs(ff.probe(path)["duration"] - 2.0) < 0.15
    (mean0, max0), raw0 = _frame_stats(path, 0.1)
    (mean1, max1), raw1 = _frame_stats(path, 1.1)
    assert max0 > 60 and max1 > 60, "only the background was drawn (no WebGL?)"
    assert sum(abs(a - b) for a, b in zip(raw0, raw1)) / len(raw0) > 2, "the turntable did not turn"
    still = bt.run("scene_render", {"object_id": made["address"], "still_at": 0.5}, ctx)
    assert still["ok"] and still["image_path"].endswith(".png")


def test_blender_exchange_formats_round_trip(svc):
    """Owner 2026-12-08: "handle all file types that blender typically uses". Export a scene
    to GLB / OBJ / STL / PLY / USDZ (each with its signature), import the GLB back as a model
    object (fitted), and render it - the model is drawn, not only the background."""
    ctx = bt.BoardToolContext(project_id="shop", turn_id="t-fmt")
    made = bt.run("scene_edit", {"op": "create", "title": "prop", "size": "480x270", "seconds": 1, "objects": [
        {"id": "k", "shape": "torusknot", "size": [0.6, 0.2], "material": {"color": "#ffb86b"}}]}, ctx)
    assert made["ok"], made
    sig = {"glb": b"glTF", "obj": b"o ", "stl": b"", "ply": b"ply", "usdz": b"PK"}
    files = {}
    for fmt, head in sig.items():
        r = bt.run("scene_export", {"object_id": made["address"], "format": fmt}, ctx)
        if not r.get("ok") and "Executable doesn't exist" in str(r.get("error")):
            pytest.skip("no headless browser here")
        assert r["ok"], (fmt, r)
        data = open(r["path"], "rb").read()
        assert data.startswith(head) and len(data) > 200, fmt
        files[fmt] = r["media"]
    assert bt.run("scene_export", {"object_id": made["address"], "format": "blend"}, ctx)["ok"] is False
    again = bt.run("scene_edit", {"op": "create", "title": "imported", "size": "480x270", "seconds": 1,
                                  "objects": [{"id": "m", "shape": "model", "src": files["glb"], "fit": 2,
                                               "position": [0, 0.2, 0]}]}, ctx)
    assert again["ok"], again
    from backend.workspace import video_tools as vt

    still = bt.run("scene_render", {"object_id": again["address"], "still_at": 0.2}, ctx)
    assert still["ok"], still
    from PIL import Image

    im = Image.open(still["image_path"]).convert("L")
    assert max(im.getdata()) > 80, "the imported model was not drawn"
    stl = bt.run("scene_edit", {"op": "add", "object_id": again["address"],
                                "objects": [{"id": "s", "shape": "model", "src": files["stl"], "format": "stl",
                                             "fit": 1, "position": [1.5, 0, 0]}]}, ctx)
    assert stl["ok"], stl
    assert bt.run("scene_render", {"object_id": again["address"], "still_at": 0.1}, ctx)["ok"]
    assert vt is not None


def test_a_studio_blueprint_may_have_16_parts_and_a_feature_in_several_parts():
    from backend.tests.contract.test_blueprint_contract import _bp
    from backend.workspace import blueprint as bpm

    bp = _bp()
    bp["features"][0]["part"] = ["tour", "cut"]
    fix, _a, _o = bpm.validate(bp)
    assert fix == [], fix
    assert bpm.PARTS_MAX >= 16


def test_a_character_has_bones_clips_that_move_and_exports_its_rig(svc):
    """Owner 2026-12-08: 3D character creation and rigging. A character is a real bone skeleton
    (THREE.Bone) with parts on the bones and AnimationClips (idle, walk, run, wave, point,
    talk, cheer, sit): the clip moves the figure over time, and the GLB carries the named bones
    and the animation - Blender opens it rigged."""
    import json as _json
    import struct

    from PIL import Image, ImageChops

    ctx = bt.BoardToolContext(project_id="shop", turn_id="t-char")
    made = bt.run("scene_edit", {"op": "create", "title": "cast", "size": "480x270", "seconds": 2, "objects": [
        {"id": "ada", "shape": "character", "clip": "wave", "hair": "long", "build": "slim",
         "colors": {"shirt": "#ffb86b"}}]}, ctx)
    assert made["ok"], made
    assert bt.run("scene_edit", {"op": "camera", "object_id": made["address"], "position": [0, 1.4, 4],
                                 "target": [0, 1.1, 0]}, ctx)["ok"]
    a = bt.run("scene_render", {"object_id": made["address"], "still_at": 0.0}, ctx)
    if not a.get("ok") and "Executable doesn't exist" in str(a.get("error")):
        pytest.skip("no headless browser here")
    b = bt.run("scene_render", {"object_id": made["address"], "still_at": 0.3}, ctx)
    assert a["ok"] and b["ok"]
    diff = ImageChops.difference(Image.open(a["image_path"]).convert("L"), Image.open(b["image_path"]).convert("L"))
    assert max(diff.getdata()) > 40, "the wave clip did not move the arm"
    bad = bt.run("scene_edit", {"op": "add", "object_id": made["address"],
                                "objects": [{"id": "x", "shape": "character", "clip": "moonwalk"}]}, ctx)
    assert bad["ok"] is False and "clip" in bad["error"]
    glb = bt.run("scene_export", {"object_id": made["address"], "format": "glb"}, ctx)
    assert glb["ok"], glb
    data = open(glb["path"], "rb").read()
    n = struct.unpack("<I", data[12:16])[0]
    doc = _json.loads(data[20:20 + n])
    names = {nd.get("name") for nd in doc.get("nodes", [])}
    assert {"ada_hips", "ada_upperArmR", "ada_lowerArmR"} <= names
    assert doc.get("animations") and doc["animations"][0]["name"] == "ada_wave"
