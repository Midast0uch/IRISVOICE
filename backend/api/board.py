"""REST API of the workspace-hub board (T2.5; design.md "Components", CT-1).

Every route calls the one board service (backend/workspace/board_service.py) in a
worker thread: its operations take a per-board lock and a blob write touches the
disk, so neither may run on the event loop. Live changes reach every client as
WebSocket ``board:*`` events (``install_board_events``), never through polling.
"""
from __future__ import annotations

import asyncio
import logging
from typing import Any, Dict, Optional

from fastapi import APIRouter, Request
from fastapi.responses import FileResponse, JSONResponse, Response

from backend.workspace.board_service import BoardError, get_board_service
from backend.workspace.projects import ProjectError, get_project_service

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/board", tags=["board"])

_MAX_BLOB_BYTES = 512 * 1024 * 1024   # one upload; the per-board budget still applies


def _err(exc: Exception) -> JSONResponse:
    msg = str(exc)
    # A missing THING is 404; bad input (an unknown kind, status, field) is 400.
    missing = ("unknown object", "unknown comment", "unknown snapshot", "unknown project",
               "invalid project")
    status = 404 if msg.startswith(missing) else 400
    return JSONResponse({"error": msg}, status_code=status)


async def _call(fn, *args, **kwargs) -> Any:
    try:
        return await asyncio.to_thread(fn, *args, **kwargs)
    except (BoardError, ProjectError) as exc:
        return _err(exc)


async def _json(request: Request) -> Dict[str, Any]:
    try:
        body = await request.json()
    except Exception:  # noqa: BLE001 - an empty or bad body is a 400 below
        return {}
    return body if isinstance(body, dict) else {}


# ── projects (REQ-6 AC1, AC4) ───────────────────────────────────────────────
@router.get("/projects")
async def list_projects():
    projects = await asyncio.to_thread(get_project_service().list)
    return {"projects": projects, "default": get_project_service().default_id()}


@router.post("/projects/connect")
async def connect_project(request: Request):
    body = await _json(request)
    return await _call(get_project_service().connect_folder, body.get("path"), body.get("name"))


@router.post("/projects/default")
async def set_default_project(request: Request):
    body = await _json(request)
    return await _call(get_project_service().set_default, str(body.get("id") or ""))


# ── board ───────────────────────────────────────────────────────────────────
@router.get("/{project_id}")
async def read_board(project_id: str):
    svc = get_board_service()

    def _read():
        board = svc.read(project_id)
        board["save_state"] = svc.save_state(project_id)
        return board

    return await _call(_read)


@router.get("/{project_id}/save_state")
async def save_state(project_id: str):
    return await _call(get_board_service().save_state, project_id)


@router.get("/{project_id}/removed")
async def removed(project_id: str):
    return await _call(lambda: {"objects": get_board_service().removed(project_id)})


@router.get("/{project_id}/objects/{object_id}/versions")
async def versions(project_id: str, object_id: str):
    return await _call(lambda: {"versions": get_board_service().versions(project_id, object_id)})


@router.post("/{project_id}/objects")
async def upsert(project_id: str, request: Request):
    b = await _json(request)
    body = b.get("body")
    if b.get("kind") in ("image", "video", "model3d") and isinstance(body, str):
        # Parity with the agent's tools: the same validation, and plate references
        # (D40) save pinned. Whole-body saves from the studios used to skip both.
        from backend.workspace.board_tools import user_body

        try:
            body = await asyncio.to_thread(user_body, project_id, str(b.get("kind")), body)
        except BoardError as exc:
            return _err(exc)
    return await _call(
        get_board_service().upsert, project_id,
        kind=str(b.get("kind") or ""), title=str(b.get("title") or "Untitled"),
        object_id=b.get("object_id"), body=body, meta=b.get("meta"),
        by=str(b.get("by") or "user") if b.get("by") in ("user", "drag") else "user",
        source=b.get("source") if isinstance(b.get("source"), dict) else None,
        layout=b.get("layout") if isinstance(b.get("layout"), dict) else None,
        base_version=b.get("base_version"), status=b.get("status"), group=b.get("group"),
        expected_head=b.get("expected_head"),
    )


@router.post("/{project_id}/objects/{object_id}/design_preview")
async def design_preview(project_id: str, object_id: str, request: Request):
    import json
    from backend.workspace.image_tools import design_preview as preview

    result = await _call(preview, project_id, object_id, await _json(request))
    if isinstance(result, JSONResponse):
        return result
    data, measure = result
    headers = {"Cache-Control": "no-store"}
    if measure:
        headers["X-IRIS-Overlap"] = json.dumps(measure)
    return Response(data, media_type="image/png", headers=headers)


@router.post("/{project_id}/objects/{object_id}/lighting_preview")
async def lighting_preview(project_id: str, object_id: str, version: int, environment: str,
                           part: str = "", roughness: Optional[float] = None, clearcoat: Optional[float] = None,
                           contact_shading: Optional[bool] = None):
    from backend.workspace.scene_tools import lighting_preview as preview

    result = await _call(preview, project_id, object_id, version, environment, part, roughness, clearcoat, contact_shading)
    if isinstance(result, JSONResponse):
        return result
    return Response(result, media_type="image/png", headers={"Cache-Control": "no-store"})


@router.post("/{project_id}/objects/{object_id}/audio_fx")
async def audio_fx(project_id: str, object_id: str, request: Request):
    """Audition or commit the Reel effect chain on a revision-bound audio blob."""
    params = await _json(request)

    def render():
        import tempfile
        from pathlib import Path
        from backend.workspace.media import ffmpeg as ff, reel

        svc = get_board_service()
        board = svc.read(project_id)
        obj = next((o for o in board["objects"] if o["id"] == object_id), None)
        head = board["heads"].get(object_id) or {}
        blob = head.get("blob") or {}
        if not obj or obj["kind"] != "audio" or not blob:
            raise BoardError("Select a rendered audio clip.")
        version = obj["head_version"]
        if params.get("version") != version:
            raise BoardError("Audio changed. Reopen the latest revision.")
        # Reopen a saved mix against its dry audio so moving a slider twice
        # does not apply the entire chain twice.
        meta = head.get("meta") or {}
        original = version
        if meta.get("dry_sha") and meta.get("source_version"):
            original = meta["source_version"]
            dry = next((v for v in svc.versions(project_id, object_id) if v["n"] == original), {})
            blob = dry.get("blob")
            if not blob or blob["sha256"] != meta["dry_sha"]:
                raise BoardError("The original audio revision is unavailable.")
            if params.get("save") is True and params.get("fx") == {}:
                return svc.upsert(project_id, object_id=object_id, kind="audio", title=obj["title"],
                                  by="user", base_version=version, expected_head=version,
                                  blob=blob, meta=dry.get("meta") or {})
        fx = params.get("fx")
        if not isinstance(fx, dict) or not fx:
            raise BoardError("Choose at least one effect.")
        try:
            errors = reel.validate_audio_fx(fx)
            for key, value in fx.items():
                if key not in ("echo", "eq", "telephone", "chorus", "reverse") and type(value) not in (int, float):
                    errors.append(f"{key} needs a number")
            for key, fields in (("eq", {"low_db", "mid_db", "high_db"}), ("echo", {"delay_ms", "decay"})):
                if key in fx and (not isinstance(fx[key], dict) or set(fx[key]) - fields or
                                  any(type(v) not in (int, float) for v in fx[key].values())):
                    errors.append(f"Invalid {key} settings")
            for flag in ("reverse", "telephone", "chorus"):
                if flag in fx and not isinstance(fx[flag], bool):
                    errors.append(f"{flag} must be on or off")
            if errors:
                raise BoardError("; ".join(errors))
            chain = reel.audio_fx_chain(fx)
        except BoardError:
            raise
        except (TypeError, ValueError, OverflowError) as exc:
            raise BoardError("Invalid effect values.") from exc
        if not chain:
            raise BoardError("Adjust an effect before previewing.")
        source = svc.blob_path(project_id, blob["sha256"])
        try:
            info = ff.probe(str(source))
            if not info["audio"] or not 0 < info["duration"] <= 300:
                raise BoardError("Effects support audio clips up to five minutes.")
            rate = reel.VO_RATE
            filters = [f"aformat=sample_rates={rate}:channel_layouts=stereo",
                       "atrim=duration=300", *chain, "alimiter=limit=0.98:level=false:latency=true"]
            with tempfile.TemporaryDirectory(prefix="iris-audio-") as tmp:
                out = Path(tmp) / "mix.wav"
                ff.run(["-nostdin", "-protocol_whitelist", "file,pipe", "-i", str(source),
                        "-map", "0:a:0", "-af", ",".join(filters), "-t", "305",
                        "-c:a", "pcm_s16le", str(out)], timeout=60, label="audio plate")
                result = ff.probe(str(out))
                if not result["audio"] or not result["duration"] > 0:
                    raise BoardError("The mix produced no audio.")
                data = out.read_bytes()
        except BoardError:
            raise
        except Exception as exc:
            logger.warning("[audio] render failed project=%s object=%s: %r", project_id, object_id, exc)
            raise BoardError("Audio processing failed. Check the codec and local FFmpeg installation.") from exc
        if params.get("save") is not True:
            return Response(data, media_type="audio/wav", headers={"Cache-Control": "no-store"})
        return svc.upsert(project_id, object_id=object_id, kind="audio", title=obj["title"],
                          by="user", base_version=version, expected_head=version,
                          blob=svc.put_blob(project_id, data, "audio/wav"),
                          meta={"fx": fx, "source_version": original, "dry_sha": blob["sha256"],
                                "seconds": result["duration"]})

    return await _call(render)


@router.post("/{project_id}/objects/{object_id}/cad_export")
async def cad_export(project_id: str, object_id: str, request: Request):
    from backend.workspace.board_tools import BoardToolContext
    from backend.workspace.forge import run
    b = await _json(request)
    params = {k: b.get(k) for k in ("part", "format", "base_version")}
    result = await _call(run, "cad_export", dict(params, object_id=object_id),
                         BoardToolContext(project_id), by="user")
    if isinstance(result, JSONResponse):
        return result
    if not result.get("ok"):
        return _err(BoardError(result.get("error", "CAD export failed")))
    return result


@router.post("/{project_id}/objects/{object_id}/scene_mesh")
async def scene_mesh(project_id: str, object_id: str, request: Request):
    from backend.workspace.scene_tools import inspection_mesh

    result = await _call(inspection_mesh, project_id, object_id, await _json(request))
    if isinstance(result, JSONResponse):
        return result
    return Response(result, media_type="model/gltf-binary", headers={"Cache-Control": "no-store"})


@router.post("/{project_id}/objects/{object_id}/restore_version")
async def restore_version(project_id: str, object_id: str, request: Request):
    b = await _json(request)
    return await _call(get_board_service().restore_version, project_id, object_id, int(b.get("n", 0)))


@router.post("/{project_id}/objects/{object_id}/view_state")
async def view_state(project_id: str, object_id: str, request: Request):
    b = await _json(request)
    return await _call(lambda: {"rev": get_board_service().set_view_state(
        project_id, object_id, b.get("view_state") or {})})


@router.post("/{project_id}/objects/{object_id}/restore")
async def restore_removed(project_id: str, object_id: str):
    return await _call(get_board_service().restore_removed, project_id, object_id)


@router.post("/{project_id}/layout")
async def layout(project_id: str, request: Request):
    b = await _json(request)
    changes = b.get("changes")
    if not isinstance(changes, dict):
        return JSONResponse({"error": "changes must be an object"}, status_code=400)
    return await _call(get_board_service().set_layout, project_id, changes, by="user",
                       group=b.get("group"))


@router.post("/{project_id}/hold")
async def hold(project_id: str, request: Request):
    b = await _json(request)
    svc = get_board_service()
    object_id = str(b.get("object_id"))

    def _do() -> Dict[str, Any]:
        if b.get("release"):
            svc.release(project_id, object_id)
        else:
            svc.hold(project_id, object_id)
        return {"ok": True}

    return await _call(_do)


@router.post("/{project_id}/link")
async def link(project_id: str, request: Request):
    b = await _json(request)
    return await _call(get_board_service().link, project_id, str(b.get("from")), str(b.get("to")),
                       str(b.get("kind") or "user"), remove=bool(b.get("remove")))


@router.post("/{project_id}/remove")
async def remove(project_id: str, request: Request):
    b = await _json(request)
    ids = [str(i) for i in (b.get("ids") or []) if i]
    if not ids:
        return JSONResponse({"error": "ids required"}, status_code=400)
    return await _call(get_board_service().remove, project_id, ids, group=b.get("group"))


@router.post("/{project_id}/undo")
async def undo(project_id: str):
    return await _call(get_board_service().undo, project_id)


@router.post("/{project_id}/redo")
async def redo(project_id: str):
    return await _call(get_board_service().redo, project_id)


# ── comments (REQ-5, REQ-20) ────────────────────────────────────────────────
@router.post("/{project_id}/comments")
async def add_comment(project_id: str, request: Request):
    b = await _json(request)

    def add():
        svc = get_board_service()
        t = svc.add_comment(project_id, str(b.get("object_id")), str(b.get("text") or ""), anchor=b.get("anchor"),
                            send_now=bool(b.get("send_now")), expected_head=b.get("expected_head"),
                            conversation_id=_strand_for(project_id) if b.get("send_now") else None)
        view = svc.comment(project_id, t["id"])
        return dict(view, turn_text=svc.comment_request(view))

    return await _call(add)


def _strand_lives(conversation_id: Optional[str]) -> bool:
    from backend import conversation_store

    return bool(conversation_id) and conversation_store.get_strand(conversation_id) is not None


def _strand_for(project_id: str) -> str:
    """The conversation a comment sent now is answered in (REQ-20 AC1)."""
    from backend import conversation_store

    return conversation_store.conversation_for_board(project_id, get_project_service().get(project_id)["name"])


@router.post("/{project_id}/comments/{thread_id}/reply")
async def reply(project_id: str, thread_id: str, request: Request):
    b = await _json(request)

    def add():
        svc = get_board_service()
        t = svc.reply(project_id, thread_id, str(b.get("text") or ""), by="user")
        if b.get("send_now") and not _strand_lives(t.get("conversation_id")):
            # delivered stays False: the turn marks it when it takes the comment
            svc.mark_delivered(project_id, [thread_id], False, _strand_for(project_id))
        view = svc.comment(project_id, thread_id)
        return dict(view, turn_text=svc.comment_request(view))

    return await _call(add)


@router.post("/{project_id}/comments/{thread_id}/resolve")
async def resolve(project_id: str, thread_id: str):
    return await _call(get_board_service().resolve, project_id, thread_id)


@router.get("/{project_id}/comments/pending")
async def pending(project_id: str):
    return await _call(lambda: {"threads": get_board_service().pending_comments(project_id)})


# ── snapshots and views ─────────────────────────────────────────────────────
@router.post("/{project_id}/snapshots")
async def snapshot_save(project_id: str, request: Request):
    b = await _json(request)
    return await _call(get_board_service().snapshot_save, project_id, str(b.get("name") or ""))


@router.post("/{project_id}/snapshots/{snapshot_id}/restore")
async def snapshot_restore(project_id: str, snapshot_id: str):
    return await _call(get_board_service().snapshot_restore, project_id, snapshot_id)


@router.put("/{project_id}/views")
async def set_views(project_id: str, request: Request):
    b = await _json(request)
    return await _call(lambda: {"rev": get_board_service().set_views(project_id, b.get("views"))})


@router.post("/{project_id}/jobs/{job_id}/cancel")
async def cancel_media_job(project_id: str, job_id: str):
    from backend.workspace.media.ffmpeg import cancel

    def _do() -> Dict[str, Any]:
        if not cancel(project_id, job_id):
            raise BoardError("No active media job with that ID on this board")
        return {"ok": True}

    return await _call(_do)


@router.post("/{project_id}/viewer_counts")
async def viewer_counts(project_id: str, request: Request):
    """Transient aggregate only. Never replay it as an offline board action."""
    b = await _json(request)

    def _do() -> Dict[str, Any]:
        values = {k: b.get(k) for k in ("loads", "load_ms", "failures")}
        if not all(type(v) is int and 0 <= v <= 100_000_000 for v in values.values()):
            raise BoardError("Invalid viewer measurements")
        get_board_service().measure(project_id, **values)
        return {"ok": True}

    return await _call(_do)


@router.post("/{project_id}/view_report")
async def view_report(project_id: str, request: Request):
    """REQ-22 AC3: the hub's user context (selection, inside plate, visible region)."""
    b = await _json(request)

    def _do() -> Dict[str, Any]:
        get_board_service().set_view_report(project_id, b)
        return {"ok": True}

    return await _call(_do)


# ── blobs (REQ-10 AC2) ──────────────────────────────────────────────────────
@router.post("/{project_id}/blobs")
async def put_blob(project_id: str, request: Request):
    data = await request.body()
    if not data:
        return JSONResponse({"error": "empty body"}, status_code=400)
    if len(data) > _MAX_BLOB_BYTES:
        return JSONResponse({"error": "file too large for one upload"}, status_code=413)
    mime = request.headers.get("content-type") or "application/octet-stream"
    return await _call(get_board_service().put_blob, project_id, data, mime)


@router.get("/{project_id}/blobs/{sha256}")
async def get_blob(project_id: str, sha256: str):
    try:
        path = await asyncio.to_thread(get_board_service().blob_path, project_id, sha256)
    except BoardError as exc:
        return _err(exc)
    if not path.exists():
        return JSONResponse({"error": "blob not found"}, status_code=404)
    # Blobs are stored by hash (no extension): name the type from the first bytes so
    # a <video>/<audio>/<img> plays it (FileResponse answers Range requests: seek works).
    head = await asyncio.to_thread(_read_head, path)
    return FileResponse(str(path), media_type=_sniff_mime(head),
                        headers={"X-Content-Type-Options": "nosniff", "Cache-Control": "private, max-age=31536000, immutable"})


def _read_head(path) -> bytes:
    with open(path, "rb") as fh:
        return fh.read(64)


def _sniff_mime(b: bytes) -> str:
    if b[4:8] == b"ftyp":
        return "video/mp4"
    if b.startswith(b"\x1aE\xdf\xa3"):
        return "video/webm"
    if b.startswith(b"\x89PNG"):
        return "image/png"
    if b.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if b.startswith(b"GIF8"):
        return "image/gif"
    if b.startswith(b"RIFF") and b[8:12] == b"WAVE":
        return "audio/wav"
    if b.startswith(b"RIFF") and b[8:12] == b"WEBP":
        return "image/webp"
    if b.startswith(b"ID3") or b[:2] == b"\xff\xfb":
        return "audio/mpeg"
    if b.startswith(b"%PDF"):
        return "application/pdf"
    if b.lstrip().startswith(b"<svg") or b.lstrip().startswith(b"<?xml"):
        return "image/svg+xml"
    return "application/octet-stream"


# ── ports, run commands, port map, previews (REQ-6 AC3-AC3c, T2.4/T2.4b) ───
def _project_root(project_id: str) -> str:
    project = get_project_service().get(project_id)
    if not project.get("online") or not project.get("path"):
        raise ProjectError(f"project {project_id} has no reachable folder")
    return str(project["path"])


@router.get("/{project_id}/ports")
async def ports(project_id: str):
    from backend.workspace.ports import get_port_service

    def _do() -> Dict[str, Any]:
        root = _project_root(project_id)
        svc = get_port_service()
        configured = get_project_service().get(project_id).get("run_commands")
        listeners = svc.listeners(root)
        pmap = svc.port_map(root)
        live = {l["port"] for l in listeners}
        for entry in pmap["ports"]:
            entry["listening"] = entry["port"] in live
            entry["answering"] = svc.probe(entry["port"])["answering"] if entry["listening"] else False
            if not entry["listening"]:
                entry["held_by"] = svc.holder_of(entry["port"])   # "in use by <process>"
        return {"listeners": listeners, "run_commands": svc.run_commands(root, configured),
                "map": pmap, "jobs": svc.jobs(project_id)}

    return await _call(_do)


@router.post("/{project_id}/run")
async def run_command(project_id: str, request: Request):
    from backend.workspace.ports import get_port_service

    b = await _json(request)

    def _do() -> Dict[str, Any]:
        root = _project_root(project_id)
        configured = get_project_service().get(project_id).get("run_commands")
        try:
            return get_port_service().start(project_id, root, str(b.get("name") or ""), configured)
        except ValueError as exc:
            raise BoardError(str(exc)) from exc

    return await _call(_do)


@router.post("/{project_id}/jobs/{job_id}/stop")
async def stop_job(project_id: str, job_id: str):
    from backend.workspace.ports import get_port_service

    def _do() -> Dict[str, Any]:
        try:
            return get_port_service().stop(job_id)
        except ValueError as exc:
            raise BoardError(str(exc)) from exc

    return await _call(_do)


@router.get("/{project_id}/jobs/{job_id}/logs")
async def job_logs(project_id: str, job_id: str, tail: int = 200):
    from backend.workspace.ports import get_port_service

    def _do() -> Dict[str, Any]:
        try:
            return {"lines": get_port_service().logs(job_id, tail)}
        except ValueError as exc:
            raise BoardError(str(exc)) from exc

    return await _call(_do)


@router.get("/{project_id}/preview/{port}")
async def preview(project_id: str, port: int):
    """C9: a loopback URL ONLY for a port of this connected project.

    The hub frames the URL directly (its own origin - no app cookie or key goes
    with it). The general proxy (/api/browser/proxy) keeps refusing loopback.
    """
    from backend.workspace.ports import get_port_service

    def _do() -> Any:
        root = _project_root(project_id)
        if not get_port_service().preview_allowed(project_id, root, port):
            logger.warning("[board] preview refused project=%s port=%s (not a project port)",
                           project_id, port)
            return JSONResponse({"error": f"port {port} is not a port of project {project_id}"},
                                status_code=403)
        return {"url": f"http://127.0.0.1:{int(port)}/", "port": int(port)}

    return await _call(_do)


@router.get("/{project_id}/file")
async def project_file(project_id: str, path: str):
    """A project HTML (or other) file for a page plate; never outside the project.

    Served with ``Content-Security-Policy: sandbox allow-scripts`` so the page runs
    in an opaque origin: no app cookies, storage or same-origin API access.
    """
    import os

    def _do() -> Any:
        root = os.path.normpath(_project_root(project_id))
        target = os.path.realpath(os.path.join(root, path))
        real_root = os.path.realpath(root)
        if not (target == real_root or target.startswith(real_root.rstrip(os.sep) + os.sep)):
            return JSONResponse({"error": "path is outside the project"}, status_code=403)
        if not os.path.isfile(target):
            return JSONResponse({"error": "file not found"}, status_code=404)
        return FileResponse(target, headers={
            "Content-Security-Policy": "sandbox allow-scripts; default-src 'self' 'unsafe-inline' data: blob:",
            "X-Content-Type-Options": "nosniff",
        })

    return await _call(_do)


# ── WebSocket events (CT-1) ─────────────────────────────────────────────────
def install_board_events(loop: asyncio.AbstractEventLoop) -> None:
    """Send every board event to every connected client as {type, payload}.

    The board belongs to a project, not to a conversation, so the event goes to
    all clients; each hub applies only the projects it has loaded. Called once at
    startup with the main loop; the emitter is thread-safe (board operations run
    in worker threads).
    """
    from backend.ws_manager import get_websocket_manager

    manager = get_websocket_manager()

    def _emit(event: str, payload: Dict[str, Any]) -> None:
        try:
            asyncio.run_coroutine_threadsafe(
                manager.broadcast({"type": event, "payload": payload}), loop)
        except Exception as exc:  # noqa: BLE001 - logged; the operation already succeeded
            logger.warning("[board] event not sent event=%s project=%s: %s",
                           event, payload.get("project_id"), exc)

    get_board_service().set_emitter(_emit)
    logger.info("[board] events installed")
