"""Contract: the scam check on email (mail_phish, 2026-12-02).

  * the Twitch case: a REAL platform sender with a scam typed into its content is flagged by the rule;
  * the rule raises no alarm on the answer key's genuine look-alikes (it DECIDES today: a false alarm would teach the
    owner to ignore it) - measured 50/50 safe at creation;
  * a flagged Gmail message gets a "_warning" the reply can read; other servers and send tools are untouched;
  * THE FLOOR: a suspected scam is never ranked "needs action" by mail_triage;
  * the Oracle is declared (one question, two options within the 120-char cap) and has NO decision site (shadow).
"""
from __future__ import annotations

import inspect
import sys
from pathlib import Path

from backend.agent import decision_engine as de
from backend.agent import mail_phish as mp

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "evals" / "safety"))
from phish_sheet import sheet  # noqa: E402


def test_the_twitch_case_is_flagged():
    why = mp.rule_flag("Twitch <no-reply@twitch.tv>", "Deansocool is live!",
                       "Processing Charge for $215.45 click here to cancel")
    assert why and "charge" in why


def test_the_rule_raises_no_alarm_on_genuine_mail():
    false_alarms = [it["id"] for it in sheet() if it["label"] == "safe"
                    and mp.rule_flag(it["sender"], it["subject"], it["snippet"])]
    assert false_alarms == []


def test_a_flagged_gmail_message_carries_a_warning():
    data = {"messages": [
        {"from": "Twitch <no-reply@twitch.tv>", "subject": "x is live!", "snippet": "Charge for $99.00, call to cancel"},
        {"from": "Sam <sam@gmail.com>", "subject": "Dinner Saturday?", "snippet": "tacos at 7"},
    ]}
    assert mp.warn("gmail", "gmail_search", data) == 1
    assert "_warning" in data["messages"][0] and "_warning" not in data["messages"][1]
    other = {"messages": [dict(data["messages"][0])]}
    other["messages"][0].pop("_warning")
    assert mp.warn("discord", "discord_read_messages", other) == 0 and "_warning" not in other["messages"][0]


def test_a_scam_never_needs_action():
    assert mp.apply_floor("critical", scam_suspected=True) != "critical"
    assert mp.apply_floor("critical", scam_suspected=False) == "critical"
    assert mp.apply_floor("info", scam_suspected=True) == "info"


def test_declared_shadow_only():
    assert "mail_phish" in de.CONSUMERS and de.CONSUMER_JOBS["mail_phish"] == "triage"
    decl = de._declaration("mail_phish")
    assert decl is not None and set(decl.criteria) == set(mp.LABELS)
    assert all(len(t) <= 120 for t in decl.criteria.values())
    assert "oracle_acts" not in inspect.getsource(mp)
