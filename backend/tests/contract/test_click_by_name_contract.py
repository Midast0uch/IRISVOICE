"""A click that names its target (no element_id) is resolved on a fresh observe.

Live 2026-11-30 (eval b05, conv-11820): the model sent three browser_act clicks
in one answer, before any browser_observe, naming the link as text= / target= /
link_text= "Library reference". Each failed "click needs an element_id", the
three failures spent browser_act's failure budget, and the task failed. A name
that matches exactly ONE element is clicked through the normal gate; a missing
or ambiguous name is never guessed - the reply lists the numbered elements.
"""
from __future__ import annotations

import asyncio

from backend.agent.tools import browser_tools as bt

MARKS = [
    {"id": 3, "role": "searchbox", "name": "Quick search"},
    {"id": 5, "role": "link", "name": "Library reference"},
    {"id": 6, "role": "link", "name": "Language reference"},
]


class _Session:
    def __init__(self) -> None:
        self.last_marks: list = []
        self.interacted: list = []
        self.observed = 0

    def available(self) -> bool:
        return True

    async def observe(self, marked_screenshot=False, emit=None):
        self.observed += 1
        self.last_marks = MARKS
        return {"ok": True, "marks": MARKS, "title": "docs", "url": "https://d/",
                "digest": "", "marks_seq": 1}

    async def interact(self, action, element_id, text, emit):
        self.interacted.append((action, element_id, text))
        return {"ok": True, "action": action, "changed": True, "title": "t",
                "url": "https://d/library/", "marks_seq": 2}


class _Entry:
    def __init__(self, s):
        self.session = s


def _wire(monkeypatch):
    s = _Session()
    monkeypatch.setattr(bt, "_need_session", lambda conv, emit: (_Entry(s), ""))

    async def _no_gate(*_a, **_k):
        return None

    monkeypatch.setattr(bt, "_gate_action", _no_gate)
    return s


def test_a_click_named_by_text_clicks_the_one_matching_element(monkeypatch):
    s = _wire(monkeypatch)
    res = asyncio.run(bt._do_act("c", "click", None, "Library reference", None))
    assert res["success"] is True
    assert s.interacted == [("click", 5, "Library reference")]


def test_a_click_named_by_target_is_resolved_too(monkeypatch):
    s = _wire(monkeypatch)
    res = asyncio.run(bt._do_act("c", "click", None, None, None, name="library reference"))
    assert res["success"] is True and s.interacted[0][1] == 5


def test_an_ambiguous_name_is_never_guessed(monkeypatch):
    s = _wire(monkeypatch)
    res = asyncio.run(bt._do_act("c", "click", None, "reference", None))
    assert res["success"] is False and s.interacted == []
    assert "2 elements" in res["error"] and "[5] link" in res["error"]


def test_a_missing_name_lists_the_elements(monkeypatch):
    s = _wire(monkeypatch)
    res = asyncio.run(bt._do_act("c", "click", None, "Downloads", None))
    assert res["success"] is False and s.interacted == []
    assert "no element is named" in res["error"] and "[6] link" in res["error"]


def test_type_text_is_input_not_a_target(monkeypatch):
    s = _wire(monkeypatch)
    asyncio.run(bt._do_act("c", "type", 3, "hello", None))
    assert s.observed == 0 and s.interacted == [("type", 3, "hello")]


def test_a_click_with_no_target_at_all_gets_the_element_list(monkeypatch):
    """Live 2026-11-30: selector="a:has-text('Downloads')" (not a name) came back
    with no list; the next answer had nothing to choose from."""
    s = _wire(monkeypatch)
    res = asyncio.run(bt._do_act("c", "click", None, None, None))
    assert res["success"] is False and s.interacted == []
    assert "no element was named" in res["error"] and "[5] link" in res["error"]
