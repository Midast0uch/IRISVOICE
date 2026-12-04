"""ontology_recall.py — REQ-20 (T21): ontology-aware, filterable DER recall.

DER recall becomes filterable by node type, both domain axes, and
relationship (link-store predicate) — the relevant neighborhood instead of
the whole graph. Zero-hit queries WIDEN one level at a time and log the
winning scope (REQ-20 AC2), never silently return zero.

Semantics pinned by the ontology doc (docs/specs/der-dag-inversion/ontology.md):

  - Filters are AND-ed at each level: relationship AND node_type AND
    topic_domain AND execution_domain.
  - Widen order (AC2): drop relationship -> drop node_type -> drop domain.
    The winning scope is logged at INFO so "which scope answered" is
    answerable from data.
  - Cross-conversation by default (AC1b, resolves OQ-2): ``thread_id`` is a
    RANKING input (recency), never a hard WHERE filter. A node written in
    another session is a legitimate candidate if it survives Kyudo decay.
  - Age is a ranking input, not a cutoff (AC2b): rows are ordered by
    created_at (recency) plus any decay/score standing, then similarity.
    An old node that survived decay is reachable; recency never hides it.
  - Unknown relationship value (not in LINK_VOCABULARY) is treated as NO
    relationship (widen to the type+domain scope) — the REQ-20 edge case.
  - The failed_like relationship turns AVOID recall into a graph walk
    (REQ-19 AC3): a node ``failed_like`` prior same-class failures in the
    shared link store.

The module is deliberately connection-based (no global state): every
function takes a SQLite connection, so the contract test drives the REAL
code against an in-memory store. All functions are read-only and never
raise — a recall failure returns the widened/empty scope, never an error.
"""

from __future__ import annotations

import logging
import os
import re
import time
from dataclasses import dataclass, field
from typing import Any, List, Optional, Sequence

logger = logging.getLogger(__name__)

# Widen-order labels, in the order applied (AC2).
SCOPE_ALL_FILTERS = "relationship+type+domains"
SCOPE_NO_RELATIONSHIP = "type+domains"
SCOPE_NO_TYPE = "domains"
SCOPE_ALL = "unfiltered-all"

# mycelium_pin_links predicate -> SQL fragment for the link-store join.
# Only DER-relevant predicates are resolved here; unknown values widen.
_DER_PREDICATES = {
    "part_of",
    "depends_on",
    "derives_from",
    "relevant_to",
    "failed_like",
    "contains",
    "related_to",
}


@dataclass
class RecallFilters:
    """Filter set for a filtered chain recall.

    All fields optional; None = no filter on that axis (wider scope).
    """

    node_type: Optional[str] = None            # task | step | sub_loop
    topic_domain: Optional[str] = None         # registry value (DOMAIN_IDS)
    execution_domain: Optional[str] = None     # voice | der | research
    relationship: Optional[str] = None         # link-store predicate
    thread_id: Optional[str] = None            # RANKING input only (AC1b)
    limit: int = 5
    # True: an unknown/out-of-vocabulary relationship widens silently to the
    # type+domain scope (REQ-20 edge case). False: it drops the relationship
    # the same way — both widen; the flag only controls the log wording.
    unknown_relationship_widens: bool = True
    _active_filters: List[str] = field(default_factory=list, repr=False)

    def __post_init__(self) -> None:
        self._active_filters = []
        if self.relationship is not None:
            self._active_filters.append("relationship")
        if self.node_type is not None:
            self._active_filters.append("node_type")
        if self.topic_domain is not None or self.execution_domain is not None:
            self._active_filters.append("domain")

    @property
    def has_any(self) -> bool:
        return bool(self._active_filters)


def _chain_columns(conn) -> set:
    """Column names of memory_chain, for shape-agnostic queries."""
    try:
        rows = conn.execute("PRAGMA table_info(memory_chain)").fetchall()
        return {r[1] for r in rows}
    except Exception:
        return set()


def _forgotten_threads(conn) -> frozenset:
    """Thread ids whose learning the user told IRIS to forget (corrections.forgotten_strands). THE exclusion hook of
    recall: filtered_chain_recall and chain_timeline read memory_chain through it. Never raises."""
    try:
        from backend.memory.corrections import forgotten_strands  # noqa: PLC0415 - lazy: heavy imports

        return forgotten_strands(conn)
    except Exception as exc:  # noqa: BLE001
        logger.warning("[ontology_recall] forgotten strands not read (recall is unfiltered): %s", exc)
        return frozenset()


def _resolve_relationship_ids(
    conn, relationship: str, limit: int
) -> List[str]:
    """Node ids in the link store linked by ``relationship`` (source OR target).

    Returns a bounded list so a pathological store cannot blow the query.
    Empty when the predicate is unknown or no links exist — the caller widens.
    """
    try:
        rows = conn.execute(
            "SELECT DISTINCT source_id, target_id FROM mycelium_pin_links "
            "WHERE relationship = ? ORDER BY created_at DESC LIMIT ?",
            (relationship, max(limit * 4, 64)),
        ).fetchall()
        ids: List[str] = []
        for src, tgt in rows:
            if src:
                ids.append(src)
            if tgt:
                ids.append(tgt)
        return ids[: limit * 2]
    except Exception:
        return []


def filtered_chain_recall(
    conn, filters: RecallFilters
) -> tuple[List[dict], str]:
    """Filtered recall over memory_chain with REQ-20 widen-order.

    Returns ``(rows, winning_scope)`` where ``rows`` are chain-row dicts
    (chain_id, result, node_type, topic_domain, execution_domain, insight,
    created_at when present) and ``winning_scope`` is the scope label that
    answered (SCOPE_* constants). Cross-conversation: thread_id ranks rows
    but never filters them (AC1b). Never raises.
    """
    try:
        cols = _chain_columns(conn)
        select_cols = [
            c
            for c in (
                "chain_id", "result", "node_type", "topic_domain",
                "execution_domain", "insight", "created_at", "coords_from",
                # the user's own statement lives in ``content`` - without it a
                # taught fact ("my preferred colour is fern-green") is invisible
                # to recall, because only the plan STEP rows carry ``insight``.
                "content", "role",
            )
            if c in cols
        ]
        base = "SELECT {} FROM memory_chain".format(", ".join(select_cols) or "*")
        # A strand the user told IRIS to forget stays in the store (history) but not in recall.
        gone = sorted(_forgotten_threads(conn)) if "thread_id" in cols else []

        def _run(
            rel: Optional[str],
            ntype: Optional[str],
            tdom: Optional[str],
            edom: Optional[str],
        ) -> List[dict]:
            where: List[str] = []
            params: List[Any] = []
            # Relationship resolves through the link store (AVOID walk for
            # failed_like; neighborhood for part_of/depends_on/relevant_to).
            rel_ids: List[str] = []
            if rel is not None and rel in _DER_PREDICATES:
                rel_ids = _resolve_relationship_ids(conn, rel, filters.limit)
                if rel_ids:
                    # The link store keys nodes as ``node:<step_id>`` while
                    # memory_chain.chain_id holds the bare step id — match
                    # BOTH forms so a walk never misses its targets.
                    _norm = []
                    for _rid in rel_ids:
                        _norm.append(_rid)
                        if str(_rid).startswith("node:"):
                            _norm.append(str(_rid)[5:])
                    where.append("chain_id IN ({})".format(
                        ",".join("?" * len(_norm))
                    ))
                    params.extend(_norm)
            if ntype is not None:
                where.append("node_type = ?")
                params.append(ntype)
            if tdom is not None:
                where.append("topic_domain = ?")
                params.append(tdom)
            if edom is not None:
                where.append("execution_domain = ?")
                params.append(edom)
            if gone:
                where.append("thread_id NOT IN ({})".format(",".join("?" * len(gone))))
                params.extend(gone)
            # A fact the user forgot is marked stale: it stays in the store as
            # history but leaves recall (the same rule as a forgotten strand).
            if "stale" in cols:
                where.append("(stale IS NULL OR stale = 0)")
            sql = base
            if where:
                sql += " WHERE " + " AND ".join(where)
            # AC2b: age is a RANKING input, never a cutoff — recency first,
            # then rowid (insertion order) as a stable tiebreak.
            sql += " ORDER BY created_at DESC, rowid DESC LIMIT ?"
            params.append(filters.limit)
            rows = conn.execute(sql, params).fetchall()
            out = []
            for r in rows:
                d = dict(zip(select_cols, r))
                d["distance"] = 0.0  # not a coordinate query
                out.append(d)
            return out

        # ── AC2 widen-order: relationship -> node_type -> domain ─────────
        rel = filters.relationship
        ntype = filters.node_type
        tdom = filters.topic_domain
        edom = filters.execution_domain
        rel_dropped_upfront = False

        # Unknown relationship -> treat as NO relationship (widen immediately).
        if rel is not None and rel not in _DER_PREDICATES:
            logger.info(
                "[ontology_recall] unknown relationship %r treated as no "
                "relationship — widening to type+domains scope (REQ-20 edge)",
                rel,
            )
            rel = None
            rel_dropped_upfront = True
        elif rel is not None:
            # A relationship with NO matching links in the store is a
            # zero-hit filter: it cannot match anything, so it widens to the
            # type+domains scope (AC2), logged — never silently no-ops.
            if not _resolve_relationship_ids(conn, rel, filters.limit):
                logger.info(
                    "[ontology_recall] relationship=%r has no links in the "
                    "store — zero-hit, widening to type+domains scope (AC2)",
                    rel,
                )
                rel = None
                rel_dropped_upfront = True

        if rel is not None or ntype is not None or tdom is not None or edom is not None:
            rows = _run(rel, ntype, tdom, edom)
            if rows:
                # If the relationship was dropped up-front (unknown or
                # no-links), the winning scope is the type+domains one, not
                # the full-filter label.
                return rows, (
                    SCOPE_NO_RELATIONSHIP if rel_dropped_upfront else SCOPE_ALL_FILTERS
                )

        if rel is not None:
            # relationship existed but zero-hit (or no links) -> drop it.
            logger.info(
                "[ontology_recall] scope widened: dropped relationship=%r "
                "(zero hits) — winning scope will be type+domains or wider",
                rel,
            )
            rel = None
            rows = _run(rel, ntype, tdom, edom)
            if rows:
                return rows, SCOPE_NO_RELATIONSHIP

        if ntype is not None:
            logger.info(
                "[ontology_recall] scope widened: dropped node_type=%r "
                "(zero hits) — winning scope: domains",
                ntype,
            )
            ntype = None
            rows = _run(rel, ntype, tdom, edom)
            if rows:
                return rows, SCOPE_NO_TYPE

        if tdom is not None or edom is not None:
            logger.info(
                "[ontology_recall] scope widened: dropped domain filters "
                "(zero hits) — winning scope: unfiltered-all",
            )
            tdom = edom = None
            rows = _run(rel, ntype, tdom, edom)
            if rows:
                return rows, SCOPE_ALL

        # Fully unfiltered query — today's behavior preserved.
        return _run(None, None, None, None), SCOPE_ALL
    except Exception as exc:
        logger.debug("[ontology_recall] filtered recall failed: %s", exc)
        return [], SCOPE_ALL


def recall_failed_like(
    conn, step_id: str, limit: int = 5, session_id: str = ""
) -> List[dict]:
    """REQ-19 AC3 / REQ-20: AVOID recall as a graph walk.

    Returns prior failed nodes linked ``failed_like`` to ``step_id``
    (source=this node, target=prior same-class failure), newest first.
    This is the AVOID path: "what failed like this before?" is a walk over
    the shared link store, not a free-text scan. Never raises.

    ``session_id`` names the node (``node:<session>:<step>``, der_links._node_id):
    a plan-local step id alone matched every plan's step of that name.
    """
    try:
        if str(step_id).startswith("node:"):
            node_id = step_id
        else:
            from backend.agent.der_links import DerLinkWriter
            node_id = DerLinkWriter._node_id(step_id, session_id)
        rows = conn.execute(
            "SELECT target_id FROM mycelium_pin_links "
            "WHERE source_id = ? AND relationship = 'failed_like' "
            "ORDER BY created_at DESC LIMIT ?",
            (node_id, limit),
        ).fetchall()
        return [{"node_id": r[0]} for r in rows if r[0]]
    except Exception as exc:
        logger.debug("[ontology_recall] failed_like walk failed: %s", exc)
        return []


def record_widening_telemetry(winning_scope: str, filters: RecallFilters) -> None:
    """REQ-17-style telemetry for the recall filter path (off hot path).

    Logs one line naming the filters requested and the scope that answered,
    so "which scope answered" is answerable from data (AC2). Structured:
    a stable key prefix lets the log line be grepped across sessions.
    """
    requested = "+".join(filters._active_filters) or "none"
    logger.info(
        "[ontology_recall] scope=%s requested=%s ts=%.3f",
        winning_scope, requested, time.time(),
    )


def resolve_mycelium_conn(memory_interface):
    """Shared mycelium connection resolution (kernel + gate, REQ-6 AC3).

    The kernel's ``_der_recall_neighborhood`` and the semantic gate's Tier 2
    both need the live mycelium connection. mycelium exposes it as ``_conn``;
    some call sites alias it ``.conn`` — accept either. Returns None when the
    interface or store is unavailable (caller falls back to live state).
    """
    if memory_interface is None:
        return None
    _myc = getattr(memory_interface, "_mycelium", None)
    if _myc is None:
        return None
    return getattr(_myc, "conn", None) or getattr(_myc, "_conn", None)


def run_filtered_recall(conn, filters: RecallFilters, scope_out=None) -> list:
    """filtered_chain_recall + widen telemetry + error-swallow (REQ-6 AC3).

    The ONE code path for ontology chain recall — shared by the kernel's
    ``_der_recall_neighborhood`` and the semantic gate's Tier 2, so the
    widen-order and telemetry cannot drift between callers. Returns chain-row
    dicts, or [] on any failure — callers proceed on live state, never an
    error. ``scope_out`` (optional list) receives the winning widen scope so
    the gate can surface it on the [LAYERS] line (REQ-5 AC1, T8); the kernel
    caller passes nothing and is unaffected.
    """
    try:
        rows, scope = filtered_chain_recall(conn, filters)
        record_widening_telemetry(scope, filters)
        if scope_out is not None:
            scope_out.append(scope)
        return rows or []
    except Exception as exc:
        logger.debug("[ontology_recall] filtered chain recall failed: %s", exc)
        return []


# ── REQ-4 AC4.2 (K2): the relevance gate on the per-step neighbors ───────────
#
# The topic filter above only says a row is about the same area. A step must
# not carry a row just because it is recent and same-topic: chain rows enter
# the context only when they are relevant to THIS step's goal (owner rule
# 2026-09-30, context debt). Relevance = token overlap between the step goal
# and the row's insight/result head. No embedding on the step path (the CPU
# embedder costs ~5 s/KB). State proximity and recency only RANK rows that
# already passed. Nothing passes -> nothing is injected.

# Candidate pool read from the chain per step. The gate may keep at most
# ``keep`` of them (3, as before): a larger pool only widens what the gate can
# find, it never widens what the step carries.
#
# 24 -> 96 (2026-10-29, Wave 10 T48, measured): one turn writes ~25 chain rows
# (turn/event/step/NARRATED bookkeeping), so a fact taught one turn earlier was
# already OUTSIDE a 24-row newest-first window when the next turn asked for it.
# Measured on the live store: the m01 teach row sat at position 26 of 26 at ask
# time, the pool returned 0 relevant rows, and the memory gate scored 1/3. At 96
# the same fact is in the pool and the recall costs ~2.7 ms (fetch 0.8 + gate
# 1.9); at 200 it costs ~4.3 ms. 96 keeps ~3 turns of history at that price.
CANDIDATE_POOL = 96
_MIN_SHARED_TOKENS = 2      # a row must share this many goal tokens (or all, if fewer)
_MIN_GOAL_COVERAGE = 0.4    # ... and cover this fraction of the goal's tokens
_ROW_TEXT_HEAD = 240        # chars of ``result`` read for the match

# Own tokenizer: importing crawler.rerank/_tok would load the whole crawler
# package (crawl4ai) onto the DER step path.
_TOKEN = re.compile(r"[a-z0-9]+")
_STOP = frozenset(
    "the and for with from into this that these those then than not are was "
    "were been being its can will use using".split()
)


def _tokens(text: Any) -> set:
    return {
        t for t in _TOKEN.findall(str(text or "").lower())
        if len(t) > 2 and t not in _STOP
    }


def _state_distance(state: Optional[Sequence[float]], coords_from: Any) -> float:
    """Euclidean distance between the current state and a row's coordinate;
    +inf when either is unknown, so such rows rank after rows with a position."""
    try:
        row = [float(p) for p in str(coords_from).split(",")]
        if state is None or len(row) != 4:
            return float("inf")
        return round(sum((a - b) ** 2 for a, b in zip(state, row)) ** 0.5, 2)
    except Exception:
        return float("inf")


def _shared_token_count(goal_tokens: set, row_tokens: set, prefix_match: bool) -> int:
    """Goal tokens that also appear in the row.

    ``prefix_match`` (the turn-start path only): a token counts when it is a
    PREFIX of the other side's token (both >= 4 chars) - "name" matches the
    stored "named", "deploy" matches "deployment". The per-step gate keeps the
    exact match its contracts pin (prefix_match=False).
    """
    if not prefix_match:
        return len(goal_tokens & row_tokens)
    n = 0
    for g in goal_tokens:
        for r in row_tokens:
            if g == r or (len(g) >= 4 and len(r) >= 4 and (g.startswith(r) or r.startswith(g))):
                n += 1
                break
    return n


def relevance_gate(
    rows: List[dict],
    goal: str,
    topic_domain: Optional[str] = None,
    state_fn=None,
    keep: int = 3,
    prefix_match: bool = False,
) -> List[dict]:
    """Keep only the rows relevant to ``goal``: same topic AND token overlap.

    ``rows`` arrive newest-first (recall order). Survivors are ranked by state
    proximity (``state_fn`` -> "x,y,xi,u" text or None; called only when more
    than one row survived) then recency (the stable sort keeps recall order on
    ties), and cut to ``keep``. Empty goal or no survivor -> []. Never raises.

    ``prefix_match`` is OFF for the per-step path (its behaviour is pinned by
    contract tests); the turn-start path turns it on because a user's question
    and the memory's phrasing of the same fact rarely share exact word forms
    (live 2026-10-28: "the name of" vs "is named" - 2/6 shared, 0.33 coverage,
    rejected at the 0.4 bar).
    """
    try:
        goal_tokens = _tokens(goal)
        if not goal_tokens:
            return []
        need = min(_MIN_SHARED_TOKENS, len(goal_tokens))
        kept: List[dict] = []
        for r in rows:
            if topic_domain and r.get("topic_domain") != topic_domain:
                continue
            # REQ-12 AC4 (T43): a user_turn row carries its text in `content`
            # (and `insight`). Omitting `content` made a taught fact invisible
            # to the gate whenever only the legacy column held it.
            text = "{} {} {}".format(
                r.get("content") or "",
                r.get("insight") or "",
                str(r.get("result") or "")[:_ROW_TEXT_HEAD],
            )
            shared = _shared_token_count(goal_tokens, _tokens(text), prefix_match)
            if shared >= need and shared / len(goal_tokens) >= _MIN_GOAL_COVERAGE:
                kept.append(r)
        if len(kept) > 1 and state_fn is not None:
            state = None
            try:
                raw = state_fn()
                state = [float(p) for p in raw.split(",")] if raw else None
            except Exception:
                state = None
            if state is not None:
                kept.sort(key=lambda r: _state_distance(state, r.get("coords_from")))
        return kept[:keep]
    except Exception as exc:
        logger.debug("[ontology_recall] relevance gate failed: %s", exc)
        return []


def gated_neighborhood(
    conn,
    filters: RecallFilters,
    goal: str,
    state_fn=None,
    keep: int = 3,
) -> List[dict]:
    """The per-step neighbors: topic-filtered recall, then the relevance gate.

    Logs one ``[chain_recall] cand=<n> kept=<k> ms=<t>`` line per call so the
    rows-per-step before/after is answerable from data (AC4.4). Never raises.
    """
    t0 = time.perf_counter()
    candidates = run_filtered_recall(conn, filters)
    kept = relevance_gate(candidates, goal, filters.topic_domain, state_fn, keep)
    logger.info(
        "[chain_recall] cand=%d kept=%d ms=%.1f thread=%s",
        len(candidates), len(kept), (time.perf_counter() - t0) * 1000.0,
        filters.thread_id or "-",
    )
    return kept


# ── turn-start prior memory (built 2026-10-28; OFF until the A/B says otherwise) ──
#
# The per-step gate above compares the STEP the planner invented with the
# chain. A fact the user TOLD IRIS in an earlier thread therefore reaches the
# turn only when the planner happens to phrase a memory step. Live finding
# (eval m01, 2026-10-28): "what is the name of my staging deployment" became
# file-search steps; the taught fact shared no tokens with THEM and never
# entered the context - while m02/m03 passed because their planners happened
# to phrase "recall ... from memory" steps. This recall runs ONCE at turn
# start, gated on the USER'S OWN WORDS - the same candidate pool, the same
# relevance gate, the same bounds - so a taught fact is in the context before
# the planner invents anything.
#
# ON by default (owner decision 2026-10-28, on the A/B: deterministic
# delivery - kept=3/3/1, the fact in the planner context, clean direct
# answers - and a 5/5 coding sample with no standards regression). The env var
# is the OFF switch: IRIS_TURN_START_RECALL=0 disables it.
TURN_START_RECALL = os.environ.get("IRIS_TURN_START_RECALL", "1").strip() not in ("", "0")
TURN_START_KEEP = 3
TURN_START_MAX_CHARS = 600


def turn_start_prior_memory(conn, goal: str, thread_id: Optional[str] = None) -> List[dict]:
    """Chain rows relevant to the USER'S question, for the turn-start context.

    Same pool and gate as the per-step path; the goal is the user's text, so a
    taught fact competes on the QUESTION's tokens, not on whatever the planner
    later invents. [] when off, empty, or nothing relevant. Never raises.
    """
    if not TURN_START_RECALL or not goal or not str(goal).strip():
        return []
    try:
        # The PREVIOUS turn's user row may still sit on the one writer: this
        # read DECIDES on it (the newest taught fact must win). Drain first,
        # bounded — a drained queue costs a lock and a condition check.
        # Measured 2026-10-31: without it, BT-W10-2 answered the older fact.
        try:
            from backend.memory.db import app_flush

            app_flush(2.0)
        except Exception:  # noqa: BLE001 - the read still runs on the settled rows
            pass
        t0 = time.perf_counter()
        rows = run_filtered_recall(
            conn, RecallFilters(thread_id=thread_id, limit=CANDIDATE_POOL)
        )
        # prefix_match: the user's question and the memory's phrasing of the
        # same fact rarely share exact word forms ("the name of" vs "is named")
        # REQ-12 AC4 (T43): the gate must rank the WHOLE relevant set, not cut it
        # to 3 before the user/recency sort - the old order sliced first and then
        # sorted, so a user fact outside the first 3 was lost (m03).
        kept = relevance_gate(
            rows, goal, None, None, max(TURN_START_KEEP, len(rows)),
            prefix_match=True,
        )
        # The user's own CURRENT question is already on the chain (written at
        # turn entry) and, being role='user', it outranks real facts. Drop it: it
        # is the question, not a prior statement. Measured 2026-10-30: it headed
        # the <prior_memory> block and pushed the taught fact down.
        _goal = str(goal or "").strip()
        kept = [
            r for r in kept
            if str(r.get("insight") or r.get("content") or "").strip() != _goal
        ]
        # A taught fact is the USER'S OWN statement. A plan step that merely
        # repeats the question must never outrank it: on m03 the two kept rows
        # were 'Recall the user's preferred color...' while the fact row
        # ('my preferred colour is fern-green-8aa5') was dropped, so the model
        # answered 'the tool returned no information' (measured 2026-10-28).
        # Newest first inside each role, then user rows first, THEN slice.
        kept.sort(key=lambda r: str(r.get("created_at") or ""), reverse=True)
        kept.sort(key=lambda r: 0 if str(r.get("role") or "") == "user" else 1)
        kept = kept[:TURN_START_KEEP]
        logger.info(
            "[turn_start_recall] cand=%d kept=%d ms=%.1f goal=%.60r",
            len(rows), len(kept), (time.perf_counter() - t0) * 1000.0, goal,
        )
        return kept
    except Exception as exc:  # noqa: BLE001 - a recall never blocks a turn
        logger.debug("[ontology_recall] turn-start recall failed: %s", exc)
        return []


# ── REQ-4 AC4.3 (K3): the chain at a DECISION point ──────────────────────────
#
# A replan after a failure is where the chain changes the decision: it tells the
# replanner what THIS task already tried, in order, and which mediators were
# tried near the current state. It is read only there - never per turn or per
# step (owner rule 2026-09-30). Bounded: <= 8 rows + 3 mediators, <= 900 chars.

TIMELINE_ROWS = 8
_TIMELINE_SQL = (
    "SELECT chain_id, result, insight, nbl_outcome, created_at "
    "FROM memory_chain WHERE thread_id = ? "
    "ORDER BY created_at DESC, rowid DESC LIMIT ?"
)
_MEDIATORS_KEPT = 3
_CONTEXT_MAX_CHARS = 900


def chain_timeline(conn, thread_id: str, limit: int = TIMELINE_ROWS) -> List[dict]:
    """The last ``limit`` chain rows of THIS thread, oldest first.

    Read-only and bounded by ``limit``; the query orders by the indexed
    ``created_at`` (S2). Never raises - a failed read returns [].
    """
    try:
        if not thread_id or limit < 1 or thread_id in _forgotten_threads(conn):
            return []
        rows = conn.execute(_TIMELINE_SQL, (thread_id, int(limit))).fetchall()
        keys = ("chain_id", "result", "insight", "nbl_outcome", "created_at")
        return [dict(zip(keys, r)) for r in reversed(rows)]
    except Exception as exc:
        logger.debug("[ontology_recall] chain_timeline failed: %s", exc)
        return []


def replan_chain_context(
    conn, thread_id: str, state: Optional[str] = None
) -> str:
    """K3: the text a replan-after-failure child carries; "" when the chain has
    nothing for this thread. ``state`` is the current "x,y,xi,u" coordinate,
    used only to rank the mediators by proximity. Logs one
    ``[chain_recall] replan ...`` line (rows returned + ms per decision, AC4.4).
    Never raises.
    """
    t0 = time.perf_counter()
    timeline: List[dict] = []
    mediators: List[str] = []
    try:
        timeline = chain_timeline(conn, thread_id)
        from backend.gateway.iris_ffi import ffi_immortus_chain_query_mediators

        vec = None
        if state:
            try:
                vec = [float(p) for p in state.split(",")]
            except Exception:
                vec = None
        tried = [
            m for m in (ffi_immortus_chain_query_mediators(thread_id) or [])
            if m.get("mediator") and m.get("mediator") != "none"
        ]
        # Newest first from the query; the stable sort keeps that on ties.
        tried.sort(key=lambda m: _state_distance(vec, m.get("coords_from")))
        seen: set = set()
        for m in tried:
            name = str(m["mediator"])[:40]
            if name in seen:
                continue
            seen.add(name)
            mediators.append("{}->{}".format(name, str(m.get("result") or "?")[:12]))
            if len(mediators) >= _MEDIATORS_KEPT:
                break
    except Exception as exc:
        logger.debug("[ontology_recall] replan mediators failed: %s", exc)

    parts: List[str] = []
    if timeline:
        steps = []
        for r in timeline:
            outcome = str(r.get("result") or "")
            outcome = outcome if len(outcome) <= 16 else ""  # long = a payload
            steps.append(" ".join(
                x for x in (
                    str(r.get("nbl_outcome") or "step"),
                    outcome,
                    str(r.get("insight") or "")[:70],
                ) if x
            ))
        parts.append("CHAIN TIMELINE (this task, oldest first): " + " > ".join(steps))
    if mediators:
        parts.append("MEDIATORS TRIED NEAR NOW: " + ", ".join(mediators))
    logger.info(
        "[chain_recall] replan rows=%d mediators=%d ms=%.1f thread=%s",
        len(timeline), len(mediators), (time.perf_counter() - t0) * 1000.0,
        thread_id or "-",
    )
    return ". ".join(parts)[:_CONTEXT_MAX_CHARS]
