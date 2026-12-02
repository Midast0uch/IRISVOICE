"""mail_triage - how urgent is this email for the owner? (owner, 2026-12-02: "is the Oracle helping with the email
task... if it is doing any type of sorting")

SHADOW ONLY until it earns the bar (rows >= 100, precision >= 0.90, ECE <= 0.05 on the active engine). Same shape as
alert_triage (one item, three levels) and it reuses that job's engine handle and ledger writer; it has no decision
site - the cloud model still groups emails in the reply - so nothing in IRIS acts on its answer yet.

  * LIVE: when a Gmail search/list answers inside a task, each message is scored on the ``mail_triage`` lane (never
    the answer path) and a shadow row is written with the incumbent's answer beside it. No outside label yet.
  * OUTSIDE LABEL (scripts/bench_mail_triage.py): what the OWNER later DID with the email, read from Gmail once the
    email is at least 2 days old - replied in its thread or starred = needs action; opened = worth a look; still
    unread = low. Only user actions; never Gmail's IMPORTANT guess, never the Oracle's own answer.
  * The line the Oracle reads (``statement``) holds sender, subject, snippet and Gmail's category - NEVER the outcome
    labels (UNREAD / STARRED / a reply), or the label would leak into the input.

INCUMBENT (``rule_level``): Gmail's own category - promotions / social / updates / forums -> low; else worth a look.
"""
from __future__ import annotations

import logging
import re
from typing import Any, Dict, Iterable, List, Optional

logger = logging.getLogger("mail_triage")

CONSUMER_ID = "mail_triage"
INSTRUCTION = ("Does this email need the owner to act or reply (critical), is it worth a look soon (important), "
               "or is it low priority (info)?")
LABELS = ("critical", "important", "info")   # shown as: needs action / worth a look / low priority
CRITERIA_VERSION = "mail_triage/v1"
LABEL_SOURCE = "user_action"

_CATEGORY_WORDS = {
    "CATEGORY_PROMOTIONS": "promotions", "CATEGORY_SOCIAL": "social", "CATEGORY_UPDATES": "updates",
    "CATEGORY_FORUMS": "forums", "CATEGORY_PERSONAL": "personal",
}
_LOW_CATEGORIES = {"CATEGORY_PROMOTIONS", "CATEGORY_SOCIAL", "CATEGORY_UPDATES", "CATEGORY_FORUMS"}
# Outcome labels: what the owner did. They decide the outside label and must never reach the model's input.
OUTCOME_LABELS = frozenset({"UNREAD", "STARRED", "IMPORTANT", "SENT"})


def category(labels: Iterable[str]) -> str:
    for lab in labels or ():
        if lab in _CATEGORY_WORDS:
            return _CATEGORY_WORDS[lab]
    return "primary"


# Newsletters pad the preview with invisible characters (U+034F, U+FEFF, zero-width, soft hyphen) - measured 2026-12-02:
# one snippet was mostly padding, wasting the Oracle's 512-char input.
_INVISIBLE = re.compile("[͏­​-‏⁠-⁤﻿]")


def statement(sender: str, subject: str, snippet: str, labels: Iterable[str] = ()) -> str:
    """The consult's text: subject first (the job budget trims from the END), then the sender, the snippet and the
    Gmail category. No outcome label ever."""
    subj = " ".join(_INVISIBLE.sub("", str(subject or "")).split())[:160] or "(no subject)"
    snip = " ".join(_INVISIBLE.sub("", str(snippet or "")).split())[:220]
    return f"{subj} | from: {' '.join(str(sender or '').split())[:80]} | {snip} | category: {category(labels)}"


def rule_level(labels: Iterable[str]) -> str:
    """THE INCUMBENT: Gmail's category. Never 'critical' - a category cannot say an email needs a reply."""
    return "info" if set(labels or ()) & _LOW_CATEGORIES else "important"


def outcome_level(labels: Iterable[str], replied: bool) -> str:
    """THE OUTSIDE LABEL from the owner's own action (bench only; the email must be >= 2 days old)."""
    labs = set(labels or ())
    if replied or "STARRED" in labs:
        return "critical"
    return "info" if "UNREAD" in labs else "important"


def register_consumer() -> None:
    from backend.agent.decision_engine import get_consumer_spec, needs_upgrade, register_declared

    if needs_upgrade(get_consumer_spec(CONSUMER_ID)):
        register_declared(CONSUMER_ID, INSTRUCTION, LABELS)


def score(text: str, engine: Any = None) -> Any:
    """The Oracle's DecisionScore for one email line, or None. Blocking (a model call): run it on a lane."""
    from backend.agent import alert_triage

    eng = alert_triage._engine(alert_triage.AUTO_ENGINE if engine is None else engine)
    if eng is None:
        return None
    register_consumer()
    return eng.decide(CONSUMER_ID, list(LABELS), {"goal": text[:512]})


def shadow_row(ds: Any, state: Dict[str, Any], *, rule: str, outside: Optional[str] = None) -> Optional[dict]:
    """One ledger row (alert_triage's shape, this consumer's id); ``outside`` = the owner-action label (bench)."""
    if ds is None:
        return None
    from backend.agent import alert_triage

    row: Dict[str, Any] = {
        "consumer_id": CONSUMER_ID, "job": "triage", "chosen": str(ds.chosen),
        "confidence": round(float(ds.confidence), 4), "engine_latency_ms": getattr(ds, "engine_latency_ms", None),
        "shadow": True, "criteria_version": CRITERIA_VERSION, "input_key": alert_triage.input_key(state),
        "state": state, "rule_choice": rule,
        "candidates": [{"name": str(c.name), "prob": round(float(c.prob), 4)}
                       for c in (getattr(ds, "distribution", None) or ())],
    }
    if outside is not None:
        row["outside_label"] = row["brain_choice"] = str(outside)
        row["label_source"] = LABEL_SOURCE
    return row


def _score_live(messages: List[Dict[str, Any]], session_id: str) -> None:
    """Lane job: score each message, write its shadow row. Never raises."""
    from backend.agent import alert_triage

    for m in messages[:25]:  # bounded: one search page
        try:
            labels = m.get("labels") or []
            state = {"goal": statement(m.get("from", ""), m.get("subject", ""), m.get("snippet", ""), labels)}
            row = shadow_row(score(state["goal"]), state, rule=rule_level(labels))
            alert_triage.write_row(row, session_id=session_id)
            # the scam question on the same email (its own consumer, one question per run)
            from backend.agent import mail_phish

            flag = mail_phish.rule_flag(m.get("from", ""), m.get("subject", ""), m.get("snippet", ""))
            p_state = {"goal": mail_phish.statement(m.get("from", ""), m.get("subject", ""), m.get("snippet", ""))}
            alert_triage.write_row(mail_phish.shadow_row(mail_phish.score(p_state["goal"]), p_state,
                                                         rule="scam" if flag else "safe"), session_id=session_id)
        except Exception as exc:  # noqa: BLE001 - a shadow row never matters to the reply
            logger.warning("[mail_triage][%s] shadow row failed: %r", session_id, exc)


def observe(server: str, tool: str, data: Any, session_id: str = "mail") -> bool:
    """A Gmail list/search answered inside a task: queue the shadow scoring on the mail_triage lane (off the answer
    path). True when queued. Never raises."""
    try:
        if server != "gmail" or tool not in ("gmail_search", "gmail_list_inbox"):
            return False
        msgs = data.get("messages") if isinstance(data, dict) else None
        if not isinstance(msgs, list) or not msgs:
            return False
        from backend.utils.durability_queue import lane

        return bool(lane("mail_triage").submit(f"mail_triage:{len(msgs)}", _score_live,
                                               [m for m in msgs if isinstance(m, dict)], session_id))
    except Exception as exc:  # noqa: BLE001
        logger.warning("[mail_triage] observe failed: %r", exc)
        return False
