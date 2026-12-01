"""alert_triage + alert delivery boundaries (owner, 2026-12-01; oracle.md 6.7).

Each test pins a decision the owner made, and fails on the state it guards against:
  * the FLOOR: a crash or security alert never drops below "important", even when the Oracle decides "info";
  * a LIVE row is never scored against the rule (rule_choice only, no outside_label / brain_choice): the rule is
    not the truth, and a parity label would cap the job at a free rule (oracle.md 7.6);
  * the option lines fit the d1 option cap (v1's critical line was cut at 120 chars and lost its examples);
  * an outside sender is REFUSED until the owner switches it on, and is listed so it can be;
  * alerts switched off make no row.
"""
from __future__ import annotations

from types import SimpleNamespace

import pytest

from backend.agent import alert_triage as at
from backend.agent import decision_engine as de


class _Engine:
    model_id = "fake"

    def __init__(self, chosen: str, conf: float = 0.99):
        self.chosen, self.conf = chosen, conf

    def decide(self, consumer_id, options, frame, instruction=None):
        assert consumer_id == at.CONSUMER_ID and list(options) == list(at.LABELS)
        return SimpleNamespace(chosen=self.chosen, confidence=self.conf, engine_latency_ms=1,
                               distribution=[SimpleNamespace(name=self.chosen, prob=self.conf)])


@pytest.fixture(autouse=True)
def _no_registry_writes(monkeypatch):
    monkeypatch.setattr(at, "register_consumer", lambda: None)
    monkeypatch.setattr(at, "ENGINE", None)   # never the real model, never a row in the app store


@pytest.mark.parametrize("source", ["crash", "security"])
def test_the_oracle_never_buries_a_crash_or_security_alert(monkeypatch, source):
    monkeypatch.setattr(de, "oracle_acts", lambda cid, conf: True)
    res = at.decide_level("alert", source, "x", "y", engine=_Engine("info"))
    assert res["by"] == "oracle" and res["oracle"] == "info"
    assert res["level"] == "important", "the floor must hold whoever decides"


def test_the_oracle_decides_above_its_threshold_elsewhere(monkeypatch):
    monkeypatch.setattr(de, "oracle_acts", lambda cid, conf: True)
    res = at.decide_level("error", "turn", "A request failed", "API key rejected", engine=_Engine("critical"))
    assert (res["level"], res["by"], res["rule"]) == ("critical", "oracle", "important")


def test_in_shadow_the_rule_stands_and_the_live_row_is_not_scored(monkeypatch):
    monkeypatch.setattr(de, "oracle_acts", lambda cid, conf: False)
    res = at.decide_level("completion", "turn", "Done after 3 min", "summarize the contract", engine=_Engine("important"))
    assert (res["level"], res["by"]) == ("info", "rule")
    row = res["row"]
    assert row["rule_choice"] == "info" and row["chosen"] == "important"
    assert "outside_label" not in row and "brain_choice" not in row and "brain_bool" not in row
    assert row["criteria_version"] == at.CRITERIA_VERSION and row["state"]["goal"]


def test_no_engine_means_the_rule_and_no_row():
    res = at.decide_level("error", "crash", "IRIS stopped", "", engine=None)
    assert (res["level"], res["by"], res["row"]) == ("critical", "rule", None)


def test_option_lines_fit_the_d1_option_cap():
    from backend.agent.decision_backend_d1 import _OPTION_TEXT_CAP

    crit = de.CONSUMER_DECLARATIONS[at.CONSUMER_ID].criteria
    assert set(crit) == set(at.LABELS)
    for name, text in crit.items():
        assert len(text) <= _OPTION_TEXT_CAP, f"{name}: {len(text)} chars - the backend cuts the rest"


@pytest.fixture
def delivery(tmp_path, monkeypatch):
    from backend import notification_delivery as nd

    monkeypatch.setattr(nd, "PATH", tmp_path / "notification_settings.json")
    monkeypatch.setattr(nd, "_cache", None)
    monkeypatch.setattr(nd, "_asked", {})
    return nd


def test_an_outside_sender_is_refused_until_switched_on(delivery):
    assert delivery.incoming_allowed("stranger") is False
    assert "stranger" in delivery.asked_sources()
    delivery.save({**delivery.settings(), "incoming": {"stranger": True}})
    assert delivery.incoming_allowed("stranger") is True


def test_alerts_switched_off_make_no_row(delivery, monkeypatch):
    from backend import notifications as n

    delivery.save({**delivery.settings(), "enabled": False})
    monkeypatch.setattr(n, "_rows", [])
    assert n.notify("error", "IRIS stopped unexpectedly", source="crash") is None
    assert n._rows == []


def test_a_level_below_a_destination_minimum_is_not_sent(delivery, monkeypatch):
    sent = []
    monkeypatch.setattr(delivery, "_send", lambda d, row: sent.append((d["id"], row["level"])) or (True, ""))
    delivery.save({**delivery.settings(), "destinations": [
        {"id": "tg", "via": "telegram_bot", "min_level": "critical", "on": True}]})
    delivery.deliver_now({"id": "a", "level": "important", "title": "t"})
    delivery.deliver_now({"id": "b", "level": "critical", "title": "t"})
    assert sent == [("tg", "critical")]
