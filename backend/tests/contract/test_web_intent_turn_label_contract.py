"""Contract: the web_intent TASK-NEED label (web_intent/v4, oracle.md 6, 2026-11-29).

Why it changed (measured 2026-11-29, app store, 1255 v3 outcome rows): v3 labelled a
row "yes" when a PASSED turn used a web tool. 118 of the 166 "wrong" rows were passed
coding / calibration turns that ran a needless crawl on a local task: d1 said "no web
needed" (right), the label said "yes", and the bar fell (OOF AUROC 0.63, the waiver
lost). Relabelled by what the TASK needs, d1 was wrong on 13 of 1048 distinct rows.

The honest label is what the TASK needs, sent by the eval harness with its verdict
(`needs_web`, evals/run_evals.py `_needs_web`), joined by turn_id in
turn_verdict_label (`web_need_label`):
  needs_web True  -> outside_label "yes"
  needs_web False -> outside_label "no"
  not sent / None -> no label (the row is still written, on its parity reference)
The need is a property of the task, so a FAILED turn is labelled too (v3 left it
unlabelled; that was right only for a label read from the turn's own actions).

Safety properties pinned here:
  - a row with no turn_id is written at once (no join key -> parity only);
  - every held row is written exactly once;
  - nothing here can block a consult or a turn (never raises);
  - parity and outcome stay SEPARATE (label_source says which curve).
"""
from __future__ import annotations

import pytest

from backend.agent import explorer as ex
from backend.agent import turn_verdict_label as tvl


@pytest.fixture(autouse=True)
def _clean():
    tvl.reset()
    yield
    tvl.reset()
    ex.set_row_sink(None)


def _row(turn="t1", chosen="yes"):
    return {
        "consumer_id": "web_intent",
        "chosen": chosen,
        "brain_choice": "no",
        "confidence": 0.8,
        "shadow": True,
        "criteria_version": "web_intent/v4",
        "turn_id": turn,
    }


def _sink():
    written = []
    ex.set_row_sink(written.append)
    return written


# ── the label itself ─────────────────────────────────────────────────────────

def test_a_local_task_that_ran_a_needless_web_search_is_labelled_no():
    """The v3 defect: a passed coding turn that crawled read "web needed". The task
    did not need it, so d1's "no" is right."""
    written = _sink()
    ex.defer_web_intent_row(_row(chosen="no"), "fix the bug in mathutils.py")
    assert tvl.report_verdict("t1", True, needs_web=False) == 1
    assert written[0]["outside_label"] == "no"
    assert written[0]["label_source"] == "outcome"


def test_a_task_that_needs_the_web_is_yes_whatever_the_turn_did():
    written = _sink()
    ex.defer_web_intent_row(_row(chosen="yes"), "search the web for the RFC")
    assert tvl.report_verdict("t1", False, needs_web=True) == 1
    assert written[0]["outside_label"] == "yes"


def test_a_task_that_does_not_say_is_written_unlabelled():
    written = _sink()
    ex.defer_web_intent_row(_row(), "what is the largest moon?")
    assert tvl.report_verdict("t1", True) == 0
    assert len(written) == 1
    assert "outside_label" not in written[0]
    assert "label_source" not in written[0]
    assert written[0]["brain_choice"] == "no"  # the parity pair is intact


def test_a_row_deferred_after_its_verdict_is_labelled_at_once():
    written = _sink()
    tvl.report_verdict("t1", True, needs_web=False)
    ex.defer_web_intent_row(_row(chosen="no"), "fix it")
    assert written and written[0]["outside_label"] == "no"


def test_the_verdict_api_carries_needs_web_to_the_label():
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from backend.api.eval_verdict import router

    app = FastAPI()
    app.include_router(router)
    written = _sink()
    ex.defer_web_intent_row(_row(chosen="no"), "fix it")
    r = TestClient(app).post("/api/eval/verdict",
                             json={"turn_id": "t1", "passed": True, "needs_web": False})
    assert r.status_code == 200 and r.json()["labelled"] == 1
    assert written[0]["outside_label"] == "no"


# ── the join and the emission ────────────────────────────────────────────────

def test_a_row_without_a_turn_id_is_emitted_immediately():
    written = _sink()
    ex.defer_web_intent_row(_row(turn=""), "any goal")
    assert written, "emitted now, not held"
    assert tvl.stats()["rows_pending"] == 0


def test_every_held_row_is_emitted_exactly_once():
    written = _sink()
    ex.defer_web_intent_row(_row(chosen="yes"), "find the repo")
    ex.defer_web_intent_row(_row(chosen="no"), "find the repo")
    assert tvl.report_verdict("t1", True, needs_web=True) == 2
    assert len(written) == 2
    assert tvl.report_verdict("t1", True, needs_web=True) == 0
    assert len(written) == 2


def test_a_verdict_only_touches_its_own_turn():
    _sink()
    ex.defer_web_intent_row(_row(turn="t1"), "g1")
    ex.defer_web_intent_row(_row(turn="t2"), "g2")
    tvl.report_verdict("t1", True, needs_web=True)
    st = tvl.stats()
    assert st["turns_pending"] == 1 and st["rows_pending"] == 1


# ── never raises ─────────────────────────────────────────────────────────────

@pytest.mark.parametrize("bad", [None, 0, "", [], {}, object()])
def test_defer_never_raises(bad):
    ex.defer_web_intent_row(bad, "g")


def test_a_sink_failure_never_raises():
    def _boom(_row):
        raise RuntimeError("sink down")

    ex.set_row_sink(_boom)
    ex.defer_web_intent_row(_row(), "find the repo")
    assert tvl.report_verdict("t1", True, needs_web=True) == 1


# ── the harness truth (evals/run_evals.py `_needs_web`) ──────────────────────

def test_the_harness_states_each_task_s_web_need_from_the_task_itself():
    import json
    from pathlib import Path

    from evals.run_evals import _needs_web

    tasks = {t["id"]: t for t in json.loads(
        (Path(__file__).resolve().parents[3] / "evals" / "tasks.json")
        .read_text(encoding="utf-8"))["tasks"]}
    assert _needs_web(tasks["c01_fix_off_by_one"]) is False       # local coding
    assert _needs_web(tasks["r02_websocket_rfc"]) is True         # "Search the web"
    assert _needs_web(tasks["r16_http_meaning"]) is False         # forbids the web
    assert _needs_web(tasks["b01_example_more_info"]) is True     # names a URL
    assert _needs_web(tasks["cal_t14_web"]) is True               # "Use the web"
    assert _needs_web(tasks["cal_a01_one_shot"]) is False         # explain from knowledge
    assert _needs_web(tasks["cal_c18_research"]) is None          # trivia: either way
