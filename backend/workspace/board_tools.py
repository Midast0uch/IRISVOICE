"""The agent's board tools (workspace hub T4.4 / T4.6 / T4.9, REQ-5, REQ-15, REQ-22).

Every facet the user has on the board, the agent has too (design.md "Agent facet
matrix"). Each handler is a plain function over the BoardService:

    handler(params: dict, ctx: BoardToolContext) -> dict

`ctx` carries the turn's project id and turn id. Every write is `by="agent"` and
`group=<turn id>`, so one user undo removes a whole turn's board work (REQ-15
AC6, CT-20). The handlers never raise to the caller: a refused or bad call
returns {"ok": False, "error": ...} that the model can read and correct.

The board map (`board_read`) is the agent's floor plan (D24): every entry carries
a stable address (`obj:<id>`, `thread:<id>`, `region:<name>`, `keel:<section>`),
so a later call can name exactly what it means.
"""
from __future__ import annotations

import logging
import os
from dataclasses import dataclass
from functools import partial
from typing import Any, Callable, Dict, List, Optional

from backend.workspace import forge, placement
from backend.workspace.board_service import (
    KINDS,
    TASK_STATUSES,
    BoardError,
    observe_plate,
    get_board_service,
)

logger = logging.getLogger(__name__)

MAP_PLATES_MAX = 60          # board_read cap; larger boards page through board_find
FIND_MAX = 40
EXCERPT_CHARS = 280
FILE_BODY_MAX = 200_000      # a text file read into a plate (bigger files go in as a reference)
LAYOUT_ACTIONS = ("move", "resize", "fold", "unfold", "park", "unpark", "window", "dock",
                  "frame", "unframe", "link", "unlink", "arrange")
BULK_SNAPSHOT_OVER = 10      # design.md: snapshot automatically before a bulk change of > 10 objects


@dataclass
class BoardToolContext:
    project_id: str
    turn_id: Optional[str] = None
    session_id: Optional[str] = None
    project_root: Optional[str] = None


# ── helpers ────────────────────────────────────────────────────────────────

def _addr(oid: str) -> str:
    """A plate's address. Native ids already read `obj:<hex>`; feed ids (task:..,
    art:.., diff:..) and fixed ids get the `obj:` prefix once."""
    return oid if oid.startswith("obj:") else f"obj:{oid}"


def _oid(value: Any, ctx: "Optional[BoardToolContext]" = None) -> str:
    """An address or a bare id -> the id on the board. `obj:abc` may be the id itself
    (native ids) or the address of `abc`; with a ctx the board decides."""
    s = str(value or "").strip()
    if not s.startswith("obj:"):
        return s
    if ctx is not None:
        try:
            ids = {o["id"] for o in get_board_service().read(ctx.project_id, include_removed=True)["objects"]}
            if s in ids:
                return s
        except Exception:  # noqa: BLE001 - fall back to the plain rule
            pass
    rest = s[4:]
    return rest if (":" in rest or ctx is not None) else s


def _err(msg: str, **extra: Any) -> Dict[str, Any]:
    return {"ok": False, "error": msg, **extra}


def _excerpt(head: Optional[Dict[str, Any]]) -> str:
    if not head:
        return ""
    body = head.get("body")
    if isinstance(body, str):
        one = " ".join(body.split())
        return one[:EXCERPT_CHARS] + ("…" if len(one) > EXCERPT_CHARS else "")
    blob = head.get("blob") or {}
    if blob:
        return f"[file {blob.get('mime', '?')} {blob.get('size', '?')} bytes]"
    return ""


def _plate(o: Dict[str, Any], head: Optional[Dict[str, Any]], *, excerpt: bool = True) -> Dict[str, Any]:
    observe_plate(o)
    lay = o.get("layout") or {}
    entry: Dict[str, Any] = {
        "address": _addr(o["id"]),
        "title": o.get("title"),
        "kind": o.get("kind"),
        "version": o.get("head_version"),
        "by": (o.get("source") or {}).get("by"),
        "region": lay.get("parent_frame") or placement.region_of(o.get("kind", "")),
    }
    if head and head.get("by") == "user" and head.get("parent"):
        entry["edited_by"] = "user"
    if o.get("status"):
        entry["status"] = o["status"]
    state = [k for k in ("folded", "parked") if lay.get(k)]
    if lay.get("window"):
        state.append("own window")
    if state:
        entry["state"] = state
    if o.get("links"):
        entry["links"] = [f"{l['kind']}->{_addr(l['to'])}" for l in o["links"]]
    if o.get("verdict"):
        entry["verdict"] = o["verdict"].get("verdict")
    entry["box"] = [round(lay.get("x", 0)), round(lay.get("y", 0)), round(lay.get("w", 0)), round(lay.get("h", 0))]
    if excerpt:
        ex = _excerpt(head)
        if ex:
            entry["excerpt"] = ex
    return entry


def _thread(t: Dict[str, Any]) -> Dict[str, Any]:
    msgs = t.get("messages") or []
    return {
        "address": f"thread:{t['id']}",
        "on": _addr(t["object_id"]),
        "anchor": t.get("anchor"),
        "state": t.get("state"),
        "last": (msgs[-1]["by"] + ": " + msgs[-1]["text"][:200]) if msgs else "",
        "messages": len(msgs),
    }


def _matches(o: Dict[str, Any], head: Optional[Dict[str, Any]], q: str) -> bool:
    if not q:
        return True
    hay = " ".join([o.get("id", ""), o.get("title") or "", o.get("kind") or "",
                    o.get("status") or "", _excerpt(head)]).lower()
    return all(w in hay for w in q.lower().split())


# ── see the board ──────────────────────────────────────────────────────────

def board_read(params: Dict[str, Any], ctx: BoardToolContext) -> Dict[str, Any]:
    """The board map (REQ-22 AC2): regions -> plates, links, open comments, the
    Keel sections, the save state and what the user sees now."""
    svc = get_board_service()
    data = svc.read(ctx.project_id)
    query = str(params.get("query") or "").strip()
    # Plan cards (the plan feed's task beads, source.card_id) are the plan, not content: they
    # are listed under keel:plan, never in the region map. B5 (2026-12-07): 18 of 23 plates
    # in the build region were plan cards (9 superseded), the content was ~5 plates, and a
    # step asked to "arrange every staged plate" searched for its content with board_find
    # for three attempts.
    def _plan_card(o: Dict[str, Any]) -> bool:
        return o.get("kind") == "task" and bool((o.get("source") or {}).get("card_id"))

    objs = [o for o in data["objects"]
            if not _plan_card(o) and _matches(o, data["heads"].get(o["id"]), query)]
    broadened = False
    if query and not objs:
        # A query naming several plates ("Promo video Pavilion poster") matches no single
        # plate. Show plates matching any word rather than an empty map (live iris-464).
        objs = [o for o in data["objects"] if not _plan_card(o)
                and any(_matches(o, data["heads"].get(o["id"]), w) for w in query.split())]
        broadened = bool(objs)
    regions: Dict[str, List[Dict[str, Any]]] = {}
    for o in objs[:MAP_PLATES_MAX]:
        p = _plate(o, data["heads"].get(o["id"]))
        regions.setdefault(f"region:{p['region']}", []).append(p)
    tasks = [o for o in data["objects"] if o.get("kind") == "task" and o.get("status") != "superseded"]
    superseded = sum(1 for o in data["objects"] if _plan_card(o) and o.get("status") == "superseded")
    waits = [_addr(o["id"]) + f" ({o.get('title')}: {o.get('status')})"
             for o in data["objects"]
             if o.get("status") == "review" or (o.get("kind") == "diff" and o.get("status") != "learned")]
    open_threads = [_thread(t) for t in data["comments"] if t.get("state") == "open"]
    waits += [f"{t['address']} (comment on {t['on']})" for t in open_threads]
    plan: Dict[str, List[str]] = {}
    for t in tasks:
        card = ((t.get("source") or {}).get("plan_title") or "plan")
        plan.setdefault(card, []).append(f"{_addr(t['id'])} {t.get('status')}: {t.get('title')}")
    dock = [_addr(o["id"]) for o in data["objects"]
            if (o.get("layout") or {}).get("parked") or (o.get("layout") or {}).get("window")]
    from backend.workspace.ports import get_port_service

    view = svc.view_report(ctx.project_id)
    jobs = get_port_service().jobs(ctx.project_id)
    out: Dict[str, Any] = {
        "ok": True,
        "project": ctx.project_id,
        "plates": len(data["objects"]),
        "content_plates": len(objs) if not query else None,
        "shown": min(len(objs), MAP_PLATES_MAX),
        "regions": regions,
        "next": "Read each needed regions entry's address with board_open(object_id=address) for its body and version. Excerpts can omit behavior.",
        **({"query_note": "No single plate matched every word; these plates match some of them."}
           if broadened else {}),
        "keel": {
            "keel:waits": waits,
            "keel:plan": plan,
            "keel:plan_superseded": superseded,
            "keel:dock": dock,
            "keel:filter": view.get("filter"),
            "keel:live": {"ports": view.get("live_ports"), "refresh": "project_ports",
                          "jobs": [{k: j[k] for k in ("id", "name", "running", "exit_code")}
                                   for j in jobs[-16:]]},
            "keel:removed": [{"address": _addr(o["id"]), "title": o["title"]}
                             for o in svc.removed(ctx.project_id)[-30:]],
            "keel:views": [v.get("name") for v in data.get("views") or [] if isinstance(v, dict)],
            "keel:snapshots": [f"{s['id']} {s['name']}" for s in data["snapshots"][-10:]],
        },
        "comments": open_threads[:30],
        # what a picture or film of each region will show (A10, 2026-12-07: a promo filmed
        # a board holding only its own plan beads - most shots were empty field)
        "region_plates": {r: len(ps) for r, ps in regions.items()},
        "empty_regions": [r for r in ("region:build", "region:make", "region:media", "region:run")
                          if r not in regions],
        "save_state": svc.save_state(ctx.project_id).get("state"),
        "can_undo": data["can_undo"],
        "user_context": view,
    }
    if len(objs) > MAP_PLATES_MAX:
        out["more"] = f"{len(objs) - MAP_PLATES_MAX} more plates: use board_find to page"
    # What the board offers, always (D24): one line per element type. Measured run A3
    # (2026-12-07): asked to promote "everything the whiteboard offers", the agent called
    # board_find 15 times on an empty board looking for it; elements=true existed unseen.
    reg = element_registry()
    if params.get("elements"):
        out["elements"] = reg
    else:
        out["offers"] = [f"{e['label']}: {e['does']}" for e in reg["types"] if e.get("does")]
        out["more"] = (out.get("more", "") + " | " if out.get("more") else "") +             "board_read elements=true: addresses, your actions and the stage moves (board_film) per element"
    return out


_ELEMENTS: Optional[Dict[str, Any]] = None


def element_registry() -> Dict[str, Any]:
    """The board's element types (lib/workspace/elements.json, REQ-22 AC1): what each
    one is, its address, the agent's actions on it, what it does for the user, and the
    stage moves that show it on film."""
    global _ELEMENTS
    if _ELEMENTS is None:
        import json
        from pathlib import Path

        p = Path(__file__).resolve().parents[2] / "lib" / "workspace" / "elements.json"
        raw = json.loads(p.read_text(encoding="utf-8"))
        _ELEMENTS = {"stage_moves": raw["stage_moves"],
                     "types": [{k: e[k] for k in ("type", "label", "address", "map", "actions", "does", "show", "readOnly")
                                if k in e} for e in raw["elements"]]}
    return _ELEMENTS


def board_find(params: Dict[str, Any], ctx: BoardToolContext) -> Dict[str, Any]:
    svc = get_board_service()
    data = svc.read(ctx.project_id)
    q = str(params.get("query") or "").strip()
    kind = params.get("kind")
    status = params.get("status")
    offset = max(0, int(params.get("offset") or 0))
    hits = [o for o in data["objects"]
            if (not kind or o.get("kind") == kind) and (not status or o.get("status") == status)
            and _matches(o, data["heads"].get(o["id"]), q)]
    page = hits[offset:offset + FIND_MAX]
    return {"ok": True, "total": len(hits), "offset": offset,
            "results": [_plate(o, data["heads"].get(o["id"])) for o in page]}


def _text_head(ctx, head):
    """Read a versioned text body even after the board moves it into a blob."""
    blob = head.get("blob") or {}
    if head.get("body") is None and blob.get("mime") == "text/plain; charset=utf-8":
        return get_board_service().blob_path(ctx.project_id, blob["sha256"]).read_text(encoding="utf-8")
    return head.get("body")


def _user_edit(ctx, base, head, body):
    """One contiguous replacement, even for a single long line of scene JSON."""
    change = {"agent_version": base["n"], "user_version": head["n"]}
    blobs = [v.get("blob") or {} for v in (base, head)]
    if any(b and (b.get("mime") != "text/plain; charset=utf-8" or
                  b.get("bytes", 0) > 2_000_000) for b in blobs):
        return dict(change, replaced_files=blobs)
    try:
        old = _text_head(ctx, base) or ""
        new = body if body is not None else (_text_head(ctx, head) or "")
    except (OSError, UnicodeError):
        return dict(change, unavailable="Could not read both revisions")
    if old == new:
        return dict(change, body_unchanged=True)
    start = len(os.path.commonprefix([old, new]))
    suffix = len(os.path.commonprefix([old[start:][::-1], new[start:][::-1]]))
    removed, added = len(old) - suffix - start, len(new) - suffix - start
    return dict(change, offset=start, line=old.count("\n", 0, start) + 1,
                removed=old[start:start + min(removed, 1600)],
                added=new[start:start + min(added, 1600)],
                removed_chars=removed, added_chars=added, truncated=max(removed, added) > 1600)


def board_open(params: Dict[str, Any], ctx: BoardToolContext) -> Dict[str, Any]:
    """The full head body of one plate (board_read only gives an excerpt)."""
    svc = get_board_service()
    oid = _oid(params.get("object_id"), ctx)
    data = svc.read(ctx.project_id)
    obj = next((o for o in data["objects"] if o["id"] == oid), None)
    if obj is None:
        return _err(f"no plate {_addr(oid)} on this board")
    head = data["heads"].get(oid) or {}
    out = {"ok": True, **_plate(obj, head, excerpt=False), "meta": head.get("meta") or {}}
    if (obj.get("source") or {}).get("blueprint"):
        out["creation"] = obj["source"]["blueprint"]
    if head.get("production"):
        out["production"] = head["production"]
    if obj["kind"] == "model3d":
        preview = (obj.get("view_state") or {}).get("scene_preview")
        if isinstance(preview, dict) and preview.get("inspection"):
            out["inspection"] = {**preview["inspection"], "scene_version": preview.get("version"),
                                 "current": preview.get("version") == obj["head_version"]}
    # A single board snapshot keeps the evidence coherent even outside code mode.
    if obj["kind"] in ("image", "video"):
        from backend.workspace import video_tools as vt
        renders = []
        for link in obj.get("links") or []:
            target = link.get("to")
            if link.get("kind") != "produced" or not target:
                continue
            if target not in (oid+"-render", oid+"-draft", oid+"-export") and not target.startswith(oid+"-render-"):
                continue
            version = data["heads"].get(target) or {}
            meta = version.get("meta") or {}
            used = meta.get("from_version")
            sha = (version.get("blob") or {}).get("sha256")
            if not sha or (meta.get("lineage") or {}).get("program") != f"{_addr(oid)}@v{used}":
                continue
            renders.append({"address": _addr(target), "version": version["n"], "from_version": used,
                            "media": vt._mname(sha),
                            "current": used == obj["head_version"],
                            **{k: meta[k] for k in ("layer", "export_pixels", "loudness_lufs", "duration", "preset") if k in meta}})
        if renders:
            out["renders"] = renders
    body = _text_head(ctx, head) if obj["kind"] in ("image", "model3d", "code", "page", "document") else head.get("body")
    if head.get("by") == "user" and head.get("parent"):
        base = svc.agent_ancestor(ctx.project_id, oid, head)
        if base:
            out["user_edit"] = _user_edit(ctx, base, head, body)
    if isinstance(body, str):
        if obj["kind"] == "model3d" and "_source" in body:
            import json
            from backend.workspace.media.scene3d import TEXTURE_FIELDS

            try:
                scene = json.loads(body)
            except (ValueError, RecursionError):
                scene = None
            parts = scene.get("objects") if isinstance(scene, dict) else None
            for part in parts if isinstance(parts, list) else ():
                if not isinstance(part, dict):
                    continue
                for key in TEXTURE_FIELDS:
                    binding = part.get(key + "_source")
                    if not isinstance(binding, dict) or not isinstance(binding.get("plate"), str):
                        continue
                    render = data["heads"].get(binding["plate"]) or {}
                    design = data["heads"].get(str(binding.get("design"))) or {}
                    current = bool(render) and render.get("n") == binding.get("version")
                    if binding.get("design"):
                        current = current and bool(design) and design.get("n") == binding.get("design_version")
                    out.setdefault("textures", []).append({
                        "id": part.get("id"), "field": key, **binding, "current": current,
                        "latest_render": render.get("n"), "latest_design": design.get("n")})
        if obj["kind"] == "image" and body.lstrip().startswith("{") and '"code_plate"' in body:
            import json
            from backend.workspace.composition import code_source

            try:
                program = json.loads(body)
            except (ValueError, RecursionError):
                program = {}
            if program.get("image") == 1:
                binding = code_source(program, {o["id"]: o for o in data["objects"]})
                if binding:
                    out["code_source"] = binding
        if obj["kind"] in ("image", "video", "model3d") and '"obj:' in body:
            import json
            from backend.workspace import plateref
            from backend.workspace.media.scene3d import TEXTURE_FIELDS

            try:
                program = json.loads(body)
            except (ValueError, RecursionError):
                program = None
            if obj["kind"] == "video" and isinstance(program, dict):
                from backend.workspace.composition import graphic_sources

                for binding in graphic_sources(program, data["objects"]):
                    if binding.get("code_plate"):
                        out.setdefault("graphic_sources", []).append(binding)
                        if len(out["graphic_sources"]) >= 6:
                            break
            keys = TEXTURE_FIELDS if obj["kind"] == "model3d" else plateref.MEDIA_KEYS
            refs = plateref.statuses(ctx.project_id, program, keys=keys) if program is not None else []
            if refs:
                out["references"] = refs      # D40: which version each use is pinned to, and whether it moved on
        out["body"] = body
    elif head.get("blob"):
        out["file"] = head["blob"]
    out["threads"] = [_thread(t) for t in data["comments"] if t["object_id"] == oid]
    return out


# ── add / update ───────────────────────────────────────────────────────────

IMPORT_DIRS_ENV = "IRIS_IMPORT_DIRS"


def import_roots(project_root: Optional[str]) -> List["Path"]:
    """Folders a file may be IMPORTED from (owner 2026-12-14): the project folder, the
    user's Pictures, Videos and Music (IRIS exports live there), IRIS's own work folder,
    any export folder override and IRIS_IMPORT_DIRS. Exports and save_as are separate."""
    import tempfile
    from pathlib import Path

    home = Path.home()
    raw = [project_root, home / "Pictures", home / "Videos", home / "Music",
           os.environ.get("IRIS_EXPORT_DIR"), os.environ.get("IRIS_IMAGE_EXPORT_DIR"),
           Path(tempfile.gettempdir()) / "iris_media",
           *os.environ.get(IMPORT_DIRS_ENV, "").split(os.pathsep)]
    roots: List[Path] = []
    for r in raw:
        if r and str(r).strip():
            real = Path(str(r).strip()).resolve()
            if real not in roots:
                roots.append(real)
    return roots


def import_path(path: str, project_root: Optional[str]) -> "Path":
    """A file named for import -> its real path, only inside import_roots. Resolving first
    defeats `..` and links: agent output (possibly injected) cannot pull any file on the
    machine into the board. No prompt: a refusal says how to make the file reachable."""
    from pathlib import Path

    p = Path(os.path.expanduser(str(path).strip()))
    if project_root and not p.is_absolute():
        p = Path(project_root) / p
    real = p.resolve()
    roots = import_roots(project_root)
    if any(real == r or r in real.parents for r in roots):
        return real
    logger.warning("[board_tools] import refused outside allowed folders: %s", real)
    where = f"the project folder ({project_root})" if project_root else "a project folder"
    raise BoardError(f"{path} is outside {where} and your Pictures, Videos and Music folders. "
                     f"Copy it into one of them, or add its folder to {IMPORT_DIRS_ENV}.")


def user_body(project_id: str, kind: str, body: Any, *, scene_update: bool = False) -> Any:
    """A whole program body saved by the user (POST /objects) passes the same checks the
    agent's tools run, and its plate references save pinned (parity map 2026-12-14: the
    image studio, Reel cut, lighting, scene trial and drawing saves skipped validation).
    Returns the body to store; raises BoardError with the validator's words."""
    import json

    if not isinstance(body, str) or kind not in ("image", "video", "model3d"):
        return body
    text = body.lstrip()
    if kind == "image" and text.startswith("<svg"):
        from xml.etree import ElementTree
        try:
            svg = ElementTree.fromstring(body)
            _, _, w, h = map(float, str(svg.attrib["viewBox"]).replace(",", " ").split())
            if not (1 <= w <= 8192 and 1 <= h <= 8192):
                raise ValueError
        except (KeyError, ValueError, ElementTree.ParseError) as exc:
            raise BoardError("Drawing requires valid SVG and a viewBox up to 8192 per side") from exc
        return body
    if not text.startswith("{") and not scene_update:
        return body
    try:
        prog = json.loads(body)
    except (ValueError, RecursionError) as exc:
        raise BoardError(f"the {kind} program is not valid JSON: {exc}") from exc
    if not isinstance(prog, dict):
        raise BoardError(f"the {kind} program must be an object")
    if scene_update and (not isinstance(prog.get("objects"), list) or not prog["objects"]):
        raise BoardError("A scene replacement requires a complete scene with objects. Use scene_edit for individual changes.")
    from backend.workspace import plateref

    if kind == "image" and prog.get("image") == 1:
        from backend.workspace.media import imagecomp
        prog.setdefault("layers", [])
        errs = imagecomp.validate(prog)
        if errs:
            raise BoardError("this save would break the design: " + "; ".join(errs[:8]))
        return imagecomp.dumps(prog) if plateref.pin_program(project_id, prog) else body
    if kind == "video" and isinstance(prog.get("items"), list):
        from backend.workspace import video_tools as vt
        from backend.workspace.media import reel
        bad = [e for e in reel.validate(vt._resolved(BoardToolContext(project_id), prog, render=False),
                                        check_files=False) if not e.startswith("items: at least one")]
        if bad:
            raise BoardError("this save would break the program: " + "; ".join(bad[:8]))
        return json.dumps(prog, indent=1) if plateref.pin_program(project_id, prog) else body
    if kind == "model3d" and isinstance(prog.get("objects"), list):
        from backend.workspace.media import scene3d
        errs = scene3d.validate(prog)
        if errs:
            raise BoardError("this save would break the scene: " + "; ".join(errs[:8]))
        return json.dumps(prog) if plateref.pin_program(project_id, prog, scene3d.TEXTURE_FIELDS) else body
    return body


def _read_file_body(path: str, root: Optional[str]) -> Dict[str, Any]:
    """A text file becomes the plate body; anything else goes in as a blob."""
    p = str(import_path(path, root))
    if not os.path.isfile(p):
        raise BoardError(f"no such file: {path}")
    size = os.path.getsize(p)
    import mimetypes

    mime = mimetypes.guess_type(p)[0] or "application/octet-stream"
    texty = mime.startswith("text/") or mime in ("application/json", "image/svg+xml",
                                                 "application/javascript")
    if texty and size <= FILE_BODY_MAX:
        with open(p, "r", encoding="utf-8", errors="replace") as fh:
            return {"body": fh.read(), "meta": {"path": p}}
    with open(p, "rb") as fh:
        data = fh.read()
    return {"blob_bytes": data, "mime": mime, "meta": {"path": p, "name": os.path.basename(p)}}


def _page_materials(ctx: BoardToolContext, body: str) -> str:
    """Embed only this turn's pictures. The sandbox cannot fetch media or local paths."""
    if not isinstance(body, str) or "iris-material:" not in body:
        return body
    import base64
    import io
    import re
    from PIL import Image
    from backend.workspace.blueprint import turn_record

    record = turn_record(ctx.turn_id)
    if not record.get("page") or record.get("project") != ctx.project_id:
        raise BoardError("page material references need the current page blueprint")
    refs = re.findall(r"iris-material:([A-Za-z0-9_-]+)", body)
    if len(refs) > 8:
        raise BoardError("use at most eight embedded pictures")
    images = {}
    for key in set(refs):
        path = record.get("made", {}).get(key, {}).get("path")
        if not path:
            raise BoardError(f"no page material {key}")
        with Image.open(path) as picture, io.BytesIO() as data:
            if picture.width * picture.height > 16_777_216:
                raise BoardError(f"page picture {key} exceeds 16 megapixels")
            picture.thumbnail((1600, 1200))
            picture.save(data, "WEBP", quality=88)
            images[key] = "data:image/webp;base64," + base64.b64encode(data.getvalue()).decode("ascii")
    if sum(len(images[k]) for k in refs) > 4_000_000:
        raise BoardError("embedded page pictures exceed 4 MB")
    return re.sub(r"iris-material:([A-Za-z0-9_-]+)", lambda m: images[m[1]], body)


def creation_source(ctx: BoardToolContext) -> Dict[str, Any]:
    """Materials ready at creation, distinct from what a program actually draws."""
    from backend.workspace.blueprint import turn_record

    source = {"turn_id": ctx.turn_id}
    rec = turn_record(ctx.turn_id)
    if ctx.turn_id and rec.get("project") == ctx.project_id and rec.get("plate"):
        source["blueprint"] = {"plate": rec["plate"], "version": rec.get("plate_version"),
                               "materials": {k: m["ref"] for k, m in (rec.get("made") or {}).items()
                                             if str(m.get("ref", "")).startswith(("obj:", "media:"))}}
    return source


def board_add(params: Dict[str, Any], ctx: BoardToolContext) -> Dict[str, Any]:
    svc = get_board_service()
    kind = str(params.get("kind") or "document")
    title = str(params.get("title") or "").strip()
    if kind not in KINDS:
        return _err(f"unknown kind {kind!r}; one of {sorted(KINDS)}")
    if not title:
        return _err("title is required")
    body = params.get("body")
    if kind == "page":
        body = _page_materials(ctx, body)
    meta: Dict[str, Any] = {}
    provenance = creation_source(ctx) if kind in ("code", "page") else {"turn_id": ctx.turn_id}
    blob = None
    if params.get("library_id"):
        if kind != "code" or body is not None or params.get("file_path"):
            return _err("Use library_id alone on a code plate, then edit that copy.")
        from backend.workspace import library
        entry = library.items().get(str(params["library_id"])) or {}
        source = entry.get("params") or {}
        if (entry.get("tool") != "board_add" or source.get("kind") != "code"
                or entry.get("slots") or not isinstance(source.get("body"), str)):
            return _err("Choose a self-contained code item from board_library.")
        body = source["body"]
        import hashlib
        provenance.update(library_id=entry["id"], library_version=entry.get("version"),
                          library_sha=hashlib.sha256(body.strip().encode()).hexdigest())
    if params.get("file_path"):
        try:
            got = _read_file_body(str(params["file_path"]), ctx.project_root)
        except BoardError as exc:
            return _err(str(exc))
        meta.update(got["meta"])
        if "body" in got:
            body = got["body"]
        else:
            blob = svc.put_blob(ctx.project_id, got["blob_bytes"], got["mime"])
            blob = dict(blob, name=got["meta"]["name"])
    if body is None and blob is None and kind not in ("frame", "task", "note"):
        return _err("give body or file_path")
    status = params.get("status")
    if kind == "task":
        status = status or "backlog"
    if status is not None and status not in TASK_STATUSES:
        return _err(f"unknown status {status!r}")
    layout = placement.place_new(svc.read(ctx.project_id)["objects"], kind)
    try:
        res = svc.upsert(ctx.project_id, kind=kind, title=title,
                         body=str(body) if body is not None else None, blob=blob, meta=meta or None,
                         by="agent", source=provenance, layout=layout,
                         status=status, group=ctx.turn_id)
        oid = res["object"]["id"]
        for target in params.get("links") or []:
            svc.link(ctx.project_id, oid, _oid(target, ctx), "produced", by="agent", group=ctx.turn_id)
    except BoardError as exc:
        return _err(str(exc))
    return {"ok": True, "address": _addr(oid), "version": res["version"], "region": placement.region_of(kind)}


def board_update(params: Dict[str, Any], ctx: BoardToolContext) -> Dict[str, Any]:
    """A new version of a plate (never an overwrite; a stale base becomes a branch)."""
    svc = get_board_service()
    oid = _oid(params.get("object_id"), ctx)
    data = svc.read(ctx.project_id)
    obj = next((o for o in data["objects"] if o["id"] == oid), None)
    if obj is None:
        return _err(f"no plate {_addr(oid)} on this board")
    body = params.get("body")
    if obj["kind"] == "page":
        body = _page_materials(ctx, body)
    edits = params.get("edits")
    if body is None and edits:
        head = _text_head(ctx, data["heads"].get(oid) or {})
        if not isinstance(head, str):
            return _err("edits need a text plate; give body instead")
        if not isinstance(edits, list) or not all(isinstance(e, dict) for e in edits):
            # iris-491: a script passed edits as strings and the tool crashed (AttributeError)
            return _err('edits is a list of {"old": exact text, "new": replacement}')
        for i, e in enumerate(edits):
            old, new = str(e.get("old", "")), str(e.get("new", ""))
            if not old or head.count(old) != 1:
                return _err(f"edit {i}: 'old' must occur exactly once (found {head.count(old) if old else 0})")
            head = head.replace(old, new)
        body = head
    if body is None and params.get("title") is None and params.get("status") is None:
        return _err("give body, edits, title or status")
    status = params.get("status")
    if status is not None and status not in TASK_STATUSES:
        return _err(f"unknown status {status!r}")
    try:
        # A revision is still a program. In iris-611 a repair replaced the live scene
        # with a placeholder and then stored a restore command as its contents.
        if obj["kind"] == "model3d" and body is not None:
            body = user_body(ctx.project_id, obj["kind"], str(body), scene_update=True)
        res = svc.upsert(ctx.project_id, object_id=oid, kind=obj["kind"],
                         title=str(params.get("title") or obj["title"]),
                         body=str(body) if body is not None else None,
                         base_version=params.get("base_version"), status=status,
                         expected_head=params.get("_repair_head"),
                         by="agent", group=ctx.turn_id)
    except BoardError as exc:
        return _err(str(exc))
    return {"ok": True, "address": _addr(oid), "version": res["version"], "branched": res["branched"]}


def board_remove(params: Dict[str, Any], ctx: BoardToolContext) -> Dict[str, Any]:
    svc = get_board_service()
    ids = [_oid(x, ctx) for x in (params.get("object_ids") or [])]
    if not ids:
        return _err("object_ids is required")
    try:
        if len(ids) > BULK_SNAPSHOT_OVER:
            svc.snapshot_save(ctx.project_id, f"before IRIS removed {len(ids)}", by="agent")
        svc.remove(ctx.project_id, ids, by="agent", group=ctx.turn_id)
    except BoardError as exc:
        return _err(str(exc))
    return {"ok": True, "removed": [_addr(i) for i in ids], "restore": "the user can restore from Removed or undo"}


# ── arrange ────────────────────────────────────────────────────────────────

def board_layout(params: Dict[str, Any], ctx: BoardToolContext) -> Dict[str, Any]:
    """Move, resize, fold, park, own window, frame, link, arrange (REQ-17 AC6, AC12).
    Refused on a plate the user holds (REQ-17, CT-12)."""
    svc = get_board_service()
    action = str(params.get("action") or "")
    ids = [_oid(x, ctx) for x in (params.get("object_ids") or ([params["object_id"]] if params.get("object_id") else []))]
    if action not in LAYOUT_ACTIONS:
        return _err(f"unknown action {action!r}; one of {list(LAYOUT_ACTIONS)} "
                    "(board_read shows every plate's address and box = [x, y, w, h])")
    if not ids:
        return _err("object_ids is required")
    try:
        if action in ("link", "unlink"):
            to = _oid(params.get("to"), ctx)
            if not to:
                return _err("link needs 'to'")
            for oid in ids:
                svc.link(ctx.project_id, oid, to, str(params.get("kind") or "user"), by="agent",
                         group=ctx.turn_id, remove=(action == "unlink"))
            return {"ok": True, "action": action, "objects": [_addr(i) for i in ids]}
        objs = {o["id"]: o for o in svc.read(ctx.project_id)["objects"]}
        missing = [i for i in ids if i not in objs]
        if missing:
            return _err(f"no plate(s) {[_addr(i) for i in missing]}")
        changes: Dict[str, Dict[str, Any]] = {}
        if action == "move":
            dx, dy = params.get("dx"), params.get("dy")
            for oid in ids:
                lay = objs[oid]["layout"]
                if params.get("x") is not None or params.get("y") is not None:
                    changes[oid] = {"x": float(params.get("x", lay["x"])), "y": float(params.get("y", lay["y"]))}
                else:
                    changes[oid] = {"x": lay["x"] + float(dx or 0), "y": lay["y"] + float(dy or 0)}
        elif action == "resize":
            for oid in ids:
                lay = objs[oid]["layout"]
                changes[oid] = {"w": max(160.0, float(params.get("w", lay["w"]))),
                                "h": max(90.0, float(params.get("h", lay["h"])))}
        elif action in ("fold", "unfold"):
            changes = {oid: {"folded": action == "fold"} for oid in ids}
        elif action in ("park", "unpark"):
            changes = {oid: {"parked": action == "park"} for oid in ids}
        elif action in ("window", "dock"):
            changes = {oid: {"window": ({"open": True} if action == "window" else None)} for oid in ids}
        elif action in ("frame", "unframe"):
            frame = _oid(params.get("frame"), ctx) if action == "frame" else None
            if action == "frame" and frame not in objs:
                return _err("frame needs an existing frame plate in 'frame'")
            changes = {oid: {"parent_frame": frame} for oid in ids}
        elif action == "arrange":   # a tidy grid in reading order (auto-layout of a set)
            x0 = min(objs[i]["layout"]["x"] for i in ids)
            y0 = min(objs[i]["layout"]["y"] for i in ids)
            cols = max(1, int(params.get("columns") or 3))
            colw = max(objs[i]["layout"]["w"] for i in ids) + 40
            rowh = max(objs[i]["layout"]["h"] for i in ids) + 40
            for n, oid in enumerate(ids):
                changes[oid] = {"x": x0 + (n % cols) * colw, "y": y0 + (n // cols) * rowh}
        if len(changes) > BULK_SNAPSHOT_OVER:
            svc.snapshot_save(ctx.project_id, f"before IRIS {action} {len(changes)}", by="agent")
        svc.set_layout(ctx.project_id, changes, by="agent", group=ctx.turn_id)
    except BoardError as exc:
        return _err(str(exc))
    except (TypeError, ValueError) as exc:
        return _err(f"bad number: {exc}")
    return {"ok": True, "action": action, "objects": [_addr(i) for i in ids]}


# ── track work ─────────────────────────────────────────────────────────────

def board_task(params: Dict[str, Any], ctx: BoardToolContext) -> Dict[str, Any]:
    """add / move / close a task bead (the plan feed adds plan steps by itself)."""
    action = str(params.get("action") or "add")
    if action == "add":
        return board_add({"kind": "task", "title": params.get("title"), "body": params.get("body") or "",
                          "status": params.get("status") or "backlog", "links": params.get("links")}, ctx)
    if action in ("move", "close"):
        status = "learned" if action == "close" else params.get("status")
        if status not in TASK_STATUSES:
            return _err(f"move needs status, one of {sorted(TASK_STATUSES)}")
        return board_update({"object_id": params.get("object_id"), "status": status}, ctx)
    return _err("action is add, move or close")


# ── comments ───────────────────────────────────────────────────────────────

def board_comments(params: Dict[str, Any], ctx: BoardToolContext) -> Dict[str, Any]:
    data = get_board_service().read(ctx.project_id)
    open_only = params.get("open_only", True)
    threads = [t for t in data["comments"] if not open_only or t.get("state") == "open"]
    return {"ok": True, "threads": [dict(_thread(t), messages_full=[
        {"by": m["by"], "text": m["text"]} for m in t.get("messages", [])[-6:]]) for t in threads[:40]]}


def board_reply(params: Dict[str, Any], ctx: BoardToolContext) -> Dict[str, Any]:
    svc = get_board_service()
    tid = str(params.get("thread_id") or "").removeprefix("thread:")
    text = str(params.get("text") or "").strip()
    if not tid or not text:
        return _err("thread_id and text are required")
    try:
        t = svc.reply(ctx.project_id, tid, text, by="agent", turn_id=ctx.turn_id)
        if params.get("resolve"):
            t = svc.resolve(ctx.project_id, tid)
    except BoardError as exc:
        return _err(str(exc))
    return {"ok": True, "address": f"thread:{tid}", "state": t["state"]}


def board_comment(params: Dict[str, Any], ctx: BoardToolContext) -> Dict[str, Any]:
    """The agent opens a thread on a plate (a question or a note for the user)."""
    svc = get_board_service()
    try:
        version = params.get("version")
        t = svc.add_comment(ctx.project_id, _oid(params.get("object_id"), ctx), str(params.get("text") or ""),
                            anchor=params.get("anchor"), by="agent",
                            expected_head=int(version) if isinstance(version, (int, str)) and str(version).isdigit()
                            else None)
    except BoardError as exc:
        return _err(str(exc))
    return {"ok": True, "address": f"thread:{t['id']}"}


# ── snapshots and history ──────────────────────────────────────────────────

def _connected(ctx):
    from backend.workspace.projects import get_project_service

    project = get_project_service().get(ctx.project_id)
    if not project.get("online") or not project.get("path"):
        raise BoardError("Connect a reachable project folder first.")
    return project


def project_ports(params, ctx):
    from backend.workspace.ports import get_port_service

    project = _connected(ctx)
    svc = get_port_service()
    root = project["path"]
    listeners = svc.listeners(root)
    return {"ok": True, "run_commands": [c["name"] for c in svc.run_commands(root, project.get("run_commands"))],
            "jobs": [{k: j[k] for k in ("id", "name", "running", "exit_code")} for j in svc.jobs(ctx.project_id)], "ports": [svc.probe(p) for p in sorted({l["port"] for l in listeners})[:16]]}


def project_run(params, ctx):
    from backend.workspace.ports import get_port_service

    project = _connected(ctx)
    job = get_port_service().start(ctx.project_id, project["path"], str(params.get("command_name") or ""),
                                   project.get("run_commands"))
    job.pop("cmd", None)
    return {"ok": job["running"], "job": job, "next": "Verify the server with project_ports before claiming it is up."}


def project_stop(params, ctx):
    from backend.workspace.ports import get_port_service

    svc = get_port_service()
    job = params.get("job_id")
    if not any(j["id"] == job for j in svc.jobs(ctx.project_id)):
        return _err("Choose a job of this project from project_ports.")
    stopped = svc.stop(job)
    return {"ok": not stopped["running"], "job_id": job}


def _preview_source(params, ctx):
    from pathlib import Path
    from backend.workspace.ports import get_port_service

    root = Path(_connected(ctx)["path"]).resolve()
    port, path = params.get("port"), params.get("html_path")
    if port is not None and not path and type(port) is int and get_port_service().preview_allowed(ctx.project_id, str(root), port):
        return f"http://127.0.0.1:{port}/", None
    if path and port is None:
        target = (root / str(path)).resolve()
        if (target.is_relative_to(root) and target.suffix.lower() in (".html", ".htm")
                and target.is_file() and target.stat().st_size <= FILE_BODY_MAX):
            return target.name, target.read_text("utf-8", errors="replace")
    raise BoardError("Use one listening port of this project or a small HTML file inside its folder.")


def preview_open(params, ctx):
    title, html = _preview_source(params, ctx)
    if html is not None:
        return board_add(dict(kind="page", title=title, body=html), ctx)
    svc = get_board_service()
    result = svc.upsert(ctx.project_id, kind="page", title=title, body=title,
                        meta={"preview_port": params["port"]}, source={"turn_id": ctx.turn_id},
                        by="agent", group=ctx.turn_id, layout=placement.place_new(svc.read(ctx.project_id)["objects"], "page"))
    return {"ok": True, "address": result["object"]["id"], "version": result["version"], "url": title}


async def _capture_preview(url, html):
    from playwright.async_api import Error as PlaywrightError, async_playwright
    from backend.workspace.media import chromium

    async with async_playwright() as pw:
        browser = await chromium.launch_renderer(pw, False)
        try:
            page = await browser.new_page(viewport={"width": 1280, "height": 800}, service_workers="block",
                                          accept_downloads=False)
            errors = []
            page.on("pageerror", lambda e: len(errors) < 4 and errors.append(str(e)[:300]))

            async def guard(route):
                request = route.request
                if html is not None or request.method != "GET" or not request.url.startswith(url):
                    return await route.abort()
                try:
                    response = await route.fetch(max_redirects=0, timeout=10000)
                except PlaywrightError:
                    return await route.abort()
                if 300 <= response.status < 400:
                    return await route.abort()
                await route.fulfill(response=response)

            await page.route("**/*", guard)
            await page.route_web_socket("**/*", lambda ws: ws.close())
            if html is not None:
                await page.set_content(html, timeout=15000)
            else:
                response = await page.goto(url, timeout=15000)
                if not response or not response.ok:
                    raise BoardError("The project server did not return a successful page.")
            if await page.locator("vite-error-overlay, nextjs-portal [data-nextjs-dialog-overlay]").count():
                errors.append("Development server error overlay")
            return await page.screenshot(timeout=10000), errors
        finally:
            await browser.close()


def preview_screenshot(params, ctx):
    from backend.workspace.video_tools import _run_async

    title, html = _preview_source(params, ctx)
    png, errors = _run_async(_capture_preview(title, html))
    svc = get_board_service()
    blob = svc.put_blob(ctx.project_id, png, "image/png")
    result = svc.upsert(ctx.project_id, kind="image", title="Preview of " + title, blob=blob,
                        by="agent", group=ctx.turn_id, source={"turn_id": ctx.turn_id},
                        layout=placement.place_new(svc.read(ctx.project_id)["objects"], "image"))
    return {"ok": not errors, "address": result["object"]["id"], "version": result["version"], "problems": errors,
            "image_path": str(svc.blob_path(ctx.project_id, blob["sha256"]))}


def board_snapshot(params: Dict[str, Any], ctx: BoardToolContext) -> Dict[str, Any]:
    svc = get_board_service()
    action = str(params.get("action") or "save")
    try:
        if action == "save":
            s = svc.snapshot_save(ctx.project_id, str(params.get("name") or ""), by="agent")
            return {"ok": True, "snapshot": s["id"], "name": s["name"]}
        if action == "restore":
            r = svc.snapshot_restore(ctx.project_id, str(params.get("snapshot_id") or ""),
                                     by="agent", group=ctx.turn_id)
            return {"ok": True, **r}
        if action == "undo":
            return {"ok": True, **svc.undo(ctx.project_id)}
        if action == "redo":
            return {"ok": True, **svc.redo(ctx.project_id)}
        if action == "list":
            return {"ok": True, "snapshots": svc.read(ctx.project_id)["snapshots"]}
        if action == "restore_version":
            # Parity with the user's version list: bring one plate back to an earlier version
            # as one agent undo group. Every version stays in history.
            version = params.get("version")
            if not str(version or "").isdigit():
                return _err("restore_version needs object_id and version (a number from board_open)")
            oid = _oid(params.get("object_id"), ctx)
            r = svc.restore_version(ctx.project_id, oid, int(version), by="agent", group=ctx.turn_id)
            return {"ok": True, "address": _addr(oid), "version": r["version"]}
    except BoardError as exc:
        return _err(str(exc))
    return _err("action is save, restore, undo, redo, list or restore_version")


# ── craft and verdicts (D29) ─────────────────────────────────────────────

def craft_guide(params: Dict[str, Any], ctx: BoardToolContext) -> Dict[str, Any]:
    """The craft notebook for a medium: grammar, levers, lenses (seeds), critique."""
    from backend.workspace import craft

    return craft.guide(str(params.get("medium") or ""), params.get("lens"), ctx.turn_id, params.get("topic"))


def board_verdict(params: Dict[str, Any], ctx: BoardToolContext) -> Dict[str, Any]:
    """Record the USER's verdict on an output the user judged (their words, not yours)."""
    svc = get_board_service()
    try:
        v = svc.set_verdict(ctx.project_id, _oid(params.get("object_id"), ctx), str(params.get("verdict") or ""),
                            str(params.get("note") or ""), by="user")
    except BoardError as exc:
        return _err(str(exc))
    return {"ok": True, **v}


def board_blueprint(params: Dict[str, Any], ctx: BoardToolContext) -> Dict[str, Any]:
    """The piece planned as structured data before production (backend/workspace/blueprint.py)."""
    from backend.workspace import blueprint

    return blueprint.board_blueprint(params, ctx)


def board_library(params: Dict[str, Any], ctx: BoardToolContext) -> Dict[str, Any]:
    """The studio library: tagged motion / transition / effect / look / text / 3D / sound / layout
    items (backend/workspace/library.py) - list, get (filled), save the agent's own."""
    from backend.workspace import library

    return library.board_library(params, ctx)


def scene_edit(params: Dict[str, Any], ctx: BoardToolContext) -> Dict[str, Any]:
    """The 3D scene plate (backend/workspace/scene_tools.py, T8.5)."""
    from backend.workspace import scene_tools

    return scene_tools.scene_edit(params, ctx)


def scene_render(params: Dict[str, Any], ctx: BoardToolContext) -> Dict[str, Any]:
    from backend.workspace import scene_tools

    return scene_tools.scene_render(params, ctx)


def scene_export(params: Dict[str, Any], ctx: BoardToolContext) -> Dict[str, Any]:
    from backend.workspace import scene_tools

    return scene_tools.scene_export(params, ctx)


HANDLERS: Dict[str, Callable[[Dict[str, Any], BoardToolContext], Dict[str, Any]]] = {
    "craft_guide": craft_guide,
    "board_blueprint": board_blueprint,
    "board_library": board_library,
    "scene_edit": scene_edit,
    "scene_render": scene_render,
    "cad_generate": partial(forge.run, "cad_generate"),
    "cad_edit": partial(forge.run, "cad_edit"),
    "cad_inspect": partial(forge.run, "cad_inspect"),
    "cad_export": partial(forge.run, "cad_export"),
    "scene_export": scene_export,
    "board_verdict": board_verdict,
    "board_read": board_read,
    "board_find": board_find,
    "board_open": board_open,
    "board_add": board_add,
    "board_update": board_update,
    "board_remove": board_remove,
    "board_layout": board_layout,
    "board_task": board_task,
    "board_comments": board_comments,
    "board_reply": board_reply,
    "board_comment": board_comment,
    "board_snapshot": board_snapshot,
    "project_run": project_run,
    "project_stop": project_stop,
    "project_ports": project_ports,
    "preview_open": preview_open,
    "preview_screenshot": preview_screenshot,
}


def _as_params(name: str, params: Any) -> Dict[str, Any]:
    """The arguments as a dict, whatever shape the caller used. Measured 2026-12-07 (promo
    gate A13): a Workbench script called tools.video_export("obj:...") with a bare value and
    the export failed on str.get after a good draft. A JSON string is parsed; a bare value
    goes to the tool's first required parameter; a list of one dict is that dict."""
    if isinstance(params, dict):
        return params
    if params is None:
        return {}
    if isinstance(params, (list, tuple)) and len(params) == 1 and isinstance(params[0], dict):
        return dict(params[0])
    if isinstance(params, str):
        import json as _json

        try:
            got = _json.loads(params)
            if isinstance(got, dict):
                return got
        except ValueError:
            pass
    try:
        from backend.agent.tool_registry import resolve_tool

        spec = resolve_tool(name)
        req = list(getattr(spec, "required", None) or [])
        if req:
            return {req[0]: params}
    except Exception:  # noqa: BLE001 - fall through to the readable error below
        pass
    return {"_unparsed": params}


def run(name: str, params: Dict[str, Any], ctx: BoardToolContext) -> Dict[str, Any]:
    """Dispatch one board tool. Never raises: an error is a result the model reads."""
    from backend.workspace.modules import unavailable
    if reason := unavailable(name):
        return _err(reason)
    fn = HANDLERS.get(name)
    if fn is None:
        from backend.workspace import image_tools, page_tools, scene_tools, video_tools
        fn = (video_tools.HANDLERS.get(name) or image_tools.HANDLERS.get(name) or page_tools.HANDLERS.get(name)
              or scene_tools.HANDLERS.get(name))
    if fn is None:
        return _err(f"unknown board tool {name}")
    from backend.workspace.board_service import board_scope
    params = _as_params(name, params)
    token = board_scope.set((ctx.project_id, getattr(ctx, "session_id", None)))
    try:
        if name not in ("board_open", "board_read", "board_find") and (
                params.get("object_id") or params.get("object_ids")):
            get_board_service().guard_targets(ctx.project_id, params)
        out = fn(params, ctx)
    except BoardError as exc:
        out = _err(str(exc))
    except Exception as exc:  # noqa: BLE001 - a tool error must reach the model, not crash the turn
        logger.exception("[board_tools] %s failed project=%s turn=%s", name, ctx.project_id, ctx.turn_id)
        out = _err(f"{type(exc).__name__}: {exc}")
    finally:
        board_scope.reset(token)
    logger.info("[board_tools] %s project=%s turn=%s ok=%s", name, ctx.project_id, ctx.turn_id, out.get("ok"))
    return out
