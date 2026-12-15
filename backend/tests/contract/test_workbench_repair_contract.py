"""CLM-11 Round 3 / T7.14: the repair loop.

T7.14 - the escalation hook, proven end to end. The REAL `AgentKernel._der_run_node`
(code mode) runs over a real Workbench worker and the real `_run_python_tool`; only the
router (it records the ROLE of each generate call) and the tool box are stand-ins. A step
with a brief and a check whose first scripts fail shows: two tool-model attempts, ONE
Brain call (the repair brief), a third tool-model attempt that passes. The Brain is never
called a second time (one escalation per node), and a node that keeps failing ends at
max_calls and goes to recovery.

T7.15 (the `repair_route` Oracle shadow question) was RETIRED 2026-11-29: the stated rule
(escalate at the 2nd failed check) decided every repair and still does; its tests went
with it, the rule's tests above stay.

The node module (WB_NODE_FILE) and the executor (WB_EXECUTOR_FILE) can be pointed at a
deliberately broken copy for the failure demonstrations; the workbench package through
WORKBENCH_PKG / WORKBENCH_PKG_PATH.
"""
import asyncio
import importlib
import importlib.util
import json
import logging
import os
import sys
import threading
import types
from types import SimpleNamespace

import pytest

from backend.tests.contract import _wb_common as common

client_mod = common.mod("client")


def _load(env, default):
    path = os.environ.get(env)
    if not path:
        return importlib.import_module(default)
    spec = importlib.util.spec_from_file_location("_broken_" + env.lower(), path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


def _node_module():
    return _load("WB_NODE_FILE", "backend.agent.kernel.der.node")


def _tool(name, req=()):
    props = {k: {"type": "string"} for k in req}
    return {"type": "function", "function": {"name": name, "description": name, "parameters": {
        "type": "object", "properties": props, "required": list(req)}}}


_TOOLS = [_tool("read_file", ("path",)), _tool("run_python", ("code",))]
_CHECK = "result == 42"
_SKELETON = "result = 42"
_BRIEF_TEXT = "The script never set result. Run the skeleton.\n```python\n" + _SKELETON + "\n```"


def _run_call(i, code):
    return {"id": f"c{i}", "type": "function", "function": {
        "name": "run_python", "arguments": json.dumps({"code": code, "purpose": f"attempt {i}"})}}


@pytest.fixture
def repair_node(monkeypatch):
    """A stub kernel whose REAL _der_run_node runs a code-mode node with a brief + check."""
    from backend.agent import tool_bridge
    from backend.agent.agent_kernel import AgentKernel
    from backend.agent.workbench import manager

    monkeypatch.setenv("IRIS_WORKBENCH", "1")
    ex_path = os.environ.get("WB_EXECUTOR_FILE")        # a deliberately broken run_node
    if ex_path:
        spec = importlib.util.spec_from_file_location("backend.agent.node_executor", ex_path)
        ex = importlib.util.module_from_spec(spec)
        monkeypatch.setitem(sys.modules, "backend.agent.node_executor", ex)   # before exec: dataclasses
        spec.loader.exec_module(ex)
    workdir = common.make_workdir()
    c = client_mod.WorkbenchClient(common.PYTHON, workdir)
    c.start()
    stub = SimpleNamespace(workbench_for=lambda conv, cwd: c, touch=lambda conv: None)
    monkeypatch.setattr(manager, "get_manager", lambda: stub)

    roles, prompts, scripts = [], [], []
    k = AgentKernel.__new__(AgentKernel)
    # The real kernel initialises this in __init__; run_node reads it for the
    # live context band. A bare __new__ stub must carry it too.
    k._context_window_overrides = {}
    k.conversation_id = "conv-wb-repair"
    k._tool_bridge = None
    k._der_turn_id = "turn-1"
    k._der_turn_active = True
    k._der_stop_requested = False
    k._der_card_hold = {"lock": threading.Lock(), "calls": 0, "released": False,
                        "turn": "turn-1", "queue": None, "plan": None}
    br = SimpleNamespace(_active_conversation_id={"sess": "conv-wb-repair"})

    class _Router:
        last_usage = None

        def generate(self, role, messages, **kw):
            roles.append(role)
            prompts.append(json.dumps(messages))
            if role == "reasoning":                 # the Brain: the repair brief
                return _BRIEF_TEXT, "", []
            n = roles.count("tool_execution")
            # tool_choice="none" (the closing call keeps its tool block, 2026-12-15): no call
            if kw.get("tools") is not None and kw.get("tool_choice") != "none" and n <= len(scripts):
                return "", "", [_run_call(n, scripts[n - 1])]
            return "Gave up.\nSTATUS: failed: check", "", []

        def resolve(self, role):
            # kernel/models.py reads `.model` for the context gauge; the real
            # resolved instance carries it.
            return SimpleNamespace(id=f"{role}-model", model=f"{role}-model")

    class _Box:
        def dispatch(self, decision, **kw):
            raw = asyncio.run(tool_bridge._run_python_tool(br, decision.params, "sess", ".")) \
                if decision.tool == "run_python" else {"success": True, "content": "ok"}
            return SimpleNamespace(result=raw, error="")

        def record_shadow_tool_choice(self, **kw):
            pass

        def record_tool_call(self, *a, **kw):
            pass

    k._router = _Router()
    k._get_tool_box = lambda: _Box()
    k._get_openai_tools = lambda: _TOOLS
    k._accrue_tokens = lambda *a, **kw: None
    k._der_tool_deadline = lambda name: 60.0
    k._format_tool_result_for_step = lambda raw, name: json.dumps(raw, default=str)[:400]
    mod = _node_module()
    k._der_run_node = types.MethodType(mod.DerNodeMixin._der_run_node, k)
    item = SimpleNamespace(description="Read the files and compute the result", objective_anchor="",
                           expected_output="", parent_description="", review_feedback="",
                           step_id="s1", node_calls=[], node_call_log=[],
                           check=_CHECK, inputs=["path: a.py"], outputs=["result: int"],
                           approach="set result", tools=[])
    k.item, k.scripts, k.roles, k.prompts = item, scripts, roles, prompts
    try:
        yield k
    finally:
        c.close()
        common.drop(workdir)


# --- T7.14 -----------------------------------------------------------------------
def test_two_failed_attempts_one_brain_call_a_third_attempt_that_passes(repair_node, caplog):
    k = repair_node
    k.scripts += ["result = 1", "result = 2", "exec(skeleton)"]
    with caplog.at_level(logging.INFO):
        _text, ok = k._der_run_node(k.item, "sess", "turn-1", [])
    assert ok is True
    # the roles in order: two tool-model attempts, ONE Brain call, the third attempt
    assert k.roles == ["tool_execution", "tool_execution", "reasoning", "tool_execution"]
    brain_prompt = k.prompts[2]
    assert "set result" in brain_prompt and "path: a.py" in brain_prompt      # the brief
    assert _CHECK in brain_prompt                                              # the check
    assert "result = 2" in brain_prompt                                        # the LAST code
    assert "check: failed" in brain_prompt                                     # the digest
    assert "result = 1" not in brain_prompt                                    # last, not first
    # the skeleton reached the namespace and the note reached attempt 3
    assert "REPAIR BRIEF" in k.prompts[3] and "skeleton" in k.prompts[3]
    assert "REPAIR BRIEF" not in k.prompts[1]                                  # not before attempt 2
    msgs = [r.getMessage() for r in caplog.records]
    assert "[workbench] conv=conv-wb-repair escalated to the Brain after 2 failed checks" in msgs


def test_the_brain_is_called_once_per_node_and_the_node_ends_at_max_calls(repair_node, caplog):
    k = repair_node
    k.scripts += [f"result = {i}" for i in range(10)]          # every attempt fails the check
    with caplog.at_level(logging.INFO):
        _text, ok = k._der_run_node(k.item, "sess", "turn-1", [])
    assert ok is False                                        # goes to DER recovery as before
    assert k.roles.count("reasoning") == 1                    # a 4th and 5th failure: no second call
    # max_calls (6) bound the node: six run_python attempts, then the node's own forced
    # closing STATUS call (tool_choice="none") - that one is not an attempt and runs no script
    assert k.roles.count("tool_execution") == 7
    assert k.roles[:4] == ["tool_execution", "tool_execution", "reasoning", "tool_execution"]
    assert sum("escalated to the Brain" in r.getMessage() for r in caplog.records) == 1
    assert [c["tool"] for c in k.item.node_call_log] == ["run_python"] * 6


def _run(k):
    k.roles.clear()
    return k._der_run_node(k.item, "sess", "turn-1", [])
