"""One-time move of the old per-conversation hub files into project boards (REQ-10 AC5, T2.2).

Old: ``<repo>/data/workspaces/<conversation_id>.json`` (the frontend store's whole
state, saved by POST /api/workspace/save). Measured 2026-12-07 on the owner's
machine: ONE file, with no tabs, views or tasks - the hub was mounted without a
conversation id, so its state lived in the browser's localStorage only.

What moves: file tabs -> ``file`` objects, dropped views -> ``document`` / ``diff``
objects, on the ``personal`` board (an old file has no project). The old files
are KEPT; a marker file records what was done so a second run changes nothing.
"""
from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any, Dict, List

from backend.workspace.board_service import BoardService
from backend.workspace.projects import PERSONAL

logger = logging.getLogger(__name__)
OLD_DIR = Path(__file__).resolve().parents[2] / "data" / "workspaces"
MARKER = ".migrated-to-boards.json"


def plan(old_dir: Path = OLD_DIR) -> List[Dict[str, Any]]:
    """The objects a migration would create (no writes)."""
    out: List[Dict[str, Any]] = []
    if not old_dir.is_dir():
        return out
    for f in sorted(old_dir.glob("*.json")):
        try:
            state = json.loads(f.read_text(encoding="utf-8"))
        except Exception as exc:  # noqa: BLE001 - a bad old file is reported, never fatal
            logger.warning("[board-migrate] unreadable %s: %s", f.name, exc)
            continue
        conv = f.stem
        for tab in state.get("tabs") or []:
            if isinstance(tab, dict) and tab.get("path") and not tab.get("isVirtual"):
                out.append({"object_id": f"mig:{conv}:tab:{tab.get('id')}", "kind": "file",
                            "title": tab.get("label") or tab["path"],
                            "body": tab["path"], "meta": {"path": tab["path"], "from": f.name}})
        for view in state.get("views") or []:
            if not isinstance(view, dict):
                continue
            kind = "diff" if view.get("kind") == "diff" else "document"
            body = (json.dumps(view.get("diffs") or []) if kind == "diff"
                    else str(view.get("content") or ""))
            out.append({"object_id": f"mig:{conv}:view:{view.get('id')}", "kind": kind,
                        "title": view.get("title") or "Untitled", "body": body,
                        "meta": {"format": view.get("format"), "from": f.name}})
    return out


def run(service: BoardService, old_dir: Path = OLD_DIR, dry_run: bool = True) -> Dict[str, Any]:
    marker = old_dir / MARKER
    if marker.exists():
        return {"status": "already migrated", "marker": str(marker)}
    items = plan(old_dir)
    if dry_run:
        return {"status": "dry run", "objects": len(items), "items": items}
    for it in items:
        service.upsert(PERSONAL, kind=it["kind"], title=it["title"], object_id=it["object_id"],
                       body=it["body"], meta=it["meta"], by="user", source={"migrated": True})
    if old_dir.is_dir():
        marker.write_text(json.dumps({"objects": len(items)}), encoding="utf-8")
    logger.info("[board-migrate] moved %d object(s) to the personal board", len(items))
    return {"status": "migrated", "objects": len(items)}


if __name__ == "__main__":  # python -m backend.workspace.migrate [--apply]
    import sys

    from backend.workspace.board_service import get_board_service

    result = run(get_board_service(), dry_run="--apply" not in sys.argv)
    if "--apply" in sys.argv:
        get_board_service().flush(PERSONAL)
    print(json.dumps({k: v for k, v in result.items() if k != "items"}, indent=2))
