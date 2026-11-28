"""browser_next's honest label: the sampled rung (2026-11-10, owner).

Parity with the tool model's element can never show which click was right
(agreement 6 of 14 rows on this engine). On a bounded share of clicks the
ORACLE'S element is clicked and the turn verdict labels that choice.

Each guard FAILS on the old module: it had no sampled_pick, and browser_next
was not in the sampled tier.
"""
from __future__ import annotations

from types import SimpleNamespace

import pytest

from backend.agent import browser_next_shadow as bn
from backend.agent import decision_engine as de
from backend.agent import turn_verdict_label as tvl
from scripts.calibrate_decision_threshold import decision_label

PAGE = ("Title: Python docs\nURL: https://docs.python.org/3/\n"
        "Elements (pass the number as element_id to browser_act):\n"
        "[3] Sign in\n[7] Library reference\n[9] Downloads\n")


class _Engine:
    model_id = "d1-test"

    def __init__(self, chosen):
        self.chosen = chosen

    def decide(self, consumer, options, frame):
        assert consumer == "browser_next" and options == ["3", "7", "9"]
        assert "Library reference" in frame["option_criteria"].values()
        return SimpleNamespace(chosen=self.chosen, confidence=0.88,
                               engine_latency_ms=6, distribution=())


@pytest.fixture(autouse=True)
def _wire(monkeypatch):
    tvl.reset()
    # the blind-spot memory is process-wide (2026-11-27): every test starts clean
    _reset = getattr(bn, "reset_blind_spots", lambda: None)
    _reset()
    rows: list = []
    monkeypatch.setattr(bn, "_scope_now", lambda: {"turn_id": "t-b1", "step_id": "s1"})
    monkeypatch.setattr(bn, "emit_row", rows.append)
    yield rows
    _reset()
    tvl.reset()


def test_browser_next_is_in_the_sampled_tier():
    assert "browser_next" in de.TIER_SAMPLABLE


def test_a_sampled_click_uses_the_oracles_element_and_waits_for_its_grade(monkeypatch, _wire):
    # 2026-11-27 (owner: grade a click by the click, outcome-v3): the row is
    # held for the click's own grade, never for the turn verdict
    monkeypatch.setattr(de, "sampled_consult_ok", lambda c, k: True)
    holder: dict = {}
    pick = bn.sampled_pick(goal="open the library reference", page_text=PAGE,
                           element_id=3, engine=_Engine("7"), holder=holder)
    assert pick == "7"
    assert _wire == [] and holder["row"]["criteria_version"] == bn.SAMPLED_STAMP
    assert tvl.report_verdict("t-b1", passed=True) == 0, "the turn verdict never labels it"
    bn.settle_click(holder.pop("row"), "changed", holder.pop("blind_key"))
    (row,) = _wire
    assert row["route"] == "sampled" and row["brain_choice"] == "3"
    assert row["outside_label"] == "7" and decision_label(None, {}, row) is True


def test_a_failed_turn_does_not_label_a_click(monkeypatch, _wire):
    # was test_a_failed_turn_scores_the_click_wrong (turn-verdict label, v1/v2);
    # v2 traffic: 5 of 6 turn-failure rows were clicks the model chose too
    # and that worked - the turn verdict blamed the click (OOF AUROC 0.188)
    monkeypatch.setattr(de, "sampled_consult_ok", lambda c, k: True)
    holder: dict = {}
    bn.sampled_pick(goal="g", page_text=PAGE, element_id=3, engine=_Engine("9"), holder=holder)
    assert tvl.report_verdict("t-b1", passed=False) == 0
    bn.settle_click(holder.pop("row"), "changed", holder.pop("blind_key"))
    assert decision_label(None, {}, _wire[0]) is True


def test_an_unsampled_click_stands(monkeypatch, _wire):
    monkeypatch.setattr(de, "sampled_consult_ok", lambda c, k: False)
    assert bn.sampled_pick(goal="g", page_text=PAGE, element_id=3,
                           engine=_Engine("7")) is None
    assert _wire == []


def test_a_click_off_the_page_list_stands(monkeypatch, _wire):
    monkeypatch.setattr(de, "sampled_consult_ok", lambda c, k: True)
    assert bn.sampled_pick(goal="g", page_text=PAGE, element_id=42,
                           engine=_Engine("7")) is None


def test_a_forced_click_that_failed_is_wrong_even_when_the_turn_passes(monkeypatch, _wire):
    """2026-11-27, b06: the Oracle forced an overlay-covered element three
    times; the turn recovered and passed, and the turn verdict alone labelled
    all three failed clicks "right" (outcome-v1 OOF AUROC 0.147)."""
    monkeypatch.setattr(de, "sampled_consult_ok", lambda c, k: True)
    holder: dict = {}
    assert bn.sampled_pick(goal="g", page_text=PAGE, element_id=3,
                           engine=_Engine("7"), holder=holder) == "7"
    assert _wire == [] and "row" in holder, "held for the click's own outcome"
    bn.settle_click(holder.pop("row"), bn.click_outcome(False, ""), holder.pop("blind_key"))
    (row,) = _wire
    assert decision_label(None, {}, row) is False
    assert tvl.report_verdict("t-b1", passed=True) == 0, "never relabelled right"


_CHANGED = ('Clicked [7].\nPage: "Library reference" - https://docs.python.org/3/library/\n'
            "Elements (pass the number as element_id to browser_act):\n[1] Built-in functions")


@pytest.mark.parametrize("ok,text,nxt,want,right", [
    (False, "", None, "failed", False),
    (True, "Clicked [7]. The page did not change.", None, "unchanged", False),
    (True, _CHANGED, "back", "undone", False),
    (True, _CHANGED, "click", "changed", True),
])
def test_a_forced_click_is_graded_by_the_click_alone(monkeypatch, _wire, ok, text, nxt, want, right):
    """outcome-v3 (2026-11-27, owner): failed / page unchanged / undone by the
    agent's next "back" = wrong; the page changed and stayed = right."""
    monkeypatch.setattr(de, "sampled_consult_ok", lambda c, k: True)
    holder: dict = {}
    bn.sampled_pick(goal="g", page_text=PAGE, element_id=3, engine=_Engine("7"), holder=holder)
    got = bn.click_outcome(ok, text, nxt)
    assert got == want
    bn.settle_click(holder.pop("row"), got, holder.pop("blind_key"))
    assert decision_label(None, {}, _wire[0]) is right
    assert _wire[0]["label_reference"] == f"click_{want}"


def test_a_page_element_that_was_wrong_is_never_forced_again_in_a_later_run(monkeypatch, _wire):
    """v2 traffic: the overlay-covered b06 element 2 was forced in 8 runs -
    the per-node memory forgot it every run. The blind-spot memory is per page
    and element label, across runs in the process."""
    monkeypatch.setattr(de, "sampled_consult_ok", lambda c, k: True)
    bn.reset_blind_spots()
    try:
        first: dict = {}
        assert bn.sampled_pick(goal="g", page_text=PAGE, element_id=3,
                               engine=_Engine("7"), holder=first) == "7"
        bn.settle_click(first.pop("row"), "failed", first.pop("blind_key"))
        later: dict = {}  # a NEW node (a later run): no per-node memory
        assert bn.sampled_pick(goal="g", page_text=PAGE, element_id=3,
                               engine=_Engine("7"), holder=later) is None
    finally:
        bn.reset_blind_spots()


def test_an_element_that_failed_as_a_forced_click_is_never_forced_again(monkeypatch, _wire):
    monkeypatch.setattr(de, "sampled_consult_ok", lambda c, k: True)
    holder = {"failed": {"7"}}
    assert bn.sampled_pick(goal="g", page_text=PAGE, element_id=3,
                           engine=_Engine("7"), holder=holder) is None, "the model's click stands"
    assert "row" not in holder


FORM_PAGE = ('Page: "httpbin form" - https://httpbin.org/forms/post\nText: order\n'
             "Elements (pass the number as element_id to browser_act):\n"
             '[1] textbox "Customer name:"\n[6] radio "Large"\n[9] button "Submit order"\n')


class _FormEngine:
    model_id = "d1-test"

    def __init__(self, chosen):
        self.chosen = chosen

    def decide(self, consumer, options, frame):
        return SimpleNamespace(chosen=self.chosen, confidence=0.93,
                               engine_latency_ms=6, distribution=())


def test_a_form_control_that_did_not_change_the_page_is_unscored(monkeypatch, _wire):
    """outcome-v4 (2026-11-28): v3 graded 6 of 16 wrong rows from b07 form
    fills - a radio or a textbox never navigates, so "The page did not
    change." is no evidence (confidence 0.88-0.97, the ranking at chance;
    without them AUROC 0.659 in-sample). Unscored, and never a blind spot."""
    monkeypatch.setattr(de, "sampled_consult_ok", lambda c, k: True)
    holder: dict = {}
    assert bn.sampled_pick(goal="order a large pizza", page_text=FORM_PAGE, element_id=6,
                           engine=_FormEngine("6"), holder=holder) == "6"
    bn.settle_click(holder.pop("row"), "unchanged", holder.pop("blind_key"))
    (row,) = _wire
    assert row["outside_label"] is None and row["label_reference"] == "click_form"
    assert decision_label(None, {}, row) is None
    again: dict = {}
    assert bn.sampled_pick(goal="order a large pizza", page_text=FORM_PAGE, element_id=6,
                           engine=_FormEngine("6"), holder=again) == "6", "not a blind spot"


def test_the_blind_spot_key_reads_the_page_line_not_the_last_action():
    """v3: the b06 Search button was forced again in 4 runs - the key read the
    head's FIRST line, which is the previous action's text."""
    a = ('click button "Toggle X" done. Page: "Moon" - https://w/Moon. The page changed.\n'
         'Page: "Moon - Wikipedia" - https://en.wikipedia.org/wiki/Moon\nText: a')
    b = 'Clicked [3].\nPage: "Moon - Wikipedia" - https://en.wikipedia.org/wiki/Moon\nText: b'
    assert bn.blind_key(a, 'button "Search"') == bn.blind_key(b, 'button "Search"')
