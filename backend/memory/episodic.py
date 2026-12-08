"""
Episodic Memory Store for IRIS.

Stores task episodes with vector embeddings for similarity search.
Uses SQLCipher for encryption and numpy for vector similarity calculation.
Embeddings are stored as binary (struct.pack format) with transparent JSON fallback.
"""

import json
import logging
import re
import uuid
import math
import time
import struct
from typing import Dict, List, Optional, Any, Tuple
from dataclasses import dataclass

from backend.memory.db import open_encrypted_memory, Connection, locked_retry, app_write, app_flush, owns_store
from backend.memory.embedding import (
    EmbeddingService,
    compare_embeddings,
    CrossSpaceComparisonError,
    BACKEND_BGE,
    BACKEND_LFM,
    BACKEND_HASH,
    EMBED_MAX_CHARS,
    EMBED_OVERLAP_CHARS,
)
from backend.memory.reindex import get_reindex_manager
from backend.memory import vector_quant

logger = logging.getLogger(__name__)


# ── Fact identity (REQ-12 AC2) ───────────────────────────────────────────────
# A re-taught fact must REPLACE the old one. Cosine cannot decide that: the two
# live colour statements ("…fern-green-1a63…" / "…fern-green-ba25…") embed at
# 0.8854, under the 0.92 fold threshold, so re-taught values accumulated (10+
# live colour fragments and the memory eval answered their average).
#
# The rule is identity, not similarity: two statements are the SAME fact when
# they read identically except at VALUE positions, where a value is a token
# that carries a digit, or a token that directly follows a copula ("is named",
# "is 880417", "= blue"). Two different questions that merely share a template
# differ at non-value positions, so they never fold.
_VALUE_COPULAS = frozenset({
    "is", "are", "was", "were", "=", "named", "called", "equals",
})
_FACT_MIN_TOKENS = 8          # shorter sentences have no stable template
_FACT_MAX_DIFF = 3            # a re-taught fact changes a value, not a clause
_FACT_MIN_SAME = 0.85         # share of positions that must be identical


def _fact_tokens(text: str) -> List[str]:
    return re.findall(r"[a-z0-9]+", (text or "").lower())


def _is_value_position(tokens: List[str], i: int) -> bool:
    """True when position ``i`` holds a value (what a re-teach replaces)."""
    tok = tokens[i]
    if any(ch.isdigit() for ch in tok):
        return True
    return i > 0 and tokens[i - 1] in _VALUE_COPULAS


def _same_fact_text(a: str, b: str) -> bool:
    """Two statements of the same fact with a different value."""
    ta, tb = _fact_tokens(a), _fact_tokens(b)
    if len(ta) < _FACT_MIN_TOKENS or len(tb) < _FACT_MIN_TOKENS:
        return False
    if abs(len(ta) - len(tb)) > 1:
        return False
    n = min(len(ta), len(tb))
    diff = [i for i in range(n) if ta[i] != tb[i]]
    if not diff or len(diff) > _FACT_MAX_DIFF:
        return False
    if (n - len(diff)) / n < _FACT_MIN_SAME:
        return False
    # every difference must be a VALUE position on at least one side, in the
    # same place: "…is 880417" -> "…is 999111", never two different questions.
    return all(
        _is_value_position(ta, i) or _is_value_position(tb, i) for i in diff
    )


def _pack_embedding(vec: List[float]) -> bytes:
    """Pack embedding vector as binary (little-endian 32-bit floats)."""
    return struct.pack(f"<{len(vec)}f", *vec)


def _forget_filter(db) -> tuple:
    """The forget hook for episode recall: (sql, params) that leave out the strands the user told IRIS to forget
    (corrections.forgotten_clause). Until 2026-10-26 only the chain recall honoured a forget; episodes of a
    forgotten conversation still reached every plan as similar episodes and past failures. Never raises."""
    try:
        from backend.memory.corrections import forgotten_clause  # noqa: PLC0415 - lazy: corrections imports the store

        return forgotten_clause(db)
    except Exception as exc:  # noqa: BLE001 - recall must still answer
        logger.warning("[EpisodicStore] forgotten strands not read (episode recall is unfiltered): %s", exc)
        return "", []


def _unpack_embedding(blob: bytes) -> List[float]:
    """
    Unpack embedding from binary format.
    Falls back to JSON for legacy rows (backward compatible).
    Returns empty list on error.
    """
    if not blob:
        return []
    # JSON fallback for legacy rows
    if blob[:1] in (b"[", b"{"):
        try:
            return json.loads(blob)
        except Exception:
            return []
    # Binary format
    try:
        return list(struct.unpack(f"<{len(blob)//4}f", blob))
    except Exception:
        return []


@dataclass
class Episode:
    """A task episode to be stored in episodic memory."""
    session_id: str
    task_summary: str
    full_content: str
    tool_sequence: List[Dict[str, Any]]
    outcome_type: str  # success|failure|partial|abandoned|clarification
    failure_reason: Optional[str] = None
    user_corrected: bool = False
    user_confirmed: bool = False
    duration_ms: int = 0
    tokens_used: int = 0
    model_id: str = ""
    source_channel: str = "websocket"
    node_id: str = "local"  # TORUS: Dilithium3 pubkey at Phase 6
    origin: str = "local"   # TORUS: 'local' | 'torus_task'
    # The claim graph's session key when it is not the episode's thread. A chat turn runs its DER on the WS
    # session ("session_iris") while the turn belongs to the chat conversation ("thread:..."): the episode row is
    # filed under the conversation (session_id) and the Mycelium wiring (outcome, landmark use, crystallize,
    # episode index) keeps the session it ingested the turn under. None = the same as session_id.
    graph_session_id: Optional[str] = None
    # The turn this episode closes (with session_id: the "<conversation>:<turn>" key memory events carry).
    turn_id: Optional[str] = None


def _shadow_trust_rank(scored: list, zone_of: dict, limit: int) -> None:
    """SHADOW (Kyudo Part 3, channel-weighted retrieval): would weighting each
    chunk's score by its zone's channel weight (user 1.2, tool 1.0, web 0.7)
    change the top-k? Counted only - the returned ranking is unchanged until
    the counts justify a switch (MEMORY-INTERFACE Part II §12)."""
    if len(scored) <= 1:
        return
    try:
        from backend.agent import write_counters
        from backend.memory.mycelium.kyudo import CHANNEL_WEIGHTS, channel_for_zone

        weighted = sorted(
            scored,
            key=lambda x: x[0] * CHANNEL_WEIGHTS[channel_for_zone(zone_of.get(x[2]))],
            reverse=True,
        )
        same = [x[2] for x in weighted[:limit]] == [x[2] for x in scored[:limit]]
        write_counters.bump("kyudo.trust_rank.same" if same else "kyudo.trust_rank.reordered")
    except Exception as exc:  # noqa: BLE001 - a shadow count never blocks retrieval
        logger.debug("[EpisodicStore] shadow trust rank skipped: %s", exc)


def _ts_text(value):
    """A time bound as the store TEXT form 'YYYY-MM-DD HH:MM:SS' (fixed width)."""
    if value is None:
        return None
    if isinstance(value, str):
        return value
    import datetime as _dtm
    try:
        if isinstance(value, (int, float)):
            return _dtm.datetime.utcfromtimestamp(
                float(value)).strftime("%Y-%m-%d %H:%M:%S")
        return value.strftime("%Y-%m-%d %H:%M:%S")
    except Exception:  # noqa: BLE001 - a bad bound must not fail the recall
        return None


class EpisodicStore:
    """
    Persistent vector-searchable store of every completed task.

    Uses numpy-based cosine similarity for vector search within SQLCipher encrypted database.
    Includes deduplication to prevent duplicate episode storage.

    Domain 1.6 Option B — Pacman context fragmentation:
      fragment_and_store()      — digest raw turns/DER outputs into vector chunks
      retrieve_context_chunks() — semantic retrieval replaces rolling window
    """

    # Threshold for considering episodes as duplicates (cosine similarity)
    DEDUP_THRESHOLD = 0.95

    # ── Pacman fragmentation constants (Option B / PACMAN.md) ────────────────
    # ONE CUTTING STANDARD, shared with the embedder (2026-08-17, user rule).
    #
    # Pacman and the embedding layer serve the same purpose by different means,
    # so they must slice text the same way. These used to be independent: Pacman
    # cut at 2048 chars on the assumption "≈512 tokens at 4 chars/token", then
    # the embedder re-cut the result at 480 whitespace WORDS. 4 chars/token
    # holds for prose but not for the paths and JSON this system actually
    # stores (~1 char/token), so a piece could blow past the encoder's 512-token
    # context — which aborts llama.cpp and takes the whole backend with it.
    #
    # EMBED_MAX_CHARS/EMBED_OVERLAP_CHARS are defined in memory/embedding.py,
    # the layer that owns the model constraint. Import them; never re-derive a
    # second rule here.
    _CHUNK_MAX_CHARS: int = EMBED_MAX_CHARS
    _CHUNK_OVERLAP:   int = EMBED_OVERLAP_CHARS  # trailing chars re-included
    _CHUNK_MIN_CHARS: int = 50    # skip near-empty slivers
    # REQ-12 AC2: a user statement is a fact. A name, a colour or a number is
    # shorter than the 50-char sliver floor, so user turns get their own floor.
    _USER_CHUNK_MIN_CHARS: int = 10

    # Lower than episode DEDUP so we deduplicate near-identical fragment repeats
    # but still allow similar-but-distinct chunks (e.g. same topic, different details).
    _FRAG_DEDUP_THRESHOLD: float = 0.92

    # Age-weighted scoring: recency weight decays over this many hours.
    # At 168h (a week) a chunk contributes 50% of its max recency bonus.
    # Measured 2026-10-28: at 24h the blend cost 0.21 of delivered recall@6
    # (0.771 vs 0.981 on the research filter); 168h at the same 0.05 weight
    # reads 0.867. A LONGER half-life at the old 0.20 weight was worse than
    # 24h (0.607) - a broad mid-range recency gradient injects noise.
    _RECENCY_HALF_LIFE_HOURS: float = 168.0

    # Fraction of final score that came from recency in the OLD absolute blend.
    # Kept as the reference point the bench compares against; it no longer
    # decides the order (see _RECENCY_BAND).
    _RECENCY_WEIGHT: float = 0.05

    # Comparative recency (2026-10-28, owner): order by a COSINE BAND first, then
    # by freshness INSIDE the band. Two rows whose meaning is within 1% are a tie
    # that age may break; a clear semantic winner is never displaced by a newer,
    # worse row. The old absolute blend added w*recency to every row, so it
    # reordered pairs whose cosine differed by up to w/(1-w) ~ 0.05 - dense at the
    # top-k boundary - and cost 14 points against pure-cosine truth.
    _RECENCY_BAND: float = 0.0005

    # Why recency reads the wall clock and not the chain (measured 2026-10-28).
    # The idea was right - Immortus already carries the ordered 4D layer - so it was
    # given a fair A/B in the bench, not just a correlation: same ranker, same
    # candidates, the clock swapped (h_events calibrated from the store's density).
    #   research  live 0.9658 = 0.9658   shipped 0.9950 > 0.9925
    #   turn      live 0.9867 > 0.9842   shipped 0.9967 > 0.9933
    #   global    live 0.9692 < 0.9700   shipped 0.9892 > 0.9850
    # The events clock is never better in any filter that matters, and the reason is
    # structural: a chunk newer than the last chain row has distance 0, so every
    # such chunk gets the SAME maximum recency - the clock goes flat exactly at the
    # newest end, which is where recency is supposed to discriminate. Fixing that
    # means falling back to the wall clock for the tail, i.e. keeping both clocks.
    # Re-measure only if the chain becomes the only clock (imported history with no
    # timestamps).

    # Chunks retrieved this many times are promoted to crystallization candidates.
    _CRYSTALLIZE_THRESHOLD: int = 5

    # Zone vocabulary (PACMAN.md Dimension 1)
    _ZONE_TRUSTED:   str = "trusted"    # user's own conversation
    _ZONE_TOOL:      str = "tool"       # DER / tool execution outputs
    _ZONE_REFERENCE: str = "reference"  # external content (future)
    _ZONE_SYSTEM:    str = "system"     # IRIS internals (future)

    # Default zone per chunk_type
    _CHUNK_TYPE_ZONE: dict = {
        "context_fragment": "trusted",
        "der_output":       "tool",
    }
    
    def __init__(self, db_path: str, biometric_key: bytes):
        """
        Initialize EpisodicStore.
        
        Args:
            db_path: Path to the SQLite database file
            biometric_key: 32-byte encryption key
        """
        self.db_path = db_path
        self.biometric_key = biometric_key
        self._db: Optional[Connection] = None
        self._embed = EmbeddingService()

        # Optional Mycelium reference — injected by MemoryInterface after init (Req 13.6)
        self._mycelium: Any = None

        # Token budgeting for context retrieval (chars -> tokens estimate).
        self._CHARS_PER_TOKEN: int = 4  # ~4 chars per token (English, conservative)

        # Initialize schema on first access
        self._init_schema()

        # Initialise the global ReindexManager for dual-read support
        from backend.memory.reindex import init_reindex_manager
        init_reindex_manager(self.db_path, self.biometric_key)

        logger.info("[EpisodicStore] Initialized")
    
    def _cosine_similarity(self, vec1: List[float], vec2: List[float]) -> float:
        """
        Calculate cosine similarity between two vectors.
        
        Args:
            vec1: First vector
            vec2: Second vector
            
        Returns:
            Cosine similarity (-1 to 1, where 1 is identical)
        """
        if len(vec1) != len(vec2):
            return 0.0
        
        dot_product = sum(a * b for a, b in zip(vec1, vec2))
        norm1 = math.sqrt(sum(a * a for a in vec1))
        norm2 = math.sqrt(sum(b * b for b in vec2))
        
        if norm1 == 0 or norm2 == 0:
            return 0.0
        
        return dot_product / (norm1 * norm2)
    
    def _find_duplicate(
        self,
        embedding: List[float],
        embedding_backend: str,
    ) -> Optional[Tuple[str, float]]:
        """
        Find if a similar episode already exists.

        Uses compare_embeddings for cross-space safe comparison.
        Cross-space candidates are silently skipped (no crash, no match).

        Args:
            embedding: The embedding to check
            embedding_backend: The backend that produced the embedding

        Returns:
            Tuple of (episode_id, similarity) if duplicate found, None otherwise
        """
        try:
            # Get all episode embeddings (with limit for performance)
            rows = self.db.execute("""
                SELECT id, embedding, outcome_score, embedding_backend
                FROM episodes
                ORDER BY timestamp DESC
                LIMIT 100
            """).fetchall()

            best_match = None
            best_similarity = 0.0

            for row in rows:
                try:
                    stored_embedding = _unpack_embedding(row[1])
                    if not stored_embedding:
                        continue
                    stored_backend = row[3] or BACKEND_BGE
                    try:
                        similarity = compare_embeddings(
                            embedding, embedding_backend,
                            stored_embedding, stored_backend,
                        )
                    except CrossSpaceComparisonError:
                        continue  # different space → not a duplicate

                    if similarity > best_similarity:
                        best_similarity = similarity
                        best_match = (row[0], similarity)

                    if similarity >= self.DEDUP_THRESHOLD:
                        return (row[0], similarity)
                except (json.JSONDecodeError, TypeError):
                    continue

            return best_match if best_match and best_match[1] >= self.DEDUP_THRESHOLD else None

        except Exception as e:
            logger.warning(f"[EpisodicStore] Error finding duplicate: {e}")
            return None
    
    @property
    def db(self) -> Connection:
        """Get database connection (lazy initialization)."""
        if self._db is None:
            self._db = open_encrypted_memory(self.db_path, self.biometric_key)
        return self._db
    
    def _init_schema(self) -> None:
        """Initialize database schema for episodes and context chunks."""
        self.db.executescript("""
            CREATE TABLE IF NOT EXISTS episodes (
                id                 TEXT PRIMARY KEY,
                session_id         TEXT NOT NULL,
                task_summary       TEXT NOT NULL,
                full_content       TEXT,
                tool_sequence      TEXT,
                outcome_score      REAL DEFAULT 0.0,
                outcome_type       TEXT NOT NULL,
                failure_reason     TEXT,
                user_corrected     INTEGER DEFAULT 0,
                user_confirmed     INTEGER DEFAULT 0,
                duration_ms        INTEGER DEFAULT 0,
                tokens_used        INTEGER DEFAULT 0,
                model_id           TEXT DEFAULT '',
                source_channel     TEXT DEFAULT 'websocket',
                node_id            TEXT DEFAULT 'local',
                origin             TEXT DEFAULT 'local',
                embedding          BLOB,
                embedding_backend  TEXT NOT NULL DEFAULT 'bge-m3',
                timestamp          TEXT DEFAULT CURRENT_TIMESTAMP
            );

            CREATE INDEX IF NOT EXISTS idx_ep_session   ON episodes(session_id);
            CREATE INDEX IF NOT EXISTS idx_ep_type      ON episodes(outcome_type);
            CREATE INDEX IF NOT EXISTS idx_ep_score     ON episodes(outcome_score);
            CREATE INDEX IF NOT EXISTS idx_ep_node      ON episodes(node_id);
            CREATE INDEX IF NOT EXISTS idx_ep_origin    ON episodes(origin);
            CREATE INDEX IF NOT EXISTS idx_ep_timestamp ON episodes(timestamp);

            -- Option B: Pacman context fragmentation store (PACMAN.md §Biological Fragmentation)
            -- Raw conversation turns and DER outputs are chunked + embedded here.
            -- retrieve_context_chunks() pulls semantically relevant fragments back
            -- into the context window instead of a blind rolling-window crop.
            --
            -- Zone taxonomy matches PACMAN.md §Dimension 1:
            --   trusted   — user's own conversation turns (default)
            --   tool      — verified DER/tool execution outputs
            --   reference — external content (future)
            --   system    — IRIS internals (future)
            --
            -- retrieval_count tracks usage frequency for the crystallization pathway:
            -- frequently-retrieved chunks contribute to landmark formation.
            CREATE TABLE IF NOT EXISTS context_chunks (
                id                 TEXT PRIMARY KEY,
                session_id         TEXT NOT NULL,
                chunk_type         TEXT NOT NULL DEFAULT 'context_fragment',
                zone               TEXT NOT NULL DEFAULT 'trusted',
                content            TEXT NOT NULL,
                embedding          BLOB,
                embedding_backend  TEXT NOT NULL DEFAULT 'bge-m3',
                retrieval_count    INTEGER NOT NULL DEFAULT 0,
                -- D4d / REQ-23 mediator work: the tool that produced this
                -- fragment (pacman_fragment.py). NULL for conversational
                -- fragments and rows written before this column existed.
                tool_name          TEXT,
                timestamp          TEXT DEFAULT CURRENT_TIMESTAMP
            );

            CREATE INDEX IF NOT EXISTS idx_chunk_session  ON context_chunks(session_id);
            CREATE INDEX IF NOT EXISTS idx_chunk_type     ON context_chunks(chunk_type);
            CREATE INDEX IF NOT EXISTS idx_chunk_zone     ON context_chunks(zone);
            CREATE INDEX IF NOT EXISTS idx_chunk_ts       ON context_chunks(timestamp);
            CREATE INDEX IF NOT EXISTS idx_chunk_usage    ON context_chunks(retrieval_count);
            -- retrieve_context_chunks (session_id = ? AND zone IN (...)
            -- ORDER BY timestamp DESC LIMIT 200) used idx_chunk_session and
            -- then SORTED every row of the session: 12,295 rows with their
            -- embedding blobs for session_iris. Warm 0.08 s; on a cold disk it
            -- held a direct reply ~100 s (stack dumps, 2026-10-12). With the
            -- timestamp in the index (and the zone checked in it) the walk
            -- stops at the 200th match.
            CREATE INDEX IF NOT EXISTS idx_chunks_session_ts_zone
                ON context_chunks(session_id, timestamp, zone);
            -- fragment_and_store's dedup read (session_id = ? AND
            -- chunk_type = ? ORDER BY timestamp DESC LIMIT 50). With only the
            -- index above, the planner walked the session newest-first and
            -- tested chunk_type row by row, so a rare type (der_failure: 104
            -- of ~11.9k session_iris rows) read most of the session: a failed
            -- step's note held the DER loop 56 s before its recovery started
            -- (stack dumps, conv-1573, 2026-10-12). Both equalities plus the
            -- order in one index: the walk stops at the 50th match.
            CREATE INDEX IF NOT EXISTS idx_chunks_session_type_ts
                ON context_chunks(session_id, chunk_type, timestamp);
            -- retrieve_context_chunks' "newest 200" leg with NO session
            -- (chunk_type IN (?) AND zone IN (?) ORDER BY timestamp DESC
            -- LIMIT 200) - every DER step's memory facts run it. The planner
            -- used idx_chunk_zone: zone 'trusted' holds 59.7k rows (57.5k
            -- document_data), all read with their blobs and sorted to keep
            -- 200 context_fragment rows: 1,199 ms warm per step, ~1.5-1.9 s of
            -- the step prelude (2026-11-22, c10/c15 under their standards).
            CREATE INDEX IF NOT EXISTS idx_chunks_type_zone_ts
                ON context_chunks(chunk_type, zone, timestamp);
        """)
        self.db.commit()
        self._migrate_chunk_schema()
        self._migrate_embedding_backend()
        self._init_chunk_fts()
        logger.debug("[EpisodicStore] Schema initialized")

    def _init_chunk_fts(self) -> None:
        """REQ-3: keep an FTS5 index over chunk text. Never blocks a recall.

        The index itself is created here (cheap, ``IF NOT EXISTS``); a store that
        predates it is rebuilt from the content table ON A LANE at first open -
        measured 2026-10-27: 146,973 chunks, no FTS object at all. A test store
        (not owned by the one writer) is skipped: a rebuild racing a test's
        inserts would make the test's own fixture non-deterministic; the
        backfill is covered directly by its contract test.
        """
        try:
            from backend.memory import chunk_fts
            from backend.memory.db import owns_store

            if not chunk_fts.ensure_schema(self.db):
                return
            indexed, total = chunk_fts.counts(self.db)
            if total <= 0 or indexed == total or not owns_store(self.db):
                return
            from backend.utils.durability_queue import lane

            lane("memory_fts").submit("chunk-fts-backfill", chunk_fts.backfill, self.db)
            logger.info(
                "[EpisodicStore] FTS backfill queued (%d indexed of %d chunks)",
                indexed, total,
            )
        except Exception as exc:  # noqa: BLE001 - AC4: recall stays meaning-only
            logger.warning("[EpisodicStore] FTS init skipped: %s", exc)

    def _migrate_chunk_schema(self) -> None:
        """Add columns introduced in the Pacman lifecycle upgrade to existing DBs.

        SQLite does not support IF NOT EXISTS on ALTER TABLE, so we probe the
        column list and only issue ALTER TABLE when the column is absent.
        """
        existing = {
            row[1]
            for row in self.db.execute(
                "PRAGMA table_info(context_chunks)"
            ).fetchall()
        }
        migrations = [
            ("zone",            "TEXT NOT NULL DEFAULT 'trusted'"),
            ("retrieval_count", "INTEGER NOT NULL DEFAULT 0"),
            # D4d: pacman_fragment.py call sites have passed tool_name=... to
            # fragment_and_store() since the REQ-23 mediator work, but the
            # column never got an idempotent migration for existing stores —
            # every call raised "unexpected keyword argument 'tool_name'"
            # before the column even mattered. Preserves existing rows (NULL).
            ("tool_name",       "TEXT"),
            # REQ-4 AC1 (T14): the compact recall forms beside the float.
            # vec_fp = 128-byte sign bitmap (the index form), vec_i8 = 1,024-byte
            # symmetric int8 code, vec_scale = its one float. Filled by
            # scripts/compress_vectors.py; the float is kept only for a chunk
            # type where int8 loses more than 0.02 recall@10.
            ("vec_fp",          "BLOB"),
            ("vec_i8",          "BLOB"),
            ("vec_scale",       "REAL"),
            # REQ-4 AC2 (T15): a folded near-duplicate points at its canonical
            # row; recall reads folded_into IS NULL only (fold_chunks.py).
            ("folded_into",      "TEXT"),
        ]
        for col, col_def in migrations:
            if col not in existing:
                try:
                    self.db.execute(
                        f"ALTER TABLE context_chunks ADD COLUMN {col} {col_def}"
                    )
                    self.db.commit()
                    logger.info(f"[EpisodicStore] Migrated context_chunks: added {col}")
                except Exception as e:
                    logger.warning(f"[EpisodicStore] Migration warning ({col}): {e}")
    
    def _migrate_embedding_backend(self) -> None:
        """Add embedding_backend column to tables that store embeddings.

        Safe to run multiple times — probes PRAGMA table_info before each
        ALTER TABLE so re-running on an already-migrated DB is a no-op.
        """
        existing_ep = {
            row[1]
            for row in self.db.execute(
                "PRAGMA table_info(episodes)"
            ).fetchall()
        }
        if "embedding_backend" not in existing_ep:
            try:
                self.db.execute(
                    "ALTER TABLE episodes ADD COLUMN embedding_backend"
                    " TEXT NOT NULL DEFAULT 'bge-m3'"
                )
                self.db.commit()
                logger.info("[EpisodicStore] Migrated episodes: added embedding_backend")
            except Exception as e:
                logger.warning(
                    "[EpisodicStore] Migration warning (episodes.embedding_backend): %s", e
                )

        existing_cc = {
            row[1]
            for row in self.db.execute(
                "PRAGMA table_info(context_chunks)"
            ).fetchall()
        }
        if "embedding_backend" not in existing_cc:
            try:
                self.db.execute(
                    "ALTER TABLE context_chunks ADD COLUMN embedding_backend"
                    " TEXT NOT NULL DEFAULT 'bge-m3'"
                )
                self.db.commit()
                logger.info("[EpisodicStore] Migrated context_chunks: added embedding_backend")
            except Exception as e:
                logger.warning(
                    "[EpisodicStore] Migration warning (context_chunks.embedding_backend): %s", e
                )

    def store(self, episode: Episode, score: float) -> str:
        """
        Persist an episode with its embedding.

        Implements deduplication: if a similar episode already exists
        (cosine similarity >= DEDUP_THRESHOLD), it will be updated instead
        of creating a duplicate.

        Args:
            episode: The episode to store
            score: Outcome score (0.0-1.0)

        Returns:
            The ID of the stored episode (new or existing)
        """
        # Generate embedding for task summary with provenance
        meta = self._embed.encode_with_meta(episode.task_summary)
        embedding = meta.vector
        embedding_backend = meta.backend
        embedding_blob = _pack_embedding(embedding)

        # Check for duplicates
        duplicate = self._find_duplicate(embedding, embedding_backend)
        if duplicate:
            episode_id, similarity = duplicate
            # Update existing episode with new information.
            # DER Phase 0 (D0.5): use EWMA for outcome_score (so failure can ratchet
            # DOWN, not just up) and update outcome_type to the latest value (so the
            # memory can UNLEARN a previously-successful pattern). This is the
            # anti-forgetting-with-provenance fix.
            app_write(self.db, """
                UPDATE episodes SET
                    task_summary = ?,
                    -- bounded: the newest 20,000 chars (every duplicate appended
                    -- its whole content - one row reached 321 KB and its
                    -- rewrite took 1.9 s, live 2026-10-04)
                    full_content = substr(full_content || ?, -20000),
                    outcome_score = (0.7 * outcome_score) + (0.3 * ?),
                    outcome_type = ?,
                    user_corrected = MAX(user_corrected, ?),
                    user_confirmed = MAX(user_confirmed, ?),
                    embedding_backend = ?,
                    timestamp = CURRENT_TIMESTAMP
                WHERE id = ?
            """, (
                episode.task_summary,
                f"\n---\n{episode.full_content}",
                score,
                episode.outcome_type,
                int(episode.user_corrected),
                int(episode.user_confirmed),
                embedding_backend,
                episode_id
            ))
            logger.debug(f"[EpisodicStore] Updated duplicate episode {episode_id[:8]}... (similarity: {similarity:.3f})")
            return episode_id

        # No duplicate found - insert new episode
        episode_id = str(uuid.uuid4())

        app_write(self.db, """
            INSERT INTO episodes
            (id, session_id, task_summary, full_content, tool_sequence,
             outcome_score, outcome_type, failure_reason, user_corrected,
             user_confirmed, duration_ms, tokens_used, model_id,
             source_channel, node_id, origin, embedding, embedding_backend)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (
            episode_id,
            episode.session_id,
            episode.task_summary,
            episode.full_content,
            json.dumps(episode.tool_sequence),
            score,
            episode.outcome_type,
            episode.failure_reason,
            int(episode.user_corrected),
            int(episode.user_confirmed),
            episode.duration_ms,
            episode.tokens_used,
            episode.model_id,
            episode.source_channel,
            episode.node_id,
            episode.origin,
            embedding_blob,
            embedding_backend
        ))

        # Mycelium: index this episode against the current coordinate state (Req 13.6)
        if self._mycelium is not None:
            try:
                # Kyudo: an episode is the user's own task (HyphaChannel.USER).
                # It was None on 2,850 of 2,850 live rows, so the resonance
                # channel weight never applied.
                self._mycelium.episode_indexer.index_episode(
                    episode_id=episode_id,
                    session_id=episode.graph_session_id or episode.session_id,
                    source_channel=3,
                )
            except Exception:
                pass  # MUST NOT block episode storage

        logger.debug(f"[EpisodicStore] Stored new episode {episode_id[:8]}... (score: {score})")
        return episode_id
    
    def retrieve_similar(
        self,
        task: str,
        limit: int = 3,
        min_score: float = 0.6,
        session_id: Optional[str] = None
    ) -> List[Dict[str, Any]]:
        """
        Find top-N semantically similar successful episodes.
        
        Uses cosine similarity on embeddings for semantic search.
        
        Args:
            task: The task query
            limit: Maximum number of results
            min_score: Minimum outcome score to include
            session_id: If provided, restrict results to this session/thread
                (REQ-32: per-thread memory isolation — prevents cross-thread
                recall of one conversation's episodes into another).
        
        Returns:
            List of similar episode dictionaries, sorted by similarity
        """
        # Check if dual-read is needed (migration active). Once the migration
        # is COMPLETE the old space is empty, so dual-read would only probe a
        # dead backend on every search — treat "complete" like "idle".
        rm = get_reindex_manager()
        if rm is not None and rm.progress().get("state", "idle") not in ("idle", "complete"):
            return rm.search_episodes(
                query=task, limit=limit, min_score=min_score,
                session_id=session_id,
            )

        # Get embedding for query with provenance
        meta = self._embed.encode_with_meta(task)
        query_embedding = meta.vector
        query_backend = meta.backend

        # Get all successful episodes with embeddings (never a forgotten strand's)
        _gone_sql, _gone = _forget_filter(self.db)
        if session_id is not None:
            rows = self.db.execute("""
                SELECT id, task_summary, tool_sequence, outcome_score,
                       embedding, embedding_backend
                FROM episodes
                WHERE outcome_score >= ? AND outcome_type = 'success'
                  AND session_id = ?
            """ + _gone_sql, (min_score, session_id, *_gone)).fetchall()
        else:
            rows = self.db.execute("""
                SELECT id, task_summary, tool_sequence, outcome_score,
                       embedding, embedding_backend
                FROM episodes
                WHERE outcome_score >= ? AND outcome_type = 'success'
            """ + _gone_sql, (min_score, *_gone)).fetchall()

        # Calculate similarity for each episode
        scored_episodes = []
        for row in rows:
            try:
                stored_embedding = _unpack_embedding(row[4])
                if not stored_embedding:
                    continue
                stored_backend = row[5] or BACKEND_BGE
                try:
                    similarity = compare_embeddings(
                        query_embedding, query_backend,
                        stored_embedding, stored_backend,
                    )
                except CrossSpaceComparisonError:
                    continue  # different space, skip silently
                scored_episodes.append((similarity, {
                    "id": row[0],
                    "task_summary": row[1],
                    "tool_sequence": json.loads(row[2] or "[]"),
                    "outcome_score": row[3],
                    "similarity": round(similarity, 3)
                }))
            except (json.JSONDecodeError, TypeError):
                continue
        
        # Sort by similarity (highest first) and select top N
        scored_episodes.sort(key=lambda x: x[0], reverse=True)
        results = [ep for _, ep in scored_episodes[:limit]]

        # Mycelium: augment with coordinate resonance (Req 11.6–11.8)
        if self._mycelium is not None and results:
            try:
                # Annotate with cosine_score and outcome fields for resonance scoring
                for ep in results:
                    ep.setdefault("cosine_score", ep.get("similarity", 0.0))
                    ep.setdefault("outcome", "success")
                    ep.setdefault("episode_id", ep.get("id", ""))
                results = self._mycelium.resonance_scorer.augment_retrieval(
                    session_id="",   # No active session context here; best-effort
                    candidates=results,
                )
            except Exception:
                pass  # Fallback to cosine-only ranking on any error

        logger.debug(f"[EpisodicStore] Found {len(results)} similar episodes for task: {task[:50]}...")
        return results
    
    def retrieve_failures(
        self,
        task: str,
        limit: int = 2,
        session_id: Optional[str] = None,
        min_score: float = 0.5,
    ) -> List[Dict[str, Any]]:
        """
        Find top-N semantically similar failure episodes for warnings.
        
        Uses cosine similarity to find failures most relevant to current task.
        Only failures at ``min_score`` or above count (V12, measured
        2026-10-02 on the live store, lfm25-emb-350m: unrelated failures top
        out at 0.27, median ~0.04; a related task scores 0.4-0.55, the same
        task 0.87). With no floor, the 2 nearest failures - unrelated ones -
        reached every planning prompt as "WARNINGS FROM PAST FAILURES".
        
        Args:
            task: The task query
            limit: Maximum number of results
            session_id: If provided, restrict results to this session/thread
                (REQ-32: per-thread memory isolation).
        
        Returns:
            List of failure episode dictionaries, sorted by similarity
        """
        # Check if dual-read is needed (migration active). Once the migration
        # is COMPLETE the old space is empty, so dual-read would only probe a
        # dead backend on every search — treat "complete" like "idle".
        rm = get_reindex_manager()
        if rm is not None and rm.progress().get("state", "idle") not in ("idle", "complete"):
            return [
                ep for ep in rm.search_failures(
                    query=task, limit=limit, session_id=session_id,
                )
                if float(ep.get("similarity", 1.0) or 0.0) >= min_score
            ]

        # Get embedding for query with provenance
        meta = self._embed.encode_with_meta(task)
        query_embedding = meta.vector
        query_backend = meta.backend

        # Get all failures with embeddings (never a forgotten strand's)
        _gone_sql, _gone = _forget_filter(self.db)
        if session_id is not None:
            rows = self.db.execute("""
                SELECT id, task_summary, failure_reason, embedding, embedding_backend
                FROM episodes
                WHERE outcome_type = 'failure' AND session_id = ?
            """ + _gone_sql, (session_id, *_gone)).fetchall()
        else:
            rows = self.db.execute("""
                SELECT id, task_summary, failure_reason, embedding, embedding_backend
                FROM episodes
                WHERE outcome_type = 'failure'
            """ + _gone_sql, tuple(_gone)).fetchall()

        # Calculate similarity for each failure
        scored_failures = []
        for row in rows:
            try:
                stored_embedding = _unpack_embedding(row[3])
                if not stored_embedding:
                    continue
                stored_backend = row[4] or BACKEND_BGE
                try:
                    similarity = compare_embeddings(
                        query_embedding, query_backend,
                        stored_embedding, stored_backend,
                    )
                except CrossSpaceComparisonError:
                    continue
                scored_failures.append((similarity, {
                    "task_summary": row[1],
                    "failure_reason": row[2],
                    "similarity": round(similarity, 3)
                }))
            except (json.JSONDecodeError, TypeError):
                continue
        
        # Sort by similarity (highest first) and return top N
        scored_failures.sort(key=lambda x: x[0], reverse=True)
        
        results = [ep for sim, ep in scored_failures if sim >= min_score][:limit]
        
        logger.debug(f"[EpisodicStore] Found {len(results)} similar failures for task: {task[:50]}...")
        return results
    
    def assemble_episodic_context(self, task: str, session_id: Optional[str] = None) -> str:
        """
        Format episodic context for injection into prompts.
        
        Args:
            task: The current task
            session_id: If provided, restrict recalled episodes to this
                session/thread (REQ-32: per-thread memory isolation — a new
                conversation thread must not surface another thread's episodes).
        
        Returns:
            Formatted episodic context string
        """
        successes = self.retrieve_similar(task, limit=3, min_score=0.6, session_id=session_id)
        failures = self.retrieve_failures(task, limit=2, session_id=session_id)

        # Mycelium: use resonance-aware format_context which omits suppressed successes
        # and always includes failure warnings (Req 11.11)
        if self._mycelium is not None:
            try:
                # Annotate failure candidates for resonance scorer
                for ep in failures:
                    ep.setdefault("cosine_score", ep.get("similarity", 0.0))
                    ep.setdefault("outcome", "failure")
                    ep.setdefault("episode_id", ep.get("id", ""))
                    ep.setdefault("summary", f"{ep.get('task_summary', '')} — {ep.get('failure_reason', '')}")
                for ep in successes:
                    ep.setdefault("summary", ep.get("task_summary", ""))
                _ctx = self._mycelium.resonance_scorer.format_context(successes, failures)
                # RC8 FIX: also surface proven tool sequences (Mycelium path).
                _seq_lines = []
                for ep in successes:
                    _seq = ep.get("tool_sequence") or []
                    if _seq:
                        _seq_lines.append(
                            f"  - {ep.get('task_summary', '')}: "
                            + " → ".join(str(s.get("tool", "?")) for s in _seq[:6])
                        )
                if _seq_lines:
                    _ctx += "\nPROVEN SEQUENCES:\n" + "\n".join(_seq_lines)
                return _ctx
            except Exception:
                pass  # Fallback to plain format below

        # Plain format (used when Mycelium is not available)
        parts = []
        if successes:
            parts.append("RELEVANT PAST SUCCESSES:")
            for ep in successes:
                parts.append(f"  - {ep['task_summary']} (score: {ep['outcome_score']})")
                # RC8 FIX: surface the proven tool_sequence so the planner can
                # replay a known-good method instead of re-deriving it.
                _seq = ep.get("tool_sequence") or []
                if _seq:
                    _names = " → ".join(str(s.get("tool", "?")) for s in _seq[:6])
                    parts.append(f"    PROVEN SEQUENCE: {_names}")
        if failures:
            parts.append("WARNINGS FROM PAST FAILURES:")
            for ep in failures:
                parts.append(f"  - {ep['task_summary']}: {ep['failure_reason']}")
        return "\n".join(parts)
    
    # ── Option B: Pacman fragmentation ───────────────────────────────────────

    def fragment_and_store(
        self,
        content: str,
        session_id: str,
        chunk_type: str = "context_fragment",
        zone: Optional[str] = None,
        tool_name: Optional[str] = None,
        keep_float: bool = True,
    ) -> List[str]:
        """
        Digest raw text into overlapping vector chunks and store in context_chunks.

        This is the Pacman mechanism (PACMAN.md §Biological Fragmentation):
        content is split into fixed-size chunks with overlap, each embedded and
        stored with zone classification matching PACMAN.md Dimension 1.
        A byte-identical repeat at >= _FRAG_DEDUP_THRESHOLD is skipped. A
        context_fragment whose text CHANGED but stays near-duplicate supersedes
        the older row (it is folded into the new one), so a re-taught fact wins.
        Uses batch insert (executemany) for efficiency.

        Args:
            content:    Raw text to fragment.
            session_id: Session that produced this content.
            chunk_type: 'context_fragment' (conversation) | 'der_output' (DER step).
            zone:       PACMAN zone override. Defaults: context_fragment → 'trusted',
                        der_output → 'tool'.  Pass explicitly to override.
            tool_name:  D4d — the REQ-23 mediator call sites (pacman_fragment.py)
                        pass the originating tool so a fragment can be traced
                        back to the tool that produced it. Optional; NULL on
                        rows written before this column existed or by callers
                        that omit it.

        Returns:
            List of stored chunk IDs (empty on error or empty input).
        """
        _zone = zone or self._CHUNK_TYPE_ZONE.get(chunk_type, self._ZONE_TRUSTED)
        if not content or not content.strip():
            return []

        text = content.strip()
        # Split into overlapping windows
        chunks: List[str] = []
        step = self._CHUNK_MAX_CHARS - self._CHUNK_OVERLAP
        if len(text) <= self._CHUNK_MAX_CHARS:
            chunks = [text]
        else:
            pos = 0
            while pos < len(text):
                chunk = text[pos: pos + self._CHUNK_MAX_CHARS]
                if len(chunk) >= self._CHUNK_MIN_CHARS:
                    chunks.append(chunk)
                pos += step

        stored_ids: List[str] = []
        batch_rows: List[Tuple] = []
        # REQ-12 AC2: new chunk id -> the older near-duplicates it supersedes.
        supersede: Dict[str, List[str]] = {}

        for chunk in chunks:
            chunk = chunk.strip()
            # REQ-12 AC2: a user turn keeps a 10-char floor (a name is a fact);
            # every other chunk type keeps the sliver floor.
            _min_chars = (
                self._USER_CHUNK_MIN_CHARS
                if chunk_type == "context_fragment"
                else self._CHUNK_MIN_CHARS
            )
            if len(chunk) < _min_chars:
                continue

            meta = self._embed.encode_with_meta(chunk)
            embedding = meta.vector
            chunk_backend = meta.backend

            # Dedup: compare against recent chunks in this session.
            # REQ-12 AC2: a near-duplicate context_fragment whose TEXT changed is
            # SUPERSEDED - the newest statement is stored and the older row is
            # folded into it, so a re-taught fact updates instead of being
            # silently skipped. An identical repeat is still skipped (nothing to
            # update). Other chunk types keep the skip.
            dup_ids: List[str] = []
            exact_repeat = False
            try:
                # REQ-12 AC2 (T48, 2026-10-29): a taught fact must supersede the
                # SAME fact from an EARLIER CONVERSATION. Scoping the window to
                # this session meant a re-taught colour could never fold the
                # previous run's near-identical row, so five "fern-green-XXXX"
                # chunks competed and the answer averaged them ("Green - though
                # one tool result reported blue"). A context_fragment therefore
                # compares against the newest fragments of the whole store;
                # every other chunk type keeps the per-session window.
                if chunk_type == "context_fragment":
                    rows = self.db.execute(
                        """SELECT id, content, embedding, embedding_backend, vec_i8, vec_scale
                           FROM context_chunks
                           WHERE chunk_type = ? AND folded_into IS NULL
                           ORDER BY timestamp DESC LIMIT 50""",
                        (chunk_type,),
                    ).fetchall()
                else:
                    rows = self.db.execute(
                        """SELECT id, content, embedding, embedding_backend, vec_i8, vec_scale
                           FROM context_chunks
                           WHERE session_id = ? AND chunk_type = ? AND folded_into IS NULL
                           ORDER BY timestamp DESC LIMIT 50""",
                        (session_id, chunk_type),
                    ).fetchall()
                for row in rows:
                    try:
                        if chunk_type == "context_fragment" and row[1] == chunk:
                            dup_ids = [row[0]]
                            exact_repeat = True
                            break
                        # REQ-12 AC2 (T48): the SAME fact with a new VALUE is a
                        # supersede even when cosine stays under the threshold
                        # (measured 0.8854 on the live colour statements). This
                        # runs first and needs no embedding.
                        if (
                            chunk_type == "context_fragment"
                            and _same_fact_text(chunk, str(row[1] or ""))
                        ):
                            dup_ids.append(row[0])
                            continue
                        # REQ-4 AC1: the float may be gone; the int8 code stands for it
                        stored_emb = vector_quant.vector_of(row[2], row[4], row[5])
                        stored_backend = row[3] or BACKEND_BGE
                        if stored_emb:
                            try:
                                sim = compare_embeddings(
                                    embedding, chunk_backend,
                                    stored_emb, stored_backend,
                                )
                                if sim >= self._FRAG_DEDUP_THRESHOLD:
                                    dup_ids.append(row[0])
                                    if chunk_type != "context_fragment":
                                        break
                            except CrossSpaceComparisonError:
                                continue
                    except Exception:
                        continue
            except Exception as exc:  # dedup failure is non-fatal; store anyway
                logger.warning("[EpisodicStore] dedup read failed session=%s type=%s: %r",
                               session_id, chunk_type, exc)

            if dup_ids and chunk_type != "context_fragment":
                stored_ids.append(dup_ids[0])
                continue
            if exact_repeat:
                # byte-identical repeat: nothing new to remember
                stored_ids.append(dup_ids[0])
                continue

            chunk_id = str(uuid.uuid4())
            # REQ-9 AC6: a caller that proved int8 == float for its chunk type (the
            # bench reads delta 0.0 on every type) may decline the 4 KB float. The
            # int8 code + fingerprint below are the recall forms either way.
            embedding_blob = _pack_embedding(embedding) if keep_float else None
            # REQ-4 AC1: write the compact forms with the row, so every chunk
            # written from now on can lose its float without a backfill.
            try:
                _fp, _i8, _scale = vector_quant.compress(embedding)
            except Exception:
                _fp = _i8 = _scale = None
            batch_rows.append((chunk_id, session_id, chunk_type, _zone, chunk,
                               embedding_blob, chunk_backend, tool_name, _fp, _i8, _scale))
            stored_ids.append(chunk_id)
            if dup_ids:
                # a changed near-duplicate: the older row folds into this one
                supersede[chunk_id] = dup_ids

        # Batch insert all non-duplicate chunks
        # Session-326: locked-DB retry — a burst of concurrent DER writers
        # outlasts busy_timeout, so the batch and each fallback row retry
        # a locked DB instead of dropping chunks on the first clash.
        if batch_rows and owns_store(self.db):
            # One writer: the native writer commits the batch in one transaction.
            for row in batch_rows:
                app_write(
                    self.db,
                    """INSERT INTO context_chunks
                       (id, session_id, chunk_type, zone, content, embedding, embedding_backend, tool_name,
                        vec_fp, vec_i8, vec_scale)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    row,
                )
        elif batch_rows:
            def _batch326() -> None:
                with self.db:
                    self.db.executemany(
                        """INSERT INTO context_chunks
                           (id, session_id, chunk_type, zone, content, embedding, embedding_backend, tool_name,
                            vec_fp, vec_i8, vec_scale)
                           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                        batch_rows
                    )

            try:
                locked_retry(_batch326, label="episodic.fragment_batch")
            except Exception as e:
                logger.warning(f"[EpisodicStore] batch chunk store error: {e}")
                # Fallback: store individually
                for row in batch_rows:
                    def _row326(_r=row):
                        self.db.execute(
                            """INSERT INTO context_chunks
                               (id, session_id, chunk_type, zone, content, embedding, embedding_backend, tool_name,
                                vec_fp, vec_i8, vec_scale)
                               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                            _r
                        )
                        self.db.commit()

                    try:
                        locked_retry(_row326, label="episodic.fragment_row")
                    except Exception as e2:
                        logger.warning(f"[EpisodicStore] individual chunk store error: {e2}")

        # REQ-12 AC2: the newest statement wins. Fold each older near-duplicate
        # into the row just written (a reference, not a delete) so the superseded
        # value stops competing in recall. Never folds a pinned chunk (REQ-4 AC2)
        # and never crosses a Kyudo zone.
        if supersede:
            try:
                from backend.memory.fold_chunks import pinned_chunk_ids

                _pinned = pinned_chunk_ids(self.db)
            except Exception as _pin_exc:
                # Unknown pins = do not fold this round (2026-11-09 audit): an
                # empty set here silently folded PINNED chunks. Skipping only
                # leaves the older rows competing until the next write.
                logger.warning(
                    "[EpisodicStore] pinned-chunk read failed, supersede fold skipped: %r",
                    _pin_exc)
                supersede = {}
            for new_id, old_ids in supersede.items():
                _foldable = [oid for oid in old_ids if oid not in _pinned]
                if not _foldable:
                    continue
                try:
                    app_write(
                        self.db,
                        "UPDATE context_chunks SET folded_into = ? "
                        f"WHERE id IN ({','.join('?' * len(_foldable))}) "
                        "AND folded_into IS NULL AND zone = ?",
                        tuple([new_id] + _foldable + [_zone]),
                    )
                except Exception as exc:  # noqa: BLE001 - the new row still stands
                    logger.warning(
                        "[EpisodicStore] supersede fold failed new=%s: %r",
                        new_id[:8], exc)

        # CLM-5 AC7 (T4.4): keep the thread's L1 row current - L1 had no live
        # writer, so its rows froze on 2026-11-01. The vectors are the ones just
        # written; note_chunks never raises.
        if batch_rows and session_id:
            from backend.memory import levels as _levels

            _levels.note_chunks(self.db, session_id, [(r[9], r[10]) for r in batch_rows])

        logger.debug(
            f"[EpisodicStore] fragment_and_store: {len(stored_ids)} chunks "
            f"stored for session={session_id[:8]} type={chunk_type}"
        )
        return stored_ids

    def retrieve_context_chunks(
        self,
        query: str,
        session_id: Optional[str] = None,
        limit: int = 6,
        min_similarity: float = 0.25,
        chunk_types: Optional[List[str]] = None,
        zones: Optional[List[str]] = None,
        max_context_tokens: Optional[int] = None,
        since: Optional[Any] = None,
        until: Optional[Any] = None,
        tool_name: Optional[str] = None,
        with_meta: bool = False,
        ids_out: Optional[list] = None,
    ) -> List[Any]:
        """
        Retrieve the most semantically relevant context chunks for a query.

        ``ids_out`` (CLM T1.2): when a list is passed it receives the row ids
        (``context_chunks.id``) of the returned items, in the returned order,
        in the plain and the ``with_meta`` shapes and on the reindex branch.
        It adds no statement; None (the default) changes nothing.

        Implements PACMAN.md metabolism:
          - Semantic match (cosine similarity) — the dominant term
          - Recency bonus (age-weighted decay) — measured 2026-10-28 at 5% of the
            final score with a 168h half-life (`_RECENCY_WEIGHT`), because the
            old 20% / 24h put the delivered rank 0.21 below exact search
            Chunks older than _RECENCY_HALF_LIFE_HOURS contribute half
            their maximum recency bonus.  Decay is continuous, not stepped.
          - retrieval_count incremented on every hit so high-frequency chunks
            can be promoted through the crystallization pathway.

        Args:
            query:          Current query to match against stored fragments.
            session_id:     Filter to a specific session (None = all sessions).
            limit:          Max number of chunks to return.
            min_similarity: Minimum *cosine* similarity threshold (applied before
                            recency weighting so low-similarity stale chunks are
                            filtered out regardless of how recent they are).
            chunk_types:    Filter by chunk_type; None = all types.
            zones:          Filter by zone (e.g. ['trusted','tool']); None = all.

        Returns:
            List of chunk content strings ranked by descending combined score.
        """
        if ids_out is not None:
            ids_out.clear()
        if not query:
            return []

        # Check if dual-read is needed (migration active). Once the migration
        # is COMPLETE the old space is empty, so dual-read would only probe a
        # dead backend on every search — treat "complete" like "idle".
        rm = get_reindex_manager()
        if rm is not None and rm.progress().get("state", "idle") not in ("idle", "complete"):
            _rm_kw: Dict[str, Any] = {}
            if ids_out is not None:
                _rm_kw["ids_out"] = ids_out
            return rm.search_chunks(
                query=query, session_id=session_id, limit=limit,
                min_similarity=min_similarity, chunk_types=chunk_types,
                zones=zones, max_context_tokens=max_context_tokens,
                **_rm_kw,
            )

        # Get query embedding with provenance
        meta = self._embed.encode_with_meta(query)
        query_embedding = meta.vector
        query_backend = meta.backend

        _kw_ids = set()  # rowids the keyword leg returns (REQ-3 AC2)
        where_clauses: List[str] = []
        params_list: List[Any] = []
        if session_id:
            where_clauses.append("session_id = ?")
            params_list.append(session_id)
        if chunk_types:
            placeholders = ",".join("?" * len(chunk_types))
            where_clauses.append(f"chunk_type IN ({placeholders})")
            params_list.extend(chunk_types)
        if zones:
            placeholders = ",".join("?" * len(zones))
            where_clauses.append(f"zone IN ({placeholders})")
            params_list.extend(zones)
        if tool_name:
            where_clauses.append("tool_name = ?")
            params_list.append(tool_name)
        _since = _ts_text(since)
        if _since:
            where_clauses.append("timestamp >= ?")
            params_list.append(_since)
        _until = _ts_text(until)
        if _until:
            where_clauses.append("timestamp <= ?")
            params_list.append(_until)

        # REQ-4 AC2: a folded near-duplicate is not a candidate - its canonical
        # row carries the content. The fold keeps the row (a reference, not a
        # delete), so unfold() puts it back and this filter alone changes.
        where_clauses.append("folded_into IS NULL")
        where_sql = f"WHERE {' AND '.join(where_clauses)}"
        # session_id + retrieval_count feed the memory-native rank's features
        # (REQ-7 AC1: strand outcomes, use with decay). REQ-12 AC6: `content`
        # is NOT selected here - Phase 2 fetches it for the <= limit winning
        # rows only, so scoring never reads ~1 MB of text per recall.
        _cols = ("id, timestamp, embedding_backend, zone, vec_i8, vec_scale, "
                 "embedding, session_id, retrieval_count, tool_name, rowid")
        _C_ID, _C_TS, _C_BACKEND, _C_ZONE = 0, 1, 2, 3
        _C_I8, _C_SCALE, _C_EMB, _C_SESSION = 4, 5, 6, 7
        _C_RC, _C_TOOL, _C_ROWID = 8, 9, 10

        _since_t, _until_t = _ts_text(since), _ts_text(until)
        _bounded = bool(_since_t or _until_t or tool_name)

        # REACH (docs/specs/memory-recall-reach REQ-1): the rows scored are the 1,000
        # nearest by fingerprint across EVERY row the filter allows, plus the newest
        # 50 the old path saw. Before, only the newest 200 were scored (research
        # recall: 200 of 1,777 summaries). None = the index is warming or failed:
        # the old path runs.
        _t_call = time.perf_counter()
        _t_fts = _t_call
        rows = None
        _kw_ids: set = set()
        _inner = " AND ".join(where_clauses)
        # REQ-3 AC2: the exact-word leg is INDEPENDENT of the fingerprint index.
        # It used to run only inside the reach branch, so while the reach index
        # was warming (or absent — a fresh store, a test fixture) an exact name,
        # path or error string was dropped even though FTS had it. Measured by
        # test_memory_chunk_fts_contract.py::test_exact_words_reach_a_row_the_fingerprint_cannot.
        try:
            from backend.agent import write_counters
            from backend.memory import chunk_fts

            _kw = chunk_fts.search(
                self.db, query, session_id=session_id,
                chunk_types=chunk_types, zones=zones,
            )
            _kw_ids = {int(r) for r in (_kw or [])}
            _t_fts = time.perf_counter()
        except Exception as _kw_exc:  # noqa: BLE001 - AC4: meaning only
            logger.debug("[EpisodicStore] keyword candidates skipped: %s", _kw_exc)

        try:
            from backend.memory import recall_reach

            _near = recall_reach.index_for(self.db_path, lambda: self.db).candidates(
                self.db, query_embedding, query_backend, session_id=session_id,
                chunk_types=chunk_types, zones=zones,
            )
            if _near is not None:
                # REQ-3 AC2: the exact words join the candidate UNION (a direct
                # deduplicated union - RRF ordering was lost on the unsorted
                # fingerprint list). The exact scorer below is still the judge;
                # this only decides WHICH rows are scored.
                _union: List[int] = [int(r) for r in _near]
                try:
                    _new = [r for r in _kw_ids if r not in set(_union)]
                    if _new:
                        write_counters.bump("memory.keyword.new_candidates", len(_new))
                    _union.extend(_new)
                except Exception as _kw_exc:  # noqa: BLE001 - AC4: meaning only
                    logger.debug("[EpisodicStore] keyword candidates skipped: %s", _kw_exc)

                # REQ-1 AC7: a selective since/until/tool_name bound must reach
                # beyond the unfiltered global top-M. When bounded, the newest
                # FP_CANDIDATES rows OF THE BOUND replace the newest-50 floor, so
                # the bound is applied in SQL, never by a per-row Python filter.
                _floor_limit = (
                    int(recall_reach.FP_CANDIDATES) if _bounded else 50
                )
                _floor = [int(r[0]) for r in self.db.execute(
                    f"SELECT rowid FROM context_chunks {where_sql} "
                    f"ORDER BY timestamp DESC LIMIT {_floor_limit}",
                    params_list,
                ).fetchall()]
                _rowid_order = list(dict.fromkeys(_floor + _union))

                # REQ-12 AC6 Phase 1: metadata + vectors, never `content`.
                rows = []
                _seen_rowids: set = set()
                for _part in range(0, len(_rowid_order), 500):
                    _ids = _rowid_order[_part:_part + 500]
                    for _r in self.db.execute(
                        f"SELECT {_cols} FROM context_chunks "
                        f"WHERE rowid IN ({','.join('?' * len(_ids))}) AND {_inner}",
                        _ids + params_list,
                    ).fetchall():
                        if int(_r[_C_ROWID]) not in _seen_rowids:
                            _seen_rowids.add(int(_r[_C_ROWID]))
                            rows.append(_r)
        except Exception as e:
            logger.warning(f"[EpisodicStore] reach path failed, newest-200 path: {e}")
            rows = None

        if rows is None:
            try:
                rows = self.db.execute(
                    f"SELECT {_cols} FROM context_chunks "
                    f"{where_sql} ORDER BY timestamp DESC LIMIT 200",
                    params_list,
                ).fetchall()
                # REQ-3 AC2: the exact-word rows join the FALLBACK candidate set
                # too, so a cold/absent fingerprint index cannot drop them.
                _known = {int(r[_C_ROWID]) for r in rows}
                _extra = [r for r in _kw_ids if r not in _known]
                for _part in range(0, len(_extra), 500):
                    _ids = _extra[_part:_part + 500]
                    rows.extend(self.db.execute(
                        f"SELECT {_cols} FROM context_chunks "
                        f"WHERE rowid IN ({','.join('?' * len(_ids))}) AND {_inner}",
                        _ids + params_list,
                    ).fetchall())
            except Exception as e:
                logger.warning(f"[EpisodicStore] chunk retrieve error: {e}")
                return []

        _t_fetch = time.perf_counter()
        import datetime as _dt

        now_utc = _dt.datetime.now(_dt.timezone.utc).replace(tzinfo=None)

        scored: List[Tuple[float, str, str]] = []  # (combined_score, content, id)
        zone_of: Dict[str, Optional[str]] = {}
        _rank_info: Dict[str, Dict] = {}
        _is_kw: Dict[str, bool] = {}

        # REQ-12 AC6: decode every candidate vector once, then score the whole
        # candidate set with ONE numpy mat-vec multiply. The old loop ran
        # ~3.22M Python generator steps per call at M=1000.
        _decoded: List[Tuple[Any, Any]] = []
        for row in rows:
            stored_backend = row[_C_BACKEND] or BACKEND_BGE
            # AC5 (REQ-1): never compare vectors of different embedding spaces
            if query_backend and stored_backend and query_backend != stored_backend:
                continue
            # REQ-4 AC1: the float wins when present (it is the exact form),
            # otherwise the int8 code stands for it.
            vec = vector_quant.float_of(row[_C_EMB])
            if vec is None:
                vec = vector_quant.decompress(row[_C_I8], row[_C_SCALE])
            if vec is None or len(vec) == 0:
                continue
            _decoded.append((row, vec))

        _sims: Dict[int, float] = {}
        if _decoded:
            import numpy as _np

            _q = _np.asarray(query_embedding, dtype=_np.float64)
            _q_norm = float(_np.linalg.norm(_q))
            # Group by dimension: a legacy row of another size keeps its own
            # (zero) similarity instead of breaking the matrix.
            _by_dim: Dict[int, list] = {}
            for _row, _vec in _decoded:
                _by_dim.setdefault(len(_vec), []).append((_row, _vec))
            for _dim, _group in _by_dim.items():
                if _dim != len(query_embedding) or _q_norm == 0.0:
                    for _row, _vec in _group:
                        _sims[int(_row[_C_ROWID])] = 0.0
                    continue
                _mat = _np.vstack([_np.asarray(_v, dtype=_np.float64) for _, _v in _group])
                _norms = _np.linalg.norm(_mat, axis=1)
                _dots = _mat @ _q
                with _np.errstate(divide="ignore", invalid="ignore"):
                    _vals = _dots / (_norms * _q_norm)
                _vals[_norms == 0.0] = 0.0
                for (_row, _vec), _sim in zip(_group, _vals.tolist()):
                    _sims[int(_row[_C_ROWID])] = float(_sim)

        for row, _vec in _decoded:
            try:
                sim = _sims.get(int(row[_C_ROWID]))
                if sim is None or sim < min_similarity:
                    continue

                # Recency weight: exponential decay, half-life = _RECENCY_HALF_LIFE_HOURS
                try:
                    # fromisoformat parses the offset itself; the old
                    # .rstrip("+00:00") treated a SUFFIX as a character set and
                    # mangled any timestamp ending in '0' or ':' ("10:00:00" ->
                    # "2026-10-27 1" -> unparseable -> age 0 -> MAXIMUM recency,
                    # the oldest chunk winning the recency bonus).
                    ts = _dt.datetime.fromisoformat(str(row[_C_TS]).replace("Z", "+00:00"))
                    if ts.tzinfo is not None:
                        ts = ts.astimezone(_dt.timezone.utc).replace(tzinfo=None)
                    age_hours = max(0.0, (now_utc - ts).total_seconds() / 3600.0)
                except Exception:
                    age_hours = 0.0
                recency = 1.0 / (1.0 + age_hours / self._RECENCY_HALF_LIFE_HOURS)

                # Band * 10 + recency: ONE comparable float for every consumer
                # (shadow rank, memory rank) that orders band-first. recency is
                # in (0, 1], so bands never overlap.
                combined = (
                    math.floor(sim / self._RECENCY_BAND) * 10.0 + recency
                )
                cid = row[_C_ID]
                scored.append((combined, "", cid))
                _is_kw[cid] = int(row[_C_ROWID]) in _kw_ids
                zone_of[cid] = row[_C_ZONE]
                # REQ-7 AC1: the memory-native rank's per-row features
                _rank_info[cid] = {
                    "zone": row[_C_ZONE], "session": row[_C_SESSION],
                    "retrieval_count": row[_C_RC], "timestamp": row[_C_TS],
                    # REQ-12 AC2 (T48): the rank weights the producer.
                    "tool_name": row[_C_TOOL],
                }
            except Exception:
                continue

        scored.sort(key=lambda x: x[0], reverse=True)
        _shadow_trust_rank(scored, zone_of, limit)

        # REQ-7: the memory-native rank (trust, claim evidence, helped/misled,
        # decayed use, Sigma affinity) - SHADOW beside the live rank until the
        # bench and the outcomes say it pays (memory_rank.LIVE is the switch).
        try:
            from backend.memory import memory_rank

            if memory_rank.LIVE:
                scored, _features = memory_rank.rank_rows(self.db, scored, _rank_info)
            else:
                memory_rank.shadow(self.db, scored, _rank_info, limit,
                                   session_id=session_id, query=query)
        except Exception as _mr_exc:  # noqa: BLE001 - a rank never blocks retrieval
            logger.debug("[EpisodicStore] memory rank skipped: %s", _mr_exc)

        # REQ-3 AC2: at most ONE slot is reserved for a keyword hit, applied
        # AFTER the live rank. memory_rank.LIVE re-sorts `scored` by its own
        # weights, so a slot reserved before it was silently lost (measured
        # 2026-10-31 by test_exact_words_reach_a_row_the_fingerprint_cannot).
        # The old `scored = _kw_rows + _rest` put up to 50 FTS OR-hits ahead of
        # every semantic candidate, so 6+ BM25 matches filled the whole window
        # and evicted the real answers; this keeps exactly one.
        if limit and _kw_ids and len(scored) >= limit:
            if not any(_is_kw.get(x[2]) for x in scored[:limit]):
                _kw_survivors = [x for x in scored if _is_kw.get(x[2])]
                if _kw_survivors:
                    # positional, deliberately NOT re-sorted: the guarantee is
                    # that the last slot carries the best keyword hit.
                    scored[limit - 1] = _kw_survivors[0]

        top = scored[:limit]

        # REQ-12 AC6 Phase 2: fetch `content` ONLY for the winning rows (<= limit
        # ids), not for every candidate.
        if top:
            try:
                _ph = ",".join("?" * len(top))
                _content_of = dict(self.db.execute(
                    f"SELECT id, content FROM context_chunks WHERE id IN ({_ph})",
                    [cid for _, _, cid in top],
                ).fetchall())
                # REQ-12 AC2 (T48): provenance travels with the text. `trusted`
                # only means "not outside content" - it says nothing about
                # whether a row is the user's statement, this agent's own
                # earlier answer, or a tool output. The consumer weights it.
                _meta_of = {
                    _r[0]: (_r[1], _r[2])
                    for _r in self.db.execute(
                        f"SELECT id, chunk_type, tool_name FROM context_chunks "
                        f"WHERE id IN ({_ph})",
                        [cid for _, _, cid in top],
                    ).fetchall()
                }
            except Exception as _pc_exc:  # noqa: BLE001 - never fail a recall here
                logger.warning("[EpisodicStore] content fetch failed: %s", _pc_exc)
                _content_of = {}
                _meta_of = {}
            top = [(s, _content_of[cid], cid) for s, _, cid in top
                   if cid in _content_of]

        # Token-aware cap: if a model context window is provided, keep only as
        # many top chunks as fit, reserving headroom for the prompt + response.
        # This prevents overflow on small local models (which would otherwise
        # get up to `limit` chunks regardless of their real window). When
        # max_context_tokens is None we fall back to the hard `limit` count.
        if max_context_tokens is not None and max_context_tokens > 0:
            _budget = max_context_tokens
            _kept: List[Tuple[float, str, Any]] = []
            _used = 0
            for _score, _content, _id in top:
                _chunk_tokens = max(1, len(_content) // self._CHARS_PER_TOKEN)
                if _used + _chunk_tokens > _budget:
                    break
                _kept.append((_score, _content, _id))
                _used += _chunk_tokens
            top = _kept

        results = [content for _, content, _ in top]
        if ids_out is not None:
            ids_out.extend(cid for _, _, cid in top)
        if with_meta:
            # The consumer decides what to trust: the producer taxonomy is
            # returned with the text, so the prompt can say "your earlier
            # answer" vs "the user said" instead of guessing from wording.
            def _producer(_cid):
                _ct, _tn = (_meta_of.get(_cid) or ("", None))
                if _tn == "user_turn":
                    return "user_statement"
                if _tn in ("der_step", "assistant_turn") or _tn is None:
                    return "agent_step"
                return f"tool:{_tn}"

            return [
                {
                    "content": content,
                    "chunk_type": (_meta_of.get(cid) or ("", None))[0],
                    "producer": _producer(cid),
                    "score": float(score),
                    # When the row was written: a caller that must choose between
                    # two statements of one fact keeps the newest (BT-W10-2).
                    "timestamp": str((_rank_info.get(cid) or {}).get("timestamp") or ""),
                    # The row id (context_chunks.id): a view block's address (CLM T1.2).
                    "id": cid,
                }
                for score, content, cid in top
            ]

        # Increment retrieval_count for returned chunks (usage tracking for decay/crystallization)
        retrieved_ids = [chunk_id for _, _, chunk_id in top]
        if retrieved_ids:
            try:
                placeholders = ",".join("?" * len(retrieved_ids))
                app_write(
                    self.db,
                    f"UPDATE context_chunks SET retrieval_count = retrieval_count + 1 "
                    f"WHERE id IN ({placeholders})",
                    retrieved_ids,
                )

                # Crystallization pathway: log chunks that have hit the threshold
                # so Mycelium can promote them in the next distillation pass.
                # (Full Mycelium integration is Phase 2 — this provides the signal.)
                if self._mycelium is not None:
                    try:
                        # One writer: the increment above is queued, so read
                        # the settled counts and add it here - no wait on the
                        # writer queue on this retrieval path (live 2026-10-04).
                        _counts = dict(self.db.execute(
                            f"SELECT id, retrieval_count FROM context_chunks "
                            f"WHERE id IN ({placeholders})",
                            retrieved_ids,
                        ).fetchall())
                        from backend.memory.mycelium.kyudo import channel_for_zone

                        for _, content, chunk_id in top:
                            if (_counts.get(chunk_id) or 0) + 1 >= self._CRYSTALLIZE_THRESHOLD:
                                self._mycelium.episode_indexer.index_episode(
                                    episode_id=chunk_id,
                                    session_id=session_id or "",
                                    source_channel=int(channel_for_zone(zone_of.get(chunk_id))),
                                )
                    except Exception:
                        pass  # never block retrieval on crystallization signal failure
            except Exception as e:
                logger.warning(f"[EpisodicStore] retrieval_count update error: {e}")

        logger.debug(
            f"[EpisodicStore] retrieve_context_chunks: {len(results)}/{len(rows)} "
            f"chunks (sim>={min_similarity}) for query={query[:40]!r} "
            f"in {(time.perf_counter() - _t_call) * 1000:.0f} ms "
            f"(fts={( _t_fts - _t_call) * 1000:.0f} fetch={(_t_fetch - _t_fts) * 1000:.0f} "
            f"score={(time.perf_counter() - _t_fetch) * 1000:.0f})"
        )
        return results

    def cleanup_stale_chunks(self, *, dry_run: bool = False) -> int:
        """REQ-5 AC1: chunk decay by the ONE Kyudo law (backend/memory/chunk_decay.py).

        Before 2026-10-27 this was a fixed 72-hour age rule with no production
        caller. It is now the named entry for the law pass: strength decays by
        ``rate x m_zone x m_outcome x active_days x a(retrieval_count)`` - use
        (RECALL_USED/HELPED) slows it, MISLED speeds it, the zone's trust
        channel sets the rate - and the same pass enforces the per-zone store
        budget. Crystallization candidates, pinned chunks and chunks backing a
        live claim are never pruned (AC3). Runs on the integrity lane; every
        prune is typed MEMORY_PRUNED with its reason.

        Returns the number of rows deleted (0 on a refused lane or failure).
        """
        try:
            from backend.memory import chunk_decay
            from backend.utils.durability_queue import lane

            box: dict = {}
            mem_lane = lane(chunk_decay.DECAY_LANE)
            if not mem_lane.submit("chunk-decay", chunk_decay.decay_pass, box, self.db,
                                   dry_run=dry_run):
                logger.warning("[EpisodicStore] chunk decay refused (queue full)")
                return 0
            mem_lane.flush(timeout=300)
            result = box.get("result") or {}
            if "error" in result:
                logger.warning("[EpisodicStore] chunk decay failed: %s", result["error"])
            return int(result.get("pruned") or 0)
        except Exception as e:
            logger.warning(f"[EpisodicStore] cleanup_stale_chunks error: {e}")
            return 0

    def get_stats(self) -> Dict[str, Any]:
        """
        Get memory health statistics.
        
        Returns:
            Dictionary with episode statistics
        """
        row = self.db.execute("""
            SELECT COUNT(*), AVG(outcome_score),
                   SUM(CASE WHEN outcome_type='success' THEN 1 ELSE 0 END),
                   SUM(CASE WHEN outcome_type='failure' THEN 1 ELSE 0 END)
            FROM episodes
        """).fetchone()
        
        return {
            "total_episodes": row[0],
            "avg_score": round(row[1] or 0, 3),
            "successes": row[2],
            "failures": row[3]
        }
    
    def get_recent_for_distillation(
        self,
        hours: int = 8,
        min_episodes: int = 5
    ) -> Optional[List[Dict[str, Any]]]:
        """
        Get recent episodes for distillation process.
        
        Args:
            hours: How many hours back to look
            min_episodes: Minimum episodes required
        
        Returns:
            List of recent episodes or None if not enough
        """
        rows = self.db.execute("""
            SELECT task_summary, outcome_type, outcome_score, timestamp
            FROM episodes
            WHERE timestamp > datetime('now', '-' || ? || ' hours')
            ORDER BY timestamp DESC
        """, (hours,)).fetchall()
        
        if len(rows) < min_episodes:
            return None
        
        return [
            {
                "task_summary": row[0],
                "outcome_type": row[1],
                "outcome_score": row[2],
                "timestamp": row[3]
            }
            for row in rows
        ]
    
    def get_crystallisation_candidates(
        self,
        min_uses: int = 5,
        min_avg_score: float = 0.7
    ) -> List[Dict[str, Any]]:
        """
        Find tool sequences eligible for skill crystallisation.
        
        Args:
            min_uses: Minimum number of uses
            min_avg_score: Minimum average score
        
        Returns:
            List of candidate tool sequences
        """
        # Group by tool_sequence and find candidates
        rows = self.db.execute("""
            SELECT tool_sequence, COUNT(*) as uses, AVG(outcome_score) as avg_score
            FROM episodes
            WHERE tool_sequence IS NOT NULL AND tool_sequence != '[]'
            GROUP BY tool_sequence
            HAVING uses >= ? AND avg_score >= ?
        """, (min_uses, min_avg_score)).fetchall()
        
        return [
            {
                "tool_sequence": json.loads(row[0]),
                "uses": row[1],
                "avg_score": round(row[2], 3)
            }
            for row in rows
        ]
