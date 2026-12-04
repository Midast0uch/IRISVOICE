"""Behavioral: websearch task completes end-to-end with the encoder ABSENT.

docs/specs/long-horizon-der-execution REQ-10 (AC1-AC4) — tasks.md T22 / T32.
This is the TOP-LEVEL ACCEPTANCE GATE for the REQ-10-REQ-18 extension:

    evidence gathered -> verification reached -> synthesis reached ->
    full synthesis in the bubble (NO card without `show`, see below) ->
    no re-gather loop

...with the encoder forcibly absent: ``_load_default_encoder`` returns
None AND the cached ``AgentKernel._VERIFIER`` class instance is cleared,
so ``_get_verifier()`` rebuilds on the foundation path alone (graded F1
token-overlap fallback, REQ-11). Nothing about the encoder is stubbed —
it is absent, exactly as on a machine with no Encoder-350M weights.

The drive is REAL end-to-end through the production success path:

  - ``_der_run_step_execution``   real node (run_node; every mode since
                                  2026-10-03, V10) -> real box dispatch ->
                                  real ``_capture_tool_result``
                                  provenance (sources/har_path persisted) ->
                                  real ``mark_external_tool`` reference zone
  - ``_verify_step_result``       real content-sufficiency for web tools
                                  (AC3 — encoder never consulted); real
                                  graded F1 fallback for non-web steps (AC4)
  - ``_der_finalize_step``        real success finalize -> mark_complete,
                                  no split (REQ-13 fold-forward guard)
  - ``_der_synthesize_success_outcome``  real REQ-12 success synthesis
  - ``_process_structured_response``     real show-presence surface routing
                                  (docs/specs/reply-surface-contract REQ-2)

NOTE (2026-09-21, reply-surface-contract T1): this drive used to END on an
auto-rendered prism card (length/zone heuristic, plain synthesis >= 300 chars
-> fabricated card with inherited sources). That behavior is DELETED — REQ-2
makes `show`-presence the sole card trigger; step 5 below now pins NO card
plus the full synthesis in the bubble. (The format question that used to
follow, ``_maybe_escalate_web_format``, is deleted: reply-surface audit Phase A.)

Only the I/O boundary the test cannot reach is stubbed: the router
(planner/proposer text), the tool bridge (crawl content), and the event
bus (observed instead of streamed).
"""

import json
import sqlite3
import time
import uuid
from types import SimpleNamespace

import pytest

from backend.agent.agent_kernel import AgentKernel
from backend.agent.der_loop import DirectorQueue, QueueItem

GOAL = "search the web for recent Python 3.13 features and summarize them"
EXPECTED = "recent Python 3.13 features"

CRAWL_SOURCES = [
    {"url": "https://docs.python.org/3/whatsnew/3.13.html",
     "title": "What's New In Python 3.13"},
    {"url": "https://peps.python.org/pep-0703/",
     "title": "PEP 703 - Making the Global Interpreter Lock Optional"},
]
CRAWL_HAR = "har://crawl-python313"

# Crawl-shaped tool-bridge result: content plus REQ-6 provenance fields the
# real capture path persists (sources / har_path) and the final card inherits.
CRAWL_RESULT = {
    "success": True,
    "content": (
        "Python 3.13 was released on October 7, 2024. It introduces an "
        "experimental JIT compiler, typed free-threading, and an improved "
        "interactive interpreter. The release also stabilizes the "
        "experimental GIL-free build (PEP 703) and adds incremental garbage "
        "collection improvements that significantly speed up Python "
        "applications on modern hardware."
    ),
    "urls": [s["url"] for s in CRAWL_SOURCES],
    "sources": CRAWL_SOURCES,
    "har_path": CRAWL_HAR,
}

SYNTHESIS = (
    "## Python 3.13 findings\n\n"
    "Python 3.13 (released October 7, 2024) introduces an experimental JIT "
    "compiler, typed free-threading, and an improved interactive interpreter "
    "— a major step toward faster, more concurrent Python. The release "
    "stabilizes the GIL-free build (PEP 703) and improves garbage collection "
    "incrementally, so existing workloads see meaningful speedups without "
    "code changes.\n\n"
    "Sources:\n"
    "- https://docs.python.org/3/whatsnew/3.13.html\n"
    "- https://peps.python.org/pep-0703/"
)


class _FakeMemoryInterface:
    """Enough of MemoryInterface's surface for the REAL capture/render path.

    ``episodic.db`` is a real SQLite connection, which is what
    ``DocumentDataStore.get_for`` and ``get_trajectory_recorder`` key on —
    so ``_capture_tool_result`` persists provenance to a REAL store and the
    recorder binds harmlessly to the in-memory connection. ``_mycelium`` is
    a bare box, so edge-scoring / Mycelium writes degrade to no-ops.
    """

    def __init__(self) -> None:
        self.episodic = SimpleNamespace(db=sqlite3.connect(":memory:"))
        self._mycelium = SimpleNamespace()
        self.session_id = "kernel-default-session"


def _force_encoder_absent(monkeypatch) -> None:
    """Make the encoder-absent path deterministic, regardless of whether
    Encoder-350M weights happen to be cached on this machine.

    The production ``SemanticVerifier`` is built lazily ONCE and cached on
    ``AgentKernel._VERIFIER`` — so we clear the cache as well as forcing
    ``_load_default_encoder`` to None, guaranteeing ``_get_verifier()``
    rebuilds on the foundation path (graded F1 fallback, tag "fallback").
    """
    monkeypatch.setattr(
        "backend.agent.verifier._load_default_encoder", lambda: None
    )
    monkeypatch.setattr(AgentKernel, "_VERIFIER", None)


# The node's final answer: its model summarizes what the crawl returned.
NODE_SUMMARY = (
    "Searched the web for recent Python 3.13 features. Python 3.13 (October "
    "2024) adds an experimental JIT compiler, free-threading without the GIL "
    "(PEP 703) and an improved interactive interpreter.\nSTATUS: done"
)


def _node_router():
    """Production router.generate returns (text, thinking, tool_calls). The
    tool-less web step runs as a node (owner 2026-10-03, V10: every mode):
    its model calls crawler_query once, then answers from the result."""
    def _generate(role, messages, **kw):
        if any(m.get("role") == "tool" for m in messages):
            return (NODE_SUMMARY, "", [])
        return ("", "", [{"id": "c0", "type": "function", "function": {
            "name": "crawler_query",
            "arguments": json.dumps({"query": "recent Python 3.13 features"})}}])
    return SimpleNamespace(generate=_generate)


class _CapturingBus:
    """Observes EventBus emits instead of streaming them to a real client."""

    def __init__(self) -> None:
        self.events = []

    def emit(self, event_type, data=None, turn_id=None, conversation_id=None):
        self.events.append(
            {
                "type": event_type,
                "data": data or {},
                "turn_id": turn_id,
                "conversation_id": conversation_id,
            }
        )


def _build_kernel(monkeypatch) -> AgentKernel:
    """AgentKernel with the I/O boundary stubbed (router/bridge/bus observed).

    Mirrors the smoke-test / terminate-loop harnesses: the kernel is built
    via ``__new__`` with only the attributes the DER methods touch.
    """
    k = AgentKernel.__new__(AgentKernel)
    k._memory_interface = _FakeMemoryInterface()
    k._tool_bridge = SimpleNamespace()
    k._reviewer = None
    k._mcm_orch = None
    k._der_task_class = "full"
    k._der_completed_tools = []
    k._der_work_units = 0
    k._der_crawl_attempts = {}
    k.conversation_id = f"conv_{uuid.uuid4().hex[:8]}"
    k.session_id = f"sess_{uuid.uuid4().hex[:8]}"
    k._personality = None
    k._caducean_modulate_temperature = lambda base, sid: base
    k._get_failure_warnings = lambda text: "None"
    k._build_planning_prompt = lambda **kw: "PLAN PROMPT"
    k.resolve_context_window = lambda: 30000
    k.infer = lambda *a, **kw: "reason"  # type: ignore[method-assign]
    k._router = _node_router()

    # Registry seams so the real ToolDecisionBox can validate the proposal.
    import backend.agent.tool_registry as tr

    monkeypatch.setattr(
        "backend.agent.tool_registry.capability_allowed", lambda _spec: True
    )
    monkeypatch.setattr(
        tr, "validate_tool_call",
        lambda tool, params: (
            (True, None)
            if tool in ("crawler_query", "get_rendered_documents")
            else (False, "unknown tool")
        ),
    )

    # Real tool-bridge contract: async execute_tool returning crawl content.
    async def _execute_tool(tool_name=None, params=None, **kw):
        assert tool_name == "crawler_query", f"unexpected tool {tool_name!r}"
        return dict(CRAWL_RESULT)

    # The node's menu comes from the bridge's tool list (production shape).
    def _available():
        return [{"name": "crawler_query", "description": "crawl the web",
                 "parameters": {"query": {"type": "string"}}}]

    k._tool_bridge = SimpleNamespace(
        execute_tool=_execute_tool, get_available_tools=_available)
    return k


def _single_websearch_plan_and_queue(k: AgentKernel):
    """One-step websearch DER plan + queue, built exactly like
    ``_execute_plan_der`` builds its execution queue (goals only; the
    resolver picks the tool)."""
    step = SimpleNamespace(
        step_id="s1",
        step_number=1,
        description=GOAL,
        objective_anchor=GOAL,
        depth_layer=0,
        expected_output=EXPECTED,
        tool=None,
        params={},
        critical=False,
    )
    plan = SimpleNamespace(
        original_task=GOAL,
        plan_title="python-3.13-websearch",
        strategy="websearch",
        steps=[step],
    )
    item = QueueItem(
        step_id=step.step_id,
        step_number=step.step_number,
        description=step.description,
        objective_anchor=plan.original_task,
        depth_layer=0,
        expected_output=step.expected_output,
        tool=step.tool,
        params=step.params,
        critical=step.critical,
    )
    queue = DirectorQueue(objective=GOAL)
    queue.add_item(item)
    return plan, item, queue


class TestWebsearchCompletesWithoutEncoder:
    """The top-level acceptance gate: a websearch task completes end to end
    with the encoder absent."""

    def test_websearch_full_task_without_encoder(self, monkeypatch):
        from backend.agent.event_bus import IRISStreamEvent

        _force_encoder_absent(monkeypatch)
        k = _build_kernel(monkeypatch)
        bus = _CapturingBus()
        monkeypatch.setattr(
            "backend.agent.event_bus.get_event_bus", lambda: bus
        )

        plan, item, queue = _single_websearch_plan_and_queue(k)
        ctx = SimpleNamespace()

        # ── 1. EXECUTE: the node calls the web tool, real dispatch ──
        step_result, step_success = k._der_run_step_execution(
            item, ctx, k.session_id, "turn-1", plan
        )
        # Evidence gathered: the node called the gather tool and it ran.
        # (Was `item.tool == "crawler_query"` - the retired one-tool path.)
        from backend.agent.agent_kernel import _step_tool

        assert [c["tool"] for c in item.node_call_log] == ["crawler_query"], (
            "the websearch node must call a gather tool"
        )
        assert _step_tool(item) == "crawler_query"
        assert step_success is True
        assert "Python 3.13" in step_result
        # Exactly ONE crawl committed to this task so far (no re-gather).
        assert len(k._der_crawl_attempts.get(k.conversation_id, set())) == 1
        # Real provenance path ran: the crawl doc row exists. (It used to be
        # found through `_pending_web_doc_id`, the pointer the deleted web-format
        # question read; the row is now found in the store by its sources.)
        _store = k._get_document_store()
        _rows = [
            r for r in (
                _store.list_for_conversation(k.conversation_id, metadata_only=False)
                if _store is not None else []
            )
            if r.get("sources") == CRAWL_SOURCES
        ]
        assert len(_rows) == 1, "the crawl must leave exactly one stored document"
        _row = _rows[0]
        assert _row.get("har_path") == CRAWL_HAR
        # The turn is flagged reference (web sources touched) — REAL method.
        assert k._pacman_zone_for_turn() == "reference"
        # REQ-6 AC4: the intermediate crawl was persisted WITHOUT a card.
        _renders = [
            e for e in bus.events
            if e["type"] == IRISStreamEvent.DOCUMENT_RENDER
        ]
        assert len(_renders) == 0, "no card emitted per-commit (REQ-6 AC4)"

        # ── 2. VERIFY (encoder absent) ──────────────────────────────────
        # REQ-10 AC3: a web tool verifies by CONTENT SUFFICIENCY — the
        # encoder is never consulted for the gather step.
        verified = k._verify_step_result(
            item.description, item.expected_output, step_result,
            tool=_step_tool(item), success=step_success,
        )
        assert verified == "VERIFIED"
        # And the verifier itself is on the foundation path (tag "fallback").
        _frac, _tag = k._get_verifier().verified_fraction(
            EXPECTED, step_result
        )
        assert _tag == "fallback"

        # ── 3. FINALIZE: real success finalize — mark_complete, no split ──
        k._der_finalize_step(
            item, step_result, True, [(item, step_result)], [item],
            0, 30000, k.session_id, "turn-1", "execute", False, None,
            plan, ctx, queue, None,
        )
        assert "s1" in queue.completed_ids, "VERIFIED step marks complete"
        assert not any(c.is_subloop for c in queue.items), (
            "VERIFIED must not split — no re-gather children (REQ-13)"
        )
        assert len(queue.items) == 1, "task terminates after one gather"

        # ── 4. SYNTHESIS: real REQ-12 success path reached ──────────────
        # The reasoning provider is stubbed (it is NOT the encoder — REQ-12
        # wiring is pinned end-to-end in test_der_success_synthesizes). The
        # synthesis consumes the SAME evidence the pipeline gathered.
        def _stub_synthesize_response(task, step_results):
            return SYNTHESIS

        k._synthesize_response = _stub_synthesize_response  # type: ignore[method-assign]
        synth = k._der_synthesize_success_outcome(
            plan, [item], queue, k.session_id
        )
        assert synth and len(synth) >= 300, "synthesis reached (REQ-12)"
        assert "Python 3.13" in synth
        assert synth != step_result, "synthesized, not raw concatenation"

        # ── 5. SURFACE: plain synthesis renders NO card (REQ-2, successor) ──
        # `show`-presence is the sole card trigger (docs/specs/reply-surface-contract
        # REQ-2 / REQ-14 AC3). A >= 300-char plain synthesis with no `show`
        # payload emits NO DOCUMENT_RENDER and lands FULL in the bubble. (This
        # step formerly pinned the deleted length/zone auto-render: one prism
        # card inheriting CRAWL_SOURCES/CRAWL_HAR. Sources/har_path remain
        # persisted on the captured web document; format escalation is the
        # downstream QuestionCard path, not driven here.)
        returned = k._process_structured_response(
            synth, turn_id="turn-1", conversation_id=k.conversation_id
        )
        _renders = [
            e for e in bus.events
            if e["type"] == IRISStreamEvent.DOCUMENT_RENDER
        ]
        assert _renders == [], (
            "no prism card without a `show` payload (reply-surface-contract REQ-2)"
        )
        assert returned == synth, "full synthesis text returned to the bubble"

        # ── 6. T32 RIPPLE: record latency, scorer-tag distribution, and
        #    whether any re-gather loop occurred (REQ-18 trace substrate) ──
        # The gate is asserted above; the MEASUREMENTS the acceptance gate
        # must record (tasks.md T32) are captured here so every run leaves
        # evidence, not just a green/fail verdict.
        from backend.agent.der_trace import get_der_trace, clear_traces

        clear_traces()
        _t0 = time.monotonic()

        # The web step verifies by CONTENT SUFFICIENCY (AC3 — encoder never
        # consulted), so the graded F1 fallback tag is recorded by exercising
        # the NON-web verify path explicitly (REQ-10 AC4): encoder absent ->
        # scorer_tag is ALWAYS "fallback".
        k._verify_step_result(
            "summarize the findings",
            EXPECTED,
            step_result,
            tool="summarize",  # non-web tool -> graded F1 fallback path
            success=True,
        )
        _trace = get_der_trace(k._der_trace_task_id())
        _verify = _trace.entries("verify")
        _tags = {e.get("scorer_tag") for e in _verify}

        _latency_ms = (time.monotonic() - _t0) * 1000
        _re_gathered = len(k._der_crawl_attempts.get(k.conversation_id, set())) > 1

        # Persist the measurements to the REQ-18 trace (bounded, redacted,
        # off the critical path) so the acceptance record is inspectable.
        _trace.record(
            "acceptance",
            gate="T32_encoder_absent",
            latency_ms=round(_latency_ms, 2),
            scorer_tags=sorted(_tags),
            re_gather_loop=_re_gathered,
            verified_label="VERIFIED",
        )
        _acc = _trace.entries("acceptance")[-1]
        assert _acc["gate"] == "T32_encoder_absent"
        assert "fallback" in _acc["scorer_tags"], (
            "encoder absent -> foundation scorer tag recorded"
        )
        assert _acc["re_gather_loop"] is False, (
            "no re-gather loop occurred (recorded)"
        )
        assert _acc["latency_ms"] >= 0

    def test_non_web_step_uses_graded_fallback_without_encoder(self, monkeypatch):
        """REQ-10 AC4 + REQ-11: with the encoder absent, a NON-web-content
        step's assertion match uses the graded F1 fallback — exact-
        containment failure alone never forces a split on a substantial
        answer. (The OLD binary substring scorer returned exactly 0.0 for
        this paraphrase, driving the 'failure' band and re-gather splits.)"""
        _force_encoder_absent(monkeypatch)
        k = AgentKernel.__new__(AgentKernel)
        k._memory_interface = None

        frac, tag = k._get_verifier().verified_fraction(
            "Python 3.13 adds a JIT compiler",
            "Python 3.13 includes a JIT compiler and typed free-threading",
        )
        assert tag == "fallback", "encoder absent -> foundation scorer"
        assert 0.3 <= frac < 1.0, (
            "graded F1 overlap, NOT the legacy binary 0.0/1.0"
        )

        # Substantial paraphrase -> honest terminal label, never a FAILED
        # split solely because the exact assertion text is absent.
        verified = k._verify_step_result(
            "summarize the findings",
            "Python 3.13 adds a JIT compiler",
            (
                "Python 3.13 includes a JIT compiler and typed free-threading. "
                "The improved interpreter makes startup faster and the new "
                "incremental garbage collector reduces pause times for large "
                "applications. Existing code runs unchanged."
            ) * 3,
            tool="summarize", success=True,
        )
        assert verified in ("VERIFIED", "UNVERIFIED"), (
            "substantial result folds forward — never FAILED by exact "
            "containment alone (REQ-10 AC4 / REQ-13)"
        )

    def test_fresh_query_beyond_budget_vetoed(self, monkeypatch):
        """No re-gather loop at the DECISION layer: the real ToolDecisionBox
        vetoes a fresh distinct web query once the per-task gather budget is
        saturated (REQ-3 AC3 — budget_exhausted -> REASON, no tool)."""
        from backend.agent.der_execution_ledger import make_action_key
        from backend.agent.tool_decision import DecisionKind

        _force_encoder_absent(monkeypatch)
        k = _build_kernel(monkeypatch)
        box = k._get_tool_box()
        # Budget saturated: 3 distinct queries already committed.
        k._der_crawl_attempts[k.conversation_id] = {
            make_action_key(g)
            for g in ("search topic a", "search topic b", "search topic c")
        }
        d = box.resolve(
            {"description": "search the web for more details on the findings"},
            {},
            session_id=k.session_id,
            conversation_id=k.conversation_id,
        )
        assert d.kind == DecisionKind.REASON
        assert d.tool is None
        assert d.rationale == "budget_exhausted"
