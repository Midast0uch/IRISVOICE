"""Six more Oracle consumers are RETIRED, completely (owner, 2026-11-29).

done, sufficient, recovery_strategy, repair_route, page_relevance and
page_blocked are prediction-shaped shadow jobs: each asks the engine to guess
what an incumbent rule or the Brain already decides, and none earned its bar.
In every case the INCUMBENT decides and keeps deciding, byte for byte:

  done               the Brain's `done` bit (with the goal-contract push)
  sufficient         the Brain's sufficiency bit
  recovery_strategy  the failure counters: a double failure of one tool
                     escalates (no model call), everything else delegates
  repair_route       the stated rule: the 2nd failed check escalates, one Brain
                     repair brief per node
  page_relevance     every usable page is extracted
  page_blocked       every Tier-1 failure escalates to the browser

This pins that nothing half-remains - no registry entry, no job, no tier, no
bar, calibration or jobs record, no module, no consult at any former site -
while each incumbent still decides exactly as before. Modelled on
test_six_consumers_retired_contract.py (2026-11-10).
"""
import importlib
import inspect
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from backend.agent import consumer_bar as cb
from backend.agent import decision_engine as de
from backend.agent import tool_decision as td
from backend.agent.agent_kernel import AgentKernel

_RETIRED = ("done", "sufficient", "recovery_strategy", "repair_route",
            "page_relevance", "page_blocked")
# Jobs used ONLY by the six; each went with its consumers.
_RETIRED_JOBS = ("judge_goal", "judge_page", "inspect_page", "judge_repair")
# Modules that served only the six.
_RETIRED_MODULES = ("backend.agent.monitor_shadow", "backend.agent.page_shadow",
                    "backend.agent.repair_route_shadow",
                    "scripts.replay_page_relevance")
_REPO = Path(__file__).resolve().parents[3]

# Any of these in a former site's source is an Oracle consult.
_CONSULTS = ("decides(", "oracle_acts(", "sampled_consult_ok(", "sampled_row(",
             "register_declared(", "register_turn_pending(", ".shadow(",
             ".decide(", ".noul(", "monitor_shadow", "page_shadow",
             "repair_route_shadow", "monitor_bool", "sufficiency_gate",
             "submit_page_relevance", "submit_page_blocked", "note_extraction",
             "_shadow_triage", "_wb_repair_tracker", "RepairTracker")


@pytest.mark.parametrize("cid", _RETIRED)
def test_no_registry_still_names_it(cid):
    assert cid not in de.CONSUMERS
    assert cid not in de.CONSUMER_DECLARATIONS
    assert cid not in de.CONSUMER_JOBS
    assert cid not in de.NO_DECISION_SITE
    assert cid not in de.TIER_SAMPLABLE
    assert cid not in de.TIER_REFUSE_ONLY
    assert cid not in de.TIER_JOIN_ONLY
    assert cid not in cb.ACTING_ANSWER and cid not in cb.ACTING_ENFORCED


def test_their_jobs_went_with_them():
    for job in _RETIRED_JOBS:
        assert job not in de.ORACLE_JOBS, f"job {job} has no consumer left"
        assert job not in de.CONSUMER_JOBS.values()
    assert "route" in de.ORACLE_JOBS, "the route job stays (other consumers)"


def test_no_bar_calibration_or_jobs_record_names_them():
    bench = _REPO / "benchmarks"
    bar = json.loads((bench / "consumer_bar_record.json").read_text(encoding="utf-8"))
    cal = json.loads((bench / "oracle_calibration.json").read_text(encoding="utf-8"))
    jobs = json.loads((bench / "oracle_jobs.json").read_text(encoding="utf-8"))["jobs"]
    for cid in _RETIRED:
        assert cid not in bar
        for identity, consumers in cal.items():
            assert cid not in consumers, f"{identity} still calibrates {cid}"
        for name, rec in jobs.items():
            assert rec.get("consumer") != cid, f"oracle_jobs.json job {name} serves {cid}"
    for job in _RETIRED_JOBS + ("shape",):
        assert job not in jobs, f"oracle_jobs.json still records {job}"


@pytest.mark.parametrize("mod", _RETIRED_MODULES)
def test_the_modules_that_only_served_them_are_gone(mod):
    with pytest.raises(ImportError):
        importlib.import_module(mod)


def test_the_helpers_that_only_served_them_are_gone():
    from backend.agent.kernel.der import finalize, node
    from backend.crawler.capabilities import FetchOutcome

    assert not hasattr(td.ToolDecisionBox, "_shadow_triage")
    assert not hasattr(td.ToolDecisionBox, "_RECOVERY_STRATEGIES")
    assert not hasattr(finalize, "_monitor_statement")
    assert not hasattr(finalize, "_MONITOR_STATEMENT_CHARS")
    assert not hasattr(node, "_wb_repair_tracker")
    assert "observed_page" not in FetchOutcome.__dataclass_fields__
    assert "tracker" not in inspect.signature(node._wb_escalate).parameters
    assert "recovery_strategy" not in inspect.getsource(td.ToolDecisionBox.resolve)


def _sites():
    from backend.agent.kernel.der import node
    from backend.crawler.capabilities import FetchCrawlCapability
    from backend.crawler.orchestrator import CrawlOrchestrator

    return [
        (AgentKernel._der_plan_next_step, "done"),
        (AgentKernel._der_findings_sufficient, "sufficient"),
        (td.ToolDecisionBox.recovery_strategy, "recovery_strategy"),
        (node._wb_escalate, "repair_route"),
        (AgentKernel._der_run_node, "repair_route"),
        (CrawlOrchestrator._research_inner, "page_relevance"),
        (CrawlOrchestrator._notify_dashboard, "page_relevance"),
        (FetchCrawlCapability.fetch_one, "page_blocked"),
    ]


def test_no_former_site_consults_the_oracle():
    for site, cid in _sites():
        src = inspect.getsource(site)
        # (the bare string "done" is the Brain's own JSON key, so name the
        # consult forms, not the word)
        for named in (f'decides("{cid}")', f'oracle_acts("{cid}"',
                      f'consumer_id": "{cid}"', f'consumer_id="{cid}"'):
            assert named not in src, f"{site.__qualname__} still names {cid}"
        for call in _CONSULTS:
            assert call not in src, f"{site.__qualname__} still has {call}"


def test_no_site_in_the_kernel_tree_consults_a_retired_consumer():
    """The same check over the WHOLE kernel text (a moved or new call site)."""
    from backend.tests._kernel_source import kernel_source

    src = kernel_source(encoding="utf-8", errors="replace")
    for needle in ('decides("done")', 'decides("sufficient")',
                   'oracle_acts("done"', 'oracle_acts("sufficient"',
                   'monitor_bool("done"', "monitor_shadow", "page_shadow",
                   "repair_route_shadow", "_wb_rr"):
        assert needle not in src, f"the kernel still contains {needle}"


# ── each incumbent still decides ────────────────────────────────────────────

class _Raw:
    def __init__(self, text):
        self.raw_text = text


class _GateKernel:
    """Exactly what _der_findings_sufficient uses."""

    _smart_excerpt = staticmethod(AgentKernel._smart_excerpt)
    _der_findings_sufficient = AgentKernel._der_findings_sufficient

    def __init__(self, reply="", raises=False):
        self._reply, self._raises = reply, raises

    def infer(self, prompt, role=None, max_tokens=0, temperature=0.0):
        if self._raises:
            raise RuntimeError("provider down")
        return _Raw(self._reply)


@pytest.mark.parametrize("reply,expected", [
    ('{"sufficient": true, "missing": ""}', (True, "")),
    ('{"sufficient": false, "missing": "the launch dates"}', (False, "the launch dates")),
    ("no json at all", (False, "")),
])
def test_sufficient_the_brains_answer_decides(monkeypatch, reply, expected):
    """The Brain's (bool, missing) comes back untouched, and no engine is
    even looked up - whatever an Oracle would have said."""
    def _no_engine():
        raise AssertionError("the sufficiency gate consulted the engine")

    monkeypatch.setattr(de, "get_decision_engine", _no_engine)
    monkeypatch.setenv("IRIS_DECISION_ENFORCE", "sufficient")
    k = _GateKernel(reply)
    assert k._der_findings_sufficient("obj", [SimpleNamespace(result="findings " * 20)]) \
        == expected


def test_sufficient_a_failing_brain_is_not_sufficient():
    k = _GateKernel(raises=True)
    assert k._der_findings_sufficient("obj", [SimpleNamespace(result="findings " * 20)]) \
        == (False, "")


class _Engine:
    """Would answer anything - and records that it was asked."""

    model_id = "stub"

    def __init__(self):
        self.consumers = []

    def decide(self, consumer_id, options, frame, instruction=None):
        self.consumers.append(consumer_id)
        return de.DecisionScore(
            consumer_id=consumer_id, chosen=options[0], confidence=0.99,
            distribution=tuple(de.CandidateScore(o, -0.1, 0.5) for o in options),
            engine_latency_ms=1)


def _box(engine):
    class _Router:
        calls = 0

        def generate(self, *a, **k):
            _Router.calls += 1
            return ("", "", [])

    return td.ToolDecisionBox(
        router=_Router(), tool_bridge=SimpleNamespace(record_decision=lambda *a, **k: None),
        get_available_tools=lambda: [],
        validate_tool_call=lambda t, p: (True, None), decision_engine=engine)


def test_recovery_strategy_escalates_a_double_failure_without_a_model_call():
    engine = _Engine()
    box = _box(engine)
    first = box.recovery_strategy(failed_tool="crawler_query", objective="OBJ")
    second = box.recovery_strategy(failed_tool="crawler_query", objective="OBJ")
    assert first == {"strategy": "delegate", "confidence": 0.0, "delegate": True}
    assert second == {"strategy": "escalate", "confidence": 1.0, "delegate": False}
    assert engine.consumers == [], "the triage consulted the engine"
    assert type(box._router).calls == 0, "the triage spent a model call"


def test_recovery_strategy_otherwise_delegates():
    engine = _Engine()
    out = _box(engine).recovery_strategy(
        failed_tool="search", error_snippet="boom", objective="OBJ-2")
    assert out == {"strategy": "delegate", "confidence": 0.0, "delegate": True}
    assert engine.consumers == []


def test_repair_the_rule_fires_at_the_second_failed_check():
    """Source-structure pin (the end-to-end trace is T7.14 in
    test_workbench_repair_contract: two tool attempts, ONE Brain call, a
    third attempt). The executor escalates at the 2nd failed check, the node
    hands it ONE Brain repair call, and no tracker stands between them."""
    from backend.agent import node_executor
    from backend.agent.kernel.der import node

    ex_src = inspect.getsource(node_executor)
    assert "check_failures == 2 and ctx.on_check_failed is not None" in ex_src
    esc_src = inspect.getsource(node._wb_escalate)
    assert 'call_kind="wb_repair"' in esc_src and "kernel._router.generate(" in esc_src
    assert esc_src.count("_router.generate(") == 1, "more than one Brain repair call"
    run_src = inspect.getsource(AgentKernel._der_run_node)
    assert "on_check_failed=(_wb_escalate(" in run_src
    assert "on_check=" not in run_src, "a check observer is wired again"


def test_done_the_brains_bit_drives_the_goal_contract_push():
    """Source-structure pin: `data["done"]` is the Brain's own bit (never
    assigned from anywhere else) and a True one still goes through the
    goal-contract push before the turn may end."""
    src = inspect.getsource(AgentKernel._der_plan_next_step)
    assert 'data["done"] =' not in src, "something other than the Brain writes done"
    i = src.index('if data.get("done") is True:')
    push = src[i:]
    assert "_gc_push = AgentKernel._goal_contract_cover_step(self)" in push
    assert "if _gc_push is not None:" in push
    assert "self._goal_contract_bonus_pass()" in push
    assert push.index("_goal_contract_cover_step") < push.index("_goal_contract_bonus_pass")


def test_done_the_recovered_bit_of_a_prose_reply_still_drives_it():
    """The non-JSON fallback keeps the done bit pairable (it is the Brain's
    answer, recovered): the source still builds `data = {"done": ...}` from
    the reply text."""
    src = inspect.getsource(AgentKernel._der_plan_next_step)
    assert 'data = {"done": _bit_m.group(1).lower() in ("true", "yes")}' in src
