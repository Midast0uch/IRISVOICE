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
from fastapi.responses import FileResponse, JSONResponse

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
    return await _call(
        get_board_service().upsert, project_id,
        kind=str(b.get("kind") or ""), title=str(b.get("title") or "Untitled"),
        object_id=b.get("object_id"), body=b.get("body"), meta=b.get("meta"),
        by=str(b.get("by") or "user") if b.get("by") in ("user", "drag") else "user",
        source=b.get("source") if isinstance(b.get("source"), dict) else None,
        layout=b.get("layout") if isinstance(b.get("layout"), dict) else None,
        base_version=b.get("base_version"), status=b.get("status"), group=b.get("group"),
    )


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
    return await _call(get_board_service().add_comment, project_id, str(b.get("object_id")),
                       str(b.get("text") or ""), anchor=b.get("anchor"),
                       send_now=bool(b.get("send_now")))


@router.post("/{project_id}/comments/{thread_id}/reply")
async def reply(project_id: str, thread_id: str, request: Request):
    b = await _json(request)
    return await _call(get_board_service().reply, project_id, thread_id, str(b.get("text") or ""),
                       by="user")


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
    return FileResponse(str(path))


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
