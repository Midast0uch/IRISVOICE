"""
Landmark system — crystallization, activation, conflict resolution, and lifecycle management.

A Landmark is a crystallized memory of a task pattern: a cluster of coordinate nodes + the
traversal sequence that produced a good outcome. Landmarks reduce context retrieval to a
single high-signal reference once a pattern recurs enough times.

Classes:
  Landmark             — dataclass: the in-memory representation of one landmark.
  LandmarkCondenser    — derives a Landmark from a completed session's node set.
  LandmarkIndex        — persistence, activation, nullification, conflict resolution,
                         and edge decay for the landmark graph.
"""

import hashlib
import itertools
import json
import logging
import struct
import time
import uuid
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, Iterable, List, Optional

from backend.memory.db import app_flush, app_write
from backend.utils import memory_live

from .store import CoordinateStore
from .spaces import (
    LANDMARK_MIN_SCORE,
    LANDMARK_PRUNE_THRESHOLD,
    PERMANENCE_THRESHOLD,
    CLUSTER_MAX_NODES,
)

logger = logging.getLogger(__name__)

# Landmark edge decay rates (Req 8.10)
_DECAY_PERMANENT: float = 0.002     # per day — very stable
_DECAY_NON_PERMANENT: float = 0.005  # per day — still consolidating

# The most landmarks one session ends up activating (their pairs: 15 edges).
_ACTIVATION_CAP: int = 6

# Trust-cap: fraction of cluster nodes from external/untrusted channels that
# blocks crystallisation (Req 15.12)
_TRUST_CAP_FRACTION: float = 0.30

# ── Landmark policy (spec research-memory-chain-browser D9; brief 7.9) ─────
# A landmark says a claim is TRUE; activation_count says how USEFUL its recall
# has been. Two numbers, never one. Tiers: candidate -> landmark -> stale |
# demoted. Only outside evidence promotes; the model's own claim never does.
# PROMOTE_MIN_EVIDENCE counts independent (kind, session) pairs; it is a start
# value to be set from the brief's section 9 measurements.
OUTSIDE_EVIDENCE = frozenset({"task_complete", "test_pass", "user_confirm", "recurrence"})
PROMOTE_MIN_EVIDENCE = 2
_POLICY_COLUMNS = (
    ("tier", "TEXT DEFAULT 'candidate'"),
    ("evidence", "TEXT DEFAULT '[]'"),
    ("depends_on", "TEXT DEFAULT '[]'"),
    ("falsify_if", "TEXT"),
    ("last_verified", "REAL"),
    ("contradictions", "INTEGER DEFAULT 0"),
    # W4 (memory cortex, owner 2026-11-23): what the turn that taught the claim FOUND, kept at birth (JSON: turn,
    # conversation, tools, result) - measured: 387 of 389 claims' source chats were gone, so a card that read
    # the chat said nothing
    ("finding", "TEXT"),
)


def ensure_landmark_policy_columns(conn) -> None:
    """Idempotent ALTER for live stores. On first add, the permanent bootstrap
    landmarks (seeded from build-verified, test-backed landmarks) become tier
    'landmark'; every other existing row stays a candidate."""
    cols = {r[1] for r in conn.execute("PRAGMA table_info(mycelium_landmarks)")}
    if not cols:
        return
    missing = [(n, d) for n, d in _POLICY_COLUMNS if n not in cols]
    if not missing:
        # Nothing to do - and no commit: this runs on a connection shared
        # across threads, where a stray commit would land another writer's
        # half-done transaction.
        return
    added_tier = False
    for name, decl in missing:
        conn.execute(f"ALTER TABLE mycelium_landmarks ADD COLUMN {name} {decl}")
        added_tier = added_tier or name == "tier"
    if added_tier:
        # The ALTERs above are direct DDL (autocommitted); the backfill after
        # them is a plain data write, so it goes through the one writer.
        app_write(
            conn,
            "UPDATE mycelium_landmarks SET tier = 'landmark', evidence = ? "
            "WHERE is_permanent = 1 AND task_class = 'bootstrap'",
            (json.dumps([{"kind": "test_pass", "ref": "bootstrap build graph",
                          "session": "bootstrap", "at": time.time()}]),),
        )
        logger.info("[landmark] policy columns added; bootstrap landmarks -> tier landmark")
    conn.commit()


_EVENT_IDS_MAX = 20     # landmark ids typed per call (a sweep is bounded; the count is kept)

# The typed tier changes -> the live tap's kind and the tier it lands on (dissolved: none, absorbed).
_LANDMARK_KIND = {"LANDMARK_PROMOTED": "promoted", "LANDMARK_STALE": "stale",
                  "LANDMARK_DEMOTED": "demoted", "LANDMARK_DISSOLVED": "dissolved"}
_LANDMARK_TIER = {"promoted": "landmark", "stale": "stale", "demoted": "demoted"}


def _emit_landmark_event(conn, label: str, landmark_ids: List[str], *, evidence: str = "none",
                         evidence_kind: str = "", thread_id: Optional[str] = None,
                         payload: Optional[dict] = None, id_key: str = "landmark") -> None:
    """Type a tier change as LANDMARK_PROMOTED / _STALE / _DEMOTED (memory family).
    The Kyudo integrity pass (integrity.py) reuses it for LANDMARK_DISSOLVED /
    LANDMARK_MERGED / MEMORY_PRUNED; ``id_key`` names what the ids are.

    Written on the SAME connection inside the caller's open transaction (the caller
    commits): no second writer, no lock wait. No chain reference row - the landmark
    row is the durable record. ``evidence_kind`` is a policy kind (task_complete, test_pass,
    user_confirm, recurrence), mapped into the alphabet. Never raises: a tier change never
    fails on typing."""
    try:
        from backend.memory import memory_events as me

        if evidence_kind:
            evidence = me._EVIDENCE_OF.get(evidence_kind, "none")

        from backend.utils.durability_queue import lane

        ids = list(landmark_ids[:_EVENT_IDS_MAX])
        total = len(landmark_ids)

        # Live tap (utils/memory_live): the caller's tier UPDATE is written, so the surface may
        # hear of it. A merge is tapped where it is written (profile._persist_merge: it knows the
        # survivor), not here.
        kind = _LANDMARK_KIND.get(label)
        if kind:
            for lid in ids:
                memory_live.landmark_update(lid, kind, tier=_LANDMARK_TIER.get(kind))

        def _write(commit: bool) -> None:
            me.ensure_schema(conn)
            for lid in ids:
                me.emit_event(conn, label=label, evidence=evidence, thread_id=thread_id,
                              payload={id_key: lid, "total": total, **(payload or {})},
                              commit=commit, chain=False)

        # ONE writer per resource (CLAUDE.md lanes): on the memory_events lane the
        # event joins the caller's transaction; from any other thread it is handed
        # to that lane, so it never races the lane on the shared connection.
        if lane("memory_events").in_worker():
            _write(False)
        else:
            lane("memory_events").submit(f"landmark_event:{label}", _write, True)
    except Exception as exc:  # noqa: BLE001
        logger.debug("[landmark] %s event skipped: %s", label, exc)


def _independent(evidence: List[dict]) -> int:
    return len({(e.get("kind"), e.get("session")) for e in evidence
                if e.get("kind") in OUTSIDE_EVIDENCE})


def add_landmark_evidence(conn, landmark_id: str, kind: str, ref: str = "",
                          session: str = "") -> Optional[str]:
    """Record one piece of evidence and re-derive the tier. Returns the tier.

    A kind outside OUTSIDE_EVIDENCE (e.g. the model's own claim) is refused.
    A stale landmark returns to 'landmark' on new evidence; a demoted one stays
    demoted (its history is the point) - a new crystallization starts fresh.
    """
    if kind not in OUTSIDE_EVIDENCE:
        logger.info("[landmark] evidence refused kind=%s landmark=%s (not outside evidence)",
                    kind, landmark_id)
        return None
    ensure_landmark_policy_columns(conn)
    # One writer: evidence is appended in Python (the tier derives from the list),
    # so earlier queued evidence writes must be on disk before this read.
    app_flush()
    row = conn.execute(
        "SELECT tier, evidence FROM mycelium_landmarks WHERE landmark_id = ?", (landmark_id,)
    ).fetchone()
    if row is None:
        return None
    tier, raw = row[0] or "candidate", row[1]
    try:
        evidence = list(json.loads(raw or "[]"))
    except Exception:  # noqa: BLE001
        evidence = []
    evidence.append({"kind": kind, "ref": ref[:200], "session": session, "at": time.time()})
    new_tier = tier
    if tier == "stale":
        new_tier = "landmark"
    elif tier == "candidate" and _independent(evidence) >= PROMOTE_MIN_EVIDENCE:
        new_tier = "landmark"
    app_write(
        conn,
        "UPDATE mycelium_landmarks SET evidence = ?, tier = ?, last_verified = ? WHERE landmark_id = ?",
        (json.dumps(evidence[-50:]), new_tier, time.time(), landmark_id),
    )
    if new_tier != tier:
        logger.info("[landmark] counter promoted landmark=%s %s -> %s", landmark_id, tier, new_tier)
        _emit_landmark_event(conn, "LANDMARK_PROMOTED", [landmark_id], evidence_kind=kind,
                             thread_id=session or None,
                             payload={"from": tier, "to": new_tier, "kind": kind})
    return new_tier


def contradict_landmark(conn, landmark_id: str, reason: str) -> Optional[str]:
    """ONE contradiction of ONE live landmark (the user says it is wrong). contradictions + 1;
    a proven ('landmark') or stale claim drops to 'candidate' - it is learning again, and
    Kyudo (integrity.py) no longer counts it proven. A candidate or demoted claim keeps its
    tier. The reason joins falsify_if the way demote_landmarks_for_thread writes it. The
    caller types the event (the correction is the event). Returns the new tier, None when
    the landmark is unknown or absorbed."""
    ensure_landmark_policy_columns(conn)
    app_write(
        conn,
        "UPDATE mycelium_landmarks SET contradictions = COALESCE(contradictions, 0) + 1, "
        "tier = CASE WHEN COALESCE(tier, 'candidate') IN ('landmark', 'stale') THEN 'candidate' "
        "ELSE COALESCE(tier, 'candidate') END, "
        "falsify_if = COALESCE(falsify_if, '') || ? WHERE landmark_id = ? AND absorbed IS NULL",
        (f" | contradicted: {reason[:120]}", landmark_id),
    )
    app_flush()
    row = conn.execute(
        "SELECT tier FROM mycelium_landmarks WHERE landmark_id = ? AND absorbed IS NULL", (landmark_id,)
    ).fetchone()
    if row is None:
        return None
    tier = row[0] or "candidate"
    logger.info("[landmark] user contradiction landmark=%s tier=%s", landmark_id, tier)
    memory_live.landmark_update(landmark_id, "demoted", tier=tier)
    return tier


def mark_landmarks_stale_by_dependency(conn, path: str) -> int:
    """A changed dependency: a 'landmark' becomes 'stale' (flagged, re-checked)."""
    ensure_landmark_policy_columns(conn)
    like = "%" + json.dumps(path)[1:-1] + "%"
    # One writer: the UPDATE is queued, so count the rows it will change first
    # (the memory_events lane is the only writer of these rows; flush makes the count exact).
    app_flush()
    ids = [r[0] for r in conn.execute(
        "SELECT landmark_id FROM mycelium_landmarks WHERE tier = 'landmark' AND depends_on LIKE ?",
        (like,),
    ).fetchall()]
    n = len(ids)
    if n:
        app_write(
            conn,
            "UPDATE mycelium_landmarks SET tier = 'stale' WHERE tier = 'landmark' AND depends_on LIKE ?",
            (like,),
        )
        _emit_landmark_event(conn, "LANDMARK_STALE", ids, payload={"path": path[:200]})
    return n


def demote_landmarks_for_thread(conn, thread_id: Optional[str], reason: str) -> int:
    """A contradicting failure demotes the landmarks that session produced."""
    if not thread_id:
        return 0
    ensure_landmark_policy_columns(conn)
    # One writer: count first (the UPDATE is queued); the memory_events lane is
    # the only writer of these rows and the flush makes the count exact.
    app_flush()
    ids = [r[0] for r in conn.execute(
        "SELECT landmark_id FROM mycelium_landmarks WHERE conversation_ref = ? "
        "AND tier IN ('candidate', 'landmark', 'stale')", (thread_id,),
    ).fetchall()]
    n = len(ids)
    if n:
        app_write(
            conn,
            "UPDATE mycelium_landmarks SET tier = 'demoted', contradictions = contradictions + 1, "
            "falsify_if = COALESCE(falsify_if, '') || ? WHERE conversation_ref = ? "
            "AND tier IN ('candidate', 'landmark', 'stale')",
            (f" | contradicted: {reason[:120]}", thread_id),
        )
        logger.info("[landmark] counter demoted n=%d thread=%s reason=%s", n, thread_id, reason[:80])
        # A contradicting failure is the system's own observation: evidence verifier.
        _emit_landmark_event(conn, "LANDMARK_DEMOTED", ids, evidence="verifier",
                             thread_id=thread_id, payload={"reason": reason[:120]})
    return n


def set_landmark_falsification(conn, landmark_id: str, depends_on: List[str],
                               verified_steps: List[str]) -> None:
    """Event-level credit: the route is the session's VERIFIED step events, and
    what it depends on is what those events touched."""
    ensure_landmark_policy_columns(conn)
    falsify = ("a dependency changes (" + ", ".join(d[:60] for d in depends_on[:5]) + ")"
               if depends_on else None)
    app_write(
        conn,
        "UPDATE mycelium_landmarks SET depends_on = ?, falsify_if = COALESCE(?, falsify_if), "
        "traversal_sequence = CASE WHEN ? != '[]' THEN ? ELSE traversal_sequence END "
        "WHERE landmark_id = ?",
        (json.dumps(depends_on[:50]), falsify, json.dumps(verified_steps[:50]),
         json.dumps(verified_steps[:50]), landmark_id),
    )


# Source priority for conflict resolution: higher index = higher authority
_SOURCE_PRIORITY: Dict[str, int] = {
    "statement": 0,
    "hardware": 1,
    "behavioral": 2,
}


def _short_uuid() -> str:
    """12-character UUID prefix for landmark IDs."""
    return uuid.uuid4().hex[:12]


# ---------------------------------------------------------------------------
# Landmark dataclass
# ---------------------------------------------------------------------------

@dataclass
class Landmark:
    """
    In-memory representation of a crystallized task pattern (Req 8.1).

    `coordinate_cluster` is a list of dicts, each with keys:
        node_id, space_id, coordinates (List[float]), confidence, access_count.
    """

    landmark_id: str
    label: Optional[str]
    task_class: str
    coordinate_cluster: List[Dict[str, Any]]
    traversal_sequence: List[str]   # ordered list of node_ids from the traversal
    cumulative_score: float
    micro_abstract: Optional[bytes]
    micro_abstract_text: Optional[str]
    activation_count: int
    is_permanent: bool
    conversation_ref: Optional[str]
    created_at: float
    last_activated: Optional[float]

    # ------------------------------------------------------------------
    # Public accessors
    # ------------------------------------------------------------------

    def to_context_string(self) -> str:
        """
        Compact single-line summary for context injection (≤ 50 tokens) (Req 8.2).

        Format:  LANDMARK: class:{task_class} score:{score:.2f} nodes:{n} act:{activation_count}
        """
        n = len(self.coordinate_cluster)
        return (
            f"LANDMARK: class:{self.task_class} "
            f"score:{self.cumulative_score:.2f} "
            f"nodes:{n} "
            f"act:{self.activation_count}"
        )

    def to_remote(self) -> dict:
        """
        Serialise the landmark for transmission to a remote/sub-agent worker (Req 8.3).

        # Privacy contract: remote workers get coordinate structure only,
        # never labels, micro_abstract_text, or conversation_ref.
        """
        return {
            "landmark_id": self.landmark_id,
            "task_class": self.task_class,
            "coordinate_cluster": [
                {k: v for k, v in node.items() if k not in ("label",)}
                for node in self.coordinate_cluster
            ],
            "traversal_sequence": self.traversal_sequence,
            "cumulative_score": self.cumulative_score,
            "activation_count": self.activation_count,
            "is_permanent": self.is_permanent,
        }


# ---------------------------------------------------------------------------
# LandmarkCondenser
# ---------------------------------------------------------------------------

class LandmarkCondenser:
    """
    Derives a Landmark from the current session's traversed node set (Req 8.4–8.7).

    Called at the end of a session once a path outcome has been recorded.
    Returns None when the outcome or score does not meet the threshold.
    """

    def __init__(
        self,
        store: CoordinateStore,
        tokenizer: Any = None,
    ) -> None:
        """
        Args:
            store:     CoordinateStore for reading nodes.
            tokenizer: Optional tokenizer for micro_abstract encoding.
                       Must expose `tokenizer.encode(text) -> List[int]`.
        """
        self._store = store
        self._tokenizer = tokenizer

    def condense(
        self,
        session_id: str,
        cumulative_score: float,
        outcome: str,
        task_entry_label: Optional[str],
        source_channel: Optional[str] = None,
        region: Optional[Iterable[str]] = None,
    ) -> Optional["Landmark"]:
        """
        Attempt to crystallise a Landmark from the current session (Req 8.4–8.7).

        REQ-19 vocabulary: this is LANDMARK CRYSTALLIZATION — a permanent
        landmark bridge (Landmark.condense). It is NOT Node Condense
        (scorer.condense, the mycelium merge mechanism), NOT DER "COMPRESS" (a
        physics recommendation code, int 1, agent_kernel.py), NOT DCP message
        pruning, and NOT mcm_compress (external build tooling). See the REQ-19
        vocabulary table in docs/specs/long-horizon-der-execution/design.md.

        Returns None when:
          - cumulative_score < LANDMARK_MIN_SCORE (0.45) (Req 8.5)
          - outcome == "miss" (Req 8.5)
          - > 30% of cluster nodes are EXTERNAL/UNTRUSTED (Req 15.12)

        Args:
            session_id:       Current session ID.
            cumulative_score: Cumulative path score from the traversal.
            outcome:          "hit", "partial", or "miss".
            task_entry_label: Short task description (used for task_class and label).
            source_channel:   Optional source channel level for trust cap check.
            region:           The node ids the session walked or wrote. When given, the
                              cluster is drawn from them. Without it the cluster is the
                              top nodes of the WHOLE graph by access_count - the same
                              few always-present nodes for every session, which is why
                              91 live landmarks shared 7 clusters (2026-10-19).

        Returns:
            A new Landmark, or None if threshold/trust checks fail.
        """
        if cumulative_score < LANDMARK_MIN_SCORE or outcome == "miss":
            return None

        # Collect all traversed nodes for this session from every space
        candidate_nodes = []
        for space_id in self._store.spaces.ids:
            candidate_nodes.extend(self._store.get_nodes_by_space(space_id))

        region_ids = set(region) if region else set()
        if region_ids:
            candidate_nodes = [n for n in candidate_nodes if n.node_id in region_ids]
            if not candidate_nodes:
                logger.debug("[landmark] condense: session %s region holds no live node", session_id)

        if not candidate_nodes:
            return None

        # Sort by access_count DESC and take top CLUSTER_MAX_NODES (6)
        cluster_nodes = sorted(
            candidate_nodes, key=lambda n: n.access_count, reverse=True
        )[:CLUSTER_MAX_NODES]

        # Trust cap: Req 15.12 — if > 30% of cluster nodes are from EXTERNAL/UNTRUSTED channels.
        # Each node now records its channel (store.upsert_node), so the cap is
        # measured on the cluster itself on every condense; the session channel
        # still counts when a caller passes one. (It ran only when a caller
        # passed source_channel, and none did - the cap never ran.)
        untrusted_fraction = self._cluster_untrusted_fraction(cluster_nodes)
        if source_channel is not None:
            untrusted_fraction = max(
                untrusted_fraction,
                self._compute_untrusted_fraction(cluster_nodes, source_channel),
            )
        if untrusted_fraction > _TRUST_CAP_FRACTION:
            logger.debug(
                "[landmark] condense: rejected (%.1f%% untrusted > %.0f%% cap)",
                untrusted_fraction * 100,
                _TRUST_CAP_FRACTION * 100,
            )
            return None

        # Build coordinate_cluster dicts
        coordinate_cluster = [
            {
                "node_id": n.node_id,
                "space_id": n.space_id,
                "coordinates": n.coordinates,
                "confidence": n.confidence,
                "access_count": n.access_count,
            }
            for n in cluster_nodes
        ]

        # Derive task_class fingerprint from entry label and cluster
        task_class = self._make_task_class(task_entry_label, coordinate_cluster)

        # Encode micro_abstract if tokenizer available
        micro_abstract: Optional[bytes] = None
        micro_abstract_text: Optional[str] = None

        if self._tokenizer is not None and task_entry_label:
            abstract_text = task_entry_label[:200]  # safety cap on input
            micro_abstract_text = abstract_text
            try:
                token_ids = self._tokenizer.encode(abstract_text)[:30]  # cap 30 tokens
                micro_abstract = struct.pack(f">{len(token_ids)}i", *token_ids)
            except Exception as exc:  # noqa: BLE001
                logger.debug("[landmark] micro_abstract encoding failed: %s", exc)

        traversal_sequence = [n.node_id for n in cluster_nodes]

        return Landmark(
            landmark_id=_short_uuid(),
            label=task_entry_label,
            task_class=task_class,
            coordinate_cluster=coordinate_cluster,
            traversal_sequence=traversal_sequence,
            cumulative_score=cumulative_score,
            micro_abstract=micro_abstract,
            micro_abstract_text=micro_abstract_text,
            activation_count=0,
            is_permanent=False,
            conversation_ref=session_id,
            created_at=time.time(),
            last_activated=None,
        )

    # ------------------------------------------------------------------
    # Private helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _make_task_class(
        task_entry_label: Optional[str],
        cluster: List[Dict],
    ) -> str:
        """
        Derive a short, stable task_class string from the label and cluster shape.

        Uses the label directly when short; falls back to the dominant space name.
        """
        if task_entry_label and len(task_entry_label) <= 32:
            return task_entry_label.lower().replace(" ", "_")[:32]

        # Fallback: dominant space in the cluster
        if cluster:
            spaces = [d.get("space_id", "") for d in cluster]
            dominant = max(set(spaces), key=spaces.count)
            label_slug = ""
            if task_entry_label:
                # Use MD5 prefix as a short disambiguator
                digest = hashlib.md5(task_entry_label.encode("utf-8")).hexdigest()[:6]
                label_slug = f"_{digest}"
            return f"{dominant}_task{label_slug}"

        return "unknown_task"

    def _cluster_untrusted_fraction(self, cluster_nodes: list) -> float:
        """Fraction of the cluster's nodes whose recorded channel is EXTERNAL
        or UNTRUSTED (HyphaChannel <= 1). A node with no recorded channel is a
        legacy internal node (decay.LEGACY_CHANNEL). One query."""
        ids = [n.node_id for n in cluster_nodes]
        if not ids or not getattr(self._store, "_records_channel", False):
            return 0.0
        rows = self._store._conn.execute(
            f"SELECT source_channel FROM mycelium_nodes "
            f"WHERE node_id IN ({','.join('?' * len(ids))})",
            ids,
        ).fetchall()
        low = sum(1 for (ch,) in rows if ch is not None and ch <= 1)
        return low / len(ids)

    @staticmethod
    def _compute_untrusted_fraction(cluster_nodes: list, source_channel: str) -> float:
        """
        Estimate the fraction of cluster nodes that are EXTERNAL/UNTRUSTED.

        Lazy-imports HyphaChannel from kyudo.py to avoid circular imports.
        Returns 0.0 (safe) if kyudo is not available yet.
        """
        try:
            from .kyudo import HyphaChannel  # noqa: PLC0415
            untrusted_levels = {
                HyphaChannel.EXTERNAL,
                HyphaChannel.UNTRUSTED,
            }
            # source_channel is a single string — check if it maps to an untrusted level
            try:
                channel_level = HyphaChannel(source_channel)
                if channel_level in untrusted_levels:
                    # If the whole session is from an untrusted channel, all nodes count
                    return 1.0
            except (ValueError, KeyError):
                pass
            return 0.0
        except ImportError:
            return 0.0


# ---------------------------------------------------------------------------
# LandmarkIndex
# ---------------------------------------------------------------------------

class LandmarkIndex:
    """
    Persistence, activation, conflict resolution, and edge decay for the landmark graph (Req 9.1–9.10).
    """

    def __init__(self, conn: "sqlcipher3.Connection") -> None:
        self._conn = conn
        self.activation_observer: Optional[Callable[[str, int], None]] = None

    # ------------------------------------------------------------------
    # Persistence
    # ------------------------------------------------------------------

    def save_finding(self, landmark_id: str, finding: Optional[str], only_if_empty: bool = False) -> None:
        """W4: keep what the teaching turn found on the claim (a JSON string; None = nothing). Never raises: a claim
        without its finding still stands. `only_if_empty`: a merge survivor keeps a finding it already has."""
        if not finding:
            return
        try:
            if "finding" not in {r[1] for r in self._conn.execute("PRAGMA table_info(mycelium_landmarks)")}:
                return
            app_write(self._conn,
                      "UPDATE mycelium_landmarks SET finding = ? WHERE landmark_id = ?" + (" AND finding IS NULL" if only_if_empty else ""),
                      (finding, landmark_id))
        except Exception as exc:  # noqa: BLE001 - the claim stands without it
            logger.warning("[landmark] finding not kept landmark=%s: %s", landmark_id, exc)

    def save(self, landmark: Landmark) -> None:
        """
        Persist a Landmark to `mycelium_landmarks` (Req 9.1).

        After writing, auto-connect to existing non-absorbed landmarks whose
        coordinate cluster overlaps ≥ 30% with this one (Req 9.2).
        Landmark edges are written at initial score 0.4.
        """
        app_write(
            self._conn,
            """
            INSERT OR IGNORE INTO mycelium_landmarks
                (landmark_id, label, task_class, coordinate_cluster, traversal_sequence,
                 cumulative_score, micro_abstract, micro_abstract_text, activation_count,
                 is_permanent, conversation_ref, absorbed, created_at, last_activated)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, NULL, ?, NULL)
            """,
            (
                landmark.landmark_id,
                landmark.label,
                landmark.task_class,
                json.dumps(landmark.coordinate_cluster),
                json.dumps(landmark.traversal_sequence),
                landmark.cumulative_score,
                landmark.micro_abstract,
                landmark.micro_abstract_text,
                landmark.activation_count,
                1 if landmark.is_permanent else 0,
                landmark.conversation_ref,
                landmark.created_at,
            ),
        )
        # Live tap (MEMORY-UX-PLAN 6.3 "a claim crystallizes = assembly"): the surface hears of a NEW claim.
        memory_live.landmark_update(landmark.landmark_id, "crystallized", tier="candidate")

        # Auto-connect to similar existing landmarks
        self._auto_connect(landmark)

        # Sector membership (MEMORY-INTERFACE Part II 5.1, SHADOW: nothing reads it).
        try:
            from .sectors import assign_landmark_sectors

            assign_landmark_sectors(self._conn, landmark.landmark_id, landmark.label,
                                    landmark.coordinate_cluster)
        except Exception as exc:  # noqa: BLE001 - shadow data never blocks a landmark
            logger.warning("[landmark] counter sector_assign_failed landmark=%s: %s",
                           landmark.landmark_id, exc)

    def _auto_connect(self, landmark: Landmark) -> None:
        """Write landmark edges to all existing non-absorbed landmarks with overlap ≥ 0.30."""
        # One writer: landmarks saved just before this one are still queued.
        app_flush()
        cursor = self._conn.execute(
            """
            SELECT landmark_id, coordinate_cluster
            FROM mycelium_landmarks
            WHERE absorbed IS NULL AND landmark_id != ?
            """,
            (landmark.landmark_id,),
        )
        rows = cursor.fetchall()

        ids_new = {d["node_id"] for d in landmark.coordinate_cluster if "node_id" in d}

        for other_id, other_cluster_json in rows:
            try:
                other_cluster = json.loads(other_cluster_json)
            except (json.JSONDecodeError, TypeError):
                continue

            ids_other = {d.get("node_id") for d in other_cluster if "node_id" in d}
            overlap = _jaccard(ids_new, ids_other)
            if overlap >= 0.30:
                self._upsert_landmark_edge(
                    landmark.landmark_id, other_id, "similarity", 0.4
                )

    def _upsert_landmark_edge(
        self,
        from_id: str,
        to_id: str,
        edge_type: str,
        initial_score: float,
    ) -> None:
        """Insert a landmark edge, ignoring duplicate pairs."""
        edge_id = _short_uuid()
        now = time.time()
        app_write(
            self._conn,
            """
            INSERT OR IGNORE INTO mycelium_landmark_edges
                (edge_id, from_landmark_id, to_landmark_id, score, edge_type,
                 traversal_count, hit_count, miss_count, created_at, last_traversed)
            VALUES (?, ?, ?, ?, ?, 0, 0, 0, ?, NULL)
            """,
            (edge_id, from_id, to_id, initial_score, edge_type, now),
        )

    # ------------------------------------------------------------------
    # Activation
    # ------------------------------------------------------------------

    def activate(self, landmark_id: str) -> None:
        """
        Increment activation_count, update last_activated (Req 9.3).

        When activation_count reaches PERMANENCE_THRESHOLD (8), promote the landmark
        to is_permanent=1 and set confidence=1.0 on all constituent nodes.
        """
        now = time.time()

        # One writer: earlier queued activations must be on disk before this read
        # (new_count decides the one-time node promotion below).
        app_flush()
        # Fetch current state
        cursor = self._conn.execute(
            "SELECT activation_count, coordinate_cluster FROM mycelium_landmarks WHERE landmark_id = ?",
            (landmark_id,),
        )
        row = cursor.fetchone()
        if row is None:
            return

        new_count = row[0] + 1
        coordinate_cluster = row[1]

        # Usefulness (activations) alone never makes a claim permanent: the
        # landmark must also be TRUE by outside evidence (tier 'landmark').
        try:
            ensure_landmark_policy_columns(self._conn)
            _tier = (self._conn.execute(
                "SELECT tier FROM mycelium_landmarks WHERE landmark_id = ?", (landmark_id,)
            ).fetchone() or ("candidate",))[0] or "candidate"
        except Exception:  # noqa: BLE001
            _tier = "candidate"
        if _tier == "stale":
            logger.info("[landmark] counter stale_used landmark=%s", landmark_id)
        is_permanent = 1 if (new_count >= PERMANENCE_THRESHOLD and _tier == "landmark") else 0

        # The count and the permanence flag are computed in SQL, on the writer
        # thread, so queued activations never overwrite each other's count.
        app_write(
            self._conn,
            """
            UPDATE mycelium_landmarks
            SET activation_count = activation_count + 1, last_activated = ?,
                is_permanent = CASE WHEN activation_count + 1 >= ?
                                     AND COALESCE(tier, 'candidate') = 'landmark'
                                    THEN 1 ELSE 0 END
            WHERE landmark_id = ?
            """,
            (now, PERMANENCE_THRESHOLD, landmark_id),
        )

        # Live tap (utils/memory_live): the activation is written. Never raises.
        memory_live.landmark_update(landmark_id, "activated", activation_count=new_count, tier=_tier)

        # Kyudo SHADOW signal (logged, never counted): set by MyceliumInterface.
        if self.activation_observer is not None:
            self.activation_observer(landmark_id, new_count)

        # Promote constituent nodes to confidence=1.0 on permanence
        if is_permanent and new_count == PERMANENCE_THRESHOLD:
            try:
                cluster = json.loads(coordinate_cluster)
                for node_entry in cluster:
                    node_id = node_entry.get("node_id")
                    if node_id:
                        app_write(
                            self._conn,
                            "UPDATE mycelium_nodes SET confidence = 1.0 WHERE node_id = ?",
                            (node_id,),
                        )
            except (json.JSONDecodeError, TypeError):
                pass

    # ------------------------------------------------------------------
    # Growth: landmarks that are USED together learn that they go together
    # ------------------------------------------------------------------

    def landmarks_in_region(self, region, limit: int = _ACTIVATION_CAP) -> List[str]:
        """
        The landmarks a session's region overlaps: non-absorbed landmarks with
        at least one region node id in their coordinate cluster, the ``limit``
        largest overlaps first. Equal overlaps go to the MORE SPECIFIC landmark
        (overlap / cluster size: a 2-node cluster that the region covers beats a
        6-node cluster it touches once), then the higher cumulative_score, then
        landmark_id so the pick is stable.
        """
        if not region:
            return []
        ranked = []
        for landmark_id, cluster_json, score in self._conn.execute(
            "SELECT landmark_id, coordinate_cluster, cumulative_score FROM mycelium_landmarks "
            "WHERE absorbed IS NULL"
        ):
            try:
                cluster = json.loads(cluster_json)
            except (json.JSONDecodeError, TypeError):
                continue
            if not isinstance(cluster, list):   # bootstrap landmarks hold a dict
                continue
            ids = {d.get("node_id") for d in cluster if isinstance(d, dict)}
            overlap = len(ids & region)
            if overlap:
                ranked.append((-overlap, -overlap / len(ids), -(score or 0.0), landmark_id))
        ranked.sort()
        return [row[-1] for row in ranked[:limit]]

    def record_co_activation(self, landmark_ids: List[str], outcome: str) -> int:
        """
        Apply ONE outcome observation to the edge of every pair among
        ``landmark_ids`` - the growth half of the law apply_landmark_decay
        already follows (decay.py; EdgeScorer.record_outcome):
        score += delta * a(n), n = traversal_count BEFORE the observation,
        clamped to [0, 1]; traversal_count + 1; hit_count (a gain) or
        miss_count (a loss) + 1; last_traversed = now. A pair with no edge
        gets one first (INSERT OR IGNORE at the initial score, as _auto_connect
        does). An edge keeps the direction it was stored with; either
        direction counts as the pair's edge. An unknown outcome is ignored.

        Returns the number of edges observed.
        """
        from .decay import evidence_weight  # noqa: PLC0415
        from .scorer import _OUTCOME_DELTAS  # noqa: PLC0415

        base = _OUTCOME_DELTAS.get(outcome, 0.0)
        ids = list(dict.fromkeys(landmark_ids))
        if base == 0.0 or len(ids) < 2:
            return 0
        # One writer: queued edge writes must be on disk before this read.
        app_flush()
        now = time.time()
        observed = 0
        for a, b in itertools.combinations(ids, 2):
            rows = self._conn.execute(
                "SELECT edge_id, traversal_count FROM mycelium_landmark_edges "
                "WHERE (from_landmark_id = ? AND to_landmark_id = ?) "
                "   OR (from_landmark_id = ? AND to_landmark_id = ?)",
                (a, b, b, a),
            ).fetchall()
            if not rows:
                self._upsert_landmark_edge(a, b, "co_activation", 0.4)
                rows = [(None, 0)]
            for edge_id, traversals in rows:
                delta = base * evidence_weight(traversals)
                where, args = (
                    ("edge_id = ?", (edge_id,)) if edge_id
                    else ("from_landmark_id = ? AND to_landmark_id = ?", (a, b))
                )
                app_write(
                    self._conn,
                    "UPDATE mycelium_landmark_edges SET "
                    "score = MAX(0.0, MIN(1.0, score + ?)), "
                    "traversal_count = COALESCE(traversal_count, 0) + 1, "
                    "hit_count = COALESCE(hit_count, 0) + ?, "
                    "miss_count = COALESCE(miss_count, 0) + ?, "
                    f"last_traversed = ? WHERE {where}",
                    (delta, int(base > 0), int(base < 0), now) + args,
                )
                observed += 1
        return observed

    def observe_region(self, region, outcome: str) -> List[str]:
        """
        A session ended with ``outcome`` having walked/written ``region``: the
        landmarks it overlaps were USED. Activate each (at most
        _ACTIVATION_CAP), then observe the outcome on the edges among them.
        Returns the activated landmark ids.
        """
        ids = self.landmarks_in_region(set(region))
        for landmark_id in ids:
            self.activate(landmark_id)
        self.record_co_activation(ids, outcome)
        return ids

    # ------------------------------------------------------------------
    # Nullification
    # ------------------------------------------------------------------

    def nullify_conversation(self, session_id: str) -> None:
        """
        Clear conversation_ref for all landmarks referencing session_id (Req 9.4).

        Does NOT delete landmarks — the coordinate structure is retained for future
        navigation even after the conversation context has expired.
        """
        app_write(
            self._conn,
            "UPDATE mycelium_landmarks SET conversation_ref = NULL WHERE conversation_ref = ?",
            (session_id,),
        )

    # ------------------------------------------------------------------
    # Conflict resolution
    # ------------------------------------------------------------------

    def resolve_conflict(
        self,
        space_id: str,
        axis: str,
        value_a: float,
        source_a: str,
        value_b: float,
        source_b: str,
    ) -> float:
        """
        Resolve a conflicting coordinate value from two sources (Req 9.5–9.7).

        Decision order:
          1. Source with higher cumulative landmark evidence wins.
          2. Tie-break: behavioural > hardware > statement (priority order).
          3. Fallback: average of both values.

        The conflict and its resolution are logged to `mycelium_conflicts`.

        Args:
            space_id:  The coordinate space where the conflict was detected.
            axis:      The axis name within that space.
            value_a:   Value from source_a.
            source_a:  Source identifier (e.g. "behavioral", "hardware", "statement").
            value_b:   Value from source_b.
            source_b:  Source identifier for value_b.

        Returns:
            The resolved float value.
        """
        score_a = self._landmark_evidence_score(source_a)
        score_b = self._landmark_evidence_score(source_b)

        if score_a > score_b:
            resolved = value_a
            basis = f"evidence:{source_a}>{source_b}"
        elif score_b > score_a:
            resolved = value_b
            basis = f"evidence:{source_b}>{source_a}"
        else:
            # Evidence tie: apply source priority
            prio_a = _SOURCE_PRIORITY.get(source_a, -1)
            prio_b = _SOURCE_PRIORITY.get(source_b, -1)
            if prio_a >= prio_b:
                resolved = value_a
                basis = f"priority:{source_a}"
            else:
                resolved = value_b
                basis = f"priority:{source_b}"

        # Log to mycelium_conflicts
        conflict_id = _short_uuid()
        app_write(
            self._conn,
            """
            INSERT INTO mycelium_conflicts
                (conflict_id, space_id, axis, value_a, source_a, value_b, source_b,
                 resolved_value, resolution_basis, landmark_ref, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, NULL, ?)
            """,
            (conflict_id, space_id, axis, value_a, source_a, value_b, source_b,
             resolved, basis, time.time()),
        )

        return resolved

    def _landmark_evidence_score(self, source: str) -> float:
        """
        Return the total cumulative_score for all non-absorbed landmarks whose
        task_class matches the source label.  Returns 0.0 if none found.
        """
        cursor = self._conn.execute(
            """
            SELECT SUM(cumulative_score) FROM mycelium_landmarks
            WHERE task_class = ? AND absorbed IS NULL
            """,
            (source,),
        )
        row = cursor.fetchone()
        return float(row[0]) if row and row[0] is not None else 0.0

    # ------------------------------------------------------------------
    # Landmark edge decay
    # ------------------------------------------------------------------

    def apply_landmark_decay(self) -> int:
        """
        Apply time-based decay to landmark edges and prune those below
        LANDMARK_PRUNE_THRESHOLD (0.08) (Req 9.8–9.10).

        Decay rates: 0.002/day for permanent landmark edges,
                     0.005/day for non-permanent.

        The ONE growth/decay law (decay.py): amount = rate * days * a(n), with
        n = traversal_count and ACTIVE days (decay.ActivityClock) counted once
        from max(last_traversed, last_decayed_at) - the pass subtracted the
        whole idle time again on every run, so decay compounded.

        Returns:
            Number of landmark edges pruned.
        """
        from .decay import ActivityClock, edge_decay_amount, has_decay_columns  # noqa: PLC0415

        now = time.time()
        pruned = 0
        incremental = has_decay_columns(self._conn, "mycelium_landmark_edges")

        # One writer: queued edge writes must be on disk before this read.
        app_flush()
        # Fetch all landmark edges with their from_landmark is_permanent flag
        cursor = self._conn.execute(
            f"""
            SELECT le.edge_id, le.score, le.last_traversed,
                   {"le.last_decayed_at" if incremental else "NULL"},
                   le.traversal_count, lm.is_permanent
            FROM mycelium_landmark_edges le
            JOIN mycelium_landmarks lm ON le.from_landmark_id = lm.landmark_id
            """
        )
        rows = cursor.fetchall()
        refs = [max(r[2], r[3] or 0.0) for r in rows if r[2] is not None]
        if not refs:
            return 0
        clock = ActivityClock(self._conn, min(refs), now)

        for edge_id, score, last_traversed, last_decayed_at, traversals, is_permanent in rows:
            if last_traversed is None:
                continue

            days_idle = clock.days_since(max(last_traversed, last_decayed_at or 0.0))
            if days_idle <= 0.0:
                continue

            rate = _DECAY_PERMANENT if is_permanent else _DECAY_NON_PERMANENT
            amount = edge_decay_amount(rate, 1.0, days_idle, traversals)
            new_score = score - amount

            if new_score < LANDMARK_PRUNE_THRESHOLD:
                app_write(
                    self._conn,
                    "DELETE FROM mycelium_landmark_edges WHERE edge_id = ?", (edge_id,)
                )
                pruned += 1
            elif incremental:
                # Relative decay in SQL: a queued score write ahead of this one is kept.
                app_write(
                    self._conn,
                    "UPDATE mycelium_landmark_edges SET score = MAX(0.0, score - ?), "
                    "last_decayed_at = ? WHERE edge_id = ?",
                    (amount, now, edge_id),
                )
            else:
                app_write(
                    self._conn,
                    "UPDATE mycelium_landmark_edges SET score = MAX(0.0, score - ?) "
                    "WHERE edge_id = ?",
                    (amount, edge_id),
                )

        logger.debug("[landmark] apply_landmark_decay: pruned %d edges", pruned)
        return pruned

    # ------------------------------------------------------------------
    # Read helpers
    # ------------------------------------------------------------------

    def get_by_id(self, landmark_id: str) -> Optional[Landmark]:
        """Return a single Landmark by ID, or None if not found."""
        cursor = self._conn.execute(
            """
            SELECT landmark_id, label, task_class, coordinate_cluster,
                   traversal_sequence, cumulative_score, micro_abstract,
                   micro_abstract_text, activation_count, is_permanent,
                   conversation_ref, created_at, last_activated
            FROM mycelium_landmarks WHERE landmark_id = ?
            """,
            (landmark_id,),
        )
        row = cursor.fetchone()
        return self._row_to_landmark(row) if row else None

    def get_all_active(self) -> List[Landmark]:
        """Return all non-absorbed landmarks."""
        cursor = self._conn.execute(
            """
            SELECT landmark_id, label, task_class, coordinate_cluster,
                   traversal_sequence, cumulative_score, micro_abstract,
                   micro_abstract_text, activation_count, is_permanent,
                   conversation_ref, created_at, last_activated
            FROM mycelium_landmarks WHERE absorbed IS NULL
            ORDER BY cumulative_score DESC
            """
        )
        return [self._row_to_landmark(row) for row in cursor.fetchall()]

    @staticmethod
    def _row_to_landmark(row) -> "Landmark":
        (
            landmark_id, label, task_class, coordinate_cluster_json,
            traversal_sequence_json, cumulative_score, micro_abstract,
            micro_abstract_text, activation_count, is_permanent,
            conversation_ref, created_at, last_activated
        ) = row

        try:
            coordinate_cluster = json.loads(coordinate_cluster_json or "[]")
        except (json.JSONDecodeError, TypeError):
            coordinate_cluster = []

        try:
            traversal_sequence = json.loads(traversal_sequence_json or "[]")
        except (json.JSONDecodeError, TypeError):
            traversal_sequence = []

        return Landmark(
            landmark_id=landmark_id,
            label=label,
            task_class=task_class,
            coordinate_cluster=coordinate_cluster,
            traversal_sequence=traversal_sequence,
            cumulative_score=cumulative_score,
            micro_abstract=micro_abstract,
            micro_abstract_text=micro_abstract_text,
            activation_count=activation_count,
            is_permanent=bool(is_permanent),
            conversation_ref=conversation_ref,
            created_at=created_at,
            last_activated=last_activated,
        )


    # ------------------------------------------------------------------
    # Cross-project landmark bridges (Req future — PiN layer)
    # ------------------------------------------------------------------

    def add_bridge(
        self,
        local_landmark_id: str,
        remote_landmark_name: str,
        remote_project_id: Optional[str] = None,
        remote_instance_id: Optional[str] = None,
        remote_landmark_id: Optional[str] = None,
        confidence: float = 1.0,
        bridge_type: str = "equivalent",
        notes: Optional[str] = None,
    ) -> str:
        """
        Register a cross-project landmark bridge.

        A bridge maps a local landmark to an equivalent (or similar) landmark
        in another project or IRIS instance. IRIS uses bridges to bootstrap
        faster when entering a new project — familiar patterns activate
        immediately rather than re-crystallising from scratch.

        bridge_type: 'equivalent' | 'similar' | 'inverse'
        """
        bridge_id = _short_uuid()
        now = time.time()
        app_write(
            self._conn,
            """
            INSERT OR IGNORE INTO mycelium_landmark_bridges
                (bridge_id, local_landmark_id, remote_project_id, remote_instance_id,
                 remote_landmark_name, remote_landmark_id, confidence, bridge_type,
                 notes, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (bridge_id, local_landmark_id, remote_project_id, remote_instance_id,
             remote_landmark_name, remote_landmark_id, confidence, bridge_type,
             notes, now),
        )
        logger.debug(
            "[landmark] bridge registered: %s → %s (%s, conf=%.2f)",
            local_landmark_id, remote_landmark_name, bridge_type, confidence,
        )
        return bridge_id

    def get_bridges(self, local_landmark_id: Optional[str] = None) -> List[Dict[str, Any]]:
        """
        Return all landmark bridges, optionally filtered to a single local landmark.
        Results ordered by confidence DESC.
        """
        if local_landmark_id:
            cursor = self._conn.execute(
                "SELECT * FROM mycelium_landmark_bridges "
                "WHERE local_landmark_id = ? ORDER BY confidence DESC",
                (local_landmark_id,),
            )
        else:
            cursor = self._conn.execute(
                "SELECT * FROM mycelium_landmark_bridges ORDER BY confidence DESC"
            )
        cols = [d[0] for d in cursor.description]
        return [dict(zip(cols, row)) for row in cursor.fetchall()]

    def find_bridge(
        self,
        remote_landmark_name: str,
        remote_instance_id: Optional[str] = None,
    ) -> Optional[Dict[str, Any]]:
        """
        Look up the highest-confidence bridge for a remote landmark name.
        Returns the bridge dict, or None if no match.
        """
        if remote_instance_id:
            cursor = self._conn.execute(
                "SELECT * FROM mycelium_landmark_bridges "
                "WHERE remote_landmark_name = ? AND remote_instance_id = ? "
                "ORDER BY confidence DESC LIMIT 1",
                (remote_landmark_name, remote_instance_id),
            )
        else:
            cursor = self._conn.execute(
                "SELECT * FROM mycelium_landmark_bridges "
                "WHERE remote_landmark_name = ? "
                "ORDER BY confidence DESC LIMIT 1",
                (remote_landmark_name,),
            )
        row = cursor.fetchone()
        if row is None:
            return None
        cols = [d[0] for d in cursor.description]
        return dict(zip(cols, row))


# ---------------------------------------------------------------------------
# Module-level helpers
# ---------------------------------------------------------------------------

def _jaccard(set_a: set, set_b: set) -> float:
    """Jaccard similarity: |A ∩ B| / |A ∪ B|. Returns 0.0 for empty inputs."""
    if not set_a or not set_b:
        return 0.0
    intersection = len(set_a & set_b)
    union = len(set_a | set_b)
    return intersection / union if union > 0 else 0.0
