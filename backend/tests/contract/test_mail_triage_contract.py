"""Contract: the Oracle's mail_triage job (2026-12-02) - shadow only, no label leak, never on the answer path.

  * the line the Oracle reads never carries an OUTCOME label (UNREAD / STARRED / IMPORTANT / SENT): those labels are
    the outside label's source (what the owner did), so in the input they would let the model read the answer;
  * the consumer is declared on the triage job with option lines inside the 120-char option cap;
  * it has NO decision site (shadow until the bar): the module never calls oracle_acts;
  * a Gmail answer is only QUEUED on the mail_triage lane (the model call runs there), other servers are ignored.
"""
from __future__ import annotations

import inspect

from backend.agent import decision_engine as de
from backend.agent import mail_triage as mt


def test_the_oracle_never_reads_the_outcome():
    labels = ["UNREAD", "STARRED", "IMPORTANT", "SENT", "CATEGORY_PERSONAL", "INBOX"]
    line = mt.statement("Ann <ann@x.org>", "Lunch on Friday?", "Can you confirm by noon", labels)
    for outcome in mt.OUTCOME_LABELS:
        assert outcome.lower() not in line.lower(), f"outcome label {outcome} leaked into the Oracle's input"
    assert "category: personal" in line and "Lunch on Friday?" in line


def test_the_outside_label_comes_from_the_owners_action():
    assert mt.outcome_level(["INBOX"], replied=True) == "critical"
    assert mt.outcome_level(["STARRED"], replied=False) == "critical"
    assert mt.outcome_level(["INBOX"], replied=False) == "important"      # opened, no reply
    assert mt.outcome_level(["UNREAD", "INBOX"], replied=False) == "info"
    assert mt.rule_level(["CATEGORY_PROMOTIONS"]) == "info" and mt.rule_level(["INBOX"]) == "important"


def test_declared_on_the_triage_job_within_the_option_cap():
    assert "mail_triage" in de.CONSUMERS
    assert de.CONSUMER_JOBS["mail_triage"] == "triage"
    decl = de._declaration("mail_triage")
    assert decl is not None and set(decl.criteria) == set(mt.LABELS)
    assert all(len(text) <= 120 for text in decl.criteria.values())
    assert de.CONSUMER_WORDS.get("mail_triage") and de.CONSUMER_ABOUT.get("mail_triage")


def test_shadow_only_no_decision_site():
    assert "oracle_acts" not in inspect.getsource(mt)


def test_a_gmail_answer_is_only_queued_off_the_answer_path(monkeypatch):
    queued = []

    class _Lane:
        def submit(self, label, fn, *args, **kwargs):
            queued.append((label, fn, args))
            return True

    import backend.utils.durability_queue as dq

    monkeypatch.setattr(dq, "lane", lambda name: _Lane() if name == "mail_triage" else None)
    called = []
    monkeypatch.setattr(mt, "score", lambda *a, **k: called.append(a))   # a model call here would be on the path
    data = {"messages": [{"id": "1", "from": "a@b.c", "subject": "s", "snippet": "x", "labels": ["UNREAD"]}]}
    assert mt.observe("gmail", "gmail_search", data) is True
    assert queued and queued[0][1] is mt._score_live and not called
    assert mt.observe("discord", "discord_read_messages", data) is False
    assert mt.observe("gmail", "gmail_send", data) is False
    assert len(queued) == 1
