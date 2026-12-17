"""The board feed: what the agent does lands on its project's board by itself
(REQ-3 AC1-AC3, REQ-4 AC1/AC3/AC4; T3.2, T3.3; design.md C1/C3).

Plain picture: a clerk listens to the agent's work radio and files each piece on
the right board. It is a SUBSCRIBER on the existing event bus - zero kernel
edits - and it never writes on the answer path: every handler only puts a job on
the "board-feed" lane (one ordered writer) and returns at once. The bus calls
sync handlers inline, so that is what keeps the reply fast (CT-4).

What it files:
  * task:start   -> one task object per plan step, BACKLOG (REQ-4 AC1)
  * tool:call    -> that step IN PROGRESS
  * tool:result  -> that step LEARNED; its edit diffs as diff objects linked to
                    the step (REQ-4 AC4)
  * tool:error   -> that step in REVIEW with the reason (REQ-4 AC3: never a
                    success the ledger does not hold)
  * task:done/fail -> failed steps to REVIEW; a cancel leaves the rest as they are
  * document:render -> the artifact as "art:<document_id|turn_id>" - the id the
                    chat and a drag use, so a new version is a version, never a
                    duplicate (REQ-3 AC3)
Every object the feed writes is by="agent" with group=<turn id>, so one undo
removes one turn's work (REQ-17 AC6).
"""
from __future__ import annotations

import logging
import threading
from collections import OrderedDict
from typing import Any, Dict, Optional

from backend.utils import durability_queue

logger = logging.getLogger(__name__)

_LANE = "board-feed"
_CARDS_MAX = 512
_FORMAT_KIND = {"html": "page", "json": "data", "csv": "data", "table": "data", "code": "code",
                "image": "image", "svg": "image", "diagram": "diagram", "mermaid": "diagram"}
_KIND_KIND = {"code": "code", "data": "data", "diagram": "diagram", "page": "page", "image": "image",
              "document": "document"}


class BoardFeed:
    def __init__(self, board=None, projects=None) -> None:
        self._board = board
        self._projects = projects
        # card/task id -> {project, title, conversation}; bounded (one entry per turn's card)
        self._cards: "OrderedDict[str, Dict[str, Any]]" = OrderedDict()
        self._lock = threading.Lock()
        self.dropped = 0

    # ── wiring ──────────────────────────────────────────────────────────────
    def board(self):
        if self._board is None:
            from backend.workspace.board_service import get_board_service

            self._board = get_board_service()
        return self._board

    def _project_for(self, data: dict, conversation_id: Optional[str]) -> str:
        pid = data.get("project_id")
        if isinstance(pid, str) and pid:
            return pid
        try:
            if self._projects is None:
                from backend.workspace.projects import get_project_service

                self._projects = get_project_service()
            known = self._projects.project_of_conversation(conversation_id)
            if known:
                return known
        except Exception:  # noqa: BLE001 - an unknown project files to Personal
            pass
        return "personal"

    def install(self, bus) -> None:
        from backend.agent.event_bus import IRISStreamEvent as E

        for ev, fn in ((E.TASK_START, self._on_start), (E.TOOL_CALL, self._on_call),
                       (E.TOOL_RESULT, self._on_result), (E.TOOL_ERROR, self._on_error),
                       (E.TASK_DONE, self._on_done), (E.TASK_FAIL, self._on_done),
                       (E.DOCUMENT_RENDER, self._on_document)):
            bus.subscribe(ev, fn)
        logger.info("[board-feed] installed on the event bus")

    def _submit(self, label: str, fn, *args) -> None:
        """The ONLY thing a handler does on the answer path."""
        if not durability_queue.lane(_LANE).submit(label, fn, *args):
            self.dropped += 1
            logger.warning("[board-feed] lane full: dropped %s (total %d)", label, self.dropped)

    def flush(self, timeout: float = 5.0) -> bool:
        """TESTS ONLY."""
        return durability_queue.lane(_LANE).flush(timeout)

    # ── handlers: bus thread, answer path -> submit only ────────────────────
    def _on_start(self, ev) -> None:
        self._submit("feed:start", self._do_start, dict(ev.data or {}), ev.conversation_id, ev.turn_id)

    def _on_call(self, ev) -> None:
        self._submit("feed:call", self._do_step, dict(ev.data or {}), "in_progress", None, ev.turn_id)

    def _on_result(self, ev) -> None:
        self._submit("feed:result", self._do_step, dict(ev.data or {}), "learned", None, ev.turn_id)

    def _on_error(self, ev) -> None:
        d = dict(ev.data or {})
        self._submit("feed:error", self._do_step, d, "review", str(d.get("error") or "the step failed"), ev.turn_id)

    def _on_done(self, ev) -> None:
        self._submit("feed:done", self._do_done, dict(ev.data or {}), ev.turn_id)

    def _on_document(self, ev) -> None:
        d = dict(ev.data or {})
        if d.get("partial"):
            return                                   # only whole bodies become versions
        self._submit("feed:document", self._do_document, d, ev.conversation_id, ev.turn_id)

    # ── lane jobs: one ordered writer ───────────────────────────────────────
    def _card_key(self, data: dict) -> Optional[str]:
        k = data.get("card_id") or data.get("task_id")
        return str(k) if k else None

    def _remember(self, key: str, info: Dict[str, Any]) -> None:
        with self._lock:
            self._cards[key] = info
            self._cards.move_to_end(key)
            while len(self._cards) > _CARDS_MAX:
                self._cards.popitem(last=False)

    def _card(self, data: dict) -> Optional[Dict[str, Any]]:
        key = self._card_key(data)
        if not key:
            return None
        with self._lock:
            return self._cards.get(key)

    @staticmethod
    def _step_id(card_key: str, n: Any) -> str:
        return f"task:{card_key}:{n}"

    def _do_start(self, data: dict, conversation_id: Optional[str], turn_id: Optional[str]) -> None:
        from backend.workspace.placement import place_new

        key = self._card_key(data)
        if not key:
            return
        project = self._project_for(data, conversation_id)
        title = str(data.get("plan_title") or data.get("description") or "Plan")[:120]
        self._remember(key, {"project": project, "title": title, "turn": turn_id or data.get("turn_id")})
        board = self.board()
        current = {o["id"]: o for o in board.read(project, include_removed=True)["objects"]}
        existing = set(current)
        # a revision (split / steering) marks steps it no longer lists as superseded, never deletes them
        listed = {self._step_id(key, s.get("stepNumber")) for s in (data.get("steps") or [])}
        for oid, o in current.items():
            if oid.startswith(f"task:{key}:") and oid not in listed and o.get("status") not in ("learned", "superseded"):
                board.upsert(project, kind="task", title=o["title"], object_id=oid,
                             status="superseded", by="agent", group=turn_id)
        for s in data.get("steps") or []:
            oid = self._step_id(key, s.get("stepNumber"))
            if oid in existing:
                continue
            layout = place_new(board.read(project)["objects"], "task")
            board.upsert(project, kind="task", title=str(s.get("description") or "step")[:160], object_id=oid,
                         body=str(s.get("description") or ""), status="backlog", by="agent", group=turn_id,
                         layout=layout, source={"conversation_id": conversation_id, "plan_title": title, "card_id": key, "turn_id": turn_id,
                                                "tool": s.get("toolName"), "step": s.get("stepNumber")})
        logger.info("[board-feed] plan project=%s card=%s steps=%d", project, key, len(data.get("steps") or []))

    def _do_step(self, data: dict, status: str, reason: Optional[str], turn_id: Optional[str]) -> None:
        card = self._card(data)
        key = self._card_key(data)
        n = data.get("step_number")
        if not card or not key or n is None:
            return
        project = card["project"]
        oid = self._step_id(key, n)
        board = self.board()
        snapshot = board.read(project)
        objs = {o["id"]: o for o in snapshot["objects"]}
        cur = objs.get(oid)
        if cur is None:
            return
        if cur.get("status") == "learned" and status == "in_progress":
            return                                   # a late call never un-learns a step
        meta = {"reason": reason} if reason else None
        board.upsert(project, kind="task", title=cur["title"], object_id=oid, status=status, by="agent",
                     group=turn_id, meta=meta,
                     body=(snapshot["heads"].get(oid) or {}).get("body") if meta else None)
        diffs = data.get("diffs") or ([data["diff"]] if data.get("diff") else [])
        if status == "learned" and diffs:
            import json

            from backend.workspace.placement import place_new

            did = f"diff:{key}:{n}"
            exists = did in objs
            r = board.upsert(project, kind="diff", title=f"± {cur['title'][:80]}", object_id=did,
                             body=json.dumps(diffs, ensure_ascii=False, default=str), by="agent", group=turn_id,
                             layout=None if exists else place_new(list(objs.values()), "diff"),
                             source={"card_id": key, "turn_id": turn_id, "step": n})
            board.link(project, oid, r["object"]["id"], "produced", by="agent", group=turn_id)

    def _do_done(self, data: dict, turn_id: Optional[str]) -> None:
        card = self._card(data)
        key = self._card_key(data)
        if not card or not key:
            return
        board = self.board()
        snapshot = board.read(card["project"])
        objs = {o["id"]: o for o in snapshot["objects"]}
        for f in data.get("failed_steps") or []:
            # failed_steps carry step ids; map by description when no number is given
            desc = str(f.get("description") or "")
            for o in objs.values():
                if o["id"].startswith(f"task:{key}:") and o["title"] == desc[:160] and o.get("status") != "review":
                    board.upsert(card["project"], kind="task", title=o["title"], object_id=o["id"], status="review",
                                 by="agent", group=turn_id, meta={"reason": str(f.get("reason") or "failed")[:500]},
                                 body=(snapshot["heads"].get(o["id"]) or {}).get("body"))

    def _do_document(self, data: dict, conversation_id: Optional[str], turn_id: Optional[str]) -> None:
        from backend.workspace.placement import place_new

        art_id = data.get("document_id") or data.get("turn_id") or turn_id
        content = data.get("content")
        if not art_id or not isinstance(content, str):
            return
        project = self._project_for(data, conversation_id)
        fmt = str(data.get("format") or "").lower()
        kind = _FORMAT_KIND.get(fmt) or _KIND_KIND.get(str(data.get("kind") or "").lower()) or "document"
        board = self.board()
        oid = f"art:{art_id}"
        objs = board.read(project, include_removed=True)["objects"]
        exists = any(o["id"] == oid for o in objs)
        board.upsert(project, kind=kind, title=str(data.get("title") or "Untitled")[:160], object_id=oid,
                     body=content, by="agent", group=turn_id,
                     meta={"format": fmt or None, "summary": data.get("summary"), "language": data.get("language")},
                     layout=None if exists else place_new(objs, kind),
                     source={"turn_id": turn_id, "card_id": data.get("card_id"), "conversation_id": conversation_id})
        # link the artifact to the step that made it, when the card is known
        card_key = data.get("card_id")
        if card_key:
            for o in board.read(project)["objects"]:
                if o["id"].startswith(f"task:{card_key}:") and o.get("status") == "learned":
                    try:
                        board.link(project, o["id"], oid, "produced", by="agent", group=turn_id)
                    except Exception:  # noqa: BLE001 - a link is a nicety
                        pass
                    break
        logger.info("[board-feed] artifact project=%s object=%s kind=%s", project, oid, kind)


_feed: Optional[BoardFeed] = None


def install_board_feed(bus=None) -> BoardFeed:
    global _feed
    if _feed is None:
        if bus is None:
            from backend.agent.event_bus import get_event_bus

            bus = get_event_bus()
        _feed = BoardFeed()
        _feed.install(bus)
    return _feed
