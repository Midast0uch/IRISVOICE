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
import time
from typing import Any, Dict

from backend.workspace import board_tools as bt
from backend.workspace import placement
from backend.workspace.board_service import BoardError, get_board_service
from backend.workspace.media import scene3d

logger = logging.getLogger(__name__)

_OBJECT_KEYS = ("id", "shape", "size", "material", "position", "rotation", "scale", "parent", "text", "font_px",
                "height", "image", "spin", "float", "keys", "ease", "src", "format", "fit", "clip", "anim_speed",
                "build", "head", "hair", "colors", "rig", "bones", "clips", "clips_def", "blend_keys",
                "skin", "clothes", "expression", "face_keys", "face", "face_colors", "length", "segments",
                "arms", "retarget", "surface", "face_scale", "height_map", "relief",
                "normal_map", "roughness_map", "normal_strength")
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


def _scene_page(ctx, prog):
    from backend.workspace import video_tools as vt

    # Source edits can bypass scene_edit. Check the mesh budget before allocation.
    errors = scene3d.validate(prog)
    if errors:
        raise BoardError("; ".join(errors[:8]))
    objects = []
    pictures = {}
    for obj in prog["objects"]:
        for key in scene3d.TEXTURE_FIELDS:
            ref = str(obj.get(key) or "")
            if not ref.startswith("media:"):
                continue
            if ref not in pictures:
                data = vt._media_path(ctx, ref).read_bytes()
                mime = ("image/jpeg" if data.startswith(b"\xff\xd8") else "image/webp" if data[8:12] == b"WEBP"
                        else "image/svg+xml" if data.lstrip().startswith(b"<svg") else "image/png")
                pictures[ref] = f"data:{mime};base64," + base64.b64encode(data).decode("ascii")
            obj = {**obj, key: pictures[ref]}
        objects.append(obj)
    return scene3d.html(dict(prog, objects=objects), _models(ctx, prog))


def _textures(ctx, item, changes, data):
    """Pin the pixels and remember explicit plate references. Never infer ownership from identical hashes."""
    from backend.workspace import video_tools as vt

    for key in scene3d.TEXTURE_FIELDS:
        if key not in changes:
            continue
        ref = changes[key]
        item.pop(key + "_source", None)
        if str(ref).startswith("obj:"):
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


def _object(ctx, raw: Dict[str, Any], prog: Dict[str, Any], data) -> Dict[str, Any]:
    o = {k: raw[k] for k in _OBJECT_KEYS if k in raw}
    if not o.get("id"):
        n = int(prog.get("next_id", 1) or 1)
        prog["next_id"] = n + 1
        o["id"] = f"o{n}"
    _textures(ctx, o, raw, data)
    if o.get("shape") == "model":
        if not o.get("src"):
            raise BoardError(f"model {o['id']}: src - the model file (a media: name or a path); formats "
                             f"{sorted(e.lstrip('.') for e in scene3d.LOADERS)}")
        o["format"] = _model_format(ctx, str(o["src"]), str(o.get("format") or ""))
    return o


def _save(ctx, oid: str, obj: Dict[str, Any], prog: Dict[str, Any]) -> Dict[str, Any]:
    errs = scene3d.validate(prog)
    if errs:
        raise BoardError("; ".join(errs[:8]))
    res = get_board_service().upsert(ctx.project_id, object_id=oid, kind="model3d", title=obj["title"],
                                     body=json.dumps(prog), base_version=obj["head_version"], by="agent", group=ctx.turn_id)
    return {"ok": True, "address": bt._addr(oid), "version": res["version"],
            "objects": [o["id"] for o in prog["objects"]], "rigs": [r.get("id") for r in prog["rigs"]],
            "branched": res["branched"],
            "next": ("Concurrent edit saved as a branch. Compare versions before continuing." if res["branched"]
                     else "scene_render to film it (seconds, still_at for one picture, transparent for a layer)")}


def scene_edit(params: Dict[str, Any], ctx: bt.BoardToolContext) -> Dict[str, Any]:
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
            target = str(params.get("id") or "")
            changes = params.get("set") or {k: v for k, v in params.items() if k not in ("op", "object_id", "id", "base_version")}
            for coll in ("objects", "lights", "rigs"):
                for item in prog[coll]:
                    if item.get("id") == target:
                        if coll == "objects":
                            item.update({k: v for k, v in changes.items()
                                         if not (k.endswith("_source") and k[:-7] in scene3d.TEXTURE_FIELDS)})
                            _textures(ctx, item, changes, data)
                        else:
                            item.update(changes)
                        break
                else:
                    continue
                break
            else:
                return _err(f"no object, light or rig {target!r}; ids: "
                            f"{[i.get('id') for c in ('objects', 'lights', 'rigs') for i in prog[c]]}")
        elif op == "remove":
            target = str(params.get("id") or "")
            before = sum(len(prog[c]) for c in ("objects", "lights", "rigs"))
            for coll in ("objects", "lights", "rigs"):
                prog[coll] = [i for i in prog[coll] if i.get("id") != target]
            if sum(len(prog[c]) for c in ("objects", "lights", "rigs")) == before:
                return _err(f"no object, light or rig {target!r}")
        elif op == "camera":
            prog["camera"] = {**(prog.get("camera") or {}),
                              **{k: params[k] for k in ("fov", "position", "target", "orbit", "keys") if k in params}}
        elif op == "settings":
            for k in ("seconds", "background", "fog", "ground", "fps"):
                if k in params:
                    prog[k] = params[k]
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
    size = (int(prog["w"]), int(prog["h"]))
    transparent = bool(params.get("transparent")) or prog.get("background") == "transparent"
    if transparent:
        prog["background"] = "transparent"
    try:
        page = _scene_page(ctx, prog)
    except BoardError as exc:
        return _err(str(exc))
    still_at = params.get("still_at")
    inspection = {"size": list(size), "status": "review_required"}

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
        inspection["scope"] = "Sampled image maps in the camera frustum. Occlusion and artistic intent are not measured."
        stored["inspection"] = inspection
        try:
            sha = vt._media_path(ctx, stored["media"]).name
            if info.get("transparent"):
                sha = get_board_service().put_blob(ctx.project_id, frame.read_bytes(), "image/png")["sha256"]
                info = {"still_at": inspection.get("time", seconds / 2)}
            stored["preview_current"] = get_board_service().set_scene_preview(
                ctx.project_id, obj["id"], obj["head_version"], dict(sha=sha, inspection=inspection, **info))
        except (OSError, BoardError) as exc:
            stored["preview_error"] = str(exc)

    try:
        if still_at is not None:
            out = vt._tmp("scene_still", ".png")
            inspection.update(vt._run_async(_still(page, float(still_at), str(out), size)))
            keep = vt._work_dir() / f"scene_{obj['id']}_{int(time.time() * 1000)}.png"
            keep.write_bytes(out.read_bytes())          # _store moves `out` into the board's media
            stored = vt._store(ctx, out, "image/png", params.get("save_as"), "scene_render",
                               {"scene": bt._addr(obj["id"]), "scene_version": obj["head_version"], "still_at": float(still_at)})
            attach(stored, still_at=float(still_at))
            return {"ok": True, **stored, "image_path": str(keep),
                    "note": "one frame of the scene; read image_path to look at it"}
        out = vt._tmp("scene", ".mov" if transparent else ".mp4")
        vt._run_async(scenes.render_graphic(page, seconds, str(out), size=size, fps=int(prog.get("fps") or 30),
                                            transparent=transparent, gl=True, inspection=inspection))
    except Exception as exc:  # noqa: BLE001 - a failed render is a readable result
        logger.warning("[scene] render failed project=%s: %r", ctx.project_id, exc)
        return _err(f"render failed: {exc}")
    stored = vt._store(ctx, out, "video/quicktime" if transparent else "video/mp4", params.get("save_as"),
                       "scene_render", {"scene": bt._addr(obj["id"]), "scene_version": obj["head_version"], "seconds": seconds})
    frame = vt._tmp("scene_frame", ".png")
    reference = inspection.pop("reference", None)
    try:
        from backend.workspace.media import ffmpeg as ff
        clip = str(vt._media_path(ctx, stored["media"]))
        if reference:
            import io
            from PIL import Image, ImageChops, ImageStat

            # Frame indices avoid seek rounding on the last frame.
            ff.run(["-i", clip, "-vf", f"select=eq(n\\,{inspection['frame']})",
                    "-frames:v", "1", str(frame)], timeout=60, label="scene inspection")
            with Image.open(io.BytesIO(reference)) as raw, Image.open(frame) as decoded:
                if raw.size != decoded.size:
                    raise ValueError("Decoded dimensions differ from render")
                diff = ImageChops.difference(raw.convert("RGB"), decoded.convert("RGB"))
                inspection["mean_absolute_rgb_error_255"] = [round(v, 3) for v in ImageStat.Stat(diff).mean]
            svc = get_board_service()
            inspection["before_sha"] = svc.put_blob(ctx.project_id, reference, "image/png")["sha256"]
            inspection["after_sha"] = svc.put_blob(ctx.project_id, frame.read_bytes(), "image/png")["sha256"]
        else:
            ff.frame_png(clip, seconds / 2, str(frame), width=size[0])
    except Exception as exc:  # noqa: BLE001 - the clip stands without its preview frame
        inspection["comparison_error"] = str(exc)[:180]
        logger.debug("[scene] project=%s preview frame failed: %r", ctx.project_id, exc)
    attach(stored, seconds=seconds, transparent=transparent)
    return {"ok": True, **stored, "seconds": seconds, "transparent": transparent,
            **({"image_path": str(frame)} if frame.exists() else {}),
            "next": "Inspect image_path and inspection before delivery. Use video_edit op=add clip=<media> for a shot."}


async def _still(page_html: str, t: float, out: str, size) -> Dict[str, Any]:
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
            await page.evaluate(f"window.render({float(t)})")
            await page.screenshot(path=out, type="png")
            try:
                return dict(await page.evaluate("window.__textureView()"), time=t, frames_checked=1)
            except Exception as exc:
                return {"unavailable": str(exc)[:160], "time": t}
        finally:
            await browser.close()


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
