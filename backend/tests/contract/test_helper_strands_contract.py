"""Helper strands (owner 2026-10-06, 2026-12-16): "if a user wants to use subagents or a swarm, strands need to
be opened up in the main thread that is already being worked in".

Found 2026-12-16: a plan marked `spawn_children` ran nothing and the user got an empty answer; only the strand map
could open a helper. Pins the fan-out and fold-back: same thread, same project, reports in the parent, a stop
reaches every helper, and a helper never opens more.
"""
import importlib
import threading
import time
from types import SimpleNamespace

import pytest


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("IRIS_CONVERSATIONS_DB", str(tmp_path / "conversations.db"))
    import backend.conversation_store as cs

    importlib.reload(cs)
    from backend.agent import agent_kernel, helper_strands, steering
    from backend.agent.tool_bridge import AgentToolBridge
    from backend.workspace import projects as pj

    (tmp_path / "shop").mkdir()
    cfg = {"projects": [{"id": "shop", "name": "Shop", "path": str(tmp_path / "shop")}]}
    monkeypatch.setattr(pj, "_service", pj.ProjectService(lambda: cfg, cfg.update, cs.board_project_of, cs.bind_board_project))
    bridge = AgentToolBridge.__new__(AgentToolBridge)
    bridge.__init_bridge_state__()
    bridge._session_project_ids["ws"] = "shop"
    root = cs.create_conversation(title="Tea shop")["id"]
    parent = SimpleNamespace(conversation_id=root, session_id="ws", _tool_bridge=bridge, _der_stop_requested=False)
    monkeypatch.setattr(helper_strands, "_broadcast", lambda m: None)
    turns = {}

    def kernel(conversation_id, session_id=None):
        return SimpleNamespace(process_text_message=lambda text, **k: turns["run"](conversation_id, text))

    monkeypatch.setattr(agent_kernel, "get_agent_kernel", kernel)
    steering.get_steering_inbox().clear()
    yield SimpleNamespace(cs=cs, hs=helper_strands, root=root, parent=parent, bridge=bridge, turns=turns, steering=steering)
    steering.get_steering_inbox().clear()


def test_helpers_run_together_in_this_thread_and_report_to_the_strand_that_opened_them(env):
    both = threading.Barrier(2, timeout=10)          # passes only when the two run at the same time

    def run(conv, text):
        both.wait()
        assert env.bridge._session_project_ids[conv] == "shop", "a helper works in its parent's project"
        if "Menu" in text:
            raise RuntimeError("no model")
        return "Poster done: obj:p1"

    env.turns["run"] = run
    out = env.hs.open_helpers(env.parent, {"helpers": [{"name": "Poster", "task": "Make the Poster"},
                                                       {"name": "Menu", "task": "Make the Menu"}]})
    assert out["ok"] and out["not_finished"] == ["Menu"] and out["helpers"][0]["report"] == "Poster done: obj:p1"
    strands = [s for s in env.cs.list_strands(env.root) if s["id"] != env.root]
    assert {s["title"] for s in strands} == {"Poster", "Menu"}
    assert all(s["reports_to"] == env.root and s["tags"] == ["swarm"] for s in strands)
    assert all(env.cs.board_project_of(s["id"]) == "shop" for s in strands)
    told = [m["text"] for m in env.cs.get_conversation(env.root)["messages"]]
    assert len(told) == 2 and any("Poster done" in t for t in told) and any("no model" in t for t in told)


def test_a_stop_of_the_parent_stops_every_helper(env):
    def run(conv, text):
        for _ in range(100):
            if env.steering.get_steering_inbox().pending_channel(conv, env.steering.CHANNEL_STOP):
                return ""
            time.sleep(.1)
        return "never stopped"

    env.turns["run"] = run
    threading.Timer(.2, lambda: setattr(env.parent, "_der_stop_requested", True)).start()
    out = env.hs.open_helpers(env.parent, {"helpers": [{"task": "a"}, {"task": "b"}]})
    assert not out["ok"] and all("never" not in h["report"] for h in out["helpers"])


def test_a_helper_opens_no_helpers_and_bad_calls_open_nothing(env):
    env.turns["run"] = lambda conv, text: "x"
    helper = env.cs.create_strand(env.root, "h", reports_to=env.root)["id"]
    before = len(env.cs.list_strands(env.root))
    child = SimpleNamespace(**{**vars(env.parent), "conversation_id": helper})
    assert "cannot open helpers" in env.hs.open_helpers(child, {"helpers": [{"task": "a"}]})["error"]
    for bad in ({}, {"helpers": [{"name": "no task"}]}, {"helpers": [{"task": str(i)} for i in range(9)]}):
        assert not env.hs.open_helpers(env.parent, bad)["ok"]
    assert not env.hs.open_helpers(SimpleNamespace(conversation_id="gone", session_id="ws"), {"helpers": [{"task": "a"}]})["ok"]
    assert len(env.cs.list_strands(env.root)) == before


def test_only_a_request_for_helpers_takes_the_helper_step():
    from backend.agent.node_executor import workspace_output

    for task in ("Use two subagents: one makes the poster, one makes the menu page on the board.",
                 "Open helper strands for the research and the code.", "Do this with a swarm."):
        assert workspace_output("", (), task) == "helpers", task
    for task in ("[Helper task] Make the poster with helpers from the library.", "Add a helper function to utils.py",
                 "Write a page about bee swarms on the board.", "Fix the subagent label in the header."):
        assert workspace_output("", (), task) != "helpers", task


def test_a_plan_the_planner_marks_for_children_still_runs(monkeypatch):
    """iris-551 (2026-12-16): "Use two helpers ..." was planned as spawn_children, no engine ran it, and the
    user got "I wasn't able to put together an answer"."""
    import json

    from backend.tests.contract.test_planner_brief_fields_contract import _render

    for word in ("spawn_children", "delegate_external", "do_it_myself"):
        _prompt, plan = _render(monkeypatch, False, json.dumps({
            "strategy": word, "plan_title": "t", "reasoning": "r", "beats": [],
            "steps": [{"step_id": "s1", "step_number": 1, "description": "a", "depends_on": ["start"]}]}))
        assert plan.strategy == "do_it_myself" and len(plan.steps) == 1, word


def test_the_final_answer_is_written_from_every_helper_report():
    """iris-557 (2026-12-16): both helpers reported, the step's evidence window kept 523 of 2,417 characters,
    and the reply said "only one helper's summary came back"."""
    from backend.tests.contract import test_revision_loop_contract as rl

    reports = [{"strand": f"s{n}", "name": n, "ok": True, "report": "x" * 900 + f" address obj:{n}"} for n in ("one", "two")]
    step = SimpleNamespace(step_id="s1", description="Use two helpers", result="r", node_call_log=[
        {"tool": "helper_strands", "ok": True, "reports": reports}])
    kernel = rl._ReplyKernel(["Both helpers are done: the plates are obj:one and obj:two on the board."])
    rl._synthesize(kernel, [step], SimpleNamespace(items=[step], failed_ids=[]))
    text = " ".join(str(r["result"]) for r in kernel.seen[0])
    assert "obj:one" in text and "obj:two" in text
