"""Project service: which project a turn works in (REQ-6, design.md "project_service").

Plain picture: the project list is the address book (kept where it always was,
``data/iris_config.json`` "projects", the file GET /api/projects and the launcher
read; written with the same read-modify-write shape as main.py's helpers, plus an
atomic replace). Each TURN says which project it
belongs to; nothing global moves when a second window works on another project.

Resolution order for a turn (REQ-6 AC2, edge case "two windows"):
  1. the turn's own ``project_id`` (the hub / composer sends it),
  2. the project this strand is bound to, or its thread is (saved with the conversation),
  3. the board the user has open (``viewed``) - it binds a strand that has no project yet,
  4. the configured default (``active_project``) - never saved as a binding,
  5. ``personal`` - the board for work outside any project folder (REQ-3 edge case).
"""
from __future__ import annotations

import logging
import os
import re
import threading
from collections import OrderedDict
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

logger = logging.getLogger(__name__)

PERSONAL = "personal"
IRIS_MAIN = "iris-main"
_LRU_MAX = 512
_ID_RE = re.compile(r"[^a-z0-9_.-]+")
_REPO_ROOT = Path(__file__).resolve().parents[2]


class ProjectError(ValueError):
    """A project request that is refused (missing folder, unknown id, bad input)."""


def _slug(name: str) -> str:
    s = _ID_RE.sub("-", (name or "").strip().lower()).strip("-.")
    return (s or "project")[:48]


def _announce(project_id: str, reason: str, **extra: Any) -> None:
    """board:project_changed to every window (an event sink never fails the operation)."""
    try:
        from backend.workspace.board_service import get_board_service

        get_board_service().project_changed(project_id, reason, **extra)
    except Exception as exc:  # noqa: BLE001 - logged; the project change already happened
        logger.warning("[projects] project_changed not sent project=%s reason=%s: %s",
                       project_id, reason, exc)


class ProjectService:
    def __init__(self, load_cfg: Callable[[], dict], save_cfg: Callable[[dict], None],
                 saved: Callable[[str], Optional[str]] = lambda cid: None,
                 bind: Callable[[str, str], None] = lambda cid, pid: None) -> None:
        self._load_cfg = load_cfg
        self._save_cfg = save_cfg
        self._lock = threading.Lock()
        self._by_conversation: "OrderedDict[str, str]" = OrderedDict()   # each one's last turn
        self._defaulted: set = set()     # of those, the ones nobody chose a project for
        self._saved, self._bind = saved, bind

    # ── list ────────────────────────────────────────────────────────────────
    def _raw(self) -> List[Dict[str, Any]]:
        cfg = self._load_cfg() or {}
        projects = [p for p in (cfg.get("projects") or []) if isinstance(p, dict) and p.get("id")]
        if not any(p["id"] == IRIS_MAIN for p in projects):
            mode = cfg.get("mode", "personal")
            projects.insert(0, {"id": IRIS_MAIN, "name": "IRIS", "path": str(_REPO_ROOT),
                                "mode": "developer" if mode == "developer" else "personal",
                                "driveType": "local"})
        return projects

    @staticmethod
    def _offline_reason(path: Optional[str]) -> Optional[str]:
        if not path:
            return "no folder"
        if not os.path.isdir(path):
            return "folder not found"
        if not os.access(path, os.R_OK):
            return "folder not readable"
        return None

    def list(self) -> List[Dict[str, Any]]:
        out = []
        for p in self._raw():
            item = dict(p)
            item["offline_reason"] = self._offline_reason(p.get("path"))
            item["online"] = item["offline_reason"] is None
            out.append(item)
        out.append({"id": PERSONAL, "name": "Personal", "path": None, "online": True,
                    "offline_reason": None, "virtual": True})
        return out

    def get(self, project_id: str) -> Dict[str, Any]:
        if project_id == PERSONAL:
            return {"id": PERSONAL, "name": "Personal", "path": None, "online": True,
                    "offline_reason": None, "virtual": True}
        for p in self.list():
            if p["id"] == project_id:
                return p
        raise ProjectError(f"unknown project: {project_id}")

    def default_id(self) -> str:
        cfg = self._load_cfg() or {}
        pid = cfg.get("active_project")
        return pid if isinstance(pid, str) and pid else PERSONAL

    # ── connect (REQ-6 AC1, AC4) ────────────────────────────────────────────
    def connect_folder(self, path: str, name: Optional[str] = None) -> Dict[str, Any]:
        """Register an existing folder. Refuses a missing or unreadable folder."""
        if not isinstance(path, str) or not path.strip():
            raise ProjectError("a folder path is required")
        root = os.path.normpath(os.path.abspath(os.path.expanduser(path.strip())))
        reason = self._offline_reason(root)
        if reason:
            raise ProjectError(f"{root}: {reason}")
        with self._lock:
            cfg = self._load_cfg() or {}
            projects = [p for p in (cfg.get("projects") or []) if isinstance(p, dict)]
            for p in projects:
                if p.get("path") and os.path.normcase(os.path.normpath(p["path"])) == os.path.normcase(root):
                    return dict(p, online=True, offline_reason=None)
            base = _slug(name or os.path.basename(root))
            # "projects" is a route segment of /api/board; never a project id.
            taken = {p.get("id") for p in projects} | {IRIS_MAIN, PERSONAL, "projects"}
            pid, n = base, 2
            while pid in taken:
                pid, n = f"{base}-{n}", n + 1
            entry = {"id": pid, "name": (name or os.path.basename(root) or pid).strip(),
                     "path": root, "mode": "personal", "driveType": "local", "kind": "folder"}
            projects.append(entry)
            cfg["projects"] = projects
            self._save_cfg(cfg)
        logger.info("[projects] connected project=%s path=%s", pid, root)
        _announce(pid, "connected")
        return dict(entry, online=True, offline_reason=None)

    # ── turn binding (REQ-6 AC2) ────────────────────────────────────────────
    def resolve_for_turn(self, conversation_id: Optional[str],
                         requested: Optional[str] = None, viewed: Optional[str] = None) -> Dict[str, Any]:
        """The project this turn works in. An offline project is refused (AC4)."""
        pid = requested if isinstance(requested, str) and requested else None
        if pid is None and conversation_id:
            with self._lock:
                if conversation_id not in self._defaulted:
                    pid = self._by_conversation.get(conversation_id)
            if pid is None:
                try:
                    pid = self._saved(conversation_id)
                except Exception as exc:  # noqa: BLE001 - the turn runs; the binding is looked up again next time
                    logger.warning("[projects] binding not read conversation=%s: %s", conversation_id, exc)
        if pid is None and isinstance(viewed, str) and viewed:
            pid = viewed
        chosen = pid is not None
        if pid is None:
            pid = self.default_id()
        try:
            project = self.get(pid)
        except ProjectError:
            chosen = False
            logger.warning("[projects] unknown project=%s for conversation=%s; using personal",
                           pid, conversation_id)
            project = self.get(PERSONAL)
        if not project.get("online", False):
            raise ProjectError(f"project {project['name']} is offline: {project['offline_reason']}")
        moved = False
        if conversation_id:
            with self._lock:
                moved = self._by_conversation.get(conversation_id) != project["id"]
                self._by_conversation[conversation_id] = project["id"]
                self._by_conversation.move_to_end(conversation_id)
                fresh = chosen and (moved or conversation_id in self._defaulted)
                (self._defaulted.discard if chosen else self._defaulted.add)(conversation_id)
                while len(self._by_conversation) > _LRU_MAX:
                    self._defaulted.discard(self._by_conversation.popitem(last=False)[0])
            if fresh:
                try:
                    self._bind(conversation_id, project["id"])
                except Exception as exc:  # noqa: BLE001 - the turn runs in the right project; only the memory of it is lost
                    logger.warning("[projects] binding not saved conversation=%s: %s", conversation_id, exc)
        if moved:
            _announce(project["id"], "turn", conversation_id=conversation_id)
        return project

    def project_of_conversation(self, conversation_id: Optional[str]) -> Optional[str]:
        """The project this conversation's last turn worked in (memory only), or None."""
        if not conversation_id:
            return None
        with self._lock:
            return self._by_conversation.get(conversation_id)

    def set_default(self, project_id: str) -> Dict[str, Any]:
        project = self.get(project_id)
        if not project.get("online"):
            raise ProjectError(f"project {project['name']} is offline: {project['offline_reason']}")
        with self._lock:
            cfg = self._load_cfg() or {}
            cfg["active_project"] = project_id
            self._save_cfg(cfg)
        _announce(project_id, "default")
        return project


_service: Optional[ProjectService] = None
_service_lock = threading.Lock()


def get_project_service() -> ProjectService:
    """The process-wide project service, on the same config helpers as main.py."""
    global _service
    with _service_lock:
        if _service is None:
            from backend.iris_config import _IRIS_CONFIG_PATH
            import json

            def _load() -> dict:
                try:
                    if _IRIS_CONFIG_PATH.exists():
                        return json.loads(_IRIS_CONFIG_PATH.read_text(encoding="utf-8"))
                except Exception as exc:  # noqa: BLE001 - an unreadable config = defaults, logged
                    logger.warning("[projects] config read failed: %s", exc)
                return {}

            def _save(data: dict) -> None:
                tmp = _IRIS_CONFIG_PATH.with_suffix(f".json.{os.getpid()}.projects.tmp")
                _IRIS_CONFIG_PATH.parent.mkdir(parents=True, exist_ok=True)
                tmp.write_text(json.dumps(data, indent=2), encoding="utf-8")
                os.replace(tmp, _IRIS_CONFIG_PATH)

            from backend import conversation_store

            _service = ProjectService(_load, _save, conversation_store.board_project_of,
                                      conversation_store.bind_board_project)
        return _service
