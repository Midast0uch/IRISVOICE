"""Guard (2026-11-29 live gate, b01 conv-11498 / b03 conv-11500): a step whose model
writes "done" in the same answer as a browser click that MOVED the page does not close
on that answer. The "done" was written before the new page was seen; the page the step
asks about (a title, a version number) is only in the click's result, so the model gets
one more call to read it. A click that left the page unchanged still closes at once.

Before: the node closed "done in the tool answer: 1 call" after the click, and the reply
said the title / version was missing from the tool results (2 of 10 browser tasks).
"""

import json

from backend.agent.node_executor import NodeContext, run_node

TOOLS = [{"type": "function", "function": {"name": n, "parameters": {}}}
         for n in ("browser_observe", "browser_act")]


def _call(name, args, i=0):
    return {"id": f"c{i}", "type": "function",
            "function": {"name": name, "arguments": json.dumps(args)}}


def _act(changed):
    return {"success": True, "changed": changed, "url": "https://www.python.org/downloads/",
            "title": "Download Python",
            "content": 'click [3] "Downloads" done. Page: "Download Python" - '
                       "https://www.python.org/downloads/. "
                       + ("The page changed; call browser_observe again to renumber the elements."
                          if changed else "The page did not change.")}


def _run(script, results):
    seen, replies = [], list(script)

    def gen(role, messages, **k):
        seen.append([dict(m) for m in messages])
        text, calls = replies.pop(0)
        return text, "", calls

    seq = {name: list(v) for name, v in results.items()}
    executed = []

    def execute(name, params):
        executed.append(name)
        return seq[name].pop(0)

    ctx = NodeContext(generate=gen, execute=execute,
                      format_result=lambda n, r: r.get("content", ""), tools=TOOLS)
    r = run_node("Click 'Downloads' in the top menu and read the newest Python version",
                 ctx)
    return r, seen, executed


def test_a_click_that_moved_the_page_does_not_close_in_the_same_answer():
    script = [("Clicked Downloads.\nSTATUS: done",
               [_call("browser_act", {"action": "click", "element_id": 3}, 0)]),
              ("", [_call("browser_observe", {}, 1)]),
              ("The newest version is 3.15.2.\nSTATUS: done", [])]
    r, seen, executed = _run(script, {
        "browser_act": [_act(changed=True)],
        "browser_observe": [{"success": True, "content": 'Page: "Download Python"\n'
                                                         "Download Python 3.15.2"}],
    })
    assert r.success
    assert executed == ["browser_act", "browser_observe"]
    assert len(seen) == 3  # the model saw the click result before it closed
    assert "3.15.2" in r.summary


def test_a_click_that_left_the_page_unchanged_still_closes_at_once():
    script = [("Clicked.\nSTATUS: done",
               [_call("browser_act", {"action": "click", "element_id": 3}, 0)])]
    r, seen, executed = _run(script, {"browser_act": [_act(changed=False)]})
    assert r.success
    assert executed == ["browser_act"]
    assert len(seen) == 1  # no extra model call
