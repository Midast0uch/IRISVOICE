"""Derived composition state for the workspace hub (REQ-26, D30).

One read-only projection of the board at call time. The board service remains the only
store and writer; Reel remains the only timeline authority. No renders, network calls,
new lanes, caches or phase-domain state live here.
"""
from __future__ import annotations

import json
import logging
import re
from typing import Any, Dict, Iterable, List, Optional, Tuple

from backend.workspace.board_service import get_board_service
from backend.workspace.media import reel

logger = logging.getLogger(__name__)

ROOT_MAX = 8
COMMENTS_MAX = 12
COMMENT_TEXT_MAX = 240
EXPORTS_MAX = 8
MEDIA_MAX = 40
SOURCES_MAX = 24
_JSON_FENCE = re.compile(r"```json\s*(\{.*?\})\s*```", re.S)
_VERSION_RE = re.compile(r"@v(\d+)\b")


def _body(head: Optional[Dict[str, Any]]) -> str:
    if not head:
        return ""
    body = head.get("body")
    return body if isinstance(body, str) else ""


def _program(head: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    body = _body(head)
    if not body:
        raise ValueError("the video program is not an inline JSON body")
    try:
        prog = json.loads(body)
    except ValueError as exc:
        raise ValueError(f"not valid JSON: {exc}") from exc
    if not isinstance(prog, dict):
        raise ValueError("the video program is not a JSON object")
    return prog


def _root_entry(obj: Dict[str, Any], head: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    out = {"id": obj["id"], "kind": obj.get("kind"), "head_version": obj.get("head_version")}
    if head and head.get("branch_of") is not None:
        out["branch_of"] = head["branch_of"]
    return out


def _is_export(obj: Dict[str, Any], head: Optional[Dict[str, Any]]) -> bool:
    meta = (head or {}).get("meta") or {}
    return (obj["id"].endswith("-export") or meta.get("from_version") is not None
            or bool((meta.get("lineage") or {}).get("program")))


def _blueprint_root(data: Dict[str, Any], turn_id: Optional[str], candidates: List[str]) -> Optional[str]:
    """The blueprint deliver target when it names a real video plate; no guessed newest root."""
    if not turn_id:
        return None
    from backend.workspace import blueprint

    rec = blueprint.turn_record(turn_id)
    direct = next((oid for oid in candidates if any(rec.get(k) == oid for k in ("composition", "root", "video"))), None)
    if direct:
        return direct
    plate = rec.get("plate")
    if not plate:
        return None
    head = (data.get("heads") or {}).get(plate)
    body = _body(head)
    match = _JSON_FENCE.search(body)
    try:
        doc = json.loads(match.group(1) if match else body)
    except ValueError:
        return None
    deliver = doc.get("deliver") if isinstance(doc, dict) else None
    if deliver is None:
        return None
    text = json.dumps(deliver)
    return next((oid for oid in candidates if oid in text), None)


def _media(prog: Dict[str, Any]) -> List[str]:
    refs: List[str] = []

    def add(value: Any) -> None:
        if isinstance(value, str) and value.startswith(("media:", "obj:")) and value not in refs:
            refs.append(value)

    for it in prog.get("items") or []:
        if isinstance(it, dict):
            add(it.get("clip"))
    for group, keys in ((prog.get("layers") or [], ("src", "clip")),
                        (prog.get("overlays") or [], ("clip",)),
                        (prog.get("audio") or [], ("src",))):
        for entry in group:
            if isinstance(entry, dict):
                for key in keys:
                    add(entry.get(key))
    music = prog.get("music") or {}
    if isinstance(music, dict):
        add(music.get("src"))
    return refs


def _comments(data: Dict[str, Any], related: Iterable[str]) -> Tuple[List[Dict[str, Any]], int]:
    ids = set(related)
    rows = []
    for thread in data.get("comments") or []:
        if thread.get("state") != "open" or thread.get("object_id") not in ids:
            continue
        user_messages = [m for m in thread.get("messages") or [] if m.get("by") == "user"]
        if not user_messages:
            continue
        text = str(user_messages[-1].get("text") or "")
        rows.append({"thread_id": thread.get("id"), "object_id": thread.get("object_id"),
                     "version": thread.get("version"), "anchor": thread.get("anchor"),
                     "text": text[:COMMENT_TEXT_MAX], "delivered": bool(thread.get("delivered")),
                     "send_now": bool(thread.get("send_now"))})
    omitted = max(0, len(rows) - COMMENTS_MAX)
    return rows[:COMMENTS_MAX], omitted


def _exports(data: Dict[str, Any], root: Dict[str, Any]) -> Tuple[List[Dict[str, Any]], int]:
    rows = []
    root_id = root["id"]
    current = int(root.get("head_version") or 0)
    for obj in data.get("objects") or []:
        if obj.get("kind") != "video":
            continue
        head = (data.get("heads") or {}).get(obj["id"])
        meta = (head or {}).get("meta") or {}
        lineage = meta.get("lineage") or {}
        program = str(lineage.get("program") or "")
        if obj["id"] != f"{root_id}-export" and not program.startswith(root_id + "@"):
            continue
        from_version = meta.get("from_version")
        if from_version is None:
            match = _VERSION_RE.search(program)
            from_version = int(match.group(1)) if match else None
        rows.append({"id": obj["id"], "from_version": from_version,
                     "current_version": current,
                     "stale": from_version is not None and int(from_version) != current})
    omitted = max(0, len(rows) - EXPORTS_MAX)
    return rows[:EXPORTS_MAX], omitted


def _sources(data: Dict[str, Any], root_id: str) -> Tuple[List[Dict[str, Any]], int, List[str]]:
    objects = {o["id"]: o for o in data.get("objects") or []}
    ids: List[str] = []
    for obj in data.get("objects") or []:
        for link in obj.get("links") or []:
            if (obj["id"] == root_id and link.get("to") in objects
                    and not _is_export(objects[link["to"]], data["heads"].get(link["to"]))):
                ids.append(link["to"])
            elif link.get("to") == root_id and obj["id"] not in ids:
                ids.append(obj["id"])
    ids = list(dict.fromkeys(ids))
    rows = [{"id": oid, "available": not bool(objects[oid].get("removed_at"))} for oid in ids]
    omitted = max(0, len(rows) - SOURCES_MAX)
    return rows[:SOURCES_MAX], omitted, ids


def code_source(binding: Dict[str, Any], objects: Dict[str, Dict[str, Any]]) -> Dict[str, Any]:
    """Compare the revision used with the live project. Never advance a binding on read."""
    oid = binding.get("code_plate")
    if not isinstance(oid, str) or not oid:
        return {}
    obj = objects.get(oid) or {}
    current = obj.get("head_version") if obj.get("kind") == "code" and not obj.get("removed_at") else None
    used = binding.get("code_version")
    if type(used) is not int or used < 1:
        used = None
    status = ("unavailable" if current is None else "unknown" if used is None
              else "current" if current == used else "changed")
    return {"code_plate": oid, "code_version": used, "current_version": current, "status": status}


def plate_read(plate):
    """Addressed facts from a successful open, without copying text or execution state."""
    from backend.workspace.plateref import parse

    refs = []

    def add(address, version, relation):
        if isinstance(address, str) and address and len(address) <= 160:
            oid = address if address.startswith("obj:") else "obj:" + address
            if not re.fullmatch(r"obj:[\w:.-]+", oid):
                return
            row = (oid, version if type(version) is int else None, relation)
            if row not in refs and len(refs) < 6:
                refs.append(row)

    for ref in (plate.get("references") or [])[:6]:
        add(ref.get("plate"), ref.get("version"), "source")
    for binding in [plate.get("code_source") or {}, *(plate.get("graphic_sources") or [])[:6]]:
        add(binding.get("code_plate"), binding.get("code_version"), "code")
    for tex in (plate.get("textures") or [])[:6]:
        add(tex.get("plate"), tex.get("version"), "texture")
        add(tex.get("design"), tex.get("design_version"), "design")
    origin = ((plate.get("meta") or {}).get("lineage") or {}).get("program")
    if isinstance(origin, str) and len(origin) <= 160:
        parsed = parse(origin)
        if parsed:
            add(parsed[0], parsed[1], "program")
    for link in (plate.get("links") or [])[:6]:
        kind, _, target = link.partition("->")
        if kind in ("depends", "produced", "user"):
            add(target, None, kind)
    return {"address": plate["address"], "version": plate["version"], "refs": refs}


def plate_view(project, reads, conflicts=()):
    """Compare a bounded working set with live heads, without acknowledging a read."""
    if not reads:
        return ""
    requests = []
    for read in reads:
        requests.append((read["address"], read["version"], "observed"))
    for read in reads:
        for addr, version, role in read.get("refs", ()):
            requests.append((addr, version, f"{role} of {read['address']}"))
    unique = list(dict.fromkeys(requests))
    heads = get_board_service().plate_headers(project, {r[0] for r in unique[:12]})
    lines = []
    for addr, version, role in unique[:12]:
        head = heads.get(addr)
        label = f"{role} {addr}" + (f"@v{version}" if version else "")
        if head is None:
            status = "unavailable"
        else:
            status = f"{head['kind']} head v{head['version']}"
            if version and version != head["version"]:
                status += " changed"
        if addr in conflicts:
            status += " conflicting reads"
        lines.append(f"{label} ({status})")
    if len(unique) > 12:
        lines.append("more inputs omitted")
    return "Plate observations and bindings (advisory): " + " | ".join(lines)[:1100]


def graphic_sources(prog, objects):
    """Reel items and overlays can carry a versioned code source without a link."""
    by_id = {o["id"]: o for o in objects if o.get("kind") == "code"}
    for group in ("items", "overlays"):
        entries = prog.get(group)
        if not isinstance(entries, list):
            continue
        for i, row in enumerate(entries):
            source = row.get("graphic_source") if isinstance(row, dict) else None
            if isinstance(source, dict):
                yield {"group": group, "index": i, "sha256": source.get("sha256"),
                       **({"source_camera": source["camera"]} if source.get("camera") else {}),
                       **code_source(source, by_id)}


def resolve_inputs(project_id, data, bindings, catalog=None, media=()):
    """Trace native clips and literal program inputs without executing a program."""
    from backend.workspace import board_tools as bt, plateref, video_tools as vt
    from backend.workspace.media import imagecomp

    ctx = bt.BoardToolContext(project_id)
    objects = {o["id"]: o for o in data["objects"]}

    def resolve(ref):
        nonlocal catalog
        parsed = plateref.parse(ref)
        if parsed:
            source, used, _ = parsed
            if not used:
                return {"ref": ref, "status": "unpinned"}
        else:
            if catalog is None:
                catalog = vt.media_index(ctx)
            matches = catalog.get(ref, {}).get("plate_origins", [])
            if len(matches) != 1:
                return {"ref": ref, "status": "ambiguous" if matches else "unresolved"}
            source, used = matches[0]
        obj = objects.get(source, {})
        current = None if obj.get("removed_at") else obj.get("head_version")
        return {"ref": ref, "id": source, "version": used, "current_version": current,
                "status": "unavailable" if current is None else "current" if current == used else "changed"}

    seen = {}
    for use in bindings:
        oid, version = use.get("code_plate"), use.get("code_version")
        if not oid or not version or use.get("status") == "unavailable":
            continue
        key = (oid, version)
        if key in seen:
            use.update(seen[key])
            continue
        detail = seen[key] = {}
        try:
            head = data["heads"].get(oid) or {}
            if head.get("n") != version:
                head = next((v for v in get_board_service().versions(project_id, oid)
                             if v["n"] == version), {})
            code = bt._text_head(ctx, head)
        except (OSError, ValueError, KeyError):
            code = None
        if not code:
            detail["inputs_unavailable"] = True
        else:
            refs = list(dict.fromkeys(imagecomp.program_pictures(code) + imagecomp.program_clips(code)))
            detail["inputs"] = [resolve(ref) for ref in refs[:MEDIA_MAX]]
            if len(refs) > MEDIA_MAX:
                detail["inputs_omitted"] = len(refs) - MEDIA_MAX
        use.update(detail)
    return [row for row in map(resolve, media) if row["status"] != "unresolved"]


def snapshot(project_id: str, *, turn_id: Optional[str] = None,
             root_id: Optional[str] = None, catalog=None) -> Dict[str, Any]:
    """Current composition state, derived on demand and never persisted."""
    data = get_board_service().read(project_id, include_removed=True)
    objects = [o for o in data.get("objects") or [] if o.get("kind") == "video"]
    heads = data.get("heads") or {}
    candidates = [o for o in objects if not o.get("removed_at") and not _is_export(o, heads.get(o["id"]))]
    candidate_ids = [o["id"] for o in candidates]
    selected = root_id or _blueprint_root(data, turn_id, candidate_ids)
    by_id = {o["id"]: o for o in objects}

    out: Dict[str, Any] = {"project_id": project_id, "rev": data.get("rev"), "roots": [],
                           "composition": {}, "media": [], "sources": [],
                           "user_intent": {"open_comments": []}, "exports": [],
                           "truncated": False, "omitted": {}}
    omitted = {"roots": 0, "comments": 0, "exports": 0, "media": 0, "sources": 0}
    root: Optional[Dict[str, Any]] = None
    if selected:
        obj = by_id.get(selected)
        if obj is None:
            out["error"] = f"composition root not found: {selected}"
            return out
        root = obj
        out["roots"] = [_root_entry(obj, heads.get(obj["id"]))]
    else:
        out["roots"] = [_root_entry(o, heads.get(o["id"])) for o in candidates[:ROOT_MAX]]
        omitted["roots"] = max(0, len(candidates) - ROOT_MAX)
        if len(candidates) == 1:
            root = candidates[0]
        elif candidates:
            return _finish(out, data, candidate_ids, omitted)

    if root is None:
        return _finish(out, data, candidate_ids, omitted)
    root_id = root["id"]
    try:
        if root.get("removed_at"):
            raise ValueError("the composition root is removed")
        prog = _program(heads.get(root_id))
        resolved = reel.resolve_composition(prog)
        out["composition"] = {"id": root_id, "version": root.get("head_version"), **resolved}
        refs = _media(prog)
        out["media"] = refs[:MEDIA_MAX]
        bindings = list(graphic_sources(prog, data["objects"]))
        from backend.workspace import plateref
        references = plateref.statuses(project_id, prog, data)
        if references:
            out["references"] = references     # D40: pinned plate references and their staleness
        native = resolve_inputs(project_id, data, bindings[:SOURCES_MAX], catalog, out["media"])
        if native:
            out["media_sources"] = native
        if bindings:
            out["graphic_sources"] = bindings[:SOURCES_MAX]
            omitted["inputs"] = sum(b.get("inputs_omitted", 0) for b in out["graphic_sources"])
            omitted["graphic_sources"] = max(0, len(bindings) - SOURCES_MAX)
        omitted["media"] = max(0, len(refs) - MEDIA_MAX)
    except ValueError as exc:
        out["composition"] = {"id": root_id, "version": root.get("head_version"), "error": str(exc)}

    sources, omitted["sources"], source_ids = _sources(data, root_id)
    removed = {o["id"] for o in data["objects"] if o.get("removed_at")}
    for use in [*out.get("graphic_sources", []), {"inputs": out.get("media_sources", [])}]:
        for oid in [use.get("code_plate"), *(r.get("id") for r in use.get("inputs", []))]:
            if oid and oid not in source_ids:
                source_ids.append(oid)
                if len(sources) < SOURCES_MAX:
                    sources.append({"id": oid, "available": bool(heads.get(oid)) and oid not in removed})
                else:
                    omitted["sources"] += 1
    out["sources"] = sources
    out["exports"], omitted["exports"] = _exports(data, root)
    out["user_intent"]["open_comments"], omitted["comments"] = _comments(data, [root_id, *source_ids])
    return _finish(out, data, [], omitted)


def _finish(out: Dict[str, Any], data: Dict[str, Any], related: List[str],
            omitted: Dict[str, int]) -> Dict[str, Any]:
    if not out["user_intent"]["open_comments"] and related:
        out["user_intent"]["open_comments"], omitted["comments"] = _comments(data, related)
    out["omitted"] = {k: v for k, v in omitted.items() if v}
    out["truncated"] = bool(out["omitted"])
    return out
