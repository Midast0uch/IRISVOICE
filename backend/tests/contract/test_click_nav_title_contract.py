"""A click that navigates is reported only after the NEW document has parsed.

Live 2026-11-29 (eval b01, conv-11511): browser_act clicked "More information"
on example.com; the reply said the title "was truncated as `Exampl`". interact()
checked ONCE, right after its micro-settle, whether the URL had changed; the
navigation committed just after that check, so the result's title was read from
a document still being parsed (a network chunk ended inside <title>). The wait
for the new document must key on the URL the result REPORTS, not on an earlier
read of it.
"""
from __future__ import annotations

import asyncio

from backend.vision import browser_session as bs
from backend.vision.browser_session import BrowserSession

BEFORE = "https://example.com/"
AFTER = "https://www.iana.org/help/example-domains"


class _LateCommitPage:
    """The URL flips to the new document only on its THIRD read: after the
    interact() step-4 check, before the result is built (the live race)."""

    def __init__(self) -> None:
        self.url_reads = 0
        self.parsed = False

    @property
    def url(self) -> str:
        self.url_reads += 1
        return BEFORE if self.url_reads < 3 else AFTER

    async def content(self) -> str:
        return "<html>new</html>" if self.url_reads >= 3 else "<html>old</html>"

    async def wait_for_timeout(self, ms: int) -> None:
        return None

    async def wait_for_load_state(self, state: str = "load", timeout=None) -> None:
        if self.url_reads >= 3:  # waiting on the NEW document lets it finish parsing
            self.parsed = True


def test_a_late_committing_navigation_is_waited_for_before_the_title_is_read(monkeypatch):
    page = _LateCommitPage()
    s = BrowserSession(job_id="job-late-commit", url=BEFORE, goal="read the title")
    s._page = page
    s.last_marks = []

    async def _point(_page, _box):
        return {"x": 0.5, "y": 0.5}

    async def _noop(*_a, **_k):
        return None

    async def _state():
        return {"url": AFTER, "title": "Example Domains" if page.parsed else "Exampl"}

    monkeypatch.setattr(bs, "_APPROACH_MS", 0)
    monkeypatch.setattr(s, "user_has_control", lambda: False)
    monkeypatch.setattr(s, "_budget_error", lambda: "")
    monkeypatch.setattr(s, "_renew_lease", lambda: None)
    monkeypatch.setattr(s, "_viewport_point", _point)
    monkeypatch.setattr(s, "_perform", _noop)
    monkeypatch.setattr(s, "_emit_action", lambda *a, **k: None)
    monkeypatch.setattr(s, "_announce_page", _noop)
    monkeypatch.setattr(s, "_page_state", _state)

    res = asyncio.run(s.interact("scroll"))

    assert res["ok"] is True and res["changed"] is True
    assert res["title"] == "Example Domains", (
        "the result's title was read before the new document finished parsing"
    )
