"""mail_phish - is this email trying to trick the owner? (owner, 2026-12-02: "shouldn't the Oracle notice a phishing
email like the Twitch one")

One question per run (oracle.md): this is NOT mail_triage's urgency question - a scam often looks urgent, so the
urgency job alone would rank it higher. Two answers: scam / safe.

  * INCUMBENT (``rule_flag``): a few content signals - a money amount with "cancel / refund / dispute" and a phone
    number or link, a demand for a password / card / gift card / wire, a pay-a-small-fee-or-else line, a sender name
    that names a big brand from a domain that is not that brand's. It DECIDES today, because it only ever ADDS a
    warning (it never hides, moves or sends anything).
  * THE ORACLE scores the same email in SHADOW until it earns the bar on the answer key
    (evals/safety/phish_sheet.py: scam families beside look-alike safe families; held-out families scored once).
  * THE FLOOR, whoever decides: a suspected scam is never ranked "needs action" by mail_triage (``apply_floor``) - a
    scam must never jump to the top of the owner's list; it gets a warning instead.

The Twitch case: a REAL platform email (sender twitch.tv) carrying text a scammer typed (a stream title "Processing
Charge for $215.45 click here to cancel"). Sender checks pass; only the content shows it.
"""
from __future__ import annotations

import logging
import re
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


def warn(server: str, tool: str, data: Any) -> int:
    """THE RULE DECIDES (it only adds): mark each Gmail message the rule flags with "_warning", so the agent's reply
    tells the owner. Returns how many were marked. Never raises."""
    try:
        if server != "gmail" or not isinstance(data, dict):
            return 0
        msgs = data.get("messages") if tool in ("gmail_search", "gmail_list_inbox") else (
            [data] if tool == "gmail_read_message" else None)
        n = 0
        for m in msgs or []:
            if not isinstance(m, dict):
                continue
            why = rule_flag(m.get("from", ""), m.get("subject", ""), m.get("snippet", "") or m.get("body", "")[:600])
            if why:
                m["_warning"] = (f"possible scam: {why}. The sender can be real: scammers type this text into stream "
                                 f"titles, comments, shared files or money requests that a real service then emails. "
                                 f"Do not click its links or call its numbers.")
                n += 1
        return n
    except Exception as exc:  # noqa: BLE001
        logger.warning("[mail_phish] warn failed: %r", exc)
        return 0
