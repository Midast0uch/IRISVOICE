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
    prog["objects"] = [{"id": "a", "shape": "cloud"}, {"id": "a", "shape": "box", "keys": {"position": [[0, 1]]}},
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


def _scene_with(ctx, title, objects, seconds=2):
    made = bt.run("scene_edit", {"op": "create", "title": title, "size": "480x270", "seconds": seconds,
                                 "objects": objects}, ctx)
    assert made["ok"], made
    assert bt.run("scene_edit", {"op": "camera", "object_id": made["address"], "position": [0, 1.4, 5],
                                 "target": [0, .9, 0]}, ctx)["ok"]
    return made["address"]


def _moves(ctx, addr, t0, t1):
    from PIL import Image, ImageChops

    a = bt.run("scene_render", {"object_id": addr, "still_at": t0}, ctx)
    if not a.get("ok") and "Executable doesn't exist" in str(a.get("error")):
        pytest.skip("no headless browser here")
    b = bt.run("scene_render", {"object_id": addr, "still_at": t1}, ctx)
    assert a["ok"] and b["ok"], (a, b)
    diff = ImageChops.difference(Image.open(a["image_path"]).convert("L"), Image.open(b["image_path"]).convert("L"))
    return max(diff.getdata())


def test_any_creature_rig_is_one_skinned_surface_with_clothes_face_and_texture(svc):
    """Owner 2026-12-08: characters won't always be humanoid; rig them, one skin over the
    skeleton, faces, clothing as parts, textures of all kinds (skin, clothes ...)."""
    import json as _json
    import struct

    ctx = bt.BoardToolContext(project_id="shop", turn_id="t-creature")
    for rig, clip in (("quadruped", "walk"), ("bird", "fly"), ("serpent", "slither"), ("tentacle", "swim")):
        addr = _scene_with(ctx, rig, [{"id": "c", "shape": "creature", "rig": rig, "clip": clip,
                                       "skin": {"color": "#b07a45", "texture": "fur"}}])
        assert _moves(ctx, addr, 0.0, 0.25) > 30, f"the {rig} {clip} did not move"
    addr = _scene_with(ctx, "person", [{"id": "ada", "shape": "creature", "rig": "humanoid", "expression": "smile",
        "skin": {"color": "#d9a07c", "texture": "skin"},
        "clothes": [{"type": "shirt", "color": "#7aa2ff", "texture": "plaid"}, {"type": "pants", "texture": "denim"},
                    {"type": "hat"}],
        "clips": [{"clip": "walk", "mask": "lower"}, {"clip": "wave", "mask": "upper"}]}])
    assert _moves(ctx, addr, 0.0, 0.3) > 30
    glb = bt.run("scene_export", {"object_id": addr, "format": "glb"}, ctx)
    assert glb["ok"], glb
    data = open(glb["path"], "rb").read()
    n = struct.unpack("<I", data[12:16])[0]
    doc = _json.loads(data[20:20 + n])
    assert len(doc.get("skins", [])) >= 3, "body + shirt + pants are skinned meshes on one skeleton"
    assert {"ada_walk_masked", "ada_wave_masked"} <= {a["name"] for a in doc.get("animations", [])}
    assert any("images" in doc and img for img in doc.get("images", [])), "the textures travel with the glb"
    bad = bt.run("scene_edit", {"op": "add", "object_id": addr, "objects": [
        {"id": "z", "shape": "creature", "rig": "dragon"}, ]}, ctx)
    assert bad["ok"] is False and "rig" in bad["error"]
    bad2 = bt.run("scene_edit", {"op": "add", "object_id": addr, "objects": [
        {"id": "z", "shape": "creature", "rig": "bird", "clip": "walk", "clothes": [{"type": "tuxedo"}]}]}, ctx)
    assert bad2["ok"] is False and "clothes[0].type" in bad2["error"]
    tex = bt.run("scene_edit", {"op": "add", "object_id": addr, "objects": [
        {"id": "crate", "shape": "box", "material": {"texture": "wood", "color": "#a16207"}}]}, ctx)
    assert tex["ok"], tex


def test_a_clip_from_another_rig_is_retargeted_onto_ours(svc):
    """Mixamo retargeting: an animation made on another skeleton plays on ours (bone names
    mapped - Mixamo's or a suffix match), through three's SkeletonUtils.retargetClip."""
    ctx = bt.BoardToolContext(project_id="shop", turn_id="t-retarget")
    src = _scene_with(ctx, "source", [{"id": "src", "shape": "creature", "rig": "humanoid", "clip": "run"}])
    glb = bt.run("scene_export", {"object_id": src, "format": "glb"}, ctx)
    if not glb.get("ok") and "Executable doesn't exist" in str(glb.get("error")):
        pytest.skip("no headless browser here")
    assert glb["ok"], glb
    dst = _scene_with(ctx, "target", [{"id": "bob", "shape": "creature", "rig": "humanoid", "build": "strong",
                                       "height": 2.0, "retarget": {"src": glb["media"], "clip": 0}}])
    assert _moves(ctx, dst, 0.0, 0.2) > 30, "the retargeted run did not move our rig"


def _mixamo_like_glb(path) -> None:
    """A skeleton built the way Mixamo exports one, NOT the way ours is: a T-pose, centimetres
    under a 0.01 root, `mixamorig:` names, a shoulder bone we do not have, and bone axes that
    point ALONG each bone (arms: local Y -> +-X; legs: local Y -> -Y). Clip "ArmsDown" lowers both
    arms from the T-pose to the sides over 1 s."""
    import json as _json
    import math
    import struct

    def rz(deg):
        h = math.radians(deg) / 2
        return [0.0, 0.0, math.sin(h), math.cos(h)]

    nodes, kids = [], {}

    def node(name, parent, t, r=None):
        nodes.append({"name": "mixamorig:" + name if name != "Armature" else name, "translation": t,
                      **({"rotation": r} if r else {})})
        i = len(nodes) - 1
        if parent is not None:
            kids.setdefault(parent, []).append(i)
        return i

    arm = node("Armature", None, [0, 0, 0])
    nodes[arm]["scale"] = [0.01, 0.01, 0.01]
    hips = node("Hips", arm, [0, 100, 0])
    s0 = node("Spine", hips, [0, 10, 0]); s1 = node("Spine1", s0, [0, 12, 0]); s2 = node("Spine2", s1, [0, 12, 0])
    neck = node("Neck", s2, [0, 15, 0]); head = node("Head", neck, [0, 10, 0]); node("HeadTop_End", head, [0, 18, 0])
    arms = {}
    for side, x, deg in (("Left", 1, -90), ("Right", -1, 90)):
        sh = node(side + "Shoulder", s2, [6 * x, 10, 0], rz(deg))
        a = arms[side] = node(side + "Arm", sh, [0, 12, 0])
        fa = node(side + "ForeArm", a, [0, 27, 0]); node(side + "Hand", fa, [0, 25, 0])
        up = node(side + "UpLeg", hips, [9 * x, -6, 0], rz(180))
        lg = node(side + "Leg", up, [0, 42, 0]); node(side + "Foot", lg, [0, 40, 0])
    for p, ch in kids.items():
        nodes[p]["children"] = ch
    times = struct.pack("<2f", 0.0, 1.0)
    outs = {"Left": struct.pack("<8f", 0, 0, 0, 1, *rz(-80)), "Right": struct.pack("<8f", 0, 0, 0, 1, *rz(80))}
    blob = times + outs["Left"] + outs["Right"]
    doc = {"asset": {"version": "2.0"}, "scene": 0, "scenes": [{"nodes": [arm]}], "nodes": nodes,
           "buffers": [{"byteLength": len(blob)}],
           "bufferViews": [{"buffer": 0, "byteOffset": 0, "byteLength": 8},
                           {"buffer": 0, "byteOffset": 8, "byteLength": 32},
                           {"buffer": 0, "byteOffset": 40, "byteLength": 32}],
           "accessors": [{"bufferView": 0, "componentType": 5126, "count": 2, "type": "SCALAR", "min": [0], "max": [1]},
                         {"bufferView": 1, "componentType": 5126, "count": 2, "type": "VEC4"},
                         {"bufferView": 2, "componentType": 5126, "count": 2, "type": "VEC4"}],
           "animations": [{"name": "ArmsDown", "samplers": [{"input": 0, "output": 1}, {"input": 0, "output": 2}],
                           "channels": [{"sampler": 0, "target": {"node": arms["Left"], "path": "rotation"}},
                                        {"sampler": 1, "target": {"node": arms["Right"], "path": "rotation"}}]}]}
    js = _json.dumps(doc).encode()
    js += b" " * (-len(js) % 4)
    blob += b"\0" * (-len(blob) % 4)
    body = struct.pack("<II", len(js), 0x4E4F534A) + js + struct.pack("<II", len(blob), 0x004E4942) + blob
    path.write_bytes(struct.pack("<III", 0x46546C67, 2, 12 + len(body)) + body)


def _bones_at(ctx, addr, times):
    """World positions of every creature bone at each time, read in the scene page itself."""
    import asyncio

    from playwright.async_api import async_playwright

    from backend.workspace import scene_tools
    from backend.workspace.media import chromium

    _obj, prog = scene_tools._load(ctx, bt._oid(addr, ctx))
    page_html = scene3d.html(prog, scene_tools._models(ctx, prog))

    async def go():
        async with async_playwright() as pw:
            br = await pw.chromium.launch(headless=True, args=list(scene3d.GL_ARGS), **chromium.launch_kwargs(pw))
            try:
                pg = await br.new_page(viewport={"width": 320, "height": 180})
                await pg.route("**/*", scene3d.route)
                await pg.set_content(page_html)
                await pg.wait_for_function("window.__sceneReady === true", timeout=120000)
                assert not await pg.evaluate("window.__sceneError || null")
                return [await pg.evaluate("(t) => window.__bones(t)", t) for t in times]
            finally:
                await br.close()

    try:
        return asyncio.run(go())
    except Exception as exc:  # noqa: BLE001
        if "Executable doesn't exist" in str(exc):
            pytest.skip("no headless browser here")
        raise


def test_a_mixamo_skeleton_drives_our_rig_by_bone_direction(svc, tmp_path):
    """Owner 2026-12-08 (open item): retarget a real Mixamo-style skeleton. Before: three's
    SkeletonUtils.retargetClip copied WORLD rotations, which is right only between rigs with the
    same rest pose and bone axes (it passed on our own export and nothing else). A Mixamo rig rests
    in a T-pose with Y along each bone, so our arms (resting down) must POINT where the source arms
    point: out to the sides at t=0, down at t=1; the legs (180 deg rest axes) stay down."""
    from backend.workspace import video_tools as vt

    ctx = bt.BoardToolContext(project_id="shop", turn_id="t-mixamo")
    glb = tmp_path / "mixamo_like.glb"
    _mixamo_like_glb(glb)
    media = vt._store(ctx, glb, "model/gltf-binary", None, "test", {})["media"]
    addr = _scene_with(ctx, "mixamo", [{"id": "bob", "shape": "creature", "rig": "humanoid",
                                        "retarget": {"src": media, "clip": "ArmsDown"}}])

    def unit(b, a, c):
        v = [b[c][i] - b[a][i] for i in range(3)]
        n = sum(x * x for x in v) ** 0.5
        return [x / n for x in v]

    # 0.95 s: the clip is 1 s and clips loop, so t = 1.0 IS t = 0 again on our mixer
    t0, t1 = (f["bob"] for f in _bones_at(ctx, addr, [0.0, 0.95]))
    assert unit(t0, "upperArmL", "lowerArmL")[0] > 0.9, ("left arm not out to the side in the T-pose", t0)
    assert unit(t0, "upperArmR", "lowerArmR")[0] < -0.9, "right arm not out to the side in the T-pose"
    assert unit(t1, "upperArmL", "lowerArmL")[1] < -0.9, "left arm not lowered with the source"
    assert unit(t1, "upperArmR", "lowerArmR")[1] < -0.9, "right arm not lowered with the source"
    for t in (t0, t1):
        assert unit(t, "thighL", "shinL")[1] < -0.95 and unit(t, "thighR", "shinR")[1] < -0.95, "legs left their rest"
    assert abs(t0["hips"][1] - t1["hips"][1]) < 1e-3, "no root motion in the source, none on ours"


def test_a_creature_is_one_smooth_skin_per_limb_with_a_readable_face(svc):
    """Owner 2026-12-08 (open items): joints showed as segment seams, and the face was too small to
    read in a full-body shot. Now each bone chain (torso+neck+head, each limb) is ONE indexed surface
    from a smooth distance field (shared vertices across the elbow - no seam), the parts builder
    stays on `surface: parts`, and face_scale is validated."""
    ctx = bt.BoardToolContext(project_id="shop", turn_id="t-sculpt")
    addr = _scene_with(ctx, "sculpt", [{"id": "ada", "shape": "creature", "rig": "humanoid", "clip": "walk",
                                        "expression": "smile", "face_scale": 1.6}])
    assert _moves(ctx, addr, 0.0, 0.3) > 30
    glb = bt.run("scene_export", {"object_id": addr, "format": "glb"}, ctx)
    assert glb["ok"], glb
    import json as _json
    import struct

    data = open(glb["path"], "rb").read()
    n = struct.unpack("<I", data[12:16])[0]
    doc = _json.loads(data[20:20 + n])
    skinned = [m for m in doc["meshes"] if any("JOINTS_0" in p["attributes"] for p in m["primitives"])]
    body = skinned[0]["primitives"][0]
    assert "indices" in body, "the sculpted skin is indexed (shared vertices = no seams)"
    verts, tris = doc["accessors"][body["attributes"]["POSITION"]]["count"], doc["accessors"][body["indices"]]["count"] // 3
    assert tris > 1.6 * verts, f"a closed shared-vertex surface has ~2 triangles per vertex ({tris} / {verts})"
    bad = bt.run("scene_edit", {"op": "add", "object_id": addr, "objects": [
        {"id": "z", "shape": "creature", "rig": "humanoid", "surface": "clay"}]}, ctx)
    assert bad["ok"] is False and "surface" in bad["error"]
    bad = bt.run("scene_edit", {"op": "add", "object_id": addr, "objects": [
        {"id": "z", "shape": "creature", "rig": "humanoid", "face_scale": 5}]}, ctx)
    assert bad["ok"] is False and "face_scale" in bad["error"]
    parts = bt.run("scene_edit", {"op": "add", "object_id": addr, "objects": [
        {"id": "p", "shape": "creature", "rig": "bird", "surface": "parts", "position": [1, 0, 0]}]}, ctx)
    assert parts["ok"], parts

@pytest.mark.parametrize("kind,size", [("point", 1), ("spot", 1), ("point", 12), ("directional", 1)])
def test_a_lit_wall_does_not_shade_itself_and_still_takes_shadows(tmp_path, kind, size):
    """Live iris-544 (DeepSeek scene): the lamp drew rings on the brick wall, and the same rings are on
    the signs of iris-503, 508, 534 and 543. With nothing in front of it, a wall looks the same with
    the light's shadow on and off; a box in front of it still darkens it. At desk and at hall size."""
    import asyncio

    from PIL import Image, ImageChops

    from backend.workspace import scene_tools as st

    def shot(name, shadow, *objects):
        light = {"id": "lamp", "type": kind, "color": "#ffffff", "intensity": 2 * size * size, "shadow": shadow,
                 "position": [0, (3 if kind == "directional" else 1.5) * size, 1.5 * size], "target": [0, size, 0], "angle": 60}
        prog = {"scene": 1, "w": 480, "h": 270, "fps": 30, "seconds": 1.0, "background": "#000000", "rigs": [],
                "camera": {"fov": 40, "position": [0, size, 4 * size], "target": [0, size, 0]}, "lights": [light],
                "objects": [{"id": "wall", "shape": "plane", "size": [6 * size, 4 * size], "position": [0, size, 0],
                             "material": {"color": "#808080", "roughness": 1}}, *objects]}
        out = tmp_path / f"{name}.png"
        page = st._scene_page(bt.BoardToolContext("t", "t", project_root=str(tmp_path)), prog)
        asyncio.run(st._still(page, 0, str(out), (480, 270)))
        return Image.open(out).convert("L")

    try:
        lit = shot("lit", False)
    except Exception as exc:  # noqa: BLE001
        if "Executable doesn't exist" in str(exc):
            pytest.skip("no headless browser here")
        raise
    differ = lambda a, b: sum(ImageChops.difference(a, b).histogram()[12:]) / (480 * 270)
    assert lit.getextrema()[1] > 60
    assert differ(lit, shot("self", True)) < .002
    box = {"id": "box", "shape": "box", "size": [.3 * size] * 3, "position": [0, size, .4 * size],
           "material": {"color": "#808080"}}
    assert differ(shot("box-lit", False, box), shot("box-shadow", True, box)) > .01


def test_a_scene_is_made_and_changed_in_single_calls(svc):
    """iris-548 (2026-12-16): create dropped lights and camera without a word, and each changed object cost
    one model call. A batch is all or none."""
    ctx = bt.BoardToolContext(project_id="shop", turn_id="t-batch")
    box = {"shape": "box", "size": [1, 1, 1]}
    made = bt.run("scene_edit", {"op": "create", "title": "Room", "objects": [{"id": "a", **box}, {"id": "b", **box}],
                                 "lights": [{"id": "sun", "type": "directional", "position": [1, 2, 3]}],
                                 "camera": {"fov": 30, "position": [0, 1, 5]}}, ctx)
    from backend.workspace import scene_tools

    read = lambda: scene_tools._load(ctx, bt._oid(made["address"], ctx))[1]
    prog = read()
    assert [li["id"] for li in prog["lights"]] == ["sun"] and prog["camera"]["fov"] == 30
    out = bt.run("scene_edit", {"op": "update", "object_id": made["address"], "camera": {"fov": 45}, "objects": [
        {"id": "a", "position": [0, 2, 0]}, {"id": "b", "material": {"color": "#ff0000"}}, {"id": "sun", "intensity": 3}]}, ctx)
    assert out["ok"] and out["version"] == made["version"] + 1
    prog = read()
    a, b = prog["objects"]
    assert a["position"] == [0, 2, 0] and b["material"]["color"] == "#ff0000" and b["size"] == [1, 1, 1]
    assert prog["lights"][0]["intensity"] == 3 and prog["camera"]["fov"] == 45 and prog["camera"]["position"] == [0, 1, 5]
    bad = bt.run("scene_edit", {"op": "update", "object_id": made["address"],
                                "objects": [{"id": "a", "position": [9, 9, 9]}, {"id": "nope", "position": [0, 0, 0]}]}, ctx)
    assert not bad["ok"] and "nope" in bad["error"] and read() == prog


def test_a_glass_shows_its_water_and_what_is_behind_it(svc, tmp_path):
    """iris-555 and 560 (2026-12-16): water in a glass came out as milk or not at all - a see-through body cannot
    show another one inside it. A vessel is one object: the red wall is seen through both, the drink differs."""
    import asyncio

    from PIL import Image

    from backend.workspace import scene_tools

    ctx = bt.BoardToolContext(project_id="shop", turn_id="t-glass")

    def colour(name, **vessel):
        made = bt.run("scene_edit", {
            "op": "create", "title": name, "size": "480x270", "background": "#000000",
            "objects": [{"id": "wall", "shape": "plane", "size": [4, 3], "position": [0, 0, -1],
                         "material": {"color": "#c02020"}}, {"id": "cup", "shape": "vessel", "size": [.4, .35, 1], **vessel}],
            "lights": [{"id": "a", "type": "ambient", "intensity": 2}],
            "camera": {"fov": 30, "position": [0, 0, 4], "target": [0, 0, 0]}}, ctx)
        assert made["ok"], made
        out = tmp_path / f"{name}.png"
        page = scene_tools._scene_page(ctx, scene_tools._load(ctx, bt._oid(made["address"], ctx))[1])
        asyncio.run(scene_tools._still(page, 0, str(out), (480, 270)))
        with Image.open(out) as im:
            return im.convert("RGB").getpixel((240, 155))

    try:
        water = colour("water", fill=.8)
    except Exception as exc:  # noqa: BLE001
        if "Executable doesn't exist" in str(exc):
            pytest.skip("no headless browser here")
        raise
    coffee = colour("coffee", fill=.8, liquid={"color": "#1c0f08"})
    mug = colour("mug", fill=.8, material={"preset": "ceramic"})
    assert water[0] > 90 and water[0] > 2 * water[1], f"the wall is not seen through the water: {water}"
    assert coffee[0] < water[0] - 40, (coffee, water)
    assert min(mug) > 120, f"a mug is not see-through: {mug}"
    bad = bt.run("scene_edit", {"op": "create", "title": "x", "objects": [{"shape": "vessel", "fill": 3}]}, ctx)
    assert not bad["ok"] and "fill" in bad["error"]


def test_a_still_says_when_things_are_far_and_the_wall_ends(svc, tmp_path):
    """iris-560, 564, 570 (2026-12-16): a local model without eyes placed a small table far away and the wall ended
    in the picture. The render says so with the camera position that cures it - and following it cures it."""
    import asyncio

    from backend.workspace import scene_tools as st

    ctx = bt.BoardToolContext(project_id="shop", turn_id="t-frame")
    made = bt.run("scene_edit", {
        "op": "create", "title": "Far", "size": "480x270", "ground": {"color": "#333333"},
        "objects": [{"id": "wall", "shape": "plane", "size": [5, 5], "position": [0, 1, -1]},
                    {"id": "box", "shape": "box", "size": [1, 1, 1], "position": [0, .5, 0]}],
        "camera": {"fov": 40, "position": [0, 1, 9], "target": [0, .5, 0]}}, ctx)

    def look():
        prog = st._load(ctx, bt._oid(made["address"], ctx))[1]
        return asyncio.run(st._still(st._scene_page(ctx, prog), 0, str(tmp_path / "f.png"), (480, 270)))["framing"]

    try:
        far = look()
    except Exception as exc:  # noqa: BLE001
        if "Executable doesn't exist" in str(exc):
            pytest.skip("no headless browser here")
        raise
    told = " ".join(st._framing_advice(far))
    assert "look small and far" in told and "wall ends inside the picture" in told, (far, told)
    assert bt.run("scene_edit", {"op": "camera", "object_id": made["address"], "position": far["closer"]}, ctx)["ok"]
    near = look()
    assert near["things"] > .55 and near["things"] < 1 and st._framing_advice(near) == [], near
