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


def _run_tool_node(lines, tools=({"type": "function", "function": {"name": "board_open"}},)):
    _Client.stream_obj = _CountingStream(lines)
    body = {"model": "Inkling", "max_tokens": 8192, **({"tools": list(tools)} if tools else {})}
    t = tr.OpenAICompatTransport("http://127.0.0.1:1")
    with patch("httpx.Client", _Client), patch.object(tr._perf_t, "sleep", lambda s: None):
        return t._nonstream("u", "u2", body), _Client.stream_obj.read


def test_a_node_that_answers_again_and_again_ends_with_its_answer():
    """iris-521: "STATUS: done" ~100 times, 300 s, then "no complete answer". Replayed 2026-12-15 in
    both shapes: with a little reasoning between the answers, and with none the client can see."""
    for between in ([_reason("The step is complete. Let me give the final summary.")], []):
        lines = (between + [_say("STATUS"), _say(":"), _say(" done")]) * 100
        (text, _thinking, tools), read = _run_tool_node(lines + ["data: [DONE]"])
        assert (text, tools) == ("STATUS: done", [])
        assert read < len(lines) // 10, f"read {read} of {len(lines)} lines"


def test_an_answer_is_never_cut_when_it_says_more_than_one_phrase():
    done = [_say("STATUS: done")]
    # A healthy call wrote it twice and then its summary.
    (text, _t, _c), _ = _run_tool_node(done + [_reason("Now the summary.")] + done + [_say("\nThe poster is green.")])
    assert text.endswith("The poster is green.")
    # A phrase at the end of real text, and rows of data, stay whole.
    for parts in ([_say("Read 9 rows.\n")] + [_say("0 ok\n")] * 9, [_say("0, ")] * 40):
        (text, _t, _c), read = _run_tool_node(parts)
        assert read == len(parts) and text.count("0") == len(parts) - (parts[0] != parts[1])
    # Without tools it is a reply to the user, who may have asked for the phrase ten times.
    (text, _t, _c), _ = _run_tool_node([_say("hello ")] * 10, tools=None)
    assert text.count("hello") == 10


def test_reasoning_that_repeats_word_for_word_is_stopped_before_the_window_is_full():
    """The ratio needs 8,000 characters (~115 s on the owner's machine); an exact loop shows by 2,550."""
    import pytest

    from backend.agent.inference.errors import EmptyModelResponseError

    block = ("The overlap is 0 now. The cut_text defects - I should check if they're fixed. The defect was "
             "about the left edge cutting text. I moved x to 0.46. Let me verify by exporting again. ")
    with pytest.raises(EmptyModelResponseError, match="repeated itself"):
        _run_tool_node([_reason(block)] * 60)
    assert _Client.stream_obj.read * len(block) < 3000


def test_a_call_past_its_time_limit_logs_what_it_wrote(caplog):
    """iris-521 left no text of its 300 s: the cause could only be found by replaying it."""
    import pytest

    clock = iter(range(0, 10_000, 50))
    _Client.stream_obj = _CountingStream([_reason("I think so. "), _say("half an answer")] * 20)
    t = tr.OpenAICompatTransport("http://127.0.0.1:1")
    with patch("httpx.Client", _Client), patch.object(tr._perf_t, "monotonic", lambda: next(clock)), \
            caplog.at_level("WARNING"), pytest.raises(RuntimeError, match="no complete answer"):
        t._nonstream("u", "u2", {"model": "Inkling"}, timeout_s=120)
    assert "half an answer" in caplog.text and "I think so." in caplog.text
