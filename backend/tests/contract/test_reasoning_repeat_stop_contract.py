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
