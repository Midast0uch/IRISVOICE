"""Board service: the ONE owner of workspace-hub board state (REQ-10, design.md).

Plain picture: the board is a ledger kept by one clerk. Everybody (the user's
canvas, the agent's tools, the artifact feed) hands the clerk an operation; the
clerk applies it in memory at once, answers with the new version number, and
files the page later on the board's own lane. Nobody else writes the file.

Rules this module keeps (docs/specs/workspace-hub/design.md):
  * One writer per board: ``durability_queue.lane("board:<project>")``. A save is
    COALESCED - at most one save job waits per board and it writes the newest
    state - so the bounded lane can never drop a board write (C1, C2).
  * Versions, never overwrites (Key Decision 6): an edit appends a version; an
    edit made against an old version is kept as a branch, not lost.
  * One operation history with inverse records (REQ-21 AC6): undo/redo work the
    same after a reload and for agent changes; one agent turn = one undo entry
    (REQ-17 AC6) through the ``group`` field.
  * Soft remove (REQ-2 AC4): a removed object keeps its versions and comments.
  * Save truth (REQ-21 AC2): ``save_state`` says "saved" only for a revision the
    lane wrote and fsynced.
  * The answer path never waits on this module's disk work (C1): every public
    operation is in-memory; only ``put_blob`` touches the disk and must be
    called off the event loop.
"""
from __future__ import annotations

import copy
from collections import Counter, OrderedDict
from contextvars import ContextVar
import hashlib
import json
import logging
import os
import re
import threading
import time
import uuid
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from backend.utils import durability_queue
from backend.workspace.modules import by_kind

logger = logging.getLogger(__name__)
board_scope = ContextVar("board_scope", default=("personal", None))
board_part = ContextVar("board_part", default=None)
board_observations = ContextVar("board_observations", default=None)


def _stamp(obj):
    return obj["head_version"], obj.get("updated_at"), obj.get("removed_at")


def observe_plate(obj, *, source=False):
    """Remember only displayed plates and live sources used by this dispatch."""
    scope = board_observations.get()
    if scope is None:
        return
    seen, inputs, live = scope
    if not live():
        raise BoardError("Node stopped before board operation")
    key = board_scope.get()[0], obj["id"]
    if source:
        inputs.setdefault(key, seen.get(key, _stamp(obj)))
    else:
        seen[key] = _stamp(obj)

SCHEMA = 1
INLINE_BODY_MAX = 200_000          # chars; larger bodies go to a blob (lib/lens/dragPayload.ts cap)
HISTORY_MAX = 200                  # undo entries kept per board
SNAPSHOTS_MAX = 50                 # named snapshots kept per board (oldest dropped, logged)
BLOB_BUDGET_BYTES = 4 * 1024 ** 3  # per board (REQ-10 AC2); refused above, never silently
HOLD_TTL_S = 5.0                   # a user's hold expires if the release is lost
_RETRY_MAX_S = 30.0

KINDS = frozenset({
    "document", "code", "data", "diagram", "page", "image", "diff", "file", "video", "audio",
    "animation", "model3d", "cad", "pdf", "note", "task", "frame", "terminal",
})
TASK_STATUSES = frozenset({"backlog", "in_progress", "review", "learned", "superseded", "missing"})
LAYOUT_FIELDS = frozenset({"x", "y", "w", "h", "folded", "parked", "window", "parent_frame"})
LINK_KINDS = frozenset({"produced", "depends", "comment", "user"})
ANCHOR_TYPES = frozenset({"object", "region", "line", "timecode", "part", "frame"})
_PROJECT_RE = re.compile(r"^[A-Za-z0-9_.-]{1,64}$")


class BoardError(ValueError):
    """An operation the board refuses (bad input, unknown id, held plate, read-only)."""


def resolve_board_store_dir() -> Path:
    """Boards live beside the app memory store, in the same resolver family (C2).

    Never inside a project's source tree (REQ-10 AC1): the memory store already
    resolves to the app data folder (D:/IRIS/store on the owner's machine,
    %LOCALAPPDATA%/IRIS/data in an installed build).
    """
    from backend.memory.config import resolve_memory_store_path

    return resolve_memory_store_path().parent / "boards"


def _now() -> float:
    return time.time()


def _new_id(prefix: str) -> str:
    return f"{prefix}:{uuid.uuid4().hex[:12]}"


def _empty_board(project_id: str) -> Dict[str, Any]:
    return {
        "schema": SCHEMA,
        "project_id": project_id,
        "rev": 0,
        "objects": {},
        "versions": {},
        "comments": {},
        "snapshots": [],
        "views": [],
        "history": {"undo": [], "redo": []},
        "blob_bytes": 0,
    }


class _BoardState:
    """One loaded board plus its lock and save bookkeeping (process-local)."""

    __slots__ = ("data", "lock", "save_pending", "saved_rev", "save_error", "read_only",
                 "load_error", "holds", "retry_s", "view_report")

    def __init__(self, data: Dict[str, Any]) -> None:
        self.data = data
        self.lock = threading.RLock()
        self.save_pending = False
        self.saved_rev = data.get("rev", 0)
        self.save_error: Optional[str] = None
        self.read_only = False
        self.load_error: Optional[str] = None
        self.holds: Dict[str, tuple] = {}   # object_id -> (holder, expires_at); never persisted
        self.retry_s = 1.0
        self.view_report: Optional[Dict[str, Any]] = None


class BoardService:
    """Per-project boards: objects, versions, comments, snapshots, history."""

    def __init__(
        self,
        base_dir: Optional[Path] = None,
        emit: Optional[Callable[[str, Dict[str, Any]], None]] = None,
        blob_budget_bytes: int = BLOB_BUDGET_BYTES,
    ) -> None:
        self._base_dir = Path(base_dir) if base_dir is not None else None
        self._emit_fn = emit
        self._blob_budget = blob_budget_bytes
        self._boards: Dict[str, _BoardState] = {}
        self._boards_lock = threading.Lock()
        self._rehearsal = False
        # Process-local measurements, never part of board history or memory.
        self._counts = OrderedDict()
        self._count_lock = threading.Lock()

    def measure(self, project_id: str, strand=None, **values) -> None:
        if self._rehearsal:
            return
        key = (project_id or "personal", str(strand or "board")[:100], int(time.time() // 60))
        with self._count_lock:
            if key not in self._counts:
                if len(self._counts) >= 512:
                    self._counts.popitem(last=False)
                self._counts[key] = Counter()
            self._counts[key].update(values)

    def monitor_lines(self, project_id: str) -> list[str]:
        """Aggregate the last hour on demand. No reads of board files or plate contents."""
        minute = int(time.time() // 60)
        totals = {}
        with self._count_lock:
            for (project, strand, at), counts in reversed(self._counts.items()):
                if project == project_id and minute - at < 60:
                    totals.setdefault((project, strand), Counter()).update(counts)
        lines = []
        for (project, strand), c in list(totals.items())[:20]:
            fields = [f"{name.replace('_', ' ')} {value}" for name, value in c.items()
                      if not name.endswith('_ms') and name != 'bytes']
            if c['saves']:
                fields.append(f"mean save {c['save_ms']/c['saves']:.1f} ms, {c['bytes']/c['saves']/1024:.1f} KiB")
            if c['ffmpeg_runs']:
                fields.append(f"mean FFmpeg {c['ffmpeg_ms']/c['ffmpeg_runs']:.1f} ms")
            if c['loads']:
                fields.append(f"mean viewer load {c['load_ms']/c['loads']:.1f} ms")
            lines.append(f"Board (last hour) {project} / {strand} - " + ", ".join(fields))
        return lines

    @classmethod
    def rehearsal(cls, snapshot: Dict[str, Any]) -> "BoardService":
        """A private copy of the stage's loaded heads. No emitter, history or disk writes."""
        service = cls()
        service._rehearsal = True
        pid = snapshot["project_id"]
        data = _empty_board(pid)
        data["objects"] = {o["id"]: o for o in snapshot["objects"]}
        data["versions"] = {oid: [v] if v else [] for oid, v in snapshot["heads"].items()}
        data["comments"] = {c["id"]: c for c in snapshot["comments"]}
        data["rev"] = snapshot["rev"]
        service._boards[pid] = _BoardState(data)
        return service

    # ── wiring ──────────────────────────────────────────────────────────────
    def set_emitter(self, emit: Optional[Callable[[str, Dict[str, Any]], None]]) -> None:
        """Set the ``board:*`` event sink (the WebSocket bridge, T2.5)."""
        self._emit_fn = emit

    def project_changed(self, project_id: str, reason: str, **extra: Any) -> None:
        """Tell every window that the project set or a project binding changed
        (``board:project_changed``, design.md CONTRACT LOCK): a folder was connected,
        the default changed, or a conversation's turn moved to another project. Each
        hub refreshes its project list from it; a window never misses a project."""
        self._emit("board:project_changed", {"project_id": project_id, "reason": reason, **extra})

    def base_dir(self) -> Path:
        if self._base_dir is None:
            self._base_dir = resolve_board_store_dir()
        return self._base_dir

    def _board_dir(self, project_id: str) -> Path:
        return self.base_dir() / project_id

    def _emit(self, event: str, payload: Dict[str, Any]) -> None:
        if self._emit_fn is None:
            return
        try:
            self._emit_fn(event, payload)
        except Exception as exc:  # noqa: BLE001 - an event sink never fails an operation
            logger.warning("[board] emit failed event=%s project=%s: %s",
                           event, payload.get("project_id"), exc)

    # ── load ────────────────────────────────────────────────────────────────
    def _state(self, project_id: str) -> _BoardState:
        if not isinstance(project_id, str) or not _PROJECT_RE.match(project_id):
            raise BoardError(f"invalid project id: {project_id!r}")
        with self._boards_lock:
            st = self._boards.get(project_id)
            if st is None:
                st = self._load(project_id)
                self._boards[project_id] = st
            return st

    def _load(self, project_id: str) -> _BoardState:
        path = self._board_dir(project_id) / "board.json"
        if not path.exists():
            return _BoardState(_empty_board(project_id))
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            if not isinstance(data, dict) or not isinstance(data.get("objects"), dict):
                raise ValueError("not a board object")
        except Exception as exc:  # noqa: BLE001 - corrupted file: keep it, start empty, loud
            keep = path.with_name(f"board.json.corrupt-{int(_now())}")
            try:
                path.replace(keep)
            except OSError as move_exc:
                logger.error("[board] could not move corrupt board project=%s: %s",
                             project_id, move_exc)
            logger.error("[board] load failed project=%s (%s); kept as %s, starting empty",
                         project_id, exc, keep.name)
            st = _BoardState(_empty_board(project_id))
            st.load_error = f"saved board did not load ({exc}); kept as {keep.name}"
            return st
        base = _empty_board(project_id)
        for key, value in base.items():
            data.setdefault(key, value)
        st = _BoardState(data)
        if int(data.get("schema", 0)) > SCHEMA:
            st.read_only = True
            st.load_error = f"board schema {data.get('schema')} is newer than {SCHEMA}; read-only"
            logger.error("[board] project=%s %s", project_id, st.load_error)
        return st

    # ── save (coalesced, one lane per board) ────────────────────────────────
    def _schedule_save(self, project_id: str, st: _BoardState) -> None:
        if self._rehearsal or st.save_pending:
            return
        st.save_pending = True
        ok = durability_queue.lane(f"board:{project_id}").submit(
            f"board-save:{project_id}", self._flush, project_id)
        if not ok:  # the coalesced job could not queue: retry, never lose the dirty mark
            st.save_pending = False
            self._retry_later(project_id, st, "lane refused the save job")

    def _flush(self, project_id: str) -> None:
        st = self._state(project_id)
        t0 = time.perf_counter()
        with st.lock:
            st.save_pending = False
            rev = st.data["rev"]
            text = json.dumps(st.data, ensure_ascii=False, separators=(",", ":"))
        try:
            d = self._board_dir(project_id)
            d.mkdir(parents=True, exist_ok=True)
            tmp = d / "board.json.tmp"
            with open(tmp, "wb") as fh:
                size = fh.write(text.encode("utf-8"))
                fh.flush()
                os.fsync(fh.fileno())   # a reboot right after a write can leave nulls
            os.replace(tmp, d / "board.json")
        except Exception as exc:  # noqa: BLE001 - surfaced as "not saved", retried
            with st.lock:
                st.save_error = str(exc)
            logger.error("[board] save failed project=%s rev=%s: %s", project_id, rev, exc)
            self._retry_later(project_id, st, str(exc))
            return
        with st.lock:
            st.saved_rev = max(st.saved_rev, rev)
            st.save_error = None
            st.retry_s = 1.0
            dirty = st.data["rev"] > st.saved_rev
        elapsed = (time.perf_counter() - t0) * 1000
        self.measure(project_id, saves=1, save_ms=elapsed, bytes=size)
        logger.info("[board] saved project=%s rev=%s bytes=%d ms=%.1f",
                    project_id, rev, size, elapsed)
        self._emit("board:saved", {"project_id": project_id, "rev": rev})
        if dirty:
            with st.lock:
                self._schedule_save(project_id, st)

    def _retry_later(self, project_id: str, st: _BoardState, reason: str) -> None:
        delay = st.retry_s
        st.retry_s = min(_RETRY_MAX_S, st.retry_s * 2)
        logger.warning("[board] save retry in %.0fs project=%s (%s)", delay, project_id, reason)

        def _again() -> None:
            with st.lock:
                self._schedule_save(project_id, st)

        t = threading.Timer(delay, _again)
        t.daemon = True
        t.start()

    def save_state(self, project_id: str) -> Dict[str, Any]:
        """REQ-21 AC2: saved / saving / not_saved, never a false "saved"."""
        st = self._state(project_id)
        with st.lock:
            rev = st.data["rev"]
            if st.save_error:
                state = "not_saved"
            elif rev > st.saved_rev:
                state = "saving"
            else:
                state = "saved"
            return {"project_id": project_id, "rev": rev, "saved_rev": st.saved_rev,
                    "state": state, "error": st.save_error, "load_error": st.load_error,
                    "read_only": st.read_only,
                    "can_undo": bool(st.data["history"]["undo"]),
                    "can_redo": bool(st.data["history"]["redo"])}

    def flush(self, project_id: str, timeout: float = 5.0) -> bool:
        """Wait for this board's lane. TESTS AND SHUTDOWN ONLY."""
        return durability_queue.lane(f"board:{project_id}").flush(timeout)

    # ── helpers ─────────────────────────────────────────────────────────────
    def guard_targets(self, project_id, params):
        scope = board_observations.get()
        if scope is None:
            return
        seen, inputs, live = scope
        if not live():
            raise BoardError("Node stopped before board operation")
        st = self._state(project_id)
        with st.lock:
            for address in (params.get("object_id"), params.get("to"), *(params.get("object_ids") or [])):
                if not isinstance(address, str):
                    continue
                oid = address.strip()
                if oid not in st.data["objects"]:
                    oid = oid.removeprefix("obj:")
                obj = st.data["objects"].get(oid)
                if obj:
                    observe_plate(obj, source=True)
            self._writable(st)

    def _writable(self, st: _BoardState) -> None:
        if st.read_only:
            raise BoardError(st.load_error or "board is read-only")
        scope = board_observations.get()
        if scope is not None and not self._rehearsal:
            seen, inputs, live = scope
            if not live():
                raise BoardError("Node stopped before board write")
            for (project, oid), expected in inputs.items():
                if project != st.data["project_id"]:
                    continue
                obj = st.data["objects"].get(oid)
                if not expected:
                    raise BoardError(f"Conflicting inputs for {oid}. Reopen the current plate before editing.")
                if not obj or obj.get("removed_at") or _stamp(obj) != expected:
                    raise BoardError(f"{oid} changed or was removed since v{expected[0]}. "
                                     "Reopen the current plate or inspect board_read before retrying.")

    def _obj(self, st: _BoardState, object_id: str) -> Dict[str, Any]:
        obj = st.data["objects"].get(object_id)
        if obj is None:
            raise BoardError(f"unknown object: {object_id}")
        return obj

    def _commit(self, project_id: str, st: _BoardState, entry: Optional[Dict[str, Any]]) -> int:
        """Bump the revision, record history, schedule the save. Caller holds the lock."""
        st.data["rev"] += 1
        if entry is not None:
            scope = board_observations.get()
            if scope is not None and not self._rehearsal:
                seen, inputs, _ = scope
                for oid, obj in entry["after"].items():
                    if obj:
                        key = project_id, oid
                        seen[key] = _stamp(obj)
                        if key in inputs:
                            inputs[key] = seen[key]
            hist = st.data["history"]
            hist["undo"].append(entry)
            if len(hist["undo"]) > HISTORY_MAX:
                del hist["undo"][: len(hist["undo"]) - HISTORY_MAX]
            hist["redo"].clear()
        self._schedule_save(project_id, st)
        return st.data["rev"]

    @staticmethod
    def _entry(op: str, by: str, group: Optional[str], before: Dict[str, Any],
               after: Dict[str, Any]) -> Dict[str, Any]:
        return {"op": op, "by": by, "group": group, "at": _now(),
                "before": before, "after": after}

    def _store_body(self, project_id: str, st: _BoardState, body: str) -> Dict[str, Any]:
        if self._rehearsal or len(body) <= INLINE_BODY_MAX:
            return {"body": body}
        return {"blob": self._put_blob_locked(project_id, st, body.encode("utf-8"),
                                              "text/plain; charset=utf-8")}

    # ── blobs (REQ-10 AC2) ──────────────────────────────────────────────────
    def put_blob(self, project_id: str, data: bytes, mime: str) -> Dict[str, Any]:
        """Store bytes by content hash. Blocking disk I/O: call off the event loop."""
        st = self._state(project_id)
        with st.lock:
            self._writable(st)
            return self._put_blob_locked(project_id, st, data, mime)

    def _put_blob_locked(self, project_id: str, st: _BoardState, data: bytes,
                         mime: str) -> Dict[str, Any]:
        sha = hashlib.sha256(data).hexdigest()
        d = self._board_dir(project_id) / "blobs"
        path = d / sha
        if not path.exists():
            if st.data["blob_bytes"] + len(data) > self._blob_budget:
                raise BoardError(
                    f"board blob budget full ({st.data['blob_bytes']} of {self._blob_budget} bytes)")
            d.mkdir(parents=True, exist_ok=True)
            tmp = d / f"{sha}.tmp"
            with open(tmp, "wb") as fh:
                fh.write(data)
                fh.flush()
                os.fsync(fh.fileno())
            os.replace(tmp, path)
            st.data["blob_bytes"] += len(data)
        return {"sha256": sha, "bytes": len(data), "mime": mime, "path": f"blobs/{sha}"}

    def blob_path(self, project_id: str, sha256: str) -> Path:
        if not re.fullmatch(r"[0-9a-f]{64}", sha256 or ""):
            raise BoardError("invalid blob id")
        self._state(project_id)
        return self._board_dir(project_id) / "blobs" / sha256

    # ── read ────────────────────────────────────────────────────────────────
    def current_turn_writes(self, project_id, turn_id):
        """Content revisions still at the exact head written by this turn."""
        if not turn_id:
            return {}
        st = self._state(project_id)
        with st.lock:
            writes = {}
            for entry in st.data["history"]["undo"]:
                if (entry.get("group") != turn_id or entry.get("by") != "agent"
                        or entry.get("op") != "upsert"):
                    continue
                for oid, after in entry["after"].items():
                    current = st.data["objects"].get(oid)
                    before = entry["before"].get(oid) or {}
                    if (current and after and not current.get("removed_at")
                            and before.get("head_version") != after.get("head_version")
                            and _stamp(current) == _stamp(after)):
                        writes[(project_id, oid)] = _stamp(current)
            return writes

    def observation_stamps(self, project_id, ids):
        """Compare already observed objects without copying bodies or recording a read."""
        st = self._state(project_id)
        with st.lock:
            objects = st.data["objects"]
            return {oid: _stamp(objects[oid]) for oid in ids
                    if oid in objects and not objects[oid].get("removed_at")}

    def plate_headers(self, project_id: str, addresses) -> Dict[str, Any]:
        """Advisory metadata for named objects only. Never mark a version read."""
        with self._boards_lock:
            st = self._boards.get(project_id)
        if st is None:  # A cold project needs an actual board read.
            return {}
        result = {}
        with st.lock:
            for oid in addresses:
                key = oid if oid in st.data["objects"] else oid.removeprefix("obj:")
                obj = st.data["objects"].get(key)
                if not obj or obj.get("removed_at"):
                    continue
                n = obj["head_version"]
                versions = st.data["versions"].get(key, [])
                head = versions[n - 1] if isinstance(n, int) and 0 < n <= len(versions) else None
                if not head or head["n"] != n:
                    head = next((v for v in reversed(versions) if v["n"] == n), {})
                blob = head.get("blob") or {}
                result[oid] = {"address": oid, "version": n, "kind": obj["kind"],
                               "file": bool(blob) and not str(blob.get("mime", "")).startswith("text/")}
        return result

    def read(self, project_id: str, include_removed: bool = False) -> Dict[str, Any]:
        """A copy of the board for the canvas: objects with their head version."""
        st = self._state(project_id)
        with st.lock:
            data = st.data
            objects = [copy.deepcopy(o) for o in data["objects"].values()
                       if include_removed or not o.get("removed_at")]
            heads = {}
            for o in objects:
                vers = data["versions"].get(o["id"], [])
                head = next((v for v in vers if v["n"] == o["head_version"]), None)
                heads[o["id"]] = copy.deepcopy(head)
            return {
                "project_id": project_id,
                "rev": data["rev"],
                "objects": objects,
                "heads": heads,
                "comments": copy.deepcopy(list(data["comments"].values())),
                "snapshots": [{k: s[k] for k in ("id", "name", "at", "by")}
                              for s in data["snapshots"]],
                "views": copy.deepcopy(data["views"]),
                "can_undo": bool(data["history"]["undo"]),
                "can_redo": bool(data["history"]["redo"]),
                "blob_bytes": data["blob_bytes"],
            }

    def versions(self, project_id: str, object_id: str) -> List[Dict[str, Any]]:
        st = self._state(project_id)
        with st.lock:
            self._obj(st, object_id)
            return copy.deepcopy(st.data["versions"].get(object_id, []))

    def agent_ancestor(self, project_id: str, object_id: str, head: dict) -> Optional[dict]:
        """Follow the opened revision, including branches, without copying history."""
        st = self._state(project_id)
        with st.lock:
            versions = st.data["versions"].get(object_id, [])
            parent = head.get("parent")
            for version in reversed(versions):
                if not parent:
                    break
                if version["n"] == parent:
                    if version["by"] == "agent":
                        return copy.deepcopy(version)
                    parent = version.get("parent")
        return None

    def removed(self, project_id: str) -> List[Dict[str, Any]]:
        """The Keel's "Removed" list (REQ-2 AC4)."""
        st = self._state(project_id)
        with st.lock:
            return [copy.deepcopy(o) for o in st.data["objects"].values() if o.get("removed_at")]

    # ── objects and versions ────────────────────────────────────────────────
    def upsert(
        self,
        project_id: str,
        *,
        kind: str,
        title: str,
        object_id: Optional[str] = None,
        body: Optional[str] = None,
        blob: Optional[Dict[str, Any]] = None,
        meta: Optional[Dict[str, Any]] = None,
        by: str = "user",
        source: Optional[Dict[str, Any]] = None,
        layout: Optional[Dict[str, Any]] = None,
        base_version: Optional[int] = None,
        expected_head: Optional[int] = None,
        status: Optional[str] = None,
        group: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Create an object or add a version to it (dedupe by id, REQ-3 AC3).

        Returns {"object", "version", "created", "branched"}. An edit whose
        ``base_version`` is not the head becomes a branch version: both edits
        are kept (never a silent overwrite).
        """
        if kind not in KINDS:
            raise BoardError(f"unknown kind: {kind}")
        if by not in ("user", "agent", "drag"):
            raise BoardError(f"unknown author: {by}")
        if status is not None and status not in TASK_STATUSES:
            raise BoardError(f"unknown status: {status}")
        if kind == "cad":
            from backend.workspace.forge import prepare
            if not isinstance(body, str) or blob is not None:
                raise BoardError("A CAD plate requires a Forge JSON program.")
            meta = prepare(self, project_id, body)
        st = self._state(project_id)
        with st.lock:
            self._writable(st)
            data = st.data
            oid = object_id or _new_id("obj")
            existing = data["objects"].get(oid)
            if not self._rehearsal and board_observations.get() is not None and existing:
                observe_plate(existing, source=True)
                self._writable(st)
                if base_version is not None and base_version != existing["head_version"]:
                    raise BoardError(f"{oid} changed since v{base_version}. Reopen before editing.")
            # A verified repair is bound to the inspected revision. Unlike a
            # normal branch it must not advance the visible head on conflict.
            if expected_head is not None and (not existing or existing.get("removed_at")
                                              or existing["head_version"] != expected_head):
                raise BoardError(f"{oid} changed since v{expected_head}. Reopen before repairing.")
            # Parity with layout (2026-12-14 map): the agent never writes a new version
            # onto a plate the user is holding; it waits until they let go.
            if existing and by == "agent" and self._held_by(st, oid):
                raise BoardError(f"{oid} is held by the {self._held_by(st, oid)}; wait until they let go")
            before = {oid: copy.deepcopy(existing)} if existing else {oid: None}
            content: Dict[str, Any] = {}
            if body is not None:
                content = self._store_body(project_id, st, body)
            elif blob is not None:
                content = {"blob": dict(blob)}
            vers = data["versions"].setdefault(oid, [])
            # Undo can leave newer versions in history. Compare against the visible one.
            head = next((v for v in reversed(vers) if v["n"] == existing["head_version"]), None) if existing else None
            same = (head is not None and content
                    and head.get("body") == content.get("body")
                    and (head.get("blob") or {}).get("sha256") == (content.get("blob") or {}).get("sha256")
                    and (meta is None or head.get("meta") == meta))
            created = existing is None
            if created:
                obj = {
                    "id": oid, "project_id": project_id, "kind": kind, "module": by_kind.get(kind),
                    "title": title, "links": [],
                    "source": dict(source or {}, by=by),
                    "head_version": 0, "status": status,
                    "layout": {"x": 0.0, "y": 0.0, "w": 320.0, "h": 220.0, "folded": False,
                               "parked": False, "window": None, "parent_frame": None},
                    "view_state": {},
                    "created_at": _now(), "updated_at": _now(), "removed_at": None,
                }
                if layout:
                    obj["layout"].update({k: v for k, v in layout.items() if k in LAYOUT_FIELDS})
                data["objects"][oid] = obj
            else:
                obj = existing
                if obj.get("kind") != kind:
                    raise BoardError(f"object {oid} is a {obj['kind']}, not a {kind}")
                obj["title"] = title
                if status is not None:
                    obj["status"] = status
                obj["removed_at"] = None
            branched = False
            if (content or meta is not None) and not same:
                n = (vers[-1]["n"] + 1) if vers else 1
                parent = obj["head_version"] or None
                if base_version is not None and base_version != obj["head_version"]:
                    branched = True
                    parent = base_version
                version = {"object_id": oid, "n": n, "parent": parent, "by": by,
                           "meta": dict(meta or {}), "created_at": _now(),
                           "branch_of": obj["head_version"] if branched else None}
                version.update(content)
                part = board_part.get()
                if by == "agent" and part and group == part[0]:
                    version["production"] = {"turn": part[0], "step": part[1], "part": part[2]}
                vers.append(version)
                obj["head_version"] = n
            obj["updated_at"] = _now()
            entry = self._entry("upsert", by, group, before, {oid: copy.deepcopy(obj)})
            rev = self._commit(project_id, st, entry)
            out = {"object": copy.deepcopy(obj), "version": obj["head_version"],
                   "created": created, "branched": branched, "rev": rev}
        if kind == "cad":
            out["parts"] = meta["parts"]
        project, context_id = board_scope.get()
        strand = (source or {}).get("conversation_id") or (context_id if project == project_id else None)
        if created:
            self.measure(project_id, strand, **{by: 1})
        logger.info("[board] upsert project=%s strand=%s object=%s kind=%s by=%s v=%s created=%s branched=%s",
                    project_id, strand or "board", oid, kind, by, out["version"], created, branched)
        self._emit("board:object_upserted", {"project_id": project_id, "object": out["object"],
                                             "version": out["version"], "rev": rev})
        return out

    def restore_version(self, project_id: str, object_id: str, n: int, *, by: str = "user",
                        group: Optional[str] = None) -> Dict[str, Any]:
        """Make version n the head (undo of an object edit = restore version n)."""
        st = self._state(project_id)
        with st.lock:
            self._writable(st)
            obj = self._obj(st, object_id)
            if not any(v["n"] == n for v in st.data["versions"].get(object_id, [])):
                raise BoardError(f"object {object_id} has no version {n}")
            if by == "agent" and self._held_by(st, object_id):
                raise BoardError(f"{object_id} is held by the {self._held_by(st, object_id)}; wait until they let go")
            before = {object_id: copy.deepcopy(obj)}
            obj["head_version"] = n
            obj["updated_at"] = _now()
            rev = self._commit(project_id, st, self._entry(
                "restore_version", by, group, before, {object_id: copy.deepcopy(obj)}))
            snap = copy.deepcopy(obj)
        self._emit("board:object_upserted", {"project_id": project_id, "object": snap,
                                             "version": n, "rev": rev})
        return {"object": snap, "version": n, "rev": rev}

    # ── layout, holds, view state (REQ-17) ──────────────────────────────────
    def hold(self, project_id: str, object_id: str, holder: str = "user",
             ttl_s: float = HOLD_TTL_S) -> None:
        """Mark a plate as held by the user (pointer down / keyboard grab)."""
        st = self._state(project_id)
        with st.lock:
            self._obj(st, object_id)
            st.holds[object_id] = (holder, _now() + ttl_s)

    def release(self, project_id: str, object_id: str) -> None:
        st = self._state(project_id)
        with st.lock:
            st.holds.pop(object_id, None)

    def _held_by(self, st: _BoardState, object_id: str) -> Optional[str]:
        h = st.holds.get(object_id)
        if h is None:
            return None
        if h[1] < _now():
            st.holds.pop(object_id, None)
            return None
        return h[0]

    def set_layout(self, project_id: str, changes: Dict[str, Dict[str, Any]], *, by: str = "user",
                   group: Optional[str] = None) -> Dict[str, Any]:
        """Change layout fields of one or more objects as ONE operation (multi-select)."""
        if not changes:
            raise BoardError("no layout change")
        st = self._state(project_id)
        with st.lock:
            self._writable(st)
            for oid, fields in changes.items():
                self._obj(st, oid)
                bad = set(fields) - LAYOUT_FIELDS
                if bad:
                    raise BoardError(f"unknown layout field(s): {sorted(bad)}")
                if by == "agent":
                    holder = self._held_by(st, oid)
                    if holder:
                        raise BoardError(f"{oid} is held by the {holder}; the agent may not move it")
            before = {oid: copy.deepcopy(st.data["objects"][oid]) for oid in changes}
            for oid, fields in changes.items():
                obj = st.data["objects"][oid]
                obj["layout"].update(fields)
                obj["updated_at"] = _now()
            after = {oid: copy.deepcopy(st.data["objects"][oid]) for oid in changes}
            rev = self._commit(project_id, st, self._entry("layout", by, group, before, after))
        self._emit("board:layout", {"project_id": project_id, "by": by, "group": group,
                                    "objects": list(after.values()), "rev": rev})
        return {"objects": list(after.values()), "rev": rev}

    def set_view_state(self, project_id: str, object_id: str, view_state: Dict[str, Any]) -> int:
        """Module view state (playhead, camera, scroll). View-only: not in the undo history."""
        if not isinstance(view_state, dict):
            raise BoardError("view_state must be an object")
        st = self._state(project_id)
        with st.lock:
            self._writable(st)
            obj = self._obj(st, object_id)
            obj["view_state"] = dict(view_state)
            return self._commit(project_id, st, None)

    def set_scene_preview(self, project_id: str, object_id: str, version: int, preview: Dict[str, Any]) -> bool:
        """Attach the last rendered view without editing the scene or replacing a newer head."""
        st = self._state(project_id)
        with st.lock:
            self._writable(st)
            obj = self._obj(st, object_id)
            if obj["kind"] != "model3d" or obj["head_version"] != version:
                return False
            obj["view_state"]["scene_preview"] = dict(preview, version=version)
            rev = self._commit(project_id, st, None)
            snap = copy.deepcopy(obj)
        self._emit("board:object_upserted", {"project_id": project_id, "object": snap,
                                            "version": version, "rev": rev})
        return True

    VERDICTS = frozenset({"good", "mixed", "bad"})

    def set_verdict(self, project_id: str, object_id: str, verdict: str, note: str = "",
                    by: str = "user") -> Dict[str, Any]:
        """The user's verdict on an output (D29 lineage): outside evidence for node chains.
        Not a version and not in the undo history - like view_state."""
        if verdict not in self.VERDICTS:
            raise BoardError(f"verdict is one of {sorted(self.VERDICTS)}")
        st = self._state(project_id)
        with st.lock:
            self._writable(st)
            obj = self._obj(st, object_id)
            obj["verdict"] = {"verdict": verdict, "note": (note or "")[:500], "by": by, "at": _now()}
            rev = self._commit(project_id, st, None)
            snap = copy.deepcopy(obj)
        self._emit("board:object_upserted", {"project_id": project_id, "object": snap,
                                             "version": snap["head_version"], "rev": rev})
        return snap["verdict"]

    def link(self, project_id: str, from_id: str, to_id: str, kind: str = "user", *,
             by: str = "user", group: Optional[str] = None, remove: bool = False) -> Dict[str, Any]:
        if kind not in LINK_KINDS:
            raise BoardError(f"unknown link kind: {kind}")
        st = self._state(project_id)
        with st.lock:
            self._writable(st)
            src = self._obj(st, from_id)
            self._obj(st, to_id)
            before = {from_id: copy.deepcopy(src)}
            links = [l for l in src["links"] if not (l["to"] == to_id and l["kind"] == kind)]
            if not remove:
                links.append({"to": to_id, "kind": kind})
            src["links"] = links
            src["updated_at"] = _now()
            rev = self._commit(project_id, st, self._entry(
                "unlink" if remove else "link", by, group, before, {from_id: copy.deepcopy(src)}))
            snap = copy.deepcopy(src)
        self._emit("board:object_upserted", {"project_id": project_id, "object": snap,
                                             "version": snap["head_version"], "rev": rev})
        return {"object": snap, "rev": rev}

    def remove(self, project_id: str, object_ids: List[str], *, by: str = "user",
               group: Optional[str] = None) -> Dict[str, Any]:
        """Soft remove (REQ-2 AC4): versions and comments stay; undo or restore brings it back."""
        st = self._state(project_id)
        with st.lock:
            self._writable(st)
            for oid in object_ids:
                self._obj(st, oid)
            before = {oid: copy.deepcopy(st.data["objects"][oid]) for oid in object_ids}
            at = _now()
            for oid in object_ids:
                st.data["objects"][oid]["removed_at"] = at
            after = {oid: copy.deepcopy(st.data["objects"][oid]) for oid in object_ids}
            rev = self._commit(project_id, st, self._entry("remove", by, group, before, after))
        for oid in object_ids:
            self._emit("board:object_removed", {"project_id": project_id, "object_id": oid,
                                                "rev": rev})
        return {"removed": list(object_ids), "rev": rev}

    def restore_removed(self, project_id: str, object_id: str, *, by: str = "user") -> Dict[str, Any]:
        st = self._state(project_id)
        with st.lock:
            self._writable(st)
            obj = self._obj(st, object_id)
            before = {object_id: copy.deepcopy(obj)}
            obj["removed_at"] = None
            rev = self._commit(project_id, st, self._entry(
                "restore", by, None, before, {object_id: copy.deepcopy(obj)}))
            snap = copy.deepcopy(obj)
        self._emit("board:object_upserted", {"project_id": project_id, "object": snap,
                                             "version": snap["head_version"], "rev": rev})
        return {"object": snap, "rev": rev}

    # ── history (REQ-21 AC6) ────────────────────────────────────────────────
    def _apply_records(self, project_id: str, st: _BoardState,
                       records: Dict[str, Any]) -> List[Dict[str, Any]]:
        """Put object records back as they were. A record of None = object did not exist."""
        changed = []
        for oid, rec in records.items():
            if rec is None:
                obj = st.data["objects"].get(oid)
                if obj is not None and not obj.get("removed_at"):
                    obj["removed_at"] = _now()   # undo of a create: soft remove, versions kept
                    changed.append(copy.deepcopy(obj))
            else:
                st.data["objects"][oid] = copy.deepcopy(rec)
                changed.append(copy.deepcopy(rec))
        return changed

    def _step(self, project_id: str, undo: bool) -> Dict[str, Any]:
        st = self._state(project_id)
        with st.lock:
            self._writable(st)
            hist = st.data["history"]
            src, dst = (hist["undo"], hist["redo"]) if undo else (hist["redo"], hist["undo"])
            if not src:
                return {"changed": [], "rev": st.data["rev"], "entries": 0}
            group = src[-1].get("group")
            taken = [src.pop()]
            while group is not None and src and src[-1].get("group") == group:
                taken.append(src.pop())
            # Undo pops a group newest-first and applies each "before"; redo pops it
            # oldest-first (undo pushed it that way) and applies each "after". Both
            # push in pop order, so the next step finds the right end on top.
            changed: List[Dict[str, Any]] = []
            for entry in taken:
                changed.extend(self._apply_records(
                    project_id, st, entry["before"] if undo else entry["after"]))
            dst.extend(taken)
            st.data["rev"] += 1
            self._schedule_save(project_id, st)
            rev = st.data["rev"]
        for obj in changed:
            event = "board:object_removed" if obj.get("removed_at") else "board:object_upserted"
            payload = ({"project_id": project_id, "object_id": obj["id"], "rev": rev}
                       if obj.get("removed_at") else
                       {"project_id": project_id, "object": obj, "version": obj["head_version"],
                        "rev": rev})
            self._emit(event, payload)
        logger.info("[board] %s project=%s entries=%d objects=%d", "undo" if undo else "redo",
                    project_id, len(taken), len(changed))
        return {"changed": changed, "rev": rev, "entries": len(taken)}

    def undo(self, project_id: str) -> Dict[str, Any]:
        return self._step(project_id, undo=True)

    def redo(self, project_id: str) -> Dict[str, Any]:
        return self._step(project_id, undo=False)

    # ── comments (REQ-5) ────────────────────────────────────────────────────
    def add_comment(self, project_id: str, object_id: str, text: str, *,
                    anchor: Optional[Dict[str, Any]] = None, by: str = "user",
                    send_now: bool = False, expected_head: Optional[int] = None,
                    conversation_id: Optional[str] = None) -> Dict[str, Any]:
        """Open a thread. It waits for the project's next turn unless send_now (D20)."""
        text = (text or "").strip()
        if not text:
            raise BoardError("empty comment")
        anchor = dict(anchor or {"type": "object", "value": None})
        if anchor.get("type") not in ANCHOR_TYPES:
            raise BoardError(f"unknown anchor type: {anchor.get('type')}")
        st = self._state(project_id)
        with st.lock:
            self._writable(st)
            obj = self._obj(st, object_id)
            if expected_head is not None and obj["head_version"] != expected_head:
                raise BoardError("This plate changed. Reopen it and check the selection before commenting.")
            tid = _new_id("c")
            thread = {"id": tid, "object_id": object_id, "version": obj["head_version"],
                      "anchor": anchor, "state": "open", "delivered": False,
                      "send_now": bool(send_now), "conversation_id": conversation_id,
                      "messages": [{"by": by, "text": text, "at": _now(), "turn_id": None}]}
            st.data["comments"][tid] = thread
            rev = self._commit(project_id, st, None)
            snap = copy.deepcopy(thread)
        self._emit("board:comment_added", {"project_id": project_id, "thread": snap, "rev": rev})
        return snap

    def reply(self, project_id: str, thread_id: str, text: str, *, by: str = "agent",
              turn_id: Optional[str] = None) -> Dict[str, Any]:
        st = self._state(project_id)
        with st.lock:
            self._writable(st)
            thread = st.data["comments"].get(thread_id)
            if thread is None:
                raise BoardError(f"unknown comment thread: {thread_id}")
            thread["messages"].append({"by": by, "text": text, "at": _now(), "turn_id": turn_id})
            if by == "agent":
                thread["state"] = "answered"
            else:
                thread["state"] = "open"
                thread["delivered"] = False
            rev = self._commit(project_id, st, None)
            snap = copy.deepcopy(thread)
        if by == "agent":
            self.measure(project_id, snap.get("conversation_id"), answered=1)
        event = "board:comment_answered" if by == "agent" else "board:comment_added"
        self._emit(event, {"project_id": project_id, "thread": snap, "rev": rev})
        return snap

    def resolve(self, project_id: str, thread_id: str) -> Dict[str, Any]:
        st = self._state(project_id)
        with st.lock:
            self._writable(st)
            thread = st.data["comments"].get(thread_id)
            if thread is None:
                raise BoardError(f"unknown comment thread: {thread_id}")
            thread["state"] = "resolved"
            rev = self._commit(project_id, st, None)
            snap = copy.deepcopy(thread)
        self._emit("board:comment_answered", {"project_id": project_id, "thread": snap, "rev": rev})
        return snap

    def pending_comments(self, project_id: str) -> List[Dict[str, Any]]:
        """Open threads not yet given to a turn (REQ-5 AC5, REQ-20 AC2)."""
        st = self._state(project_id)
        with st.lock:
            return [self._comment_view(st, t) for t in st.data["comments"].values()
                    if t["state"] == "open" and not t["delivered"]]

    def comment(self, project_id: str, thread_id: str) -> Dict[str, Any]:
        """One comment thread with its plate's title and current version."""
        st = self._state(project_id)
        with st.lock:
            t = st.data["comments"].get(thread_id)
            if t is None:
                raise BoardError(f"unknown comment thread: {thread_id}")
            return self._comment_view(st, t)

    @staticmethod
    def comment_request(view: Dict[str, Any]) -> str:
        """A comment as a chat message: the user's words, with the plate and the place they are about."""
        oid = view["object_id"]
        anchor = view.get("anchor") or {}
        value = anchor.get("value")
        if isinstance(value, dict):
            value = value.get("label") or value.get("name") or json.dumps(value)[:120]
        where = f", {anchor['type']} {value}" if value not in (None, "") else ""
        return (f"On my \"{view.get('title') or oid}\" plate on the Workspace board "
                f"({oid if oid.startswith('obj:') else 'obj:' + oid}, version {view['version']}{where}): "
                f"{view['messages'][-1]['text']}")

    @staticmethod
    def _comment_view(st, thread: Dict[str, Any]) -> Dict[str, Any]:
        obj = st.data["objects"].get(thread["object_id"]) or {}
        return dict(copy.deepcopy(thread), title=obj.get("title", ""), head_version=obj.get("head_version"))

    def mark_delivered(self, project_id: str, thread_ids: List[str], delivered: bool = True,
                       conversation_id: Optional[str] = None) -> None:
        """A turn took these comments (or gave them back: they wait again). With the strand that took them."""
        st = self._state(project_id)
        with st.lock:
            for tid in thread_ids:
                t = st.data["comments"].get(tid)
                if t is not None:
                    if delivered and not t.get("delivered"):
                        self.measure(project_id, conversation_id or t.get("conversation_id"), delivered=1)
                    t["delivered"] = delivered
                    if conversation_id:
                        t["conversation_id"] = conversation_id
            self._commit(project_id, st, None)

    # ── snapshots (REQ-1 AC2, REQ-18 AC6) ───────────────────────────────────
    def snapshot_save(self, project_id: str, name: str = "", *, by: str = "user") -> Dict[str, Any]:
        st = self._state(project_id)
        with st.lock:
            self._writable(st)
            snap = {"id": _new_id("s"), "name": name or time.strftime("%Y-%m-%d %H:%M"),
                    "at": _now(), "by": by,
                    "objects": copy.deepcopy(st.data["objects"])}
            st.data["snapshots"].append(snap)
            if len(st.data["snapshots"]) > SNAPSHOTS_MAX:
                dropped = st.data["snapshots"].pop(0)
                logger.info("[board] snapshot cap project=%s dropped=%s", project_id, dropped["id"])
            rev = self._commit(project_id, st, None)
            head = {k: snap[k] for k in ("id", "name", "at", "by")}
        self._emit("board:snapshot_saved", {"project_id": project_id, "snapshot": head, "rev": rev})
        return head

    def snapshot_restore(self, project_id: str, snapshot_id: str, *, by: str = "user",
                         group: Optional[str] = None) -> Dict[str, Any]:
        """Restore object records as ONE undoable operation; versions stay append-only."""
        st = self._state(project_id)
        with st.lock:
            self._writable(st)
            snap = next((s for s in st.data["snapshots"] if s["id"] == snapshot_id), None)
            if snap is None:
                raise BoardError(f"unknown snapshot: {snapshot_id}")
            current = st.data["objects"]
            ids = set(current) | set(snap["objects"])
            before = {oid: copy.deepcopy(current.get(oid)) for oid in ids}
            after: Dict[str, Any] = {}
            at = _now()
            for oid in ids:
                if oid in snap["objects"]:
                    current[oid] = copy.deepcopy(snap["objects"][oid])
                else:   # created after the snapshot: soft remove, never delete
                    current[oid]["removed_at"] = current[oid].get("removed_at") or at
                after[oid] = copy.deepcopy(current[oid])
            rev = self._commit(project_id, st, self._entry(
                "snapshot_restore", by, group, before, after))
        for obj in after.values():
            if obj.get("removed_at"):
                self._emit("board:object_removed", {"project_id": project_id,
                                                    "object_id": obj["id"], "rev": rev})
            else:
                self._emit("board:object_upserted", {"project_id": project_id, "object": obj,
                                                     "version": obj["head_version"], "rev": rev})
        return {"restored": snapshot_id, "objects": len(after), "rev": rev}

    # ── user context (REQ-22 AC3): what the user sees now; memory only ──────
    _VIEW_REPORT_KEYS = frozenset({"selected", "inside", "fill", "cursor_part", "visible_rect",
                                   "windows", "keel_open", "camera", "filter", "live_ports"})

    def set_view_report(self, project_id: str, report: Dict[str, Any]) -> None:
        """Store the hub's view report. Never persisted, never in the history."""
        if not isinstance(report, dict):
            raise BoardError("view report must be an object")
        st = self._state(project_id)
        clean = {k: copy.deepcopy(v) for k, v in report.items() if k in self._VIEW_REPORT_KEYS}
        clean["at"] = _now()
        with st.lock:
            st.view_report = clean

    def voice_target(self, project_id: str):
        """Resolve one live gesture under the board lock, without copying plate bodies."""
        st = self._state(project_id)
        with st.lock:
            report = st.view_report or {}
            held = [oid for oid in list(st.holds) if self._held_by(st, oid) == "user"]
            if _now() - report.get("at", 0) > 120:
                if not held:
                    return None
                report = {}
            selected = held or report.get("selected") or [report.get("inside")]
            if not isinstance(selected, list) or len(selected) != 1 or not isinstance(selected[0], str):
                return {}
            obj = st.data["objects"].get(selected[0])
            if not obj or obj.get("removed_at") or obj.get("layout", {}).get("parked"):
                return {}
            anchor = report.get("cursor_part") if report.get("inside") == obj["id"] else None
            return {"id": obj["id"], "title": obj["title"], "version": obj["head_version"],
                    "anchor": str(anchor)[:160] if anchor else ""}

    def view_report(self, project_id: str, max_age_s: float = 120.0) -> Dict[str, Any]:
        """The last report, or {"hub": "closed"} when none is fresh."""
        st = self._state(project_id)
        with st.lock:
            rep = st.view_report
        if not rep or _now() - rep.get("at", 0) > max_age_s:
            return {"hub": "closed"}
        return dict(copy.deepcopy(rep), hub="open")

    # ── named views (REQ-18 AC6) ────────────────────────────────────────────
    def set_views(self, project_id: str, views: List[Dict[str, Any]]) -> int:
        if not isinstance(views, list) or len(views) > 100:
            raise BoardError("views must be a list of at most 100 entries")
        st = self._state(project_id)
        with st.lock:
            self._writable(st)
            st.data["views"] = copy.deepcopy(views)
            return self._commit(project_id, st, None)


_service: Optional[BoardService] = None
_service_lock = threading.Lock()


def get_board_service() -> BoardService:
    """The process-wide board service (one owner of board state, C2)."""
    global _service
    with _service_lock:
        if _service is None:
            _service = BoardService()
        return _service
