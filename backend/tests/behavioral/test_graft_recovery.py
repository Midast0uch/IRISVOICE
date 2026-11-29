"""Behavioral tests: graft recovery triage (REQ-11 AC11.3/AC11.4, T15).

AC11.3  the Brain plans every failure that the counters do not escalate: the
        triage returns DELEGATE. (The Oracle `recovery_strategy` consumer that
        used to be consulted first was RETIRED 2026-11-29; an engine is never
        consulted now - the tests below hand the box an engine that records
        every consult and assert it saw none.)
AC11.4  the same tool failing twice consecutively for one objective escalates
        instead of grafting a third identical attempt.
"""

from __future__ import annotations

from types import SimpleNamespace

from backend.agent.decision_engine import (
    CandidateScore,
    DecisionScore,
    EngineCounters,
)
from backend.agent.tool_decision import ToolDecisionBox


class _StrategyEngine:
    """Engine stub that would answer with a fixed strategy - and records every
    consult, so a test can assert it was never asked."""

    def __init__(self, chosen="retry_different_tool", confidence=0.95):
        self._chosen = chosen
        self._conf = confidence
        self.model_id = "strategy-stub"
        self.counters = EngineCounters()
        self.consumers: list = []

    def decide(self, consumer_id, options, frame):
        self.consumers.append(consumer_id)
        return DecisionScore(
            consumer_id=consumer_id, chosen=self._chosen, confidence=self._conf,
            distribution=tuple(
                CandidateScore(o, -0.1, 0.9 if o == self._chosen else 0.03)
                for o in options
            ),
            engine_latency_ms=2,
        )


class _BrainRouter:
    def __init__(self):
        self.calls = 0

    def generate(self, role, messages, **kw):
        self.calls += 1
        return ("", "", [])


def _box(engine):
    return ToolDecisionBox(
        router=_BrainRouter(),
        tool_bridge=SimpleNamespace(),
        get_available_tools=lambda: [],
        validate_tool_call=lambda t, p: (True, None),
        decision_engine=engine,
    )


class TestStrategyDelegatesToTheBrain:
    def test_a_first_failure_delegates_and_no_engine_is_consulted(self):
        """AC11.3: whatever an engine would say, the Brain plans the recovery."""
        for chosen, conf in [
            ("retry_different_tool", 0.95),
            ("DELEGATE", 0.99),
            ("decompose", 0.30),
            ("escalate", 0.91),
        ]:
            engine = _StrategyEngine(chosen, conf)
            box = _box(engine)
            out = box.recovery_strategy(
                failed_tool="crawler_query", error_snippet="upstream timeout",
                objective="OBJ-1",
            )
            assert out == {"strategy": "delegate", "confidence": 0.0,
                           "delegate": True}, (chosen, conf, out)
            assert engine.consumers == [], "the engine was consulted"
            assert box._router.calls == 0

    def test_engine_unavailable_degrades_to_the_brain(self):
        """No engine -> the Brain plans (the same answer)."""
        box = ToolDecisionBox(
            router=_BrainRouter(), tool_bridge=SimpleNamespace(),
            get_available_tools=lambda: [],
            validate_tool_call=lambda t, p: (True, None),
            decision_engine=None,
        )
        out = box.recovery_strategy(failed_tool="search", objective="OBJ-3")
        assert out["delegate"] is True


class TestDoubleFailureEscalates:
    def test_double_failure_escalates(self):
        """AC11.4: the second consecutive failure of the SAME tool escalates
        deterministically - no third identical graft, no model call spent."""
        engine = _StrategyEngine("retry_different_tool", 0.99)
        box = _box(engine)

        first = box.recovery_strategy(failed_tool="crawler_query",
                                      objective="OBJ-X")
        assert first["strategy"] == "delegate"  # first failure: the Brain plans

        second = box.recovery_strategy(failed_tool="crawler_query",
                                       objective="OBJ-X")
        assert second["strategy"] == "escalate"
        assert second["delegate"] is False

        # A DIFFERENT tool failing next is a fresh triage, not a repeat.
        third = box.recovery_strategy(failed_tool="search", objective="OBJ-X")
        assert third["strategy"] == "delegate"
        assert engine.consumers == []

    def test_double_failure_is_scoped_per_objective(self):
        """Two failures of the same tool under DIFFERENT objectives are not a
        consecutive pair."""
        engine = _StrategyEngine("retry_different_tool", 0.99)
        box = _box(engine)

        box.recovery_strategy(failed_tool="crawler_query", objective="OBJ-A")
        out = box.recovery_strategy(failed_tool="crawler_query", objective="OBJ-B")
        assert out["strategy"] == "delegate"
