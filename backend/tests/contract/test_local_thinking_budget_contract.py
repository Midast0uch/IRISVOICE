"""Live iris-466/468 (2026-12-14): a node call that asked for no hidden reasoning (thinking=False)
kept reopening its reasoning on Inkling until the 8,192-token cap (290 s). A/B on the same cases:
DRY on local no-thinking calls -> 0 loops in 2 looping-prone runs, all repair cases ok; the
per-request thinking budget did not stop the loop, so it is off by default (opt-in env).
Pin the request shape: DRY on local no-thinking calls only; max_tokens untouched."""
import pytest

from backend.agent.inference import transport as tr


def _body(endpoint, monkeypatch, **kw):
    seen = {}
    t = tr.OpenAICompatTransport(endpoint)

    def fake(url, url_v1, body, timeout_s=None, budget_check=None):
        seen.update(body)
        return "ok", "", []

    monkeypatch.setattr(t, "_nonstream", fake)
    t.generate("m", [{"role": "user", "content": "hi"}], max_tokens=8192, temperature=0.2, **kw)
    return seen


def test_a_local_no_thinking_call_carries_repetition_control(monkeypatch):
    monkeypatch.delenv("IRIS_LOCAL_THINKING_BUDGET", raising=False)
    monkeypatch.delenv("IRIS_LOCAL_DRY", raising=False)
    body = _body("http://127.0.0.1:8082", monkeypatch, thinking=False)
    assert "thinking_budget_tokens" not in body, "the budget is opt-in"
    assert body["max_tokens"] == 8192, "answers and tool bodies keep their room"
    # iris-468: the model reopened its reasoning once a second, resetting the budget.
    assert body["dry_multiplier"] == tr.LOCAL_DRY_MULTIPLIER and body["dry_penalty_last_n"] == 64


@pytest.mark.parametrize("endpoint, kw", [
    ("http://127.0.0.1:8082", {"thinking": True}),
    ("http://127.0.0.1:8082", {}),
    ("https://api.example.com/v1", {"thinking": False}),
])
def test_no_budget_where_reasoning_was_asked_for_or_the_server_is_remote(monkeypatch, endpoint, kw):
    body = _body(endpoint, monkeypatch, **kw)
    assert "thinking_budget_tokens" not in body and "dry_multiplier" not in body


def test_the_owner_can_switch_the_budget_off(monkeypatch):
    monkeypatch.setenv("IRIS_LOCAL_THINKING_BUDGET", "0")
    monkeypatch.setenv("IRIS_LOCAL_DRY", "0")
    body = _body("http://localhost:8082", monkeypatch, thinking=False)
    assert "thinking_budget_tokens" not in body and "dry_multiplier" not in body


def test_the_budget_is_available_on_request(monkeypatch):
    monkeypatch.setenv("IRIS_LOCAL_THINKING_BUDGET", "1536")
    assert _body("http://127.0.0.1:8082", monkeypatch, thinking=False)["thinking_budget_tokens"] == 1536
