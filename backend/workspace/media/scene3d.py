"""IRIS Scene - our own 3D engine (workspace hub T8.5, REQ-25 AC4; owner: "our own version of 3D
image generation, rigging and scene creation" - no Blender).

Plain picture: a small film set in a box. The scene program is the set list - props (shapes,
text and image panels), their materials, the lights, the camera and how everything moves -
written as JSON. Rendering opens the set in the headless browser with three.js (r160, the
repo's own copy, software GL through SwiftShader) and films it frame by frame: frame i is
exactly time i / fps, so a render is reproducible and lines up with the music.

Program (one schema; the agent writes it through scene_edit):
  {scene: 1, w, h, fps, seconds, background: "#hex" | "transparent", fog?: {color, near, far},
   ground?: {color, shadow: bool},
   camera: {fov, position: [x,y,z], target: [x,y,z], orbit?: {turns, radius, height, start_deg},
            keys?: {position: [[t, [x,y,z]], ...], target: [...], fov: [[t, v], ...]}},
   lights: [{id, type: ambient|hemisphere|directional|point|spot, color, intensity, position,
             target, ground_color, shadow}],
   objects: [{id, shape, size, material: {color, metalness, roughness, emissive,
              emissive_intensity, opacity, wireframe, flat}, position, rotation (degrees), scale,
              parent, text, font_px, image (data URL), spin: {axis, turns}, float: {amp, period},
              keys: {position|rotation|scale: [[t, [x,y,z]], ...], opacity: [[t, v], ...]},
              ease: inout|linear}],
   rigs: [{id, base: [x,y,z], bones: [lengths], thickness, color, angles?: [[t, [deg...]], ...],
           ik?: {target: [x,y,z] | keys [[t, [x,y,z]], ...], iterations}}]}

Rigging: a rig is a chain of bones; `angles` poses it by keys (forward kinematics) and `ik`
solves the chain to reach a moving target every frame (cyclic coordinate descent).
"""
from __future__ import annotations

import json
import math
import re
from pathlib import Path
from typing import Any, Dict, List

from backend.workspace.media import materials

TEXTURE_FIELDS = ("image", "height_map", "normal_map", "roughness_map")
SHAPES = ("box", "sphere", "cylinder", "cone", "torus", "torusknot", "plane", "capsule", "ring",
          "icosahedron", "dodecahedron", "octahedron", "text", "image", "model", "character", "creature", "vessel",
          "lathe", "extrude", "tube", "blob")
COPIES_MAX, POINTS_MAX, BALLS_MAX = 2000, 400, 80
SIDES = ("front", "back", "left", "right", "top", "bottom")
CHAR_CLIPS = ("idle", "walk", "run", "wave", "point", "talk", "cheer", "sit")
RIGS = ("humanoid", "quadruped", "bird", "serpent", "tentacle", "custom")
RIG_CLIPS = {"humanoid": CHAR_CLIPS, "quadruped": ("idle", "walk", "run", "sit", "wag"),
             "bird": ("idle", "fly", "walk", "peck"), "serpent": ("slither", "idle", "strike"),
             "tentacle": ("idle", "swim"), "custom": ()}
TEXTURES = ("plain", "skin", "fabric", "denim", "knit", "plaid", "stripes", "dots", "leather", "fur", "scales",
            "wood", "marble", "metal", "camo", "checker")
CLOTHES = ("shirt", "longsleeve", "jacket", "pants", "shorts", "skirt", "dress", "shoes", "gloves", "hat",
           "glasses", "cape", "collar", "saddle", "coat")
EXPRESSIONS = ("neutral", "smile", "sad", "surprised", "angry", "talk", "sleepy", "wink")
CHAR_BUILDS = ("slim", "regular", "strong")
CHAR_HAIR = ("none", "short", "long", "bun")
LIGHTS = ("ambient", "hemisphere", "directional", "point", "spot", "area")
OBJECTS_MAX = 200
SECONDS_MAX = 30.0
THREE_JS = Path(__file__).resolve().parents[3] / "node_modules" / "three" / "build" / "three.min.js"
# Software fallback when the renderer probe in chromium.launch_renderer fails.
GL_ARGS = ["--use-angle=swiftshader", "--enable-unsafe-swiftshader", "--ignore-gpu-blocklist"]


def new_program(w: int = 1920, h: int = 1080, seconds: float = 4.0, background: str = "#0b0e14") -> Dict[str, Any]:
    return {"scene": 1, "w": int(w), "h": int(h), "fps": 30, "seconds": float(seconds), "background": background,
            "camera": {"fov": 40, "position": [0, 1.6, 6], "target": [0, 0.4, 0]},
            "lights": [{"id": "key", "type": "directional", "color": "#ffffff", "intensity": 2.2,
                        "position": [4, 6, 3], "shadow": True},
                       {"id": "fill", "type": "hemisphere", "color": "#dfe8ff", "ground_color": "#1a1f2e",
                        "intensity": 0.9}],
            "objects": [], "rigs": []}


def _vec(v: Any, n: int = 3) -> bool:
    return isinstance(v, (list, tuple)) and len(v) == n and all(isinstance(x, (int, float)) for x in v)


def _keys_ok(keys: Any, n: int) -> bool:
    if not isinstance(keys, list) or not keys:
        return False
    for k in keys:
        if not (isinstance(k, (list, tuple)) and len(k) == 2 and isinstance(k[0], (int, float))):
            return False
        if n == 1 and not isinstance(k[1], (int, float)):
            return False
        if n > 1 and not _vec(k[1], n):
            return False
    return True


def validate(prog: Dict[str, Any]) -> List[str]:
    """Readable errors with the JSON path, or []."""
    errs: List[str] = []
    if prog.get("scene") != 1:
        errs.append("scene: 1")
    env = prog.get("environment", "none")
    if not isinstance(prog.get("contact_shading", False), bool):
        errs.append("contact_shading: true or false")
    if (env not in ("none", "studio") and not re.fullmatch(r"media:[a-f0-9]{64}", str(env))
            and not (str(env).startswith("light:") and str(env)[6:] in materials.lights())):
        named = "".join(f", light:{n}" for n in materials.lights())
        errs.append(f"environment: none, studio{named} or a board HDR panorama")
    for key, lo, hi in (("environment_intensity", 0, 10), ("environment_rotation", -360, 360), ("exposure", 0.05, 10)):
        v = prog.get(key)
        if v is not None and (isinstance(v, bool) or not isinstance(v, (int, float)) or not lo <= v <= hi):
            errs.append(f"{key}: {lo}..{hi}")
    if prog.get("tone") not in (None, "none", "filmic"):
        errs.append("tone: filmic (bright light rolls off like film) or none")
    ground = prog.get("ground")
    if isinstance(ground, dict) and isinstance(ground.get("material"), dict):
        errs += materials.check(ground["material"], "ground.material")
    if not (0.1 <= float(prog.get("seconds") or 0) <= SECONDS_MAX):
        errs.append(f"seconds: 0.1..{SECONDS_MAX:.0f}")
    cam = prog.get("camera") or {}
    for k in ("position", "target"):
        if k in cam and not _vec(cam[k]):
            errs.append(f"camera.{k}: [x, y, z]")
    camera_keys = cam.get("keys")
    if camera_keys is not None and not isinstance(camera_keys, dict):
        errs.append("camera.keys: use {position:[[time,[x,y,z]],...], target:[[time,[x,y,z]],...], fov:[[time,degrees],...]}")
    else:
        for k, v in (camera_keys or {}).items():
            if k not in ("position", "target", "fov") or not _keys_ok(v, 1 if k == "fov" else 3):
                errs.append(f"camera.keys.{k}: position, target and fov take [[time, value], ...]")
    ids = set()
    for i, li in enumerate(prog.get("lights") or []):
        if li.get("type") == "area" and (
                not _vec(li.get("size", [2, 2]), 2) or not all(0 < v <= 1000 for v in li.get("size", [2, 2]))
                or not _vec(li.get("position")) or not _vec(li.get("target", [0, 0, 0]))):
            errs.append(f"lights[{i}]: area needs position, size [width, height] and target [x,y,z]")
        if li.get("type") not in LIGHTS:
            errs.append(f"lights[{i}].type: one of {list(LIGHTS)}")
    objs = prog.get("objects") or []
    if len(objs) > OBJECTS_MAX:
        errs.append(f"objects: at most {OBJECTS_MAX}")
    relief_vertices = 0
    for i, o in enumerate(objs):
        path = f"objects[{i}]"
        if not o.get("id"):
            errs.append(f"{path}.id: required")
        elif o["id"] in ids:
            errs.append(f"{path}.id: {o['id']!r} is used twice")
        ids.add(o.get("id"))
        if o.get("shape") == "vessel":
            for key, lo, hi in (("fill", 0, 1), ("wall", 0.0001, 10)):
                v = o.get(key)
                if v is not None and (isinstance(v, bool) or not isinstance(v, (int, float)) or not lo <= v <= hi):
                    errs.append(f"{path}.{key}: a number {lo}..{hi}")
            if o.get("liquid") is not None and not (isinstance(o["liquid"], dict) and re.fullmatch(
                    r"#[0-9a-fA-F]{6}", str(o["liquid"].get("color") or "#000000"))):
                errs.append(f"{path}.liquid: {{color: '#rrggbb', clear: true|false}}")
        if o.get("shape") not in SHAPES:
            errs.append(f"{path}.shape: one of {list(SHAPES)}")
        errs += _modelled(o, path)
        for field in ("normal_map", "roughness_map"):
            if o.get(field) and (o.get("shape") in ("model", "character", "creature", "text", "image", "vessel") or
                                 not str(o[field]).startswith(("media:", "data:image/"))):
                errs.append(f"{path}.{field}: use a map on a mesh primitive")
        strength = o.get("normal_strength", 1)
        if type(strength) not in (int, float) or not 0 <= strength <= 10:
            errs.append(f"{path}.normal_strength: number 0..10")
        repeat = o.get("detail_repeat", 0)
        if (type(repeat) not in (int, float) or not 0 <= repeat <= 64 or
                (repeat and o.get("shape") in ("model", "character", "creature", "text", "image", "vessel"))):
            errs.append(f"{path}.detail_repeat: 0..64 on a lit mesh primitive")
        if o.get("height_map"):
            if o.get("shape") != "plane" or not str(o["height_map"]).startswith(("media:", "data:image/", "obj:")):
                errs.append(f"{path}.height_map: use a grayscale image on a plane")
            n = o.get("segments", 128)
            depth = o.get("relief", .2)
            if type(n) is not int or not 2 <= n <= 512:
                errs.append(f"{path}.segments: integer 2..512")
            else:
                relief_vertices += (n + 1) ** 2
            if type(depth) not in (int, float) or not -100 <= depth <= 100:
                errs.append(f"{path}.relief: displacement in scene units, -100..100")
        for k in ("position", "rotation", "scale"):
            if k in o and not _vec(o[k]):
                errs.append(f"{path}.{k}: [x, y, z]")
        for k, v in (o.get("keys") or {}).items():
            if k not in ("position", "rotation", "scale", "opacity"):
                errs.append(f"{path}.keys.{k}: one of position, rotation, scale, opacity")
            elif not _keys_ok(v, 1 if k == "opacity" else 3):
                errs.append(f"{path}.keys.{k}: [[t, value], ...]")
        if o.get("shape") == "text" and not str(o.get("text") or "").strip():
            errs.append(f"{path}.text: the words on the panel")
        material = o.get("material") or {}
        if not isinstance(material, dict):
            errs.append(f"{path}.material: expected an object")
            continue
        errs += materials.check(material, f"{path}.material")
        if ((material.get("preset") or material.get("maps"))
                and o.get("shape") in ("image", "text", "character", "creature")):
            errs.append(f"{path}.material: a preset goes on a primitive, a model or the ground")
        if material.get("clearcoat") and o.get("shape") in ("model", "image", "text", "character", "creature"):
            errs.append(f"{path}.material.clearcoat: use a mesh primitive")
        tex = material.get("texture")
        if tex and tex not in TEXTURES:
            errs.append(f"{path}.material.texture: one of {list(TEXTURES)}")
        if o.get("shape") == "creature":
            rig = o.get("rig") or "humanoid"
            if rig not in RIGS:
                errs.append(f"{path}.rig: one of {list(RIGS)}")
            known = set(RIG_CLIPS.get(rig, ())) | set((o.get("clips_def") or {}).keys()) | {"retarget"}
            for c in [o.get("clip")] + [L.get("clip") for L in (o.get("clips") or []) if isinstance(L, dict)]:
                if c and c not in known:
                    errs.append(f"{path}.clip {c!r}: one of {sorted(known)}")
            if rig == "custom" and not o.get("bones"):
                errs.append(f"{path}.bones: a custom rig lists its bones [{{name, parent, pos, dir, len, r, shape}}]")
            for k, c in enumerate(o.get("clothes") or []):
                if (c or {}).get("type") not in CLOTHES:
                    errs.append(f"{path}.clothes[{k}].type: one of {list(CLOTHES)}")
                if (c or {}).get("texture") and c["texture"] not in TEXTURES:
                    errs.append(f"{path}.clothes[{k}].texture: one of {list(TEXTURES)}")
            if (o.get("skin") or {}).get("texture") and o["skin"]["texture"] not in TEXTURES:
                errs.append(f"{path}.skin.texture: one of {list(TEXTURES)}")
            if o.get("surface") and o["surface"] not in ("sculpt", "parts"):
                errs.append(f"{path}.surface: sculpt (one smooth skin per limb, default) or parts")
            fsc = o.get("face_scale")
            if fsc is not None and not (isinstance(fsc, (int, float)) and 0.5 <= fsc <= 2):
                errs.append(f"{path}.face_scale: 0.5..2 (bigger features for wide shots)")
            if o.get("expression") and o["expression"] not in EXPRESSIONS:
                errs.append(f"{path}.expression: one of {list(EXPRESSIONS)}")
            if o.get("retarget") and not (o["retarget"] or {}).get("src"):
                errs.append(f"{path}.retarget.src: the animation file (Mixamo fbx / glb)")
        if o.get("shape") == "character":
            if o.get("clip") and o["clip"] not in CHAR_CLIPS:
                errs.append(f"{path}.clip: one of {list(CHAR_CLIPS)}")
            if o.get("build") and o["build"] not in CHAR_BUILDS:
                errs.append(f"{path}.build: one of {list(CHAR_BUILDS)}")
            if o.get("hair") and o["hair"] not in CHAR_HAIR:
                errs.append(f"{path}.hair: one of {list(CHAR_HAIR)}")
            if o.get("height") is not None and not 0.3 <= float(o["height"]) <= 5:
                errs.append(f"{path}.height: 0.3..5 (units; 1.8 = a person)")
        if o.get("shape") == "model":
            ext = "." + str(o.get("format") or "").lower().lstrip(".")
            if ext not in LOADERS:
                errs.append(f"{path}.format: one of {sorted(e.lstrip('.') for e in LOADERS)}")
            if not str(o.get("src") or "").strip():
                errs.append(f"{path}.src: the model file (a media: name or a path)")
        if (o.get("shape") == "image" or o.get("image")) and not str(o.get("image") or "").startswith(("data:image/", "media:", "obj:")):
            errs.append(f"{path}.image: a picture (scene_edit resolves a media: name or a file path)")
    plumes = 0
    particles = 0
    for o in objs:
        for mode in ("smoke", "flame"):
            if mode not in o:
                continue
            plumes += 1
            cfg = o[mode]
            if not isinstance(cfg, dict) or o.get("copies"):
                errs.append(f"{mode}: give settings on one source object without copies.")
                continue
            amount = cfg.get("amount", 24)
            if type(amount) is not int or not 1 <= amount <= 64:
                errs.append(f"{mode}.amount: 1-64 particles.")
            else:
                particles += amount
            if (not _vec(cfg.get("from", [0, 0, 0])) or not _vec(cfg.get("drift", [0, 0, 0]))
                    or not all(type(cfg.get(k, 1)) in (int, float) and 0 < cfg.get(k, 1) <= 100 for k in ("size", "rise"))
                    or cfg.get("kind", "smoke") not in ("smoke", "steam", "fog")
                    or type(cfg.get("volume", False)) is not bool
                    or not re.fullmatch(r"#[0-9a-fA-F]{6}", str(cfg.get("color", "#ffffff")))):
                errs.append(f"{mode}: local from and drift [x,y,z], positive size and rise up to 100, kind smoke/steam/fog, #rrggbb color and volume true/false.")
    if plumes > 8 or particles > 256:
        errs.append("Use up to 8 emitters and 256 particles across the scene. Reduce amount.")
    waters = [o for o in objs if "water" in o]
    if len(waters) > 1:
        errs.append("Use one water surface per scene, either a plane or a filled vessel.")
    for o in waters:
        cfg, n = o["water"], o.get("segments", 32)
        if (not isinstance(cfg, dict) or o.get("shape") not in ("plane", "vessel") or type(n) is not int or not 8 <= n <= 80
                or any(k in o for k in ("cloth", "parent", "height_map", "copies", "stick", "keys", "spin", "float"))
                or o.get("rotation", [-90 if o.get("shape") == "plane" else 0, 0, 0]) != [-90 if o.get("shape") == "plane" else 0, 0, 0]
                or o.get("scale", [1, 1, 1]) != [1, 1, 1]):
            errs.append(f"{o.get('id', 'water')}: water requires a stationary, unscaled surface with 8-80 segments. "
                        "For a glass use a single upright vessel with fill:0.7 and water:{waves:0.01}. "
                        "For open water use a plane facing up (-90,0,0).")
            continue
        vessel = o.get("shape") == "vessel"
        if vessel and (not o.get("fill") or any(k in cfg for k in ("size", "level", "edge"))):
            errs.append("Water in a vessel needs fill above zero. Size, level and edge come from the vessel.")
        size = [2, 2] if vessel else cfg.get("size", o.get("size", [2, 1.2]))
        if not _vec(size, 2) or not all(0 < x <= 10000 for x in size):
            errs.append("water.size needs two positive dimensions up to 10000.")
        for k in ("waves", "level", "edge"):
            if k in cfg and (type(cfg[k]) not in (int, float) or not math.isfinite(cfg[k])):
                errs.append(f"water.{k} must be a finite number.")
        if isinstance(cfg.get("waves"), (float, int)) and not 0 <= cfg["waves"] <= 10:
            errs.append("water.waves is a height from 0 to 10.")
        if sum(bool(a.get("keys", {}).get("position")) for a in objs if isinstance(a.get("keys", {}), dict)) * float(prog.get("seconds") or 0) * 60 > 100000:
            errs.append("Water contact bake exceeds 100000 samples. Shorten duration or use fewer moving bodies.")
    for o in objs:
        if "floats" in o and (type(o["floats"]) is not bool or o["floats"] and (
                not waters or waters[0].get("shape") != "plane" or "water" in o or any(o.get(k) for k in ("stick", "parent", "cloth", "float")))):
            errs.append("floats:true needs a water plane and a separate unparented body without float.")
    cloth_samples = 0
    for i, o in enumerate(objs):
        if "strokes" in o:
            strokes = o["strokes"]
            path = f"objects[{i}].strokes"
            if (not isinstance(strokes, list) or len(strokes) > 128 or o.get("copies")
                    or o.get("shape") not in ("sphere", "blob", "lathe", "tube", "torus", "box", "extrude", "cone", "cylinder")):
                errs.append(f"{path}: up to 128 strokes on one mesh primitive")
            else:
                for j, stroke in enumerate(strokes):
                    if (not isinstance(stroke, dict) or not _vec(stroke.get("at")) or not _vec(stroke.get("normal"))
                            or not any(stroke["normal"]) or not isinstance(stroke.get("mirror", False), bool)
                            or stroke.get("mode") not in ("push", "pull", "smooth", "flatten", "pinch")
                            or not all(type(stroke.get(k)) in (int, float) and 0 < stroke[k] <= limit
                                       for k, limit in (("radius", 1000), ("strength", 1)))):
                        errs.append(f"{path}[{j}]: local at, normal, radius, strength (0..1], mode and optional mirror")
                        break
        if "cloth" not in o:
            continue
        c, n = o["cloth"], o.get("segments", 16)
        path = f"objects[{i}].cloth"
        if (not isinstance(c, dict) or o.get("shape") != "plane" or type(n) is not int
                or not 4 <= n <= 32 or any(o.get(k) for k in ("parent", "stick", "copies", "height_map"))):
            errs.append(f"{path}: use an independent plane with 4-32 segments")
            continue
        pins, k = c.get("pins"), c.get("stiffness", .85)
        if (not isinstance(pins, list) or len(pins) > 128 or not all(
                p in ("left", "right", "top") or (_vec(p, 2) and all(0 <= x <= 1 for x in p)) for p in pins)):
            errs.append(f"{path}.pins: [] to drape, or edges (left, top, right) and [u,v] from the top left")
        if (not _vec(c.get("wind", [0, 0, 0])) or any(not abs(x) <= 80 for x in c.get("wind", []))
                or not isinstance(k, (float, int)) or not 0 < k <= 1):
            errs.append(f"{path}: wind [x,y,z] up to 80 per axis and stiffness above 0 up to 1")
        duration = float(prog.get("seconds") or 0)
        if 0.1 <= duration <= SECONDS_MAX:
            cloth_samples += (n + 1) ** 2 * (1 + math.ceil(60 * duration))
    if cloth_samples:
        contacts = sum((len(o["balls"]) if isinstance(o.get("balls"), list) else 0) if o.get("shape") == "blob" else 1
                       for o in objs if o.get("shape") in ("box", "sphere", "blob"))
        if cloth_samples > 1_000_000 or cloth_samples * contacts > 4_000_000:
            errs.append("Cloth bake exceeds one million point samples or four million contacts. "
                        "Reduce segments, duration or nearby bodies.")
    bodies = {str(o.get("id")): o for o in objs}
    solids = ("box", "sphere", "cylinder", "cone", "torus", "extrude", "lathe", "blob", "tube")
    cutters = set()
    for i, o in enumerate(objs):
        if "cut" not in o:
            continue
        path = f"objects[{i}].cut"
        if not isinstance(o["cut"], list) or not 1 <= len(o["cut"]) <= 16:
            errs.append(f"{path}: give 1-16 cuts")
            continue
        if o.get("shape") not in solids or o.get("copies"):
            errs.append(f"{path}: cut one closed solid before copying")
        for c in o["cut"]:
            if not isinstance(c, dict) or c.get("op") not in ("subtract", "join", "intersect"):
                errs.append(f"{path}: use {{by: id, op: subtract, join or intersect}}")
                continue
            by = c.get("by")
            tool = bodies.get(by) if isinstance(by, str) else None
            if (not tool or tool.get("shape") not in solids or tool.get("parent") != o.get("parent")
                    or any(tool.get(k) for k in ("cut", "keys", "float", "spin", "copies", "stick"))):
                errs.append(f"{path}: {by!r} must be a separate static closed solid under the same parent")
            else:
                cutters.add(by)
    for i, o in enumerate(objs):
        if o.get("parent") in cutters or (isinstance(o.get("stick"), dict) and str(o["stick"].get("to")) in cutters):
            errs.append(f"objects[{i}]: attach to the cut body, not its hidden cutter")
        if o.get("parent") and o["parent"] not in ids:
            errs.append(f"objects[{i}].parent: no object {o['parent']!r}")
    for i, r in enumerate(prog.get("rigs") or []):
        bones = r.get("bones") or []
        if not (bones and all(isinstance(b, (int, float)) and b > 0 for b in bones) and len(bones) <= 12):
            errs.append(f"rigs[{i}].bones: 1-12 bone lengths above 0")
        ik = r.get("ik") or {}
        tgt = ik.get("target")
        if ik and not (_vec(tgt) or _keys_ok(tgt, 3)):
            errs.append(f"rigs[{i}].ik.target: [x, y, z] or keys [[t, [x, y, z]], ...]")
        if r.get("angles") and not _keys_ok(r["angles"], len(bones)):
            errs.append(f"rigs[{i}].angles: [[t, [one angle per bone in degrees]], ...]")
    if relief_vertices > 1_100_000:
        errs.append("Height maps exceed 1.1 million vertices. Reduce segments.")
    return errs


def _points(v: Any, n: int, least: int, most: int) -> bool:
    return (isinstance(v, (list, tuple)) and least <= len(v) <= most and all(
        isinstance(q, (list, tuple)) and len(q) >= n and all(
            isinstance(x, (int, float)) and not isinstance(x, bool) and -1e4 < x < 1e4 for x in q) for q in v))


def _modelled(o: Dict[str, Any], path: str) -> List[str]:
    """Shapes that are modelled, not picked: what each one needs, with an example the model can copy."""
    errs, shape = [], o.get("shape")
    if shape == "lathe" and not (_points(o.get("profile"), 2, 2, POINTS_MAX) and all(q[0] >= 0 for q in o["profile"])):
        errs.append(f"{path}.profile: the half outline that is turned, [[radius, y], ...] from bottom to top, radius >= 0, "
                    "e.g. a roof [[0.6, 0], [0.5, 0.05], [0.2, 0.6], [0, 1.2]]")
    if shape == "extrude":
        if not _points(o.get("outline"), 2, 3, POINTS_MAX):
            errs.append(f"{path}.outline: the closed outline, [[x, y], ...] with 3 or more points")
        if o.get("holes") is not None and not (isinstance(o["holes"], list) and all(
                _points(h, 2, 3, POINTS_MAX) for h in o["holes"])):
            errs.append(f"{path}.holes: a list of outlines cut out of it, [[[x, y], ...], ...]")
    if shape == "tube" and not _points(o.get("path"), 3, 2, POINTS_MAX):
        errs.append(f"{path}.path: the line it follows, [[x, y, z], ...]; radius and radius_end give its thickness")
    if shape == "blob" and not (_points(o.get("balls"), 4, 1, BALLS_MAX) and all(min(q[3:6]) > 0 for q in o["balls"])):
        errs.append(f"{path}.balls: the forms that melt into one body, [[x, y, z, r] or [x, y, z, rx, ry, rz], ...] "
                    "with radii above 0; blend 0..1 says how softly")
    for key, lo, hi in (("bevel", 0, 10), ("depth", 1e-4, 1e3), ("radius", 1e-4, 1e3), ("radius_end", 0, 1e3),
                        ("blend", 0, 1), ("detail", 16, 110), ("taper", 0, 4), ("bulge", -1e3, 1e3)):
        v = o.get(key)
        if v is not None and shape in ("box", "lathe", "extrude", "tube", "blob") and (
                isinstance(v, bool) or not isinstance(v, (int, float)) or not lo <= v <= hi):
            errs.append(f"{path}.{key}: a number {lo:g}..{hi:g}")
    if o.get("copies") is not None:
        if shape in ("model", "character", "creature", "text", "image", "vessel"):
            errs.append(f"{path}.copies: on a primitive or a modelled shape")
        elif not _points(o["copies"], 3, 1, COPIES_MAX):
            errs.append(f"{path}.copies: where each copy stands, [[x, y, z, turn?, scale?], ...], at most {COPIES_MAX}")
    stick = o.get("stick")
    if stick is not None and not (isinstance(stick, dict) and isinstance(stick.get("to"), str) and stick["to"] != o.get("id")
                                  and stick.get("side", "front") in SIDES
                                  and (shape == "tube" or _points([stick.get("at")], 2, 1, 1))
                                  and isinstance(stick.get("out", 0), (int, float))):
        errs.append(f"{path}.stick: {{to: the id of the body it sits on, side: {'|'.join(SIDES)}, at: [x, y] seen from that "
                    "side in scene units, out: how far it stands off}; a tube sticks point by point and needs no at")
    fade = (o.get("material") or {}).get("fade") if isinstance(o.get("material"), dict) else None
    if fade is not None and not (isinstance(fade, list) and 2 <= len(fade) <= 6 and all(
            re.fullmatch(r"#[0-9a-fA-F]{6}", str(c)) for c in fade)):
        errs.append(f"{path}.material.fade: 2 to 6 colours from bottom to top, ['#rrggbb', ...]")
    return errs


_RUNTIME = r"""
const P = window.__PROG;
const W = P.w, H = P.h;
// GPU multisample resolve varies at overlapping transparent glass edges on repeat seeks.
const antialias = !(P.objects||[]).some(o=>o.water && o.shape==='vessel');
const renderer = new THREE.WebGLRenderer({canvas: document.getElementById('c'), antialias,
  alpha: P.background === 'transparent', preserveDrawingBuffer: true});
renderer.setSize(W, H, false);
renderer.shadowMap.enabled = true;
// A two-sided plane casts on itself: where one cell of the shadow map covers more depth than the
// surface has, it shades itself in rings (iris-544). Each receiver is looked up a little towards the
// light, by a share of its own distance to it, so a desk and a hall need the same number. The floor
// casts nothing and keeps its exact contact shadows.
{
  const chunk = THREE.ShaderChunk.shadowmap_vertex, offset = (ray, reach, bias) => `
  #ifndef FLOOR
    { vec3 ray = ${ray};
      shadowWorldPosition.xyz += shadowWorldNormal * (dot(ray, shadowWorldNormal) > 0.0 ? -1.0 : 1.0) * ${reach} * ${bias}; }
  #endif`;
  const point = 'shadowWorldPosition = worldPosition + vec4( shadowWorldNormal * pointLightShadows[ i ].shadowNormalBias, 0 );';
  const spot = 'shadowWorldPosition.xyz += shadowWorldNormal * spotLightShadows[ i ].shadowNormalBias;';
  if (!chunk.includes(point) || !chunk.includes(spot)) throw new Error('three.js shadow code changed: check the shadow offset');
  THREE.ShaderChunk.shadowmap_vertex = chunk
    .replace(point, 'shadowWorldPosition = worldPosition;' + offset('( pointShadowMatrix[ i ] * worldPosition ).xyz',
      'length( ray )', 'pointLightShadows[ i ].shadowNormalBias'))
    .replace(spot, offset('vec3( spotLightMatrix[ i ][ 0 ].w, spotLightMatrix[ i ][ 1 ].w, spotLightMatrix[ i ][ 2 ].w )',
      'abs( ( spotLightMatrix[ i ] * worldPosition ).w )', 'spotLightShadows[ i ].shadowNormalBias'));
}
renderer.outputColorSpace = THREE.SRGBColorSpace;
// Film response: a bright reflection rolls off instead of clipping to flat white. On by default
// with a shelf light; older scenes keep their look.
if ((P.tone || (String(P.environment).startsWith('light:') ? 'filmic' : 'none')) === 'filmic')
  renderer.toneMapping = THREE.ACESFilmicToneMapping;
renderer.toneMappingExposure = P.exposure ?? 1;
const scene = new THREE.Scene();
if (P.environment === 'studio' || window.__PANORAMA) {
  try {
    const pmrem = new THREE.PMREMGenerator(renderer);
    let source;
    try {
      let target;
      if (window.__PANORAMA) {
        const {RGBELoader} = await import('three/addons/loaders/RGBELoader.js');
        source = await new RGBELoader().loadAsync(window.__PANORAMA);
        // Turn the panorama itself: the light, the reflections and the backdrop stay together.
        const turn = Math.round((((P.environment_rotation || 0) / 360 % 1) + 1) % 1 * source.image.width);
        if (turn) {
          const {data, width, height} = source.image, n = data.length / (width*height), out = new data.constructor(data.length);
          for (let y=0; y<height; y++) for (let x=0; x<width; x++)
            for (let k=0; k<n; k++) out[(y*width + (x+turn)%width)*n+k] = data[(y*width+x)*n+k];
          source.image.data = out; source.needsUpdate = true;
        }
        target = pmrem.fromEquirectangular(source);
        if (P.__finalStill) window.__traceEnv = source;
        if (P.environment_show) {
          const back = new THREE.DataTexture(source.image.data, source.image.width, source.image.height, source.format, source.type);
          back.mapping = THREE.EquirectangularReflectionMapping; back.colorSpace = source.colorSpace;
          back.minFilter = back.magFilter = THREE.LinearFilter; back.flipY = source.flipY; back.needsUpdate = true;
          window.__BACKDROP = back;
        }
      } else {
        const {RoomEnvironment} = await import('three/addons/environments/RoomEnvironment.js');
        source = new RoomEnvironment(renderer);
        // The room supplements the authored key and fill. Lower both the point
        // source and the luminous panels two stops to preserve highlight detail.
        for (const item of source.children) {
          if (item.isLight) item.intensity *= 0.25;
          if (item.material?.isMeshBasicMaterial) item.material.color.multiplyScalar(0.25);
        }
        target = pmrem.fromScene(source, 0.04);
        if (P.__finalStill) {
          // The tracer expects the room itself, not the roughness mip atlas.
          const cube = new THREE.WebGLCubeRenderTarget(256, {type:THREE.HalfFloatType});
          new THREE.CubeCamera(.1, 100, cube).update(renderer, source);
          window.__traceEnv = cube.texture;
          window.addEventListener('pagehide', () => cube.dispose(), {once:true});
        }
      }
      scene.environment = target.texture;
      window.addEventListener('pagehide', () => target.dispose(), {once:true});
    } finally {
      if (source !== window.__traceEnv) source?.dispose();
      pmrem.dispose();
    }
  } catch (e) {
    window.__sceneError = 'Lighting unavailable. Switch environment to none. ' + String(e);
  }
}
if (P.background !== 'transparent') scene.background = window.__BACKDROP || new THREE.Color(P.background || '#0b0e14');
if (window.__BACKDROP && typeof P.environment_show === 'number') scene.backgroundBlurriness = Math.min(1, P.environment_show);
if (P.fog) scene.fog = new THREE.Fog(P.fog.color || '#0b0e14', P.fog.near || 5, P.fog.far || 30);
const cam = new THREE.PerspectiveCamera((P.camera || {}).fov || 40, W / H, 0.05, 500);
const D2R = Math.PI / 180;
const ease = (u, kind) => kind === 'linear' ? u : u * u * (3 - 2 * u);
function sample(keys, t, kind) {
  if (!keys || !keys.length) return null;
  if (t <= keys[0][0]) return keys[0][1];
  for (let i = 1; i < keys.length; i++) {
    if (t <= keys[i][0]) {
      const [t0, a] = keys[i - 1], [t1, b] = keys[i];
      const u = ease((t - t0) / Math.max(1e-6, t1 - t0), kind);
      return Array.isArray(a) ? a.map((x, j) => x + (b[j] - x) * u) : a + (b - a) * u;
    }
  }
  return keys[keys.length - 1][1];
}
function panel(text, px) {
  const c = document.createElement('canvas'); const g = c.getContext('2d');
  g.font = `700 ${px}px Inter, Segoe UI, sans-serif`;
  const lines = String(text).split('\n');
  const w = Math.max(...lines.map(l => g.measureText(l).width)) + px; const h = lines.length * px * 1.25 + px * .5;
  c.width = Math.ceil(w); c.height = Math.ceil(h);
  g.font = `700 ${px}px Inter, Segoe UI, sans-serif`; g.textBaseline = 'top'; g.fillStyle = '#ffffff';
  lines.forEach((l, i) => g.fillText(l, px / 2, px * .25 + i * px * 1.25));
  const tex = new THREE.CanvasTexture(c); tex.colorSpace = THREE.SRGBColorSpace;
  return [tex, c.width / c.height];
}
// A hollow cup, glass, bowl or vase with what is in it. One object, because a see-through body cannot show
// another one inside it (three.js draws all of them from one picture of the solid things): glass over water
// came out as milk or vanished (iris-555, 560). The wall is blended, clear at its face and bright at its
// edge; the liquid is the one body that bends the light.
function vessel(o) {
  const [top = .04, low = top * .85, h = .12] = o.size || [], m = o.material || {};
  const wall = Math.min(o.wall ?? top * .07, low * .6), foot = Math.min(wall * 2.2, h * .3), y = -h / 2;
  const inner = t => low - wall + (top - low) * t, group = new THREE.Group();
  const body = new THREE.LatheGeometry([[0, y], [low * .96, y], [low, y + wall * .4], [top, h / 2 - wall * .4],
    [top - wall * .5, h / 2], [top - wall, h / 2 - wall * .4], [inner(foot / h), y + foot], [0, y + foot]]
    .map(p => new THREE.Vector2(...p)), 96);
  const clear = !Object.keys(m).length || m.transmission > 0 || (m.opacity ?? 1) < 1;
  let mat;
  if (clear) {
    mat = new THREE.MeshPhysicalMaterial({color: m.color || '#ffffff', roughness: m.roughness ?? .03, metalness: 0,
      ior: m.ior ?? 1.5, clearcoat: 1, clearcoatRoughness: .03, transparent: true, opacity: .1, depthWrite: false,
      side: THREE.DoubleSide, envMapIntensity: (m.reflection ?? 1) * (P.environment_intensity ?? 1)});
    mat.onBeforeCompile = s => { s.fragmentShader = s.fragmentShader.replace('#include <opaque_fragment>',
      `diffuseColor.a = mix(diffuseColor.a, .7, pow(1. - abs(dot(normalize(normal), normalize(vViewPosition))), 3.));
       #include <opaque_fragment>`); };
  } else {
    if (dressed(o)) metric(body, o.scale);
    mat = dressed(o) ? recipe(m, THREE.DoubleSide) : material({...o, shape: 'plane'}, null);
  }
  const shell = new THREE.Mesh(body, mat);
  shell.castShadow = !clear; shell.receiveShadow = !clear; shell.renderOrder = 2; group.add(shell);
  const fill = Math.max(0, Math.min(1, o.fill ?? 0));
  if (fill) {
    const a = foot / h, b = a + (1 - a - wall / h) * fill, drink = o.liquid || {};
    let geo = new THREE.CylinderGeometry(inner(b) * .995, inner(a) * .995, (b - a) * h, 96);
    if(o.water){
      // Replace the cylinder cap with concentric rings for the ripple.
      const r=inner(b)*.995, rings=o.segments??32;
      const profile=[[0,0],[inner(a)*.995,0]];
      for(let i=rings;i>=0;i--)profile.push([r*i/rings,(b-a)*h]);
      geo.dispose();
      geo=new THREE.LatheGeometry(profile.map(p=>new THREE.Vector2(...p)),64);
      geo.translate(0,-(b-a)*h/2,0);
    }
    const liquid = new THREE.Mesh(geo, drink.color && !drink.clear
      ? new THREE.MeshPhysicalMaterial({color: drink.color, roughness: .08, clearcoat: 1, clearcoatRoughness: .05})
      : new THREE.MeshPhysicalMaterial({color: '#ffffff', transmission: 1, roughness: .02, ior: 1.33,
          thickness: inner(b) * 1.5, attenuationColor: new THREE.Color(drink.color || '#9fd3e6'), attenuationDistance: top * 5}));
    liquid.position.y = y + (a + b) / 2 * h; liquid.castShadow = true; group.add(liquid);
  }
  return group;
}
// ── modelled shapes (2026-12-16) ── A castle roof, a sail and a whale cannot be picked from a box of primitives:
// a promo built from flat drawings "looks more like svg clip art" (owner).
const curve2 = (pts, closed, n) => { const c = new THREE.CatmullRomCurve3(pts.map(q => new THREE.Vector3(q[0], q[1], 0)), closed, 'centripetal');
  return c.getPoints(n).map(q => new THREE.Vector2(q.x, q.y)); };
const line2 = (pts, smooth, closed) => smooth ? curve2(pts, closed, Math.min(400, pts.length * 10)) : pts.map(q => new THREE.Vector2(q[0], q[1]));
function softBox(w, h, d, r) {
  r = Math.min(r, w / 2, h / 2, d / 2) * .9999;
  const g = new THREE.BoxGeometry(w, h, d, 12, 12, 12), p = g.attributes.position, v = new THREE.Vector3(), c = new THREE.Vector3(), b = [w / 2 - r, h / 2 - r, d / 2 - r];
  // Each grid line is pulled into the corner zone, so twelve steps make a round edge and a flat face.
  const pull = (x, half, inner) => { const u = x / half, a = Math.abs(u) * 6; return Math.sign(u) * (a >= 5.99 ? half : a <= 1 ? inner * a : inner + (half - inner) * (a - 1) / 5); };
  for (let i = 0; i < p.count; i++) {
    v.set(pull(p.getX(i), w / 2, b[0]), pull(p.getY(i), h / 2, b[1]), pull(p.getZ(i), d / 2, b[2]));
    c.set(Math.max(-b[0], Math.min(b[0], v.x)), Math.max(-b[1], Math.min(b[1], v.y)), Math.max(-b[2], Math.min(b[2], v.z)));
    v.sub(c); if (v.lengthSq() > 1e-12) { v.normalize(); g.attributes.normal.setXYZ(i, v.x, v.y, v.z); v.multiplyScalar(r); }
    p.setXYZ(i, c.x + v.x, c.y + v.y, c.z + v.z);
  }
  const uv = g.attributes.uv, face = p.count / 6;       // pulled points keep their true place on a picture
  for (let i = 0; i < p.count; i++) { const f = Math.floor(i / face), X = p.getX(i) / w, Y = p.getY(i) / h, Z = p.getZ(i) / d;
    uv.setXY(i, .5 + [-Z, Z, X, X, X, -X][f], .5 + [Y, Y, -Z, Z, Y, Y][f]); }
  return g;
}
function taperTube(o) {
  const c = new THREE.CatmullRomCurve3(o.path.map(q => new THREE.Vector3(...q.slice(0, 3))), !!o.closed, 'centripetal');
  const n = Math.min(600, Math.max(24, o.path.length * 14)), m = 20, a = o.radius ?? .05, z = o.radius_end ?? a, f = c.computeFrenetFrames(n, !!o.closed);
  const pos = [], nor = [], uv = [], ix = [], q = new THREE.Vector3();
  for (let i = 0; i <= n; i++) { const t = i / n, w = Math.max(1e-4, a + (z - a) * t), at = c.getPointAt(t);
    for (let j = 0; j <= m; j++) { const k = j / m * Math.PI * 2; q.copy(f.normals[i]).multiplyScalar(Math.cos(k)).addScaledVector(f.binormals[i], Math.sin(k));
      pos.push(at.x + q.x * w, at.y + q.y * w, at.z + q.z * w); nor.push(q.x, q.y, q.z); uv.push(t, j / m); } }
  for (let i = 0; i < n; i++) for (let j = 0; j < m; j++) { const e = i * (m + 1) + j, g = e + m + 1; ix.push(e, e + 1, g, g, e + 1, g + 1); }
  if (!o.closed) for (const [i, dir] of [[0, -1], [n, 1]]) {       // round caps: a tail or a branch is never a cut pipe
    const t = i / n, w = Math.max(1e-4, a + (z - a) * t), at = c.getPointAt(t), T = f.tangents[i].clone().multiplyScalar(dir); let prev = i * (m + 1);
    for (let k = 1; k <= 6; k++) { const u = k / 6 * Math.PI / 2, here = pos.length / 3;
      for (let j = 0; j <= m; j++) { const b = j / m * Math.PI * 2; q.copy(f.normals[i]).multiplyScalar(Math.cos(b)).addScaledVector(f.binormals[i], Math.sin(b)).multiplyScalar(Math.cos(u)).addScaledVector(T, Math.sin(u));
        pos.push(at.x + q.x * w, at.y + q.y * w, at.z + q.z * w); nor.push(q.x, q.y, q.z); uv.push(t, j / m); }
      for (let j = 0; j < m; j++) { const e = prev + j, g = here + j; dir > 0 ? ix.push(e, e + 1, g, g, e + 1, g + 1) : ix.push(e, g, e + 1, g, g + 1, e + 1); }
      prev = here; } }
  const g = new THREE.BufferGeometry(); g.setAttribute('position', new THREE.Float32BufferAttribute(pos, 3)); g.setAttribute('normal', new THREE.Float32BufferAttribute(nor, 3)); g.setAttribute('uv', new THREE.Float32BufferAttribute(uv, 2)); g.setIndex(ix); return g;
}
// Balls and eggs that melt into one skin: a smooth minimum of their distances, meshed with surface nets.
function blob(o, fieldOnly=false) {
  const B = o.balls.map(q => [q[0], q[1], q[2], q[3], q[4] ?? q[3], q[5] ?? q[3]]), small = Math.min(...B.map(b => Math.min(b[3], b[4], b[5])));
  const k = Math.max(1e-4, (o.blend ?? .35) * Math.max(...B.map(b => Math.max(b[3], b[4], b[5]))) * 1.3), lo = [0, 1, 2].map(i => Math.min(...B.map(b => b[i] - b[i + 3])) - k * .6), hi = [0, 1, 2].map(i => Math.max(...B.map(b => b[i] + b[i + 3])) + k * .6);
  const span = Math.max(...hi.map((v, i) => v - lo[i])), N = Math.round(o.detail ?? Math.min(96, Math.max(44, span / small * 9))), h = span / N, n = hi.map((v, i) => Math.ceil((v - lo[i]) / h) + 3), at = i => [lo[0] - h, lo[1] - h, lo[2] - h][i];
  const dist = (x, y, z) => { let d = 1e9; for (const b of B) { const X = (x - b[0]) / b[3], Y = (y - b[1]) / b[4], Z = (z - b[2]) / b[5], l = Math.hypot(X, Y, Z), g = Math.hypot(X / b[3], Y / b[4], Z / b[5]);
    const e = g < 1e-9 ? -Math.min(b[3], b[4], b[5]) : l * (l - 1) / g, m = Math.max(k - Math.abs(d - e), 0) / k; d = Math.min(d, e) - m * m * m * k / 6; } return d; };
  if (fieldOnly) return dist;
  const id = (i, j, l) => i + n[0] * (j + n[1] * l), F = new Float32Array(n[0] * n[1] * n[2]);
  for (let l = 0; l < n[2]; l++) for (let j = 0; j < n[1]; j++) for (let i = 0; i < n[0]; i++) F[id(i, j, l)] = dist(at(0) + i * h, at(1) + j * h, at(2) + l * h);
  const V = new Int32Array(F.length).fill(-1), pos = [], ix = [];
  for (let l = 0; l < n[2] - 1; l++) for (let j = 0; j < n[1] - 1; j++) for (let i = 0; i < n[0] - 1; i++) {
    let c = 0, x = 0, y = 0, z = 0;
    for (let e = 0; e < 12; e++) { const ax = e >> 2, u = e & 1, v = (e >> 1) & 1, a = [0, 0, 0]; a[(ax + 1) % 3] = u; a[(ax + 2) % 3] = v; const b = a.slice(); b[ax] = 1;
      const p = F[id(i + a[0], j + a[1], l + a[2])], q = F[id(i + b[0], j + b[1], l + b[2])]; if ((p < 0) === (q < 0)) continue; const t = p / (p - q); x += a[0] + (b[0] - a[0]) * t; y += a[1] + (b[1] - a[1]) * t; z += a[2] + (b[2] - a[2]) * t; c++; }
    if (c) { V[id(i, j, l)] = pos.length / 3; pos.push(at(0) + (i + x / c) * h, at(1) + (j + y / c) * h, at(2) + (l + z / c) * h); } }
  for (let l = 1; l < n[2] - 1; l++) for (let j = 1; j < n[1] - 1; j++) for (let i = 1; i < n[0] - 1; i++) { const p = F[id(i, j, l)] < 0;
    for (let ax = 0; ax < 3; ax++) { const o2 = [i, j, l]; o2[ax]++; if (p === (F[id(...o2)] < 0)) continue; const u = [0, 0, 0], v = [0, 0, 0]; u[(ax + 1) % 3] = 1; v[(ax + 2) % 3] = 1;
      const a = V[id(i, j, l)], b = V[id(i - u[0], j - u[1], l - u[2])], c = V[id(i - u[0] - v[0], j - u[1] - v[1], l - u[2] - v[2])], d = V[id(i - v[0], j - v[1], l - v[2])];
      p ? ix.push(a, b, c, a, c, d) : ix.push(a, c, b, a, d, c); } }
  const nor = new Float32Array(pos.length), uv = [], e = h * .5;
  for (let i = 0; i < pos.length; i += 3) { const [x, y, z] = [pos[i], pos[i + 1], pos[i + 2]], g = new THREE.Vector3(dist(x + e, y, z) - dist(x - e, y, z), dist(x, y + e, z) - dist(x, y - e, z), dist(x, y, z + e) - dist(x, y, z - e)).normalize(), d = dist(x, y, z);
    pos[i] -= g.x * d; pos[i + 1] -= g.y * d; pos[i + 2] -= g.z * d; nor.set([g.x, g.y, g.z], i); uv.push((x - lo[0]) / span, (y - lo[1]) / span); }
  const g = new THREE.BufferGeometry(); g.setAttribute('position', new THREE.Float32BufferAttribute(pos, 3)); g.setAttribute('normal', new THREE.BufferAttribute(nor, 3)); g.setAttribute('uv', new THREE.Float32BufferAttribute(uv, 2)); g.setIndex(ix); return g;
}
// taper: how wide the top is against the foot. bulge: the middle pushed towards +z, like a sail full of wind.
function reshape(geo, o) {
  geo.computeBoundingBox(); const b = geo.boundingBox, p = geo.attributes.position, w = b.max.x - b.min.x || 1, h = b.max.y - b.min.y || 1, cx = (b.min.x + b.max.x) / 2;
  for (let i = 0; i < p.count; i++) { const u = (p.getX(i) - cx) / w * 2, v = (p.getY(i) - b.min.y) / h;
    if (o.bulge) p.setZ(i, p.getZ(i) + o.bulge * (1 - u * u) * Math.sin(Math.PI * Math.min(1, Math.max(0, v))) ** .8);
    if (o.taper !== undefined) { const k = 1 + (o.taper - 1) * v; p.setX(i, cx + (p.getX(i) - cx) * k); if (o.shape !== 'box' || !o.bulge) p.setZ(i, p.getZ(i) * k); } }
  geo.computeVertexNormals(); return geo;
}
function fadeColours(geo, stops) {       // painted light: the colour runs from the foot to the top
  geo.computeBoundingBox(); const b = geo.boundingBox, p = geo.attributes.position, c = new Float32Array(p.count * 3), S = stops.map(x => new THREE.Color(x)), q = new THREE.Color();
  for (let i = 0; i < p.count; i++) { const t = Math.max(0, Math.min(.9999, (p.getY(i) - b.min.y) / (b.max.y - b.min.y || 1))) * (S.length - 1), k = Math.floor(t); q.copy(S[k]).lerp(S[k + 1], t - k); c.set([q.r, q.g, q.b], i * 3); }
  geo.setAttribute('color', new THREE.BufferAttribute(c, 3));
}
function geometry(o) {
  const s = o.water?.size || o.size || [];
  switch (o.shape) {
    case 'lathe': return new THREE.LatheGeometry(line2(o.profile, o.smooth, false).map(q => new THREE.Vector2(Math.max(0, q.x), q.y)), o.sides || 72);
    case 'extrude': {
      const shape = new THREE.Shape(line2(o.outline, o.smooth, true)), depth = o.depth ?? .1, b = Math.min(o.bevel ?? depth * .15, depth / 2);
      for (const hole of o.holes || []) shape.holes.push(new THREE.Path(line2(hole, o.smooth, true)));
      const g = new THREE.ExtrudeGeometry(shape, {depth: Math.max(1e-4, depth - 2 * b), bevelEnabled: b > 0, bevelThickness: b, bevelSize: b, bevelOffset: -b, bevelSegments: 5, curveSegments: 24});
      return g.translate(0, 0, -(depth - 2 * b) / 2);
    }
    case 'tube': return taperTube(o);
    case 'blob': return blob(o);
    case 'box': if (o.bevel) return softBox(s[0] || 1, s[1] || s[0] || 1, s[2] || s[0] || 1, o.bevel); return new THREE.BoxGeometry(s[0] || 1, s[1] || s[0] || 1, s[2] || s[0] || 1);
    case 'sphere': return new THREE.SphereGeometry(s[0] || 0.6, 48, 32);
    case 'cylinder': return new THREE.CylinderGeometry(s[0] || 0.5, s[1] ?? s[0] ?? 0.5, s[2] || 1, 48);
    case 'cone': return new THREE.ConeGeometry(s[0] || 0.5, s[1] || 1, 48);
    case 'torus': return new THREE.TorusGeometry(s[0] || 0.6, s[1] || 0.2, 32, 96);
    case 'torusknot': return new THREE.TorusKnotGeometry(s[0] || 0.5, s[1] || 0.16, 200, 24);
    case 'plane': case 'image': case 'text': {
      const n = o.water ? (o.segments ?? 32) : o.cloth ? (o.segments ?? 16) : o.height_map ? (o.segments ?? 128) : o.material?.maps?.height ? (o.segments ?? 256) : 1;
      const geo = new THREE.PlaneGeometry(s[0] || 2, s[1] || 1.2, n, n);
      if (!o.height_map) return geo;
      // PlaneGeometry and Canvas both start at the top left. Displace actual
      // vertices so grazing views, normals, shadows and exported geometry agree.
      const cv = document.createElement('canvas');
      cv.width = cv.height = n+1;
      const ctx = cv.getContext('2d');
      ctx.imageSmoothingQuality = 'high';
      ctx.drawImage(window.__pictures.get(o.height_map), 0, 0, n+1, n+1);
      const px = ctx.getImageData(0, 0, n+1, n+1).data;
      const pos = geo.attributes.position, depth = o.relief ?? .2;
      for (let i=0; i<pos.count; i++) pos.setZ(i, depth * px[4*i] * px[4*i+3] / 65025);
      geo.computeVertexNormals();
      return geo;
    }
    case 'capsule': return new THREE.CapsuleGeometry(s[0] || 0.35, s[1] || 0.8, 8, 24);
    case 'ring': return new THREE.RingGeometry(s[0] || 0.4, s[1] || 0.7, 64);
    case 'icosahedron': return new THREE.IcosahedronGeometry(s[0] || 0.7, s[1] || 0);
    case 'dodecahedron': return new THREE.DodecahedronGeometry(s[0] || 0.7, 0);
    case 'octahedron': return new THREE.OctahedronGeometry(s[0] || 0.7, 0);
  }
  return new THREE.BoxGeometry(1, 1, 1);
}
const PHYSICAL = ['clearcoat','transmission','sheen','iridescence','anisotropy'];
function finish(base, m) {
  const env = (m.reflection ?? 1) * (P.environment_intensity ?? 1);
  if (!PHYSICAL.some(k => m[k])) return new THREE.MeshStandardMaterial({...base, envMapIntensity:env});
  return new THREE.MeshPhysicalMaterial({...base, envMapIntensity:env,
    clearcoat:m.clearcoat || 0, clearcoatRoughness:m.clearcoat_roughness ?? 0.12,
    transmission:m.transmission || 0, ior:m.ior ?? 1.5, thickness:m.thickness || 0,
    attenuationColor:new THREE.Color(m.attenuation_color || '#ffffff'), attenuationDistance:m.attenuation_distance ?? Infinity,
    sheen:m.sheen || 0, sheenRoughness:m.sheen_roughness ?? 1, sheenColor:new THREE.Color(m.sheen_color || '#ffffff'),
    iridescence:m.iridescence || 0, iridescenceIOR:1.3, anisotropy:m.anisotropy || 0});
}
// One tile of a pictured material has a real width, so a big wall shows more bricks, not bigger
// ones. Texture coordinates are put in scene units; the tile size divides them.
function metric(geo, scale) {
  const uv = geo.attributes.uv, nor = geo.attributes.normal, p = geo.parameters || {};
  const [sx,sy,sz] = (scale || [1,1,1]).map(v => Math.abs(v) || 1), tau = 2*Math.PI;
  if (!uv) return;
  const whole = {
    SphereGeometry:() => [tau*p.radius*sx, Math.PI*p.radius*sy], TorusGeometry:() => [tau*p.radius*sx, tau*p.tube*sx],
    TorusKnotGeometry:() => [tau*p.radius*2.6*sx, tau*p.tube*sx], PlaneGeometry:() => [p.width*sx, p.height*sy],
    CapsuleGeometry:() => [tau*p.radius*sx, (p.length+Math.PI*p.radius)*sy],
    RingGeometry:() => [2*p.outerRadius*sx, 2*p.outerRadius*sy]}[geo.type]?.();
  const sided = ['BoxGeometry','CylinderGeometry','ConeGeometry'].includes(geo.type);
  if (!whole && !sided) geo.computeBoundingSphere();
  for (let i=0; i<uv.count; i++) {
    let w = whole;
    if (geo.type === 'BoxGeometry') {
      const x = Math.abs(nor.getX(i)), y = Math.abs(nor.getY(i));
      w = x > .5 ? [p.depth*sz, p.height*sy] : y > .5 ? [p.width*sx, p.depth*sz] : [p.width*sx, p.height*sy];
    } else if (sided) {
      const r = Math.max(p.radiusTop ?? 0, p.radiusBottom ?? 0, p.radius ?? 0);
      w = Math.abs(nor.getY(i)) > .99 ? [2*r*sx, 2*r*sz] : [tau*r*sx, p.height*sy];
    } else if (!w) w = [tau*geo.boundingSphere.radius*sx, Math.PI*geo.boundingSphere.radius*sy];
    uv.setXY(i, uv.getX(i)*w[0], uv.getY(i)*w[1]);
  }
}
const tiled = new Map();
function tile(ref, m, srgb) {
  const key = [ref, JSON.stringify(m.tile), m.rotate || 0, !!srgb].join('|');
  if (!tiled.has(key)) {
    const t = new THREE.Texture(window.__pictures.get(ref)), [w,h] = [].concat(m.tile ?? 1, m.tile ?? 1);
    t.wrapS = t.wrapT = THREE.RepeatWrapping; t.repeat.set(1/w, 1/h); t.rotation = (m.rotate || 0)*Math.PI/180;
    t.anisotropy = renderer.capabilities.getMaxAnisotropy();
    if (srgb) t.colorSpace = THREE.SRGBColorSpace;
    t.needsUpdate = true; tiled.set(key, t);
  }
  return tiled.get(key);
}
const dressed = o => !!(o.material && (o.material.preset || o.material.maps));
const averages = new Map();
function average(ref) {      // the mean linear colour of a picture, never below 0.02 so a black one cannot blow up
  if (!averages.has(ref)) {
    const c = document.createElement('canvas'); c.width = c.height = 32;
    const g = c.getContext('2d', {willReadFrequently: true}); g.imageSmoothingQuality = 'high';
    g.drawImage(window.__pictures.get(ref), 0, 0, 32, 32);
    const px = g.getImageData(0, 0, 32, 32).data, sum = [0, 0, 0], lin = v => Math.pow(v / 255, 2.2);
    for (let i = 0; i < px.length; i += 4) for (let k = 0; k < 3; k++) sum[k] += lin(px[i + k]);
    averages.set(ref, sum.map(v => Math.max(.02, v / 1024)));
  }
  return averages.get(ref);
}
// The resolved recipe (backend/workspace/media/materials.py) as a three.js material.
function recipe(m, side, fades) {
  const maps = m.maps || {}, k = m.normal_strength ?? 1;
  const mat = finish({color:m.color || '#ffffff', metalness:m.metalness ?? 0, roughness:m.roughness ?? .5,
    emissive:m.emissive || '#000000', emissiveIntensity:m.emissive_intensity ?? 1, opacity:m.opacity ?? 1,
    transparent:fades || (m.opacity ?? 1) < 1, side}, m);
  if (maps.color) mat.map = tile(maps.color, m, true);
  // A tint is the colour the surface HAS, on average; the picture keeps its light and dark. As a plain
  // product, dark green on a photo of dark brick was black, and that is what a local model asks for every
  // time (iris-545, 553, 560, 570).
  if (maps.color && m.tint) {
    const mean = average(maps.color);
    mat.color.setRGB(mat.color.r / mean[0], mat.color.g / mean[1], mat.color.b / mean[2], THREE.LinearSRGBColorSpace);
  }
  if (maps.normal) { mat.normalMap = tile(maps.normal, m); mat.normalScale.set(k, k); }
  if (maps.roughness) mat.roughnessMap = tile(maps.roughness, m);
  if (maps.metalness) mat.metalnessMap = tile(maps.metalness, m);
  if (maps.ao) { mat.aoMap = tile(maps.ao, m); mat.aoMapIntensity = m.ao_strength ?? 1; }
  if (maps.height && m.relief) { mat.displacementMap = tile(maps.height, m); mat.displacementScale = m.relief; mat.displacementBias = -m.relief/2; }
  return mat;
}
function material(o, tex) {
  const m = o.material || {};
  if (!tex && dressed(o)) return recipe(m, ['plane','ring'].includes(o.shape) ? THREE.DoubleSide : THREE.FrontSide, !!o.keys?.opacity);
  if (!tex && m.texture && m.texture !== 'plain') return surface(m, m.color);
  const base = {color: tex ? '#ffffff' : (m.color || '#6ee7b7'), metalness: m.metalness ?? 0.2,
    roughness: m.roughness ?? 0.45, emissive: m.emissive || '#000000', emissiveIntensity: m.emissive_intensity ?? 1,
    transparent: (m.opacity ?? 1) < 1 || !!tex || !!(o.keys && o.keys.opacity), opacity: m.opacity ?? 1,
    wireframe: !!m.wireframe, flatShading: !!m.flat, side: ['plane', 'image', 'text', 'ring'].includes(o.shape) ? THREE.DoubleSide : THREE.FrontSide};
  if (tex && o.shape !== 'image' && o.shape !== 'text') {
    return finish({...base, map:tex, alphaTest:0.01, transparent: (m.opacity ?? 1) < 1}, m);
  }
  if (tex) {
    // a text or image panel shows its own colours: unlit, so the lights never grey it out
    return new THREE.MeshBasicMaterial({map: tex, transparent: true, opacity: m.opacity ?? 1,
      side: THREE.DoubleSide, toneMapped: false});
  }
  return finish(base, m);
}
const nodes = {};
// ── surfaces: procedural textures for any material (owner: "detail to texture of all kinds") ──
function rng(seed) { let a = seed >>> 0; return () => { a += 0x6D2B79F5; let t = a; t = Math.imul(t ^ t >>> 15, t | 1); t ^= t + Math.imul(t ^ t >>> 7, t | 61); return ((t ^ t >>> 14) >>> 0) / 4294967296; }; }
function shade(hex, k) { const c = new THREE.Color(hex); const h = {}; c.getHSL(h); c.setHSL(h.h, h.s, Math.max(0, Math.min(1, h.l + k))); return '#' + c.getHexString(); }
const TEX_KINDS = ['plain', 'skin', 'fabric', 'denim', 'knit', 'plaid', 'stripes', 'dots', 'leather', 'fur', 'scales', 'wood', 'marble', 'metal', 'camo', 'checker'];
function makeTexture(spec) {
  const kind = spec.kind || 'plain', c1 = spec.color || '#888888', c2 = spec.color2 || shade(c1, -0.18), c3 = spec.color3 || shade(c1, 0.15);
  const S = 256, cv = document.createElement('canvas'); cv.width = cv.height = S; const g = cv.getContext('2d'); const r = rng(spec.seed || 7);
  g.fillStyle = c1; g.fillRect(0, 0, S, S);
  const line = (x0, y0, x1, y1, col, w, a) => { g.globalAlpha = a; g.strokeStyle = col; g.lineWidth = w; g.beginPath(); g.moveTo(x0, y0); g.lineTo(x1, y1); g.stroke(); g.globalAlpha = 1; };
  const dot = (x, y, rad, col, a) => { g.globalAlpha = a; g.fillStyle = col; g.beginPath(); g.arc(x, y, rad, 0, Math.PI * 2); g.fill(); g.globalAlpha = 1; };
  if (kind === 'skin') { for (let i = 0; i < 900; i++) dot(r() * S, r() * S, r() * 2 + 0.5, r() < .5 ? c2 : c3, 0.08); }
  else if (kind === 'fabric') { for (let i = 0; i < S; i += 4) { line(0, i, S, i, c2, 1.5, 0.25); line(i, 0, i, S, c3, 1.5, 0.18); } }
  else if (kind === 'denim') { for (let i = -S; i < S; i += 5) line(i, 0, i + S, S, c2, 2, 0.35); for (let i = 0; i < 1500; i++) dot(r() * S, r() * S, 0.8, '#ffffff', 0.08); }
  else if (kind === 'knit') { for (let y = 0; y < S; y += 12) for (let x = 0; x < S; x += 12) { line(x, y, x + 6, y + 10, c2, 3, 0.5); line(x + 12, y, x + 6, y + 10, c2, 3, 0.5); } }
  else if (kind === 'plaid') { for (let i = 0; i < S; i += 64) { g.globalAlpha = .35; g.fillStyle = c2; g.fillRect(i, 0, 24, S); g.fillRect(0, i, S, 24); g.globalAlpha = 1; line(i + 40, 0, i + 40, S, c3, 2, .6); line(0, i + 40, S, i + 40, c3, 2, .6); } }
  else if (kind === 'stripes') { for (let i = 0; i < S; i += 32) { g.fillStyle = c2; g.fillRect(0, i, S, 16); } }
  else if (kind === 'dots') { for (let y = 16; y < S; y += 32) for (let x = (y / 32 % 2) * 16 + 16; x < S; x += 32) dot(x, y, 7, c2, 1); }
  else if (kind === 'leather') { for (let i = 0; i < 260; i++) dot(r() * S, r() * S, r() * 9 + 3, c2, 0.12); for (let i = 0; i < 40; i++) { const x = r() * S, y = r() * S; line(x, y, x + r() * 30 - 15, y + r() * 30 - 15, c2, 1, .3); } }
  else if (kind === 'fur') { for (let i = 0; i < 2600; i++) { const x = r() * S, y = r() * S, a = r() * .6 + 1.2; line(x, y, x + Math.cos(a) * 7, y + Math.sin(a) * 7, r() < .5 ? c2 : c3, 1.2, .5); } }
  else if (kind === 'scales') { for (let y = 0; y < S + 16; y += 16) for (let x = (y / 16 % 2) * 12; x < S + 24; x += 24) { g.globalAlpha = .8; g.strokeStyle = c2; g.lineWidth = 2; g.beginPath(); g.arc(x, y, 12, 0, Math.PI); g.stroke(); g.globalAlpha = 1; } }
  else if (kind === 'wood') { for (let y = 0; y < S; y += 2) { const w = Math.sin(y * 0.09 + Math.sin(y * 0.013) * 4) * 0.5 + 0.5; line(0, y, S, y + r() * 2, w > .6 ? c2 : c3, 2, .35); } }
  else if (kind === 'marble') { for (let k = 0; k < 7; k++) { let x = r() * S, y = 0; g.globalAlpha = .45; g.strokeStyle = c2; g.lineWidth = r() * 2 + .5; g.beginPath(); g.moveTo(x, y); while (y < S) { x += (r() - .5) * 18; y += 8; g.lineTo(x, y); } g.stroke(); g.globalAlpha = 1; } }
  else if (kind === 'metal') { for (let y = 0; y < S; y++) line(0, y, S, y, r() < .5 ? c2 : c3, 1, .12); }
  else if (kind === 'camo') { for (let i = 0; i < 40; i++) dot(r() * S, r() * S, r() * 26 + 10, [c2, c3, shade(c1, -.3)][i % 3], .85); }
  else if (kind === 'checker') { for (let y = 0; y < S; y += 32) for (let x = 0; x < S; x += 32) if ((x + y) / 32 % 2) { g.fillStyle = c2; g.fillRect(x, y, 32, 32); } }
  const t = new THREE.CanvasTexture(cv); t.wrapS = t.wrapT = THREE.RepeatWrapping; t.repeat.set(spec.scale || 2, spec.scale || 2);
  t.colorSpace = THREE.SRGBColorSpace; t.anisotropy = 4; return t;
}
// A periodic surface shared by the scene. The same linear maps go to glTF.
let grainMaps;
function surfaceDetail(mat, o) {
  if (!grainMaps) {
    const S=256, mask=S-1, height=new Float32Array(S*S), random=rng(173);
    for (let n=4; n<=64; n*=2) {
      const grid=Float32Array.from({length:n*n}, () => random()-.5);
      const sample=(x,y) => grid[(y%n)*n+x%n];
      const smooth=t => t*t*(3-2*t), amplitude=Math.pow(4/n,.7);
      for (let y=0; y<S; y++) {
        const v=y*n/S, j=Math.floor(v), b=smooth(v-j);
        for (let x=0; x<S; x++) {
          const u=x*n/S, i=Math.floor(u), a=smooth(u-i);
          const top=sample(i,j)*(1-a)+sample(i+1,j)*a;
          const bottom=sample(i,j+1)*(1-a)+sample(i+1,j+1)*a;
          height[y*S+x]+=(top*(1-b)+bottom*b)*amplitude;
        }
      }
    }
    const h=(x,y) => height[(y&mask)*S+(x&mask)];
    const rim=(x,y,r) => (h(x-r,y)+h(x+r,y)+h(x,y-r)+h(x,y+r))/4;
    const normals=new ImageData(S,S), orm=new ImageData(S,S);
    for (let y=0; y<S; y++) for (let x=0; x<S; x++) {
      const i=(y*S+x)*4;
      const dx=(h(x-1,y)-h(x+1,y))*3, dy=(h(x,y+1)-h(x,y-1))*3;
      const k=127.5/Math.hypot(dx,dy,1);
      normals.data[i]=127.5+k*dx; normals.data[i+1]=127.5+k*dy;
      normals.data[i+2]=127.5+k; normals.data[i+3]=255;
      // Local recess at two scales approximates cavity darkening.
      const cavity=Math.max(0,(rim(x,y,3)+rim(x,y,9))/2-h(x,y));
      orm.data[i]=255-160*cavity;
      orm.data[i+1]=211-65*h(x,y)+80*cavity;
      orm.data[i+2]=orm.data[i+3]=255;
    }
    grainMaps=[normals,orm].map(pixels => {
      const canvas=document.createElement('canvas');
      canvas.width=canvas.height=S;
      canvas.getContext('2d').putImageData(pixels,0,0);
      return canvas;
    });
  }
  const tile=canvas => {
    const t=new THREE.CanvasTexture(canvas);
    t.wrapS=t.wrapT=THREE.RepeatWrapping;
    t.repeat.setScalar(o.detail_repeat);
    t.anisotropy=4;
    return t;
  };
  if (!mat.normalMap) {
    mat.normalMap=tile(grainMaps[0]);
    mat.normalScale.setScalar(o.normal_strength ?? 1);
  }
  mat.aoMap=tile(grainMaps[1]);
  if (!mat.roughnessMap) mat.roughnessMap=mat.aoMap;
}
function surface(spec, fallback) {
  spec = (typeof spec === 'string') ? {color: spec} : (spec || {});
  const kind = spec.texture || spec.kind || 'plain';
  const color = spec.color || fallback || '#999999';
  const rough = {metal: .35, leather: .55, skin: .55, marble: .25, scales: .4}[kind] ?? .75;
  const m = finish({color: kind === 'plain' ? color : '#ffffff', roughness: spec.roughness ?? rough,
    metalness: spec.metalness ?? (kind === 'metal' ? .85 : 0), side: THREE.DoubleSide}, spec);
  if (kind !== 'plain') m.map = makeTexture({kind, color, color2: spec.color2, color3: spec.color3, scale: spec.scale, seed: spec.seed});
  return m;
}

// ── rigs: one skeleton schema for any creature (owner: "characters won't always be humanoid") ──
// a bone: {name, parent, pos [x,y,z] from the parent, dir (the segment's direction), len, r,
//          shape capsule|sphere|box|cone|none, at (sphere centre offset), w, d}
function rigSpec(o) {
  const H = o.height || ({humanoid: 1.8, quadruped: 0.8, bird: 0.5, serpent: 0.25, tentacle: 1.0})[o.rig] || 1;
  const bw = ({slim: .85, regular: 1, strong: 1.25})[o.build || 'regular'] || 1;
  const D = [0, -1, 0], U = [0, 1, 0], F = [0, 0, 1];
  const S = {bones: [], face: null, upper: [], lower: [], chains: [], wear: {}};
  const add = (b) => { S.bones.push(b); return b; };
  if (o.rig === 'custom') { S.bones = o.bones || []; S.face = o.face_bone || null; return S; }
  if (o.rig === 'quadruped') {
    const L = o.length || H * 2;
    add({name: 'hips', pos: [0, H, -L * .45], dir: F, len: L * .5, r: H * .28 * bw});
    add({name: 'chest', parent: 'hips', pos: [0, 0, L * .5], dir: F, len: L * .42, r: H * .3 * bw});
    add({name: 'neck', parent: 'chest', pos: [0, H * .05, L * .4], dir: [0, .65, .76], len: H * .45, r: H * .13 * bw});
    add({name: 'head', parent: 'neck', pos: [0, H * .3, H * .34], shape: 'sphere', r: H * .2, at: [0, 0, H * .05]});
    add({name: 'snout', parent: 'head', pos: [0, -H * .04, H * .12], dir: F, len: H * .22, r: H * .09});
    for (const [s, x] of [['L', 1], ['R', -1]]) {
      add({name: 'ear' + s, parent: 'head', pos: [x * H * .1, H * .14, -H * .02], dir: [x * .3, 1, -.2], len: H * .16, r: H * .045, shape: 'cone'});
      add({name: 'frontLeg' + s, parent: 'chest', pos: [x * H * .2 * bw, -H * .12, L * .3], dir: D, len: H * .48, r: H * .08 * bw});
      add({name: 'frontShin' + s, parent: 'frontLeg' + s, pos: [0, -H * .48, 0], dir: D, len: H * .45, r: H * .06 * bw});
      add({name: 'backLeg' + s, parent: 'hips', pos: [x * H * .2 * bw, -H * .1, L * .05], dir: D, len: H * .5, r: H * .1 * bw});
      add({name: 'backShin' + s, parent: 'backLeg' + s, pos: [0, -H * .5, 0], dir: D, len: H * .43, r: H * .06 * bw});
    }
    const tail = []; let prev = 'hips', pos = [0, H * .08, 0];
    for (let i = 0; i < 4; i++) { const n = 'tail' + i; add({name: n, parent: prev, pos, dir: [0, .35, -1], len: H * .18, r: H * (.07 - i * .012)}); tail.push(n); prev = n; pos = [0, H * .063, -H * .17]; }
    S.chains.push(tail); S.face = 'head'; S.upper = ['chest', 'neck', 'head', 'frontLegL', 'frontLegR']; S.lower = ['hips', 'backLegL', 'backLegR'];
    S.wear = {collar: ['neck'], saddle: ['hips', 'chest'], coat: ['hips', 'chest', 'neck']};
    return S;
  }
  if (o.rig === 'bird') {
    add({name: 'hips', pos: [0, H, 0], dir: [0, .25, 1], len: H * .55, r: H * .25 * bw});
    add({name: 'neck', parent: 'hips', pos: [0, H * .14, H * .52], dir: [0, 1, .25], len: H * .25, r: H * .1});
    add({name: 'head', parent: 'neck', pos: [0, H * .25, H * .06], shape: 'sphere', r: H * .15});
    add({name: 'beak', parent: 'head', pos: [0, 0, H * .13], dir: F, len: H * .16, r: H * .045, shape: 'cone'});
    add({name: 'tail', parent: 'hips', pos: [0, H * .02, -H * .05], dir: [0, .1, -1], len: H * .3, r: H * .03, shape: 'box', w: H * .28, d: H * .03});
    for (const [s, x] of [['L', 1], ['R', -1]]) {
      add({name: 'wing' + s, parent: 'hips', pos: [x * H * .2, H * .12, H * .3], dir: [x, 0, -.2], len: H * .45, r: H * .03, shape: 'box', w: H * .04, d: H * .3});
      add({name: 'wingTip' + s, parent: 'wing' + s, pos: [x * H * .45, 0, -H * .09], dir: [x, 0, -.4], len: H * .4, r: H * .02, shape: 'box', w: H * .03, d: H * .22});
      add({name: 'leg' + s, parent: 'hips', pos: [x * H * .1, -H * .15, H * .2], dir: D, len: H * .5, r: H * .025});
      add({name: 'foot' + s, parent: 'leg' + s, pos: [0, -H * .5, 0], dir: F, len: H * .14, r: H * .02});
    }
    S.face = 'head'; S.upper = ['neck', 'head', 'wingL', 'wingR', 'wingTipL', 'wingTipR']; S.lower = ['hips', 'legL', 'legR'];
    return S;
  }
  if (o.rig === 'serpent') {
    const n = o.segments || 14, seg = (o.length || 3) / n; let prev = null; const chain = [];
    for (let i = 0; i < n; i++) { const nm = 'seg' + i; add({name: nm, parent: prev, pos: prev ? [0, 0, -seg] : [0, H, (o.length || 3) / 2], dir: [0, 0, -1], len: seg * 1.05, r: H * (1 - i / (n * 1.25))}); chain.push(nm); prev = nm; }
    add({name: 'head', parent: 'seg0', pos: [0, 0, H * .3], shape: 'sphere', r: H * 1.15, at: [0, 0, H * .3]});
    S.chains.push(chain); S.face = 'head'; S.upper = chain.slice(0, n >> 1).concat(['head']); S.lower = chain.slice(n >> 1);
    return S;
  }
  if (o.rig === 'tentacle') {
    add({name: 'mantle', pos: [0, H, 0], shape: 'sphere', r: H * .35, at: [0, H * .2, 0]});
    const arms = o.arms || 8, seg = H * .22;
    for (let a = 0; a < arms; a++) { const ang = a / arms * Math.PI * 2, dx = Math.cos(ang), dz = Math.sin(ang); let prev = 'mantle'; const chain = [];
      for (let i = 0; i < 6; i++) { const nm = `arm${a}_${i}`; add({name: nm, parent: prev, pos: i ? [dx * seg * .55, -seg * .8, dz * seg * .55] : [dx * H * .25, -H * .1, dz * H * .25], dir: [dx * .55, -.8, dz * .55], len: seg, r: H * (.08 - i * .011)}); chain.push(nm); prev = nm; }
      S.chains.push(chain); }
    S.face = 'mantle'; return S;
  }
  // humanoid
  const u = H / 8, hs = o.head || 1;
  add({name: 'hips', pos: [0, 4 * u, 0], shape: 'sphere', r: .72 * u * bw, at: [0, .05 * u, 0], depth: .7});
  add({name: 'spine', parent: 'hips', pos: [0, .1 * u, 0], dir: U, len: 1.2 * u, r: .66 * u * bw, depth: .66});
  add({name: 'chest', parent: 'spine', pos: [0, 1.2 * u, 0], dir: U, len: 1.1 * u, r: .76 * u * bw, depth: .62});
  add({name: 'neck', parent: 'chest', pos: [0, 1.1 * u, 0], dir: U, len: .38 * u, r: .22 * u});
  add({name: 'head', parent: 'neck', pos: [0, .38 * u, 0], shape: 'sphere', r: .55 * u * hs, at: [0, .52 * u * hs, 0]});
  for (const [s, x] of [['L', 1], ['R', -1]]) {
    add({name: 'upperArm' + s, parent: 'chest', pos: [x * .95 * u * bw, .9 * u, 0], dir: D, len: 1.45 * u, r: .24 * u * bw});
    add({name: 'lowerArm' + s, parent: 'upperArm' + s, pos: [0, -1.45 * u, 0], dir: D, len: 1.25 * u, r: .2 * u * bw});
    add({name: 'hand' + s, parent: 'lowerArm' + s, pos: [0, -1.25 * u, 0], shape: 'sphere', r: .22 * u, at: [0, -.15 * u, 0]});
    add({name: 'thigh' + s, parent: 'hips', pos: [x * .42 * u * bw, -.15 * u, 0], dir: D, len: 2 * u, r: .32 * u * bw});
    add({name: 'shin' + s, parent: 'thigh' + s, pos: [0, -2 * u, 0], dir: D, len: 1.85 * u, r: .26 * u * bw});
    add({name: 'foot' + s, parent: 'shin' + s, pos: [0, -1.85 * u, 0], dir: F, len: .95 * u, r: .16 * u});
  }
  S.face = 'head';
  S.upper = ['spine', 'chest', 'neck', 'head', 'upperArmL', 'lowerArmL', 'handL', 'upperArmR', 'lowerArmR', 'handR'];
  S.lower = ['hips', 'thighL', 'shinL', 'footL', 'thighR', 'shinR', 'footR'];
  S.wear = {shirt: ['spine', 'chest', 'upperArmL', 'upperArmR'], longsleeve: ['spine', 'chest', 'upperArmL', 'upperArmR', 'lowerArmL', 'lowerArmR'],
    jacket: ['spine', 'chest', 'upperArmL', 'upperArmR', 'lowerArmL', 'lowerArmR'], pants: ['hips', 'thighL', 'thighR', 'shinL', 'shinR'],
    shorts: ['hips', 'thighL', 'thighR'], shoes: ['footL', 'footR'], gloves: ['handL', 'handR'], dress: ['spine', 'chest', 'hips']};
  return S;
}

// one skinned surface from a set of bones (inflate > 1 for clothing)
function skinnedSurface(spec, bones, index, names, inflate, material) {
  const BGU = window.__BGU; const geos = [];
  const Y = new THREE.Vector3(0, 1, 0);
  for (const b of spec.bones) {
    if (!names.includes(b.name) || b.shape === 'none') continue;
    const r = (b.r || 0.1) * inflate, len = b.len || 0;
    let g, along = false;
    if (b.shape === 'sphere' || !len) { g = new THREE.SphereGeometry(r, 24, 16); const at = b.at || [0, 0, 0]; g.translate(at[0], at[1], at[2]); }
    else if (b.shape === 'box') { g = new THREE.BoxGeometry((b.w || r * 2) * inflate, len, (b.d || r * 2) * inflate); g.translate(0, len / 2, 0); along = true; }
    else if (b.shape === 'cone') { g = new THREE.ConeGeometry(r, len, 16); g.translate(0, len / 2, 0); along = true; }
    else { g = new THREE.CapsuleGeometry(r, Math.max(0.001, len - 2 * r), 6, 16); g.translate(0, len / 2, 0); along = true; }
    g = g.index ? g.toNonIndexed() : g;
    const n = g.attributes.position.count, si = new Uint16Array(n * 4), sw = new Float32Array(n * 4);
    const own = index[b.name], par = b.parent != null && index[b.parent] != null ? index[b.parent] : own;
    for (let i = 0; i < n; i++) {
      const t = along ? g.attributes.position.getY(i) / Math.max(1e-6, len) : 1;
      const wp = (along && par !== own && t < 0.22) ? 0.5 * (1 - Math.max(0, t) / 0.22) : 0;   // blend into the parent at the joint
      si[i * 4] = own; si[i * 4 + 1] = par; sw[i * 4] = 1 - wp; sw[i * 4 + 1] = wp;
    }
    if (along) { const d = new THREE.Vector3(...(b.dir || [0, -1, 0])).normalize(); g.applyQuaternion(new THREE.Quaternion().setFromUnitVectors(Y, d)); }
    g.applyMatrix4(bones[b.name].matrixWorld);
    g.setAttribute('skinIndex', new THREE.Uint16BufferAttribute(si, 4)); g.setAttribute('skinWeight', new THREE.Float32BufferAttribute(sw, 4));
    g.deleteAttribute('uv') ; const uv = new Float32Array(n * 2); const p = g.attributes.position;
    for (let i = 0; i < n; i++) { uv[i * 2] = Math.atan2(p.getX(i), p.getZ(i)) / (Math.PI * 2) + .5; uv[i * 2 + 1] = p.getY(i); }
    g.setAttribute('uv', new THREE.Float32BufferAttribute(uv, 2));
    geos.push(g);
  }
  if (!geos.length) return null;
  const merged = BGU.mergeGeometries(geos, false); merged.computeVertexNormals();
  const mesh = new THREE.SkinnedMesh(merged, material); mesh.castShadow = true; mesh.receiveShadow = true;
  return mesh;
}

// ── sculpted surface (default): each bone CHAIN (torso+neck+head, each limb, tail ...) is ONE
// continuous skin - a smooth distance field over its bones, polygonized by marching cubes - so
// elbows, knees and necks have no seams. Chains are kept apart (an arm is never welded to the
// torso it hangs beside) and meet by insertion at shoulders and hips. Weights blend across a
// joint by distance, so the skin bends instead of creasing.
const SCULPT_CELLS = 240000;          // grid points per chain (bounded work per build)
function boneField(b, bones, inflate, inS, inE) {
  const M = bones[b.name].matrixWorld, r = (b.r || 0.1) * inflate, len = b.len || 0;
  if (b.shape === 'sphere' || !len) {
    const c = new THREE.Vector3(...(b.at || [0, 0, 0])).applyMatrix4(M);
    return {r, a: c, b: c, r1: r, kind: 'cap', start: c.clone(), end: c.clone(), depth: b.depth || 1};
  }
  const dir = new THREE.Vector3(...(b.dir || [0, -1, 0])).normalize();
  const a = new THREE.Vector3().applyMatrix4(M), e = dir.clone().multiplyScalar(len).applyMatrix4(M);
  if (b.shape === 'box') {
    const q = new THREE.Quaternion().setFromUnitVectors(new THREE.Vector3(0, 1, 0), dir);
    const L = new THREE.Matrix4().multiplyMatrices(M, new THREE.Matrix4().compose(dir.clone().multiplyScalar(len / 2), q, new THREE.Vector3(1, 1, 1)));
    const half = [(b.w || r * 2) * inflate / 2, len / 2, (b.d || r * 2) * inflate / 2];
    return {kind: 'box', inv: L.clone().invert(), half, rr: Math.min(...half) * .35, r: Math.min(half[0], half[2]), start: a, end: e};
  }
  // ends: at a chain's ends the rounded cap stays INSIDE the bone (as CapsuleGeometry(r, len - 2r));
  // at an inner joint only the thicker side steps back, by the difference in radius, so a thin
  // neck still shows above a wide chest and an elbow stays one continuous tube
  let s0 = b.shape === 'cone' ? 0 : (inS ?? 1) * r, s1 = b.shape === 'cone' ? 0 : (inE ?? 1) * r;
  if (s0 + s1 > len - 1e-4) { const k = (len - 1e-4) / (s0 + s1); s0 *= k; s1 *= k; }
  const a2 = a.clone().lerp(e, s0 / len), e2 = e.clone().lerp(a, s1 / len);
  return {kind: 'cap', a: a2, b: e2, r, r1: b.shape === 'cone' ? r * .12 : r, start: a, end: e, depth: b.depth || 1};
}
const _v = new THREE.Vector3(), _w = new THREE.Vector3();
function fieldAt(f, p) {
  if (f.kind === 'box') {
    _v.copy(p).applyMatrix4(f.inv);
    const qx = Math.abs(_v.x) - f.half[0] + f.rr, qy = Math.abs(_v.y) - f.half[1] + f.rr, qz = Math.abs(_v.z) - f.half[2] + f.rr;
    return Math.hypot(Math.max(qx, 0), Math.max(qy, 0), Math.max(qz, 0)) + Math.min(Math.max(qx, qy, qz), 0) - f.rr;
  }
  _v.subVectors(f.b, f.a); _w.subVectors(p, f.a);
  if (f.depth !== 1) { _w.z /= f.depth; _v.z /= f.depth; }        // a flatter body (front to back)
  const l2 = _v.lengthSq(), t = l2 > 1e-12 ? Math.min(1, Math.max(0, _w.dot(_v) / l2)) : 0;
  return _w.sub(_v.multiplyScalar(t)).length() - (f.r + (f.r1 - f.r) * t);
}
function smin(a, b, k) { const h = Math.max(k - Math.abs(a - b), 0) / k; return Math.min(a, b) - h * h * k * 0.25; }
// a bone continues its parent's chain when it starts where the parent ends (closest child wins)
function boneChains(spec, names) {
  const inSet = new Set(names), kids = {}, chainOf = {}, chains = [];
  const by = Object.fromEntries(spec.bones.map(b => [b.name, b]));
  for (const b of spec.bones) if (inSet.has(b.name) && b.shape !== 'none' && b.parent && inSet.has(b.parent)) (kids[b.parent] = kids[b.parent] || []).push(b);
  const tip = (b) => { const d = b.len && b.shape !== 'sphere' ? b.dir || [0, -1, 0] : [0, 0, 0], n = Math.hypot(...d) || 1, at = b.at || [0, 0, 0];
    return b.len && b.shape !== 'sphere' ? d.map(x => x / n * b.len) : at; };
  const cont = {};
  for (const [p, ks] of Object.entries(kids)) {
    const t = tip(by[p]); let best = null, bd = Infinity;
    for (const k of ks) { const s = k.pos || [0, 0, 0]; const d = Math.hypot(s[0] - t[0], s[1] - t[1], s[2] - t[2]); if (d < bd) { bd = d; best = k.name; } }
    cont[p] = best;
  }
  for (const b of spec.bones) {
    if (!inSet.has(b.name) || b.shape === 'none') continue;
    if (b.parent && cont[b.parent] === b.name && chainOf[b.parent] != null) { chainOf[b.name] = chainOf[b.parent]; chains[chainOf[b.name]].push(b); }
    else { chainOf[b.name] = chains.length; chains.push([b]); }
  }
  return {chains, cont};
}
const _EDGE = [[0, 1], [1, 2], [2, 3], [3, 0], [4, 5], [5, 6], [6, 7], [7, 4], [0, 4], [1, 5], [2, 6], [3, 7]];
const _CORNER = [[0, 0, 0], [1, 0, 0], [1, 1, 0], [0, 1, 0], [0, 0, 1], [1, 0, 1], [1, 1, 1], [0, 1, 1]];
function sculptChain(chain, bones, index, inflate, spec) {
  const MC = window.__MC;
  const fs = chain.map((b, i) => {
    const prev = i && chain[i - 1].name === b.parent ? chain[i - 1] : null, next = chain[i + 1] && chain[i + 1].parent === b.name ? chain[i + 1] : null;
    const r = b.r || .1, step = (o) => o.shape === 'sphere' || !o.len ? 0 : Math.max(0, r - (o.r || .1)) / r;
    // a garment is cut AT the joint (a hem, a cuff): no rounded inset where the body goes on
    const cloth = inflate > 1, cutS = cloth && !prev && b.parent, cutE = cloth && !next && spec.bones.some(c => c.parent === b.name);
    return {b, f: boneField(b, bones, inflate, prev ? (prev.shape === 'sphere' || !prev.len ? 0 : step(prev)) : cutS ? 0 : 1,
      next ? (next.shape === 'sphere' || !next.len ? 0 : step(next)) : cutE ? 0 : 1)};
  });
  const rs = fs.map(x => x.f.r).sort((p, q) => p - q), rmin = Math.max(1e-4, rs[0]);
  // each bone blends into the chain at the width of the thinner of it and its parent, so a thin
  // neck between a wide chest and a head stays a neck
  const rOf = Object.fromEntries(fs.map(x => [x.b.name, x.f.r]));
  fs.forEach(x => { x.k = Math.max(1e-4, 0.45 * Math.min(x.f.r, rOf[x.b.parent] ?? x.f.r)); });
  const k = Math.max(...fs.map(x => x.k));
  const F = (p) => { let d = Infinity; for (const x of fs) d = d === Infinity ? fieldAt(x.f, p) : smin(d, fieldAt(x.f, p), x.k); return d; };
  const lo = new THREE.Vector3(Infinity, Infinity, Infinity), hi = lo.clone().negate();
  for (const {f} of fs) { const pad = (f.kind === 'box' ? Math.max(...f.half) * 1.8 : Math.max(f.r, f.r1)) + k;
    for (const q of [f.start, f.end]) { lo.min(_v.copy(q).subScalar(pad)); hi.max(_v.copy(q).addScalar(pad)); } }
  const size = hi.clone().sub(lo);
  let cell = rmin / 2.2; while ((size.x / cell + 2) * (size.y / cell + 2) * (size.z / cell + 2) > SCULPT_CELLS) cell *= 1.15;
  const nx = Math.ceil(size.x / cell) + 2, ny = Math.ceil(size.y / cell) + 2, nz = Math.ceil(size.z / cell) + 2;
  lo.subScalar(cell);
  const val = new Float32Array(nx * ny * nz), P = new THREE.Vector3();
  const id = (i, j, l) => i + nx * (j + ny * l);
  for (let l = 0; l < nz; l++) for (let j = 0; j < ny; j++) for (let i = 0; i < nx; i++) {
    P.set(lo.x + i * cell, lo.y + j * cell, lo.z + l * cell); val[id(i, j, l)] = F(P); }
  const pos = [], idx = [], seen = new Map();
  const vert = (i, j, l, e) => {
    const [ca, cb] = _EDGE[e], A = _CORNER[ca], B = _CORNER[cb];
    const ia = id(i + A[0], j + A[1], l + A[2]), ib = id(i + B[0], j + B[1], l + B[2]);
    const key = ia < ib ? ia * 8 + (ib - ia === 1 ? 0 : ib - ia === nx ? 1 : 2) : ib * 8 + (ia - ib === 1 ? 0 : ia - ib === nx ? 1 : 2);
    let v = seen.get(key); if (v !== undefined) return v;
    const va = val[ia], vb = val[ib], t = Math.abs(va - vb) > 1e-12 ? va / (va - vb) : .5;
    v = pos.length / 3; seen.set(key, v);
    pos.push(lo.x + (i + A[0] + (B[0] - A[0]) * t) * cell, lo.y + (j + A[1] + (B[1] - A[1]) * t) * cell, lo.z + (l + A[2] + (B[2] - A[2]) * t) * cell);
    return v;
  };
  for (let l = 0; l < nz - 1; l++) for (let j = 0; j < ny - 1; j++) for (let i = 0; i < nx - 1; i++) {
    let ci = 0;
    for (let c = 0; c < 8; c++) { const C = _CORNER[c]; if (val[id(i + C[0], j + C[1], l + C[2])] > 0) ci |= 1 << c; }  // outside corners, three's winding
    if (!MC.edgeTable[ci]) continue;
    for (let t = ci * 16; MC.triTable[t] !== -1; t += 3) idx.push(vert(i, j, l, MC.triTable[t]), vert(i, j, l, MC.triTable[t + 1]), vert(i, j, l, MC.triTable[t + 2]));
  }
  if (!idx.length) return null;
  const n = pos.length / 3, nor = new Float32Array(n * 3), uv = new Float32Array(n * 2), si = new Uint16Array(n * 4), sw = new Float32Array(n * 4);
  const h = cell * .5, Q = new THREE.Vector3();
  for (let v = 0; v < n; v++) {
    P.set(pos[v * 3], pos[v * 3 + 1], pos[v * 3 + 2]);
    const gx = F(Q.set(P.x + h, P.y, P.z)) - F(Q.set(P.x - h, P.y, P.z)), gy = F(Q.set(P.x, P.y + h, P.z)) - F(Q.set(P.x, P.y - h, P.z)),
      gz = F(Q.set(P.x, P.y, P.z + h)) - F(Q.set(P.x, P.y, P.z - h)), gl = Math.hypot(gx, gy, gz) || 1;
    nor[v * 3] = gx / gl; nor[v * 3 + 1] = gy / gl; nor[v * 3 + 2] = gz / gl;
    uv[v * 2] = Math.atan2(P.x, P.z) / (Math.PI * 2) + .5; uv[v * 2 + 1] = P.y;
    let b1 = 0, d1 = Infinity, b2 = 0, d2 = Infinity;           // the two nearest bones of the chain
    for (let q = 0; q < fs.length; q++) { const d = fieldAt(fs[q].f, P); if (d < d1) { b2 = b1; d2 = d1; b1 = q; d1 = d; } else if (d < d2) { b2 = q; d2 = d; } }
    const kk = 0.6 * (fs[b1].f.r + (fs[b2] ? fs[b2].f.r : fs[b1].f.r)) / 2, e = d2 - d1;
    const w2 = fs.length > 1 ? 0.5 * (1 - Math.min(1, Math.max(0, e / kk)) ** 2 * (3 - 2 * Math.min(1, Math.max(0, e / kk)))) : 0;
    si[v * 4] = index[fs[b1].b.name]; si[v * 4 + 1] = index[fs[b2] ? fs[b2].b.name : fs[b1].b.name]; sw[v * 4] = 1 - w2; sw[v * 4 + 1] = w2;
  }
  const g = new THREE.BufferGeometry();
  g.setAttribute('position', new THREE.Float32BufferAttribute(pos, 3)); g.setAttribute('normal', new THREE.BufferAttribute(nor, 3));
  g.setAttribute('uv', new THREE.BufferAttribute(uv, 2)); g.setIndex(idx);
  g.setAttribute('skinIndex', new THREE.Uint16BufferAttribute(si, 4)); g.setAttribute('skinWeight', new THREE.Float32BufferAttribute(sw, 4));
  return g;
}
function sculptedSurface(spec, bones, index, names, inflate, material) {
  const geos = boneChains(spec, names).chains.map(ch => sculptChain(ch, bones, index, inflate, spec)).filter(Boolean);
  if (!geos.length) return null;
  const mesh = new THREE.SkinnedMesh(geos.length > 1 ? window.__BGU.mergeGeometries(geos, false) : geos[0], material);
  mesh.castShadow = true; mesh.receiveShadow = true; return mesh;
}
function creatureSurface(o, ...args) { return (o.surface === 'parts' ? skinnedSurface : sculptedSurface)(...args); }

// face: eyes with lids, pupils, brows and a mouth, driven by expression weights
const EXPRESSIONS = {neutral: {}, smile: {smile: 1}, sad: {smile: -0.8, brow_sad: 1}, surprised: {open: .7, brow_up: 1, wide: 1},
  angry: {smile: -0.4, brow_angry: 1}, talk: {talk: 1}, sleepy: {blink: .7}, wink: {wink: 1}};
function makeFace(head, R, o) {
  const fc = Object.assign({eye: '#1b1d22', white: '#f4f4f0', brow: '#2b2b33', mouth: '#3a1418'}, o.face_colors || {});
  const F = {lids: [], pupils: [], brows: [], group: new THREE.Group()};
  // bold by default (readable in a full-body shot); face_scale up to 2 for wide shots
  const fsc = Math.min(2, Math.max(.5, o.face_scale || 1));
  const er = Math.min(.3, .23 * fsc) * R, sx0 = Math.max(.36 * R, er * 1.2), zf = R * 0.92, ys = R * .15;
  for (const sx of [-1, 1]) {
    const ez = Math.sqrt(Math.max(0, 1 - (sx0 / R) ** 2)) * R - er * .55;     // sit on the head's surface
    const eye = new THREE.Mesh(new THREE.SphereGeometry(er, 16, 12), new THREE.MeshStandardMaterial({color: fc.white, roughness: .3}));
    eye.position.set(sx * sx0, ys, ez); F.group.add(eye);
    const pupil = new THREE.Mesh(new THREE.SphereGeometry(er * .56, 12, 8), new THREE.MeshStandardMaterial({color: fc.eye, roughness: .2}));
    pupil.position.set(0, 0, er * .62); eye.add(pupil); F.pupils.push(pupil);
    const lid = new THREE.Mesh(new THREE.SphereGeometry(er * 1.08, 16, 8, 0, Math.PI * 2, 0, Math.PI / 2), new THREE.MeshStandardMaterial({color: o.face_skin || '#e0b18e', roughness: .6}));
    lid.position.copy(eye.position); lid.scale.y = .05; F.group.add(lid); F.lids.push({lid, sx});
    const brow = new THREE.Mesh(new THREE.BoxGeometry(er * 1.7, R * .085 * fsc, R * .08), new THREE.MeshStandardMaterial({color: fc.brow}));
    brow.position.set(sx * sx0, ys + er + R * .14, ez + er * .5); F.group.add(brow); F.brows.push({brow, sx, y: brow.position.y});
  }
  const arcM = new THREE.MeshStandardMaterial({color: fc.mouth, roughness: .5});
  const mr = Math.min(.42, .27 * fsc) * R, mz = Math.sqrt(Math.max(0, 1 - .1)) * R;
  F.mouth = new THREE.Mesh(new THREE.TorusGeometry(mr, Math.min(.1, .055 * fsc) * R, 8, 24, Math.PI), arcM); F.mouth.position.set(0, -R * .3, mz); F.group.add(F.mouth);
  F.cavity = new THREE.Mesh(new THREE.CircleGeometry(mr * .8, 24), arcM); F.cavity.position.set(0, -R * .36, mz + R * .02); F.group.add(F.cavity);
  head.add(F.group); return F;
}
function applyFace(F, w, t) {
  const blinkAuto = (t % 3.2) < .14 ? 1 : 0;
  const blink = Math.max(w.blink || 0, w.no_auto_blink ? 0 : blinkAuto);
  F.lids.forEach(({lid, sx}) => { const b = sx < 0 && w.wink ? 1 : blink; lid.scale.y = .05 + b * .95 - (w.wide || 0) * .04; });
  const look = w.look || [0, 0]; F.pupils.forEach(p => { const e = p.geometry.parameters.radius; p.position.x = look[0] * e * .7; p.position.y = look[1] * e * .7; });
  F.brows.forEach(({brow, sx, y}) => { const bh = brow.geometry.parameters.width; brow.position.y = y + (w.brow_up || 0) * bh * .35 - (w.brow_angry || 0) * bh * .12;
    brow.rotation.z = sx * ((w.brow_angry || 0) * -.35 + (w.brow_sad || 0) * .35); });
  const s = w.smile || 0; F.mouth.rotation.z = s >= 0 ? Math.PI : 0; F.mouth.scale.set(1, Math.max(.15, Math.abs(s)), 1);
  const open = Math.max(w.open || 0, (w.talk || 0) * (0.5 + 0.5 * Math.sin(t * 18)));
  F.cavity.scale.set(.8, Math.max(.02, open), 1); F.cavity.visible = open > .03;
}

// clips per rig; a clip: degrees per bone at evenly spaced times over its period
function rigClips(o, spec, bones, root) {
  const q = (e) => new THREE.Quaternion().setFromEuler(new THREE.Euler(e[0] * D2R, (e[1] || 0) * D2R, (e[2] || 0) * D2R));
  const make = (name, T, rot, rootY) => {
    const tracks = [];
    for (const [b, keys] of Object.entries(rot)) { if (!bones[b]) continue;
      const times = keys.map((_, i) => keys.length > 1 ? i * T / (keys.length - 1) : 0); const vals = [];
      keys.forEach(e => { const k = q(e); vals.push(k.x, k.y, k.z, k.w); });
      tracks.push(new THREE.QuaternionKeyframeTrack(bones[b].name + '.quaternion', times, vals)); }
    if (rootY) { const b0 = spec.bones[0], base = bones[b0.name].position; const times = rootY.map((_, i) => i * T / (rootY.length - 1));
      const vals = []; rootY.forEach(dy => vals.push(base.x, base.y + dy, base.z)); tracks.push(new THREE.VectorKeyframeTrack(bones[b0.name].name + '.position', times, vals)); }
    return new THREE.AnimationClip(`${o.id}_${name}`, T, tracks);
  };
  const A = (n) => [n, 0, 0], Z = (n) => [0, 0, n], Yr = (n) => [0, n, 0];
  const H = o.height || 1;
  const wave = (chain, amp, T, axis, phase) => { const rot = {}; chain.forEach((b, i) => { const ks = []; for (let k = 0; k <= 8; k++) { const v = amp * Math.sin(k / 8 * Math.PI * 2 + i * (phase ?? .7)); ks.push(axis === 'y' ? Yr(v) : axis === 'z' ? Z(v) : A(v)); } rot[b] = ks; }); return rot; };
  const C = {};
  const rig = o.rig || 'humanoid';
  if (rig === 'humanoid') {
    C.idle = make('idle', 3, {chest: [A(0), A(2), A(0)], upperArmL: [Z(6), Z(9), Z(6)], upperArmR: [Z(-6), Z(-9), Z(-6)], head: [Yr(0), Yr(5), Yr(0)]});
    C.walk = make('walk', 1, {thighL: [A(-25), A(25), A(-25)], thighR: [A(25), A(-25), A(25)], shinL: [A(10), A(40), A(10)], shinR: [A(40), A(10), A(40)],
      upperArmL: [A(25), A(-25), A(25)], upperArmR: [A(-25), A(25), A(-25)], lowerArmL: [A(-15), A(-15), A(-15)], lowerArmR: [A(-15), A(-15), A(-15)]}, [0, H * .012, 0, H * .012, 0]);
    C.run = make('run', .6, {chest: [A(10), A(10), A(10)], thighL: [A(-45), A(40), A(-45)], thighR: [A(40), A(-45), A(40)], shinL: [A(20), A(80), A(20)], shinR: [A(80), A(20), A(80)],
      upperArmL: [A(45), A(-45), A(45)], upperArmR: [A(-45), A(45), A(-45)], lowerArmL: [A(-70), A(-70), A(-70)], lowerArmR: [A(-70), A(-70), A(-70)]}, [0, H * .03, 0, H * .03, 0]);
    C.wave = make('wave', 1.2, {upperArmR: [Z(-160), Z(-160), Z(-160)], lowerArmR: [Z(-25), Z(25), Z(-25)], head: [Z(0), Z(5), Z(0)]});
    C.point = make('point', 2, {upperArmR: [A(-85), A(-88), A(-85)], chest: [Yr(-12), Yr(-12), Yr(-12)], head: [Yr(-15), Yr(-15), Yr(-15)]});
    C.talk = make('talk', 2, {head: [A(0), A(6), A(-3), A(0)], upperArmR: [A(-30), A(-45), A(-30), A(-30)], lowerArmR: [A(-40), A(-65), A(-40), A(-40)]});
    C.cheer = make('cheer', 1, {upperArmL: [Z(150), Z(165), Z(150)], upperArmR: [Z(-150), Z(-165), Z(-150)]}, [0, H * .04, 0]);
    C.sit = make('sit', 1, {thighL: [A(-90), A(-90)], thighR: [A(-90), A(-90)], shinL: [A(90), A(90)], shinR: [A(90), A(90)]}, [-H * .23, -H * .23]);
  } else if (rig === 'quadruped') {
    C.idle = make('idle', 3, Object.assign({neck: [A(0), A(-4), A(0)], head: [Yr(0), Yr(8), Yr(0)]}, wave(spec.chains[0] || [], 10, 3, 'y')));
    C.walk = make('walk', 1, {frontLegL: [A(-22), A(22), A(-22)], backLegR: [A(-22), A(22), A(-22)], frontLegR: [A(22), A(-22), A(22)], backLegL: [A(22), A(-22), A(22)],
      frontShinL: [A(0), A(25), A(0)], frontShinR: [A(25), A(0), A(25)], backShinL: [A(25), A(0), A(25)], backShinR: [A(0), A(25), A(0)], neck: [A(0), A(-5), A(0)]});
    C.run = make('run', .5, {frontLegL: [A(-40), A(40), A(-40)], frontLegR: [A(-35), A(45), A(-35)], backLegL: [A(40), A(-40), A(40)], backLegR: [A(45), A(-35), A(45)], chest: [A(-5), A(5), A(-5)]}, [0, H * .08, 0]);
    C.sit = make('sit', 1, {backLegL: [A(-75), A(-75)], backLegR: [A(-75), A(-75)], backShinL: [A(80), A(80)], backShinR: [A(80), A(80)], hips: [A(30), A(30)]}, [-H * .3, -H * .3]);
    C.wag = make('wag', .5, wave(spec.chains[0] || [], 25, .5, 'y', .9));
  } else if (rig === 'bird') {
    C.idle = make('idle', 2, {neck: [A(0), A(-8), A(0)], head: [Yr(0), Yr(20), Yr(-10), Yr(0)]});
    C.fly = make('fly', .5, {wingL: [Z(-35), Z(40), Z(-35)], wingR: [Z(35), Z(-40), Z(35)], wingTipL: [Z(-20), Z(25), Z(-20)], wingTipR: [Z(20), Z(-25), Z(20)], legL: [A(-60), A(-60), A(-60)], legR: [A(-60), A(-60), A(-60)]}, [0, H * .15, 0]);
    C.walk = make('walk', .6, {legL: [A(-25), A(25), A(-25)], legR: [A(25), A(-25), A(25)], neck: [A(10), A(-10), A(10)]});
    C.peck = make('peck', 1, {neck: [A(0), A(55), A(0), A(0)], head: [A(0), A(25), A(0), A(0)]});
  } else if (rig === 'serpent') {
    C.slither = make('slither', 1.6, wave(spec.chains[0] || [], 14, 1.6, 'y', .6));
    C.idle = make('idle', 3, wave(spec.chains[0] || [], 4, 3, 'y', .4));
    C.strike = make('strike', 1.2, {seg0: [A(0), A(-35), A(10), A(0)], seg1: [A(0), A(-20), A(5), A(0)], seg2: [A(0), A(-10), A(0), A(0)]});
  } else if (rig === 'tentacle') {
    const all = {}; spec.chains.forEach((ch, i) => Object.assign(all, wave(ch, 14, 2, i % 2 ? 'x' : 'z', .8)));
    C.idle = make('idle', 2, all);
    const swim = {}; spec.chains.forEach(ch => ch.forEach((b, i) => { swim[b] = [A(0), A(-25 + i * 4), A(0)]; }));
    C.swim = make('swim', 1, swim, [0, H * .15, 0]);
  }
  for (const [name, def] of Object.entries(o.clips_def || {})) C[name] = make(name, def.T || def.seconds || 1, def.bones || {}, def.rootY);
  if (!Object.keys(C).length && spec.bones.length) C.idle = make('idle', 2, {[spec.bones[0].name]: [A(0), A(3), A(0)]});
  return C;
}
function maskClip(clip, names, bones) {
  const keep = new Set(names.map(n => bones[n] && bones[n].name).filter(Boolean));
  return new THREE.AnimationClip(clip.name + '_masked', clip.duration, clip.tracks.filter(t => keep.has(t.name.split('.')[0])));
}
const MIXAMO = {hips: 'Hips', spine: 'Spine', chest: 'Spine2', neck: 'Neck', head: 'Head',
  upperArmL: 'LeftArm', lowerArmL: 'LeftForeArm', handL: 'LeftHand', upperArmR: 'RightArm', lowerArmR: 'RightForeArm', handR: 'RightHand',
  thighL: 'LeftUpLeg', shinL: 'LeftLeg', footL: 'LeftFoot', thighR: 'RightUpLeg', shinR: 'RightLeg', footR: 'RightFoot'};
function retargetNames(spec, o, srcBones) {   // our bone name -> source node name
  const have = new Set(srcBones.map(b => b.name)); const out = {};
  for (const b of spec.bones) {
    const want = (o.retarget && o.retarget.map && o.retarget.map[b.name]) || MIXAMO[b.name];
    const cands = [want, want && 'mixamorig:' + want, want && 'mixamorig' + want, want && 'mixamorig_' + want].filter(Boolean)
      .concat(srcBones.map(s => s.name).filter(n => n.endsWith('_' + b.name)));
    const hit = cands.find(c => have.has(c)); if (hit) out[b.name] = hit;
  }
  return out;
}
function buildCreature(o) {
  const spec = rigSpec(o); const root = new THREE.Group(); root.name = o.id;
  const bones = {}, list = [], index = {};
  spec.bones.forEach((b, i) => { const bone = new THREE.Bone(); bone.name = `${o.id}_${b.name}`; bone.position.set(...(b.pos || [0, 0, 0]));
    (b.parent && bones[b.parent] ? bones[b.parent] : root).add(bone); bones[b.name] = bone; list.push(bone); index[b.name] = i; });
  root.updateMatrixWorld(true);
  const skeleton = new THREE.Skeleton(list);
  const skin = o.skin || {};
  const body = creatureSurface(o, spec, bones, index, spec.bones.map(b => b.name), 1, surface(skin, skin.color || ({humanoid: '#e0b18e'})[o.rig || 'humanoid'] || '#8a8f99'));
  const meshes = [];
  if (body) { root.add(body); body.bind(skeleton, new THREE.Matrix4()); meshes.push(body); }
  for (const c of (o.clothes || [])) {
    const type = c.type || 'shirt'; const names = c.bones || spec.wear[type] || [];
    const inflate = ({jacket: 1.22, coat: 1.25, gloves: 1.1, shoes: 1.15})[type] || 1.12;
    const m = creatureSurface(o, spec, bones, index, names, inflate, surface(c, c.color || '#4a5568'));
    if (m) { m.name = `${o.id}_${type}`; root.add(m); m.bind(skeleton, new THREE.Matrix4()); meshes.push(m); }
    if (type === 'skirt' || type === 'dress') { const hb = spec.bones.find(b => b.name === 'hips'); if (hb) {
      const r = hb.r || .2; const g = new THREE.CylinderGeometry(r * 1.1, r * (type === 'dress' ? 2.2 : 1.8), r * (type === 'dress' ? 3.4 : 2.2), 32, 1, true);
      const sk = new THREE.Mesh(g, surface(c, c.color)); sk.position.y = -r * (type === 'dress' ? 1.6 : 1.0); bones.hips.add(sk); sk.castShadow = true; } }
    if (type === 'hat' && bones.head) { const hb = spec.bones.find(b => b.name === 'head'); const R = hb.r || .1; const at = hb.at || [0, 0, 0];
      const crown = new THREE.Mesh(new THREE.CylinderGeometry(R * .8, R * .85, R * .7, 24), surface(c, c.color)); crown.position.set(at[0], at[1] + R * .85, at[2]);
      const brim = new THREE.Mesh(new THREE.CylinderGeometry(R * 1.35, R * 1.35, R * .06, 32), surface(c, c.color)); brim.position.set(at[0], at[1] + R * .55, at[2]);
      bones.head.add(crown, brim); }
    if (type === 'glasses' && bones.head) { const hb = spec.bones.find(b => b.name === 'head'); const R = hb.r || .1; const at = hb.at || [0, 0, 0];
      for (const sx of [-1, 1]) { const lens = new THREE.Mesh(new THREE.TorusGeometry(R * .22, R * .03, 8, 24), surface(c, c.color || '#111111'));
        lens.position.set(at[0] + sx * R * .36, at[1] + R * .15, at[2] + R * .95); bones.head.add(lens); } }
    if (type === 'cape' && bones.chest) { const cb = spec.bones.find(b => b.name === 'chest'); const R = cb.r || .2;
      const cape = new THREE.Mesh(new THREE.PlaneGeometry(R * 2.4, R * 5, 4, 8), surface(c, c.color)); cape.position.set(0, -R * 1.2, -R * .9); cape.rotation.x = .08; bones.chest.add(cape); }
  }
  let face = null;
  if (spec.face && bones[spec.face] && o.face !== false) {
    const hb = spec.bones.find(b => b.name === spec.face); const g = new THREE.Group(); const at = hb.at || [0, 0, 0]; g.position.set(...at);
    if (o.rig === 'quadruped' || o.rig === 'bird') g.rotation.x = 0; bones[spec.face].add(g);
    face = makeFace(g, hb.r || .1, Object.assign({face_skin: skin.color}, o));
  }
  const clips = rigClips(o, spec, bones, root);
  return {root, spec, bones, clips, skeleton, meshes, face};
}

const mixers = [];
const creatures = [];
window.__CLIPS = [];
// Retargeting a clip from another skeleton (Mixamo: T-pose, centimetres, its own bone axes) onto
// ours: per bone, the world rotation the source made SINCE ITS REST is applied after aligning our
// rest bone direction with the source's (Q_align), so the bone POINTS where the source bone
// points; the root moves by the source's root motion scaled by hip height. Bones without a match
// keep their rest pose. Copying world rotations instead (SkeletonUtils.retargetClip) only works
// between rigs with the same rest pose and axes.
function retargeted(o, cr) {
  const src = (window.__LOADED || {})[o.id + '__src']; if (!src) return null;
  const pick = o.retarget.clip; const clip = typeof pick === 'number' ? src.clips[pick] : (src.clips.find(c => c.name === pick) || src.clips[0]);
  if (!clip) return null;
  const sb = {}; let sk = null;
  src.obj.traverse(c => { sb[c.name] = sb[c.name] || c; if (!sk && c.isSkinnedMesh) sk = c; });
  const names = retargetNames(cr.spec, o, Object.values(sb));      // our bone -> source node name
  if (!Object.keys(names).length) return null;
  if (sk) sk.skeleton.pose();
  src.obj.updateMatrixWorld(true); cr.root.updateMatrixWorld(true);
  const wq = (n) => n.getWorldQuaternion(new THREE.Quaternion()), wp = (n) => n.getWorldPosition(new THREE.Vector3());
  const rest = {}, spec = cr.spec, cont = boneChains(spec, spec.bones.map(b => b.name)).cont;
  for (const b of spec.bones) {
    const tb = cr.bones[b.name], sn = names[b.name];
    const r = rest[b.name] = {tq: wq(tb), local: tb.quaternion.clone(), align: null};
    if (!sn) continue;
    r.sq = wq(sb[sn]);
    const kid = spec.bones.find(c => c.name === cont[b.name] && names[c.name]) || spec.bones.find(c => c.parent === b.name && names[c.name]);
    if (kid) {
      const td = wp(cr.bones[kid.name]).sub(wp(tb)), sd = wp(sb[names[kid.name]]).sub(wp(sb[sn]));
      if (td.lengthSq() > 1e-12 && sd.lengthSq() > 1e-12) r.align = new THREE.Quaternion().setFromUnitVectors(td.normalize(), sd.normalize());
    }
  }
  for (const b of spec.bones) if (rest[b.name].sq && !rest[b.name].align) rest[b.name].align = (b.parent && rest[b.parent] && rest[b.parent].align) ? rest[b.parent].align.clone() : new THREE.Quaternion();
  const root = spec.bones[0], rootSrc = names[root.name] && sb[names[root.name]];
  const sRoot0 = rootSrc ? wp(rootSrc) : null, tRoot0 = cr.bones[root.name].position.clone();
  const ratio = rootSrc ? Math.abs(tRoot0.y) / Math.max(1e-6, Math.abs(sRoot0.y)) : 1;
  const mixer = new THREE.AnimationMixer(src.obj); const act = mixer.clipAction(clip); act.setLoop(THREE.LoopOnce, 1); act.clampWhenFinished = true; act.play();   // the last frame is the last pose, not a wrap to 0
  const fps = 30, N = Math.max(2, Math.ceil(clip.duration * fps) + 1), times = [];
  const qv = Object.fromEntries(spec.bones.map(b => [b.name, []])), pv = [], prev = {};
  for (let f = 0; f < N; f++) {
    const t = Math.min(clip.duration, f / fps); times.push(t); mixer.setTime(t); src.obj.updateMatrixWorld(true);
    const world = {};
    for (const b of spec.bones) {
      const r = rest[b.name], pw = b.parent && world[b.parent] ? world[b.parent] : new THREE.Quaternion();
      let w;
      if (r.sq) { const delta = wq(sb[names[b.name]]).multiply(r.sq.clone().invert()); w = delta.multiply(r.align).multiply(r.tq); }
      else w = pw.clone().multiply(r.local);
      world[b.name] = w;
      const l = pw.clone().invert().multiply(w).normalize();
      if (prev[b.name] && prev[b.name].dot(l) < 0) l.set(-l.x, -l.y, -l.z, -l.w);       // no sign flips between frames
      prev[b.name] = l; qv[b.name].push(l.x, l.y, l.z, l.w);
    }
    if (rootSrc) { const d = wp(rootSrc).sub(sRoot0).multiplyScalar(ratio); pv.push(tRoot0.x + d.x, tRoot0.y + d.y, tRoot0.z + d.z); }
  }
  mixer.stopAllAction();
  const tracks = spec.bones.map(b =>
    new THREE.QuaternionKeyframeTrack(cr.bones[b.name].name + '.quaternion', times, qv[b.name]));
  if (rootSrc) tracks.push(new THREE.VectorKeyframeTrack(cr.bones[root.name].name + '.position', times, pv));
  return new THREE.AnimationClip(`${o.id}_retarget`, clip.duration, tracks);
}
// ── characters: a bone skeleton (THREE.Bone) with parts on the bones, and clips ──
function makeCharacter(o) {
  const H = o.height || 1.8, u = H / 8;
  const bw = ({slim: 0.85, regular: 1, strong: 1.25})[o.build || 'regular'] || 1;
  const hs = o.head || 1;
  const C = Object.assign({skin: '#e0b18e', hair: '#2b2b33', shirt: '#6ee7b7', pants: '#2a3348', shoes: '#15171c'}, o.colors || {});
  const mat = (c, r) => new THREE.MeshStandardMaterial({color: c, roughness: r ?? 0.6});
  const root = new THREE.Group(); root.name = o.id;
  const bone = (name, parent, x, y) => { const b = new THREE.Bone(); b.name = `${o.id}_${name}`; b.position.set(x, y, 0); (parent || root).add(b); return b; };
  const limb = (b, len, r, color) => { const m = new THREE.Mesh(new THREE.CapsuleGeometry(r, Math.max(0.01, len - 2 * r), 6, 16), mat(color)); m.position.y = -len / 2; b.add(m); return m; };
  const B = {};
  B.hips = bone('hips', null, 0, 4 * u);
  B.spine = bone('spine', B.hips, 0, 0.15 * u); B.chest = bone('chest', B.spine, 0, 1.1 * u);
  B.neck = bone('neck', B.chest, 0, 1.25 * u); B.head = bone('head', B.neck, 0, 0.3 * u);
  const pelvis = new THREE.Mesh(new THREE.BoxGeometry(1.5 * u * bw, 0.9 * u, 0.85 * u), mat(C.pants)); pelvis.position.y = -0.1 * u; B.hips.add(pelvis);
  const torso = new THREE.Mesh(new THREE.CapsuleGeometry(0.75 * u * bw, 1.2 * u, 6, 16), mat(C.shirt)); torso.scale.z = 0.62; torso.position.y = 0.95 * u; B.spine.add(torso);
  const neckM = new THREE.Mesh(new THREE.CylinderGeometry(0.2 * u, 0.22 * u, 0.4 * u, 16), mat(C.skin)); neckM.position.y = 0.1 * u; B.neck.add(neckM);
  const headM = new THREE.Mesh(new THREE.SphereGeometry(0.5 * u * hs, 32, 24), mat(C.skin, 0.5)); headM.scale.set(0.9, 1.05, 0.95); headM.position.y = 0.55 * u * hs; B.head.add(headM);
  for (const sx of [-1, 1]) { const eye = new THREE.Mesh(new THREE.SphereGeometry(0.06 * u * hs, 12, 8), mat('#111318', 0.3)); eye.position.set(sx * 0.17 * u * hs, 0.62 * u * hs, 0.44 * u * hs); B.head.add(eye); }
  if ((o.hair || 'short') !== 'none') {
    const cap = new THREE.Mesh(new THREE.SphereGeometry(0.53 * u * hs, 32, 16, 0, Math.PI * 2, 0, Math.PI * (o.hair === 'long' ? 0.62 : 0.48)), mat(C.hair, 0.8));
    cap.position.y = 0.6 * u * hs; cap.rotation.x = -0.25; B.head.add(cap);
    if (o.hair === 'long') { const back = new THREE.Mesh(new THREE.CapsuleGeometry(0.4 * u * hs, 0.9 * u, 6, 12), mat(C.hair, 0.8)); back.position.set(0, 0.1 * u, -0.28 * u * hs); B.head.add(back); }
    if (o.hair === 'bun') { const bun = new THREE.Mesh(new THREE.SphereGeometry(0.22 * u * hs, 16, 12), mat(C.hair, 0.8)); bun.position.set(0, 1.08 * u * hs, -0.25 * u * hs); B.head.add(bun); }
  }
  for (const [side, sx] of [['L', 1], ['R', -1]]) {
    B['upperArm' + side] = bone('upperArm' + side, B.chest, sx * 0.95 * u * bw, 1.0 * u);
    B['lowerArm' + side] = bone('lowerArm' + side, B['upperArm' + side], 0, -1.45 * u);
    B['hand' + side] = bone('hand' + side, B['lowerArm' + side], 0, -1.25 * u);
    limb(B['upperArm' + side], 1.45 * u, 0.24 * u * bw, C.shirt); limb(B['lowerArm' + side], 1.25 * u, 0.2 * u * bw, C.skin);
    const hand = new THREE.Mesh(new THREE.SphereGeometry(0.22 * u, 16, 12), mat(C.skin)); hand.position.y = -0.18 * u; B['hand' + side].add(hand);
    B['thigh' + side] = bone('thigh' + side, B.hips, sx * 0.42 * u * bw, -0.15 * u);
    B['shin' + side] = bone('shin' + side, B['thigh' + side], 0, -2.0 * u);
    B['foot' + side] = bone('foot' + side, B['shin' + side], 0, -1.85 * u);
    limb(B['thigh' + side], 2.0 * u, 0.32 * u * bw, C.pants); limb(B['shin' + side], 1.85 * u, 0.26 * u * bw, C.pants);
    const foot = new THREE.Mesh(new THREE.BoxGeometry(0.42 * u, 0.3 * u, 0.95 * u), mat(C.shoes, 0.5)); foot.position.set(0, -0.12 * u, 0.25 * u); B['foot' + side].add(foot);
  }
  // clips: degrees per bone at evenly spaced times over one period; QuaternionKeyframeTracks
  const q = (e) => new THREE.Quaternion().setFromEuler(new THREE.Euler(e[0] * D2R, (e[1] || 0) * D2R, (e[2] || 0) * D2R));
  const clip = (name, T, rot, hipsY) => {
    const tracks = [];
    for (const [b, keys] of Object.entries(rot)) {
      const times = keys.map((_, i) => keys.length > 1 ? i * T / (keys.length - 1) : 0);
      const vals = []; keys.forEach(e => { const k = q(e); vals.push(k.x, k.y, k.z, k.w); });
      tracks.push(new THREE.QuaternionKeyframeTrack(B[b].name + '.quaternion', times, vals));
    }
    if (hipsY) { const times = hipsY.map((_, i) => i * T / (hipsY.length - 1));
      const vals = []; hipsY.forEach(dy => vals.push(0, 4 * u + dy * u, 0));
      tracks.push(new THREE.VectorKeyframeTrack(B.hips.name + '.position', times, vals)); }
    return new THREE.AnimationClip(`${o.id}_${name}`, T, tracks);
  };
  const A = (n) => [n, 0, 0];
  const clips = {
    idle: clip('idle', 3, {chest: [A(0), A(2), A(0)], upperArmL: [[0, 0, 6], [0, 0, 9], [0, 0, 6]], upperArmR: [[0, 0, -6], [0, 0, -9], [0, 0, -6]], head: [[0, 0, 0], [0, 5, 0], [0, 0, 0]]}),
    walk: clip('walk', 1, {thighL: [A(-25), A(25), A(-25)], thighR: [A(25), A(-25), A(25)], shinL: [A(10), A(40), A(10)], shinR: [A(40), A(10), A(40)],
      upperArmL: [A(25), A(-25), A(25)], upperArmR: [A(-25), A(25), A(-25)], lowerArmL: [A(-15), A(-15), A(-15)], lowerArmR: [A(-15), A(-15), A(-15)]}, [0, 0.1, 0, 0.1, 0]),
    run: clip('run', 0.6, {chest: [A(10), A(10), A(10)], thighL: [A(-45), A(40), A(-45)], thighR: [A(40), A(-45), A(40)], shinL: [A(20), A(80), A(20)], shinR: [A(80), A(20), A(80)],
      upperArmL: [A(45), A(-45), A(45)], upperArmR: [A(-45), A(45), A(-45)], lowerArmL: [A(-70), A(-70), A(-70)], lowerArmR: [A(-70), A(-70), A(-70)]}, [0, 0.25, 0, 0.25, 0]),
    wave: clip('wave', 1.2, {upperArmR: [[0, 0, -160], [0, 0, -160], [0, 0, -160]], lowerArmR: [[0, 0, -25], [0, 0, 25], [0, 0, -25]], head: [[0, 0, 0], [0, 0, 5], [0, 0, 0]]}),
    point: clip('point', 2, {upperArmR: [A(-85), A(-88), A(-85)], lowerArmR: [A(0), A(0), A(0)], chest: [[0, -12, 0], [0, -12, 0], [0, -12, 0]], head: [[0, -15, 0], [0, -15, 0], [0, -15, 0]]}),
    talk: clip('talk', 2, {head: [A(0), A(6), A(-3), A(0)], upperArmR: [A(-30), A(-45), A(-30), A(-30)], lowerArmR: [A(-40), A(-65), A(-40), A(-40)], upperArmL: [A(-10), A(-15), A(-20), A(-10)], lowerArmL: [A(-30), A(-35), A(-50), A(-30)]}),
    cheer: clip('cheer', 1, {upperArmL: [[0, 0, 150], [0, 0, 165], [0, 0, 150]], upperArmR: [[0, 0, -150], [0, 0, -165], [0, 0, -150]], lowerArmL: [[0, 0, 10], [0, 0, 20], [0, 0, 10]], lowerArmR: [[0, 0, -10], [0, 0, -20], [0, 0, -10]]}, [0, 0.35, 0]),
    sit: clip('sit', 1, {thighL: [A(-90), A(-90)], thighR: [A(-90), A(-90)], shinL: [A(90), A(90)], shinR: [A(90), A(90)]}, [-1.9, -1.9]),
  };
  return {root, clips, bones: B};
}
for (const o of P.objects || []) {
  if (o.shape === 'creature') {
    const cr = buildCreature(o); nodes[o.id] = cr.root; creatures.push({o, cr});
    const mixer = new THREE.AnimationMixer(cr.root); const acts = {};
    const layers = (o.clips && o.clips.length) ? o.clips : [{clip: o.retarget ? 'retarget' : (o.clip || Object.keys(cr.clips)[0]), weight: 1}];
    for (const L of layers) {
      let clip = L.clip === 'retarget' ? retargeted(o, cr) : cr.clips[L.clip];
      if (!clip) continue;
      if (L.mask) clip = maskClip(clip, Array.isArray(L.mask) ? L.mask : (cr.spec[L.mask] || []), cr.bones);
      const a = mixer.clipAction(clip); a.play(); a.setEffectiveWeight(L.weight ?? 1); acts[L.clip] = a; window.__CLIPS.push(clip);
    }
    mixers.push({mixer, o, acts});
    continue;
  }
  if (o.shape === 'character') {
    const ch = makeCharacter(o);
    nodes[o.id] = ch.root;
    ch.root.traverse(c => { if (c.isMesh) { c.castShadow = true; c.receiveShadow = true; } });
    const mixer = new THREE.AnimationMixer(ch.root);
    const chosen = ch.clips[o.clip || 'idle'] || ch.clips.idle;
    mixer.clipAction(chosen).play();
    mixers.push({mixer, o});
    window.__CLIPS.push(chosen);
    continue;
  }
  if (o.shape === 'model') {
    const m = (window.__LOADED || {})[o.id];
    if (!m) { nodes[o.id] = new THREE.Group(); continue; }
    const node = m.obj;
    if (o.fit) {   // scale the model so its largest side is `fit` units, standing on y = 0
      const box = new THREE.Box3().setFromObject(node), size = box.getSize(new THREE.Vector3());
      const k = o.fit / Math.max(1e-6, size.x, size.y, size.z); node.scale.multiplyScalar(k);
      const b2 = new THREE.Box3().setFromObject(node), c = b2.getCenter(new THREE.Vector3());
      const inner = new THREE.Group(); node.position.sub(new THREE.Vector3(c.x, b2.min.y, c.z)); inner.add(node);
      nodes[o.id] = inner;
    } else nodes[o.id] = node;
    const coat = dressed(o) ? recipe(o.material, THREE.DoubleSide) : null;
    nodes[o.id].traverse(c => { if (c.isMesh) { c.castShadow = true; c.receiveShadow = true; if (coat) c.material = coat; } });
    if (m.clips && m.clips.length) {
      const mixer = new THREE.AnimationMixer(node);
      const pick = typeof o.clip === 'number' ? m.clips[o.clip] : (m.clips.find(c => c.name === o.clip) || m.clips[0]);
      mixer.clipAction(pick).play();
      mixers.push({mixer, o});
    }
    continue;
  }
  if (o.shape === 'vessel') {
    nodes[o.id] = vessel(o);
    continue;
  }
  let tex = null, aspect = null;
  if (o.shape === 'text') [tex, aspect] = panel(o.text || '', o.font_px || 96);
  if (o.image && window.__pictures.has(o.image)) {
    tex = new THREE.Texture(window.__pictures.get(o.image));
    tex.needsUpdate = true; tex.colorSpace = THREE.SRGBColorSpace;
  }
  const geo = (o.shape === 'text' && !o.size) ? new THREE.PlaneGeometry(aspect * (o.height || 0.6), o.height || 0.6) : geometry(o);
  if (o.bulge || o.taper !== undefined) reshape(geo, o);
  if (!tex && dressed(o)) metric(geo, o.scale);
  const mat = material(o, tex);
  // Data textures stay linear. Color conversion would bend even a neutral normal.
  for (const [key, channel] of [['normal_map','normalMap'],['roughness_map','roughnessMap']]) {
    if (!o[key]) continue;
    const data = new THREE.Texture(window.__pictures.get(o[key]));
    data.needsUpdate = true;
    mat[channel] = data;
    if (channel === 'normalMap') mat.normalScale.setScalar(o.normal_strength ?? 1);
    else mat.roughness = o.material?.roughness ?? 1;
  }
  if (o.detail_repeat) surfaceDetail(mat,o);
  if (o.material?.fade) { fadeColours(geo, o.material.fade); mat.vertexColors = true; mat.color.set('#ffffff'); }
  if (o.sides && o.sides <= 12) { mat.flatShading = true; }
  let mesh;
  if (o.copies) {
    mesh = new THREE.InstancedMesh(geo, mat, o.copies.length);
    const at = new THREE.Object3D();
    o.copies.forEach(([x, y, z, turn = 0, k = 1], i) => { at.position.set(x, y, z); at.rotation.set(0, turn * D2R, 0); at.scale.setScalar(k); at.updateMatrix(); mesh.setMatrixAt(i, at.matrix); });
    mesh.computeBoundingSphere();
  } else mesh = new THREE.Mesh(geo, mat);
  mesh.castShadow = true; mesh.receiveShadow = true;
  nodes[o.id] = mesh;
}
// Evaluate in body space at t=0, before attachment, lighting and export.
async function cutBodies(objects) {
  const cutters = new Set(objects.flatMap(o => (o.cut || []).map(c => c.by)));
  if (!cutters.size) return;
  const {default: load} = await import('https://iris.local/manifold.js');
  const api = await load();
  api.setup();
  const specs = new Map(objects.map(o => [o.id, o]));
  function pose(o) {
    const n = new THREE.Object3D();
    transformAt(o, n, 0); n.updateMatrix();
    if (!n.matrix.determinant()) throw Error(o.id + ': a closed body needs nonzero scale');
    return n.matrix;
  }
  function solid(g, id) {
    const {position:p, normal:n, uv} = g.attributes;
    if (p.count > 300000) throw Error(id + ': simplify this shape before cutting');
    const v = new Float32Array(p.count * 8);
    for (let i=0; i<p.count; ++i) {
      const j=i*8;
      v[j]=p.getX(i); v[j+1]=p.getY(i); v[j+2]=p.getZ(i);
      v[j+3]=n.getX(i); v[j+4]=n.getY(i); v[j+5]=n.getZ(i);
      if (uv) { v[j+6]=uv.getX(i); v[j+7]=uv.getY(i); }
    }
    const triVerts = g.index ? new Uint32Array(g.index.array) : Uint32Array.from({length:p.count}, (_,i)=>i);
    const mesh = new api.Mesh({numProp:8, vertProperties:v, triVerts});
    mesh.merge(); // weld UV seams without losing texture coordinates
    try { return new api.Manifold(mesh); }
    catch { throw Error(id + ': open or invalid mesh. Close the ends or use a solid box or extrude.'); }
  }
  for (const o of objects) {
    if (!o.cut) continue;
    const inv = pose(o).invert(), body = nodes[o.id];
    let result = solid(body.geometry, o.id);
    try {
      for (const c of o.cut) {
        const g = nodes[c.by].geometry.clone();
        const m = inv.clone().multiply(pose(specs.get(c.by)));
        g.applyMatrix4(m);
        if (m.determinant() < 0) {
          if (!g.index) g.setIndex(Array.from({length:g.attributes.position.count}, (_,i)=>i));
          const a = g.index.array;
          for (let i=0; i<a.length; i+=3) [a[i],a[i+1]]=[a[i+1],a[i]];
        }
        const tool = solid(g, c.by);
        try {
          const next = c.op === 'join' ? result.add(tool) : c.op === 'subtract' ? result.subtract(tool) : result.intersect(tool);
          result.delete(); result = next;
          if (result.status() !== 'NoError' || result.isEmpty() || result.volume() <= 0)
            throw Error(o.id + ': cut by ' + c.by + ' leaves no closed volume. Move or resize the cutter.');
          if (result.numTri() > 300000) throw Error(o.id + ': simplify the cutters (over 300000 triangles)');
        } finally { tool.delete(); }
      }
      const mesh = result.getMesh(0), v = mesh.vertProperties, count = v.length/8;
      const geo = new THREE.BufferGeometry();
      for (const [name, offset, width] of [['position',0,3],['normal',3,3],['uv',6,2]]) {
        const a = new Float32Array(count*width);
        for (let i=0; i<count; ++i) for (let k=0; k<width; ++k) a[i*width+k]=v[i*8+offset+k];
        geo.setAttribute(name, new THREE.BufferAttribute(a,width));
      }
      geo.setIndex(new THREE.BufferAttribute(mesh.triVerts,1));
      if (o.material?.fade) fadeColours(geo, o.material.fade);
      body.geometry.dispose(); body.geometry = geo;
    } finally { result.delete(); }
  }
  P.objects = objects.filter(o => !cutters.has(o.id));
}
try { await cutBodies(P.objects || []); }
catch (err) { window.__sceneError = 'Cut: ' + err.message; window.__sceneReady = true; throw err; }
// The studio replays the editable strokes on the base GLB with this same module.
if (!P.__plateInspection && P.objects?.some(o=>o.strokes?.length)) {
  try {
    const {sculpt} = await import('https://iris.local/sculpt.js');
    for (const o of P.objects) if (o.strokes?.length) sculpt(THREE,nodes[o.id].geometry,o.strokes);
  } catch(err) {window.__sceneError='Sculpt: '+err.message;window.__sceneReady=true;throw err;}
}
for (const o of P.objects || []) (o.parent ? nodes[o.parent] : scene).add(nodes[o.id]);
if (P.ground) {
  const floor = new THREE.PlaneGeometry(60, 60);
  if (dressed(P.ground)) metric(floor);
  const g = new THREE.Mesh(floor, dressed(P.ground) ? recipe(P.ground.material, THREE.FrontSide)
    : new THREE.MeshStandardMaterial({color: P.ground.color || '#141922', roughness: 0.9}));
  g.material.defines = {...g.material.defines, FLOOR: ''};
  g.rotation.x = -Math.PI / 2; g.receiveShadow = true; scene.add(g);
}
if (P.lights?.some(l => l.type === 'area')) {
  const {RectAreaLightUniformsLib} = await import('three/addons/lights/RectAreaLightUniformsLib.js');
  RectAreaLightUniformsLib.init();
}
for (const l of P.lights || []) {
  let L;
  const c = l.color || '#ffffff', i = l.intensity ?? 1;
  if (l.type === 'ambient') L = new THREE.AmbientLight(c, i);
  else if (l.type === 'hemisphere') L = new THREE.HemisphereLight(c, l.ground_color || '#202430', i);
  else if (l.type === 'directional') L = new THREE.DirectionalLight(c, i);
  else if (l.type === 'area') L = new THREE.RectAreaLight(c, i, ...(l.size || [2,2]));
  else if (l.type === 'point') L = new THREE.PointLight(c, i * 10, 0, 2);
  else L = new THREE.SpotLight(c, i * 10, 0, (l.angle || 30) * D2R, 0.3, 2);
  if (l.position) L.position.set(...l.position);
  if (L.isRectAreaLight) L.lookAt(...(l.target || [0,0,0]));
  if (L.target && l.target) { L.target.position.set(...l.target); scene.add(L.target); }
  if (l.shadow && L.shadow) {
    L.castShadow = true;
    L.shadow.mapSize.set(1024, 1024);
    // Two map cells, the PCF footprint. Orthographic: scene units. Point and spot: per unit of distance.
    const c = L.shadow.camera, half = l.type === 'point' ? 1 : Math.tan((l.angle || 30) * D2R);
    if (!c.isOrthographicCamera) L.shadow.normalBias = 4*half/L.shadow.mapSize.x;
    else L.shadow.normalBias = 2*(c.right-c.left)/L.shadow.mapSize.x;
  }
  scene.add(L);
}
const rigs = [];
for (const r of P.rigs || []) {
  const root = new THREE.Object3D(); root.position.set(...(r.base || [0, 0, 0])); scene.add(root);
  const joints = []; let parent = root;
  const mat = new THREE.MeshStandardMaterial({color: r.color || '#7aa2ff', roughness: 0.4, metalness: 0.3});
  (r.bones || []).forEach((len, i) => {
    const j = new THREE.Object3D(); if (i > 0) j.position.y = r.bones[i - 1]; parent.add(j);
    const seg = new THREE.Mesh(new THREE.CapsuleGeometry(r.thickness || 0.08, Math.max(0.01, len - 2 * (r.thickness || 0.08)), 6, 16), mat);
    seg.position.y = len / 2; seg.castShadow = true; j.add(seg);
    joints.push(j); parent = j;
  });
  const tip = new THREE.Object3D(); tip.position.y = (r.bones || [1]).slice(-1)[0]; parent.add(tip);
  rigs.push({spec: r, joints, tip});
}
function solveIK(rig, target, iters) {
  const tgt = new THREE.Vector3(...target), tipW = new THREE.Vector3(), jW = new THREE.Vector3();
  for (let n = 0; n < (iters || 12); n++) {
    for (let k = rig.joints.length - 1; k >= 0; k--) {
      const j = rig.joints[k];
      rig.tip.getWorldPosition(tipW); j.getWorldPosition(jW);
      const a = tipW.clone().sub(jW).normalize(), b = tgt.clone().sub(jW).normalize();
      const q = new THREE.Quaternion().setFromUnitVectors(a, b);
      const pq = new THREE.Quaternion(); j.parent.getWorldQuaternion(pq);
      const wq = new THREE.Quaternion(); j.getWorldQuaternion(wq);
      j.quaternion.copy(pq.clone().invert().multiply(q.multiply(wq)));
      j.updateMatrixWorld(true);
    }
  }
}
function transformAt(o, n, t) {
    const k = o.keys || {};
    const pos = sample(k.position, t, o.ease) || o.position || [0, 0, 0];
    const rot = sample(k.rotation, t, o.ease) || o.rotation || [0, 0, 0];
    const sc = sample(k.scale, t, o.ease) || o.scale || [1, 1, 1];
    n.position.set(...pos);
    if(o.water && o.shape==="plane"){n.rotation.x=-Math.PI/2;n.position.y=o.water.level??n.position.y;return;}
    if (o.float) n.position.y += (o.float.amp || 0.1) * Math.sin(2 * Math.PI * t / (o.float.period || 2));
    n.rotation.set(rot[0] * D2R, rot[1] * D2R, rot[2] * D2R);
    if (o.spin) { const ax = o.spin.axis || 'y'; n.rotation[ax] += 2 * Math.PI * (o.spin.turns || 1) * t / P.seconds; }
    n.scale.set(...sc);
    if(o.floats && sea)sea.floatAt(n,t);
}
let contactPass = null;
if (P.contact_shading) {
  try {
    const {GTAOPass} = await import('three/addons/postprocessing/GTAOPass.js');
    const ao = new GTAOPass(scene,cam,W,H,undefined,{samples:24});
    // r160 uses randomized noise for denoising. Keep its sample angles fixed
    // across separate previews, exports and revisits to the same frame.
    const noise = ao.pdNoiseTexture.image.data, random = rng(41);
    for (let i=0;i<noise.length;i++) noise[i] = random()*256;
    const target = new THREE.WebGLRenderTarget(W,H,{depthBuffer:false});
    ao.output = GTAOPass.OUTPUT.Denoise;
    ao.blendMaterial.uniforms.tDiffuse.value = target.texture;
    ao.blendMaterial.uniforms.intensity.value = .45;
    contactPass = () => {
      // Multiply onto the original antialiased frame. A second output color
      // conversion brightens partially covered pixels around cutouts.
      ao.render(renderer,target);
      ao.renderPass(renderer,ao.blendMaterial,null);
    };
    window.addEventListener('pagehide', () => {
      target.dispose();
      ao.blendMaterial.dispose();
      ao.gtaoMaterial.dispose();
      ao.dispose();
    }, {once:true});
  } catch (e) {
    window.__sceneError = 'Contact shading unavailable. Turn it off and retry. ' + String(e);
  }
}
// A part that sits on a curved body: the engine finds the surface. Guessed by numbers, a whale's mouth was inside
// its head and its eye floated (2026-12-16); the same guess put lamps above tables in the models' scenes.
{
  const FROM = {front: [0, 0, 1], back: [0, 0, -1], right: [1, 0, 0], left: [-1, 0, 0], top: [0, 1, 0], bottom: [0, -1, 0]};
  const ray = new THREE.Raycaster(), n = new THREE.Vector3(), Z = new THREE.Vector3(0, 0, 1);
  const land = (body, side, a, b) => {          // a, b: across and up as seen from that side
    const d = new THREE.Vector3(...FROM[side]), at = new THREE.Vector3(), box = new THREE.Box3().setFromObject(body), far = box.getSize(new THREE.Vector3()).length() + 10;
    if (side === 'front' || side === 'back') at.set(a, b, 0); else if (side === 'top' || side === 'bottom') at.set(a, 0, b); else at.set(0, b, a);
    ray.set(at.clone().addScaledVector(d, far + at.length()), d.clone().negate());
    const hit = ray.intersectObject(body, true).find(h => h.face); if (!hit) return null;
    return {point: hit.point, normal: n.copy(hit.face.normal).transformDirection(hit.object.matrixWorld).clone()};
  };
  for (const o of P.objects || []) transformAt(o, nodes[o.id], 0);
  scene.updateMatrixWorld(true);
  for (const o of P.objects || []) {
    const s = o.stick, body = s && nodes[s.to], me = nodes[o.id]; if (!body) continue;
    const side = s.side || 'front', out = s.out || 0;
    if (o.shape === 'tube') {
      const c = new THREE.CatmullRomCurve3(o.path.map(q => new THREE.Vector3(...q.slice(0, 3))), !!o.closed, 'centripetal').getPoints(Math.max(12, o.path.length * 5));
      const path = c.map(q => { const [a, b] = side === 'front' || side === 'back' ? [q.x, q.y] : side === 'top' || side === 'bottom' ? [q.x, q.z] : [q.z, q.y], h = land(body, side, a, b); return h && h.point.addScaledVector(h.normal, out).toArray(); }).filter(Boolean);
      if (path.length > 1) { me.geometry = taperTube({...o, path}); me.position.set(0, 0, 0); me.rotation.set(0, 0, 0); }
    } else {
      const h = land(body, side, ...s.at); if (!h) { (window.__unstuck ||= []).push(o.id); continue; }
      if (side === 'top' && s.out === undefined) {       // it stands there, upright, on its own foot
        const foot = new THREE.Box3().setFromObject(me).min.y - me.position.y; me.position.set(h.point.x, h.point.y - foot, h.point.z);
        me.userData.stuck = true; me.updateMatrixWorld(true); const b = P.objects.find(q => q.id === s.to); if (b.keys || b.spin || b.float || b.parent) body.attach(me); continue; }
      const spin = me.quaternion.clone(); me.position.copy(h.point).addScaledVector(h.normal, out); me.quaternion.setFromUnitVectors(Z, h.normal).multiply(spin);
    }
    me.userData.stuck = true; me.updateMatrixWorld(true);
    const b = P.objects.find(q => q.id === s.to); if (b.keys || b.spin || b.float || b.parent) body.attach(me);      // it goes where the body goes
  }
}
// Each renderer page owns exactly one immutable scene revision. Bake once per
// simulated object. Sampling never advances the solver or changes stored frames.
const bakes = new Map();
// Immutable seeded paths. Reuse the same cycle at every seek. A lit puff is
// either one billboard or six back-to-front slices of a 24 x 24 x 6 density field.
const plumes=[];
function bakePlume(o,c,fire){
  const start=performance.now(), count=c.amount??24, fog=c.kind==='fog', steam=c.kind==='steam';
  const size=c.size??(fire ? .3 : 1), rise=c.rise??(fog ? .16 : fire?1:2);
  const span=fire ? .85 : fog?9:3, layers=c.volume?6:1;
  const drift=new THREE.Vector3(...(c.drift||[0,0,0])),origin=new THREE.Vector3();
  const color=new THREE.Color(c.color||(fire?'#ff9632':steam?'#f5ffff':fog?'#bacdda':'#808590'));
  let seed=1;
  for(const ch of o.id)seed=(seed*31+ch.charCodeAt(0))%2147483647;
  const rand=()=>((seed=seed*16807%2147483647)/2147483647);
  const phases=Array.from({length:count},(_,j)=>[(j+rand())/count,rand()*6.28,rand()-.5,rand()-.5]);
  const geom=new THREE.PlaneGeometry(),pose=new THREE.Object3D(),forward=new THREE.Vector3();
  const sheets=[];
  for(let k=0;k<layers;k++){
    const buf=new Uint8Array(24*24*4),z=2*(k+.5)/layers-1;
    for(let i=0;i<576;i++){
      const x=(i%24-11.5)/12,y=(Math.floor(i/24)-11.5)/12;
      const density=Math.max(0,1-x*x-y*y-z*z+.08*Math.sin(11*x+z)*Math.cos(13*y-z));
      buf.set([255,255,255,Math.min(255,255*density*density)],i*4);
    }
    const map=new THREE.DataTexture(buf,24,24);map.magFilter=map.minFilter=THREE.LinearFilter;map.needsUpdate=true;
    const material=new THREE.MeshLambertMaterial({map,color,transparent:true,depthWrite:false,
      opacity:(fire ? .58 : fog ? .18 : .29)*(layers===1?1:2/layers),emissive:fire?color:0,emissiveIntensity:fire?1.4:0});
    const cloud=new THREE.InstancedMesh(geom,material,count);
    cloud.frustumCulled=false;cloud.renderOrder=1;scene.add(cloud);sheets.push(cloud);
  }
  const lamp=fire?new THREE.PointLight(color,1,size*6):null;
  if(lamp)scene.add(lamp);
  function draw(t){
    origin.fromArray(c.from||[0,0,0]);nodes[o.id].localToWorld(origin);
    forward.set(0,0,1).applyQuaternion(cam.quaternion);
    pose.quaternion.copy(cam.quaternion);
    if(lamp){
      lamp.position.copy(origin);lamp.position.y+=size*.3;
      lamp.intensity=size*size*(5+Math.sin(t*19)+.6*Math.sin(t*29));
    }
    for(let j=0;j<count;j++){
      const [phase,a,x,z]=phases[j],u=(phase+t/span)%1;
      const r=size*Math.min(1,u*14)*(1-u)*(fire ? .44 : fog?3:steam ? .93 : 1.45)*(.6+u);
      pose.scale.set(r,r*(fire?2.3:fog ? .43 : 1),1);
      const spread=size*(fog?3:fire ? .13 : .4*u);
      for(let k=0;k<layers;k++){
        pose.position.copy(origin).addScaledVector(drift,u).addScaledVector(forward,r*((k+.5)/layers-.5));
        pose.position.x+=spread*(x+.45*Math.sin(8*u+a));
        pose.position.z+=spread*z;
        pose.position.y+=size*rise*u;
        pose.updateMatrix();sheets[k].setMatrixAt(j,pose.matrix);
      }
    }
    for(const sheet of sheets)sheet.instanceMatrix.needsUpdate=true;
  }
  return {draw,sheets,stats:{id:o.id,effect:fire?'flame':c.kind||'smoke',points:count,bytes:count*32+layers*(2304+count*64),
    ms:Math.round(performance.now()-start),problems:[]}};
}
var sea;
function bakeWater(o) {
  const vessel=o.shape==='vessel',start=performance.now(),mesh=vessel?nodes[o.id].children[1]:nodes[o.id];
  const geometry=mesh.geometry,cfg={...o.water};
  if(vessel){
    geometry.computeBoundingBox();
    const top=geometry.boundingBox.max;
    cfg.size=[2*top.x,2*top.x];cfg.level=(o.position?.[1]??0)+mesh.position.y+top.y;
    cfg.edge=(o.position?.[1]??0)+(o.size?.[2]??.12)/2;cfg.waves??=0;
  }
  const rest=geometry.attributes.position.array.slice(), [w,h]=cfg.size||o.size||[2,1.2];
  const [cx,,cz]=o.position||[0,0,0], level=cfg.level??o.position?.[1]??0, amp=cfg.waves??.08;
  const span=Math.min(w,h), k=12/span, hits=[], problems=[], tmp=new THREE.Object3D();
  function height(x,z,t){
    let y=amp*(.62*Math.sin(x*k+1.7*t)+.38*Math.sin((x*.5+z)*k*1.6-2.2*t));
    for(const hit of hits){
      const age=t-hit.t;
      if(age<0||age>2)continue;
      const d=Math.hypot(x-hit.x,z-hit.z)/span-age*.47;
      y+=span*.06*Math.cos(54*d)*Math.exp(-170*d*d-1.9*age);
    }
    return y;
  }
  const steps=Math.ceil(P.seconds*60);
  for(const b of P.objects){
    if(!b.keys?.position||b.floats||b.parent||b.stick)continue;
    let last;
    for(let i=0;i<=steps;i++){
      const t=P.seconds*i/steps;
      transformAt(b,tmp,t);
      const x=tmp.position.x-cx,z=tmp.position.z-cz;
      const y=tmp.position.y-level-(b.shape==='sphere'?(b.size?.[0]??.5)*tmp.scale.y:0);
      if(last>0&&y<=0&&(vessel?Math.hypot(x,z)<=w/2:Math.abs(x)<=w/2&&Math.abs(z)<=h/2)){
        if(hits.length===16)throw Error('More than 16 water impacts. Shorten the shot.');
        hits.push({t,x,z});
      }
      last=y;
    }
  }
  const drops=hits.map(hit=>{
    const spray=new THREE.InstancedMesh(new THREE.SphereGeometry(span*.012,8,6),mesh.material,12);
    spray.frustumCulled=false;scene.add(spray);return spray;
  });
  function sprayAt(t){
    hits.forEach(({x,z,t:at},i)=>{
      const age=t-at,m=drops[i];
      m.visible=age>=0&&age<.6;
      if(!m.visible)return;
      for(let j=0;j<12;j++){
        const a=j*2.4,r=span*age*(.34+.08*Math.sin(j));
        tmp.position.set(cx+x+r*Math.cos(a),level+span*age*(.6-age)*(1.1+.5*Math.sin(3*j)),cz+z+r*Math.sin(a));
        tmp.rotation.set(0,0,0);tmp.scale.setScalar(1-age/.6);tmp.updateMatrix();m.setMatrixAt(j,tmp.matrix);
      }
      m.instanceMatrix.needsUpdate=true;
    });
  }
  if(cfg.edge!=null&&level+amp>cfg.edge)problems.push(o.id+' water above its edge. Lower level or reduce waves.');
  function read(t,dst){
    dst.set(rest);
    for(let i=0;i<rest.length;i+=3){
      if(!vessel)dst[i+2]=height(rest[i],-rest[i+1],t);
      else if(rest[i+1]>0)dst[i+1]+=height(rest[i],rest[i+2],t);
    }
  }
  function floatAt(n,t){
    const x=n.position.x-cx,z=n.position.z-cz;
    if(Math.abs(x)>w/2||Math.abs(z)>h/2)return;
    const y=height(x,z,t),e=span*.01;
    n.position.y+=level+y;
    n.rotation.z+=Math.atan2(height(x+e,z,t)-y,e);
    n.rotation.x-=Math.atan2(height(x,z+e,t)-y,e);
  }
  return {read,geometry,mesh,floatAt,sprayAt,drops,stats:{id:o.id,steps,points:rest.length/3,impacts:hits.length,
    bytes:rest.byteLength+hits.length*(24+12*64),ms:Math.round(performance.now()-start),problems}};
}
function bakeCloth(o) {
  const started = performance.now(), mesh = nodes[o.id], geometry = mesh.geometry;
  const cfg = o.cloth, n = o.segments ?? 16, stride = n+1, count = stride*stride;
  const steps = Math.ceil(P.seconds*60), dt = P.seconds/steps, k = cfg.stiffness ?? .85;
  const wind = new THREE.Vector3(...(cfg.wind || [0,0,0]));
  const pose = new THREE.Object3D();
  transformAt(o, pose, 0); pose.updateMatrix();
  const rest = geometry.attributes.position;
  const local = Array.from({length:count}, (_,i)=>new THREE.Vector3().fromBufferAttribute(rest,i));
  const p = local.map(v=>v.clone().applyMatrix4(pose.matrix)), prev = p.map(v=>v.clone());
  const fixed = new Uint8Array(count);
  for (const pin of cfg.pins) {
    if (pin === 'top' || pin === 'left' || pin === 'right') {
      for (let i=0;i<=n;i++) fixed[pin==='top'?i:i*stride+(pin==='right'?n:0)]=1;
    } else fixed[Math.round(n*pin[1])*stride+Math.round(n*pin[0])]=1;
  }
  const edges = [];
  function link(i,j,strength) {
    if (!fixed[i] || !fixed[j]) edges.push({i,j,len:p[i].distanceTo(p[j]),weight:strength/(2-fixed[i]-fixed[j])});
  }
  for (let i=0;i<count;i++) {
    const x=i%stride,y=Math.floor(i/stride);
    if (x<n) link(i,i+1,k);
    if (y<n) link(i,i+stride,k);
    if (x<n && y<n) {link(i,i+stride+1,k*.6);link(i+1,i+stride,k*.6);}
    if (x<n-1) link(i,i+2,k*.06);
    if (y<n-1) link(i,i+2*stride,k*.06);
  }
  const contacts = (P.objects || []).filter(q=>['box','sphere','blob'].includes(q.shape) && !q.parent && !q.copies && !q.cut);
  const bodies=contacts.map(q=>{
    const g=nodes[q.id].geometry;
    if (!g.boundingBox) g.computeBoundingBox();
    return {q, dist:q.shape==='blob'?blob(q,true):null, bounds:g.boundingBox, pose:new THREE.Object3D(), inverse:new THREE.Matrix4()};
  });
  const delta=new THREE.Vector3(), v=new THREE.Vector3(), old=new THREE.Vector3(), inverse=new THREE.Matrix4();
  // A triangle can cross a sharp table edge even when all three points clear it.
  // Reserve half a cell at a box edge before the cloth folds down.
  const rim=Math.max(p[0].distanceTo(p[1]),p[0].distanceTo(p[stride]))*.55;
  const clearance=Math.min(.04,rim*.3);
  const frames=new Float32Array((steps+1)*count*3);
  const warnings=new Set();
  function contact(body,i) {
    const {q,bounds,pose,inverse}=body;
    v.copy(p[i]).applyMatrix4(inverse);
    const {min,max}=bounds;
    const pad=q.shape==='box'?rim:clearance;
    if (v.x<min.x-pad || v.y<min.y-pad || v.z<min.z-pad ||
        v.x>max.x+pad || v.y>max.y+pad || v.z>max.z+pad) return;
    if (q.shape==='box') {
      let side=0,dist=Infinity,sign=1;
      for(let a=0;a<3;a++){
        const x=v.getComponent(a),lo=x-min.getComponent(a),hi=max.getComponent(a)-x;
        if (Math.min(lo,hi)<dist) {side=a;dist=Math.min(lo,hi);sign=lo<hi?-1:1;}
      }
      v.setComponent(side,v.getComponent(side)+sign*(dist+pad));
    } else if(q.shape==='sphere') {
      const r=(q.size?.[0] || .6)+pad;
      if(v.lengthSq()>=r*r)return;
      if(!v.lengthSq())v.y=1;
      v.setLength(r);
    } else {
      const d=body.dist(v.x,v.y,v.z), e=.001;
      if(d>=pad)return;
      const {x,y,z}=v;
      delta.set(body.dist(x+e,y,z)-d,body.dist(x,y+e,z)-d,body.dist(x,y,z+e)-d).normalize();
      v.addScaledVector(delta,pad-d);
    }
    if (fixed[i]) { if (v.applyMatrix4(pose.matrix).distanceTo(p[i])>pad*1.1) warnings.add(q.id); return; }
    p[i].copy(v).applyMatrix4(pose.matrix);
    prev[i].lerp(p[i],.4);
  }
  for (let frame=0;frame<=steps;frame++) {
    const t=frame*dt;
    transformAt(o,pose,t);pose.updateMatrix();inverse.copy(pose.matrix).invert();
    for(const b of bodies) {
      transformAt(b.q,b.pose,t);b.pose.updateMatrix();b.inverse.copy(b.pose.matrix).invert();
    }
    if(frame) {
      for(let i=0;i<count;i++){
        if(fixed[i]){p[i].copy(local[i]).applyMatrix4(pose.matrix);continue;}
        old.copy(p[i]);
        delta.subVectors(p[i],prev[i]).multiplyScalar(.985);
        p[i].add(delta).addScaledVector(wind,dt*dt*(1+.5*Math.sin(5*t-i%stride*.43+i*.003)));
        p[i].y-=9.81*dt*dt;
        prev[i].copy(old);
      }
      for(let pass=0;pass<5;pass++){
        for(const e of edges) {
          const a=p[e.i], b=p[e.j];
          delta.subVectors(b,a);
          const len=delta.length();
          if(len<1e-8)continue;
          delta.multiplyScalar((1-e.len/len)*e.weight);
          if(!fixed[e.i])a.add(delta);
          if(!fixed[e.j])b.sub(delta);
        }
        for(let i=0;i<count;i++){
          for(const b of bodies)contact(b,i);
          if(P.ground && !fixed[i])p[i].y=Math.max(clearance,p[i].y);
        }
      }
    }
    for(let i=0;i<count;i++) v.copy(p[i]).applyMatrix4(inverse).toArray(frames,(frame*count+i)*3);
  }
  const size=count*3;
  const stats={id:o.id,steps,points:count,bytes:frames.byteLength,ms:Math.round(performance.now()-started),
    problems:[...warnings].map(id=>o.id+' is pinned inside '+id+'. Move the anchor outside the body.')};
  function read(t,dst) {
    const u=THREE.MathUtils.clamp(t/dt,0,steps),lo=Math.floor(u),hi=Math.min(steps,lo+1),alpha=u-lo;
    for(let i=0;i<size;i++)dst[i]=frames[lo*size+i]*(1-alpha)+frames[hi*size+i]*alpha;
  }
  return {stats,read,geometry};
}
try {
  for (const o of P.objects || []) if(o.cloth)bakes.set(o.id,bakeCloth(o));
  for(const o of P.objects||[])if(o.water)bakes.set(o.id,sea=bakeWater(o));
  for(const o of P.objects||[]){
    if(o.smoke)plumes.push(bakePlume(o,o.smoke,false));
    if(o.flame)plumes.push(bakePlume(o,o.flame,true));
  }
} catch(err) {window.__sceneError='Simulation: '+err.message;window.__sceneReady=true;throw err;}
window.__bakes = ()=>[...bakes.values(),...plumes].map(b=>b.stats);
window.render = (t) => {
  sea?.sprayAt(t);
  for (const {geometry:g,read} of bakes.values()) {
    read(t,g.attributes.position.array);
    g.attributes.position.needsUpdate=true;
    g.computeVertexNormals();g.computeBoundingBox();g.computeBoundingSphere();
  }
  for (const o of P.objects || []) {
    const n = nodes[o.id], k = o.keys || {};
    if (!n.userData.stuck) transformAt(o, n, t);
    const op = sample(k.opacity, t, o.ease); if (op !== null && n.material) n.material.opacity = op;
  }
  for (const mx of mixers) {
    for (const [name, keys] of Object.entries(mx.o.blend_keys || {})) {   // clip weights over time
      const w = sample(keys, t, 'inout'); if (w !== null && mx.acts && mx.acts[name]) mx.acts[name].setEffectiveWeight(w);
    }
    mx.mixer.setTime(t * (mx.o.anim_speed || 1));
  }
  for (const {o, cr} of creatures) {
    if (!cr.face) continue;
    const w = Object.assign({}, EXPRESSIONS[o.expression || 'neutral'] || {});
    for (const [k, keys] of Object.entries(o.face_keys || {})) { const v = sample(keys, t, 'inout'); if (v !== null) w[k] = v; }
    applyFace(cr.face, w, t);
  }
  for (const r of rigs) {
    const ang = sample(r.spec.angles, t, 'inout');
    if (ang) r.joints.forEach((j, i) => { j.rotation.set(0, 0, (ang[i] || 0) * D2R) });
    const ik = r.spec.ik;
    if (ik) { const tg = Array.isArray(ik.target[0]) ? sample(ik.target, t, 'inout') : ik.target; scene.updateMatrixWorld(true); solveIK(r, tg, ik.iterations); }
  }
  const C = P.camera || {};
  let cp = sample((C.keys || {}).position, t, 'inout') || C.position || [0, 1.6, 6];
  if (C.orbit) { const a = ((C.orbit.start_deg || 0) * D2R) + 2 * Math.PI * (C.orbit.turns ?? 1) * t / P.seconds;
    const rad = C.orbit.radius || 6; cp = [Math.sin(a) * rad, C.orbit.height ?? 1.6, Math.cos(a) * rad]; }
  cam.position.set(...cp);
  const fov = sample((C.keys || {}).fov, t, 'inout'); if (fov !== null) { cam.fov = fov; cam.updateProjectionMatrix(); }
  cam.lookAt(...(sample((C.keys || {}).target, t, 'inout') || C.target || [0, 0, 0]));
  for(const p of plumes)p.draw(t);
  renderer.render(scene, cam);
  if (contactPass) contactPass();
};
// Still-only path. Both local UMD builds share this page's r160 and the same renderer.
window.__finalStill = async (samples = 32) => {
  const started = performance.now(), gl = renderer.getContext();
  if (!renderer.capabilities.isWebGL2 || !gl.getExtension('EXT_color_buffer_float'))
    throw Error('Final lighting needs WebGL2 float targets. Use fast for this device.');
  const info = gl.getExtension('WEBGL_debug_renderer_info');
  const software = !info || /swiftshader|llvmpipe|software/i.test(gl.getParameter(info.UNMASKED_RENDERER_WEBGL));
  // Queuing 32 software samples at 4K stalled the desktop past the 180 s deadline.
  if (software && W*H > 1280*720)
    throw Error('Software final lighting exceeds the render budget. Use 1280x720 or smaller, or fast lighting.');
  const pass = await import('three/addons/postprocessing/Pass.js');
  // r160 predates per-environment Euler rotation. Panoramas here already rotate in pixels.
  class TraceScene extends THREE.Scene {
    backgroundRotation = new THREE.Euler();
    environmentRotation = new THREE.Euler();
  }
  window.THREE = {...THREE, ...pass, Scene:TraceScene};
  await import('https://iris.local/three-mesh-bvh.js');
  await import('https://iris.local/three-gpu-pathtracer.js');
  const {WebGLPathTracer, GradientEquirectTexture} = window.ThreePathTracer;
  const pt = new WebGLPathTracer(renderer);
  const env = new GradientEquirectTexture(64), original = scene.environment;
  const filter = new window.ThreePathTracer.DenoiseMaterial({sigma:3, threshold:0.12});
  const quad = new pass.FullScreenQuad(filter);
  try {
    env.topColor.set(0); env.bottomColor.set(0);
    for (const light of scene.children) {
      if (light.isAmbientLight || light.isHemisphereLight) {
        env.topColor.add(light.color.clone().multiplyScalar(light.intensity / Math.PI));
        env.bottomColor.add((light.groundColor || light.color).clone().multiplyScalar(light.intensity / Math.PI));
      }
    }
    env.update();
    scene.environment = window.__traceEnv || env;
    scene.environmentIntensity = P.environment_intensity ?? 1;
    scene.backgroundRotation = scene.environmentRotation = new THREE.Euler();
    pt.renderDelay = pt.fadeDuration = 0;
    pt.minSamples = 1; pt.bounces = 4; pt.transmissiveBounces = 8;
    pt.rasterizeScene = false;
    pt.renderToCanvasCallback = target => {
      filter.map = target.texture;
      quad.render(renderer);
    };
    pt.tiles.set(Math.ceil(W/1024), Math.ceil(H/1024));
    // The tracer bakes one geometry per visible Mesh and ignores instanceMatrix.
    // Supply ordinary meshes just for the bake, keeping the animated parent transform.
    const batches = [], expanded = new THREE.Group();
    let triangles = 0;
    scene.traverseVisible(node => {
      if (!node.isInstancedMesh) return;
      const g = node.geometry;
      triangles += (g.index || g.attributes.position).count / 3 * node.count;
      if (triangles > 1000000)
        throw Error('Final lighting exceeds one million repeated triangles. Use fast lighting or simplify the copies.');
      batches.push(node);
    });
    scene.updateMatrixWorld(true);
    try {
      for (const batch of batches) {
        batch.isMesh = false;
        for (let i = 0; i < batch.count; i++) {
          const copy = new THREE.Mesh(batch.geometry, batch.material);
          copy.matrixAutoUpdate = false;
          batch.getMatrixAt(i, copy.matrix);
          copy.matrix.premultiply(batch.matrixWorld);
          expanded.add(copy);
        }
      }
      scene.add(expanded);
      pt.setScene(scene, cam);
    } finally {
      scene.remove(expanded);
      for (const batch of batches) batch.isMesh = true;
    }
    while (pt.samples < samples - 1e-6) {
      if (gl.isContextLost() || performance.now() - started > 180000)
        throw Error('Final lighting exceeded device limits. Try draft size or fast lighting.');
      pt.renderToCanvas = pt.samples + 1/(pt.tiles.x*pt.tiles.y) >= samples - 1e-6;
      pt.renderSample();
      if (software && !pt.isCompiling) await settle();
      if (pt.isCompiling) await new Promise(resolve=>setTimeout(resolve,10));
    }
    if (!software) await settle();
    return {samples:pt.samples, ms:Math.round(performance.now()-started), software};
  } finally {
    scene.environment = original;
    quad.dispose(); filter.dispose(); env.dispose();
    // This single-use page closes its GL context immediately after inspection.
  }
  async function settle() {
    // Submission alone reported 1.3 s while SwiftShader was still drawing 30 s later.
    const fence = gl.fenceSync(gl.SYNC_GPU_COMMANDS_COMPLETE, 0);
    gl.flush();
    try {
      while (gl.clientWaitSync(fence, 0, 0) === gl.TIMEOUT_EXPIRED) {
        if (performance.now() - started > 180000)
          throw Error('Final lighting timed out. Use draft size or fast lighting.');
        await new Promise(resolve=>setTimeout(resolve,20));
      }
      if (gl.isContextLost() || gl.getError() !== gl.NO_ERROR)
        throw Error('Device failed to finish the still. Use draft size or fast lighting.');
    } finally { gl.deleteSync(fence); }
  }
};
// Inspect the same posed meshes and camera without changing the beauty pass.
// A bounded depth image avoids a full mesh raycast per texture sample.
function cameraDepth() {
  const scale = Math.min(1, 1280/Math.max(W,H));
  const w = Math.max(1,Math.round(W*scale)), h = Math.max(1,Math.round(H*scale));
  const data = new Uint8Array(w*h*4);
  const target = new THREE.WebGLRenderTarget(w,h);
  const previous = renderer.getRenderTarget(), background = scene.background;
  const shadows = renderer.shadowMap.autoUpdate, originals = [], materials = new Map();
  function depth(m) {
    if (!materials.has(m)) {
      const d = new THREE.MeshDepthMaterial({depthPacking:THREE.RGBADepthPacking,
        side:m.side, map:m.map || null, alphaMap:m.alphaMap || null,
        alphaTest:Math.max(.01,m.alphaTest || 0), wireframe:!!m.wireframe});
      d.visible = m.visible && m.opacity > 0;
      materials.set(m,d);
    }
    return materials.get(m);
  }
  try {
    scene.traverseVisible(n => {
      if (!n.isMesh || !n.material) return;
      originals.push([n,n.material]);
      n.material = Array.isArray(n.material) ? n.material.map(depth) : depth(n.material);
    });
    scene.background = new THREE.Color(0xffffff);
    renderer.shadowMap.autoUpdate = false;
    renderer.setRenderTarget(target);
    renderer.render(scene,cam);
    renderer.readRenderTargetPixels(target,0,0,w,h,data);
  } finally {
    for (const [n,m] of originals) n.material = m;
    scene.background = background;
    renderer.shadowMap.autoUpdate = shadows;
    renderer.setRenderTarget(previous);
    target.dispose();
    for (const d of materials.values()) d.dispose();
  }
  return {w,h,data};
}

// Estimate magnification in output pixels per source texel at the actual camera.
window.__textureView = () => {
  const mapped = [];
  let mapCount = 0;
  for (const o of P.objects || []) {
    const mat=nodes[o.id]?.material;
    const maps = [];
    for (const [field,tex] of [['color',mat?.map],['normal',mat?.normalMap],['roughness',mat?.roughnessMap]]) {
      if (!tex?.image || !nodes[o.id].geometry?.attributes.uv) continue;
      const w=tex.image.naturalWidth || tex.image.width, h=tex.image.naturalHeight || tex.image.height;
      maps.push({field,w,h,tw:w*tex.repeat.x,th:h*tex.repeat.y});
      mapCount++;
    }
    if (maps.length) mapped.push({o,maps});
  }
  let peak = null, samples = 0, occluded = 0;
  const depth = mapped.length ? cameraDepth() : null;
  const pv = new THREE.Matrix4().multiplyMatrices(cam.projectionMatrix, cam.matrixWorldInverse);
  const a = new THREE.Vector3(), b = a.clone(), c = a.clone(), p = a.clone();
  const du = a.clone(), dv = a.clone(), q = new THREE.Vector4();
  const budget = Math.max(1, Math.floor(8192 / Math.max(1, mapped.length)));
  // Allocate samples per mesh: adding another channel must not move the
  // sample points on the unchanged color map.
  for (const {o,maps} of mapped) {
    const mesh = nodes[o.id], geo = mesh.geometry, pos = geo.attributes.position, uv = geo.attributes.uv;
    if (!uv || mesh.material.opacity <= 0 || !mesh.visible) continue;
    const mvp = new THREE.Matrix4().multiplyMatrices(pv, mesh.matrixWorld);
    const count = (geo.index || pos).count / 3;
    const index = i => geo.index ? geo.index.getX(i) : i;
    const steps = Math.max(1, Math.min(32, Math.floor(Math.sqrt(budget / count))));
    const e=mvp.elements;
    const stride=Math.max(1, count/budget);
    for (let i=0; i<Math.min(count,budget); i++) {
      // Vary the offset to avoid repeatedly sampling the same columns of a grid.
      const j=Math.floor((i+(i*0.61803398875)%1)*stride);
      const i0=index(3*j), i1=index(3*j+1), i2=index(3*j+2);
      a.fromBufferAttribute(pos,i0);
      b.fromBufferAttribute(pos,i1).sub(a);
      c.fromBufferAttribute(pos,i2).sub(a);
      const u1=uv.getX(i1)-uv.getX(i0), v1=uv.getY(i1)-uv.getY(i0);
      const u2=uv.getX(i2)-uv.getX(i0), v2=uv.getY(i2)-uv.getY(i0);
      const det=u1*v2-u2*v1;
      if (!det) continue;
      du.copy(b).multiplyScalar(v2/det).addScaledVector(c,-v1/det);
      dv.copy(c).multiplyScalar(u1/det).addScaledVector(b,-u2/det);
      for (let x=0; x<steps; x++) for (let y=0; x+y<steps; y++) {
        p.copy(a).addScaledVector(b,(x+1/3)/steps).addScaledVector(c,(y+1/3)/steps);
        q.set(p.x,p.y,p.z,1).applyMatrix4(mvp);
        if (Math.max(Math.abs(q.x),Math.abs(q.y),Math.abs(q.z)) > q.w || q.w<=0) continue;
        const X=q.x/q.w, Y=q.y/q.w;
        const col=Math.min(depth.w-1,Math.floor((X+1)*depth.w/2));
        const row=Math.min(depth.h-1,Math.floor((Y+1)*depth.h/2));
        const k=(row*depth.w+col)*4, rgba=depth.data;
        // Three's RGBADepthPacking stores the most significant byte in A.
        const z=(((rgba[k]/256+rgba[k+1])/256+rgba[k+2])/256+rgba[k+3])/256;
        const front=cam.near*cam.far/(cam.far-z*(cam.far-cam.near));
        // At the pixel centre depth can differ across a sloping triangle.
        // Allow one depth pixel's world span at the sampled distance.
        const span=2*q.w/(cam.projectionMatrix.elements[5]*depth.h);
        if (z>=1-1/4294967296 || Math.abs(q.w-front)>span) { occluded++; continue; }
        // Differentiate the perspective divide along both texture axes.
        const project = (d,k,s) => ((e[k]-s*e[3])*d.x+(e[k+4]-s*e[7])*d.y+(e[k+8]-s*e[11])*d.z)/q.w;
        const ux=project(du,0,X)*W/2, uy=project(du,1,Y)*H/2;
        const vx=project(dv,0,X)*W/2, vy=project(dv,1,Y)*H/2;
        samples++;
        for (const {field,w,h,tw,th} of maps) {
          const A=(ux*ux+uy*uy)/(tw*tw), B=(vx*vx+vy*vy)/(th*th), C=(ux*vx+uy*vy)/(tw*th);
          const scale=Math.sqrt((A+B+Math.hypot(A-B,2*C))/2);
          if (!Number.isFinite(scale)) continue;
          if (!peak || scale>peak.pixels_per_texel) peak={object_id:o.id, field, source:[w,h],
            pixels_per_texel:scale, xy:[Math.min(W-1,Math.floor((X+1)*W/2)),Math.min(H-1,Math.floor((1-Y)*H/2))]};
        }
      }
    }
  }
  return {mapped:mapCount, samples, peak, depth_rejected:occluded,
          depth_size:depth ? [depth.w,depth.h] : null};
};
// How much of each text a viewer can see: its letters in the real picture against its letters
// alone (the same small render with and without it, so materials and draw order count).
// iris-508 (2026-12-15): "Open daily" lay in the plane of the sign, which covered most of it,
// and the inspection said complete. With `fit`, a hidden text also gets positions that show it.
// What a photographer sees at once and a model cannot: how much of the picture the things take, and where a
// wall ends inside it. Numbers with the camera position that cures them, for a model with no eyes.
window.__framing = () => {
  const COLS = 40, ROWS = 24, ray = new THREE.Raycaster(), box = [1, 1, 0, 0], empty = {left: 0, right: 0, top: 0, bottom: 0};
  const aim = P.camera?.target || [0, 0, 0], at = cam.position.toArray();
  // A surface less than halfway to the subject can hide it (iris-583 paving at 14.8 of 36 m).
  const near = cam.position.distanceTo(new THREE.Vector3(...aim)) * .5, hits = new Map();
  let blocked = null;
  // Front faces are invisible from inside a solid. A ray alone missed the quay in iris-583.
  for (const o of P.objects || []) {
    const node = nodes[o.id];
    if (o.shape !== 'box' || o.cut || o.copies || o.bevel || o.bulge || o.taper != null ||
        !node?.visible || node.material?.transparent || node.material?.wireframe) continue;
    const local = node.worldToLocal(cam.position.clone());
    if (!node.geometry.boundingBox) node.geometry.computeBoundingBox();
    if (node.geometry.boundingBox.containsPoint(local)) { blocked = o.id; break; }
  }
  const flat = new Set((P.objects || []).filter(o => o.shape === 'plane').map(o => nodes[o.id]));
  // A distant opaque shell can hide the subject even when near_share is zero (iris-593).
  // Reuse the sorted ray hits. Only diagnose named solid meshes, never infer from a bounding box.
  const ids = new Map((P.objects || []).map(o => [nodes[o.id], o.id]));
  const seen = new Set(), behind = new Map(), footprints = new Map();
  let none = 0, things = 0;
  for (let j = 0; j < ROWS; j++) for (let i = 0; i < COLS; i++) {
    const u = (i + .5) / COLS, v = (j + .5) / ROWS;
    ray.setFromCamera(new THREE.Vector2(2 * u - 1, 1 - 2 * v), cam);
    const intersections = ray.intersectObjects(scene.children, true), first = intersections[0];
    // Preserve the visible part in source-image coordinates. Never merge spaced
    // instances into a fictitious single surface spanning the gaps between them.
    const front = first?.object, name = ids.get(front);
    if (name && front.visible && !flat.has(front) && front.material?.visible) {
      const key = first.instanceId == null ? name : name + '.copies[' + first.instanceId + ']';
      let b = footprints.get(key);
      if (!b) { b = [i, j, i, j, 0]; footprints.set(key, b); }
      b[0] = Math.min(i, b[0]); b[2] = Math.max(i, b[2]); b[3] = j; b[4]++;
    }
    let cover;
    for (const {object} of intersections) {
      const id = ids.get(object), mat = object.material;
      if (!id || !object.visible || !mat?.visible || mat.transparent || mat.transmission ||
          mat.wireframe || mat.alphaTest || !mat.depthWrite) continue;
      if (!cover) { cover = id; seen.add(id); continue; }
      if (id === cover || seen.has(id) || flat.has(object)) continue;
      let record = behind.get(id);
      if (!record) { record = {cover, count: 0, last: -1}; behind.set(id, record); }
      const sample = j * COLS + i;
      if (record.cover === cover && record.last !== sample) { record.count++; record.last = sample; }
    }
    let hit = first?.object;
    if (first && first.distance < near && !hit.material?.transparent)
      hits.set(hit, (hits.get(hit) || 0) + 1);
    if (!hit) { none++;
      if (i === 0) empty.left++; if (i === COLS - 1) empty.right++; if (j === 0) empty.top++; if (j === ROWS - 1) empty.bottom++;
      continue; }
    while (hit.parent && hit.parent !== scene) hit = hit.parent;
    if (flat.has(hit) || hit.geometry?.type === 'PlaneGeometry' && hit.geometry.parameters.width === 60) continue;
    things++; box[0] = Math.min(box[0], i / COLS); box[1] = Math.min(box[1], j / ROWS);
    box[2] = Math.max(box[2], (i + 1) / COLS); box[3] = Math.max(box[3], (j + 1) / ROWS);
  }
  const size = things ? Math.max(box[2] - box[0], box[3] - box[1]) : 0;
  const near_share = Math.max(0, ...hits.values()) / (COLS * ROWS);
  const hidden = [];
  for (const [id, item] of behind)
    if (!seen.has(id) && item.count >= 3) hidden.push({id, cover: item.cover, samples: item.count});
  hidden.sort((a,b) => b.samples - a.samples);
  // A sunken base alone is legitimate. Check the world bounds only when the same
  // opaque mesh also hides several distinct parts (iris-593 workshop).
  let buried = null;
  if (P.ground && hidden.length >= 3) {
    const counts = new Map();
    for (const {cover} of hidden) {
      const n = (counts.get(cover) || 0) + 1;
      counts.set(cover, n);
      const mesh = nodes[cover];
      if (n !== 3 || !mesh.isMesh || mesh.isInstancedMesh || mesh.isSkinnedMesh) continue;
      const {min, max} = new THREE.Box3().setFromObject(mesh);
      if (max.y > 0 && min.y <= -max.y) {
        buried = {cover, below: -min.y, height: max.y - min.y,
                  parts: hidden.filter(h => h.cover === cover).slice(0, 6).map(h => h.id)};
        break;
      }
    }
  }
  const visible_bounds = Object.fromEntries([...footprints].filter(([, b]) => b[4] >= 2)
    .sort((a,b) => b[1][4] - a[1][4]).slice(0, 20).map(([id, [l,t,r,b]]) =>
      [id, [l/COLS, t/ROWS, (r+1)/COLS, (b+1)/ROWS].map(x => +x.toFixed(3))]));
  return {blocked, near_share, buried, visible_bounds, hidden: hidden.slice(0, 6), walls: flat.size, empty: none / (COLS * ROWS), empty_sides: Object.keys(empty).filter(k => empty[k] > 1), things: size,
    closer: size && size < .5 ? at.map((p, k) => +(aim[k] + (p - aim[k]) * Math.max(.25, size / .72)).toFixed(3)) : null};
};
// What hangs in the air: boxes that touch no other box, nor the floor (iris-581: crates, balls and planks over a
// harbour; nobody sees that in their own numbers). Things that fly, shine or move on purpose are left out.
window.__floating = (framing) => {
  const SKY = /sun|moon|star|cloud|bird|balloon|lantern|lamp|light|snow|rain|spark|bubble|fish|fly|flies|leaf|leaves|petal|dust|halo|comet|planet|glow|orb|smoke|mist|flag|text|sky/i;
  const all = [], m = new THREE.Matrix4(), v = new THREE.Vector3();
  let slab, area = 0;
  for (const o of P.objects || []) { const n = nodes[o.id]; if (!n || !n.visible) continue; n.updateWorldMatrix(true, true);
    const free = o.floats || SKY.test(o.id) || o.float || o.keys?.position || o.spin || (o.material?.emissive_intensity > 0 && o.material?.emissive) || ['text', 'image', 'plane'].includes(o.shape);
    if (o.copies) {
      n.geometry.computeBoundingBox();
      const k = Math.min(n.count, 150);
      for (let i = 0; i < k; i++) {
        n.getMatrixAt(i, m);
        all.push({id: o.id, index: i, n: n.count, free: free || n.count > 150,
          box: n.geometry.boundingBox.clone().applyMatrix4(m.premultiply(n.matrixWorld))});
      }
    } else {
      const box = new THREE.Box3().setFromObject(n);
      all.push({id: o.id, n: 1, free, box});
      // A level solid slab is a reference surface, never a mandatory ground plane.
      if (framing && o.shape === 'box' && !o.cut && !o.parent && !n.children.length &&
          n.material?.visible && !n.material.transparent && !n.material.transmission &&
          !n.material.wireframe && !n.rotation.x && !n.rotation.y && !n.rotation.z) {
        const s = box.getSize(v);
        if (Math.min(s.x, s.z) > 10*s.y && s.x*s.z > area) {
          slab = {id: o.id, box};
          area = s.x*s.z;
        }
      }
    }
  }
  // Reuse the world bounds from the contact pass. A group can touch the set
  // while individual local offsets have rotated entirely through its support.
  if (slab) {
    const {min, max} = slab.box, split = [];
    let group, below, above;
    for (const a of all) {
      if (a.n < 2 || a.free || group === a.id && below && above) continue;
      if (group !== a.id) { group = a.id; below = above = null; }
      const b = a.box;
      if (b.min.x < min.x || b.max.x > max.x || b.min.z < min.z || b.max.z > max.z) continue;
      if (b.max.y < min.y - .001) below = a;
      if (b.min.y >= max.y - .001) above = a;
      if (below && above) {
        split.push({id: group, surface: slab.id, below: below.index, above: above.index,
          gap: +(max.y - below.box.max.y).toFixed(4)});
        if (split.length === 6) break;
      }
    }
    if (split.length) framing.split_copies = split;
  }
  if (all.length < 4) return [];
  const whole = all.reduce((b, a) => b.union(a.box), new THREE.Box3()), eps = whole.getSize(v).length() * .004, up = all.map((_, i) => i);
  const root = i => { while (up[i] !== i) i = up[i] = up[up[i]]; return i; }, grown = all.map(a => a.box.clone().expandByScalar(eps));
  for (let i = 0; i < all.length; i++) for (let j = i + 1; j < all.length; j++) if (grown[i].intersectsBox(all[j].box)) up[root(i)] = root(j);
  const size = new Map(); all.forEach((a, i) => { const s = a.box.getSize(v), r = root(i); size.set(r, (size.get(r) || 0) + s.x * s.y + s.y * s.z + s.x * s.z); });
  const main = [...size].sort((a, b) => b[1] - a[1])[0][0], floor = P.ground ? all.map((a, i) => a.box.min.y < eps ? root(i) : -1) : [], held = new Set([main, ...floor]), out = new Map();
  all.forEach((a, i) => { if (!held.has(root(i)) && !a.free) out.set(a.id, (out.get(a.id) || 0) + 1); });
  return [...out].map(([id, k]) => { const a = all.find(x => x.id === id); return a.n > 1 ? `${id} (${k} of ${a.n} copies)` : id; });
};
window.__textView = (fit) => {
  const texts = (P.objects || []).filter(o => o.shape === 'text' && nodes[o.id]?.material);
  if (!texts.length) return [];
  const k = Math.min(1, 640/Math.max(W,H)), w = Math.max(1,Math.round(W*k)), h = Math.max(1,Math.round(H*k));
  const target = new THREE.WebGLRenderTarget(w,h), previous = renderer.getRenderTarget();
  const shadows = renderer.shadowMap.autoUpdate, meshes = [];
  scene.traverse(n => { if (n.isMesh) meshes.push([n, n.layers.mask]); });
  const shot = () => {
    const data = new Uint8Array(w*h*4);
    renderer.setRenderTarget(target); renderer.render(scene,cam);
    renderer.readRenderTargetPixels(target,0,0,w,h,data);
    return data;
  };
  const changed = (a,b) => {
    let n = 0;
    for (let i=0; i<a.length; i+=4)
      if (Math.max(Math.abs(a[i]-b[i]),Math.abs(a[i+1]-b[i+1]),Math.abs(a[i+2]-b[i+2])) > 24) n++;
    return n;
  };
  const out = [];
  renderer.shadowMap.autoUpdate = false;
  try {
    for (const o of texts) {
      const node = nodes[o.id], only = on => { for (const [n,m] of meshes) n.layers.mask = on && n !== node ? 0 : m; };
      const without = f => { const m = node.layers.mask; node.layers.mask = 0; const d = f(); node.layers.mask = m; return d; };
      const back = without(shot);
      only(true); const empty = without(shot); only(false);
      const see = () => {
        const real = changed(shot(), back);
        only(true); const alone = changed(shot(), empty); only(false);
        return [alone ? Math.min(1, real/alone) : 0, alone];
      };
      const [visible, drawn] = see();
      const row = {object_id:o.id, text:String(o.text || '').slice(0,60), visible:Math.round(visible*100)/100, drawn};
      const at = node.position.clone(), front = Math.sign(cam.position.z-at.z) || 1;
      if (visible >= .75) {
        // In the plane of another object the draw order alone shows it: a hair further back and
        // it is gone (iris-534: "Open daily" lay across the sign's lower edge, not below it).
        node.position.z -= .02*front;
        row.flush = see()[0] < .9;
        node.position.copy(at);
      }
      if (fit && (visible < .75 || row.flush) && !o.parent && !o.keys?.position) {
        const steps = [...Array(20)].flatMap((_,i) => [[1,-(i+1)/10],[1,(i+1)/10]]);
        // `back` tests a place from a little behind it: in the plane of another object the draw
        // order alone can show a text that still lies on that object.
        const first = (list, back) => {
          for (const [axis,d] of list) {
            node.position.copy(at); node.position.setComponent(axis, at.getComponent(axis)+d);
            const place = node.position.toArray().map(x => Math.round(x*1000)/1000);
            node.position.z -= back;
            const [v,n] = see();
            if (v >= .97 && n >= drawn*.9) return place;
          }
          return null;
        };
        row.clear_at = first(steps, .05*front);
        row.in_front_at = first([.05,.2,.5,1].map(d => [2,d*front]), 0);
        node.position.copy(at);
      }
      out.push(row);
    }
  } finally {
    for (const [n,m] of meshes) n.layers.mask = m;
    renderer.shadowMap.autoUpdate = shadows;
    renderer.setRenderTarget(previous);
    target.dispose();
  }
  return out;
};
window.__exportScene = async (fmt) => {
  if (P.__plateInspection) {
    // Revision-local picking needs stable roots even when a loader renames meshes.
    for (const o of P.objects) nodes[o.id].userData.irisPart = o.id;
    rigs.forEach((r,i) => r.joints.forEach((joint,j) => {
      joint.userData.irisJoint = [i,j];
    }));
  }
  const E = window.__EXPORTERS[fmt];
  const mod = await import('three/addons/' + E[1]);
  const ex = new mod[E[0]]();
  const clips = [].concat(...Object.values(window.__LOADED || {}).map(m => m.clips || []), window.__CLIPS || []);
  if (fmt === 'glb' || fmt === 'gltf') {
    // Bake local transforms with the preview's easing. Sampling also preserves full turns.
    const tracks = [], tmp = new THREE.Object3D();
    const steps = Math.min(7200, Math.max(1, Math.ceil(P.seconds * (P.fps || 30))));
    const times = Array.from({length: steps + 1}, (_,i) => i * P.seconds / steps);
    for (const o of P.objects || []) {
      const k = o.keys || {}, id = nodes[o.id].uuid;
      if (bakes.has(o.id)) {
        // GLB stores these as morph weights. Bound both target geometry and the
        // quadratic weight table. The export page is separate from the preview.
        const {geometry:g,read}=bakes.get(o.id);
        const count=Math.min(96,Math.ceil(P.seconds*12))+1;
        const keys=[], weights=new Float32Array(count*count);
        g.morphAttributes.position=[];
        for(let i=0;i<count;i++){
          const t=P.seconds*i/(count-1), a=g.attributes.position.clone();
          read(t,a.array); keys.push(t); weights[i*count+i]=1;
          g.morphAttributes.position.push(a);
        }
        const target=bakes.get(o.id).mesh||nodes[o.id];target.updateMorphTargets();
        tracks.push(new THREE.NumberKeyframeTrack(target.uuid+'.morphTargetInfluences',keys,weights));
      }
      if (!(k.position || k.rotation || k.scale || o.spin || o.float || o.floats)) continue;
      const pos = [], rot = [], sc = [];
      for (const t of times) {
        transformAt(o, tmp, t);
        if (k.position || o.float || o.floats) pos.push(...tmp.position.toArray());
        if (k.rotation || o.spin || o.floats) rot.push(...tmp.quaternion.toArray());
        if (k.scale) sc.push(...tmp.scale.toArray());
      }
      if (pos.length) tracks.push(new THREE.VectorKeyframeTrack(id+'.position', times, pos));
      if (rot.length) tracks.push(new THREE.QuaternionKeyframeTrack(id+'.quaternion', times, rot));
      if (sc.length) tracks.push(new THREE.VectorKeyframeTrack(id+'.scale', times, sc));
    }
    // glTF has no animated instance matrices. Keep instances in the renderer,
    // share geometry and material across independently animated export nodes.
    const particles=[...plumes.flatMap(p=>p.sheets),...(sea?.drops||[])];
    if(particles.length){
      const count=Math.min(96,Math.ceil(P.seconds*24))+1, matrix=new THREE.Matrix4();
      const keys=Array.from({length:count},(_,i)=>P.seconds*i/(count-1));
      const groups=particles.map(m=>Array.from({length:m.count},()=>{
        const n=new THREE.Mesh(m.geometry,m.material);scene.add(n);
        return {n,pos:[],scale:[]};
      }));
      for(const t of keys){
        for(const o of P.objects)if(!nodes[o.id].userData.stuck)transformAt(o,nodes[o.id],t);
        for(const p of plumes)p.draw(t);
        sea?.sprayAt(t);
        particles.forEach((m,k)=>groups[k].forEach(({n,pos,scale},i)=>{
          if(m.visible){
            m.getMatrixAt(i,matrix);matrix.decompose(n.position,n.quaternion,n.scale);
          }else n.scale.setScalar(0);
          pos.push(n.position.x,n.position.y,n.position.z);
          scale.push(n.scale.x,n.scale.y,n.scale.z);
        }));
      }
      for(const o of P.objects)if(!nodes[o.id].userData.stuck)transformAt(o,nodes[o.id],0);
      for(const p of plumes)p.draw(0);
      for(const m of particles)scene.remove(m);
      for(const group of groups)for(const {n,pos,scale} of group){
        n.position.fromArray(pos);n.scale.fromArray(scale);
        tracks.push(new THREE.VectorKeyframeTrack(n.uuid+'.position',keys,pos));
        tracks.push(new THREE.VectorKeyframeTrack(n.uuid+'.scale',keys,scale));
      }
    }
    if (tracks.length) clips.push(new THREE.AnimationClip('Workspace', P.seconds, tracks));
  }
  let out;
  if (fmt === 'glb' || fmt === 'gltf') out = await ex.parseAsync(scene, {binary: fmt === 'glb', animations: clips});
  else if (fmt === 'stl') out = ex.parse(scene, {binary: true});
  else if (fmt === 'ply') out = await new Promise(res => ex.parse(scene, res, {binary: true}));
  else if (fmt === 'usdz') out = await ex.parse(scene);
  else out = ex.parse(scene);
  if (typeof out === 'string') return btoa(unescape(encodeURIComponent(out)));
  if (!(out instanceof ArrayBuffer || ArrayBuffer.isView(out))) return btoa(unescape(encodeURIComponent(JSON.stringify(out))));
  const bytes = out instanceof ArrayBuffer ? new Uint8Array(out) : new Uint8Array(out.buffer, out.byteOffset, out.byteLength);
  let bin = ''; for (let i = 0; i < bytes.length; i += 32768) bin += String.fromCharCode.apply(null, bytes.subarray(i, i + 32768));
  return btoa(bin);
};
window.__bones = (t) => { window.render(t); const out = {};
  for (const {o, cr} of creatures) { out[o.id] = {}; for (const [n, b] of Object.entries(cr.bones)) out[o.id][n] = b.getWorldPosition(new THREE.Vector3()).toArray(); }
  return out; };
window.__sceneReady = true;
window.render(0);
"""


ORIGIN = "https://iris.local"
THREE_ROOT = Path(__file__).resolve().parents[3] / "node_modules" / "three"
# Blender's exchange formats (owner 2026-12-08: "handle all file types that blender typically
# uses"). `.blend` itself is Blender's memory dump - no reader exists outside Blender.
LOADERS = {".glb": ("GLTFLoader", "loaders/GLTFLoader.js"), ".gltf": ("GLTFLoader", "loaders/GLTFLoader.js"),
           ".fbx": ("FBXLoader", "loaders/FBXLoader.js"), ".obj": ("OBJLoader", "loaders/OBJLoader.js"),
           ".stl": ("STLLoader", "loaders/STLLoader.js"), ".ply": ("PLYLoader", "loaders/PLYLoader.js"),
           ".dae": ("ColladaLoader", "loaders/ColladaLoader.js"), ".usdz": ("USDZLoader", "loaders/USDZLoader.js"),
           ".3mf": ("ThreeMFLoader", "loaders/3MFLoader.js")}
EXPORTERS = {"glb": ("GLTFExporter", "exporters/GLTFExporter.js"), "gltf": ("GLTFExporter", "exporters/GLTFExporter.js"),
             "obj": ("OBJExporter", "exporters/OBJExporter.js"), "stl": ("STLExporter", "exporters/STLExporter.js"),
             "ply": ("PLYExporter", "exporters/PLYExporter.js"), "usdz": ("USDZExporter", "exporters/USDZExporter.js")}
EXPORT_MIME = {"glb": "model/gltf-binary", "gltf": "model/gltf+json", "obj": "text/plain", "stl": "model/stl",
               "ply": "application/octet-stream", "usdz": "model/vnd.usdz+zip"}
_SERVE: Dict[str, Any] = {}      # token -> (folder, {alias: real path}) for model files and their siblings


def serve_url(path: Path, ext: str) -> str:
    """A URL the page can load a model from; its folder is served too (a .gltf's .bin and
    textures resolve). A media blob has no extension: it gets an alias with `ext`."""
    import hashlib

    path = Path(path).resolve()
    token = hashlib.sha1(str(path.parent).encode("utf-8")).hexdigest()[:12]
    folder, aliases = _SERVE.setdefault(token, (path.parent, {}))
    name = path.name if path.suffix.lower() == ext else f"{path.name}{ext}"
    if name != path.name:
        aliases[name] = path
    while len(_SERVE) > 64:
        _SERVE.pop(next(iter(_SERVE)))
    return f"{ORIGIN}/file/{token}/{name}"


_TYPES = {".cjs": "text/javascript", ".js": "text/javascript", ".json": "application/json", ".wasm": "application/wasm",
          ".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".webp": "image/webp"}


async def route(r) -> None:
    """The page's network: three.js from node_modules, model files from their folders, data:
    and about: - nothing else (a scene is self-contained)."""
    from urllib.parse import unquote

    url = r.request.url
    if url.startswith(("data:", "about:")):
        await r.continue_()
        return
    try:
        if url.startswith(ORIGIN + "/three/"):
            f = (THREE_ROOT / unquote(url[len(ORIGIN) + 7:].split("?")[0])).resolve()
            ok = str(f).startswith(str(THREE_ROOT.resolve()))
        elif url == ORIGIN + "/sculpt.js":
            f = THREE_ROOT.parents[1] / "lib/workspace/motion/sculpt.js"
            ok = True
        elif url in (ORIGIN + "/three-mesh-bvh.js", ORIGIN + "/three-gpu-pathtracer.js"):
            f = THREE_ROOT.parent / url.rsplit("/", 1)[1][:-3] / "build/index.umd.cjs"
            ok = True
        elif url in (ORIGIN + "/manifold.js", ORIGIN + "/manifold.wasm"):
            f = THREE_ROOT.parent / "manifold-3d" / url.rsplit("/", 1)[1]
            ok = True
        elif url.startswith(ORIGIN + "/file/"):
            token, _, name = url[len(ORIGIN) + 6:].split("?")[0].partition("/")
            folder, aliases = _SERVE.get(token, (None, {}))
            name = unquote(name)
            f = aliases.get(name) or ((folder / name).resolve() if folder else None)
            ok = f is not None and (name in aliases or str(f).startswith(str(Path(folder).resolve())))
        else:
            ok, f = False, None
        if ok and f is not None and f.is_file():
            await r.fulfill(status=200, body=f.read_bytes(), headers={
                "Content-Type": _TYPES.get(f.suffix.lower(), "application/octet-stream"),
                "Access-Control-Allow-Origin": "*"})
            return
    except Exception:  # noqa: BLE001 - a missing file is a 404 for the loader to report
        pass
    if url.startswith(ORIGIN):
        await r.fulfill(status=404, body=b"", headers={"Access-Control-Allow-Origin": "*"})
    else:
        await r.abort()


def html(prog: Dict[str, Any], models: Dict[str, str] = None, *, panorama: str = "") -> str:
    """The page that renders the program: an ES module graph (three r160 + the loaders and
    exporters it needs) served from ORIGIN by `route`; window.__sceneReady turns true once
    every model is loaded."""
    bg = "transparent" if prog.get("background") == "transparent" else (prog.get("background") or "#0b0e14")
    data = json.dumps(prog).replace("</", "<\\/")
    imports = json.dumps({"imports": {"three": f"{ORIGIN}/three/build/three.module.min.js",
                                      "three/addons/": f"{ORIGIN}/three/examples/jsm/"}})
    loaders = json.dumps({k: list(v) for k, v in LOADERS.items()})
    exporters = json.dumps({k: list(v) for k, v in EXPORTERS.items()})
    boot = f"""
import * as THREE from 'three';
window.THREE = THREE;
const LOADERS = {loaders};
window.__EXPORTERS = {exporters};
window.__LOADED = {{}};
try {{
  const objs = (window.__PROG.objects || []);
  window.__pictures = new Map();
  for (const o of [...objs, window.__PROG.ground || {{}}])
    for (const ref of [o.image, o.height_map, o.normal_map, o.roughness_map, ...Object.values(o.material?.maps || {{}})]) {{
    if (!ref || window.__pictures.has(ref)) continue;
    const img = new Image();
    img.src = window.__PROG._pictures?.[ref] ?? ref;
    await img.decode();
    window.__pictures.set(ref, img);
  }}
  if (objs.some(o => o.shape === 'creature')) window.__BGU = await import('three/addons/utils/BufferGeometryUtils.js');
  if (objs.some(o => o.shape === 'creature' && o.surface !== 'parts')) window.__MC = await import('three/addons/objects/MarchingCubes.js');
  for (const [id, url] of Object.entries(window.__MODELS || {{}})) {{
    const ext = '.' + url.split('?')[0].split('.').pop().toLowerCase();
    const [name, path] = LOADERS[ext];
    const mod = await import('three/addons/' + path);
    const res = await new mod[name]().loadAsync(url);
    let obj, clips = [];
    if (res && res.scene) {{ obj = res.scene; clips = res.animations || []; }}
    else if (res && res.isBufferGeometry) {{
      if (!res.attributes.normal) res.computeVertexNormals();
      obj = new THREE.Mesh(res, new THREE.MeshStandardMaterial({{color: '#c8ccd4', roughness: 0.5, vertexColors: !!res.attributes.color}}));
    }} else {{ obj = res; clips = (res && res.animations) || []; }}
    window.__LOADED[id] = {{obj, clips}};
  }}
}} catch (e) {{ window.__sceneError = String(e && e.message || e); }}
"""
    return (f"<!doctype html><html><head><meta charset='utf-8'><style>html,body{{margin:0;background:{bg}}}"
            f"canvas{{display:block;width:100vw;height:100vh}}</style>"
            f"<script type='importmap'>{imports}</script></head><body><canvas id='c' "
            f"width='{int(prog['w'])}' height='{int(prog['h'])}'></canvas>"
            f"<script>window.__PROG={data};window.__MODELS={json.dumps(models or {})};"
            f"window.__PANORAMA={json.dumps(panorama)};window.__sceneReady=false;</script>"
            f"<script type='module'>{boot}\n{_RUNTIME}</script></body></html>")
