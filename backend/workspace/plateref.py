"""Plate references (D40, owner 2026-12-14): one plate uses another plate's output by
address, version and part instead of a flattened copy.

    obj:<id>[@v<n>][#<part>]      e.g. obj:9c15cccc410e@v5#l3

Plain picture: a shortcut, not a photocopy. The receiving plate keeps the shortcut; the
pixels are made from the named version when needed and kept in the board's blob store.
The source stays editable on its own plate, and the consumer can always say which version
it uses and whether the source has moved on.

Rules (each one guards a failure the flattened path had or invites):
  - PINNED. On save every reference names an exact version and a stable part id
    (`pin`). It never follows the head silently; a newer head reads "changed" until the
    user or agent re-pins it (T13.1: never silently rebind a previous use).
  - ONE RESOLVER. `video_tools._media_path` sends every `obj:` media reference here, so
    every consumer (image layers, Reel shots, overlays, layers, audio, music) resolves the
    same way, and `status` is the one staleness rule for references.
  - IMMUTABLE INPUT, SAFE CACHE. Versions are never deleted or rewritten, so a render of
    (plate, version, part, renderer) never goes stale. The cache index is bounded.
  - NO PATHS. A reference names board data only; it cannot read a file outside the board.
  - NO CYCLES BY CONSTRUCTION. A reference can only name a version that already exists,
    so references form a DAG. A depth guard still stops a corrupt chain.
  - EXPLICIT LIMITS. Kinds without a picture or sound (code, page, scene, text) are
    refused with the step that makes one, never resolved to something else.
"""
from __future__ import annotations

import asyncio
import contextvars
import json
import logging
import os
import re
import tempfile
import threading
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from backend.workspace.board_service import BoardError, get_board_service

logger = logging.getLogger(__name__)

REF = re.compile(r"^obj:(?P<id>[^@#\s]+?)(?:@v(?P<v>\d+))?(?:#(?P<part>[^#\r\n]+))?$")
MEDIA_KEYS = ("src", "clip", "voice")   # the only program fields that hold media
DEPTH_MAX = 6
CACHE_MAX = 512
RENDERER = "r1"                         # bump when a renderer change alters pixels
REFS_SHOWN = 24

_STACK: contextvars.ContextVar = contextvars.ContextVar("plateref_stack", default=())
_CACHE_LOCK = threading.Lock()


# ── parsing ────────────────────────────────────────────────────────────────

def parse(text: Any) -> Optional[Tuple[str, Optional[int], Optional[str]]]:
    """`obj:<id>[@v<n>][#<part>]` -> (address, version or None, part or None)."""
    # Models copy schema notation: "obj:x[@v3][#l2]" means "obj:x@v3#l2" (live iris-466).
    m = REF.match(re.sub(r"\[(@v\d+|#[^\]]+)\]", r"\1", str(text or "").strip()))
    if not m:
        return None
    v = int(m["v"]) if m["v"] else None
    if v is not None and v < 1:
        return None
    part = (m["part"] or "").strip() or None
    return "obj:" + m["id"], v, part


def is_ref(text: Any) -> bool:
    return parse(text) is not None


# ── board access ───────────────────────────────────────────────────────────

def _oid(address: str, data: Dict[str, Any]) -> Optional[str]:
    """The board id for an address. Native ids already read obj:<hex>; feed ids do not."""
    ids = {o["id"] for o in data["objects"]}
    if address in ids:
        return address
    rest = address[4:]
    return rest if rest in ids else None


def _lookup(project: str, address: str) -> Tuple[Dict[str, Any], List[Dict[str, Any]]]:
    svc = get_board_service()
    data = svc.read(project, include_removed=True)
    oid = _oid(address, data)
    if oid is None:
        raise BoardError(f"no plate {address} on this board")
    obj = next(o for o in data["objects"] if o["id"] == oid)
    return obj, svc.versions(project, oid)


def _body(project: str, entry: Dict[str, Any]) -> Optional[str]:
    blob = entry.get("blob") or {}
    if entry.get("body") is None and blob.get("mime") == "text/plain; charset=utf-8":
        return get_board_service().blob_path(project, blob["sha256"]).read_text(encoding="utf-8")
    return entry.get("body")


def _shape(obj: Dict[str, Any], project: str, entry: Dict[str, Any]) -> Tuple[str, Any]:
    """What a version is: ("design", program), ("drawing", svg), ("file", blob),
    ("program", None) for a Reel edit, or ("none", kind)."""
    blob = entry.get("blob") or {}
    if blob.get("sha256") and blob.get("mime") != "text/plain; charset=utf-8":
        return "file", blob
    if obj["kind"] == "video":
        return "program", None
    if obj["kind"] == "image":
        body = _body(project, entry) or ""
        if body.lstrip().startswith("<svg") and "data-layer=" in body:
            return "drawing", body
        try:
            prog = json.loads(body)
        except (ValueError, RecursionError):
            prog = None
        if isinstance(prog, dict) and prog.get("image") == 1:
            prog.setdefault("layers", [])
            return "design", prog
    return "none", obj["kind"]


_NO_MEDIA = {
    "code": "Code has no picture. Use image_edit op=from_code for a design, then reference that design.",
    "page": "A page has no picture here. Capture it with board_view, then reference or import the result.",
    "model3d": "A scene has no picture until rendered. Use scene_render, then use its media.",
}


def _part_id(shape: str, content: Any, part: str) -> str:
    """A part name or id -> its stable id in this version, or a refusal naming the choices."""
    if shape == "design":
        layers = content["layers"]
        hits = [l for l in layers if part in (l.get("id"), l.get("name"))]
        if len(hits) == 1:
            return hits[0]["id"]
        choices = ", ".join(f"{l.get('name') or '-'} ({l['id']})" for l in layers[:24])
        if hits:
            raise BoardError(f"#{part} names {len(hits)} layers. Use a layer id: {choices}")
        raise BoardError(f"no layer #{part} in this version. Layers: {choices or 'none'}")
    if shape == "drawing":
        from xml.etree import ElementTree
        groups = [g.get("data-layer") for g in ElementTree.fromstring(content) if "data-layer" in g.attrib]
        if groups.count(part) == 1:
            return part
        raise BoardError(f"choose one drawing layer: {', '.join(groups[:24]) or 'none'}")
    raise BoardError("only image designs and drawings have parts to reference")


# ── binding ────────────────────────────────────────────────────────────────

def _named_output(project, obj, version, part):
    """A bare plate is never silently rendered. Resolve only its recorded output."""
    from backend.workspace import board_tools as bt, video_tools as vt

    kind = obj["kind"]
    tool, plate_field, version_field, names = {
        "model3d": ("scene_render", "scene", "scene_version", ("render",)),
        "page": ("page_check", "page", "page_version", ("phone", "tablet", "desktop")),
        "code": ("video_graphic", "code_plate", "code_version", ("graphic",)),
    }[kind]
    label, _, digest = part.partition(":")
    if label not in names or (digest and not re.fullmatch("[0-9a-f]{16}", digest)):
        raise BoardError(f"Use {tool} and its output_ref ({', '.join(names)}).")
    oid = obj["id"]
    address = bt._addr(oid)
    index = get_board_service().blob_path(project, "0" * 64).parent / "media_index.jsonl"
    found = None
    try:
        with index.open(encoding="utf-8") as rows:
            for row in rows:
                if tool not in row or (digest and digest not in row):
                    continue
                try:
                    item = json.loads(row)
                except ValueError:
                    continue
                if (not isinstance(item, dict) or item.get("tool") != tool
                        or item.get(plate_field) not in (address, oid) or item.get(version_field) != version
                        or (kind == "page" and item.get("size") != label)):
                    continue
                media = item.get("media")
                if not isinstance(media, str) or not re.fullmatch("media:[0-9a-f]{16}", media):
                    continue
                if digest and media != "media:" + digest:
                    continue
                if found and found != media:
                    raise BoardError(f"Multiple {label} outputs. Use the exact output_ref from {tool}.")
                found = media
                if digest:
                    break
    except OSError as exc:
        raise BoardError(f"No readable output index. Run {tool} first.") from exc
    if not found:
        raise BoardError(f"No matching {label} for {address} v{version}. Run {tool} first.")
    path = vt._media_path(bt.BoardToolContext(project), found)
    return label + ":" + found[6:], path


def pin(project: str, text: str) -> str:
    """A reference as written -> its pinned form `obj:<id>@v<n>[#<part id>]`.

    Refuses a missing plate or version, a removed plate (restore it first), a part on a
    kind without parts, an ambiguous or missing part, and a kind with no media."""
    parsed = parse(text)
    if parsed is None:
        raise BoardError(f"{text!r} is not a plate reference (obj:<id>[@v<n>][#<layer>])")
    address, version, part = parsed
    obj, versions = _lookup(project, address)
    if obj.get("removed_at"):
        raise BoardError(f"{address} is removed. Restore it before referencing it.")
    if version is None:
        from backend.workspace.board_service import observe_plate

        observe_plate(obj, source=True)
    version = version or obj["head_version"]
    entry = next((v for v in versions if v["n"] == version), None)
    if entry is None:
        raise BoardError(f"{address} has no v{version} (latest v{obj['head_version']})")
    shape, content = _shape(obj, project, entry)
    if shape == "none" and part and content in _NO_MEDIA:
        from backend.workspace import board_tools as bt
        name, _ = _named_output(project, obj, version, part)
        return f"{bt._addr(obj['id'])}@v{version}#{name}"
    if shape == "none":
        raise BoardError(f"{address} is a {content} plate. " + _NO_MEDIA.get(content, "It has no picture or sound to use."))
    from backend.workspace import board_tools as bt
    pinned = f"{bt._addr(obj['id'])}@v{version}"
    if part:
        pinned += "#" + _part_id(shape, content, part)
    return pinned


def pin_program(project: str, prog: Any, keys: Tuple[str, ...] = MEDIA_KEYS) -> List[Tuple[str, str]]:
    """Pin every reference held in a program's media fields, in place.

    Only `src`, `clip` and `voice` hold media; an `obj:` address in any other field
    (code_plate, lineage) is left alone. Returns the (written, pinned) pairs changed."""
    changed: List[Tuple[str, str]] = []

    def walk(node: Any) -> None:
        if isinstance(node, dict):
            for key, value in node.items():
                if key in keys and isinstance(value, str) and is_ref(value):
                    pinned = pin(project, value)
                    if pinned != value:
                        node[key] = pinned
                        changed.append((value, pinned))
                else:
                    walk(value)
        elif isinstance(node, list):
            for value in node:
                walk(value)

    walk(prog)
    return changed


def refs_in(prog: Any, keys: Tuple[str, ...] = MEDIA_KEYS) -> List[str]:
    """Every reference in a program's media fields, first use order, no repeats."""
    out: List[str] = []

    def walk(node: Any) -> None:
        if isinstance(node, dict):
            for key, value in node.items():
                if key in keys and isinstance(value, str) and is_ref(value):
                    if value not in out:
                        out.append(value)
                else:
                    walk(value)
        elif isinstance(node, list):
            for value in node:
                walk(value)

    walk(prog)
    return out


# ── status: the one staleness rule for references ─────────────────────────

def status(project: str, text: str, data: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """current | changed | unavailable | missing, never advancing the binding."""
    parsed = parse(text)
    if parsed is None:
        return {"ref": text, "status": "invalid"}
    address, version, part = parsed
    data = data or get_board_service().read(project, include_removed=True)
    oid = _oid(address, data)
    out: Dict[str, Any] = {"ref": text, "plate": address, "version": version, "part": part}
    if oid is None:
        return {**out, "status": "missing"}
    obj = next(o for o in data["objects"] if o["id"] == oid)
    head = obj["head_version"]
    out.update(title=obj.get("title"), current_version=head)
    if obj.get("removed_at"):
        out["status"] = "unavailable"
    elif version is None:
        out["status"] = "unpinned"
    else:
        out["status"] = "current" if head == version else "changed"
    if part and version is not None:
        try:
            versions = get_board_service().versions(project, oid)
            used = next(v for v in versions if v["n"] == version)
            now = next(v for v in versions if v["n"] == head)
            shape, used_prog = _shape(obj, project, used)
            if shape == "design":
                layer = next((l for l in used_prog["layers"] if l.get("id") == part), {})
                out["part_name"] = layer.get("name")
                if layer.get("blend") not in (None, "normal"):
                    out["note"] = (f"blend {layer['blend']!r} needs the layers beneath it; "
                                   "alone it composites as normal")
                if out["status"] == "changed":
                    _, now_prog = _shape(obj, project, now)
                    later = next((l for l in (now_prog or {}).get("layers", []) if l.get("id") == part), None)
                    out["part_at_head"] = ("removed" if later is None else
                                           "unchanged" if later == layer else "changed")
        except (StopIteration, BoardError, OSError, ValueError) as exc:
            logger.info("[plateref] project=%s ref=%s part status unavailable: %r", project, text, exc)
    if out["status"] == "changed":
        if obj["kind"] in _NO_MEDIA and part:
            part = part.partition(":")[0]
        refresh = f"{address}@v{head}" + (f"#{part}" if part else "")
        out["refresh"] = refresh
    return out


def statuses(project: str, prog: Any, data: Optional[Dict[str, Any]] = None,
             keys: Tuple[str, ...] = MEDIA_KEYS) -> List[Dict[str, Any]]:
    refs = refs_in(prog, keys)
    if not refs:
        return []
    data = data or get_board_service().read(project, include_removed=True)
    return [status(project, r, data) for r in refs[:REFS_SHOWN]]


# ── resolving ──────────────────────────────────────────────────────────────

def _cache_file(project: str) -> Path:
    return get_board_service().blob_path(project, "0" * 64).parent.parent / "plateref_cache.json"


def _cache_get(project: str, key: str) -> Optional[str]:
    with _CACHE_LOCK:
        try:
            return json.loads(_cache_file(project).read_text(encoding="utf-8")).get(key)
        except (OSError, ValueError):
            return None


def _cache_put(project: str, key: str, sha: str) -> None:
    """Bounded, insertion-ordered; a lost entry only costs one re-render."""
    with _CACHE_LOCK:
        path = _cache_file(project)
        try:
            cache = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            cache = {}
        cache.pop(key, None)
        cache[key] = sha
        while len(cache) > CACHE_MAX:
            cache.pop(next(iter(cache)))
        tmp = path.with_suffix(".tmp")
        try:
            tmp.write_text(json.dumps(cache), encoding="utf-8")
            os.replace(tmp, path)
        except OSError as exc:
            logger.warning("[plateref] project=%s cache write failed: %r", project, exc)


def resolve(ctx, text: str) -> Path:
    """A reference -> the file of the pinned version's media (rendering a design once)."""
    project = ctx.project_id
    parsed = parse(text)
    if parsed is None:
        raise BoardError(f"{text!r} is not a plate reference")
    pinned = text if parsed[1] is not None else pin(project, text)
    parsed = parse(pinned)
    address, version, part = parsed
    obj, versions = _lookup(project, address)
    entry = next((v for v in versions if v["n"] == version), None)
    if entry is None:
        raise BoardError(f"{address} has no v{version}")
    stack = _STACK.get()
    node = (obj["id"], version, part)
    if node in stack or len(stack) >= DEPTH_MAX:
        chain = " -> ".join(f"{i}@v{n}" for i, n, _ in (*stack, node))
        raise BoardError(f"reference chain too deep or circular: {chain}")
    shape, content = _shape(obj, project, entry)
    if part and shape in ("design", "drawing"):
        part = _part_id(shape, content, part)     # one cache key per layer, named or by id
        node = (obj["id"], version, part)
    svc = get_board_service()
    if shape == "file":
        if part:
            raise BoardError(f"{address} is a file; it has no parts")
        path = svc.blob_path(project, content["sha256"])
        if not path.is_file():
            raise BoardError(f"{address} v{version}: its file is missing from the board")
        return path
    if shape == "program":
        if part:
            raise BoardError("a Reel program is used whole: reference it without #part")
        return _program_export(project, obj, version, address)
    if shape == "none" and part and content in _NO_MEDIA:
        return _named_output(project, obj, version, part)[1]
    if shape == "none":
        raise BoardError(f"{address} is a {content} plate. " + _NO_MEDIA.get(content, "It has no picture or sound to use."))
    key = f"{obj['id']}@v{version}#{part or ''}|{RENDERER}"
    sha = _cache_get(project, key)
    if sha:
        path = svc.blob_path(project, sha)
        if path.is_file():
            return path
    token = _STACK.set((*stack, node))
    try:
        data = _render(ctx, shape, content, part)
    finally:
        _STACK.reset(token)
    blob = svc.put_blob(project, data, "image/png")
    _cache_put(project, key, blob["sha256"])
    logger.info("[plateref] project=%s rendered %s -> %s", project, pinned, blob["sha256"][:12])
    return svc.blob_path(project, blob["sha256"])


def _program_export(project: str, obj: Dict[str, Any], version: int, address: str) -> Path:
    svc = get_board_service()
    for suffix in ("-export", "-draft"):
        try:
            rows = svc.versions(project, obj["id"] + suffix)
        except BoardError:
            continue
        hit = next((r for r in reversed(rows) if (r.get("meta") or {}).get("from_version") == version
                    and (r.get("blob") or {}).get("sha256")), None)
        if hit:
            path = svc.blob_path(project, hit["blob"]["sha256"])
            if path.is_file():
                return path
    raise BoardError(f"{address} v{version} has no export yet. Run video_export on it, then use the reference.")


_SLOT = threading.local()


def _render(ctx, shape: str, content: Any, part: Optional[str]) -> bytes:
    """One design version (or one of its layers) -> PNG bytes, through the same compositor
    as image_export so a reference and an export of the same layer agree."""
    import copy

    from backend.workspace import image_tools as it
    from backend.workspace import video_tools as vt
    from backend.workspace.media import imagecomp, scenes

    if shape == "drawing":
        run = {"w": 0, "h": 0, "drawing_svg": content, "layers": []}
        from xml.etree import ElementTree
        svg = ElementTree.fromstring(content)
        _, _, w, h = map(float, re.split(r"[\s,]+", svg.attrib["viewBox"].strip()))
        run["w"], run["h"] = round(w), round(h)
    else:
        run = copy.deepcopy(content)
    if part:
        run = it.isolate(run, part)
    for ly in run.get("layers") or []:
        if ly.get("type") == "image":
            ly["src"] = str(vt._media_path(ctx, str(ly.get("src") or "")))
    with tempfile.TemporaryDirectory() as folder:
        out = Path(folder) / "ref.png"
        if getattr(_SLOT, "held", False):
            asyncio.run(imagecomp.render(run, str(out), "png", 1.0, scenes.brand_color()))
        else:
            with vt._RENDER_SLOTS:
                _SLOT.held = True
                try:
                    asyncio.run(imagecomp.render(run, str(out), "png", 1.0, scenes.brand_color()))
                finally:
                    _SLOT.held = False
        return out.read_bytes()
