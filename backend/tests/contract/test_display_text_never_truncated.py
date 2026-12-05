"""Contract: the displayed/persisted answer is never the spoken short form.

`speak` and `show` are two RENDERINGS of one answer, not a short version that
replaces it. TTS gets the short line; the chat message gets the full text.

Observed live 2026-08-16: a 1492-char answer was persisted as 201 chars
(`der_response_len=1492` / `persisted assistant turn (len=201)`). The user saw
the full reply stream in and then collapse to a summary, because
`_process_structured_response` returned `speak` and the caller persisted that as
the assistant message.

A card is OPTIONAL presentation. It must never be the only place the content
exists.
"""

from __future__ import annotations

import json

import pytest

from backend.agent import agent_kernel as _ak


def _kernel():
    k = _ak.AgentKernel.__new__(_ak.AgentKernel)
    k._last_render_emitted = False
    k._last_spoken_text = ""
    return k


FULL = (
    "# System report\n\n"
    "| Item | Value |\n|---|---|\n| RAM | 32 GB |\n| OS | Windows 10 |\n\n"
    "The `dev` script runs `next dev -H 0.0.0.0`.\n"
) * 3
SHORT = "Here's what I gathered from the system and project files."


def _structured(monkeypatch, k, show):
    """Drive the REAL _process_structured_response with a given show payload."""
    monkeypatch.setattr(
        "backend.agent.structured_response.parse_structured_response",
        lambda _r: (SHORT, show),
    )
    monkeypatch.setattr(k, "_store_document_data", lambda **kw: None,
                        raising=False)
    return _ak.AgentKernel._process_structured_response(
        k, json.dumps({"speak": SHORT, "show": show or {}}),
        turn_id="t1", conversation_id="c1",
    )


class TestContentLivesInExactlyOnePlace:
    # REMOVED 2026-08-16: two tests that asserted "a `show` payload always
    # renders a card". That stopped being the contract Ã¢â‚¬â€ a card is now only for
    # an artifact turn, because rendering one for ordinary conversation is what
    # discarded the answer. Both branches are covered properly, against the real
    # function, by TestCardsAreForArtifactsNotConversation below; keeping a
    # weakened version of the old precondition here would have asserted the bug.

    def test_the_spoken_line_is_kept_separately_for_tts(self, monkeypatch):
        k = _kernel()
        monkeypatch.setattr(
            "backend.agent.structured_response.parse_structured_response",
            lambda _r: (SHORT, {"format": "markdown", "content": FULL}),
        )
        monkeypatch.setattr(k, "_store_document_data", lambda **kw: None,
                            raising=False)
        monkeypatch.setattr(_ak.AgentKernel, "_emit_document_render",
                            lambda *a, **kw: None, raising=False)

        _ak.AgentKernel._process_structured_response(
            k, json.dumps({"speak": SHORT, "show": {"content": FULL}}),
            turn_id="t1", conversation_id="c1",
        )
        assert k._last_spoken_text.strip() == SHORT.strip(), (
            "TTS lost the agent's own spoken line"
        )

    def test_a_stale_spoken_line_is_cleared_each_turn(self, monkeypatch):
        """A previous turn's speak must never be spoken for this one."""
        k = _kernel()
        k._last_spoken_text = "left over from the last answer"
        monkeypatch.setattr(
            "backend.agent.structured_response.parse_structured_response",
            lambda _r: ("", None),
        )
        _ak.AgentKernel._process_structured_response(
            k, "a plain text answer", turn_id="t", conversation_id="c",
        )
        assert k._last_spoken_text == "", "stale spoken text survived the turn"

    def test_plain_text_is_returned_unchanged(self, monkeypatch):
        """No structured JSON -> the text passes through in full."""
        k = _kernel()
        monkeypatch.setattr(
            "backend.agent.structured_response.parse_structured_response",
            lambda _r: ("", None),
        )
        monkeypatch.setattr(k, "_pacman_zone_for_turn", lambda: "chat",
                            raising=False)
        text = "A perfectly ordinary answer that should not be shortened."
        out = _ak.AgentKernel._process_structured_response(
            k, text, turn_id="t", conversation_id="c",
        )
        assert out == text

    def test_empty_response_stays_empty(self):
        k = _kernel()
        assert _ak.AgentKernel._process_structured_response(
            k, "", turn_id="t", conversation_id="c"
        ) == ""


class TestCardsAreForArtifactsNotConversation:
    """A card is for content stored to be reopened later Ã¢â‚¬â€ web results,
    generated markdown, plans, code. An ordinary answer is conversation and
    belongs in the thread as text.

    This is the case that kept truncating: the agent emitted a `show` payload
    for a plain "here is your system info" answer, the card branch returned the
    short spoken line to avoid duplication, and the real 1787-char answer was
    discarded (persisted as 201).
    """

    def _run(self, monkeypatch, zone):
        k = _kernel()
        monkeypatch.setattr(
            "backend.agent.structured_response.parse_structured_response",
            lambda _r: (SHORT, {"format": "markdown", "content": FULL}),
        )
        monkeypatch.setattr(k, "_store_document_data", lambda **kw: None,
                            raising=False)
        monkeypatch.setattr(k, "_pacman_zone_for_turn", lambda: zone,
                            raising=False)
        out = _ak.AgentKernel._process_structured_response(
            k, json.dumps({"speak": SHORT, "show": {"content": FULL}}),
            turn_id="t", conversation_id="c",
        )
        return k, out

    # REMOVED 2026-08-17 (user authorised):
    # test_conversational_turn_keeps_the_full_text_and_renders_no_card.
    #
    # It asserted that a `show` payload on a chat-zone turn renders NO card Ã¢â‚¬â€
    # the kernel-side "is this really an artifact?" gate, which is now deleted.
    # That gate was undecidable: this test and
    # test_document_rehydration_wave2::test_ct_doc_2_render_absent_sources_for_plain
    # demanded OPPOSITE outcomes for the same payload shape (markdown + prose,
    # no document_id, no sources, no web). Nothing structural separates them,
    # because the intent belongs to the AGENT.
    #
    # The split is now made at the source: the [RESPONSE FORMAT] prompt defines
    # `show` as "a document to be STORED", not "a long answer", so ordinary
    # conversation no longer arrives here wearing a `show` payload at all.
    # The truncation this test guarded is covered against the real function by
    # tests/contract/test_speak_tool_envelope_not_truncated.py, which asserts
    # the full text survives on every path WITHOUT a `show`.

    def test_reference_turn_renders_a_card_and_does_not_duplicate_inline(
        self, monkeypatch
    ):
        k, out = self._run(monkeypatch, "reference")
        assert k._last_render_emitted is True, (
            "stored/reference content should render a card"
        )
        assert out.strip() == SHORT.strip()
        assert FULL.strip() not in out, "artifact duplicated into the thread"

    def test_the_spoken_line_survives_either_way(self, monkeypatch):
        for zone in ("chat", "reference"):
            k, _ = self._run(monkeypatch, zone)
            assert k._last_spoken_text.strip() == SHORT.strip(), (
                f"TTS lost the agent's spoken line on a {zone} turn"
            )


class TestShowPresenceIsTheSoleCardTrigger:
    """docs/specs/reply-surface-contract REQ-2 / REQ-14 AC1-AC3 Ã¢â‚¬â€ CT-3 (task T7).

    A card appears IFF the agent produced a ``show`` artifact Ã¢â‚¬â€ never because
    the reply was long, never because it looked structural, never because of
    the conversation zone. The pre-spec length/zone auto-render was deleted
    2026-09-21 (T1); this class pins the replacement rule on the REAL seam.
    """

    class _CaptureBus:
        """Records every event the seam emits."""

        def __init__(self):
            self.events = []

        def emit(self, event, data=None, **kw):
            self.events.append((event, data))

    def _k(self, monkeypatch, zone):
        k = _kernel()
        monkeypatch.setattr(k, "_pacman_zone_for_turn", lambda: zone,
                            raising=False)
        monkeypatch.setattr(k, "_store_document_data", lambda **kw: None,
                            raising=False)
        bus = self._CaptureBus()
        monkeypatch.setattr(
            "backend.agent.event_bus.get_event_bus", lambda: bus
        )
        return k, bus

    def test_a_plain_reply_never_emits_document_render(self, monkeypatch):
        k, bus = self._k(monkeypatch, "chat")
        text = "A short conversational answer."
        out = _ak.AgentKernel._process_structured_response(
            k, text, turn_id="t", conversation_id="c",
        )
        assert out == text
        assert bus.events == [], "a plain reply emitted a card"
        assert k._last_render_emitted is False

    def test_a_show_markdown_reply_emits_exactly_one_card(self, monkeypatch):
        k, bus = self._k(monkeypatch, "reference")
        show = {"format": "markdown", "content": "# Report\n\n- A\n- B\n"}
        out = _ak.AgentKernel._process_structured_response(
            k, json.dumps({"speak": SHORT, "show": show}),
            turn_id="t", conversation_id="c",
        )
        renders = [
            d for e, d in bus.events
            if str(e).endswith("DOCUMENT_RENDER") or "DOCUMENT_RENDER" in str(e)
        ]
        assert len(renders) == 1, "a `show` payload must render exactly one card"
        assert renders[0]["content"] == show["content"].rstrip()
        assert out == SHORT, "the bubble on a card turn is the speak line"

    def test_a_long_structured_plain_reply_still_does_not(self, monkeypatch):
        """1500+ chars, reference zone, table + fence + list + heading: every
        pre-spec trigger present (length, zone, structure). The answer stays
        plain text in full Ã¢â‚¬â€ the structural signal is calibration-only
        (REQ-14 AC3) and never fabricates a card."""
        k, bus = self._k(monkeypatch, "reference")
        text = (
            "# Findings\n\n"
            "| Item | Value |\n|---|---|\n| RAM | 32 GB |\n\n"
            "```sh\npython --version\n```\n\n"
            "- first point with a fair amount of accompanying detail text\n"
            "- second point with a fair amount of accompanying detail text\n"
            "1. third point with a fair amount of accompanying detail text\n\n"
        ) * 8  # ~1800 chars, every structural marker present
        assert len(text) >= 1500
        out = _ak.AgentKernel._process_structured_response(
            k, text, turn_id="t", conversation_id="c",
        )
        assert out == text.rstrip(), "a long plain answer was shortened"
        assert bus.events == [], (
            "length/zone/structure must NEVER trigger a card (REQ-2)"
        )
        assert k._last_render_emitted is False
