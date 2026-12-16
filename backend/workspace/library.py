"""The studio library (owner 2026-12-08): motion graphics, transitions, effects, looks, text,
3D scenes, sounds and layouts as JSON items with tags and metadata, so every agent knows what an
item is, can use it as a starting point, and can add what it makes.

Plain picture: a studio's shelf of presets and templates. The base shelf ships with the app
(lib/workspace/library/<kind>/<id>.json, read-only); the agent's own shelf lives next to the
app store (<store>/library/<id>.json) and grows as it builds and iterates. An item is not a
recipe to obey: it is an ingredient with a name, a style and the tool call that realizes it.

Item: {id, kind, name, description, tags[], styles[], lenses[], media[], tool, params{},
slots{name: what to put there}, notes, version, made_by, parent, created_at}. `params` is a
ready tool call; `{{slot}}` marks a value to fill (board_library op=get fill={slot: value}).

Tool `board_library`: op=list (kind, tag, lens, q) | get (id, fill) | save (item).
"""
from __future__ import annotations

import json
import logging
import os
import re
import threading
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

logger = logging.getLogger(__name__)

KINDS = ("motion", "transition", "effect", "look", "text", "scene3d", "sound", "layout", "material", "light")
BASE_DIR = Path(__file__).resolve().parents[2] / "lib" / "workspace" / "library"
ITEM_MAX_BYTES = 60_000
USER_ITEMS_MAX = 500
LIST_MAX = 60
_ID_RE = re.compile(r"^[a-z0-9][a-z0-9-]{2,63}$")
_SLOT_RE = re.compile(r"\{\{\s*([a-zA-Z0-9_]+)\s*\}\}")
_lock = threading.Lock()


def user_dir() -> Path:
    from backend.workspace.board_service import resolve_board_store_dir

    return resolve_board_store_dir().parent / "library"


def _read(p: Path) -> Optional[Dict[str, Any]]:
    try:
        item = json.loads(p.read_text(encoding="utf-8"))
        return item if isinstance(item, dict) and item.get("id") else None
    except (OSError, ValueError) as exc:
        logger.warning("[library] unreadable item %s: %s", p.name, exc)
        return None


def items() -> Dict[str, Dict[str, Any]]:
    """Every item, the agent's own over the base one with the same id."""
    from backend.workspace.media import materials

    out: Dict[str, Dict[str, Any]] = materials.shelf()
    for p in sorted(BASE_DIR.glob("*/*.json")) if BASE_DIR.is_dir() else []:
        it = _read(p)
        if it:
            out[it["id"]] = dict(it, made_by=it.get("made_by") or "base")
    ud = user_dir()
    for p in sorted(ud.glob("*.json")) if ud.is_dir() else []:
        it = _read(p)
        if it:
            out[it["id"]] = it
    return out


def validate(item: Dict[str, Any]) -> List[str]:
    from backend.agent.node_executor import NODE_BOARD_TOOLS

    errs = []
    if not _ID_RE.match(str(item.get("id") or "")):
        errs.append("id: kebab-case, 3-64 chars (e.g. kinetic-title-split)")
    if item.get("kind") not in KINDS:
        errs.append(f"kind: one of {list(KINDS)}")
    if len(str(item.get("description") or "").split()) < 6:
        errs.append("description: what it is and what it looks like, a sentence (6+ words)")
    tags = item.get("tags")
    if not isinstance(tags, list) or len([t for t in tags if str(t).strip()]) < 2:
        errs.append("tags: 2+ words another agent would search for (style, mood, use)")
    if item.get("tool") not in NODE_BOARD_TOOLS:
        errs.append("tool: the board tool whose call `params` is (video_graphic, video_edit, scene_edit, ...)")
    if not isinstance(item.get("params"), dict) or not item.get("params"):
        errs.append("params: the ready tool call (a JSON object); mark values to fill as {{slot}}")
    for k in ("styles", "lenses", "media"):
        if item.get(k) is not None and not isinstance(item.get(k), list):
            errs.append(f"{k}: a list")
    if item.get("kind") == "material":
        from backend.workspace.media import materials

        params = item.get("params")
        recipe = params.get("material") if isinstance(params, dict) else None
        if not isinstance(recipe, dict) or not recipe:
            errs.append("params: {material: {preset, tint, tile, roughness, maps ...}}")
        else:
            errs += materials.check(recipe, "params.material", known=False)
            name = recipe.get("preset")
            if name and not materials.is_base(name) and (items().get(name) or {}).get("kind") != "material":
                errs.append(f"params.material.preset {name!r}: not on the shelf")
    slots = set(_SLOT_RE.findall(json.dumps(item.get("params") or {})))
    missing = sorted(slots - set((item.get("slots") or {}).keys()))
    if missing:
        errs.append(f"slots: describe every {{{{slot}}}} used in params ({missing})")
    if len(json.dumps(item)) > ITEM_MAX_BYTES:
        errs.append(f"too big: an item is at most {ITEM_MAX_BYTES // 1000} KB")
    return errs


def _fill(value: Any, fill: Dict[str, Any]) -> Any:
    if isinstance(value, str):
        whole = _SLOT_RE.fullmatch(value.strip())
        if whole and whole.group(1) in fill:
            return fill[whole.group(1)]                       # a whole value keeps its type
        return _SLOT_RE.sub(lambda m: str(fill.get(m.group(1), m.group(0))), value)
    if isinstance(value, list):
        return [_fill(v, fill) for v in value]
    if isinstance(value, dict):
        return {k: _fill(v, fill) for k, v in value.items()}
    return value


def _keep_pictures(item: Dict[str, Any], ctx) -> Dict[str, Any]:
    """A material's own pictures come from one board; a copy on the shelf makes it work on all."""
    recipe = (item.get("params") or {}).get("material") if item.get("kind") == "material" else None
    maps = recipe.get("maps") if isinstance(recipe, dict) else None
    if not maps:
        return item
    import hashlib

    from backend.workspace import video_tools as vt

    kept = dict(maps)
    for key, ref in maps.items():
        if not str(ref).startswith(("media:", "obj:")):
            continue
        data = vt._media_path(ctx, str(ref)).read_bytes()
        ext = ("jpg" if data.startswith(b"\xff\xd8") else "webp" if data[8:12] == b"WEBP"
               else "png" if data.startswith(b"\x89PNG") else "")
        if not ext:
            raise ValueError(f"maps.{key}: {ref} is not a PNG, JPEG or WebP picture")
        name = f"{hashlib.sha256(data).hexdigest()}.{ext}"
        folder = user_dir() / "pictures"
        folder.mkdir(parents=True, exist_ok=True)
        if not (folder / name).is_file():
            (folder / name).write_bytes(data)
        kept[key] = f"library:{name}"
    return {**item, "params": {**item["params"], "material": {**recipe, "maps": kept}}}


def _summary(it: Dict[str, Any]) -> Dict[str, Any]:
    return {"id": it["id"], "kind": it.get("kind"), "name": it.get("name") or it["id"], "tool": it.get("tool"),
            "tags": it.get("tags") or [], "styles": it.get("styles") or [], "made_by": it.get("made_by"),
            "about": str(it.get("description") or "")[:140]}


def board_library(params: Dict[str, Any], ctx) -> Dict[str, Any]:
    op = str(params.get("op") or "list").lower()
    if op == "list":
        kind, tag, lens = params.get("kind"), params.get("tag"), params.get("lens")
        q = str(params.get("q") or "").lower().strip()
        found = []
        for it in items().values():
            if kind and it.get("kind") != kind:
                continue
            if tag and str(tag).lower() not in [str(t).lower() for t in it.get("tags") or []]:
                continue
            if lens and str(lens).lower() not in [str(x).lower() for x in it.get("lenses") or []]:
                continue
            if q and q not in json.dumps({k: it.get(k) for k in ("id", "name", "description", "tags", "styles")}).lower():
                continue
            found.append(_summary(it))
        return {"ok": True, "count": len(found), "items": found[:LIST_MAX], "kinds": list(KINDS),
                "next": ("board_library op=get id=<id> fill={slot: value} gives the ready tool call; build on "
                         "it, change it, and op=save your own version (parent=<id>) so the next piece starts there")}
    if op == "get":
        it = items().get(str(params.get("id") or ""))
        if not it:
            return {"ok": False, "error": "no such item; board_library op=list shows the ids"}
        out = dict(it)
        fill = params.get("fill")
        if isinstance(fill, dict) and fill:
            out["params"] = _fill(it.get("params") or {}, fill)
            left = sorted(set(_SLOT_RE.findall(json.dumps(out["params"]))))
            if left:
                out["unfilled"] = left
        return {"ok": True, "item": out,
                "use": f"call {it.get('tool')} with item.params (fill the slots); then look at the result"}
    if op == "save":
        item = params.get("item") if isinstance(params.get("item"), dict) else {
            k: v for k, v in params.items() if k != "op"}
        errs = validate(item)
        from backend.workspace.media import materials

        if item.get("id") in materials.shelf():
            errs.append(f"id: {item['id']!r} is a base material; save yours under another id")
        if errs:
            return {"ok": False, "error": "; ".join(errs), "fix": errs}
        try:
            item = _keep_pictures(item, ctx)
        except Exception as exc:  # noqa: BLE001 - a missing picture is a readable result
            return {"ok": False, "error": str(exc)}
        with _lock:
            ud = user_dir()
            ud.mkdir(parents=True, exist_ok=True)
            existing = _read(ud / f"{item['id']}.json")
            if not existing and len(list(ud.glob("*.json"))) >= USER_ITEMS_MAX:
                return {"ok": False, "error": f"the library holds {USER_ITEMS_MAX} items; save over one of yours"}
            item = dict(item, made_by="agent", version=int((existing or {}).get("version") or 0) + 1,
                        created_at=(existing or {}).get("created_at") or time.time(), updated_at=time.time(),
                        turn=getattr(ctx, "turn_id", None), project=getattr(ctx, "project_id", None))
            tmp = ud / f".{item['id']}.{os.getpid()}.tmp"
            tmp.write_text(json.dumps(item, indent=1), encoding="utf-8")
            os.replace(tmp, ud / f"{item['id']}.json")
        logger.info("[library] saved id=%s kind=%s version=%s turn=%s", item["id"], item["kind"], item["version"],
                    item.get("turn"))
        return {"ok": True, "id": item["id"], "version": item["version"],
                "note": "saved to the studio library; any later piece can list and build on it"}
    return {"ok": False, "error": "op is list, get or save"}
