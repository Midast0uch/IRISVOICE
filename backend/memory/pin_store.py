"""
PinStore — CRUD service for Primordial Information Nodes (PiNs).

A PiN is any knowledge artifact anchored to IRIS memory: a markdown note, a
file/folder reference, an image, a URL, an architectural decision, or a
mid-write checkpoint. Pins act as both:

  1. Wiki-style knowledge anchors (linked via mycelium_pin_links to landmarks,
     episodes, other pins) — the agent and user can navigate them as a graph.

  2. Recall anchors — surfaced by the recall decoder via <recall pin .../> ops
     when the agent reasons over a related task.

  3. Checkpoints — special pin_type='checkpoint' anchors written mid-file-write
     when context pressure rises, so the agent can reconstruct its work on a
     subsequent turn even after the original context is pruned.

The store reads/writes the pins and mycelium_pin_links tables that
already exist in coordinates.db (defined in backend/memory/db.py:308).
"""
from __future__ import annotations

import json
import logging
import time
import uuid
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Sequence, Tuple

from backend.memory.db import Connection, app_flush, app_write, owns_store

logger = logging.getLogger(__name__)


# Search-ranking weights — defaults from mcm/actions/search.json.
# Override per-store-instance via constructor or per-call via search(weights=...).
DEFAULT_SEARCH_WEIGHTS: Dict[str, float] = {
    "title":         50.0,
    "content":       30.0,
    "tags":          20.0,
    "file_refs":     15.0,
    "context_overlap": 10.0,
}


# Pin types — informal vocabulary, not enforced by the SQL schema.
PIN_TYPES = (
    "note", "file", "folder", "image", "doc", "url",
    "decision", "fragment", "checkpoint",
)


# REQ-19 AC2b (T20): the link vocabulary, enforced at the WRITE boundary
# (link() rejects out-of-vocabulary predicates loudly). The schema column
# mycelium_pin_links.relationship is free text — the controlled vocabulary is
# this constant, pinned by docs/specs/der-dag-inversion/ontology.md §3 and checked
# by scripts/validate_ontology_schema.py (REQ-22 AC2). DER relationships
# (part_of, relevant_to, failed_like, derives_from, depends_on) land in the
# SAME store as the pre-existing pin/landmark predicates — one store, no
# second edge store (REQ-19 AC4).
LINK_VOCABULARY = frozenset({
    # pre-existing (pin / landmark / mycelium scorer)
    "documents", "references", "implements", "contains", "depends_on",
    "related_to",
    # REQ-19 AC2b extensions (DER)
    "derives_from", "part_of", "relevant_to", "failed_like",
})

# The sub-vocabulary DER is permitted to write (REQ-19 AC2b §3b). The rest of
# LINK_VOCABULARY remains owned by the pin/landmark system.
DER_LINK_PREDICATES = frozenset({
    "depends_on", "derives_from", "part_of", "relevant_to", "failed_like",
})


@dataclass
class Pin:
    """A primordial information node."""
    pin_id:       str
    title:        str
    pin_type:     str = "note"
    content:      str = ""
    tags:         List[str] = field(default_factory=list)
    file_refs:    List[str] = field(default_factory=list)
    image_refs:   List[str] = field(default_factory=list)
    url_refs:     List[str] = field(default_factory=list)
    project_id:   Optional[str] = None
    origin_id:    Optional[str] = None
    created_at:   float = 0.0
    updated_at:   float = 0.0
    is_permanent: bool = False

    def to_dict(self) -> Dict[str, Any]:
        return {
            "pin_id": self.pin_id, "title": self.title, "pin_type": self.pin_type,
            "content": self.content, "tags": list(self.tags),
            "file_refs": list(self.file_refs), "image_refs": list(self.image_refs),
            "url_refs": list(self.url_refs),
            "project_id": self.project_id, "origin_id": self.origin_id,
            "created_at": self.created_at, "updated_at": self.updated_at,
            "is_permanent": bool(self.is_permanent),
        }

    def to_markdown(self) -> str:
        """Render the pin as a self-contained Markdown block."""
        lines = [f"## {self.title}", ""]
        if self.pin_type != "note":
            lines.append(f"_type: `{self.pin_type}`_")
        if self.tags:
            lines.append(f"_tags: {', '.join(f'`{t}`' for t in self.tags)}_")
        if self.file_refs:
            lines.append(f"_files: {', '.join(f'`{f}`' for f in self.file_refs)}_")
        if self.image_refs:
            lines.append(f"_images: {', '.join(self.image_refs)}_")
        if self.url_refs:
            lines.append(f"_urls: {', '.join(self.url_refs)}_")
        if any([self.tags, self.file_refs, self.image_refs, self.url_refs,
                self.pin_type != "note"]):
            lines.append("")
        if self.content:
            lines.append(self.content)
        return "\n".join(lines)


def _row_to_pin(row: Sequence[Any]) -> Pin:
    """Convert a SELECT * row from the pin table into a Pin dataclass."""
    return Pin(
        pin_id=row[0], title=row[1], pin_type=row[2] or "note",
        content=row[3] or "",
        tags=json.loads(row[4] or "[]"),
        file_refs=json.loads(row[5] or "[]"),
        image_refs=json.loads(row[6] or "[]"),
        url_refs=json.loads(row[7] or "[]"),
        project_id=row[8], origin_id=row[9],
        created_at=row[10] or 0.0, updated_at=row[11] or 0.0,
        is_permanent=bool(row[12] or 0),
    )


# GROUND TRUTH T7 (REQ-4 AC2/AC5): the AUTHORITATIVE pin table, named ONCE.
#
# DETERMINED 2026-08-23, after first getting it wrong. `data/memory.db` holds
# BOTH `mycelium_pins` (0 rows) and `pins` (4 rows), and the row counts alone
# suggested this store was writing to the dead one. It is not:
#
#   * `mycelium_pins` IS the application schema - created by
#     backend/memory/db.py:344, indexed at :467-469.
#   * `pins` is NOT created anywhere in backend/. Its 18 columns match the MCM
#     BUILD store's `pins` table exactly (.mcm/coordinates.db, 554 rows). It is
#     build-store contamination resident in the app DB, the same way
#     `file_nodes`, `code_events` and `graph_edges` (997k rows) are.
#
# So `mycelium_pins` is correct and this store was always right. The real REQ-4
# finding is narrower than the audit first read it: the app pin path simply has
# not been exercised in production yet, which is why it is empty.
#
# Kept a named constant so a future edit cannot silently re-split the two stores
# and so this determination has somewhere to live; CT-GT-2 asserts on the name.
_PIN_TABLE = "mycelium_pins"

_PIN_COLS = (
    "pin_id, title, pin_type, content, tags, file_refs, image_refs, url_refs, "
    "project_id, origin_id, created_at, updated_at, is_permanent"
)


class PinStore:
    """
    CRUD operations on the authoritative pin table (_PIN_TABLE).

    Args:
        conn:          sqlite3 connection (or sqlcipher3) — usually shared with
                       the rest of the memory layer via backend.memory.db.
        origin_id:     UUID of the local instance — stamped onto every pin we create.
        search_weights: override DEFAULT_SEARCH_WEIGHTS for ranked search.
        on_write:      optional callback invoked after every successful add/update/delete
                       — used by the recall decoder to clear its cache.
    """

    def __init__(
        self,
        conn: Connection,
        origin_id: Optional[str] = None,
        search_weights: Optional[Dict[str, float]] = None,
        on_write: Optional[Any] = None,
    ) -> None:
        self._conn = conn
        self._origin_id = origin_id
        self._weights = dict(DEFAULT_SEARCH_WEIGHTS)
        if search_weights:
            self._weights.update(search_weights)
        self._on_write = on_write

    # ------------------------------------------------------------------
    # Write API
    # ------------------------------------------------------------------

    def add(
        self,
        title: str,
        content: str = "",
        pin_type: str = "note",
        tags: Optional[Sequence[str]] = None,
        file_refs: Optional[Sequence[str]] = None,
        image_refs: Optional[Sequence[str]] = None,
        url_refs: Optional[Sequence[str]] = None,
        project_id: Optional[str] = None,
        is_permanent: bool = False,
    ) -> str:
        """Create a new pin. Returns pin_id."""
        pin_id = str(uuid.uuid4())
        now = time.time()
        app_write(
            self._conn,
            f"INSERT INTO {_PIN_TABLE} ({_PIN_COLS}) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                pin_id, title, pin_type, content,
                json.dumps(list(tags or [])),
                json.dumps(list(file_refs or [])),
                json.dumps(list(image_refs or [])),
                json.dumps(list(url_refs or [])),
                project_id, self._origin_id, now, now, 1 if is_permanent else 0,
            ),
        )
        self._notify_write()
        logger.debug("[PinStore] add pin_id=%s title=%r type=%s", pin_id, title, pin_type)
        return pin_id

    def update(self, pin_id: str, **fields: Any) -> bool:
        """Update an existing pin by ID. Returns True if a row was updated."""
        if not fields:
            return False
        stamp = fields.pop("updated_at", None)  # an undo puts the prior stamp back; every other caller leaves it None

        json_cols = {"tags", "file_refs", "image_refs", "url_refs"}
        allowed = {
            "title", "pin_type", "content", "tags", "file_refs", "image_refs",
            "url_refs", "project_id", "is_permanent",
        }
        sets, vals = [], []
        for k, v in fields.items():
            if k not in allowed:
                continue
            sets.append(f"{k} = ?")
            if k in json_cols:
                vals.append(json.dumps(list(v or [])))
            elif k == "is_permanent":
                vals.append(1 if v else 0)
            else:
                vals.append(v)
        if not sets:
            return False

        sets.append("updated_at = ?")
        vals.append(time.time() if stamp is None else stamp)
        vals.append(pin_id)

        # One writer: rowcount is only truthiness here, so check the row first
        # (flush: an add() queued just before must be visible).
        app_flush()
        found = self._conn.execute(
            f"SELECT 1 FROM {_PIN_TABLE} WHERE pin_id = ?", (pin_id,)
        ).fetchone() is not None
        app_write(
            self._conn,
            f"UPDATE {_PIN_TABLE} SET {', '.join(sets)} WHERE pin_id = ?", vals,
        )
        if found:
            self._notify_write()
            return True
        return False

    def delete(self, pin_id: str) -> bool:
        """Delete a pin and all of its links. Returns True if a row was removed."""
        # One writer: rowcount is only truthiness here, so check the row first
        # (flush: an add() queued just before must be visible). The two
        # deletes are independent and run in queue order.
        app_flush()
        found = self._conn.execute(
            f"SELECT 1 FROM {_PIN_TABLE} WHERE pin_id = ?", (pin_id,)
        ).fetchone() is not None
        app_write(self._conn, f"DELETE FROM {_PIN_TABLE} WHERE pin_id = ?", (pin_id,))
        app_write(
            self._conn,
            "DELETE FROM mycelium_pin_links "
            "WHERE (source_type='pin' AND source_id=?) "
            "OR (target_type='pin' AND target_id=?)",
            (pin_id, pin_id),
        )
        if found:
            self._notify_write()
            return True
        return False

    def restore(self, pin: Dict[str, Any], links: Sequence[Dict[str, Any]] = ()) -> bool:
        """Put a deleted pin back exactly (the undo of ``delete``): same id, stamps and link rows.
        ``pin`` is ``Pin.to_dict()``, ``links`` the rows ``delete`` removed. False when the id is taken."""
        app_flush()
        if self._conn.execute(
            f"SELECT 1 FROM {_PIN_TABLE} WHERE pin_id = ?", (pin["pin_id"],)
        ).fetchone() is not None:
            return False
        app_write(
            self._conn,
            f"INSERT INTO {_PIN_TABLE} ({_PIN_COLS}) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                pin["pin_id"], pin["title"], pin["pin_type"], pin["content"],
                json.dumps(list(pin["tags"])), json.dumps(list(pin["file_refs"])),
                json.dumps(list(pin["image_refs"])), json.dumps(list(pin["url_refs"])),
                pin["project_id"], pin["origin_id"], pin["created_at"], pin["updated_at"],
                1 if pin["is_permanent"] else 0,
            ),
        )
        for ln in links:
            app_write(
                self._conn,
                # OR IGNORE: idx_pin_links_unique - a link that is back already stays one row
                "INSERT OR IGNORE INTO mycelium_pin_links (link_id, source_type, source_id, target_type, "
                "target_id, relationship, weight, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (ln["link_id"], ln["source_type"], ln["source_id"], ln["target_type"],
                 ln["target_id"], ln["relationship"], ln["weight"], ln["created_at"]),
            )
        self._notify_write()
        return True

    def link(
        self,
        source_id: str,
        target_id: str,
        relationship: str = "related_to",
        source_type: str = "pin",
        target_type: str = "pin",
        weight: float = 1.0,
    ) -> int:
        """Link a pin to another pin/landmark/episode/node. Returns link_id.

        REQ-19 AC2b (T20): the relationship MUST be in ``LINK_VOCABULARY``.
        The schema column is free text — the vocabulary is enforced HERE, at
        the write boundary. An out-of-vocabulary predicate is LOGGED and
        DROPPED (returns 0), never written — a loud rejection, so a caller
        (e.g. DER link writing) can never silently poison the graph with an
        untyped edge. Canonical direction rules (ontology.md §3b) are the
        caller's contract; this method enforces membership only.
        """
        if relationship not in LINK_VOCABULARY:
            logger.warning(
                "[PinStore.link] REJECTED out-of-vocabulary predicate %r "
                "(%s -> %s, %s -> %s) — dropped, not written (REQ-19 AC2b)",
                relationship, source_type, source_id, target_type, target_id,
            )
            return 0
        now = time.time()
        # A link that exists is not written again (2026-11-22): the table held 56,325
        # rows for 301 distinct links (one DER link 9,029 times); weight is constant
        # and every reader reads DISTINCT, so a copy carried nothing. The check uses
        # idx_pin_links_source (source_type, source_id).
        _sql = ("INSERT INTO mycelium_pin_links "
                "(source_type, source_id, target_type, target_id, relationship, weight, created_at) "
                "SELECT ?, ?, ?, ?, ?, ?, ? WHERE NOT EXISTS (SELECT 1 FROM mycelium_pin_links "
                "WHERE source_type = ? AND source_id = ? AND target_type = ? AND target_id = ? "
                "AND relationship = ?)")
        _params = (source_type, source_id, target_type, target_id, relationship, weight, now,
                   source_type, source_id, target_type, target_id, relationship)
        if owns_store(self._conn):
            # One writer: queued; the row id is assigned on the writer thread.
            # Callers count links by truthiness, so a queued link reports 1.
            app_write(self._conn, _sql, _params)
            return 1
        cur = self._conn.execute(_sql, _params)
        self._conn.commit()
        if cur.rowcount:
            return int(cur.lastrowid or 0)
        row = self._conn.execute(
            "SELECT link_id FROM mycelium_pin_links WHERE source_type = ? AND source_id = ? "
            "AND target_type = ? AND target_id = ? AND relationship = ?",
            (source_type, source_id, target_type, target_id, relationship)).fetchone()
        return int(row[0]) if row else 0

    def remove_duplicate_links(self, dry_run: bool = True) -> dict:
        """One-off repair (2026-11-22): drop the copies ``link`` used to write. Keeps the
        NEWEST row of each (source_type, source_id, target_type, target_id, relationship)
        - recall orders by created_at DESC. Idempotent. Returns {rows, distinct, removed}."""
        rows = int(self._conn.execute("SELECT COUNT(*) FROM mycelium_pin_links").fetchone()[0])
        distinct = int(self._conn.execute(
            "SELECT COUNT(*) FROM (SELECT 1 FROM mycelium_pin_links GROUP BY source_type, "
            "source_id, target_type, target_id, relationship)").fetchone()[0])
        out = {"rows": rows, "distinct": distinct, "removed": rows - distinct}
        if dry_run:
            return out
        from backend.memory.db import PIN_LINKS_UNIQUE_INDEX_SQL

        _sql = ("DELETE FROM mycelium_pin_links WHERE link_id NOT IN (SELECT MAX(link_id) FROM "
                "mycelium_pin_links GROUP BY source_type, source_id, target_type, target_id, relationship)")
        # then the store refuses any later copy (the index the schema builds on a clean store)
        for sql in ((_sql,) if rows != distinct else ()) + (PIN_LINKS_UNIQUE_INDEX_SQL,):
            if owns_store(self._conn):
                app_write(self._conn, sql, ())
                app_flush(120.0)
            else:
                self._conn.execute(sql)
                self._conn.commit()
        out["unique_index"] = self._conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'index' AND name = 'idx_pin_links_unique'"
        ).fetchone() is not None
        return out

    def prune_node_links(self, cap: int) -> None:
        """Growth budget for DER structural links (source_type 'node'): keep the
        newest ``cap``, drop the oldest in one statement. Pins, landmarks and
        episodes are never touched. On the one writer when it owns the store."""
        _sql = ("DELETE FROM mycelium_pin_links WHERE link_id IN (SELECT link_id FROM "
                "mycelium_pin_links WHERE source_type = 'node' ORDER BY link_id LIMIT MAX(0, "
                "(SELECT COUNT(*) FROM mycelium_pin_links WHERE source_type = 'node') - ?))")
        if owns_store(self._conn):
            app_write(self._conn, _sql, (int(cap),))
            return
        self._conn.execute(_sql, (int(cap),))
        self._conn.commit()

    def checkpoint(
        self,
        file_path: str,
        offset: int,
        summary_md: str,
        content_snapshot: Optional[str] = None,
        project_id: Optional[str] = None,
    ) -> str:
        """
        Create a mid-file-write checkpoint pin.

        Writes pin_type='checkpoint' with:
          - title: 'checkpoint:<file_path>@<offset>'
          - content: markdown summary + optional fenced snapshot
          - file_refs: [file_path]
          - tags: ['checkpoint', 'auto']

        The next session can recover the in-progress write by emitting
        <recall pin file='<file_path>'/> — the decoder returns all checkpoints
        for that file in chronological order.
        """
        title = f"checkpoint:{file_path}@{offset}"
        body_parts = [f"**Checkpoint summary**\n\n{summary_md.strip()}"]
        if content_snapshot:
            # Truncate snapshots to keep the table light; the agent rarely needs
            # more than the tail to re-derive context.
            snip = content_snapshot[-2048:]
            body_parts.append(f"\n**Last bytes ({len(snip)} chars):**\n\n```\n{snip}\n```")
        content = "\n".join(body_parts)
        return self.add(
            title=title,
            content=content,
            pin_type="checkpoint",
            tags=["checkpoint", "auto"],
            file_refs=[file_path],
            project_id=project_id,
        )

    # ------------------------------------------------------------------
    # Read API
    # ------------------------------------------------------------------

    def get(self, pin_id: str) -> Optional[Pin]:
        app_flush()  # one writer: every read below sees the queued writes
        row = self._conn.execute(
            f"SELECT {_PIN_COLS} FROM {_PIN_TABLE} WHERE pin_id = ?", (pin_id,),
        ).fetchone()
        return _row_to_pin(row) if row else None

    def get_by_title(self, title: str) -> Optional[Pin]:
        """Exact-title lookup — used by <recall pin='Title'/> form."""
        app_flush()
        row = self._conn.execute(
            f"SELECT {_PIN_COLS} FROM {_PIN_TABLE} WHERE title = ? "
            "ORDER BY updated_at DESC LIMIT 1",
            (title,),
        ).fetchone()
        return _row_to_pin(row) if row else None

    def list(
        self,
        project_id: Optional[str] = None,
        pin_type: Optional[str] = None,
        limit: int = 50,
    ) -> List[Pin]:
        app_flush()
        clauses, vals = [], []
        if project_id is not None:
            clauses.append("project_id = ?")
            vals.append(project_id)
        if pin_type is not None:
            clauses.append("pin_type = ?")
            vals.append(pin_type)
        where = f" WHERE {' AND '.join(clauses)}" if clauses else ""
        vals.append(limit)
        rows = self._conn.execute(
            f"SELECT {_PIN_COLS} FROM {_PIN_TABLE}{where} "
            "ORDER BY updated_at DESC LIMIT ?",
            vals,
        ).fetchall()
        return [_row_to_pin(r) for r in rows]

    def list_checkpoints_for_file(self, file_path: str, limit: int = 20) -> List[Pin]:
        """Return all checkpoint pins for a given file path in chronological order."""
        app_flush()
        rows = self._conn.execute(
            f"SELECT {_PIN_COLS} FROM {_PIN_TABLE} "
            "WHERE pin_type = 'checkpoint' "
            "AND file_refs LIKE ? "
            "ORDER BY created_at ASC LIMIT ?",
            (f'%"{file_path}"%', limit),
        ).fetchall()
        return [_row_to_pin(r) for r in rows]

    def search(
        self,
        query: str,
        limit: int = 10,
        types: Optional[Sequence[str]] = None,
        project_id: Optional[str] = None,
        weights: Optional[Dict[str, float]] = None,
    ) -> List[Tuple[Pin, float]]:
        """
        Ranked search across pin title/content/tags/file_refs.

        Returns a list of (Pin, score) tuples ordered by descending score.
        Scoring weights are tunable; defaults from DEFAULT_SEARCH_WEIGHTS.
        Search is case-insensitive substring matching — fast on small/medium DBs,
        no FTS dependency. Upgrade to FTS5 only if pin counts exceed ~10k.
        """
        if not query:
            return []
        app_flush()
        q = query.lower().strip()
        active_weights = dict(self._weights)
        if weights:
            active_weights.update(weights)

        clauses, vals = [], []
        if types:
            placeholders = ",".join("?" * len(types))
            clauses.append(f"pin_type IN ({placeholders})")
            vals.extend(types)
        if project_id is not None:
            clauses.append("project_id = ?")
            vals.append(project_id)
        where = f" WHERE {' AND '.join(clauses)}" if clauses else ""

        rows = self._conn.execute(
            f"SELECT {_PIN_COLS} FROM {_PIN_TABLE}{where}", vals,
        ).fetchall()

        scored: List[Tuple[Pin, float]] = []
        for row in rows:
            pin = _row_to_pin(row)
            score = self._score_pin(pin, q, active_weights)
            if score > 0:
                scored.append((pin, score))

        scored.sort(key=lambda t: t[1], reverse=True)
        return scored[:limit]

    @staticmethod
    def _score_pin(pin: Pin, q_lower: str, weights: Dict[str, float]) -> float:
        score = 0.0
        if q_lower in pin.title.lower():
            score += weights.get("title", 0.0)
        if q_lower in (pin.content or "").lower():
            score += weights.get("content", 0.0)
        if any(q_lower in t.lower() for t in pin.tags):
            score += weights.get("tags", 0.0)
        if any(q_lower in f.lower() for f in pin.file_refs):
            score += weights.get("file_refs", 0.0)
        return score

    def linked(
        self,
        pin_id: str,
        relationship: Optional[str] = None,
        depth: int = 1,
    ) -> List[Pin]:
        """
        Return pins reachable from this pin via mycelium_pin_links.

        depth=1 returns direct neighbours; higher values traverse transitively.
        """
        app_flush()
        seen, frontier, results = {pin_id}, [pin_id], []
        for _ in range(max(1, depth)):
            if not frontier:
                break
            placeholders = ",".join("?" * len(frontier))
            clauses = [
                f"((source_type='pin' AND source_id IN ({placeholders})) "
                f"OR (target_type='pin' AND target_id IN ({placeholders})))",
            ]
            vals = list(frontier) + list(frontier)
            if relationship:
                clauses.append("relationship = ?")
                vals.append(relationship)
            link_rows = self._conn.execute(
                "SELECT source_id, target_id FROM mycelium_pin_links "
                f"WHERE {' AND '.join(clauses)}",
                vals,
            ).fetchall()
            next_frontier = []
            for src, tgt in link_rows:
                for cand in (src, tgt):
                    if cand not in seen:
                        seen.add(cand)
                        next_frontier.append(cand)
            for nid in next_frontier:
                pin = self.get(nid)
                if pin is not None:
                    results.append(pin)
            frontier = next_frontier
        return results

    # ------------------------------------------------------------------
    # Internals
    # ------------------------------------------------------------------

    def _notify_write(self) -> None:
        if self._on_write is not None:
            try:
                self._on_write()
            except Exception as exc:
                logger.debug("[PinStore] on_write callback failed: %s", exc)
