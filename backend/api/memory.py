"""Read API of the Memory surface (SURFACE-BUILD phase 0).

  GET /api/memory/overview                         counts, territories, last integrity pass
  GET /api/memory/claims?territory=&tier=&limit=   live claim cards (the exporter's landmark shape)
  GET /api/memory/claims/{id}                      one claim: evidence, edges, merge survivor, observing episodes
  GET /api/memory/threads?limit=&include_eval=     thread roots + strands + memory activity + the "outside chat" group
  GET /api/memory/strand/{id}                      one strand's corridor data (exporter session shape)
  GET /api/memory/turn/{conversation_id}/{turn_id} a turn's recalls (refs resolved) and moments
  GET /api/memory/oracle                           per-consumer state from the bar record + calibration files, and its
                                                   recent decisions per cohort (one bounded read of the newest ledger rows)
  GET /api/memory/snapshot?threads=&events=&include_eval=  the whole dashboard model (the exporter's IRIS_MEMORY shape)
  GET /api/memory/search?q=&kinds=&limit=          text search built for memory.db: ranked by the memory's own law (not a recall)
  GET  /api/memory/claims/{id}/uses?limit=         every time the claim was used (newest first; see sq.claim_uses)
  POST /api/memory/correct {action, target, reason?, confirm?}   the user's correction of a claim, pin or strand
  POST /api/memory/correct/undo {correction_id}        undo it, within 10 minutes, once
  GET  /api/memory/corrections?limit=              the corrections, newest first (backend/memory/corrections.py)

The snapshot is single-flight and kept SNAPSHOT_TTL_S: concurrent requests share one computation, and
start_snapshot_warmup() (called once the app is ready) fills the cache while nobody waits (2026-10-21: the first call
after a backend start took > 300 s on the cold hard disk, the next 1.0 s). meta.generated tells the age of a result.

Read-only by construction, except the corrections: every SQL statement of a read lives in
backend/memory/surface_queries.py (read-only connections, LIMIT on every query, index-backed); a correction writes
through the app's one writer (db.app_write) on the memory interface's connection, in backend/memory/corrections.py. The handlers are plain `def`, so FastAPI runs them on its
worker thread pool: no store read ever blocks the event loop. Nothing here is on the answer path, writes a row,
counts as a recall, or returns a message body longer than a preview (a correction is the one deliberate write).
"""
from __future__ import annotations

import json
import logging
import os
import sqlite3
import threading
import time
import uuid
from concurrent.futures import Future
from pathlib import Path
from typing import Any, Callable, Optional

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from backend.memory import corrections, oracle_labels
from backend.memory import surface_queries as sq

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/memory", tags=["memory"])

_REPO_ROOT = Path(__file__).resolve().parents[2]
_BENCH = _REPO_ROOT / "benchmarks"


def _serve(route: str, fn: Callable[..., Any], *args: Any, **kwargs: Any) -> JSONResponse:
    """Run one query function; every failure has an explicit outcome and a log line with a request ref."""
    ref = uuid.uuid4().hex[:8]
    try:
        return JSONResponse(fn(*args, **kwargs))
    except sq.NotFound as exc:
        return JSONResponse({"error": "not found", "id": str(exc)}, status_code=404)
    except sq.BadRequest as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)
    except corrections.CorrectionError as exc:
        return JSONResponse({"error": exc.message}, status_code=exc.status)
    except sq.StoreUnavailable as exc:
        logger.warning("[memory_api] ref=%s route=%s store unavailable: %s", ref, route, exc)
        return JSONResponse({"error": "the memory is resting", "ref": ref}, status_code=503)
    except sqlite3.Error as exc:
        logger.warning("[memory_api] ref=%s route=%s sqlite error: %s", ref, route, exc)
        return JSONResponse({"error": "the memory is resting", "ref": ref}, status_code=503)
    except Exception:  # noqa: BLE001 - a read endpoint must answer, never raise into the server
        logger.exception("[memory_api] ref=%s route=%s failed", ref, route)
        return JSONResponse({"error": "internal error", "ref": ref}, status_code=500)


@router.get("/overview")
def memory_overview():
    return _serve("overview", sq.overview)


@router.get("/claims")
def memory_claims(territory: Optional[str] = None, tier: Optional[str] = None, limit: int = 50):
    return _serve("claims", sq.claims, territory=territory or None, tier=tier or None, limit=limit)


@router.get("/claims/{claim_id}")
def memory_claim(claim_id: str):
    return _serve("claim", sq.claim, claim_id)


@router.get("/claims/{claim_id}/uses")
def memory_claim_uses(claim_id: str, limit: int = sq.OBSERVED_CAP):
    return _serve("claim_uses", sq.claim_uses, claim_id, limit=limit)


@router.get("/claims/{claim_id}/source")
def memory_claim_source(claim_id: str):
    """W4: where a claim was learned and what that turn found (question, answer, tool results)."""
    return _serve("claim-source", sq.claim_source, claim_id)


@router.get("/claims/{claim_id}/story")
def memory_claim_story(claim_id: str):
    """W4: what the claim found, how, how often it held, and every conversation it is connected to."""
    return _serve("claim-story", sq.claim_story, claim_id)


@router.get("/thread-model/{thread_id}")
def memory_thread_model(thread_id: str):
    """W4: one conversation in the snapshot's shapes, so any conversation a claim names can be opened."""
    return _serve("thread-model", sq.thread_model, thread_id)


@router.get("/threads")
def memory_threads(limit: int = 30, include_eval: bool = False):
    return _serve("threads", sq.threads, limit=limit, include_eval=include_eval)


@router.get("/strand/{strand_id}")
def memory_strand(strand_id: str):
    return _serve("strand", sq.strand, strand_id)


@router.get("/turn/{conversation_id}/{turn_id}")
def memory_turn(conversation_id: str, turn_id: str):
    return _serve("turn", sq.turn, conversation_id, turn_id)


@router.get("/tool-result")
def memory_tool_result(conversation: str = "", tool: Optional[str] = None, target: Optional[str] = None,
                       turn: Optional[str] = None, step: Optional[str] = None):
    """W1: the exact output of one strand step, on click only (plain text on this machine)."""
    return _serve("tool-result", sq.tool_output, conversation, tool, target, turn, step)


def _read_json(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError) as exc:
        logger.warning("[memory_api] oracle file unreadable: %s: %s", path.name, exc)
        return {}


ORACLE_CURVE_MAX = 24      # calibration knots sent per consumer, evenly thinned


def _thin(knots: Any, limit: int = ORACLE_CURVE_MAX) -> list:
    """The calibration knots as [[confidence, right], ...], at most `limit` of them, evenly spaced (first and last kept)."""
    pts = [[k[0], k[1]] for k in (knots or []) if isinstance(k, (list, tuple)) and len(k) == 2
           and all(isinstance(x, (int, float)) for x in k)]
    if len(pts) <= limit:
        return pts
    return [pts[round(i * (len(pts) - 1) / (limit - 1))] for i in range(limit)]


def _bar_clauses(cid: str, bar_row: dict, entry: dict) -> list[dict]:
    """The bar as a ladder of ten clauses, in the order a reader asks them. Values come from the ACTIVE engine's
    calibration entry, the limits from agent/consumer_bar.py (the bar's own constants, never copies). met is true | false |
    null: null = waived, not applicable, or not reached (an earlier clause already fails and this one has no number)."""
    from backend.agent import consumer_bar as cb

    oof = entry.get("oof") or {}
    cls = entry.get("classes") or {}
    n_raw = entry.get("rows_distinct")
    n = int(n_raw if n_raw is not None else (bar_row.get("rows") or 0))
    a, b = cls.get("correct"), cls.get("wrong")
    have_cls = isinstance(a, int) and isinstance(b, int) and a + b > 0
    minority = min(a, b) / (a + b) if have_cls else None
    # The waiver is re-derived from the numbers with the bar's own test, as the bar does on every recompute.
    waived = bool(have_cls and a > 0 and b > 0 and minority < cb.MIN_MINORITY
                  and cb._excludes_error_rate(n, b, cb.MIN_MINORITY))
    out: list[dict] = []

    def clause(id_: str, value: Any, need: Any, passed: bool, ok: str, bad: str, missing: str) -> None:
        if value is None:     # no number: false when nothing earlier fails (it is a gap), else not reached
            unreached = any(c["met"] is False for c in out)
            out.append({"id": id_, "met": None if unreached else False, "value": None, "need": need,
                        "words": "not reached: an earlier clause fails first" if unreached else missing})
        else:
            out.append({"id": id_, "met": bool(passed), "value": value, "need": need,
                        "words": ok if passed else bad})

    def waived_clause(id_: str, value: Any, need: Any) -> None:
        out.append({"id": id_, "met": None, "value": value, "need": need,
                    "words": f"waived: errors are too rare to rank ({b} wrong of {n})"})

    clause("rows", n, cb.MIN_ROWS, n >= cb.MIN_ROWS,
           f"enough distinct rows - {n}, needs {cb.MIN_ROWS}", f"needs more distinct rows - {n}, needs {cb.MIN_ROWS}", "")
    clause("classes", min(a, b) if have_cls else None, 1, have_cls and a > 0 and b > 0,
           f"the reference holds right and wrong answers ({a} right, {b} wrong)",
           f"the reference holds one kind of answer only ({a} right, {b} wrong) - precision and ranking prove nothing",
           "the right and wrong answers are not counted yet")
    if waived:
        waived_clause("minority", round(minority, 4), cb.MIN_MINORITY)
    else:
        clause("minority", None if minority is None else round(minority, 4), cb.MIN_MINORITY,
               minority is not None and minority >= cb.MIN_MINORITY,
               f"the rarer answer is {minority or 0:.1%} of rows, needs {cb.MIN_MINORITY:.0%}",
               f"needs more of the rarer answer to learn from - it is {minority or 0:.1%} of rows, needs {cb.MIN_MINORITY:.0%}",
               "the share of the rarer answer is not measured yet")
    auroc = oof.get("auroc")
    if waived:
        waived_clause("auroc", auroc, cb.MIN_AUROC)
    else:
        clause("auroc", auroc, cb.MIN_AUROC, auroc is not None and auroc >= cb.MIN_AUROC,
               f"ranks its errors - AUROC {auroc}, needs {cb.MIN_AUROC}",
               f"needs to rank its errors better - AUROC {auroc}, needs {cb.MIN_AUROC}",
               "its error ranking (AUROC) is not measured yet")
    bl = entry.get("baseline") or {}
    m_v, r_v = bl.get("model"), bl.get("rule")
    if m_v is None or r_v is None:     # a record fitted before the clause, or a truth with one class
        out.append({"id": "rule", "met": None, "value": None, "need": None,
                    "words": "not measured: no trivial rule was fitted for this record"})
    else:                              # judges the decision, so the waiver does not lift it (consumer_bar)
        clause("rule", m_v, r_v, m_v > r_v,
               f"beats a rule that decides without it - {bl.get('metric')} {m_v} against the rule's {r_v}",
               f"a rule that decides without it does as well - {bl.get('metric')} {m_v} against the rule's {r_v}",
               "")
    t, prec = entry.get("threshold"), oof.get("precision_at_t")
    clause("precision", prec if t is not None else None, cb.MIN_PRECISION, prec is not None and prec >= cb.MIN_PRECISION,
           f"precision {prec} above its cut-off, needs {cb.MIN_PRECISION:.2f}",
           f"too many wrong answers above its cut-off - precision {prec}, needs {cb.MIN_PRECISION:.2f}",
           f"no confidence cut-off reaches precision {cb.MIN_PRECISION:.2f} yet")
    wlb = oof.get("wilson_lb")
    clause("wilson", wlb if t is not None else None, cb.MIN_WILSON_LB, wlb is not None and wlb >= cb.MIN_WILSON_LB,
           f"the worst case (Wilson lower bound) holds - {wlb}, needs {cb.MIN_WILSON_LB}",
           f"the worst case (Wilson lower bound) is too low - {wlb}, needs {cb.MIN_WILSON_LB}",
           "the worst case (Wilson lower bound) is not measured yet")
    above = entry.get("rows_above")
    clause("rows_above", above if t is not None else None, cb.MIN_ROWS_ABOVE,
           above is not None and above >= cb.MIN_ROWS_ABOVE,
           f"{above} distinct rows above the cut-off, needs {cb.MIN_ROWS_ABOVE}",
           f"too few rows above the cut-off - {above}, needs {cb.MIN_ROWS_ABOVE}",
           "the rows above the cut-off are not counted yet")
    ece = oof.get("ece")
    clause("ece", ece, cb.MAX_ECE, ece is not None and ece <= cb.MAX_ECE,
           f"its confidence is honest - ECE {ece}, needs at most {cb.MAX_ECE}",
           f"its confidence is not honest enough - ECE {ece}, needs at most {cb.MAX_ECE}",
           "its calibration error (ECE) is not measured yet")
    if cid in cb.ACTING_ENFORCED:     # the acting side's own bar, for a consumer that acts on one answer
        ans, a_above = oof.get("acting_answer"), oof.get("acting_rows_above")
        a_prec, a_wlb = oof.get("acting_precision"), oof.get("acting_wilson_lb")
        known = a_above is not None and a_prec is not None and a_wlb is not None
        clause("acting", a_prec if known else None, cb.MIN_PRECISION,
               known and a_above >= cb.MIN_ACTING_ROWS_ABOVE and a_prec >= cb.MIN_PRECISION and a_wlb >= cb.MIN_WILSON_LB,
               f"its '{ans}' answer holds - precision {a_prec} on {a_above} rows",
               f"its '{ans}' answer is not safe to act on - precision {a_prec} (needs {cb.MIN_PRECISION:.2f}), "
               f"Wilson lower bound {a_wlb} (needs {cb.MIN_WILSON_LB}), {a_above} rows (needs {cb.MIN_ACTING_ROWS_ABOVE})",
               "the acting answer is not measured yet")
    else:
        out.append({"id": "acting", "met": None, "value": None, "need": None,
                    "words": "not applicable: this consumer has no acting answer under the bar"})
    return out


def _bar_history() -> dict[str, list[dict]]:
    """consumer -> [{"at", "state"}], oldest first, only the CHANGES of state (benchmarks/consumer_bar_history.jsonl)."""
    from backend.agent.consumer_bar import HISTORY_NAME, read_history_lines

    rows = sorted(read_history_lines(_BENCH / HISTORY_NAME), key=lambda r: str(r.get("at") or ""))
    out: dict[str, list[dict]] = {}
    for r in rows:
        h = out.setdefault(r["consumer"], [])
        if not h or h[-1]["state"] != r["status"]:
            h.append({"at": r.get("at"), "state": r["status"]})
    return out


def _oracle_ready(de: Any, cid: str, bar_row: dict, recent_c: Optional[dict], switched_on: bool) -> tuple[bool, str]:
    """May the owner switch this job ON from the Oracle tab? (design 2026-11-30 section 5) -> (ready, why in words).
    The API re-runs this on every switch request; the button is only a view of it."""
    if switched_on:
        return False, "it already decides: you switched it on"
    if cid in de.REFUSED_CONSUMERS:
        return False, "refused by design: it measures and never decides"
    if cid not in de.CONSUMERS:
        if cid in (de.TIER_SAMPLABLE | de.TIER_REFUSE_ONLY):
            return False, "it has only a sampled path - switching it on needs a decision site in code"
        return False, "nothing in IRIS reads its answer yet - it needs a decision site in code"
    if cid in de.NO_DECISION_SITE:
        return False, "nothing in IRIS reads its answer yet - it needs a decision site in code"
    if cid not in de._bar_record_enforced():
        return False, "it has not earned the bar on the model that runs now"
    from backend.agent import oracle_calibration  # noqa: PLC0415

    if oracle_calibration.threshold(de._current_backend_identity(cid), cid) is None:
        return False, "no confidence threshold is fitted for the model that runs now"
    if de._config_stale():
        return False, "the configuration changed since it was measured (stale thresholds)"
    stamp = ((bar_row.get("config") or {}).get("criteria_version"))
    if not stamp:
        return False, "its bar pools every label version - measure it on one stamp first"
    own = [c for c in ((recent_c or {}).get("cohorts") or []) if c.get("stamp") == stamp]
    # The bar may be earned on an answer key in a bench ledger (BENCH_LEDGERS: tool_approval, alert_triage), which
    # the app store's recent decisions never show: read how THOSE rows were labelled too (2026-12-01).
    bench = _bench_label_sources(cid, stamp)
    if not own and not bench:
        return False, f"no recent decisions on its bar's stamp ({stamp}) to check how it was labelled"
    if not (any(c.get("acted") or c.get("label_source") for c in own) or bench - {"incumbent"}):
        return False, "its bar was earned on rows that copy the incumbent, not on an outside label"
    return True, "it earned every part of the bar on an outside label: you can let it decide"


def _bench_label_sources(cid: str, stamp: str) -> set:
    """The label sources of ``cid``'s rows on ``stamp`` in the bench ledgers (scripts/consumer_enforcement_report
    BENCH_LEDGERS: plain sqlite, a few hundred rows). Empty when none exist or a ledger is unreadable (logged)."""
    import sqlite3  # noqa: PLC0415

    out: set = set()
    for path in (_REPO_ROOT / "data" / "oracle_bench").glob("*.db"):
        try:
            con = sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True)
            try:
                for (payload,) in con.execute("SELECT interaction_payload FROM system_events"):
                    d = (json.loads(payload or "{}").get("decision") or {})
                    if d.get("consumer_id") == cid and d.get("criteria_version") == stamp:
                        out.add(str(d.get("label_source") or ("outside" if d.get("outside_label") is not None
                                                              else "incumbent")))
            finally:
                con.close()
        except (sqlite3.Error, ValueError) as exc:
            logger.warning("[memory_api] bench ledger %s unreadable: %r", path.name, exc)
    return out


def _oracle_eta(clauses: list, recent_c: Optional[dict], stamp: Optional[str]) -> Optional[dict]:
    """Rows still needed by the rows clauses, and the days at the current rate (raw rows of the last window on the
    bar's stamp, or of the whole consumer when the bar is unscoped). None when nothing is needed or no rate."""
    by = {c["id"]: c for c in clauses}
    need = 0
    for cid_ in ("rows", "rows_above"):
        c = by.get(cid_) or {}
        if c.get("met") is False and isinstance(c.get("value"), (int, float)) and isinstance(c.get("need"), (int, float)):
            need = max(need, int(c["need"] - c["value"]))
    if need <= 0:
        return None
    cohorts = (recent_c or {}).get("cohorts") or []
    per_day = sum(c.get("rows", 0) for c in cohorts if not stamp or c.get("stamp") == stamp)
    return {"rows_needed": need, "rows_per_day": per_day, "days": (-(-need // per_day) if per_day else None)}


def oracle_summary() -> dict:
    """One row per consumer: the bar record (state, rows, precision, ECE on the active engine, the gap in words)
    joined to its calibration entry (oof AUROC, threshold) by the engine id the record names, plus what the Oracle view
    draws: the job, whether the owner switched it on (IRIS_DECISION_ENFORCE), the bar as nine clauses, the calibration
    curve and the history of its state, the stamp (criteria_version) its numbers belong to, and what the runtime does
    with its answer now (decision_engine.how_it_acts). Every DECLARED consumer is listed, measured or not.
    Read-only: nothing here switches anything."""
    from backend.agent import decision_engine as de

    bar = _read_json(_BENCH / "consumer_bar_record.json")
    cal = _read_json(_BENCH / "oracle_calibration.json")
    history = _bar_history()
    owner = de._owner_allow_list()
    env_on = de._env_allow_list()
    from backend.agent import oracle_owner_switch  # noqa: PLC0415

    tab = oracle_owner_switch.state()
    job_order = {name: i for i, name in enumerate(de.ORACLE_JOBS)}
    from backend.agent import oracle_watch  # noqa: PLC0415

    fresh = oracle_watch.new_since()
    try:   # a list file (_read_json keeps dicts only); absent = nothing measured
        savings = json.loads((_BENCH / "oracle_savings.json").read_text(encoding="utf-8"))
    except FileNotFoundError:
        savings = []
    except (OSError, ValueError) as exc:
        logger.warning("[memory_api] oracle_savings.json unreadable: %s", exc)
        savings = []
    savings = savings if isinstance(savings, list) else []
    consumers = []
    # A DECLARED consumer with no bar row (never measured on this engine, e.g. browser_next, click_safety) is still
    # shown: absent from the record is not absent from the runtime. Its row is empty and its gap says so.
    declared = {cid: {"status": "shadow", "rows": 0, "gap": "not measured yet: no bar record for this consumer"}
                for cid in de.CONSUMER_DECLARATIONS if cid not in bar}
    # what it DID lately (the ledger's newest rows, per cohort); a store that cannot be read leaves `recent` None -
    # the bar data still answers
    try:
        recent = sq.oracle_recent()
    except Exception as exc:  # noqa: BLE001 - sqlcipher3 errors are not sqlite3.Error; the bar data must still answer
        logger.warning("[memory_api] route=oracle recent decisions unreadable: %r", exc)
        recent = None
    if recent is not None:   # the user's own verdict on each corona dot (one query for all of them)
        latest = [x for v in recent["consumers"].values() for x in v.get("latest", [])]
        mine = oracle_labels.labels_for(x["event_id"] for x in latest)
        for x in latest:
            x["user_label"] = mine.get(x["event_id"])
    for cid, v in sorted({**bar, **declared}.items()):
        if not isinstance(v, dict):
            continue
        config = v.get("config") or {}
        entry = ((cal.get(config.get("backend_id")) or {}).get(cid)) or {}
        oof = entry.get("oof") or {}
        clauses = _bar_clauses(cid, v, entry)
        cls = entry.get("classes")
        recent_c = None if recent is None else recent["consumers"].get(cid)
        ready, ready_why = _oracle_ready(de, cid, v, recent_c, cid in owner)
        job = de.oracle_job(cid)
        consumers.append({"consumer": cid, "state": v.get("status", "shadow"), "rows": v.get("rows") or 0,
                          # what the tab draws without a list of its own (design 5b): the plain word, the job's
                          # question and its place in the ring - a new job needs no frontend edit
                          "word": de.CONSUMER_WORDS.get(cid), "job_question": job.question,
                          "about": de.CONSUMER_ABOUT.get(cid),
                          "job_order": job_order.get(job.name, len(job_order)),
                          "ready": ready, "ready_why": ready_why,
                          "switch": {"on": cid in owner, "by": ("env" if cid in env_on else "tab" if cid in owner else None),
                                     "at": (tab.get(cid) or {}).get("at")},
                          "eta": _oracle_eta(clauses, recent_c, config.get("criteria_version")),
                          # announced in the last 7 days (oracle_watch): the tab's "new" mark
                          "new_since": fresh.get(cid),
                          # measured same-conditions with/without runs only (benchmarks/oracle_savings.json)
                          "savings": [s for s in savings if isinstance(s, dict) and s.get("consumer") == cid],
                          "auroc": oof.get("auroc"), "ece": v.get("ece"), "ece_oof": oof.get("ece"),
                          "precision": v.get("precision"), "threshold": entry.get("threshold"),
                          "gap": v.get("gap") or "", "fitted_at": entry.get("fitted_at"),
                          "job": de.oracle_job(cid).name, "owner_switch": cid in owner,
                          # the label version the numbers were measured on; None = every stamp pooled (unscoped)
                          "stamp": config.get("criteria_version"),
                          # what the runtime does with its answer NOW (state = what it EARNED; they can differ)
                          "acts": de.how_it_acts(cid),
                          # a bar row of a consumer that is no longer declared (oracle.md 4.1): the view hides it
                          "retired": cid not in de.CONSUMER_DECLARATIONS,
                          "recent": (None if recent is None else
                                     {**recent["consumers"].get(cid, {"cohorts": []}),
                                      "window": recent["window"]}),
                          "clauses": clauses,
                          "first_missing": next((c["id"] for c in clauses if c["met"] is False), None),
                          "curve": _thin(entry.get("knots")),
                          "classes": ({"correct": cls["correct"], "wrong": cls["wrong"]}
                                      if isinstance(cls, dict) and "correct" in cls and "wrong" in cls else None),
                          "history": history.get(cid, [])})
    states: dict[str, int] = {}
    for c in consumers:
        states[c["state"]] = states.get(c["state"], 0) + 1
    return {"consumers": consumers, "states": states}


# -- the snapshot cache: single-flight, short TTL, bounded ----------------------------------------
SNAPSHOT_TTL_S = 60.0              # a result is served this long, then the next request recomputes
SNAPSHOT_CACHE_MAX = 4             # parameter sets kept (the default one plus a few); the oldest goes first
SNAPSHOT_DEFAULTS = (48, 6000, False)   # threads, events, include_eval: what the surface asks for
SNAPSHOT_WARMUP_DELAY_S = 20.0     # after the app is ready, before the warm-up reads the store
SNAPSHOT_WARMUP_TURN_WAIT_S = 300.0   # the warm-up defers to a running turn this long, then goes (as the STT warm does)

_snap_lock = threading.Lock()                       # guards the two dicts below; never held while computing
_snap_cache: dict[tuple, tuple[float, dict]] = {}   # key -> (monotonic time computed, snapshot)
_snap_flight: dict[tuple, Future] = {}              # key -> the computation in progress
_snap_gate = threading.Lock()                       # one snapshot() runs at a time, whatever its parameters


def _snapshot_key(threads: int, events: int, include_eval: bool) -> tuple:
    """The store (its path and its file's mtime/size) and the CLAMPED parameters: threads=999 and threads=120 are one
    entry. The file stamp makes a changed store (a new index, a checkpoint, another file) a new key; a live WAL store
    changes its main file only at a checkpoint, so ordinary writes do not defeat the cache - the TTL bounds those."""
    path = sq.memory_db_path()
    try:
        st = Path(path).stat()
        stamp = (st.st_mtime_ns, st.st_size)
    except OSError:
        stamp = (0, 0)   # missing: the computation raises StoreUnavailable and nothing is cached
    return (str(path), stamp, max(1, min(int(threads), sq.SNAPSHOT_THREADS_MAX)),
            max(1, min(int(events), sq.SNAPSHOT_EVENTS_MAX)), bool(include_eval))


def snapshot_cached(threads: int = SNAPSHOT_DEFAULTS[0], events: int = SNAPSHOT_DEFAULTS[1],
                    include_eval: bool = SNAPSHOT_DEFAULTS[2]) -> dict:
    """sq.snapshot behind a single-flight cache. The first caller of a key computes; a concurrent caller of the same
    key waits for that result (or its exception) and never starts a second computation. A failure is not cached."""
    key = _snapshot_key(threads, events, include_eval)
    with _snap_lock:
        hit = _snap_cache.get(key)
        if hit is not None and time.monotonic() - hit[0] < SNAPSHOT_TTL_S:
            return hit[1]
        flight = _snap_flight.get(key)
        leader = flight is None
        if leader:
            flight = _snap_flight[key] = Future()
    if not leader:
        return flight.result()
    try:
        with _snap_gate:
            data = sq.snapshot(threads=key[2], events=key[3], include_eval=key[4])
    except BaseException as exc:
        with _snap_lock:
            _snap_flight.pop(key, None)
        flight.set_exception(exc)
        raise
    with _snap_lock:
        _snap_cache[key] = (time.monotonic(), data)
        while len(_snap_cache) > SNAPSHOT_CACHE_MAX:
            _snap_cache.pop(min(_snap_cache, key=lambda k: _snap_cache[k][0]))
        _snap_flight.pop(key, None)
    flight.set_result(data)
    return data


@router.get("/snapshot")
def memory_snapshot(threads: int = SNAPSHOT_DEFAULTS[0], events: int = SNAPSHOT_DEFAULTS[1],
                    include_eval: bool = SNAPSHOT_DEFAULTS[2]):
    """threads <= 120 and events <= 12000: a larger value is clamped, like the other limits."""
    return _serve("snapshot", snapshot_cached, threads=threads, events=events, include_eval=include_eval)


def _turn_running() -> bool:
    """True while a user turn is in flight (IdleTracker.busy(): idle_seconds() is exactly 0 only then)."""
    try:
        from backend.core.idle_tracker import get_idle_tracker  # noqa: PLC0415
        return get_idle_tracker().idle_seconds() == 0.0
    except Exception:  # noqa: BLE001 - a probe never blocks the warm-up
        return False


def _snapshot_warmup(delay_s: float) -> None:
    """Fill the default snapshot while nobody waits. Never raises; logs its duration and its failure."""
    try:
        time.sleep(delay_s)
        deadline = time.monotonic() + SNAPSHOT_WARMUP_TURN_WAIT_S
        while _turn_running() and time.monotonic() < deadline:   # no disk work while a turn runs
            time.sleep(2.0)
        t0 = time.perf_counter()
        data = snapshot_cached()
        logger.info("[memory_api] snapshot warm-up done in %.1fs (%d events, %d landmarks)", time.perf_counter() - t0,
                    len(data.get("events", [])), len(data.get("landmarks", [])))
    except Exception as exc:  # noqa: BLE001 - a warm-up is a bonus; a failure is logged, never raised into startup
        logger.warning("[memory_api] snapshot warm-up failed (the first request computes instead): %s: %s",
                       type(exc).__name__, exc)


def start_snapshot_warmup(delay_s: float = SNAPSHOT_WARMUP_DELAY_S) -> Optional[threading.Thread]:
    """Start the one-shot warm-up thread (daemon). Off with IRIS_MEMORY_SNAPSHOT_WARMUP=0. Never raises."""
    try:
        if os.environ.get("IRIS_MEMORY_SNAPSHOT_WARMUP", "1").strip() == "0":
            logger.info("[memory_api] snapshot warm-up off (IRIS_MEMORY_SNAPSHOT_WARMUP=0)")
            return None
        t = threading.Thread(target=_snapshot_warmup, args=(delay_s,), daemon=True, name="iris-memory-snapshot-warm")
        t.start()
        return t
    except Exception as exc:  # noqa: BLE001 - startup never fails on a warm-up
        logger.warning("[memory_api] snapshot warm-up not started: %s", exc)
        return None


@router.get("/search")
def memory_search(q: str = "", kinds: Optional[str] = None, limit: int = sq.SEARCH_LIMIT_DEFAULT):
    """q: words, "phrases" and facets (sq.parse_query); kinds: comma-separated. A search is never a recall: it writes nothing."""
    return _serve("search", sq.search, q, kinds=kinds or None, limit=limit)


@router.get("/oracle")
def memory_oracle():
    return _serve("oracle", oracle_summary)


@router.get("/oracle/decisions")
def memory_oracle_decisions(consumer: str = "", frm: float = 0.0, to: float = 0.0, limit: int = 20):
    """One consumer's decisions in [frm, to] (epoch seconds; one tick of the ring), newest first, at most 20, each with
    the user's own verdict when one exists (`user_label`)."""
    def _read():
        rows = sq.oracle_decisions(consumer, frm, to, limit)
        mine = oracle_labels.labels_for(r["event_id"] for r in rows)
        for r in rows:
            r["user_label"] = mine.get(r["event_id"])
        return {"decisions": rows}
    return _serve("oracle_decisions", _read)


class OracleLabelBody(BaseModel):
    event_id: Optional[str] = None
    verdict: Optional[str] = None


@router.post("/oracle/label")
def memory_oracle_label(body: OracleLabelBody):
    """The user's verdict on one decision ("right" | "wrong"); its own cohort, never pooled (oracle_labels.py)."""
    return _serve("oracle_label", lambda: oracle_labels.label(_store_conn(), body.event_id, body.verdict))


class OracleSwitchBody(BaseModel):
    consumer: Optional[str] = None
    on: Optional[bool] = None


def oracle_switch(consumer: Any, on: Any) -> dict:
    """The owner switches a job on (only when READY, checked HERE, not by the button) or off (only what the tab
    switched on; an .env entry is switched off in .env). Notifies, and returns the consumer's new row."""
    from backend import notifications  # noqa: PLC0415
    from backend.agent import oracle_owner_switch  # noqa: PLC0415

    if not isinstance(consumer, str) or not isinstance(on, bool):
        raise sq.BadRequest("consumer (a string) and on (true or false) are required")
    row = next((c for c in oracle_summary()["consumers"] if c["consumer"] == consumer), None)
    if row is None or row.get("retired"):
        raise sq.NotFound(consumer)
    if on and not row["ready"]:
        raise sq.BadRequest(f"not ready: {row['ready_why']}")
    if not on and row["switch"]["by"] != "tab":
        raise sq.BadRequest("switched on in .env (IRIS_DECISION_ENFORCE) - switch it off there"
                            if row["switch"]["by"] == "env" else "it is not switched on")
    try:
        oracle_owner_switch.set_switch(consumer, on)
    except ValueError as exc:
        raise sq.BadRequest(str(exc)) from exc
    word = row.get("word") or consumer
    notifications.notify("completion", f"{word}: {'it decides now' if on else 'it watches again'}",
                         f"You switched the Oracle job {'on' if on else 'off'} from the Oracle tab.",
                         link=f"memory:oracle:{consumer}", source="oracle")
    return next(c for c in oracle_summary()["consumers"] if c["consumer"] == consumer)


@router.post("/oracle/switch")
def memory_oracle_switch(body: OracleSwitchBody):
    return _serve("oracle_switch", lambda: oracle_switch(body.consumer, body.on))


@router.post("/oracle/label/undo")
def memory_oracle_label_undo(body: OracleLabelBody):
    return _serve("oracle_label_undo", lambda: oracle_labels.undo(_store_conn(), body.event_id))


class CorrectBody(BaseModel):
    """Every field optional here: a missing or wrong one is the correction's own 400, not a 422."""
    action: Optional[str] = None
    target: Optional[str] = None
    reason: Optional[str] = None
    confirm: Optional[str] = None       # a purge: the strand id typed again


class UndoBody(BaseModel):
    correction_id: Optional[str] = None


class UnlockBody(BaseModel):
    passphrase: str


def _store_conn():
    """The app memory connection every other writer uses (the memory interface's mycelium connection). Tests replace it."""
    from backend.agent.ontology_recall import resolve_mycelium_conn  # noqa: PLC0415 - lazy: the agent package is heavy
    from backend.memory import get_memory_interface  # noqa: PLC0415

    conn = resolve_mycelium_conn(get_memory_interface())
    if conn is None:
        raise sq.StoreUnavailable("no memory store is open")
    return conn


@router.post("/correct")
def memory_correct(body: CorrectBody):
    return _serve("correct", lambda: corrections.correct(_store_conn(), body.action, body.target, body.reason, body.confirm))


@router.post("/correct/undo")
def memory_correct_undo(body: UndoBody):
    return _serve("correct_undo", lambda: corrections.undo(_store_conn(), body.correction_id))


@router.get("/corrections")
def memory_corrections(limit: int = corrections.LIST_LIMIT_DEFAULT):
    return _serve("corrections", lambda: corrections.list_corrections(_store_conn(), limit))


# ── Memory key: launcher passphrase mode (OFF during development) ───────────
# Owner decision 2026-10-31: at release the launcher supplies the phrase, and
# the dashboard is the fallback when the user starts IRIS without it. The key
# is held in this process only — never written to disk, the keychain or a log.

@router.get("/key-status")
def memory_key_status():
    """Whether the store is locked and where its key comes from."""
    from backend.core.biometric import (
        memory_is_locked,
        memory_key_source,
        session_memory_key,
    )
    from backend.memory import get_memory_interface

    return JSONResponse({
        "key_source": memory_key_source(),
        "locked": memory_is_locked(),
        "unlocked": session_memory_key() is not None,
        "memory_ready": get_memory_interface() is not None,
    })


@router.post("/unlock")
def memory_unlock(body: UnlockBody, request: Request):
    """Derive the key from the passphrase, prove it opens the store, then keep it.

    Only valid in launcher mode. The phrase is verified BEFORE the key enters
    the process, so a wrong phrase leaves the app exactly as it was (locked).

    A plain def (2026-11-09): FastAPI runs it on a worker thread. As an async
    handler the key derivation and the store open ran ON the event loop and
    held every other request (test_handlers_are_worker_thread_functions_not_async).
    The one async call, initialise_memory, goes back to the loop through
    anyio.from_thread.run.
    """
    from backend.core.biometric import (
        derive_memory_key_from_passphrase,
        memory_key_source,
        set_session_memory_key,
    )

    if memory_key_source() != "launcher":
        return JSONResponse(
            {"ok": False, "error": "not in launcher mode"}, status_code=409
        )
    phrase = (body.passphrase or "").strip()
    if not phrase:
        return JSONResponse(
            {"ok": False, "error": "passphrase required"}, status_code=400
        )

    key = derive_memory_key_from_passphrase(phrase)
    from backend.memory.config import resolve_memory_store_path
    from backend.memory.db import open_encrypted_memory

    try:
        conn = open_encrypted_memory(str(resolve_memory_store_path()), key)
        try:
            conn.execute("select count(*) from sqlite_master").fetchone()
        finally:
            conn.close()
    except Exception:  # noqa: BLE001 — a wrong phrase is an expected outcome
        logger.warning("[memory_api] unlock rejected: the passphrase did not open the store")
        return JSONResponse(
            {"ok": False, "error": "wrong passphrase"}, status_code=401
        )

    set_session_memory_key(key)
    logger.info("[memory_api] memory unlocked for this process (key held in memory only)")

    # The interface could not start while locked; bring it up now.
    try:
        from backend.memory import get_memory_interface, initialise_memory

        if get_memory_interface() is None:
            kernel = getattr(request.app.state, "agent_kernel", None)
            adapter = getattr(kernel, "_model_router", None)
            if adapter is not None:
                import functools

                import anyio.from_thread

                memory = anyio.from_thread.run(
                    functools.partial(initialise_memory, adapter=adapter))
                request.app.state.memory = memory
                if kernel is not None:
                    kernel.set_memory_interface(memory)
    except Exception as exc:  # noqa: BLE001 — the key is valid; report the init
        logger.warning("[memory_api] memory unlock: store opened but init failed: %s", exc)

    return JSONResponse({"ok": True})


# ── Dilithium identity key (recovery phrase -> OS keychain) ──────────────────
# The phrase is the user's secret. It is accepted over the local API, validated,
# hashed to a 48-byte seed and stored in the OS keychain. No endpoint returns
# the seed or the private key; status reports only whether one is configured.
# Switching key_source to "dilithium" and re-keying the store are separate,
# explicit steps (see the dilithium-memory-migration runbook).


class DilithiumImportBody(BaseModel):
    phrase: str


@router.get("/dilithium/status")
def dilithium_status():
    from backend.core.biometric import dilithium_key_status, memory_key_source

    state = dilithium_key_status()
    state["key_source"] = memory_key_source()
    if state["configured"] and state["source"] == "keyring":
        from backend.core.biometric import KeyStorage, dilithium_keypair_from_seed

        seed = KeyStorage.retrieve_dilithium_seed()
        if seed is not None:
            public_key, _secret = dilithium_keypair_from_seed(seed)
            state["public_key"] = public_key.hex()
    return JSONResponse(state)


def _replace_blocked(new_seed: bytes):
    """Refuse to swap the identity when the memory key derives from it.

    With key_source "dilithium" the store key is HKDF(identity private key):
    a new seed would lock the owner out of memory at the next start. Replacing
    is allowed only for the same seed (a restore) or after a rekey.
    """
    import hmac

    from backend.core.biometric import KeyStorage, memory_key_source

    if memory_key_source() != "dilithium":
        return None
    current = KeyStorage.retrieve_dilithium_seed()
    if current is None or hmac.compare_digest(current, new_seed):
        return None
    logger.warning("[Memory] dilithium replace refused: memory key derives from the active identity")
    return JSONResponse(
        {
            "ok": False,
            "error": "Your memory is locked with this identity. Re-key memory before you change it.",
        },
        status_code=409,
    )


@router.post("/dilithium/verify")
def dilithium_verify(body: DilithiumImportBody):
    """Check a phrase against the stored identity. Stores nothing."""
    import hmac

    from backend.core.biometric import KeyStorage, dilithium_seed_from_phrase

    try:
        seed = dilithium_seed_from_phrase(body.phrase)
    except ValueError as exc:
        return JSONResponse({"ok": False, "error": str(exc)}, status_code=400)
    current = KeyStorage.retrieve_dilithium_seed()
    if current is None:
        return JSONResponse({"ok": False, "error": "no identity is configured"}, status_code=404)
    return JSONResponse({"ok": True, "matches": hmac.compare_digest(current, seed)})


@router.post("/dilithium/import")
def dilithium_import(body: DilithiumImportBody):
    from backend.core.biometric import dilithium_seed_from_phrase, import_dilithium_phrase

    try:
        blocked = _replace_blocked(dilithium_seed_from_phrase(body.phrase))
    except ValueError as exc:
        return JSONResponse({"ok": False, "error": str(exc)}, status_code=400)
    if blocked is not None:
        return blocked
    try:
        result = import_dilithium_phrase(body.phrase)
    except ValueError as exc:
        return JSONResponse({"ok": False, "error": str(exc)}, status_code=400)
    except RuntimeError as exc:
        return JSONResponse({"ok": False, "error": str(exc)}, status_code=500)
    return JSONResponse(result)


@router.post("/dilithium/generate")
def dilithium_generate(store: bool = True):
    """Create a new recovery phrase and return it ONCE.

    store=false returns the phrase without saving it: the Home flow shows the
    words, has the user confirm them, then saves through /dilithium/import, so
    a cancelled flow never replaces the active identity.
    """
    from backend.core.biometric import (
        dilithium_keypair_from_seed,
        dilithium_seed_from_phrase,
        generate_dilithium_phrase,
        KeyStorage,
    )

    phrase = generate_dilithium_phrase()
    seed = dilithium_seed_from_phrase(phrase)
    if not store:
        public_key, _secret = dilithium_keypair_from_seed(seed)
        return JSONResponse({"ok": True, "stored": False, "phrase": phrase, "public_key": public_key.hex()})
    blocked = _replace_blocked(seed)
    if blocked is not None:
        return blocked
    if not KeyStorage.store_dilithium_seed(seed):
        return JSONResponse(
            {"ok": False, "error": "could not store the seed in the OS keychain"},
            status_code=500,
        )
    public_key, _secret = dilithium_keypair_from_seed(seed)
    return JSONResponse({"ok": True, "phrase": phrase, "public_key": public_key.hex()})

