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


INKLING = ('{%- set effort_map = {"none": 0.0, "minimal": 0.1, "low": 0.2, "medium": 0.7, "high": 0.9, '
           '"xhigh": 0.99, "max": 0.99} -%}{%- set eff = reasoning_effort -%}')


@pytest.mark.parametrize("template, off, low", [
    (INKLING, {"reasoning_effort": "none"}, {"reasoning_effort": "low"}),
    ('{% if reasoning_effort == "low" %}{% elif "medium" %}{% elif "high" %}', {"reasoning_effort": "low"},
     {"reasoning_effort": "low"}),
    ("{% if enable_thinking is false %}", {"enable_thinking": False}, {"enable_thinking": True}),
    ("plain", {}, {}),
])
def test_reasoning_intent_maps_to_each_templates_own_words(template, off, low):
    """Owner 2026-12-14: reasoning efforts were not standardized; the app sent "low" for
    "no thinking" to every template, while Inkling's own word for none is "none"."""
    controls = tr.template_controls(template)
    assert tr.map_intent("off", controls) == off and tr.map_intent("low", controls) == low


def test_a_local_call_reads_the_template_once_and_uses_its_words(monkeypatch):
    import httpx

    calls = []

    class R:
        status_code = 200

        @staticmethod
        def json():
            return {"chat_template": INKLING}

    monkeypatch.setattr(httpx, "get", lambda url, timeout=None: calls.append(url) or R())
    tr._TEMPLATE_CONTROLS.clear()
    body = _body("http://127.0.0.1:8082", monkeypatch, thinking=False)
    # Measured policy: an effort scale's low end for no-thinking node calls ("none" cost
    # more tokens in 6 of 7 A/B cases); an explicit "none" is honoured in the template's word.
    assert body["chat_template_kwargs"] == {"reasoning_effort": "low"}
    assert _body("http://127.0.0.1:8082", monkeypatch, reasoning_effort="none")["chat_template_kwargs"] == {
        "reasoning_effort": "none"}
    assert len(calls) == 1, "the template is read once per endpoint and model"


def test_a_short_local_question_leaves_room_for_its_answer(monkeypatch):
    """Live iris-519 (2026-12-15): "what is next?" (cap 400) spent the cap reasoning at the template's
    default effort, came back empty and the turn ended undone; 30 runs had such an empty reply. A
    short question with no thinking choice reasons at the low end and gets room for it; a template
    without efforts, a long answer, a tool call, a remote server and an explicit choice are as before."""
    def body(endpoint="http://127.0.0.1:8082", controls=None, max_tokens=400, **kw):
        seen = {}
        t = tr.OpenAICompatTransport(endpoint)
        monkeypatch.setattr(tr, "_local_template_controls", lambda *a: controls)
        monkeypatch.setattr(t, "_nonstream", lambda u, v, b, **k: (seen.update(b), ("ok", "", []))[1])
        t.generate("m", [{"role": "user", "content": "next?"}], max_tokens=max_tokens, temperature=0.1, **kw)
        return seen

    reasons = tr.template_controls(INKLING)
    short = body(controls=reasons)
    assert short["chat_template_kwargs"]["reasoning_effort"] == "low"
    assert short["max_tokens"] == 400 + tr.LOCAL_SHORT_ANSWER_ROOM
    switch = body(controls={"switch": True, "efforts": None})
    assert switch["chat_template_kwargs"] == {"enable_thinking": False} and switch["max_tokens"] == 400
    for same in (body(controls=reasons, max_tokens=8192), body(controls=reasons, tools=[{"type": "function"}]),
                 body(endpoint="https://api.example.com/v1"), body(controls=reasons, thinking=True)):
        assert same["max_tokens"] in (400, 8192)
        assert (same.get("chat_template_kwargs") or {}).get("reasoning_effort") != "low", same


def test_repetition_control_never_reaches_a_list_of_numbers(monkeypatch):
    """Live iris-520 (2026-12-15): with an allowed length of 2 the reply wrote "[0.46, 0, 0.45, 0.1]" and
    a second model "4.45" for "0.45". A layer box or a plate id repeats up to ~20 tokens; the control
    starts above that and inside its own window."""
    monkeypatch.delenv("IRIS_LOCAL_DRY", raising=False)
    body = _body("http://127.0.0.1:8082", monkeypatch, thinking=False)
    assert 20 < body["dry_allowed_length"] < body["dry_penalty_last_n"] // 2
