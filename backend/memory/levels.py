"""L1 thread_context + L2 episode codec (REQ-11). Derived, rebuildable, one codec.

L1 is NOT truth: drop the table and this rebuilds it from context_chunks.
L2 already exists as a float32 `embedding`; this adds the int8 + fingerprint
form so all three levels scan with the same machinery.

    python -m backend.memory.levels --dry-run
    python -m backend.memory.levels --episodes
"""
from __future__ import annotations

import logging
import time

import numpy as np

from backend.memory import vector_quant
from backend.memory.db import app_write, owns_store

logger = logging.getLogger(__name__)

DDL = """
CREATE TABLE IF NOT EXISTS thread_context (
  thread_id      TEXT PRIMARY KEY,
  first_ts       REAL,
  last_ts        REAL,
  n_chunks       INTEGER NOT NULL DEFAULT 0,
  n_episodes     INTEGER NOT NULL DEFAULT 0,
  coords_from    TEXT,
  coords_to      TEXT,
  centroid_i8    BLOB,
  centroid_fp    BLOB,
  centroid_scale REAL,
  digest_ref     TEXT,
  chain_linked   INTEGER NOT NULL DEFAULT 0,
  updated_at     REAL NOT NULL
)
"""


def ensure_schema(conn) -> None:
    conn.execute(DDL)
    _cols = {r[1] for r in conn.execute("PRAGMA table_info(thread_context)").fetchall()}
    if _cols and "chain_linked" not in _cols:
        conn.execute("ALTER TABLE thread_context ADD COLUMN chain_linked INTEGER NOT NULL DEFAULT 0")
    cols = {r[1] for r in conn.execute("PRAGMA table_info(episodes)").fetchall()}
    if cols:
        for name, decl in (("vec_i8", "BLOB"), ("vec_fp", "BLOB"), ("vec_scale", "REAL")):
            if name not in cols:
                conn.execute(f"ALTER TABLE episodes ADD COLUMN {name} {decl}")


def _write(conn, sql, params=()):
    """One writer, ALWAYS through app_write.

    This used to fall back to a bare ``conn.execute`` when the native writer did
    not own the file - with NO commit, so an entire backfill (3,166 thread rows,
    232 episode vectors) vanished when the process exited while the same process
    reported the rows it had just written (measured 2026-11-01, after the
    encrypted store gave the connection a store_path). app_write commits on both
    paths.
    """
    app_write(conn, sql, params)


def _centroid(rows) -> tuple:
    """Mean of the stored vectors, re-normalised, in the SAME codec as a chunk."""
    acc = None
    n = 0
    for i8, scale in rows:
        if i8 is None or scale is None:
            continue
        try:
            v = vector_quant.decompress(i8, scale)
        except Exception:  # noqa: BLE001 - one bad row must not lose the thread
            continue
        if v is None:
            continue
        arr = np.asarray(v, dtype=np.float32)
        acc = arr.copy() if acc is None else acc + arr
        n += 1
    if acc is None or n == 0:
        return None, None, None
    mean = acc / n
    norm = float(np.linalg.norm(mean)) or 1.0
    return vector_quant.compress((mean / norm).tolist())


def backfill(conn, *, dry_run: bool = True, episodes: bool = False) -> dict:
    t0 = time.perf_counter()
    ensure_schema(conn)
    rep = {"sessions": 0, "with_vector": 0, "chunks": 0, "centroid_bytes": 0,
           "episodes": 0, "episode_vectors": 0, "seconds": 0.0, "dry_run": dry_run}

    sessions = conn.execute(
        "SELECT session_id, COUNT(*) FROM context_chunks GROUP BY session_id").fetchall()
    # REQ-11 AC5: the key gap is a POPULATION difference, not a broken join.
    # Measured 2026-10-28: 5,262 chain threads vs 8,098 chunk sessions, 1,584 in
    # both; the chunk-only sessions are eval harness runs, the chain-only threads
    # are events with no payload. Record which is which instead of guessing later.
    linked = {r[0] for r in conn.execute(
        "SELECT DISTINCT thread_id FROM memory_chain WHERE coords_to LIKE '%,%,%,%'")}
    rep["chain_linked"] = 0
    for sid, n in sessions:
        rows = conn.execute(
            """SELECT vec_i8, vec_scale, timestamp FROM context_chunks
               WHERE session_id = ? ORDER BY timestamp ASC""", (sid,)).fetchall()
        if not rows:
            continue
        fp, i8, scale = _centroid([(r[0], r[1]) for r in rows])
        ts = [r[2] for r in rows if r[2]]
        first_ts = last_ts = None
        try:
            if ts:
                first_ts = float(ts[0]) if isinstance(ts[0], (int, float)) else None
                last_ts = float(ts[-1]) if isinstance(ts[-1], (int, float)) else None
        except Exception:  # noqa: BLE001 - timestamps are TEXT here; left null when unsure
            first_ts = last_ts = None
        rep["sessions"] += 1
        rep["chunks"] += n
        if i8 is not None:
            rep["with_vector"] += 1
            rep["centroid_bytes"] += len(i8) + len(fp) + 8
        _linked = int(sid in linked)
        rep["chain_linked"] += _linked
        if not dry_run:
            _write(
                conn,
                """INSERT INTO thread_context
                     (thread_id, first_ts, last_ts, n_chunks, centroid_i8, centroid_fp,
                      centroid_scale, chain_linked, updated_at)
                   VALUES (?,?,?,?,?,?,?,?,?)
                   ON CONFLICT(thread_id) DO UPDATE SET
                     last_ts = excluded.last_ts, n_chunks = excluded.n_chunks,
                     centroid_i8 = excluded.centroid_i8, centroid_fp = excluded.centroid_fp,
                     centroid_scale = excluded.centroid_scale,
                     chain_linked = excluded.chain_linked, updated_at = excluded.updated_at""",
                (sid, first_ts, last_ts, n, i8, fp, scale, _linked, time.time()),
            )

    if episodes:
        rows = conn.execute(
            "SELECT id, embedding FROM episodes WHERE embedding IS NOT NULL").fetchall()
        rep["episodes"] = len(rows)
        for eid, blob in rows:
            try:
                vec = vector_quant.vector_of(blob, None, None)
            except Exception:  # noqa: BLE001
                vec = None
            if vec is None:
                continue
            fp, i8, scale = vector_quant.compress(vec)
            if i8 is None:
                continue
            rep["episode_vectors"] += 1
            if not dry_run:
                _write(conn,
                       "UPDATE episodes SET vec_i8=?, vec_fp=?, vec_scale=? WHERE id=?",
                       (i8, fp, scale, eid))

    rep["seconds"] = round(time.perf_counter() - t0, 1)
    return rep


# -- L1 live: the writer and the reader (CLM-5 AC7, docs/specs/clm-memory T4.4) ---------
# Before 2026-11-22 L1 had no live writer (only backfill, offline) and no reader:
# its newest row was 2026-11-01 while chunks grew by ~18k (requirements.md
# "Inherited Ground" finding 1). note_chunks keeps a thread's row current as its
# chunks are stored; thread_matches is L1's first production reader.

THREAD_MATCH_MIN = 0.45   # cosine floor for "this whole earlier thread is relevant"
THREAD_MATCH_MAX = 3      # placeholders per recall (a fixed-size slice, never padded)
THREAD_PAGE_CHARS = 6000  # one expand page (tool_bridge._EXPAND_PAGE_CHARS)
_THREAD_SCAN_MAX = 5000   # rows scanned per match (3,168 live 2026-11-12); newest first


def note_chunks(conn, thread_id: str, codes) -> None:
    """Fold newly stored chunk vectors into the thread's L1 row (upsert).

    ``codes`` = [(vec_i8, vec_scale), ...] of the rows just written. The centroid
    is updated as a running mean of the stored direction weighted by the old
    count - an approximation of backfill's exact mean (L1 is derived and
    rebuildable: backfill recomputes it exactly). The count is incremented in SQL
    so two queued writes cannot lose one. Never raises; a failure is logged.
    """
    if not thread_id or not codes:
        return
    try:
        ensure_schema(conn)
        new = [vector_quant.decompress(i8, sc) for i8, sc in codes if i8 is not None and sc is not None]
        new = [np.asarray(v, dtype=np.float32) for v in new if v is not None]
        if not new:
            return
        row = conn.execute(
            "SELECT n_chunks, centroid_i8, centroid_scale FROM thread_context WHERE thread_id = ?",
            (thread_id,)).fetchone()
        acc = np.sum(new, axis=0)
        if row and row[1] is not None and row[2] is not None:
            old = vector_quant.decompress(row[1], row[2])
            if old is not None:
                acc = acc + np.asarray(old, dtype=np.float32) * float(row[0] or 0)
        norm = float(np.linalg.norm(acc)) or 1.0
        fp, i8, scale = vector_quant.compress((acc / norm).tolist())
        now = time.time()
        _write(conn,
               """INSERT INTO thread_context
                    (thread_id, first_ts, last_ts, n_chunks, centroid_i8, centroid_fp,
                     centroid_scale, updated_at)
                  VALUES (?,?,?,?,?,?,?,?)
                  ON CONFLICT(thread_id) DO UPDATE SET
                    last_ts = excluded.last_ts,
                    n_chunks = thread_context.n_chunks + ?,
                    centroid_i8 = excluded.centroid_i8, centroid_fp = excluded.centroid_fp,
                    centroid_scale = excluded.centroid_scale, updated_at = excluded.updated_at""",
               (thread_id, now, now, len(new), i8, fp, scale, now, len(new)))
    except Exception as exc:  # noqa: BLE001 - L1 is derived; the chunk write already stands
        logger.warning("[levels] L1 update failed thread=%s: %r", str(thread_id)[:12], exc)


def thread_matches(conn, query_vec, exclude: str = "", limit: int = THREAD_MATCH_MAX,
                   min_sim: float = THREAD_MATCH_MIN) -> list:
    """The earlier threads whose L1 centroid matches the query (cosine >= min_sim).

    Returns [{"thread_id", "score", "n_chunks", "first_ts", "last_ts"}], best first,
    at most ``limit``; [] when none matches (never padded). Reads only
    thread_context (one row per thread). Never raises.
    """
    try:
        q = np.asarray(query_vec, dtype=np.float32)
        qn = float(np.linalg.norm(q))
        if not qn:
            return []
        q = q / qn
        rows = conn.execute(
            "SELECT thread_id, centroid_i8, centroid_scale, n_chunks, first_ts, last_ts "
            "FROM thread_context WHERE centroid_i8 IS NOT NULL AND thread_id != ? "
            "ORDER BY updated_at DESC LIMIT ?", (exclude or "", _THREAD_SCAN_MAX)).fetchall()
    except Exception as exc:  # noqa: BLE001 - no L1 = no thread placeholders, logged
        logger.warning("[levels] L1 scan failed: %r", exc)
        return []
    out = []
    for tid, i8, sc, n, first, last in rows:
        try:
            v = vector_quant.decompress(i8, sc)
            if v is None:
                continue
            v = np.asarray(v, dtype=np.float32)
            if v.shape != q.shape:
                continue   # another embedding space: not comparable
            sim = float(np.dot(q, v) / (float(np.linalg.norm(v)) or 1.0))
        except Exception:  # noqa: BLE001 - one bad row must not lose the scan
            continue
        if sim >= min_sim:
            out.append({"thread_id": tid, "score": round(sim, 3), "n_chunks": int(n or 0),
                        "first_ts": first, "last_ts": last})
    out.sort(key=lambda r: -r["score"])
    return out[:limit]


def thread_page(conn, thread_id: str, offset: int = 0, page: int = THREAD_PAGE_CHARS) -> dict:
    """One page of a thread's chunk texts in time order (expand=thread:<id>).

    {"thread_id", "chunks", "offset", "content"[, "next_offset"]}, or
    {"case": "not_found"} when the thread has no chunk at that position.
    ``offset`` counts CHUNKS (a thread can hold thousands; a page reads at most
    the chunks that fit). Folded rows are skipped (the filter recall uses), so a
    forgotten value stays out. Index: idx_chunk_session (session_id), then a
    sort of that thread's rows only.
    """
    offset = max(0, int(offset or 0))
    total = int(conn.execute(
        "SELECT COUNT(*) FROM context_chunks WHERE session_id = ? AND folded_into IS NULL",
        (thread_id,)).fetchone()[0] or 0)
    rows = conn.execute(
        "SELECT content FROM context_chunks WHERE session_id = ? AND folded_into IS NULL "
        "ORDER BY timestamp ASC LIMIT 64 OFFSET ?", (thread_id, offset)).fetchall()
    if not rows:
        return {"thread_id": thread_id, "case": "not_found", "chunks": total}
    parts, used = [], 0
    for (content,) in rows:
        piece = str(content or "")
        if parts and used + len(piece) > page:
            break
        parts.append(piece[:page])
        used += len(parts[-1])
    out = {"thread_id": thread_id, "chunks": total, "offset": offset,
           "content": "\n---\n".join(parts)}
    if offset + len(parts) < total:
        out["next_offset"] = offset + len(parts)
    return out


def report(conn) -> dict:
    try:
        rows = conn.execute("SELECT COUNT(*), SUM(n_chunks) FROM thread_context").fetchone()
        scan = conn.execute(
            "SELECT COALESCE(SUM(LENGTH(centroid_fp)),0) FROM thread_context").fetchone()[0]
        ep = conn.execute(
            "SELECT COUNT(*), COUNT(vec_i8) FROM episodes").fetchone()
    except Exception as exc:  # noqa: BLE001
        return {"error": repr(exc)}
    chunk_fp = conn.execute(
        "SELECT COALESCE(SUM(LENGTH(vec_fp)),0) FROM context_chunks").fetchone()[0]
    return {"threads": int(rows[0] or 0), "chunks_covered": int(rows[1] or 0),
            "l1_scan_bytes": int(scan), "l3_scan_bytes": int(chunk_fp),
            "ratio": round(chunk_fp / max(scan, 1), 1),
            "episodes": int(ep[0] or 0), "episode_vectors": int(ep[1] or 0)}


if __name__ == "__main__":
    import argparse
    import json
    import sys

    sys.path.insert(0, r"C:\dev\IRISVOICE")
    from backend.memory.db import app_memory_key
    from backend.memory.episodic import EpisodicStore

    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default=r"D:\IRIS\store\memory.db")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--episodes", action="store_true")
    a = ap.parse_args()
    # The store is encrypted (2026-10-31): a hardcoded zero key fails on it.
    st = EpisodicStore(db_path=a.db, biometric_key=app_memory_key())
    print(json.dumps(backfill(st.db, dry_run=a.dry_run, episodes=a.episodes), indent=2))
    print(json.dumps(report(st.db), indent=2))
