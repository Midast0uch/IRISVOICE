"""The embedding path is bounded in size, time and count (2026-11-29).

Measured: one research rerank on a large page set ran for 2 h. The sidecar's
512-token slot rejected every 1024-char chunk of web text (~540 tokens), so
each batch fell to the one-at-a-time shrink path; that path had no clock and
the rerank had no cap on passages. ~77 embeds/s, every vector held, the
backend reached 10 GB RSS and froze the owner's PC. Each guard below FAILS on
the old code.
"""
from __future__ import annotations

import time

import backend.memory.embedding_sidecar as sc
from backend.crawler import rerank


def _cmd_flag(cmd, flag):
    return int(cmd[cmd.index(flag) + 1])


def test_a_sidecar_slot_holds_one_standard_chunk(monkeypatch):
    """Context / parallel slots and the physical batch each >= 1024 tokens, so
    the shared EMBED_MAX_CHARS (1024) chunk is never rejected for size."""
    seen = {}

    def _popen(cmd, *a, **k):
        seen["cmd"] = list(cmd)
        raise OSError("test: record the command line only")

    import subprocess

    monkeypatch.setattr(subprocess, "Popen", _popen)
    monkeypatch.setattr(sc, "_proc", None, raising=False)
    monkeypatch.setattr(sc, "_model_path", lambda: "m.gguf")
    monkeypatch.setattr(sc, "_binary", lambda: "llama-server.exe")
    try:
        sc._spawn()
    except Exception:  # noqa: BLE001 - only the command line matters here
        pass
    cmd = seen.get("cmd")
    assert cmd, "the sidecar command line was not built"
    per_slot = _cmd_flag(cmd, "-c") // _cmd_flag(cmd, "--parallel")
    assert per_slot >= 1024, f"slot is {per_slot} tokens"
    assert _cmd_flag(cmd, "-ub") >= 1024 and _cmd_flag(cmd, "-b") >= 1024


def test_the_item_fallback_stops_at_its_budget(monkeypatch):
    """A rejected array falls back item by item - never past the budget."""
    calls = {"n": 0}

    def _post(texts, timeout_s):
        calls["n"] += 1
        if len(texts) > 1:
            return None  # the whole array is rejected
        time.sleep(0.02)
        return [None]  # every single item is rejected too

    monkeypatch.setattr(sc, "ensure_running", lambda: True)
    monkeypatch.setattr(sc, "_post_embeddings", _post)
    monkeypatch.setattr(sc, "_FALLBACK_BUDGET_S", 0.3)
    t0 = time.monotonic()
    out = sc.embed_batch(["x" * 1000] * 500)
    assert time.monotonic() - t0 < 3.0, "the fallback ran past its budget"
    assert len(out) == 500 and out.count(None) == 500


def test_one_rerank_embeds_at_most_the_cap(monkeypatch):
    seen = []

    def _embed(texts, deadline=None):
        seen.append(len(texts))
        return [[1.0, 0.0] for _ in texts]

    monkeypatch.setattr(rerank, "_embed", _embed)
    monkeypatch.setattr(rerank, "_cross_encoder_rerank", lambda ps, q: ps)
    passages = [rerank.Passage(chunk_id=f"c{i}", text=f"python release {i} notes",
                               url=f"https://x/{i}") for i in range(1000)]
    rerank.rerank_passages(passages, "python release", None)
    assert seen and seen[0] <= rerank._EMBED_MAX_PASSAGES <= 64
