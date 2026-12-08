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


def _load(ctx, oid: str):
    data = get_board_service().read(ctx.project_id)
    obj = next((o for o in data["objects"] if o["id"] == oid), None)
    if obj is None or obj["kind"] != "image":
        raise BoardError(f"no image plate {bt._addr(oid)} (image_edit op=create makes one)")
    try:
        prog = json.loads((data["heads"].get(oid) or {}).get("body") or "")
        assert prog.get("image") == 1
    except Exception as exc:  # noqa: BLE001
        raise BoardError(f"{bt._addr(oid)} is a picture file, not a design program") from exc
    prog.setdefault("layers", [])
    return obj, prog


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


def image_edit(params: Dict[str, Any], ctx: bt.BoardToolContext) -> Dict[str, Any]:
    svc = get_board_service()
    op = str(params.get("op") or "")
    if op == "create":
        title = str(params.get("title") or "").strip()
        if not title:
            return _err("create needs a title")
        size = params.get("size") or "landscape"
        if isinstance(size, str) and size not in SIZES:
            from backend.workspace.video_tools import parse_wh

            size = parse_wh(size) or size     # "1920x1080" (B6 2026-12-07: refused, looped)
        if isinstance(size, str):
            if size not in SIZES:
                return _err(f"size is one of {list(SIZES)} or [w, h]")
            w, h = SIZES[size]
        else:
            w, h = int(size[0]), int(size[1])
        prog = {"image": 1, "w": w, "h": h, "bg": params.get("bg") or "#04050c", "layers": []}
        errs = imagecomp.validate(prog)
        if errs:
            return _err("; ".join(errs))
        res = svc.upsert(ctx.project_id, kind="image", title=title, body=imagecomp.dumps(prog), by="agent",
                         source={"turn_id": ctx.turn_id}, group=ctx.turn_id,
                         layout=placement.place_new(svc.read(ctx.project_id)["objects"], "image"))
        return {"ok": True, "address": bt._addr(res["object"]["id"]), "version": res["version"],
                "design": imagecomp.summary(prog)}
    oid = bt._oid(params.get("object_id"), ctx)
    obj, prog = _load(ctx, oid)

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
            ly.setdefault("type", "text")
            _check_layer(ctx, ly)
            ly["id"] = _next_id(prog)
            if p.get("index") is not None:
                prog["layers"].insert(max(0, min(int(p["index"]), len(prog["layers"]))), ly)
            else:
                prog["layers"].append(ly)
        elif op == "layer_update":
            k = find(p.get("layer"))
            ly = {**prog["layers"][k], **{kk: p[kk] for kk in LAYER_KEYS if kk in p}}
            ly = {kk: v for kk, v in ly.items() if v is not None}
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
            if p.get("size"):
                s = p["size"]
                w, h = SIZES[s] if isinstance(s, str) and s in SIZES else (int(s[0]), int(s[1]))
                prog["w"], prog["h"] = w, h
            if "bg" in p:
                prog["bg"] = p["bg"]
        else:
            raise BoardError("op is create, layer_add, layer_update, layer_remove, layer_move, layer_duplicate "
                             "or settings")

    try:
        if isinstance(params.get("layers"), list):          # many edits in ONE call, one version
            for i, el in enumerate(params["layers"]):
                if not isinstance(el, dict):
                    return _err(f"layers[{i}] must be an object")
                try:
                    apply(str(el.get("op") or "layer_add"), el)
                except (BoardError, ValueError, TypeError) as exc:
                    return _err(f"layers[{i}]: {exc} (nothing saved)")
        else:
            apply(op, params)
    except (BoardError, ValueError, TypeError) as exc:
        return _err(str(exc))
    errs = imagecomp.validate(prog)
    if errs:
        return _err("this edit would break the design: " + "; ".join(errs))
    res = svc.upsert(ctx.project_id, object_id=oid, kind="image", title=obj["title"], body=imagecomp.dumps(prog),
                     by="agent", group=ctx.turn_id)
    return {"ok": True, "address": bt._addr(oid), "version": res["version"], "design": imagecomp.summary(prog)}


def _export_dir() -> Path:
    d = Path(os.environ.get("IRIS_IMAGE_EXPORT_DIR") or (Path.home() / "Pictures" / "IRIS"))
    d.mkdir(parents=True, exist_ok=True)
    return d


def image_export(params: Dict[str, Any], ctx: bt.BoardToolContext) -> Dict[str, Any]:
    from backend.workspace import video_tools as vt
    from backend.workspace.media import scenes

    svc = get_board_service()
    oid = bt._oid(params.get("object_id"), ctx)
    obj, prog = _load(ctx, oid)
    fmt = str(params.get("format") or "png").lower().replace("jpg", "jpeg")
    if fmt not in ("png", "jpeg", "webp"):
        return _err("format is png, jpg or webp")
    scale = max(0.25, min(float(params.get("scale") or 1), 4.0))
    run = copy.deepcopy(prog)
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
        asyncio.run(imagecomp.render(run, str(out), fmt, scale, scenes.brand_color()))
    took = time.perf_counter() - t0
    data = out.read_bytes()
    mime = {"png": "image/png", "jpeg": "image/jpeg", "webp": "image/webp"}[fmt]
    blob = svc.put_blob(ctx.project_id, data, mime)
    exp_id = f"{oid}-render"
    lay = next((o["layout"] for o in svc.read(ctx.project_id)["objects"] if o["id"] == exp_id), None)
    res = svc.upsert(ctx.project_id, object_id=exp_id, kind="image", title=f"{obj['title']} (render)",
                     blob=dict(blob, name=out.name), meta={"path": str(out), "from_version": obj["head_version"],
                                                           "lineage": vt._lineage(ctx, oid, obj, prog)},
                     by="agent", source={"turn_id": ctx.turn_id}, group=ctx.turn_id,
                     layout=None if lay else placement.place_new(svc.read(ctx.project_id)["objects"], "image"))
    svc.link(ctx.project_id, oid, exp_id, "produced", by="agent", group=ctx.turn_id)
    vt._index(ctx, vt._mname(blob["sha256"]), "image_export", {"design": bt._addr(oid)})
    if params.get("save_as") and ctx.project_root:
        try:
            dest = vt._save_path(ctx, params["save_as"])
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(data)
        except (OSError, BoardError) as exc:
            return _err(str(exc))
    logger.info("[image] export project=%s plate=%s fmt=%s scale=%.2f bytes=%d took=%.1fs",
                ctx.project_id, oid, fmt, scale, len(data), took)
    w, h = int(prog["w"] * scale), int(prog["h"] * scale)
    return {"ok": True, "path": str(out), "image_path": str(out), "plate": bt._addr(exp_id), "version": res["version"],
            "media": vt._mname(blob["sha256"]), "size": [w, h], "bytes": len(data), "render_seconds": round(took, 1),
            "note": "look at image_path (a vision tool) before you call it done"}


HANDLERS = {"image_edit": image_edit, "image_export": image_export}
