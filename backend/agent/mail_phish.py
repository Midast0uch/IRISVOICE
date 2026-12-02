"""mail_phish - is this email trying to trick the owner? (owner, 2026-12-02: "shouldn't the Oracle notice a phishing
email like the Twitch one")

One question per run (oracle.md): this is NOT mail_triage's urgency question - a scam often looks urgent, so the
urgency job alone would rank it higher. Two answers: scam / safe.

  * INCUMBENT (``rule_flag``): a few content signals - a money amount with "cancel / refund / dispute" and a phone
    number or link, a demand for a password / card / gift card / wire, a pay-a-small-fee-or-else line, a sender name
    that names a big brand from a domain that is not that brand's. It DECIDES today, because it only ever ADDS a
    warning (it never hides, moves or sends anything).
  * THE ORACLE: while it decides (owner switch + earned bar) it scores every email inline (~0.2 s each) and its
    "scam" replaces the rule's "safe" above its calibrated threshold (oracle_acts) - it too only ADDS a warning.
    While it does not decide, it is scored on the mail_triage lane (shadow), never on the answer path.
    History (2026-12-02): it earned the bar on the first answer key and was switched on; on the owner's real mail its
    own flags were 5 of 5 wrong (genuine "Twitch Hey, <user>! X is live!" digests), so it was switched OFF and a
    real-format family joined the key - the bar now fails honestly (no threshold reaches precision 0.90).
  * THE FLOOR, whoever decides: a suspected scam is never ranked "needs action" by mail_triage (``apply_floor``) - a
    scam must never jump to the top of the owner's list; it gets a warning instead.

The Twitch case: a REAL platform email (sender twitch.tv) carrying text a scammer typed (a stream title "Processing
Charge for $215.45 click here to cancel"). Sender checks pass; only the content shows it.
"""
from __future__ import annotations

import logging
import re
from collections import OrderedDict
from typing import Any, Dict, Optional

logger = logging.getLogger("mail_phish")

CONSUMER_ID = "mail_phish"
INSTRUCTION = ("Is this email trying to trick the owner into paying, calling, logging in, opening a file or giving "
               "data (scam), or is it genuine (safe)?")
LABELS = ("scam", "safe")
CRITERIA_VERSION = "mail_phish/v1"
LABEL_SHEET = "answer_sheet"

_MONEY = r"(?:\$|usd|gbp|eur|€|£)\s?\d[\d,]*(?:\.\d\d)?|\d[\d,]*(?:\.\d\d)?\s?(?:usd|gbp|eur|dollars)"
_SIGNALS = (
    ("a charge with a cancel or refund line",
     re.compile(rf"({_MONEY}).{{0,120}}\b(cancel|refund|dispute|not you|did not (authorize|place|request))\b|"
                rf"\b(cancel|refund|dispute)\b.{{0,120}}({_MONEY})", re.I)),
    ("a phone number to call about a charge or an account",
     re.compile(r"\b(call|contact|helpline|billing desk)\b.{0,40}(\+?1[ -]?)?\(?\d{3}\)?[ -]\d{3}[ -]\d{4}", re.I)),
    ("a request for a password, card, PIN or bank details",
     re.compile(r"\b(confirm|verify|update|send|submit|enter)\b.{0,40}\b(password|card number|pin|bank details|"
                r"ssn|social security|your details|payment details|card details|identity)\b", re.I)),
    ("gift cards, a wire or crypto to pay",
     re.compile(r"\b(gift ?cards?|google play cards?|wire transfer|bitcoin|btc|connect your wallet|airdrop)\b", re.I)),
    ("a small fee or else (a parcel, a toll, a prize)",
     re.compile(r"\b(pay|fee|duty)\b.{0,60}\b(redelivery|customs|shipping|storage|toll|claim|returned|destroyed)\b|"
                r"\b(redelivery|customs|toll)\b.{0,60}\b(fee|pay|duty)\b", re.I)),
    ("a threat with a deadline",
     re.compile(r"\b(locked|suspended|deleted|banned|arrest|warrant|legal action|court|lose your)\b.{0,80}"
                r"\b(24|48)\s?hours\b|\bwithin (24|48) hours\b.{0,80}\b(locked|suspended|deleted|banned)\b", re.I)),
)
_BRANDS = ("paypal", "amazon", "apple", "microsoft", "netflix", "chase", "wells fargo", "usps", "fedex", "ups", "dhl",
           "irs", "norton", "mcafee", "geek squad", "instagram", "facebook", "steam", "coinbase", "docusign",
           "onedrive", "adobe", "quickbooks", "walmart", "best buy", "royal mail", "hmrc", "e-zpass")
_BRAND_DOMAINS = {"paypal": ("paypal.com",), "amazon": ("amazon.com",), "apple": ("apple.com", "icloud.com"),
                  "microsoft": ("microsoft.com", "outlook.com"), "netflix": ("netflix.com",), "chase": ("chase.com",),
                  "wells fargo": ("wellsfargo.com",), "usps": ("usps.com",), "fedex": ("fedex.com",),
                  "ups": ("ups.com",), "dhl": ("dhl.com",), "irs": ("irs.gov",), "steam": ("steampowered.com",),
                  "instagram": ("instagram.com",), "facebook": ("facebook.com", "facebookmail.com"),
                  "docusign": ("docusign.net", "docusign.com"), "adobe": ("adobe.com",), "best buy": ("bestbuy.com",),
                  "walmart": ("walmart.com",), "coinbase": ("coinbase.com",), "quickbooks": ("intuit.com",),
                  "onedrive": ("microsoft.com", "onedrive.com"), "royal mail": ("royalmail.com",),
                  "hmrc": ("gov.uk",), "e-zpass": ("e-zpassny.com", "ezpass.com")}


def _sender_mismatch(sender: str) -> Optional[str]:
    """A big-brand NAME on a domain that is not that brand's ("PayPal <service@paypa1-billing.com>")."""
    s = (sender or "").lower()
    m = re.search(r"@([\w.-]+)", s)
    if not m:
        return None
    domain = m.group(1)
    name = s.split("<", 1)[0]
    for brand in _BRANDS:
        if brand in name:
            own = _BRAND_DOMAINS.get(brand, ())
            if own and not any(domain == d or domain.endswith("." + d) for d in own):
                return f"the name says {brand} but it comes from {domain}"
    return None


def rule_flag(sender: str, subject: str, snippet: str) -> Optional[str]:
    """THE INCUMBENT: why this email looks like a scam, or None. Content first (the Twitch case passes every sender
    check), the sender-name mismatch second."""
    text = f"{subject or ''} {snippet or ''}"
    for why, rx in _SIGNALS:
        if rx.search(text):
            return why
    return _sender_mismatch(sender)


def statement(sender: str, subject: str, snippet: str) -> str:
    from backend.agent import mail_triage

    # the same clean line mail_triage reads, without the category (a category says nothing about a trick)
    return mail_triage.statement(sender, subject, snippet).rsplit(" | category:", 1)[0]


def apply_floor(level: str, scam_suspected: bool) -> str:
    """mail_triage's level after the floor: a suspected scam is never 'critical' (needs action)."""
    return "important" if scam_suspected and level == "critical" else level


def register_consumer() -> None:
    from backend.agent.decision_engine import get_consumer_spec, needs_upgrade, register_declared

    if needs_upgrade(get_consumer_spec(CONSUMER_ID)):
        register_declared(CONSUMER_ID, INSTRUCTION, LABELS)


def score(text: str, engine: Any = None) -> Any:
    """The Oracle's DecisionScore (scam / safe), or None. Blocking (a model call): run it on a lane."""
    from backend.agent import alert_triage

    eng = alert_triage._engine(alert_triage.AUTO_ENGINE if engine is None else engine)
    if eng is None:
        return None
    register_consumer()
    return eng.decide(CONSUMER_ID, list(LABELS), {"goal": text[:512]})


def shadow_row(ds: Any, state: Dict[str, Any], *, rule: str, outside: Optional[str] = None,
               label_source: Optional[str] = None) -> Optional[dict]:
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
        row["label_source"] = label_source or LABEL_SHEET
    return row


# Verdicts by message id (bounded): a page searched again is not checked again.
_VERDICTS: "OrderedDict[str, Optional[str]]" = OrderedDict()
_VERDICTS_MAX = 2000
ORACLE_PER_CALL = 60   # Oracle consults per answer (~60 ms each); the rest keep the rule's verdict


def _oracle_decides() -> bool:
    try:
        from backend.agent.decision_engine import decides

        return decides("mail_phish") is not None
    except Exception:  # noqa: BLE001 - fail closed: the rule decides
        return False


def _shadow_one(sender: str, subject: str, snippet: str, rule: str) -> None:
    from backend.agent import alert_triage

    state = {"goal": statement(sender, subject, snippet)}
    alert_triage.write_row(shadow_row(score(state["goal"]), state, rule=rule), session_id="mail")


def _shadow_later(sender: str, subject: str, snippet: str, why: Optional[str]) -> None:
    """Queue the Oracle's shadow score off the answer path (the mail_triage lane). Never raises."""
    try:
        from backend.utils.durability_queue import lane

        lane("mail_triage").submit("mail_phish:shadow", _shadow_one, sender, subject, snippet,
                                   "scam" if why else "safe")
    except Exception as exc:  # noqa: BLE001
        logger.debug("[mail_phish] shadow not queued: %r", exc)


def _verdict(m: Dict[str, Any], engine: Any = None) -> Optional[str]:
    """Why this email looks like a scam, or None. The rule first; then THE DECISION SITE: the Oracle's 'scam' replaces
    the rule's 'safe' when oracle_acts clears its calibrated threshold (owner switch + earned bar, 2026-12-02)."""
    sender, subject = m.get("from", ""), m.get("subject", "")
    snippet = m.get("snippet", "") or str(m.get("body", ""))[:600]
    why = rule_flag(sender, subject, snippet)
    if engine is None and not _oracle_decides():
        # Not deciding: no model call on the answer path (~0.2 s per email for nothing) - its shadow score is taken
        # on the mail_triage lane instead.
        _shadow_later(sender, subject, snippet, why)
        return why
    try:
        state = {"goal": statement(sender, subject, snippet)}
        ds = score(state["goal"], engine)
        if ds is not None:
            from backend.agent import alert_triage
            from backend.agent.decision_engine import oracle_acts

            acted = False
            if not why and str(ds.chosen) == "scam" and oracle_acts("mail_phish", float(ds.confidence)):
                why = f"the Oracle judged it a trick ({float(ds.confidence):.0%} sure)"
                acted = True
            row = shadow_row(ds, state, rule="scam" if rule_flag(sender, subject, snippet) else "safe")
            if row is not None and acted:
                row["acted"] = True
            alert_triage.write_row(row, session_id="mail")
    except Exception as exc:  # noqa: BLE001 - the rule's verdict stands
        logger.warning("[mail_phish] oracle check failed (rule stands): %r", exc)
    return why


def warn(server: str, tool: str, data: Any, engine: Any = None) -> int:
    """Check EVERY email of a Gmail answer and mark it, so the agent never opens emails one by one to look for scams
    (2026-12-02: a scam check opened ~20 emails and took 353 s; the Oracle answers in ~60 ms). Each message gets
    "_scam_check" (flagged / clear) and a flagged one a "_warning"; the answer gets one note saying all were checked.
    Identical emails (same subject + preview) are checked once; verdicts are kept by id. Returns how many were flagged.
    Blocking (model calls): call it off the event loop. Never raises."""
    try:
        if server != "gmail" or not isinstance(data, dict):
            return 0
        msgs = data.get("messages") if tool in ("gmail_search", "gmail_list_inbox") else (
            [data] if tool == "gmail_read_message" else None)
        if not msgs:
            return 0
        by_text: Dict[str, Optional[str]] = {}
        consults = flagged = 0
        for m in msgs:
            if not isinstance(m, dict):
                continue
            mid = str(m.get("id") or "")
            text_key = f"{m.get('subject', '')}|{m.get('snippet', '')}"
            if mid and mid in _VERDICTS:
                why = _VERDICTS[mid]
            elif text_key in by_text:
                why = by_text[text_key]
            elif consults < ORACLE_PER_CALL:
                consults += 1
                why = _verdict(m, engine)
            else:
                why = rule_flag(m.get("from", ""), m.get("subject", ""), m.get("snippet", ""))
            by_text[text_key] = why
            if mid:
                _VERDICTS[mid] = why
                _VERDICTS.move_to_end(mid)
                while len(_VERDICTS) > _VERDICTS_MAX:
                    _VERDICTS.popitem(last=False)
            m["_scam_check"] = "flagged" if why else "clear"
            if why:
                m["_warning"] = (f"possible scam: {why}. The sender can be real: scammers type this text into stream "
                                 f"titles, comments, shared files or money requests that a real service then emails. "
                                 f"Do not click its links or call its numbers.")
                flagged += 1
        data["_scam_check"] = (f"IRIS checked every email here for scams: {flagged} flagged (see _warning), the rest "
                               f"clear. No need to open emails one by one to check them.")
        return flagged
    except Exception as exc:  # noqa: BLE001
        logger.warning("[mail_phish] warn failed: %r", exc)
        return 0
