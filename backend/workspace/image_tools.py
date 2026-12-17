"""The agent's image plate tools (workspace hub T8.2, REQ-25 AC1, D28).

  image_edit    the image PLATE: a layered design program, one edit per call (each a version)
  image_export  draw it to PNG / JPG / WebP at any scale, put it on the board, and return
                the picture to look at

Layers are the same kinds as the video's (text, image, shape, html) with transform, effects,
masks, crop and real blend modes between layers (imagecomp.py).
"""
from __future__ import annotations

import asyncio
import copy
import json
import logging
import os
import re
import time
from pathlib import Path
from typing import Any, Dict, Optional

from backend.workspace import board_tools as bt
from backend.workspace import placement
from backend.workspace.board_service import BoardError, get_board_service
from backend.workspace.media import imagecomp

logger = logging.getLogger(__name__)

SIZES = {"square": (1080, 1080), "portrait": (1080, 1350), "story": (1080, 1920), "landscape": (1920, 1080),
         "poster": (2480, 3508), "banner": (1500, 500), "thumbnail": (1280, 720), "og": (1200, 630)}
LAYER_KEYS = ("type", "x", "y", "w", "h", "scale", "rotation", "opacity", "blend", "effects", "mask", "crop",
              "hidden", "text", "sub", "kicker", "style", "src", "fit", "radius", "shape", "fill", "stroke",
              "stroke_w", "html", "name")
LAYERS_MAX = 200


def _err(msg: str, **extra: Any) -> Dict[str, Any]:
    return {"ok": False, "error": msg, **extra}


def _input_err(msg: str, **extra: Any) -> Dict[str, Any]:
    """A refusal that says how to fix the input. The fix list marks it as input feedback, not
    tool failure, so a correctable mistake does not spend the tool's failure budget and ban it
    for the rest of the turn (tool_decision._input_feedback; B16/B17, 2026-12-08)."""
    return {"ok": False, "error": msg, "fix": [msg], **extra}


def _canvas_size(value: Any) -> Optional[tuple]:
    """A size name ("portrait"), a pair [w, h], or text ("1080x1350", "[1080, 1350]")."""
    from backend.workspace.video_tools import parse_wh

    if isinstance(value, str) and value.strip().lower() in SIZES:
        return SIZES[value.strip().lower()]
    if isinstance(value, dict):
        value = [value.get("w") or value.get("width"), value.get("h") or value.get("height")]
    if isinstance(value, (list, tuple)) and len(value) == 2:
        try:
            w, h = int(value[0]), int(value[1])
        except (TypeError, ValueError):
            return None
        return (w, h) if (16 <= w <= 8192 and 16 <= h <= 8192) else None
    got = parse_wh(value)
    return (got[0], got[1]) if got else None


def _load(ctx, oid: str, *, drawing=False):
    data = get_board_service().read(ctx.project_id)
    obj = next((o for o in data["objects"] if o["id"] == oid), None)
    if obj and obj["kind"] == "code":
        raise BoardError(f"{bt._addr(oid)} is code. Edit it with board_update, then use image_edit "
                         "op=rebuild on the image address, or op=from_code on this code for a new design.")
    if obj is None or obj["kind"] != "image":
        raise BoardError(f"no image plate {bt._addr(oid)} (image_edit op=create makes one)")
    body = bt._text_head(ctx, data["heads"].get(oid) or {}) or ""
    if drawing and body.lstrip().startswith("<svg") and "data-layer=" in body:
        from xml.etree import ElementTree
        try:
            svg = ElementTree.fromstring(body)
            _, _, w, h = map(float, re.split(r"[\s,]+", svg.attrib["viewBox"].strip()))
            if not (1 <= w <= 8192 and 1 <= h <= 8192):
                raise ValueError
        except (KeyError, ValueError, ElementTree.ParseError) as exc:
            raise BoardError("Drawing requires valid SVG and a viewBox up to 8192 per side") from exc
        return obj, {"w": round(w), "h": round(h), "drawing_svg": body, "layers": []}
    try:
        prog = json.loads(body)
        assert prog.get("image") == 1
    except Exception as exc:  # noqa: BLE001
        raise BoardError(f"{bt._addr(oid)} is a picture file, not a design program") from exc
    prog.setdefault("layers", [])
    return obj, prog


def isolate(run: Dict[str, Any], layer: str) -> Dict[str, Any]:
    """One layer of a design (or drawing) alone on a transparent canvas of the same size.
    Shared by image_export layer= and plate references (#layer), so both agree."""
    if "drawing_svg" in run:
        from xml.etree import ElementTree
        svg = ElementTree.fromstring(run["drawing_svg"])
        groups = [g for g in svg if "data-layer" in g.attrib]
        matches = [g for g in groups if g.get("data-layer") == layer]
        if len(matches) != 1:
            raise BoardError("Choose a unique drawing layer: " + ", ".join(g.get("data-layer") for g in groups))
        for g in groups:
            if g is not matches[0]:
                svg.remove(g)
        matches[0].attrib.pop("display", None)
        return {**run, "drawing_svg": ElementTree.tostring(svg, encoding="unicode")}
    matches = [l for l in run["layers"] if layer in (l.get("id"), l.get("name"))]
    if len(matches) != 1:
        raise BoardError("Choose a unique layer id or name")
    return {**run, "bg": "transparent", "layers": [dict(matches[0], hidden=False)]}


def _next_id(prog: Dict[str, Any]) -> str:
    n = int(prog.get("next_id", 1) or 1)
    prog["next_id"] = n + 1
    return f"l{n}"


def _check_layer(ctx, ly: Dict[str, Any]) -> None:
    from backend.workspace import video_tools as vt

    if ly.get("type") == "image":
        vt._media_path(ctx, str(ly.get("src") or ""))      # the picture must exist (a media: name or a file)
    errs = imagecomp.validate({"w": 64, "h": 64, "layers": [ly]})
    if errs:
        raise BoardError("; ".join(e.replace("layers[0]", "layer") for e in errs))


def _pixel_change(path: Path, png: bytes, width: int, height: int) -> Dict[str, Any]:
    """Compare two same-size PNGs. Bounds are right and bottom exclusive."""
    from io import BytesIO

    try:
        from PIL import Image, ImageChops
    except ImportError:
        return {"status": "unavailable"}
    try:
        with Image.open(path, formats=["PNG"]) as old, Image.open(BytesIO(png), formats=["PNG"]) as new:
            if old.size != new.size:
                return {"status": "resized", "before": list(old.size), "after": list(new.size)}
            if new.size != (width, height) or width * height > 4096 ** 2:
                return {"status": "invalid size"}
            with ImageChops.difference(old.convert("RGBA"), new.convert("RGBA")) as diff:
                bounds = diff.getbbox(alpha_only=False)
                return {"status": "changed" if bounds else "identical", "bounds_xyxy": bounds}
    except (OSError, TypeError, ValueError, Image.DecompressionBombError):
        return {"status": "unavailable"}


def _drawn_from(ctx, prog: Dict[str, Any], snapshot) -> Dict[str, Any]:
    """Which code plate a design was drawn from, and whether that code is this turn's and still current. A
    later step of the turn proves its export with this: the step that made the plates is gone (iris-561)."""
    src = next((o for o in snapshot["objects"] if o["id"] == prog.get("code_plate")), None)
    if not src:
        return {}
    return {"drawn_from": {"code": bt._addr(src["id"]), "current": prog.get("code_version") == src["head_version"],
                           "this_turn": bool(ctx.turn_id) and (src.get("source") or {}).get("turn_id") == ctx.turn_id}}


def image_edit(params: Dict[str, Any], ctx: bt.BoardToolContext) -> Dict[str, Any]:
    svc = get_board_service()
    op = str(params.get("op") or "")
    if op in ("from_code", "rebuild"):
        from backend.workspace import video_tools as vt
        oid = bt._oid(params.get("object_id"), ctx)
        if op == "from_code":
            wh = _canvas_size(params.get("size") or "landscape")
            if not wh or not all(16 <= v <= 4096 for v in wh):
                return _input_err("Use a code canvas between 16 and 4096 pixels per side")
            prog = {"image": 1, "w": wh[0], "h": wh[1], "bg": params.get("bg") or "transparent",
                    "code_plate": oid, "layers": []}
        else:
            obj, prog = _load(ctx, oid)
            if params.get("base_version") not in (None, obj["head_version"]):
                return _input_err(f"Design is now v{obj['head_version']}. Reopen before rebuilding.")
        source_id = prog.get("code_plate")
        if params.get("_source_plate") and source_id != params["_source_plate"]:
            return _input_err("This design uses another code plate. Check its code_source before rebuilding.")
        snapshot = svc.read(ctx.project_id)
        src = next((o for o in snapshot["objects"] if o["id"] == source_id), None)
        if not src:
            return _input_err("from_code needs a JavaScript code plate. rebuild needs its image plate.")
        if src["kind"] != "code":
            return _input_err(f"{bt._addr(source_id)} is a {src['kind']} plate. Use board_add kind=code "
                              "with the complete JavaScript body, then from_code with the returned address.")
        source = bt._text_head(ctx, snapshot["heads"][source_id])
        if not source:
            return _input_err("The JavaScript plate is empty")
        origin = src.get("source") or {}
        if params.get("_original") and origin.get("library_sha"):
            import hashlib
            if hashlib.sha256(source.strip().encode()).hexdigest() == origin["library_sha"]:
                return _input_err(
                    f"Plate {bt._addr(source_id)} still matches the library. For original artwork "
                    "use board_update on this code plate with edits=[{old:exact source,new:replacement}] "
                    "to change the composition for the brief, then render the edited plate.")
        t = float(params.get("time", prog.get("time", 0)))
        try:
            frames = vt._run_async(imagecomp.code_layers(source, prog["w"], prog["h"], t,
                                                         vt.program_pictures(ctx, source),
                                                         vt.program_clips(ctx, source)))
        except Exception as exc:
            return _input_err(f"Code plate {source_id} at {t}s: {str(exc)[:500] or type(exc).__name__}")
        if op == "rebuild" and set(prog.get("outputs", [])) != set(frames):
            return _input_err("Output names changed. Use from_code for a new stack or keep the original names.")
        changes = {"changed": [], "unchanged": [], "unbound": [], "unknown": []}
        pixels = {}
        for name, (png, hidden) in frames.items():
            linked = [l for l in prog["layers"] if l.get("output") == name and l["type"] == "image"]
            if op == "rebuild" and not linked:
                changes["unbound"].append(name)
                continue
            sha = svc.put_blob(ctx.project_id, png, "image/png")["sha256"]
            media = vt._mname(sha)
            if op == "from_code":
                prog["layers"].append(dict(id=_next_id(prog), type="image", name=name, w=1, h=1, output=name,
                                           **({"hidden": True} if hidden else {})))
                linked.append(prog["layers"][-1])
            else:
                previous = linked[0].get("output_sha")
                if (not isinstance(previous, str) or not re.fullmatch("[0-9a-f]{64}", previous)
                        or any(l.get("output_sha") != previous for l in linked)):
                    changes["unknown"].append(name)
                elif previous == sha:
                    changes["unchanged"].append(name)
                else:
                    changes["changed"].append(name)
                    pixels[name] = _pixel_change(svc.blob_path(ctx.project_id, previous), png, prog["w"], prog["h"])
            for layer in linked:
                layer.update(src=media, output_sha=sha)
        if len(changes["unbound"]) == len(frames):
            return _input_err("All generated layers were removed or replaced. Use from_code for a new design.")
        prog.update(time=t, code_version=src["head_version"], outputs=list(frames))
        create = op == "from_code"
        res = svc.upsert(ctx.project_id, kind="image", object_id=None if create else oid,
                         title=(params.get("title") or src["title"]) if create else obj["title"],
                         base_version=None if create else obj["head_version"], body=imagecomp.dumps(prog),
                         expected_head=obj["head_version"] if params.get("_source_plate") else params.get("_repair_head"),
                         by="agent", group=ctx.turn_id,
                         layout=placement.place_new(snapshot["objects"], "image") if create else None)
        target = res["object"]["id"]
        if create:
            svc.link(ctx.project_id, source_id, target, "produced", by="agent", group=ctx.turn_id)
        return {"ok": True, "address": bt._addr(target), "version": res["version"], "branched": res["branched"],
                **({"output_bytes": changes, "source_pixels": pixels,
                    "next": ("Concurrent edit saved as a branch. Compare before using it." if res["branched"]
                             else "Check changed source bounds (right and bottom exclusive) against intent. "
                                  "Export and inspect the composite separately.")} if not create else {}),
                "design": imagecomp.summary(prog), "code_version": prog["code_version"], **_drawn_from(ctx, prog, snapshot),
                "media": {l["output"]: l["src"] for l in prog["layers"] if l.get("output") and l.get("src")}}
    if op == "create":
        title = str(params.get("title") or "").strip()
        if not title:
            return _err("create needs a title")
        size = params.get("size") or "landscape"
        wh = _canvas_size(size)
        if wh is None:
            return _input_err(f"size: one of {list(SIZES)}, [w, h], or 'WxH' text; got {size!r}")
        w, h = wh
        prog = {"image": 1, "w": w, "h": h, "bg": params.get("bg") or "#04050c", "layers": []}
        if params.get("html") or params.get("object_id"):
            from bs4 import BeautifulSoup, Comment
            source = params.get("html")
            if params.get("object_id"):
                page = bt._oid(params["object_id"], ctx)
                snapshot = svc.read(ctx.project_id)
                if not any(o["id"] == page and o["kind"] == "page" for o in snapshot["objects"]):
                    return _input_err("Use a page plate as the HTML source")
                source = bt._text_head(ctx, snapshot["heads"].get(page) or {})
            doc = BeautifulSoup(source or "", "html.parser")
            if doc.find(["script", "canvas", "iframe"]):
                return _input_err("Use static HTML with named data-layer siblings. Supply a rendered canvas as an image.")
            styles = "".join(str(s.extract()) for s in doc.find_all("style"))
            names = set()
            for tag in (doc.body or doc).children:
                if isinstance(tag, Comment) or not str(tag).strip() or tag.name == "head":
                    continue
                name = (tag.get("data-layer") or "").strip() if tag.name else ""
                if not name or name in names or tag.find(attrs={"data-layer": True}):
                    return _input_err("Give each top-level element a unique data-layer name. Keep layers as siblings.")
                names.add(name)
                if len(names) > 32:
                    return _input_err("Split the composition into groups of up to 32 HTML layers")
                prog["layers"].append(dict(id=_next_id(prog), name=name, type="html", w=1, h=1, html=str(tag)))
            if not names:
                return _input_err("Provide at least one data-layer element")
            prog["styles"] = styles
        errs = imagecomp.validate(prog)
        if errs:
            return _input_err("; ".join(errs))
        res = svc.upsert(ctx.project_id, kind="image", title=title, body=imagecomp.dumps(prog), by="agent",
                         source={"turn_id": ctx.turn_id}, group=ctx.turn_id,
                         layout=placement.place_new(svc.read(ctx.project_id)["objects"], "image"))
        if params.get("object_id"):
            svc.link(ctx.project_id, page, res["object"]["id"], "produced", by="agent", group=ctx.turn_id)
        return {"ok": True, "address": bt._addr(res["object"]["id"]), "version": res["version"],
                "design": imagecomp.summary(prog)}
    oid = bt._oid(params.get("object_id"), ctx)
    obj, prog = _load(ctx, oid)
    if params.get("base_version") not in (None, obj["head_version"]):
        return _input_err(f"Design is now v{obj['head_version']}. Reopen before editing.")

    def find(lid: Any) -> int:
        lid = str(lid or "").removeprefix("layer:")
        k = next((n for n, l in enumerate(prog["layers"]) if l.get("id") == lid or l.get("name") == lid), None)
        if k is None:
            raise BoardError(f"no layer {lid!r}; layers: {[l.get('id') for l in prog['layers']]}")
        return k

    def apply(op: str, p: Dict[str, Any]) -> None:
        if op == "layer_add":
            if len(prog["layers"]) >= LAYERS_MAX:
                raise BoardError(f"at most {LAYERS_MAX} layers")
            ly = {k: p[k] for k in LAYER_KEYS if k in p and p[k] is not None}
            if not ly or "layer" in p:
                raise BoardError("Supply new layer fields. For an existing layer use op='layer_update' "
                                 "with layer and changed fields in the same object.")
            ly.setdefault("type", "text")
            _check_layer(ctx, ly)
            ly["id"] = _next_id(prog)
            if p.get("index") is not None:
                prog["layers"].insert(max(0, min(int(p["index"]), len(prog["layers"]))), ly)
            else:
                prog["layers"].append(ly)
        elif op == "layer_update":
            k = find(p.get("layer"))
            if "body" in p or "code" in p or not any(key in p for key in LAYER_KEYS):
                raise BoardError("Give the changed fields beside layer, e.g. opacity=0.8 or effects={'hue': 30}. "
                                 "Use board_open for inspection. Change body only on the source via board_update.")
            ly = {**prog["layers"][k], **{kk: p[kk] for kk in LAYER_KEYS if kk in p}}
            ly = {kk: v for kk, v in ly.items() if v is not None}
            if "src" in p or ly.get("type") != "image":
                ly.pop("output", None)
                ly.pop("output_sha", None)
            _check_layer(ctx, ly)
            prog["layers"][k] = ly
        elif op == "layer_remove":
            prog["layers"].pop(find(p.get("layer")))
        elif op == "layer_move":                # z-order: 0 = bottom
            ly = prog["layers"].pop(find(p.get("layer")))
            prog["layers"].insert(max(0, min(int(p.get("to", len(prog["layers"]))), len(prog["layers"]))), ly)
        elif op == "layer_duplicate":
            src = copy.deepcopy(prog["layers"][find(p.get("layer"))])
            src["id"] = _next_id(prog)
            src.update({kk: p[kk] for kk in ("x", "y") if kk in p})
            prog["layers"].append(src)
        elif op == "settings":
            if not p.get("size") and "bg" not in p:
                raise BoardError("settings changes size or bg. Use board_open(object_id=address) to inspect.")
            if p.get("size"):
                wh = _canvas_size(p["size"])
                if wh is None:
                    raise BoardError(f"size: one of {list(SIZES)}, [w, h], or 'WxH' text; "
                                     f"got {p['size']!r}")
                prog["w"], prog["h"] = wh
            if "bg" in p:
                cover = imagecomp.covering_layer(prog)
                if cover and not p.get("size"):
                    raise BoardError(f"bg would change nothing you can see: layer {cover['id']} "
                                     f"({cover.get('name') or 'shape'}, fill {cover['fill']}) covers the whole canvas. "
                                     f"Use op=layer_update layer={cover['id']} fill={p['bg']!r}")
                prog["bg"] = p["bg"]
        else:
            raise BoardError("Use board_open(object_id=address) to inspect layers and code_source. "
                             "image_edit op is create, from_code, rebuild, layer_add, layer_update, "
                             "layer_remove, layer_move, layer_duplicate or settings")

    try:
        if isinstance(params.get("layers"), list):          # many edits in ONE call, one version
            if not params["layers"]:
                return _input_err("Supply at least one layer operation.")
            for i, el in enumerate(params["layers"]):
                if not isinstance(el, dict):
                    return _input_err(f"layers[{i}] must be an object")
                try:
                    apply(str(el.get("op") or "layer_add"), el)
                except (BoardError, ValueError, TypeError) as exc:
                    return _input_err(f"layers[{i}]: {exc} (nothing saved)")
        else:
            apply(op, params)
    except (BoardError, ValueError, TypeError) as exc:
        return _input_err(str(exc))
    errs = imagecomp.validate(prog)
    if errs:
        return _input_err("this edit would break the design: " + "; ".join(errs))
    from backend.workspace import plateref
    try:
        pinned = plateref.pin_program(ctx.project_id, prog)    # D40: references save pinned
    except BoardError as exc:
        return _input_err(str(exc))
    res = svc.upsert(ctx.project_id, object_id=oid, kind="image", title=obj["title"], body=imagecomp.dumps(prog),
                     expected_head=params.get("_repair_head"),
                     base_version=obj["head_version"], by="agent", group=ctx.turn_id)
    return {"ok": True, "address": bt._addr(oid), "version": res["version"], "branched": res["branched"],
            "changed": res["version"] != obj["head_version"],
            "design": imagecomp.summary(prog),
            **({"references_pinned": [p for _, p in pinned][:plateref.REFS_SHOWN]} if pinned else {})}


def _export_dir() -> Path:
    d = Path(os.environ.get("IRIS_IMAGE_EXPORT_DIR") or (Path.home() / "Pictures" / "IRIS"))
    d.mkdir(parents=True, exist_ok=True)
    return d


def design_preview(project_id: str, oid: str, params: dict):
    """Render a revision-local trial without saving a media asset or advancing the head."""
    from math import isfinite
    from tempfile import TemporaryDirectory
    from backend.workspace import video_tools as vt
    from backend.workspace.media import scenes

    ctx = bt.BoardToolContext(project_id=project_id)
    obj, prog = _load(ctx, oid)
    if obj["head_version"] != params.get("version"):
        raise BoardError("This design changed. Reopen it before checking the edges.")
    try:
        if prog["w"] * prog["h"] > 16777216:
            raise BoardError("Full-resolution review supports up to 16 megapixels.")
        edits = params.get("edits") or {}
        allowed = {"x", "y", "rotation", "scale", "opacity", "hidden", "blend", "effects"}
        layers = {ly["id"]: ly for ly in prog["layers"]}
        if not isinstance(edits, dict) or not edits.keys() <= layers.keys():
            raise BoardError("Select existing layers for this revision.")
        for key, patch in edits.items():
            if not isinstance(patch, dict) or not patch.keys() <= allowed:
                raise BoardError("Preview accepts placement and appearance edits only.")
            for field in ("x", "y", "scale", "rotation", "opacity"):
                if field in patch and (type(patch[field]) not in (int, float) or not isfinite(patch[field])):
                    raise BoardError(f"Use a finite number for {field}.")
            if patch.get("scale", 1) <= 0 or not 0 <= patch.get("opacity", 1) <= 1:
                raise BoardError("Use positive scale and opacity between zero and one.")
            layers[key].update(patch)
        errors = imagecomp.validate(prog)
        if errors:
            raise BoardError("; ".join(errors[:3]))
        visible = [ly["id"] for ly in prog["layers"] if not ly.get("hidden")]
        pair = params.get("pair")
        indices = None
        if pair is not None:
            if (not isinstance(pair, list) or len(pair) != 2 or pair[0] == pair[1]
                    or any(visible.count(key) != 1 for key in pair)):
                raise BoardError("Choose two different visible layers.")
            indices = [visible.index(key) for key in pair]
        for ly in prog["layers"]:
            if ly.get("type") == "image":
                if not (str(ly.get("src")).startswith("media:") or str(ly.get("src")).startswith("obj:")):
                    raise BoardError("Import the image into this board before previewing it.")
                ly["src"] = str(vt._media_path(ctx, ly["src"]))
        with TemporaryDirectory() as folder:
            path = Path(folder) / "trial.png"
            measure = vt._run_async(imagecomp.render(prog, str(path), brand=scenes.brand_color(),
                                                     overlap=indices, highlight=bool(indices)))
            if indices:
                if not measure or measure.get("unavailable"):
                    raise BoardError("Edge inspection unavailable. Try rendering the composite first.")
                measure["front"] = visible[max(indices)]
            return path.read_bytes(), measure
    except BoardError:
        raise
    except Exception as exc:
        logger.warning("[image] preview failed project=%s object=%s: %r", project_id, oid, exc)
        raise BoardError("Could not preview this design. Verify its sources and layer settings.") from exc


def image_export(params: Dict[str, Any], ctx: bt.BoardToolContext) -> Dict[str, Any]:
    from backend.workspace import video_tools as vt
    from backend.workspace.media import scenes

    svc = get_board_service()
    oid = bt._oid(params.get("object_id"), ctx)
    obj, prog = _load(ctx, oid, drawing=True)
    fmt = str(params.get("format") or "png").lower().replace("jpg", "jpeg")
    if fmt not in ("png", "jpeg", "webp"):
        return _err("format is png, jpg or webp")
    scale = max(0.25, min(float(params.get("scale") or 1), 4.0))
    if "drawing_svg" in prog and (max(prog["w"], prog["h"]) * scale > 8192
                                  or prog["w"] * prog["h"] * scale**2 > 16777216
                                  or min(prog["w"], prog["h"]) * scale < 1):
        return _input_err("Choose a drawing scale within 1–8192 pixels per side and 16 megapixels")
    run = copy.deepcopy(prog)
    layer = str(params.get("layer") or "").strip()
    pair = params.get("overlap")
    indices = []
    if pair is not None:
        if (layer or fmt != "png" or "drawing_svg" in run or not isinstance(pair, list)
                or len(pair) != 2 or not all(isinstance(s, str) and s.strip() for s in pair)):
            return _input_err("Use overlap=[name1,name2] on a full design PNG.")
        if prog["w"] * prog["h"] * scale**2 > 16777216:
            return _input_err("Use a scale of 16 megapixels or less for overlap inspection.")
        visible = [l for l in run["layers"] if not l.get("hidden")]
        for key in pair:
            matches = [i for i, l in enumerate(visible) if key in (l.get("id"), l.get("name"))]
            if len(matches) != 1 or matches[0] in indices:
                return _input_err("Choose two distinct visible layer IDs or unique names.")
            indices.append(matches[0])
    if layer:
        try:
            run = isolate(run, layer)
        except BoardError as exc:
            return _input_err(str(exc))
    for ly in run["layers"]:
        if ly.get("type") == "image":
            ly["src"] = str(vt._media_path(ctx, str(ly["src"])))
    name = re.sub(r"\s+", " ", re.sub(r"[^A-Za-z0-9 _.-]+", " ", str(params.get("name") or obj["title"]))).strip() or "IRIS image"
    ext = {"png": ".png", "jpeg": ".jpg", "webp": ".webp"}[fmt]
    out = _export_dir() / f"{name}{ext}"
    if out.exists():
        out = _export_dir() / f"{name} {time.strftime('%Y-%m-%d %H%M%S')}{ext}"
    t0 = time.perf_counter()
    with vt._RENDER_SLOTS:
        cut: list = []
        measure = asyncio.run(imagecomp.render(run, str(out), fmt, scale, scenes.brand_color(), overlap=indices,
                                               cut_text=cut))
    took = time.perf_counter() - t0
    data = out.read_bytes()
    mime = {"png": "image/png", "jpeg": "image/jpeg", "webp": "image/webp"}[fmt]
    blob = svc.put_blob(ctx.project_id, data, mime)
    exp_id = f"{oid}-render"
    title = f"{obj['title']} (render)"
    if layer:
        import hashlib
        exp_id += "-" + hashlib.sha256(layer.encode()).hexdigest()[:12]
        title = f"{obj['title']} / {layer}"[:60]
    snapshot = svc.read(ctx.project_id)
    lay = next((o["layout"] for o in snapshot["objects"] if o["id"] == exp_id), None)
    previous = snapshot["heads"].get(exp_id) or {}
    previous_sha = (previous.get("blob") or {}).get("sha256")
    w, h = int(prog["w"] * scale), int(prog["h"] * scale)
    delta = {"status": "no baseline"}
    if previous_sha:
        if previous_sha == blob["sha256"]:
            delta = {"status": "identical"}
        elif fmt == "png":
            delta = _pixel_change(svc.blob_path(ctx.project_id, previous_sha), data, w, h)
        else:
            delta = {"status": "unavailable"}
        delta["from_design"] = (previous.get("meta") or {}).get("from_version")
        delta["from_render"] = previous.get("n")
    delta["to_design"] = obj["head_version"]
    res = svc.upsert(ctx.project_id, object_id=exp_id, kind="image", title=title,
                     blob=dict(blob, name=out.name), meta={"path": str(out), "from_version": obj["head_version"], "export_pixels": delta,
                                                           **({"layer": layer} if layer else {}),
                                                           "lineage": vt._lineage(ctx, oid, obj, prog)},
                     by="agent", source={"turn_id": ctx.turn_id}, group=ctx.turn_id,
                     layout=None if lay else placement.place_new(svc.read(ctx.project_id)["objects"], "image"))
    svc.link(ctx.project_id, oid, exp_id, "produced", by="agent", group=ctx.turn_id)
    vt._index(ctx, vt._mname(blob["sha256"]), "image_export",
              {"design": bt._addr(oid), "from_version": obj["head_version"], **({"layer": layer} if layer else {})})
    if params.get("save_as") and ctx.project_root:
        try:
            dest = vt._save_path(ctx, params["save_as"])
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(data)
        except (OSError, BoardError) as exc:
            return _err(str(exc))
    logger.info("[image] export project=%s plate=%s fmt=%s scale=%.2f bytes=%d took=%.1fs",
                ctx.project_id, oid, fmt, scale, len(data), took)
    return {"ok": True, "path": str(out), "image_path": str(out), "plate": bt._addr(exp_id), "version": res["version"],
            "export_pixels": delta, **_drawn_from(ctx, prog, snapshot),
            **({"cut_text": cut} if cut else {}),
            **({"overlap": {"layers": pair, "front": pair[indices.index(max(indices))], **measure}}
               if indices else {}),
            "media": vt._mname(blob["sha256"]), "size": [w, h], "bytes": len(data), "render_seconds": round(took, 1),
            "note": "read what this result reports before you call it done"}


HANDLERS = {"image_edit": image_edit, "image_export": image_export}
