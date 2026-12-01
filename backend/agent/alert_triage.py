"""alert_triage - how critical is this app alert? (owner, 2026-12-01)

Every notification (backend/notifications.py) gets a LEVEL - critical / important / info - and the level picks
where it goes (the panel, Telegram, email, an MCP). The INCUMBENT is ``rule_level`` (by kind and source). The
Oracle scores the same alert on the ``alert_triage`` lane, never on the notify() caller's path:

  * shadow (default): the rule's level stands; the row records both answers (``rule_choice`` beside ``chosen``).
    A live row carries NO outside label until the owner gives a verdict, so it is shown, never scored: the
    rule's answer is not the truth, the owner's policy is (oracle.md 7.6 - a parity label would cap the job at
    a free rule's quality).
  * decides (``decision_engine.oracle_acts``: the owner's switch + the earned bar + a fitted threshold): the
    Oracle's level replaces the rule's above its calibrated threshold.
  * THE FLOOR, whoever decides: a crash or a security alert never drops below "important".

The outside label: the owner-policy answer key (evals/safety/alert_sheet.py), scored by
scripts/bench_alert_triage.py into its own ledger (never the app store), and the owner's verdicts on live rows
(the Oracle tab, label_source "user").
"""
from __future__ import annotations

import logging
from typing import Any, Dict, Optional

logger = logging.getLogger("alert_triage")

CONSUMER_ID = "alert_triage"
# v3 (2026-12-01): the question names the three answers' meaning. Measured on the sheet split (114 items, d1-2b):
# "How critical is this alert..." accuracy 0.737, precision of the 60 most confident 0.900; this line 0.781 / 0.983.
INSTRUCTION = ("Is something at risk that needs the owner now (critical), should the owner see it soon (important), "
               "or is it only for the record (info)?")
LABELS = ("critical", "important", "info")
CRITERIA_VERSION = "alert_triage/v3"   # v2: option lines within the 120-char cap; v3: the question line
LABEL_SHEET = "answer_sheet"

_RANK = {"info": 0, "important": 1, "critical": 2}
# A crash or a security alert never drops below this level, whoever decides (the Oracle may raise, never bury it).
FLOOR_SOURCES = {"crash": "important", "security": "important"}

# Who raised the alert, in words the model reads (the source ids are app-internal).
_SOURCE_WORDS = {
    "crash": "IRIS crash report",
    "security": "IRIS safety gate",
    "turn": "a request the owner made",
    "system": "IRIS itself",
    "oracle": "the Oracle",
    "client": "this window",
}

AUTO_ENGINE = object()   # adopt the engine singleton
# The process-wide engine (click_safety_shadow's pattern): AUTO_ENGINE = the singleton; a test sets None (no engine:
# the rule decides, no model call, no ledger row) or a fake. A call's own ``engine`` argument wins over it.
ENGINE: Any = AUTO_ENGINE


def source_words(source: str) -> str:
    s = str(source or "")
    if s.startswith("mcp:"):
        return f"{s[4:] or 'an outside service'} (outside channel)"
    return _SOURCE_WORDS.get(s, s or "unknown")


def statement(kind: str, source: str, title: str, message: str) -> str:
    """The consult's text: the alert itself first (the job's budget trims from the END), then its type and sender."""
    body = str(title or "").strip()
    msg = " ".join(str(message or "").split())[:300]
    if msg:
        body = f"{body}. {msg}"
    return f"{body} | type: {kind or 'alert'} | from: {source_words(source)}"


def rule_level(kind: str, source: str) -> str:
    """THE INCUMBENT: a crash or the safety gate -> critical; an error -> important; anything else -> info."""
    if str(source or "") in ("crash", "security"):
        return "critical"
    return "important" if kind == "error" else "info"


def apply_floor(level: str, source: str) -> str:
    floor = FLOOR_SOURCES.get(str(source or ""))
    if floor and _RANK.get(level, 0) < _RANK[floor]:
        return floor
    return level


def register_consumer() -> None:
    """Register the declared criteria with this site's instruction and labels (idempotent)."""
    from backend.agent.decision_engine import get_consumer_spec, needs_upgrade, register_declared

    if needs_upgrade(get_consumer_spec(CONSUMER_ID)):
        register_declared(CONSUMER_ID, INSTRUCTION, LABELS)


def _engine(engine: Any) -> Any:
    if engine is AUTO_ENGINE:
        engine = ENGINE
    if engine is AUTO_ENGINE:
        from backend.agent.decision_engine import get_decision_engine

        return get_decision_engine()
    return engine


def score(text: str, engine: Any = AUTO_ENGINE) -> Any:
    """The Oracle's DecisionScore for one alert line, or None (no engine / no answer). Blocking: run it on a lane."""
    eng = _engine(engine)
    if eng is None:
        return None
    register_consumer()
    return eng.decide(CONSUMER_ID, list(LABELS), {"goal": text[:512]})


def input_key(state: Dict[str, Any]) -> str:
    try:
        from backend.agent.surface_shadow import input_key as _ik

        return _ik(CONSUMER_ID, str(state.get("goal", "")), state)
    except Exception:  # noqa: BLE001 - the key is best-effort
        return ""


def shadow_row(ds: Any, state: Dict[str, Any], *, outside: Optional[str] = None,
               label_source: Optional[str] = None, rule: Optional[str] = None,
               acted: bool = False) -> Optional[dict]:
    """One ledger row, or None (no score). ``outside`` = the policy level (sheet) or the owner's verdict: scored first
    (decision_label). A live row carries only ``rule_choice`` (shown, never scored)."""
    if ds is None:
        return None
    row: Dict[str, Any] = {
        "consumer_id": CONSUMER_ID,
        "job": "triage",
        "chosen": str(ds.chosen),
        "confidence": round(float(ds.confidence), 4),
        "engine_latency_ms": getattr(ds, "engine_latency_ms", None),
        "shadow": True,
        "criteria_version": CRITERIA_VERSION,
        "input_key": input_key(state),
        "state": state,
        "candidates": [{"name": str(c.name), "prob": round(float(c.prob), 4)}
                       for c in (getattr(ds, "distribution", None) or ())],
    }
    if outside is not None:
        row["outside_label"] = str(outside)
        row["brain_choice"] = str(outside)
        row["label_source"] = label_source or LABEL_SHEET
    if rule is not None:
        row["rule_choice"] = rule
    if acted:
        row["acted"] = True
    return row


def decide_level(kind: str, source: str, title: str, message: str,
                 engine: Any = AUTO_ENGINE) -> Dict[str, Any]:
    """THE DECISION SITE: {level, by, rule, oracle, confidence, row}. Blocking (the model call); never raises.

    The rule decides unless ``oracle_acts`` says the Oracle's calibrated confidence clears its threshold; the floor
    applies to either answer."""
    rule = rule_level(kind, source)
    out: Dict[str, Any] = {"level": apply_floor(rule, source), "by": "rule", "rule": rule,
                           "oracle": None, "confidence": None, "row": None}
    try:
        state = {"goal": statement(kind, source, title, message)}
        ds = score(state["goal"], engine)
        if ds is None:
            return out
        chosen = str(ds.chosen)
        conf = float(ds.confidence)
        out["oracle"], out["confidence"] = chosen, round(conf, 4)
        acted = False
        if chosen in LABELS:
            from backend.agent.decision_engine import oracle_acts

            if oracle_acts("alert_triage", conf):   # the literal: test_no_decision_site_contract finds sites by name
                out["level"], out["by"], acted = apply_floor(chosen, source), "oracle", True
        out["row"] = shadow_row(ds, state, rule=rule, acted=acted)
    except Exception as e:  # noqa: BLE001 - the rule's level stands
        logger.warning("[alert_triage] decide failed (rule stands): %r", e)
    return out


def write_row(row: Optional[dict], session_id: str = "alerts") -> None:
    """The live row onto the ledger (the tool bridge's one ordered writer). Never raises."""
    if not row:
        return
    try:
        from backend.agent.decision_engine import get_decision_engine
        from backend.agent.tool_bridge import get_agent_tool_bridge

        meta = dict(row)
        meta.setdefault("route", "shadow")
        if not meta.get("engine"):
            meta["engine"] = str(getattr(get_decision_engine(), "model_id", "") or "")
        get_agent_tool_bridge().record_decision(meta, "shadow", session_id=session_id)
    except Exception as e:  # noqa: BLE001 - a row never breaks an alert
        logger.warning("[alert_triage] row not written: %r", e)
