"""Hold shadow rows that await a turn verdict from OUTSIDE the process.

WHY (oracle.md 7.5, depth_met, 2026-10-17, owner: "work on depth_met"):
depth_met's incumbent reference is the loop grade - a deterministic rule over
inputs the model never sees, so the Oracle cannot beat it (measured oof AUROC
0.40: its confidence ranks errors BACKWARDS). The honest label is whether the
TURN was actually right: the eval verdict (hidden tests) for eval turns, a
user correction or a re-ask for live turns. That verdict exists only OUTSIDE
the process, AFTER the turn ends - so the row must be HELD from its consult
until the verdict is reported.

THE JOIN: rows are held keyed by ``turn_id``; ``report_verdict(turn_id,
passed)`` stamps them - ``outside_label`` = the verdict, ``label_source`` =
"outcome" - and writes them through the SAME writer that would have written
them immediately. The noul consumers here carry ``chosen`` as a BOOL, so the
report's ``decision_label`` scores ``bool(chosen) == bool(verdict)``: "the
engine said met and the turn was right" / "the engine said met and the turn
was wrong". Rows whose verdict never arrives (a live turn, a crashed harness)
are never lost: the map is bounded drop-oldest and the drop is COUNTED, and
``sweep()`` flushes everything unlabelled on their parity reference.

SAFETY: nothing here can block a consult or a turn - every entry point is
try/except-clean and the hold lives off the answer path (the shadow lane).
A verdict for an unknown turn is a no-op (counted by stats, never an error).

depth_met itself was RETIRED 2026-11-10 (decision_engine.CONSUMERS); the hold
now serves the consumers that still defer to the turn verdict (route_v2,
browser_next, web_intent from v4); done retired 2026-11-29.

DELETION CONTRACT (keep this true): this module, the router in backend/api/eval_verdict.py,
its include_router line in backend/main.py, the verdict POST in
evals/run_evals.py, and the contract test file. Nothing else.
"""
from __future__ import annotations

import threading
from collections import OrderedDict
from typing import Any, Callable, Dict, List, Optional

_PENDING: "OrderedDict[str, List[Dict[str, Any]]]" = OrderedDict()
_CAP = 256          # turns; drop-oldest, counted
_DROPPED = 0
_LOCK = threading.Lock()
# Verdicts already reported, bounded like _PENDING (2026-11-11). A row scored
# on the shadow lane can be deferred AFTER its turn's verdict arrived; it used
# to wait for a verdict that had already come until the cap dropped it (rows of
# since-retired consumers were lost). Such a row is labelled at once.
_VERDICTS: "OrderedDict[str, bool]" = OrderedDict()
# Real tool calls per turn (2026-11-28, route_v2/outcome-v2): a route row's own
# label reads it at verdict time - a planned turn that made no tool call did
# not need the plan. Bounded like _VERDICTS.
_TOOL_CALLS: "OrderedDict[str, int]" = OrderedDict()
# What each eval turn's TASK needs from the web (2026-11-29, web_intent/v4): the
# harness sends it with the verdict (None = the task does not say). Bounded.
_NEEDS_WEB: "OrderedDict[str, bool]" = OrderedDict()
_LATE = 0


def note_tool_call(turn_id: Optional[str]) -> None:
    """One real tool call finished in ``turn_id``. Never raises."""
    tid = str(turn_id or "")
    if not tid:
        return
    try:
        with _LOCK:
            _TOOL_CALLS[tid] = _TOOL_CALLS.get(tid, 0) + 1
            _TOOL_CALLS.move_to_end(tid)
            while len(_TOOL_CALLS) > _CAP:
                _TOOL_CALLS.popitem(last=False)
    except Exception:  # noqa: BLE001
        pass


def tool_calls(turn_id: Optional[str]) -> int:
    """Real tool calls counted in ``turn_id`` so far (0 when unknown)."""
    with _LOCK:
        return int(_TOOL_CALLS.get(str(turn_id or ""), 0))


def route_label(row: Dict[str, Any], passed: bool) -> Any:
    """route_v2's OWN label (outcome-v2): "der" is right when the turn made a
    real tool call (the plan was needed), whatever the turn did after; "direct"
    is right when the turn passed. outcome-v1 used the turn verdict for both,
    so a planned turn that failed on a slow web search or a TTS hang counted
    against the ROUTE (OOF AUROC 0.53-0.59)."""
    ch = str(row.get("chosen") or "")
    if ch == "der":
        return ch if tool_calls(row.get("turn_id")) > 0 else "turn_fail"
    if ch == "direct":
        return ch if passed else "turn_fail"
    return None


def web_need_label(row: Dict[str, Any], passed: bool) -> Any:
    """web_intent's OWN label (v4): "yes" when the eval task needs the web, "no"
    when it does not, whatever the turn did; None (unlabelled) when the task does
    not say. v3 labelled by what the agent USED, so a passed coding turn that ran a
    needless crawl read "web needed" and d1's correct "no" scored wrong (118 of 166
    wrong v3 rows, 2026-11-29)."""
    with _LOCK:
        need = _NEEDS_WEB.get(str(row.get("turn_id") or ""))
    if need is None:
        return None
    return "yes" if need else "no"


def defer(row: Optional[Dict[str, Any]], write: Callable[[dict], None],
          label: Optional[Callable[[dict, bool], Any]] = None) -> bool:
    """HOLD one shadow row until its turn's verdict is reported. Returns True
    when the caller must NOT write it (the verdict path writes it later).

    Returns False (caller writes exactly as before) when the row carries no
    turn_id - no join key means parity is the only reference available, and
    holding it would strand it. Never raises.

    ``label(row, passed)`` (2026-11-10): a row whose label is
    NOT the bare verdict supplies its own rule; it returns the outside label,
    or None to write the row unlabelled. Without it the verdict is the label.
    """
    global _DROPPED, _LATE
    try:
        if not row or not isinstance(row, dict):
            return False
        tid = str(row.get("turn_id") or "")
        if not tid:
            return False
        ent = {"row": row, "write": write, "label": label}
        with _LOCK:
            passed = _VERDICTS.get(tid)
            if passed is not None:
                _LATE += 1
        if passed is not None:
            _stamp_and_write(ent, passed)
            return True
        with _LOCK:
            _PENDING.setdefault(tid, []).append(ent)
            _PENDING.move_to_end(tid)
            while len(_PENDING) > _CAP:
                _, dropped = _PENDING.popitem(last=False)
                _DROPPED += len(dropped)
        return True
    except Exception:  # noqa: BLE001 — a label never blocks a consult
        return False


def report_verdict(turn_id: str, passed: bool,
                   needs_web: Optional[bool] = None) -> int:
    """Stamp this turn's held rows with the verdict and write them. Returns
    the count labelled. A verdict for an unknown turn is a no-op. Never
    raises. ``needs_web``: what the turn's task needs from the web (eval only)."""
    tid = str(turn_id or "")
    if not tid:
        return 0
    try:
        with _LOCK:
            if isinstance(needs_web, bool):
                _NEEDS_WEB[tid] = needs_web
                _NEEDS_WEB.move_to_end(tid)
                while len(_NEEDS_WEB) > _CAP:
                    _NEEDS_WEB.popitem(last=False)
            entries = _PENDING.pop(tid, None) or []
            _VERDICTS[tid] = bool(passed)
            _VERDICTS.move_to_end(tid)
            while len(_VERDICTS) > _CAP:
                _VERDICTS.popitem(last=False)
    except Exception:  # noqa: BLE001
        entries = []
    return sum(1 for ent in entries if _stamp_and_write(ent, bool(passed)))


def _stamp_and_write(ent: Dict[str, Any], passed: bool) -> bool:
    """Label one held row with its turn's verdict and write it. True when it
    was labelled. Never raises."""
    row = ent.get("row") or {}
    labelled = False
    try:
        # A NAMED answer (route_v2's "direct"/"der", 2026-11-10) is scored
        # by name: its own name when the turn passed, a value no name can
        # equal when it failed - as decision_engine.resolve_turn_pending.
        _ch = row.get("chosen")
        _rule = ent.get("label")
        if _rule is not None:
            # the row's own rule; None = write it unlabelled
            _lab = _rule(row, bool(passed))
        elif _ch is not None and not isinstance(_ch, bool):
            _lab = str(_ch) if passed else "turn_fail"
        else:
            _lab = bool(passed)
        if _lab is not None:
            row["outside_label"] = _lab
            row["label_source"] = "outcome"
            labelled = True
    except Exception:  # noqa: BLE001 — a bad row never blocks the rest
        return False
    try:
        ent["write"](row)
    except Exception:  # noqa: BLE001 — a writer failure never propagates
        pass
    return labelled


def sweep() -> int:
    """Flush every held row UNLABELLED (parity reference preserved). For
    shutdown and tests; the bound handles the leaks. Never raises."""
    try:
        with _LOCK:
            entries = [e for lst in _PENDING.values() for e in lst]
            _PENDING.clear()
    except Exception:  # noqa: BLE001
        return 0
    for ent in entries:
        try:
            ent["write"](ent["row"])
        except Exception:  # noqa: BLE001
            pass
    return len(entries)


def stats() -> Dict[str, int]:
    """Counters for the report/log. Never raises."""
    try:
        with _LOCK:
            return {
                "turns_pending": len(_PENDING),
                "rows_pending": sum(len(v) for v in _PENDING.values()),
                "dropped_overflow": _DROPPED,
                "labelled_late": _LATE,
            }
    except Exception:  # noqa: BLE001
        return {"turns_pending": 0, "rows_pending": 0, "dropped_overflow": 0,
                "labelled_late": 0}


def reset() -> None:
    """Test seam."""
    global _DROPPED, _LATE
    with _LOCK:
        _PENDING.clear()
        _VERDICTS.clear()
        _NEEDS_WEB.clear()
        _DROPPED = 0
        _LATE = 0
