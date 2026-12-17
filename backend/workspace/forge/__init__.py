"""CAD plate actions. Both editor and agent commit only after evaluation."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory


def _patch(document, changes):
    if not isinstance(changes, list) or not 1 <= len(changes) <= 128:
        raise ValueError("patch needs 1 to 128 JSON Patch operations")
    for change in changes:
        op, path = change["op"], change["path"]
        if op not in ("add", "remove", "replace") or not path.startswith("/"):
            raise ValueError("use add, remove or replace with an absolute JSON Pointer")
        keys = [x.replace("~1", "/").replace("~0", "~") for x in path[1:].split("/")]
        parent = document
        for key in keys[:-1]:
            if isinstance(parent, list):
                if not key.isdecimal():
                    raise ValueError("invalid list index")
                key = int(key)
            parent = parent[key]
        key = keys[-1]
        if isinstance(parent, list):
            if key == "-" and op == "add":
                key = len(parent)
            elif key.isdecimal() and int(key) <= len(parent):
                key = int(key)
            else:
                raise ValueError("invalid list index")
            if op == "add":
                parent.insert(key, change["value"])
                continue
        if op == "remove":
            del parent[key]
        else:
            if op == "replace" and isinstance(parent, dict) and key not in parent:
                raise ValueError(f"missing field {path}")
            parent[key] = change["value"]


def prepare(svc, pid, body):
    """Validate before acquiring a board write lock, including whole-body UI saves."""
    from .evaluate import evaluate
    from .export import encode
    from backend.workspace.board_service import BoardError

    try:
        parts, checks = evaluate(json.loads(body), pid)
        name = next(iter(parts))
        preview = svc.put_blob(pid, encode(parts[name][0], "glb"), "model/gltf-binary")
        measures = {k: {**v, "faces": list(v["faces"])} for k, (_, v) in parts.items()}
        return {"parts": measures, "checks": checks, "preview": preview, "part": name, "warnings": []}
    except (ValueError, TypeError, KeyError, IndexError, OSError, ImportError, RuntimeError, RecursionError) as exc:
        raise BoardError(f"Forge: {exc}") from exc


def run(name, params, ctx, *, by="agent"):
    from backend.workspace import board_tools as bt
    from backend.workspace.board_service import BoardError, get_board_service
    from .evaluate import evaluate
    from .export import encode

    svc = get_board_service()
    pid = ctx.project_id
    oid = version = None
    title = params.get("title") or "Forge part"
    try:
        if name == "cad_generate":
            program = params["program"]
        else:
            oid = bt._oid(params.get("object_id"), ctx)
            data = svc.read(pid)
            obj = next((o for o in data["objects"] if o["id"] == oid and o["kind"] == "cad"), None)
            if not obj:
                return bt._err("Open a CAD plate from this project.")
            version, title = obj["head_version"], obj["title"]
            if params.get("base_version", version) != version:
                return bt._err(f"CAD plate changed to v{version}. Reopen before editing.")
            program = json.loads(bt._text_head(ctx, data["heads"][oid]))
            if name == "cad_edit":
                _patch(program, params["patch"])
        if name in ("cad_generate", "cad_edit"):
            saved = svc.upsert(pid, object_id=oid, title=title, kind="cad", by=by, group=ctx.turn_id,
                               body=json.dumps(program, ensure_ascii=False, indent=2),
                               base_version=version, expected_head=version)
            return {"ok": True, "address": bt._addr(saved["object"]["id"]),
                    "version": saved["version"], "parts": saved["parts"]}
        parts, checks = evaluate(program, pid)
        part = params.get("part") or next(iter(parts))
        mesh, _ = parts[part]
        if name == "cad_export":
            from backend.workspace import video_tools as vt
            fmt = params.get("format", "stl")
            mime = {"stl":"model/stl", "glb":"model/gltf-binary", "obj":"model/obj",
                    "3mf":"model/3mf", "svg":"image/svg+xml"}[fmt]
            if params.get("save_as") and Path(params["save_as"]).suffix.lower() != "." + fmt:
                raise ValueError(f"save_as must end in .{fmt}")
            if by == "user":
                blob = svc.put_blob(pid, encode(mesh, fmt), mime)
                return {"ok": True, "media": blob["sha256"]}
            with TemporaryDirectory() as tmp:
                path = Path(tmp) / f"forge-{oid.split(':')[-1]}-v{version}.{fmt}"
                path.write_bytes(encode(mesh, fmt))
                result = vt._store(ctx, path, mime, params.get("save_as"), name,
                                   {"plate": oid, "part": part, "version": version}, exclusive=True)
                return {"ok": True, "version": version, "part": part, **result}
        measures = {k: {**v, "faces": list(v["faces"])} for k, (_, v) in parts.items()}
        return {"ok": True, "address": bt._addr(oid), "version": version, "parts": measures,
                "checks": checks, "program": program}
    except BoardError as exc:
        return bt._err(str(exc))
    except (ValueError, TypeError, KeyError, IndexError, OSError, ImportError, RuntimeError) as exc:
        return bt._err(f"Forge: {exc}")
