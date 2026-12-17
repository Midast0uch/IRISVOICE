"""The agent's 3D scene plate tools (workspace hub T8.5, REQ-25 AC4) - IRIS Scene.

  scene_edit    the scene PLATE (kind model3d): a JSON scene program (media/scene3d.py) - shapes,
                text and image panels, materials, lights, the camera (keys or an orbit), object
                keys, spin and float, and rigs (bone chains posed by keys or solved by IK).
                One edit per call, each a version; batches for objects.
  scene_render  film the scene frame-exact into a clip (or one still) the video tools use as a
                shot or a layer (transparent background keeps alpha); the picture comes back to
                look at.
"""
from __future__ import annotations

import base64
import json
import logging
import re
from dataclasses import replace
from pathlib import Path
from typing import Any, Dict

from backend.workspace import board_tools as bt
from backend.workspace import placement
from backend.workspace.board_service import BoardError, get_board_service
from backend.workspace.media import materials, scene3d

logger = logging.getLogger(__name__)

_OBJECT_KEYS = ("id", "shape", "size", "material", "position", "rotation", "scale", "parent", "text", "font_px",
                "height", "image", "spin", "float", "keys", "ease", "src", "format", "fit", "clip", "anim_speed",
                "build", "head", "hair", "colors", "rig", "bones", "clips", "clips_def", "blend_keys",
                "skin", "clothes", "expression", "face_keys", "face", "face_colors", "length", "segments",
                "arms", "retarget", "surface", "face_scale", "height_map", "relief",
                "normal_map", "roughness_map", "normal_strength", "detail_repeat", "wall", "fill", "liquid",
                "profile", "outline", "holes", "path", "balls", "smooth", "bevel", "depth", "radius", "radius_end",
                "closed", "blend", "detail", "sides", "copies", "stick", "taper", "bulge", "cut", "cloth", "strokes", "water", "floats", "smoke", "flame")
# a model file's format from its first bytes (a media: blob has no extension)
_MAGIC = ((b"glTF", "glb"), (b"Kaydara FBX Binary", "fbx"), (b"ply", "ply"), (b"solid", "stl"))


def _model_format(ctx, src: str, given: str = "") -> str:
    from backend.workspace import video_tools as vt

    if given:
        return str(given).lower().lstrip(".")
    path = vt._media_path(ctx, src)
    ext = path.suffix.lower().lstrip(".")
    if "." + ext in scene3d.LOADERS:
        return ext
    head = path.read_bytes()[:64]
    for magic, fmt in _MAGIC:
        if head.startswith(magic):
            return fmt
    if head.lstrip().startswith(b"{"):
        return "gltf"
    if b"<COLLADA" in head or head.lstrip().startswith(b"<?xml"):
        return "dae"
    return ""


def _models(ctx, prog: Dict[str, Any]) -> Dict[str, str]:
    """id -> the URL the scene page loads each model from."""
    from backend.workspace import video_tools as vt

    out = {}
    for o in prog.get("objects") or []:
        if o.get("shape") == "model":
            out[o["id"]] = scene3d.serve_url(vt._media_path(ctx, str(o["src"])), "." + str(o.get("format")))
        rt = o.get("retarget") if o.get("shape") == "creature" else None
        if isinstance(rt, dict) and rt.get("src"):
            fmt = rt.get("format") or _model_format(ctx, str(rt["src"]))
            out[o["id"] + "__src"] = scene3d.serve_url(vt._media_path(ctx, str(rt["src"])), "." + fmt)
    return out


def _err(msg: str, **extra: Any) -> Dict[str, Any]:
    return {"ok": False, "error": msg, **extra}


def _load(ctx, oid: str, data=None):
    if data is None:
        data = get_board_service().read(ctx.project_id)
    oid = bt._oid(oid, ctx)
    obj = next((o for o in data["objects"] if o["id"] == oid), None)
    if obj is None or obj["kind"] != "model3d":
        raise BoardError(f"no scene plate {bt._addr(oid)} (scene_edit op=create makes one)")
    try:
        prog = json.loads(bt._text_head(ctx, data["heads"].get(oid) or {}) or "")
        assert prog.get("scene") == 1
    except Exception as exc:  # noqa: BLE001
        raise BoardError(f"{bt._addr(oid)} is not a scene program") from exc
    for k in ("objects", "lights", "rigs"):
        prog.setdefault(k, [])
    return obj, prog


def _picture(ctx, ref: str) -> str:
    """Keep a board-local reference so a texture cannot swallow the scene JSON."""
    from backend.workspace import video_tools as vt

    if str(ref).startswith("data:image/"):
        header, _, encoded = str(ref).partition(",")
        if not header.endswith(";base64"):
            return str(ref)
        try:
            data = base64.b64decode(encoded, validate=True)
        except ValueError as exc:
            raise BoardError("Invalid base64 picture") from exc
        blob = get_board_service().put_blob(ctx.project_id, data, header[5:-7])
        return vt._mname(blob["sha256"])
    return vt._mname(vt._media_path(ctx, str(ref)).name)


def _panorama(ctx, ref: str) -> Path:
    """Only project HDR files and this board's media can supply environment light."""
    from backend.workspace import video_tools as vt

    try:
        if ref.startswith("light:"):
            path = materials.light_path(ref[6:])
            if path is None:
                raise BoardError(f"no light {ref[6:]!r} on this PC; one of {sorted(materials.lights())}")
            return path
        if ref.startswith("media:"):
            path = vt._media_path(ctx, ref)
        elif ctx.project_root and ref.lower().endswith(".hdr"):
            path = vt._save_path(ctx, ref)
        else:
            raise BoardError("environment: use none, studio, a project .hdr file or board media")
        length = path.stat().st_size
        if length > 32 * 1024 * 1024:
            raise BoardError("Choose a smaller HDR panorama (32 MiB maximum).")
        # Bound decoded size before RGBELoader allocates pixels, including on raw source edits.
        with path.open("rb") as stream:
            header = stream.read(4096)
        size = re.search(rb"(?m)^\s*-Y\s+(\d+)\s+\+X\s+(\d+)[ \t]*\r?\n", header)
        if (not size or not header.startswith((b"#?RADIANCE", b"#?RGBE"))
                or b"FORMAT=32-bit_rle_rgbe" not in header[:size.start()]
                or length < size.end() + 4):
            raise BoardError("Choose a Radiance .hdr panorama with RGBE pixels.")
        height, width = map(int, size.groups())
        if not 16 <= width <= 4096 or width != height * 2:
            raise BoardError("Use a 2:1 panorama, up to 4096 × 2048 pixels.")
        if not ref.startswith("media:"):
            blob = get_board_service().put_blob(ctx.project_id, path.read_bytes(), "image/vnd.radiance")
            path = get_board_service().blob_path(ctx.project_id, blob["sha256"])
        return path
    except OSError as exc:
        raise BoardError("Cannot read this HDR file. Check the project copy.") from exc


def _lighting(ctx, value) -> str:
    if value in ("none", "studio"):
        return value
    name = re.sub(r"^light[:-]", "", str(value))
    if name in materials.lights():
        return f"light:{name}"
    return "media:" + _panorama(ctx, str(value)).name


def _scene_page(ctx, prog):
    from backend.workspace import video_tools as vt

    # Source edits can bypass scene_edit. Check the mesh budget before allocation.
    errors = scene3d.validate(prog)
    if errors:
        raise BoardError("; ".join(errors[:8]))
    objects = []
    pictures = {}

    def picture(ref):
        if ref not in pictures:
            shelf = ref.startswith(("material:", "library:"))
            path = materials.picture_path(ref) if shelf else vt._media_path(ctx, ref)
            if path is None:
                raise BoardError(f"{ref} is not on this PC (scripts/fetch_material_library.py fetches the base shelf)")
            data = path.read_bytes()
            mime = ("image/jpeg" if data.startswith(b"\xff\xd8") else "image/webp" if data[8:12] == b"WEBP"
                    else "image/svg+xml" if data.lstrip().startswith(b"<svg") else "image/png")
            pictures[ref] = f"data:{mime};base64," + base64.b64encode(data).decode("ascii")
        return ref

    def dress(thing):
        """The stored recipe stays small; only the page gets every value and picture."""
        recipe = thing.get("material") if isinstance(thing, dict) else None
        if not isinstance(recipe, dict) or not (recipe.get("preset") or recipe.get("maps")):
            return thing
        full = materials.resolve(recipe)
        full["maps"] = {k: v if str(v).startswith("data:") else picture(str(v)) for k, v in full["maps"].items()}
        return {**thing, "material": full}

    for obj in prog["objects"]:
        obj = dress(obj)
        for key in scene3d.TEXTURE_FIELDS:
            ref = str(obj.get(key) or "")
            if not ref.startswith(("media:", "obj:")):     # obj: = a pinned plate reference (D40)
                continue
            obj = {**obj, key: picture(ref)}
        objects.append(obj)
    env = prog.get("environment", "none")
    panorama = scene3d.serve_url(_panorama(ctx, env), "") if env.startswith(("media:", "light:")) else ""
    return scene3d.html(dict(prog, objects=objects, ground=dress(prog.get("ground")), _pictures=pictures), _models(ctx, prog), panorama=panorama)


def _textures(ctx, item, changes, data):
    """Pin the pixels and remember explicit plate references. Never infer ownership from identical hashes."""
    from backend.workspace import video_tools as vt

    for key in scene3d.TEXTURE_FIELDS:
        if key not in changes:
            continue
        ref = changes[key]
        item.pop(key + "_source", None)
        from backend.workspace import plateref
        parsed = plateref.parse(ref)
        if parsed and (parsed[1] or parsed[2] or not (data["heads"].get(ref) or {}).get("blob")):
            # D40: a design, a layer or a pinned version stays a reference, resolved at render.
            pinned = plateref.pin(ctx.project_id, str(ref))
            head = vt._media_path(ctx, pinned).read_bytes()[:16]
            if not (head.startswith((b"\x89PNG", b"\xff\xd8\xff")) or head[8:12] == b"WEBP"):
                raise BoardError(f"{key} needs a picture; {pinned} is not one")
            item[key] = pinned
        elif str(ref).startswith("obj:"):
            head = data["heads"].get(ref) or {}
            blob = head.get("blob") or {}
            if not blob.get("sha256") or blob.get("mime") not in ("image/png", "image/jpeg", "image/webp"):
                raise BoardError(f"{key} needs an exported picture on this board. Use image_export then its plate.")
            meta = head.get("meta") or {}
            binding = {"plate": ref, "version": head["n"]}
            program = (meta.get("lineage") or {}).get("program") or ""
            design, _, revision = program.rpartition("@v")
            if design and revision == str(meta.get("from_version")) and ref.startswith(design + "-render"):
                binding.update(design=design, design_version=meta["from_version"], layer=meta.get("layer"))
            item[key + "_source"] = binding
            item[key] = vt._mname(blob["sha256"])
        else:
            item[key] = _picture(ctx, ref) if ref else ref


def _recipe(ctx, recipe, data):
    """A material as the scene keeps it: a saved recipe copied in, every own picture pinned."""
    from backend.workspace import library

    if isinstance(recipe, str):          # material="oak" names a preset
        recipe = {"preset": recipe}
    if not isinstance(recipe, dict) or not (recipe.get("preset") or recipe.get("maps")):
        return recipe
    try:
        out = dict(materials.expand(recipe, library.items()))
    except ValueError as exc:
        raise BoardError(str(exc)) from exc
    if isinstance(out.get("maps"), dict):
        held: Dict[str, Any] = {}
        for key, ref in out["maps"].items():
            held[key] = ref
            if ref and ref != "none" and not str(ref).startswith(("material:", "library:")):
                one: Dict[str, Any] = {}
                _textures(ctx, one, {"image": ref}, data)
                held[key] = one["image"]
        out["maps"] = held
    return out


def _ignored(params: Dict[str, Any]) -> Dict[str, Any]:
    """{"ignored": ...} when objects carry fields no object has. They were dropped in silence, and the tool then
    complained that what it had thrown away was missing (2026-12-16)."""
    batch = [o for o in [*(params.get("objects") or []), params.get("object")] if isinstance(o, dict)]
    found = sorted({k for o in batch for k in o if k not in _OBJECT_KEYS and k != "set"})
    return {"ignored": f"fields no object has, so they did nothing: {', '.join(found[:12])}"} if found else {}


def _object(ctx, raw: Dict[str, Any], prog: Dict[str, Any], data) -> Dict[str, Any]:
    o = {k: raw[k] for k in _OBJECT_KEYS if k in raw}
    if not o.get("id"):
        n = int(prog.get("next_id", 1) or 1)
        prog["next_id"] = n + 1
        o["id"] = f"o{n}"
    _textures(ctx, o, raw, data)
    if "material" in o:
        o["material"] = _recipe(ctx, o["material"], data)
    if o.get("shape") == "model":
        if not o.get("src"):
            raise BoardError(f"model {o['id']}: src - the model file (a media: name or a path); formats "
                             f"{sorted(e.lstrip('.') for e in scene3d.LOADERS)}")
        o["format"] = _model_format(ctx, str(o["src"]), str(o.get("format") or ""))
    return o


_LIGHT_KEYS = ("environment_intensity", "environment_rotation", "environment_show", "tone", "exposure")


def _floor(ctx, prog: Dict[str, Any], data) -> None:
    """ground="oak" or ground={material: ...}: the floor takes the same recipes as an object."""
    ground = prog.get("ground")
    if isinstance(ground, str) and not ground.startswith("#"):
        ground = {"material": ground}
    if isinstance(ground, dict) and ground.get("material"):
        prog["ground"] = {**ground, "material": _recipe(ctx, ground["material"], data)}


def _save(ctx, oid: str, obj: Dict[str, Any], prog: Dict[str, Any]) -> Dict[str, Any]:
    errs = scene3d.validate(prog)
    if errs:
        raise BoardError("; ".join(errs[:8]))
    res = get_board_service().upsert(ctx.project_id, object_id=oid, kind="model3d", title=obj["title"],
                                     body=json.dumps(prog), base_version=obj["head_version"],
                                     expected_head=obj["head_version"], by="agent", group=ctx.turn_id)
    return {"ok": True, "address": bt._addr(oid), "version": res["version"],
            "objects": [o["id"] for o in prog["objects"]], "rigs": [r.get("id") for r in prog["rigs"]],
            "branched": res["branched"],
            "next": ("Concurrent edit saved as a branch. Compare versions before continuing." if res["branched"]
                     else "scene_render to film it (seconds, still_at for one picture, transparent for a layer)")}


def _missing_id(op: str, target: str, prog: Dict[str, Any]) -> str:
    """The update/remove miss, with the exact form. Live iris-507 (2026-12-15): "no object,
    light or rig ''" 18 times in one step - the id sat inside objects=[...] or ids=[...],
    and the message never said it is a top-level argument."""
    ids = [i.get("id") for c in ("objects", "lights", "rigs") for i in prog.get(c) or []]
    head = f"no object, light or rig {target!r}" if target else f"{op} needs the item's id"
    example = ("id='caption', position=[0, -0.4, 0]" if op == "update" else "id='caption'")
    many = " Several at once: objects=[{id, ...}, ...]." if op == "update" else ""
    return (f"{head}. Name an item with the top-level argument id: "
            f"scene_edit(object_id=..., op='{op}', {example}).{many} ids: {ids}")


def _update_item(ctx, prog: Dict[str, Any], data, target: str, changes: Dict[str, Any]) -> bool:
    """Change only the given fields of one object, light or rig. False: no such id."""
    for coll in ("objects", "lights", "rigs"):
        for item in prog[coll]:
            if item.get("id") != target:
                continue
            if coll == "objects":
                if "stroke" in changes:
                    changes = dict(changes)
                    stroke = changes.pop("stroke")
                    prior = item.get("strokes") or []
                    changes["strokes"] = prior[:-1] if stroke == "undo" else [*prior, stroke]
                if isinstance(changes.get("material"), str):
                    changes = {**changes, "material": {"preset": changes["material"]}}
                if isinstance(changes.get("material"), dict):
                    old, new = item.get("material") or {}, changes["material"]
                    if new.get("preset") and new["preset"] != old.get("preset"):
                        old = {}       # another preset is another material, not a mix of two
                    merged = {**old, **new}
                    if isinstance(old.get("maps"), dict) and isinstance(new.get("maps"), dict):
                        merged["maps"] = {**old["maps"], **new["maps"]}
                    changes = {**changes, "material": _recipe(ctx, merged, data)}
                item.update({k: v for k, v in changes.items()
                             if not (k.endswith("_source") and k[:-7] in scene3d.TEXTURE_FIELDS)})
                _textures(ctx, item, changes, data)
            else:
                item.update(changes)
            return True
    return False


_CAMERA_KEYS = ("fov", "position", "target", "orbit", "keys")


def scene_edit(params: Dict[str, Any], ctx: bt.BoardToolContext) -> Dict[str, Any]:
    if not params.get("op"):
        return _err('Missing required field "op". Use "op":"create" for a new scene. '
                    'For changes give the scene object_id and op=add, update, remove, camera or settings.')
    # Some tool calls quote a JSON array. Iterating that string made one
    # empty object per character before validation (598 candle).
    for key in ("objects", "lights"):
        batch = params.get(key)
        if batch is None:
            continue
        if isinstance(batch, str):
            try:
                batch = json.loads(batch)
            except (ValueError, RecursionError):
                return _err(f"{key} needs a JSON array of objects")
            params = {**params, key: batch}
        if key == "objects" and isinstance(batch, list) and len(batch) > scene3d.OBJECTS_MAX:
            return _err(f"objects: at most {scene3d.OBJECTS_MAX}")
        if not isinstance(batch, list) or not all(isinstance(item, dict) for item in batch):
            return _err(f"{key} needs a JSON array of objects")
    res = _scene_edit(params, ctx)
    return {**res, **_ignored(params)} if params.get("op") in ("create", "add", "update") else res


def _scene_edit(params: Dict[str, Any], ctx: bt.BoardToolContext) -> Dict[str, Any]:
    from backend.workspace.video_tools import _size_of

    svc = get_board_service()
    op = str(params.get("op") or "")
    try:
        data = svc.read(ctx.project_id)
        if op == "create":
            title = str(params.get("title") or "").strip()
            if not title:
                return _err("create needs a title")
            size = _size_of(params.get("size") or "landscape")
            if size is None:
                return _err("size is landscape, vertical, square, 4k or WxH like 1920x1080")
            prog = scene3d.new_program(size[0], size[1], float(params.get("seconds") or 4),
                                       str(params.get("background") or "#0b0e14"))
            for raw in params.get("objects") or []:
                prog["objects"].append(_object(ctx, raw, prog, data))
            if params.get("lights"):      # the author's lights replace the default ones
                prog["lights"] = [dict(li, id=li.get("id") or f"light{n}") for n, li in enumerate(params["lights"], 1)
                                  if isinstance(li, dict)]
            if isinstance(params.get("camera"), dict):
                prog["camera"] = {**(prog.get("camera") or {}),
                                  **{k: params["camera"][k] for k in _CAMERA_KEYS if k in params["camera"]}}
            if "environment" in params:
                prog["environment"] = _lighting(ctx, params["environment"])
            for k in ("contact_shading", "ground", "fog", *_LIGHT_KEYS):
                if k in params:
                    prog[k] = params[k]
            _floor(ctx, prog, data)
            errs = scene3d.validate(prog)
            if errs:
                return _err("; ".join(errs[:8]))
            res = svc.upsert(ctx.project_id, kind="model3d", title=title, body=json.dumps(prog), by="agent",
                             source={"turn_id": ctx.turn_id}, group=ctx.turn_id,
                             layout=placement.place_new(data["objects"], "model3d"))
            return {"ok": True, "address": bt._addr(res["object"]["id"]), "version": res["version"],
                    "lights": [li["id"] for li in prog["lights"]],
                    "next": "scene_edit op=add objects=[{shape, size, material, position, keys ...}], then scene_render"}
        oid = bt._oid(params.get("object_id"), ctx)
        obj, prog = _load(ctx, oid, data)
        if params.get("base_version") not in (None, obj["head_version"]):
            return _err(f"Scene is now v{obj['head_version']}. Reopen before editing.")
        if op == "add":
            batch = params.get("objects") or ([params.get("object")] if params.get("object") else [])
            for raw in batch:
                if isinstance(raw, dict):
                    prog["objects"].append(_object(ctx, raw, prog, data))
            for li in params.get("lights") or []:
                prog["lights"].append(dict(li, id=li.get("id") or f"light{len(prog['lights']) + 1}"))
            for rg in params.get("rigs") or []:
                prog["rigs"].append(dict(rg, id=rg.get("id") or f"rig{len(prog['rigs']) + 1}"))
            if not (batch or params.get("lights") or params.get("rigs")):
                return _err("add needs objects=[...], lights=[...] or rigs=[...]")
        elif op == "update":
            skip = ("op", "object_id", "id", "base_version", "set", "camera")
            items = [i for k in ("objects", "lights", "rigs") for i in (params.get(k) or []) if isinstance(i, dict)]
            if params.get("id"):
                items = [{"id": params["id"], **(params.get("set") or {k: v for k, v in params.items() if k not in skip})}]
            cam = params.get("camera") if isinstance(params.get("camera"), dict) else {}
            for it in items or ([] if cam else [{}]):
                target = str(it.get("id") or "")
                changes = it["set"] if isinstance(it.get("set"), dict) else {k: v for k, v in it.items() if k != "id"}
                if "changed" in changes:
                    return _err("Put fields beside id, e.g. lights=[{id:'key', intensity:2}]. "
                                "The changed wrapper has no effect. Nothing was saved.")
                if target == "camera":
                    cam = {**cam, **changes}
                elif not _update_item(ctx, prog, data, target, changes):
                    return _err(_missing_id("update", target, prog))      # nothing is saved: all or none
            if cam:
                prog["camera"] = {**(prog.get("camera") or {}), **{k: cam[k] for k in _CAMERA_KEYS if k in cam}}
        elif op == "remove":
            target = str(params.get("id") or "")
            before = sum(len(prog[c]) for c in ("objects", "lights", "rigs"))
            for coll in ("objects", "lights", "rigs"):
                prog[coll] = [i for i in prog[coll] if i.get("id") != target]
            if sum(len(prog[c]) for c in ("objects", "lights", "rigs")) == before:
                return _err(_missing_id("remove", target, prog))
        elif op == "camera":
            nested = params.get("camera")
            if nested is not None and not isinstance(nested, dict):
                return _err("camera needs an object with position, target, fov, orbit or keys")
            values = {**(nested or {}), **params}
            cam = {k: values[k] for k in _CAMERA_KEYS if k in values}
            if not cam:
                return _err("camera needs position, target, fov, orbit or keys={position:[[time,[x,y,z]],...]}")
            prog["camera"] = {**(prog.get("camera") or {}), **cam}
        elif op == "settings":
            if "environment" in params:
                prog["environment"] = _lighting(ctx, params["environment"])
            for k in ("seconds", "background", "contact_shading", "fog", "ground", "fps", *_LIGHT_KEYS):
                if k in params:
                    prog[k] = params[k]
            _floor(ctx, prog, data)
            if params.get("size"):
                size = _size_of(params["size"])
                if size is None:
                    return _err("size is landscape, vertical, square, 4k or WxH like 1920x1080")
                prog["w"], prog["h"] = size
        else:
            return _err("op is create, add, update, remove, camera or settings")
        return _save(ctx, oid, obj, prog)
    except BoardError as exc:
        return _err(str(exc))


def _framing_advice(f: Dict[str, Any]) -> List[str]:
    """The picture's composition faults in words, each with its cure (iris-560, 564, 570: a local model put a
    small table far away, and the wall ended inside the picture)."""
    out = []
    for item in f.get("split_copies", []):
        out.append(f"{item['id']}.copies[{item['below']}] lies entirely below {item['surface']} "
                   f"(top is {item['gap']:.3g} below its surface), while copy {item['above']} is above. "
                   "Copy offsets are local. Group rotation also rotates their positions. "
                   "Check the source transform if unintended.")
    if buried := f.get("buried"):
        out.append(f"{buried['cover']} is opaque, with {buried['below']:.3g} of its {buried['height']:.3g} m "
                   f"below the floor. It hides {', '.join(buried['parts'])}. Check the floor and base height. "
                   "Place parts on the outside of a solid or use glass for a transparent enclosure. Render again.")
    elif f.get("hidden"):
        pairs = ", ".join(f"{h['id']} behind {h['cover']}" for h in f["hidden"])
        out.append(f"No visible samples for {pairs}. If these should show, move the camera or objects, "
                   "or use the glass preset for a see-through shell. Render again to check.")
    if f.get("closer"):
        out.append(f"The things you built span only {round(100 * f['things'])} % of the picture: they look small and far. "
                   f"Move closer: scene_edit op=camera position={f['closer']} (same target), then render again.")
    if f.get("walls") and f.get("empty", 0) > .02 and f.get("empty_sides"):
        out.append(f"The wall ends inside the picture ({', '.join(f['empty_sides'])}): {round(100 * f['empty'])} % of it shows "
                   "nothing. " + ("If moving closer does not cover it, make" if out else "Make") + " the wall larger.")
    return out


def _floating_advice(ids: List[str]) -> List[str]:
    """What touches nothing, with the cure."""
    if not ids:
        return []
    return [f"These things touch nothing and hang in the air: {', '.join(ids[:12])}{' ...' if len(ids) > 12 else ''}. Stand each "
            "on what carries it with stick={to: that object's id, side: 'top', at: [x, z]} (the engine finds the surface), or "
            "correct its position, then render again. Leave only what is meant to fly."]


def scene_render(params: Dict[str, Any], ctx: bt.BoardToolContext) -> Dict[str, Any]:
    """Film the scene (or one still at still_at seconds) -> a media clip or picture."""
    from backend.workspace import video_tools as vt
    from backend.workspace.media import scenes

    try:
        obj, prog = _load(ctx, bt._oid(params.get("object_id"), ctx))
    except BoardError as exc:
        return _err(str(exc))
    if not prog["objects"] and not prog["rigs"]:
        return _err("the scene is empty: scene_edit op=add objects first")
    seconds = float(params.get("seconds") or prog.get("seconds") or 4)
    if not 0.1 <= seconds <= scene3d.SECONDS_MAX:
        return _err(f"seconds: 0.1..{scene3d.SECONDS_MAX:.0f}")
    prog = dict(prog, seconds=seconds)
    stage = params.get("stage", "preview")
    if stage not in ("draft", "preview", "production", "master"):
        return _err("stage must be draft, preview, production or master")
    delivery = stage in ("production", "master")
    if stage == "draft":
        prog.update({k: max(2, int(prog[k]) // 4 * 2) for k in ("w", "h")})
    size = (int(prog["w"]), int(prog["h"]))
    transparent = bool(params.get("transparent")) or prog.get("background") == "transparent"
    lossless = transparent or stage == "master"
    still_at = params.get("still_at")
    quality = params.get("quality", "fast")
    if quality not in ("fast", "final") or (quality == "final" and still_at is None):
        return _err("Choose fast for clips or specify still_at for final lighting.")
    if quality == "final":
        prog["__finalStill"] = True
    suffix = ".png" if still_at is not None else ".mov" if lossless else ".mp4"
    if delivery and params.get("save_as") and Path(params["save_as"]).suffix.lower() != suffix:
        return _err(f"This {stage} render requires a {suffix} destination.")
    # Keep a review copy on the board. Delivery copies wait for verification
    # and the version-checked attachment below.
    storage = replace(ctx, project_root=None) if delivery else ctx
    if transparent:
        prog["background"] = "transparent"
    try:
        page = _scene_page(ctx, prog)
    except BoardError as exc:
        return _err(str(exc))
    # "complete" = every check ran; attach() lowers it to "incomplete". It was the constant
    # "review_required", which every reply quoted as a doubt about a good render (iris-503, 508).
    inspection = {"size": list(size), "stage": stage, "status": "complete",
                  "environment": prog.get("environment", "none"),
                  "contact_shading": prog.get("contact_shading", False)}

    def attach(stored, **info):
        # Rendering can outlive the source revision. The media remains usable
        # even if the preview cannot be attached to the current scene.
        stored["scene_version"] = obj["head_version"]
        peak = inspection.get("peak")
        inspection["guidance"] = (
            "Inspect the marked view for texture stretch. Increase source detail or adjust framing if unintended."
            if peak and peak["pixels_per_texel"] > 1 else
            "No projected image sample. Inspect the frame manually." if not peak else
            "Check lighting, materials and motion manually.")
        inspection["scope"] = (
            "Camera samples checked against the nearest mesh depth. Thin edges and translucent surfaces need review."
            if inspection.get("depth_size") else "No depth-tested texture samples available.")
        stored["inspection"] = inspection
        problem = inspection.get("unavailable") or inspection.get("comparison_error")
        if inspection.get("alpha_changed_pixels"):
            problem = "Alpha changed in the encoded frame."
        if still_at is None and not inspection.get("after_sha"):
            problem = problem or "Missing frame comparison."
        if problem:
            inspection["status"] = "incomplete"
        try:
            sha = vt._media_path(ctx, stored["media"]).name
            if info.get("transparent"):
                sha = get_board_service().put_blob(ctx.project_id, frame.read_bytes(), "image/png")["sha256"]
                info = {"still_at": inspection.get("time", seconds / 2)}
            stored["preview_current"] = get_board_service().set_scene_preview(
                ctx.project_id, obj["id"], obj["head_version"], dict(sha=sha, inspection=inspection, **info))
        except (OSError, BoardError) as exc:
            stored["preview_error"] = str(exc)
        if not delivery:
            return
        if not stored.get("preview_current"):
            problem = problem or stored.get("preview_error") or "The scene changed while rendering."
        if problem:
            stored.update(ok=False, error=f"Delivery held for review. {problem}")
            return
        if ctx.project_root:
            import os
            import shutil
            from tempfile import NamedTemporaryFile

            try:
                dest = vt._save_path(ctx, params.get("save_as") or Path("iris-media") / out.name)
                dest.parent.mkdir(parents=True, exist_ok=True)
                # Publish only a complete copy. Linking also refuses to replace
                # an existing file if another render finished in the meantime.
                with NamedTemporaryFile(dir=dest.parent, delete=False) as tmp:
                    temp_path = Path(tmp.name)
                try:
                    shutil.copyfile(vt._media_path(ctx, stored["media"]), temp_path)
                    os.link(temp_path, dest)
                finally:
                    temp_path.unlink(missing_ok=True)
                stored["file"] = str(dest)
            except (OSError, BoardError) as exc:
                stored.update(ok=False, error=f"Could not save {stage} copy. {exc}")
        elif params.get("save_as"):
            stored.update(ok=False, error="Choose a project folder to save the delivery copy.")

    try:
        if still_at is not None:
            out = vt._tmp("scene_still", ".png")
            args = (page, float(still_at), str(out), size, transparent)
            inspection.update(vt._run_async(_still(*args, final=True) if quality == "final" else _still(*args)))
            keep = vt._tmp("scene_inspection", ".png")
            if delivery:
                from PIL import Image
                with Image.open(out) as still:
                    if still.size != size:
                        inspection["comparison_error"] = "Still dimensions differ from the scene."
                    still.verify()
            keep.write_bytes(out.read_bytes())          # _store moves `out` into the board's media
            stored = vt._store(storage, out, "image/png", params.get("save_as"), "scene_render",
                               {"scene": bt._addr(obj["id"]), "scene_version": obj["head_version"], "stage": stage, "still_at": float(still_at)})
            if inspection.get("lighting"):
                stored["lighting"] = inspection["lighting"]
            attach(stored, still_at=float(still_at))
            framing = inspection.get("framing") or {}
            advice = _framing_advice(framing) + _floating_advice(inspection.get("floating") or [])
            if inspection.get("bakes"):
                stored["bakes"] = inspection["bakes"]
                for bake in stored["bakes"]:
                    advice.extend(bake["problems"])
            camera_obstructed = framing.get("blocked") or framing.get("near_share", 0) > .5
            if camera_obstructed:
                cause = (f"inside the solid {framing['blocked']}" if framing.get("blocked") else
                         f"too close to one surface covering {framing['near_share']:.0%} of the picture")
                advice = [f"Camera {cause}. Move it outside and above the obstruction with scene_edit op=camera "
                          "position and target, then render again."]
            if camera_obstructed or framing.get("buried"):
                stored["camera_blocked"] = True
            return {"ok": True, **stored, **({"framing": advice} if advice else {}), "image_path": str(keep),
                    "note": "one frame of the scene"}
        out = vt._tmp("scene", suffix)
        vt._run_async(scenes.render_graphic(page, seconds, str(out), size=size, fps=int(prog.get("fps") or 30),
                                            transparent=lossless, gl=True, inspection=inspection))
    except Exception as exc:  # noqa: BLE001 - a failed render is a readable result
        logger.warning("[scene] render failed project=%s: %r", ctx.project_id, exc)
        return _err(f"render failed: {exc}")
    stored = vt._store(storage, out, "video/quicktime" if lossless else "video/mp4", params.get("save_as"),
                       "scene_render", {"scene": bt._addr(obj["id"]), "scene_version": obj["head_version"], "stage": stage, "seconds": seconds})
    frame = vt._tmp("scene_frame", ".png")
    reference = inspection.pop("reference", None)
    neighbor = inspection.pop("neighbor", None)
    try:
        from backend.workspace.media import ffmpeg as ff
        clip = str(vt._media_path(ctx, stored["media"]))
        if delivery:
            probe = ff.probe(clip)
            video = probe["video"] or {}
            fps = int(prog.get("fps") or 30)
            # Clip boundaries land on the nearest frame.
            if ((video.get("width"), video.get("height")) != size or video.get("fps") != fps
                    or abs(probe["duration"] - seconds) > .5 / fps + .001
                    or (lossless and video.get("codec") != "png")
                    or (transparent and not video.get("alpha"))):
                raise ValueError("Encoded dimensions, timing, codec or alpha differ from the scene")
        if reference:
            import io
            from PIL import Image, ImageChops, ImageStat

            from tempfile import TemporaryDirectory

            # Decode one adjacent pair in a single pass. Frame indices avoid
            # seek rounding and keep the inspected camera and time identical.
            at = inspection["frame"]
            first = max(0, at - 1) if neighbor else at
            count = 2 if neighbor else 1
            with TemporaryDirectory(dir=frame.parent) as folder:
                ff.run(["-i", clip, "-vf", f"select=between(n\\,{first}\\,{first+count-1})",
                        "-frames:v", str(count), "-fps_mode", "passthrough", str(Path(folder)/"%d.png")],
                       timeout=60, label="scene inspection")
                (Path(folder)/f"{at-first+1}.png").replace(frame)
                with Image.open(io.BytesIO(reference)) as raw, Image.open(frame) as decoded:
                    if raw.size != decoded.size:
                        raise ValueError("Decoded dimensions differ from render")
                    diff = ImageChops.difference(raw.convert("RGB"), decoded.convert("RGB"))
                    inspection["mean_absolute_rgb_error_255"] = [round(v, 3) for v in ImageStat.Stat(diff).mean]
                    if lossless and diff.getbbox():
                        raise ValueError("Lossless frame differs from the render")
                    if transparent:
                        if "A" not in decoded.getbands():
                            raise ValueError("Encoded frame has no alpha channel")
                        alpha = ImageChops.difference(raw.convert("RGBA").getchannel("A"), decoded.getchannel("A"))
                        inspection["alpha_changed_pixels"] = raw.width * raw.height - alpha.histogram()[0]
                    if neighbor:
                        other = first + 1 if at == first else first
                        with Image.open(io.BytesIO(neighbor)) as src, Image.open(Path(folder)/f"{other-first+1}.png") as dst:
                            original = ImageChops.difference(raw.convert("L"), src.convert("L"))
                            encoded = ImageChops.difference(decoded.convert("L"), dst.convert("L"))
                            delta = ImageChops.difference(original, encoded)
                            inspection["motion_frames"] = [first, first+1]
                            inspection["motion_luma_error_255"] = round(ImageStat.Stat(delta).mean[0], 3)
            svc = get_board_service()
            inspection["before_sha"] = svc.put_blob(ctx.project_id, reference, "image/png")["sha256"]
            inspection["after_sha"] = svc.put_blob(ctx.project_id, frame.read_bytes(), "image/png")["sha256"]
        else:
            ff.frame_png(clip, seconds / 2, str(frame), width=size[0])
    except Exception as exc:  # noqa: BLE001 - the clip stands without its preview frame
        inspection["comparison_error"] = str(exc)[:180]
        logger.debug("[scene] project=%s preview frame failed: %r", ctx.project_id, exc)
    camera = prog.get("camera") or {}
    orbit = camera.get("orbit")
    positions = (camera.get("keys") or {}).get("position") or []
    stored["camera_moves"] = (bool(orbit.get("turns", 1)) if isinstance(orbit, dict) else
                              any(k[0] < seconds and k[1] != nxt[1] for k, nxt in zip(positions, positions[1:])))
    attach(stored, seconds=seconds, transparent=lossless)
    return {"ok": True, **stored, "seconds": seconds, "transparent": transparent,
            **({"image_path": str(frame)} if frame.exists() else {}),
            "next": "Inspect image_path and inspection before delivery. Use video_edit op=add clip=<media> for a shot."}


def lighting_preview(project_id: str, object_id: str, version: int, environment: str,
                     part: str = "", roughness=None, clearcoat=None, contact_shading=None) -> bytes:
    """Preview frame zero without writing a revision, preview binding or media asset."""
    from tempfile import TemporaryDirectory
    from backend.workspace.video_tools import _run_async

    ctx = bt.BoardToolContext(project_id=project_id)
    obj, prog = _load(ctx, object_id)
    if obj["head_version"] != version:
        raise BoardError("The scene changed. Reopen it before previewing lighting.")
    if not prog["objects"] and not prog["rigs"]:
        raise BoardError("Add an object to see how light falls on it.")
    try:
        w, h = int(prog["w"]), int(prog["h"])
        if min(w, h) <= 0:
            raise BoardError("Scene dimensions must be positive.")
        scale = min(1, 960 / max(w, h))
        size = max(1, round(w * scale)), max(1, round(h * scale))
        prog.update(environment=environment, w=size[0], h=size[1])
        if contact_shading is not None:
            prog["contact_shading"] = contact_shading
        if roughness is not None or clearcoat is not None:
            item = next((o for o in prog["objects"] if o.get("id") == part), None)
            if not item or item.get("shape") in ("model", "image", "text", "character", "creature"):
                raise BoardError("Select a mesh primitive to preview its surface.")
            material = item.setdefault("material", {})
            if roughness is not None:
                material["roughness"] = roughness
            if clearcoat is not None:
                material["clearcoat"] = clearcoat
        page = _scene_page(ctx, prog)
        with TemporaryDirectory() as folder:
            path = Path(folder) / "preview.png"
            _run_async(_still(page, 0, str(path), size, prog.get("background") == "transparent"))
            return path.read_bytes()
    except BoardError:
        raise
    except Exception as exc:
        logger.warning("[scene] lighting preview failed project=%s scene=%s: %r", project_id, object_id, exc)
        raise BoardError("Lighting preview unavailable. Check the scene and local renderer.") from exc


async def _still(page_html: str, t: float, out: str, size, transparent: bool = False, *,
                 final: bool = False) -> Dict[str, Any]:
    import asyncio
    from playwright.async_api import async_playwright

    from backend.workspace.media import chromium

    async with async_playwright() as pw:
        browser = await chromium.launch_renderer(pw, True, final_still=final)
        try:
            page = await browser.new_page(viewport={"width": size[0], "height": size[1]}, device_scale_factor=1)
            await page.route("**/*", scene3d.route)
            await page.set_content(page_html)
            await page.wait_for_function("window.__sceneReady === true", timeout=120000)
            err = await page.evaluate("window.__sceneError || null")
            if err:
                raise RuntimeError(f"scene failed to load: {err}")
            await page.evaluate(f"window.render({float(t)})")
            lighting = {}
            if final:
                try:
                    async with asyncio.timeout(200):
                        lighting = await page.evaluate("window.__finalStill()")
                except TimeoutError as exc:
                    raise RuntimeError("Final lighting timed out. Use draft size or fast lighting.") from exc
            await page.screenshot(path=out, type="png", omit_background=transparent)
            try:
                view = dict(await page.evaluate("window.__textureView()"), time=t, frames_checked=1)
                if lighting:
                    view["lighting"] = lighting
                texts = await page.evaluate("window.__textView(true)")
                view.update(await page.evaluate("""() => {
                    const framing = window.__framing();
                    return {framing, floating: window.__floating(framing)};
                }"""))
                view["bakes"] = await page.evaluate("window.__bakes()")
                return dict(view, texts=texts) if texts else view
            except Exception as exc:
                return {"unavailable": str(exc)[:160], "time": t}
        finally:
            await browser.close()


def inspection_mesh(project_id: str, object_id: str, params: dict) -> bytes:
    """Transient GLB for the live viewport. Resolve assets from the saved revision only."""
    from backend.workspace.video_tools import _run_async

    ctx = bt.BoardToolContext(project_id=project_id)
    obj, prog = _load(ctx, object_id)
    if obj["head_version"] != params.get("version"):
        raise BoardError("Scene changed. Reopen before inspecting.")
    try:
        # Keep the editor's inspection light and backdrop out of production renders.
        prog.update(w=512, h=512, contact_shading=False, environment="none", __plateInspection=True)
        for part in prog["objects"]:
            for ref in (part.get("src"), (part.get("retarget") or {}).get("src")):
                if ref and not str(ref).startswith(("media:", "obj:")):
                    raise BoardError("Import the model into this board to inspect it.")
        page = _scene_page(ctx, prog)
        return _run_async(_export(page, "glb", (512, 512)))
    except BoardError:
        raise
    except Exception as exc:
        logger.warning("[scene] inspection failed project=%s scene=%s: %r", project_id, object_id, exc)
        raise BoardError("Could not prepare live geometry. Check scene assets and the local renderer.") from exc


async def _export(page_html: str, fmt: str, size) -> bytes:
    import base64 as _b64

    from playwright.async_api import async_playwright

    from backend.workspace.media import chromium

    async with async_playwright() as pw:
        browser = await chromium.launch_renderer(pw, True)
        try:
            page = await browser.new_page(viewport={"width": size[0], "height": size[1]}, device_scale_factor=1)
            await page.route("**/*", scene3d.route)
            await page.set_content(page_html)
            await page.wait_for_function("window.__sceneReady === true", timeout=120000)
            err = await page.evaluate("window.__sceneError || null")
            if err:
                raise RuntimeError(f"scene failed to load: {err}")
            return _b64.b64decode(await page.evaluate("(f) => window.__exportScene(f)", fmt))
        finally:
            await browser.close()


def scene_export(params: Dict[str, Any], ctx: bt.BoardToolContext) -> Dict[str, Any]:
    """The scene as a 3D file another app opens: GLB / glTF (with animations), OBJ, STL, PLY, USDZ."""
    from backend.workspace import video_tools as vt

    fmt = str(params.get("format") or "glb").lower().lstrip(".")
    if fmt not in scene3d.EXPORTERS:
        return _err(f"format is one of {sorted(scene3d.EXPORTERS)} (.blend is Blender's own format - "
                    "Blender opens the glb)")
    try:
        obj, prog = _load(ctx, bt._oid(params.get("object_id"), ctx))
        page = _scene_page(ctx, prog)
        data = vt._run_async(_export(page, fmt, (640, 360)))
    except Exception as exc:  # noqa: BLE001 - a failed export is a readable result
        return _err(f"export failed: {exc}")
    if not data:
        return _err("export produced an empty file")
    out = vt._tmp("scene_export", f".{fmt}")
    out.write_bytes(data)
    stored = vt._store(ctx, out, scene3d.EXPORT_MIME[fmt], params.get("save_as"), "scene_export",
                       {"scene": bt._addr(obj["id"]), "scene_version": obj["head_version"], "format": fmt})
    # _store moves the temp file into the board's media; hand back where the file now lives
    return {"ok": True, **stored, "format": fmt, "bytes": len(data),
            "path": stored.get("file") or str(vt._media_path(ctx, stored["media"]))}


HANDLERS = {"scene_edit": scene_edit, "scene_render": scene_render, "scene_export": scene_export}
