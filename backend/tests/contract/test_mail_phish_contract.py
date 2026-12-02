"""Contract: the scam check on email (mail_phish, 2026-12-02).

  * the Twitch case: a REAL platform sender with a scam typed into its content is flagged by the rule;
  * the rule raises no alarm on the answer key's genuine look-alikes (it DECIDES today: a false alarm would teach the
    owner to ignore it) - measured 50/50 safe at creation;
  * a flagged Gmail message gets a "_warning" the reply can read; other servers and send tools are untouched;
  * THE FLOOR: a suspected scam is never ranked "needs action" by mail_triage;
  * the Oracle is declared (one question, two options within the 120-char cap) and has exactly ONE decision site,
    which can only ADD a warning (owner switched it on 2026-12-02 after it earned the bar; it was shadow-only before);
  * every email of a Gmail answer is checked and marked, so the agent never opens emails one by one to look.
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


def test_declared_with_one_site_that_only_adds_a_warning():
    assert "mail_phish" in de.CONSUMERS and de.CONSUMER_JOBS["mail_phish"] == "triage"
    decl = de._declaration("mail_phish")
    assert decl is not None and set(decl.criteria) == set(mp.LABELS)
    assert all(len(t) <= 120 for t in decl.criteria.values())
    src = inspect.getsource(mp)
    assert src.count('oracle_acts("mail_phish"') == 1
    assert "mail_phish" not in de.NO_DECISION_SITE


def test_every_email_is_checked_and_the_oracle_can_only_add(monkeypatch):
    from types import SimpleNamespace

    import backend.agent.decision_engine as dmod

    class Eng:
        calls = 0

        def decide(self, cid, labels, state):
            Eng.calls += 1
            return SimpleNamespace(chosen="scam", confidence=0.97, distribution=())

    monkeypatch.setattr(dmod, "oracle_acts", lambda c, conf: c == "mail_phish" and conf >= 0.78)
    monkeypatch.setattr(mp, "register_consumer", lambda: None)
    import backend.agent.alert_triage as at

    monkeypatch.setattr(at, "write_row", lambda *a, **k: None)
    mp._VERDICTS.clear()
    data = {"messages": [{"id": f"m{i}", "from": "Sam <sam@gmail.com>", "subject": "Hi", "snippet": "same text"}
                         for i in range(5)]}
    n = mp.warn("gmail", "gmail_search", data, engine=Eng())
    assert n == 5 and all(m["_scam_check"] == "flagged" for m in data["messages"])
    assert Eng.calls == 1, "identical emails must be checked once"
    assert "checked every email" in data["_scam_check"]
    again = {"messages": [dict(data["messages"][0], _scam_check=None)]}
    mp.warn("gmail", "gmail_search", again, engine=Eng())
    assert Eng.calls == 1, "a known message id is not checked again"
