"""Oracle Stage B (2026-10-05): ONE chokepoint decides whether a consumer may decide.

THE CONTRACT
  * `decision_engine.decides(consumer)` returns the calibrated threshold only when
    ALL four hold: the owner switched the consumer on (IRIS_DECISION_ENFORCE,
    DEFAULT EMPTY), its bar record says `enforced` on the active engine, a
    threshold was fitted for it on that engine, and the configuration is not
    stale. `enforced_consumers()` is the INTERSECTION, never a union.
  * Every deciding site asks it. With the default configuration NOTHING decides.
  * A consumer that does not decide keeps its rule / Brain answer AND its Oracle
    score runs OFF the reply path (the oracle_shadow lane), never on the calling
    thread. One that decides and is confident ACTS; below its calibrated
    threshold the existing path decides.

HOW THE FIXTURES WORK
  Every test points the bar record and the calibration file at tmp files (never
  the real ones) and fakes the engine identity, so the REAL chokepoint runs. The
  fixture touches only names that exist on the old code (env, BAR_PATH,
  CALIBRATION_PATH, `_current_backend_identity`) so a site test fails on the old
  code for the BEHAVIOUR it pins, not because a symbol is missing.

  The calibration map is the identity on [0.5, 1.0] (calibrated == raw), so a
  threshold of 0.70 admits a confidence of 0.75 and a threshold of 0.95 refuses
  0.85. 0.75 sits BELOW the old private taus (web_intent 0.8, depth_met 0.8) and
  0.85 sits ABOVE them: the pair separates "chokepoint decides" from "old code
  decided".
"""
from __future__ import annotations

import asyncio
import json
import logging
import threading
import types
from types import SimpleNamespace

import pytest

from backend.agent import consumer_bar as cb
from backend.agent import decision_engine as de
from backend.agent import explorer
from backend.agent import oracle_calibration as oc
from backend.agent import surface_shadow as ss
from backend.agent import tool_decision
from backend.agent.decision_engine import CONSUMER_TASKS
from backend.agent.decision_engine import (
    CandidateScore,
    DecisionScore,
    EngineCounters,
    Noul,
)
from backend.utils.durability_queue import lane

BACKEND = "test-engine-int8"
_KNOTS = [[0.5, 0.5], [1.0, 1.0]]


def _flush() -> None:
    assert lane("oracle_shadow").flush(10.0), "the oracle_shadow lane did not drain"


# --------------------------------------------------------------------------
# Fixtures
# --------------------------------------------------------------------------


class _Chokepoint:
    """Builds the four keys in tmp files. Default state: nothing decides."""

    def __init__(self, monkeypatch, tmp_path):
        self._mp = monkeypatch
        self._tmp = tmp_path
        self.asked: list = []
        self.stale = False
        monkeypatch.delenv("IRIS_DECISION_ENFORCE", raising=False)
        # The Oracle tab's owner switch is external configuration too. Keep the
        # fixture's default state empty instead of reading the owner's live file.
        monkeypatch.setattr(de, "_file_allow_list", lambda: frozenset())
        # Wave 5 (REQ-6): the SAMPLED rung is a second, bounded act channel
        # with its own gate (test_sampled_rung_contract.py). This fixture pins
        # the enforcement CHOKEPOINT, so sampling must not leak into it.
        monkeypatch.setenv("IRIS_ORACLE_SAMPLE", "0")
        # REQ-2 Wave 3: the identity function now takes (consumer_id,
        # candidate_cap); this fake answers for ANY consumer, so the tmp
        # record/calibration (keyed by BACKEND) keep pinning the chokepoint's
        # behaviour rather than the identity string's composition.
        monkeypatch.setattr(de, "_current_backend_identity", lambda *a, **k: BACKEND)
        monkeypatch.setattr(de, "_config_stale", lambda: self.stale, raising=False)
        monkeypatch.setattr(de, "_ENFORCEMENT_LOGGED", False, raising=False)
        self._write([], [], 0.70, BACKEND)
        # Spy on the chokepoint (wraps the real one; sites import it per call).
        real = getattr(de, "decides", None)
        if real is not None:
            def _spy(consumer_id):
                self.asked.append(consumer_id)
                return real(consumer_id)
            monkeypatch.setattr(de, "decides", _spy)

    def _write(self, earned, fitted, threshold, record_engine):
        bar = {
            c: {"consumer_id": c, "rows": 120, "precision": 0.95, "ece": 0.01,
                "status": "enforced", "gap": "",
                "config": {"backend_id": record_engine}}
            for c in earned
        }
        bar_path = self._tmp / "consumer_bar_record.json"
        bar_path.write_text(json.dumps(bar), encoding="utf-8")
        cal = {BACKEND: {c: {"knots": _KNOTS, "threshold": threshold} for c in fitted}}
        cal_path = self._tmp / "oracle_calibration.json"
        cal_path.write_text(json.dumps(cal), encoding="utf-8")
        self._mp.setattr(cb, "BAR_PATH", bar_path)
        self._mp.setattr(oc, "CALIBRATION_PATH", cal_path)
        oc._CACHE.clear()

    def enable(self, consumers, *, threshold=0.70, allow=None, earned=None,
               fitted=None, record_engine=BACKEND):
        """Switch consumers on; `allow`/`earned`/`fitted` default to all of them
        so a test can withhold exactly ONE key."""
        consumers = list(consumers)
        allow = consumers if allow is None else allow
        self._mp.setenv("IRIS_DECISION_ENFORCE", ",".join(allow))
        self._write(
            consumers if earned is None else earned,
            consumers if fitted is None else fitted,
            threshold, record_engine,
        )


@pytest.fixture(autouse=True)
def chokepoint(monkeypatch, tmp_path):
    cp = _Chokepoint(monkeypatch, tmp_path)
    yield cp
    _flush()


class _Eng:
    """Stand-in Oracle: records the thread of every scoring call."""

    model_id = BACKEND

    def __init__(self, p=0.75, chosen=None):
        self.p = p
        self.chosen = chosen
        self.calls: list = []
        self.counters = EngineCounters()
        # the REAL shadow() (lane + row), bound to this stand-in
        self.shadow = types.MethodType(de.DecisionEngine.shadow, self)

    def _note(self, consumer_id):
        self.calls.append((consumer_id, threading.current_thread()))

    def noul(self, consumer_id, statement, frame=None, *, true_label="yes",
             false_label="no"):
        self._note(consumer_id)
        return Noul(consumer_id=consumer_id, probability=self.p, engine_latency_ms=1)

    def decide(self, consumer_id, options, frame, instruction=None):
        self._note(consumer_id)
        options = list(options)
        chosen = self.chosen if self.chosen in options else options[0]
        rest = (1.0 - self.p) / max(len(options) - 1, 1)
        return DecisionScore(
            consumer_id=consumer_id, chosen=chosen, confidence=self.p,
            distribution=tuple(
                CandidateScore(o, -0.1, self.p if o == chosen else rest)
                for o in options),
            engine_latency_ms=1,
        )

    def fast_path_args(self, option, schema, frame):
        return de.ArgsResult(args={"query": frame.get("goal", "q")}, retried=False,
                             fast_path="goal_to_query")

    def generate_args(self, *a, **k):
        return de.ArgsResult(args=None, retried=False)

    def on_calling_thread(self):
        me = threading.current_thread()
        return [c for c, t in self.calls if t is me]

    def off_calling_thread(self):
        me = threading.current_thread()
        return [c for c, t in self.calls if t is not me]


@pytest.fixture
def install(monkeypatch):
    def _install(engine):
        monkeypatch.setattr(de, "get_decision_engine", lambda: engine)
        return engine

    return _install


# --------------------------------------------------------------------------
# 1. The chokepoint
# --------------------------------------------------------------------------


class TestChokepoint:
    # SUBJECT SWITCH (2026-10-10, stale-by-spec): these tests pin the
    # CHOKEPOINT mechanics, not the mode consumer; the subject was
    # `mode` until the owner removed that consumer, after which
    # _owner_allow_list() (which filters by the declared set) could
    # never allow-list it. `sufficient` is a surviving declared
    # consumer; no assertion is weakened by the switch.
    #
    # SUBJECT SWITCH (2026-11-29, stale-by-spec): `sufficient` and `done` were
    # retired (owner); `route_v2` and `web_intent` (both current, declared,
    # switchable consumers) stand in - `sufficient` -> `route_v2`, `done` ->
    # `web_intent` (and, in the intersection test, `web_intent` -> `tool_choice`
    # for the withheld one). Inputs only; no assertion is weakened.

    def test_default_configuration_decides_nothing(self, chokepoint):
        """Fails on the old code: IRIS_DECISION_ENFORCE defaulted to
        "tool_choice", so enforced_consumers() was {"tool_choice"} out of the
        box (and `decides` did not exist)."""
        assert de.enforced_consumers() == frozenset()
        for c in de.CONSUMERS:
            assert de.decides(c) is None, c
            assert de.oracle_acts(c, 1.0) is False, c

    def test_allow_listed_but_not_earned_does_not_decide(self, chokepoint):
        chokepoint.enable(["route_v2"], earned=[])
        assert de.decides("route_v2") is None
        assert de.enforced_consumers() == frozenset()

    def test_earned_but_not_allow_listed_does_not_decide(self, chokepoint):
        """Fails on the old code: a bar record alone enforced (union)."""
        chokepoint.enable(["route_v2"], allow=[])
        assert de.decides("route_v2") is None
        assert de.enforced_consumers() == frozenset()

    def test_allow_listed_earned_without_a_fitted_threshold_does_not_decide(self, chokepoint):
        chokepoint.enable(["route_v2"], fitted=[])
        assert de.decides("route_v2") is None

    def test_a_bar_earned_on_a_retired_engine_does_not_decide(self, chokepoint):
        chokepoint.enable(["route_v2"], record_engine="LFM2-350M-Extract")
        assert de.decides("route_v2") is None

    def test_all_four_keys_decide_with_the_calibrated_threshold(self, chokepoint):
        chokepoint.enable(["route_v2"], threshold=0.73)
        assert de.decides("route_v2") == pytest.approx(0.73)
        assert de.enforced_consumers() == frozenset({"route_v2"})

    def test_a_stale_configuration_decides_nothing(self, chokepoint):
        chokepoint.enable(["route_v2", "web_intent"])
        chokepoint.stale = True
        assert de.decides("route_v2") is None
        assert de.enforced_consumers() == frozenset()

    def test_enforced_consumers_is_the_intersection(self, chokepoint):
        chokepoint.enable(
            ["route_v2", "tool_choice", "web_intent", "depth_met"],
            allow=["route_v2", "tool_choice", "web_intent"],
            earned=["route_v2", "web_intent", "depth_met"],
            fitted=["route_v2", "web_intent", "tool_choice"],
        )
        assert de.enforced_consumers() == frozenset({"route_v2", "web_intent"})

    def test_oracle_acts_uses_the_calibrated_confidence(self, chokepoint):
        chokepoint.enable(["route_v2"], threshold=0.80)
        assert de.oracle_acts("route_v2", 0.85) is True
        assert de.oracle_acts("route_v2", 0.79) is False
        assert de.oracle_acts("web_intent", 0.99) is False  # not switched on

    def test_the_decision_is_logged_once_with_the_reason(self, chokepoint, caplog):
        chokepoint.enable(["route_v2", "web_intent"], earned=["route_v2"])
        with caplog.at_level(logging.INFO, logger="decision_engine"):
            for _ in range(4):
                de.decides("route_v2")
                de.decides("web_intent")
        lines = [r.getMessage() for r in caplog.records
                 if "enforcement:" in r.getMessage()]
        assert len(lines) == 1, lines
        assert "route_v2@" in lines[0] and "web_intent (not earned" in lines[0], lines[0]

    def test_a_silent_default_is_logged_too(self, chokepoint, caplog):
        with caplog.at_level(logging.INFO, logger="decision_engine"):
            de.decides("route_v2")
        assert any("IRIS_DECISION_ENFORCE is empty" in r.getMessage()
                   for r in caplog.records)

    def test_the_dead_consumers_are_gone(self):
        """on_track (no production caller since 2026-10-02) and has_gaps (no live
        site) are removed: they cannot be allow-listed, scored or registered."""
        for dead in ("on_track", "has_gaps"):
            assert dead not in de.CONSUMERS
            assert dead not in de.CONSUMER_JOBS
            assert dead not in getattr(ss, "SURFACE_CONSUMERS", {})
            assert dead not in oc.binary_consumers()


# --------------------------------------------------------------------------
# 2. Every deciding site: (a) not deciding, (b) deciding + confident,
#    (c) deciding + below its calibrated threshold
# --------------------------------------------------------------------------


def _drive_web_intent(eng):
    return explorer._is_web_intent(
        "please grab that article for me", engine=eng, turn_key=object())


def _drive_tool_choice(eng):
    brain = lambda prompt, **kw: SimpleNamespace(  # noqa: E731
        raw_text='{"kind": "reasoning", "tool": null, "params": {}, "rationale": "x"}')
    out = explorer.propose(
        "look into the cache layer", "", [{"name": "search", "parameters": {}}],
        brain, engine=eng)
    return out["kind"]


# consumer, driver, engine kwargs, value when the incumbent decides, value when
# the Oracle acts, does the Oracle still SCORE (off path) when it does not decide
SITES = {
    "web_intent": ("web_intent", _drive_web_intent, {}, False, True, True),
    # `needs_action` REMOVED from SITES (2026-11-10, owner): the consumer was
    # retired; the lexical rule decides alone (pinned below and in
    # test_six_consumers_retired_contract).
    # `sufficient` and `recovery_strategy` REMOVED from SITES (2026-11-29, owner):
    # both consumers were retired; the Brain's sufficiency bit and the failure
    # counters decide alone (pinned in test_prediction_consumers_retired_contract).
    # `mode` REMOVED from SITES (2026-10-10, owner): the consumer itself was
    # removed — its incumbent is the free keyword rule. STALE-BY-SPEC.
    # tool_choice: nothing is scored at all while it does not decide.
    "tool_choice": ("tool_choice", _drive_tool_choice, {"chosen": "search"},
                    "reasoning", "tool", False),
}


def _expected(site, which):
    _c, _d, _k, rule, oracle, _s = SITES[site]
    return oracle if which == "oracle" else rule


@pytest.mark.parametrize("site", sorted(SITES))
def test_not_deciding_keeps_the_incumbent_and_scores_off_the_calling_thread(
        site, chokepoint, install):
    """(a) Default configuration. Fails on the old code: web_intent decided at
    conf >= 0.8 unearned; recovery_strategy steered at conf >= 0.40; mode
    overwrote the keyword confidence; tool_choice's propose() committed the
    engine's pick; and the other consumers scored INLINE on the calling thread
    (measured reply-path Oracle time: median 3.8 s/turn)."""
    consumer, driver, kw, _r, _o, scored = SITES[site]
    eng = install(_Eng(p=0.85, **kw))
    out = driver(eng)
    assert out == _expected(site, "rule"), (site, out)
    assert eng.on_calling_thread() == [], (
        f"{site}: the Oracle was scored synchronously on the calling thread")
    _flush()
    if scored:
        assert consumer in eng.off_calling_thread(), (
            f"{site}: the calibration score was dropped, not moved to the lane")
    else:
        assert eng.calls == [], f"{site}: scored although it cannot decide"
    assert consumer in chokepoint.asked, f"{site}: never asked the chokepoint"


@pytest.mark.parametrize("site", sorted(SITES))
def test_deciding_and_confident_uses_the_oracle(site, chokepoint, install):
    """(b) Switched on, earned, fitted (threshold 0.70) and confident (0.75).
    Fails on the old code: nothing passed `enforced=`; web_intent's private tau
    was 0.8 (0.75 did not act); recovery_strategy / tool_choice acted without
    the chokepoint (the default-off tests above catch that half)."""
    consumer, driver, kw, _r, _o, _s = SITES[site]
    chokepoint.enable([consumer], threshold=0.70)
    eng = install(_Eng(p=0.75, **kw))
    out = driver(eng)
    assert out == _expected(site, "oracle"), (site, out)
    assert consumer in chokepoint.asked


@pytest.mark.parametrize("site", sorted(SITES))
def test_deciding_below_the_calibrated_threshold_keeps_the_incumbent(
        site, chokepoint, install):
    """(c) Switched on but 0.85 is below the fitted threshold 0.95: the existing
    path decides. Fails on the old code: web_intent acted at 0.85 >= 0.8,
    recovery_strategy at 0.85 >= 0.40, tool_choice at 0.85 >= its raw threshold,
    mode replaced the confidence; consumers that never acted on the old code
    (needs_action, sufficient) fail the
    chokepoint-was-asked assertion."""
    consumer, driver, kw, _r, _o, _s = SITES[site]
    chokepoint.enable([consumer], threshold=0.95)
    eng = install(_Eng(p=0.85, **kw))
    out = driver(eng)
    assert out == _expected(site, "rule"), (site, out)
    assert consumer in chokepoint.asked


def test_web_intent_is_scored_once_per_turn_and_goal(install):
    """Five kernel call sites ask the same goal twice a turn (measured 535 ms of
    Oracle time per turn). Fails on the old code: every call scored inline."""
    eng = install(_Eng(p=0.85))
    turn = object()
    for _ in range(3):
        explorer._is_web_intent("please grab that article for me",
                                engine=eng, turn_key=turn)
    explorer._is_web_intent("fetch the release notes for me",
                            engine=eng, turn_key=turn)
    _flush()
    assert len(eng.calls) == 2, eng.calls


# -- the `done` site (monitor_bool + `data["done"] = ...`) and the monitor_bool
# -- helper were REMOVED 2026-11-29 (owner): `done` and `sufficient` are retired;
# -- the Brain's bit decides alone (pinned in
# -- test_prediction_consumers_retired_contract).


def test_needs_action_with_a_lexical_true_is_never_scored(install):
    """The lexical rule can only be widened, so a True needs no Oracle call.
    Fails on the old code: it scored first and discarded the answer."""
    eng = install(_Eng(p=0.01))
    assert tool_decision._goal_needs_action("search for the latest merger news") is True
    _flush()
    assert eng.calls == []


# --------------------------------------------------------------------------
# 3. Narration: scored once per turn, off the loop thread; the gate never decides
# --------------------------------------------------------------------------


@pytest.fixture
def narration_spec_restored():
    had = CONSUMER_TASKS.get("narration")
    yield
    if had is None:
        CONSUMER_TASKS.pop("narration", None)
    else:
        CONSUMER_TASKS["narration"] = had


def _score_kernel(rows):
    from backend.agent.agent_kernel import AgentKernel

    k = AgentKernel.__new__(AgentKernel)
    k._shadow_row_sink = rows.append
    k._current_turn_id = "turn-1"
    return k



def test_the_narration_gate_never_decides_and_never_scores(
        install, narration_spec_restored, chokepoint):
    """The gate asked "speak"/"silent" on a constant frame; the calibration rows
    measure speak_all/speak_first_only/stay_silent. Chosen fix: narration NEVER
    decides at the gate - gate() refuses a menu that is not the registered labels
    and the two inline consults (narration.may_narrate, the gateway's
    _engine_permits_speech) are removed. Fails on the old code: both scored the
    Oracle inline and a confident enforced 'silent' suppressed speech."""
    from backend.agent import narration
    from backend.agent.decision_engine import ConsumerSpec, register_consumer_spec

    register_consumer_spec(ConsumerSpec(
        consumer_id="narration", task_name="narration", instruction="q",
        labels=("speak_all", "speak_first_only", "stay_silent")))
    chokepoint.enable(["narration"], threshold=0.50)
    eng = install(_Eng(p=0.99, chosen="silent"))

    assert de.gate("narration", ["speak", "silent"], {"kind": "progress"}) == (None, False)
    monkey_last = narration._narration_gate_last
    narration._narration_gate_last = 0.0
    try:
        assert narration.may_narrate() is True      # the timer admits
        assert narration.may_narrate() is False     # the timer refuses (18 s)
    finally:
        narration._narration_gate_last = monkey_last
    assert eng.calls == [], "the narration gate scored the Oracle"

    from backend.iris_gateway import IRISGateway

    assert not hasattr(IRISGateway, "_engine_permits_speech")


@pytest.fixture
def recovery_spec_restored():
    had = CONSUMER_TASKS.get("route_v2")
    yield
    if had is None:
        CONSUMER_TASKS.pop("route_v2", None)
    else:
        CONSUMER_TASKS["route_v2"] = had


def test_gate_acts_only_on_the_registered_question(
        install, recovery_spec_restored, chokepoint):
    """A matching menu may act, and only above the calibrated threshold.

    (2026-11-10: the example consumer was `narration`, retired; a switchable
    consumer with a fixed label set stands in - same gate, same assertions.
    2026-11-29: the stand-in `recovery_strategy` was retired in turn; `route_v2`
    takes its place - same assertions.)"""
    from backend.agent.decision_engine import ConsumerSpec, register_consumer_spec

    labels = ("retry_same", "decompose", "escalate")
    register_consumer_spec(ConsumerSpec(
        consumer_id="route_v2", task_name="route_v2",
        instruction="q", labels=labels))
    chokepoint.enable(["route_v2"], threshold=0.70)
    install(_Eng(p=0.80, chosen="escalate"))
    ds, enforced = de.gate("route_v2", list(labels), {})
    assert ds is not None and enforced is True
    install(_Eng(p=0.60, chosen="escalate"))
    ds, enforced = de.gate("route_v2", list(labels), {})
    assert ds is not None and enforced is False


# --------------------------------------------------------------------------
# 4. mode keeps the keyword confidence unless it decides
# --------------------------------------------------------------------------


# `mode` keeps the keyword confidence when not deciding — REMOVED 2026-10-10
# (owner): the `mode` Oracle consumer itself was removed (its incumbent is the
# free keyword rule, so enforcing it could never pay). The keyword classifier
# keeps its own confidence, full stop — there is no engine probability to
# refuse any more. STALE-BY-SPEC.
