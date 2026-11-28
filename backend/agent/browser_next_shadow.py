"""browser_next — which page element should the agent act on? (2026-10-11).

WHY THIS EXISTS. The Oracle's tool-calling consumers ask d1 to copy the tool
model's PROCEDURE (read before edit), which is not in the state: tool_choice
parity stayed 50.8% -> 54.3% even after the frame carried the step's own calls
(pin_c66d84ce99f6). A browser element choice is the opposite kind of question:
the answer IS in the state - the step's goal and the page's numbered element
list, the same list the tool model reads - so it is a System One decision in
d1's own shape (a choice over named options).

SHADOW ONLY. Nothing here changes what runs. At every ``browser_act`` on an
element, d1 is asked which element the step should act on, given the goal and
the page the model saw; the row is paired with the element the model chose
(``brain_choice``). When the consult agrees at a calibrated confidence that
clears the bar, a later change may let the Oracle make the click itself and
skip a model call - not before.

THE STATE is the `route` job's fields: goal, done_when, calls_this_step and the
page (title, url, text digest) as ``last_result``. The element labels are the
OPTIONS (rendered into the option lines as dynamic criteria), never state text.
"""

from __future__ import annotations

import hashlib
import logging
import re
import threading
from collections import OrderedDict
from typing import Any, Callable, Dict, List, Optional, Tuple

logger = logging.getLogger("browser_next_shadow")

BROWSER_NEXT_CONSUMER = "browser_next"
BROWSER_NEXT_INSTRUCTION = (
    "Which page element should be acted on next to make progress on the goal?"
)
CRITERIA_VERSION = "browser_next/v1"

# The marker browser_tools._do_observe writes before the numbered list.
_ELEMENTS_MARK = "Elements (pass the number as element_id to browser_act):"
_LINE = re.compile(r"^\[(\d+)\]\s+(.*)$")
# The option set is bounded: the reference's code pool is A..Z then 00..99.
_MAX_OPTIONS = 120
_ROW_TOP = 8  # candidates kept on the row (bounded row size)

AUTO_ENGINE = object()
_ROW_SINK: Optional[Callable[[dict], None]] = None

# The sampled rung's stamp. v3 (2026-11-27, owner: "fix the label"): a forced
# click is graded by the CLICK alone - failed, page unchanged, or undone by the
# agent's next "back" = wrong; the page changed and stayed = right. The turn
# verdict never labels it (v2: 5 of 6 turn-failure rows were clicks the model
# chose too and that worked; they inverted the ranking, OOF AUROC 0.188).
SAMPLED_STAMP = "browser_next/outcome-v4"
# v4 (2026-11-28): a form control (textbox, radio, ...) whose act "did not
# change the page" is UNSCORED, not wrong - filling a field never navigates
# (v3: 6 of 16 wrong rows were b07 form fills the model chose too, at
# confidence 0.88-0.97); the blind-spot key reads the "Page:" line.
# what the browser writes when an act changed nothing (browser_tools._do_act)
_UNCHANGED_MARK = "The page did not change."
CLICK_OUTCOMES = ("failed", "unchanged", "undone", "changed")
# roles whose act edits the page in place: "did not change" is no evidence
_FORM_ROLES = frozenset({"textbox", "searchbox", "radio", "checkbox", "combobox",
                         "spinbutton", "slider", "switch", "listbox", "option"})
_PAGE_LINE = re.compile(r'^\s*Page: ".*$', re.M)

# Elements that were WRONG as forced clicks, per page, across runs in this
# process (v2 traffic: the overlay-covered b06 element 2 was forced in 8 runs;
# the per-node memory forgot it every run). Bounded LRU, never persisted.
_BLIND_MAX = 512
_BLIND: "OrderedDict[str, int]" = OrderedDict()
_BLIND_LOCK = threading.Lock()


def blind_key(page_head: str, label: str) -> str:
    """One page + one element label: the page line (title + url) of the head."""
    # the "Page: \"title\" - url" line; the head's FIRST line is the previous
    # action's text and changes every call (v3: the b06 Search button was
    # forced again in 4 runs because the key never matched)
    m = _PAGE_LINE.search(page_head or "")
    page = m.group(0).strip() if m else (
        (page_head or "").strip().splitlines()[0] if (page_head or "").strip() else "")
    return hashlib.sha1(f"{page}|{(label or '').strip().lower()}".encode("utf-8")).hexdigest()[:16]


def _blind_seen(key: str) -> bool:
    with _BLIND_LOCK:
        return bool(key) and key in _BLIND


def _blind_add(key: str) -> None:
    if not key:
        return
    with _BLIND_LOCK:
        _BLIND[key] = _BLIND.get(key, 0) + 1
        _BLIND.move_to_end(key)
        while len(_BLIND) > _BLIND_MAX:
            _BLIND.popitem(last=False)


def reset_blind_spots() -> None:
    """Test seam."""
    with _BLIND_LOCK:
        _BLIND.clear()


def set_row_sink(sink: Optional[Callable[[dict], None]]) -> None:
    """Install (or clear) the process-wide row sink. Test seam / ledger wiring."""
    global _ROW_SINK
    _ROW_SINK = sink


def emit_row(row: Optional[dict], conversation_id: Optional[str] = None) -> None:
    """Hand a shadow row to the installed sink AND log it for the A/B analysis. Never raises.
    ``conversation_id`` is logged only (never added to the row): the A/B analysis
    joins browser_next rows to tasks by conversation, and the row shape is pinned.
    The log line fires even when a sink is installed - production installs one, so
    without this the gate's browser_next rows metric reads 0 (found 2026-11-18)."""
    if not row:
        return
    logger.info(f"[browser_next] shadow row conv={conversation_id or ''} "
                f"chosen={row.get('chosen')} brain={row.get('brain_choice')} "
                f"conf={row.get('confidence')}")
    sink = _ROW_SINK
    if callable(sink):
        try:
            sink(row)
        except Exception as e:  # noqa: BLE001 — an observer never blocks
            logger.debug(f"[browser_next] row sink failed: {e!r}")


def parse_page(text: str) -> Tuple[str, List[Tuple[str, str]]]:
    """``(page head, [(element id, label), ...])`` from an observation's content.

    The head is everything before the element list (title, url, text digest);
    the elements are the numbered lines after it. ``("", [])`` when the text
    carries no element list (the previous call was not an observation)."""
    if not text or _ELEMENTS_MARK not in text:
        return "", []
    head, _, body = text.partition(_ELEMENTS_MARK)
    elements: List[Tuple[str, str]] = []
    for line in body.splitlines():
        m = _LINE.match(line.strip())
        if m:
            elements.append((m.group(1), m.group(2).strip()[:80] or f"element {m.group(1)}"))
            if len(elements) >= _MAX_OPTIONS:
                break
    return head.strip(), elements


def register_browser_next_consumer() -> bool:
    """Register the consumer's criteria (declared choice). Idempotent."""
    try:
        from backend.agent.decision_engine import (
            get_consumer_spec,
            needs_upgrade,
            register_declared,
        )
        if not needs_upgrade(get_consumer_spec(BROWSER_NEXT_CONSUMER)):
            return False
        register_declared(BROWSER_NEXT_CONSUMER, BROWSER_NEXT_INSTRUCTION)
        return True
    except Exception as e:  # noqa: BLE001 — criteria are best-effort
        logger.debug("[browser_next] consumer spec unavailable: %s", e)
        return False


def _scope_now() -> Dict[str, str]:
    try:
        from backend.agent.decision_engine import scope_now

        return scope_now()
    except Exception:  # noqa: BLE001 - scope is best-effort
        return {}


def score(frame: Dict[str, Any], options: List[str], engine: Any) -> Optional[Any]:
    """d1's choice over the element ids, or None. Never raises."""
    try:
        register_browser_next_consumer()
        if engine is AUTO_ENGINE:
            from backend.agent.decision_engine import get_decision_engine

            engine = get_decision_engine()
        if engine is None:
            return None
        return engine.decide(BROWSER_NEXT_CONSUMER, options, frame)
    except Exception as e:  # noqa: BLE001 — a shadow never raises
        logger.debug("[browser_next] score failed: %r", e)
        return None


def _browser_input_key(state: str) -> str:
    """The dedupe key for a browser_next row: one row per distinct INPUT.

    The report's honest dedupe key (docs/architecture/oracle.md 6.1 rule 1).
    Without it the ledger key (consumer, engine, confidence, chosen,
    reference, correct) collapses DIFFERENT pages that the quantized engine
    answered with the same confidence.
    """
    try:
        from backend.agent.surface_shadow import input_key as _ik

        return _ik(BROWSER_NEXT_CONSUMER, state or "", None)
    except Exception:  # noqa: BLE001 - the key is best-effort
        return ""


_OPTIONS_MAX = 120      # = decision_engine.OPTION_CEILING
_OPTION_TEXT_MAX = 120  # = decision_backend_d1._OPTION_TEXT_CAP (what d1 reads)


def row_options(elements) -> list:
    """The FULL option list with the text d1 read ([[id, label], ...]), so a
    replay asks the live question (2026-11-27: the row kept only the top-8 ids
    and no labels - an answer-key replay reproduced 111 of 400 picks).
    Bounded: <= 120 options of <= 120 chars."""
    return [[str(eid), str(label or "")[:_OPTION_TEXT_MAX]]
            for eid, label in list(elements)[:_OPTIONS_MAX]]


def shadow_row(ds: Any, brain_choice: str, action: str,
               scope: Optional[Dict[str, str]] = None,
               state: str = "", brain_ok: Optional[bool] = None,
               input_key: Optional[str] = None,
               options: Optional[list] = None) -> Optional[dict]:
    """The row for one element judgment, or None (no score, no row)."""
    if ds is None:
        return None
    ranked = sorted(ds.distribution or (), key=lambda c: -c.prob)
    top = ranked[:_ROW_TOP]
    # The model's element ALWAYS rides the row: the report reads a reference
    # missing from the candidates as "truncated off the menu" (unscoreable) -
    # measured: 7 of the first 14 rows were lost that way.
    top += [c for c in ranked[_ROW_TOP:] if c.name == str(brain_choice)]
    row = {
        "consumer_id": BROWSER_NEXT_CONSUMER,
        "job": "route",
        "chosen": str(ds.chosen),
        "confidence": round(float(ds.confidence), 4),
        "candidates": [{"name": c.name, "prob": round(c.prob, 4)} for c in top],
        "n_options": len(ds.distribution or ()),
        "engine_latency_ms": ds.engine_latency_ms,
        "brain_choice": str(brain_choice),
        "action": str(action or ""),
        "shadow": True,
        "criteria_version": CRITERIA_VERSION,
        # replay keys: what d1 read (the page head; the element labels are the
        # options) and whether the model's act worked
        "state": (state or "")[:2000],
        "brain_ok": brain_ok,
    }
    if options:
        row["options"] = options
    if input_key:
        # The report's honest dedupe key (docs/architecture/oracle.md 6.1
        # rule 1): a row counts once per distinct INPUT.
        row["input_key"] = input_key
    if scope:
        row.update(scope)
    return row


def sampled_pick(
    *,
    goal: str,
    page_text: str,
    element_id: Any,
    done_when: Optional[str] = None,
    calls_this_step: Optional[str] = None,
    engine: Any = AUTO_ENGINE,
    holder: Optional[Dict[str, Any]] = None,
) -> Optional[str]:
    """The sampled rung (2026-11-10, owner: "add the honest label"): on a
    bounded share of clicks the ORACLE'S element is clicked, and the turn
    verdict labels that choice. Parity with the tool model's element could
    never show which click was right (agreement 6/14 on this engine); the
    turn verdict can. Returns the element id to click, or None (the model's
    click stands). Synchronous: one Oracle call on sampled clicks only."""
    try:
        from backend.agent.decision_engine import sampled_consult_ok, sampled_row

        scope = _scope_now()
        key = "|".join((scope.get("turn_id", ""), scope.get("step_id", ""),
                        str(scope.get("call_ordinal", "")), str(element_id)))
        if not sampled_consult_ok(BROWSER_NEXT_CONSUMER, key):
            return None
        head, elements = parse_page(page_text)
        ids = [e[0] for e in elements]
        target = str(element_id).strip() if element_id is not None else ""
        if not ids or target not in ids:
            return None
        frame = {
            "goal": (goal or "")[:200],
            "done_when": (done_when or "")[:200] or None,
            "calls_this_step": (calls_this_step or "")[-300:] or None,
            "last_result": head[:800] or None,
            "option_criteria": {eid: label for eid, label in elements},
        }
        ds = score(frame, ids, engine)
        if ds is None or str(ds.chosen) not in ids:
            return None
        # Never force an element that was WRONG as a forced click: on this step
        # (holder["failed"]) or on this page in any earlier run (the blind-spot
        # memory). 2026-11-27: the overlay-covered b06 element 2 was forced in
        # 8 runs. The model's click stands.
        _label = dict(elements).get(str(ds.chosen), "")
        _bkey = blind_key(head, _label)
        if holder is not None and str(ds.chosen) in holder.get("failed", ()):
            return None
        if _blind_seen(_bkey):
            logger.info("[browser_next] blind spot: not forcing %r on this page", _label[:60])
            return None
        try:
            from backend.agent.decision_engine import job_input

            state = job_input(BROWSER_NEXT_CONSUMER, frame).text
        except Exception:  # noqa: BLE001 - a replay key never blocks a row
            state = ""
        row = sampled_row(
            BROWSER_NEXT_CONSUMER, str(ds.chosen), float(ds.confidence),
            engine_latency_ms=ds.engine_latency_ms, brain_choice=target,
            # its own cohort, never pooled with the parity rows or with the
            # turn-verdict cohorts v1 / v2 (SAMPLED_STAMP)
            criteria_version=SAMPLED_STAMP, n_options=len(ids),
            # unscored until the click is graded, never "right" by default
            label_source="outcome",
            # the question d1 read (2026-11-27): the outcome rows are the
            # honest label, and without state + options none could be replayed
            state=state[:2000], options=row_options(elements),
            candidates=[{"name": c.name, "prob": round(c.prob, 4)}
                        for c in sorted(ds.distribution or (), key=lambda c: -c.prob)[:_ROW_TOP]],
            input_key=_browser_input_key(state), **scope)
        if holder is not None:
            # the caller grades the row by the click itself (settle_click)
            holder["row"] = row
            holder["blind_key"] = _bkey
        else:
            emit_row(row)  # no caller to grade it: unscored, never turn-labelled
        logger.info("[browser_next] sampled click oracle=%s model=%s conf=%.3f",
                    ds.chosen, target, float(ds.confidence))
        return str(ds.chosen)
    except Exception as e:  # noqa: BLE001 - the model's click stands on any fault
        logger.debug("[browser_next] sampled pick failed: %r", e)
        return None


def click_outcome(ok: bool, result_text: str, next_action: Optional[str] = None) -> str:
    """The forced click's grade from outside evidence only.

    ``failed``: the act did not run. ``undone``: the agent's next call is
    browser_act "back". ``unchanged``: the browser reported "The page did not
    change." ``changed``: the page changed and was not undone - the one RIGHT
    outcome."""
    if not ok:
        return "failed"
    if str(next_action or "").strip().lower() == "back":
        return "undone"
    if _UNCHANGED_MARK in str(result_text or ""):
        return "unchanged"
    return "changed"


def _chosen_role(row: dict) -> str:
    """The forced element's role word ('radio' from 'radio "Large"')."""
    for o in row.get("options") or ():
        if isinstance(o, (list, tuple)) and len(o) == 2 and str(o[0]) == str(row.get("chosen")):
            return str(o[1]).strip().split(" ", 1)[0].lower()
    return ""


def settle_click(row: Optional[dict], outcome: str, blind: str = "") -> None:
    """Label a sampled (forced) click by its click outcome and emit it; a wrong
    one also enters the blind-spot memory for its page. Never raises."""
    if not isinstance(row, dict) or outcome not in CLICK_OUTCOMES:
        return
    try:
        from backend.agent.decision_engine import OUTCOME_TURN_FAIL

        if outcome == "unchanged" and _chosen_role(row) in _FORM_ROLES:
            row["outside_label"] = None  # unscored: no evidence either way
            row["label_reference"] = "click_form"
            emit_row(row)
            return
        right = outcome == "changed"
        row["outside_label"] = str(row.get("chosen")) if right else OUTCOME_TURN_FAIL
        row["label_reference"] = f"click_{outcome}"
        if not right:
            _blind_add(blind)
        emit_row(row)
    except Exception as e:  # noqa: BLE001 - a label never blocks a node
        logger.debug("[browser_next] settle failed: %r", e)


def record_browser_next(
    *,
    goal: str,
    page_text: str,
    element_id: Any,
    action: str,
    done_when: Optional[str] = None,
    calls_this_step: Optional[str] = None,
    engine: Any = AUTO_ENGINE,
    brain_ok: Optional[bool] = None,
    scope: Optional[dict] = None,
    via: Optional[str] = None,
    conversation_id: Optional[str] = None,
) -> bool:
    """Submit the consult on the ``oracle_shadow`` lane. Returns True when a
    consult was queued. The values are bound NOW (the page and the step change
    after this call). No element list, or the model's element not on it, means
    no row: an element the menu never offered is unscoreable, never wrong.

    ``scope`` (turn_id / step_id / session, captured by the caller on the node
    thread) is used INSTEAD of ``_scope_now()``, which is empty on a Workbench
    callback thread. ``via`` names the path that made the click ("run_python");
    both default to None, and then the row is exactly what it always was."""
    head, elements = parse_page(page_text)
    ids = [e[0] for e in elements]
    target = str(element_id).strip() if element_id is not None else ""
    if not ids or target not in ids:
        return False
    frame = {
        "goal": (goal or "")[:200],
        "done_when": (done_when or "")[:200] or None,
        "calls_this_step": (calls_this_step or "")[-300:] or None,
        "last_result": head[:800] or None,
        # the element labels go into the OPTION LINES ("A Sign in"), never the state
        "option_criteria": {eid: label for eid, label in elements},
    }
    scope = dict(scope) if scope else _scope_now()
    try:
        from backend.agent.decision_engine import job_input

        state = job_input(BROWSER_NEXT_CONSUMER, frame).text
    except Exception:  # noqa: BLE001 - a replay key never blocks a row
        state = ""

    def _job() -> None:
        row = shadow_row(score(frame, ids, engine), target, action, scope,
                         state=state, brain_ok=brain_ok,
                         input_key=_browser_input_key(state),
                         options=row_options(elements))
        if row is not None and via:
            row["via"] = str(via)
        emit_row(row, conversation_id)

    try:
        from backend.utils.durability_queue import lane

        if not lane("oracle_shadow").submit("browser_next", _job):
            logger.warning("[browser_next] shadow row dropped (lane full)")
            return False
        return True
    except Exception as e:  # noqa: BLE001 — a shadow never raises
        logger.warning("[browser_next] shadow submit failed: %r", e)
        return False
