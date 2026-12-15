"""Contract: hidden reasoning that repeats itself is stopped; the answer never is.

Owner 2026-12-14 (option A): local node calls spent minutes of hidden reasoning going round
in circles - iris-466/468 ran to max_tokens 8,192 (290 s, 268 s) for a 275-char answer,
iris-484 decoded 5,766+ reasoning tokens in 521 s and never answered. The stop watches ONLY
the reasoning stream. Long code writes and repetitive data in the visible answer must pass
whole (option B - a lower max_tokens - was refused because it would cut them).
"""

from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import patch

from backend.agent.inference import transport as tr

ROOT = Path(__file__).resolve().parents[3]


def _reason(text):
    return "data: " + json.dumps({"choices": [{"delta": {"reasoning_content": text}}]})


def _say(text):
    return "data: " + json.dumps({"choices": [{"delta": {"content": text}}]})


class _CountingStream:
    """Serves scripted SSE lines and counts how many the transport read."""

    def __init__(self, lines):
        self.status_code = 200
        self.headers = {}
        self._lines = lines
        self.read = 0

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def iter_lines(self):
        for line in self._lines:
            self.read += 1
            yield line


class _Client:
    stream_obj: _CountingStream = None

    def __init__(self, *a, **kw):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def stream(self, *a, **kw):
        return _Client.stream_obj


def _run(lines):
    _Client.stream_obj = _CountingStream(lines)
    t = tr.OpenAICompatTransport("http://127.0.0.1:1")
    with patch("httpx.Client", _Client), patch.object(tr._perf_t, "sleep", lambda s: None):
        out = t._stream("u", "u2", {"model": "Inkling"}, lambda c: None)
    return out, _Client.stream_obj


def test_reasoning_that_goes_round_in_circles_is_stopped_early():
    # A loop that varies a little (DRY's shape): a counter and the same plan, again and again.
    loop = [_reason(f"Wait, let me check step {i}. The page has the line under the heading, "
                    f"so I should call page_edit with selector h1 and insert it. ") for i in range(800)]
    (text, thinking, tools), stream = _run(loop + [_say("STATUS: done")] + ["data: [DONE]"])
    assert stream.read < len(loop) // 3, f"read {stream.read} of {len(loop)} lines - not stopped"
    assert text.startswith("[stopped: the hidden reasoning repeated itself"), text
    assert tools == [] and "page_edit" in thinking


def test_long_repetitive_code_or_data_in_the_answer_is_never_cut():
    rows = [_say(json.dumps({"id": i, "op": "insert", "selector": "h1", "html": "<p>Open daily</p>"}) + ",\n")
            for i in range(1500)]
    (text, _thinking, _tools), stream = _run(rows + ["data: [DONE]"])
    assert stream.read == len(rows) + 1
    assert text.count('"op": "insert"') == 1500


def test_long_reasoning_that_moves_on_is_not_stopped():
    prose = (ROOT / "docs" / "architecture" / "CADUCEAN_ARCHITECTURE.md").read_text(encoding="utf-8")[:30000]
    parts = [_reason(prose[i:i + 120]) for i in range(0, len(prose), 120)]
    (text, _thinking, _tools), stream = _run(parts + [_say("STATUS: done")] + ["data: [DONE]"])
    assert stream.read == len(parts) + 2, "every reasoning line and the answer were read"
    assert text == "STATUS: done"


def _run_node(lines):
    """The node path: no chunk callback (_nonstream), local endpoint."""
    _Client.stream_obj = _CountingStream(lines)
    _Client.stream_obj.read = 0
    t = tr.OpenAICompatTransport("http://127.0.0.1:1")
    with patch("httpx.Client", _Client), patch.object(tr._perf_t, "sleep", lambda s: None):
        out = t._nonstream("u", "u2", {"model": "Inkling", "max_tokens": 8192})
    return out, _Client.stream_obj


def test_a_node_call_without_a_stream_callback_is_watched_too():
    """iris-487: node calls pass no chunk callback, so they took one blocking POST and two
    8,192-token reasoning loops cost 297 s + 301 s before the node could retry."""
    import pytest

    from backend.agent.inference.errors import EmptyModelResponseError

    loop = [_reason(f"Wait, let me check step {i}. The page has the line under the heading, "
                    f"so I should call page_edit with selector h1 and insert it. ") for i in range(800)]
    with pytest.raises(EmptyModelResponseError, match="repeated itself"):
        _run_node(loop + [_say("STATUS: done")] + ["data: [DONE]"])
    assert _Client.stream_obj.read < len(loop) // 3


def test_a_streamed_node_call_keeps_the_non_streaming_result_shape():
    call = [{"index": 0, "id": "c1", "type": "function", "function": {"name": "page_edit", "arguments": '{"op":'}}]
    rest = [{"index": 0, "function": {"arguments": ' "insert"}'}}]
    lines = [_reason("I will insert the line."),
             "data: " + json.dumps({"choices": [{"delta": {"tool_calls": call}}]}),
             "data: " + json.dumps({"choices": [{"delta": {"tool_calls": rest}, "finish_reason": "tool_calls"}]}),
             "data: " + json.dumps({"choices": [], "usage": {"prompt_tokens": 10, "completion_tokens": 5,
                                                              "total_tokens": 15}}),
             "data: [DONE]"]
    (text, _thinking, tools), _ = _run_node(lines)
    assert tools and tools[0]["function"] == {"name": "page_edit", "arguments": '{"op": "insert"}'}
    (text, _thinking, tools), _ = _run_node([_say("STATUS: "), _say("done"), "data: [DONE]"])
    assert text == "STATUS: done" and tools == []


def test_a_tool_call_the_server_cannot_parse_mid_stream_keeps_its_error_name():
    import pytest

    from backend.agent.inference.errors import MalformedToolCallError

    err = {"error": {"code": 500, "message": "Failed to parse tool call arguments as JSON: invalid string"}}
    with pytest.raises(MalformedToolCallError):
        _run_node([_reason("I will call page_edit."), "data: " + json.dumps(err)])


def test_the_turn_budget_stops_a_streamed_node_call_with_its_own_error():
    import pytest

    class _Spent(RuntimeError):
        pass

    calls = []

    def spent():
        calls.append(1)
        if len(calls) > 3:  # the attempt-entry check passes; the budget runs out mid-stream
            raise _Spent("turn budget spent")

    _Client.stream_obj = _CountingStream([_reason("thinking ")] * 50 + ["data: [DONE]"])
    t = tr.OpenAICompatTransport("http://127.0.0.1:1")
    with patch("httpx.Client", _Client), pytest.raises(_Spent):
        t._nonstream("u", "u2", {"model": "Inkling"}, budget_check=spent)
    assert 1 < _Client.stream_obj.read < 50, "stopped inside the stream, not before or after it"


def test_a_streamed_node_call_past_its_time_limit_fails_once_with_the_reason():
    """iris-494: the reply writer's call ran past its 120 s limit; the timeout sent the same
    request to the second URL (another 120 s) and ended "Could not connect"."""
    import pytest

    clock = iter(range(0, 10_000, 50))  # every read of the clock is 50 s later
    _Client.stream_obj = _CountingStream([_say("word ")] * 20 + ["data: [DONE]"])
    sent = []
    orig = _Client.stream

    def counting_stream(self, *a, **kw):
        sent.append(a[1] if len(a) > 1 else kw.get("url"))
        return orig(self, *a, **kw)

    t = tr.OpenAICompatTransport("http://127.0.0.1:1")
    with patch("httpx.Client", _Client), patch.object(_Client, "stream", counting_stream), \
            patch.object(tr._perf_t, "monotonic", lambda: next(clock)), \
            pytest.raises(RuntimeError, match="no complete answer in 120s"):
        t._nonstream("u", "u2", {"model": "Inkling"}, timeout_s=120)
    assert sent == ["u"], f"resent to {sent}"
