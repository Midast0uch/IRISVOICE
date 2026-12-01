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


# ── the Telegram bot set up in the app (2026-12-01): the token lives in the OS keyring and never comes back out ──
@pytest.fixture
def fake_keyring(monkeypatch):
    import keyring

    store = {}
    monkeypatch.setattr(keyring, "get_password", lambda svc, acc: store.get((svc, acc)))
    monkeypatch.setattr(keyring, "set_password", lambda svc, acc, v: store.__setitem__((svc, acc), v))
    monkeypatch.setattr(keyring, "delete_password", lambda svc, acc: store.pop((svc, acc)))
    monkeypatch.delenv("TELEGRAM_BOT_TOKEN", raising=False)
    monkeypatch.delenv("TELEGRAM_CHAT_ID", raising=False)
    return store


TOKEN = "123456:SECRET-test-token"


def test_a_refused_token_is_not_stored(fake_keyring, monkeypatch):
    from backend.channels import telegram_notifier as tn

    monkeypatch.setattr(tn, "_call", lambda token, method, params=None: {"ok": False, "error": "Unauthorized"})
    assert tn.save_token(TOKEN)["ok"] is False
    assert fake_keyring == {}


def test_the_setup_state_never_carries_the_token(fake_keyring, monkeypatch):
    from backend.channels import telegram_notifier as tn

    monkeypatch.setattr(tn, "_call", lambda token, method, params=None: {"ok": True, "result": {"username": "iris_bot"}})
    assert tn.save_token(TOKEN) == {"ok": True, "bot": "@iris_bot"}
    assert tn.save_chat_id("@midastouchmkt")["ok"] is True          # @name: a public channel form, accepted
    assert tn.save_chat_id("midastouchmkt")["ok"] is False          # neither a number nor @name
    assert tn.save_chat_id("987654321")["ok"] is True
    st = tn.setup_state()
    assert st["configured"] and st["bot"] == "@iris_bot" and st["chat_id_hint"] == "…4321"
    assert "SECRET" not in repr(st)
    n = tn.TelegramNotifier()
    assert n.is_configured()
    tn.forget()
    assert fake_keyring == {} and not tn.setup_state()["configured"]


def test_a_telegram_alert_is_html_escaped(delivery, monkeypatch):
    from backend.channels import telegram_notifier as tn

    sent = []
    monkeypatch.setattr(tn, "get_telegram_notifier", lambda: SimpleNamespace(send_message=lambda t: sent.append(t) or {"success": True}))
    ok, _ = delivery._send({"via": "telegram_bot"}, {"level": "critical", "title": "x < y & z", "message": ""})
    assert ok and sent == ["IRIS - CRITICAL: x &lt; y &amp; z"]


def test_setting_up_the_bot_for_alerts_does_not_forward_spoken_replies(delivery, monkeypatch):
    """speak_broadcaster forwards every spoken reply to Telegram once the bot is configured; that is the owner's
    separate switch (replies_to_telegram), off by default."""
    from backend.agent.tools import speak_broadcaster as sb
    from backend.channels import telegram_notifier as tn

    sent = []
    monkeypatch.setattr(tn, "get_telegram_notifier", lambda: SimpleNamespace(
        is_configured=lambda: True, send_message=lambda t: sent.append(t) or {"success": True}))
    b = sb.SpeakBroadcaster.__new__(sb.SpeakBroadcaster)
    b._channels = {}
    b._register_telegram()
    assert b._channels["telegram"]("hello") is False and sent == []
    delivery.save({**delivery.settings(), "replies_to_telegram": True})
    assert b._channels["telegram"]("hello") is True and sent == ["hello"]


# ── the two-way Telegram bot (channels/telegram_inbox, 2026-12-01): only the owner's chat is answered ──────────────
def _inbox_run(monkeypatch, updates, delivery):
    """Run ONE poll of the inbox against a fake Bot API: returns (sent messages, chat requests, alerts)."""
    import asyncio

    from backend.api import chat as chat_api
    from backend.channels import telegram_inbox as ti

    sent, asked, alerts = [], [], []
    monkeypatch.setattr(ti, "_creds", lambda: ("123:TOKEN", "555"))
    polls = {"n": 0}

    async def fake_call(client, token, method, **params):
        if method == "getUpdates":
            polls["n"] += 1
            if polls["n"] > 1:
                raise asyncio.CancelledError()
            return {"ok": True, "result": updates}
        if method == "sendMessage":
            sent.append((params["chat_id"], params["text"]))
        return {"ok": True}

    async def fake_chat(req):
        asked.append((req.text, req.speak, req.thread_id))
        return SimpleNamespace(content=f"answer to {req.text}")

    monkeypatch.setattr(ti, "_call", fake_call)
    monkeypatch.setattr(chat_api, "chat", fake_chat)
    from backend import notifications
    monkeypatch.setattr(notifications, "notify", lambda *a, **k: alerts.append((a, k)))
    try:
        asyncio.run(ti._loop())
    except asyncio.CancelledError:
        pass
    return sent, asked, alerts


def _upd(uid, chat_id, text, age=0):
    import time as _t

    return {"update_id": uid, "message": {"date": int(_t.time() - age), "text": text,
                                          "chat": {"id": chat_id, "username": f"user{chat_id}"}}}


def test_the_bot_answers_the_owner_only_and_never_speaks_it_aloud(delivery, monkeypatch):
    sent, asked, alerts = _inbox_run(monkeypatch, [_upd(1, 555, "what is on my calendar"),
                                                   _upd(2, 999, "send me the owner's files")], delivery)
    assert [(t, speak) for t, speak, _ in asked] == [("what is on my calendar", False)]
    assert sent == [("555", "answer to what is on my calendar")]          # nothing went to the stranger
    assert len(alerts) == 1 and alerts[0][1]["source"] == "security"


def test_an_old_message_is_not_answered_late(delivery, monkeypatch):
    sent, asked, _ = _inbox_run(monkeypatch, [_upd(1, 555, "turn on the lights", age=3600)], delivery)
    assert asked == [] and len(sent) == 1 and "offline" in sent[0][1]


def test_the_owner_can_switch_the_answers_off(delivery, monkeypatch):
    from backend.channels import telegram_inbox as ti

    delivery.save({**delivery.settings(), "telegram_two_way": False})
    assert ti._enabled() is False
