"""Helper strands: a step gives independent pieces to helpers and waits for their reports.

Owner model (2026-10-06, 2026-12-16): a thread is the whole, a strand is one line of work in it. A helper
is a strand of the SAME thread that reports to the strand that opened it, so a swarm never scatters loose
conversations: the strand map shows who works for whom, and each report is a message in the parent.
Fan-out and fold-back, like the DER loop one scale up. Each helper has its own kernel and context window,
works in the parent's project, and its own turn limits end it; a stop of the parent stops every helper.
"""
from __future__ import annotations

import asyncio
import logging
import uuid
from concurrent.futures import ThreadPoolExecutor, wait
from typing import Any, Dict, List

logger = logging.getLogger("helper_strands")

HELPERS_MAX = 4          # per call; each one is a whole turn on the same models
REPORT_MAX = 3000        # characters of one report in the step's result (its strand keeps all of it)
TASK_MARK = "[Helper task] "


def _broadcast(msg: Dict[str, Any]) -> None:
    """The helper's turn, live in its strand, for a window that has it open. Never raises."""
    try:
        from backend.main import get_iris_gateway

        gateway = get_iris_gateway()
        loop = getattr(gateway, "_main_loop", None)
        if loop is not None and loop.is_running():
            asyncio.run_coroutine_threadsafe(gateway._ws_manager.broadcast(msg), loop)
    except Exception as exc:  # noqa: BLE001 - the report does not depend on a window
        logger.debug("[helper] live view skipped: %r", exc)


def _run(strand: str, task: str, parent, parent_session: str) -> Dict[str, Any]:
    """One helper's turn, start to report."""
    from backend import conversation_store as cs
    from backend.agent.agent_kernel import get_agent_kernel
    from backend.agent.tool_bridge import bind_turn_session, reset_turn_session
    from backend.agent.turn_protocol import TurnEmitter
    from backend.workspace.projects import get_project_service

    turn_id, prompt = str(uuid.uuid4()), TASK_MARK + task
    turn = TurnEmitter(_broadcast, turn_id=turn_id, conversation_id=strand, author="@iris", prompt=prompt,
                       mode="developer")
    text, status, token = "", "error", None
    try:
        cs.add_message(strand, "user", prompt, turn_id=turn_id, source="helper_task")
        turn.start()
        bridge = parent._tool_bridge
        project = get_project_service().resolve_for_turn(strand, bridge._session_project_ids.get(parent_session))
        kernel = get_agent_kernel(strand, strand)
        kernel._tool_bridge = bridge
        kernel.active_project_id, kernel.active_project_name = project["id"], project.get("name")
        bridge.set_session_project(strand, project.get("path"), project["id"])
        workdir = bridge._session_workdirs.get(parent_session)
        if workdir:
            bridge.set_session_workdir(strand, workdir)
        else:
            bridge.bind_project_workdir(strand, project.get("path"))
        token = bind_turn_session(strand)
        text = kernel.process_text_message(prompt, session_id=strand, conversation_id=strand, turn_id=turn_id) or ""
        unfinished = getattr(kernel, "_incomplete_turn_id", None) == turn_id
        status = "ok" if text.strip() and not unfinished else "error"
    except Exception as exc:  # noqa: BLE001 - one helper never stops the others
        logger.warning("[helper][%s] failed: %r", strand, exc)
        text = f"The helper stopped: {type(exc).__name__}: {exc}"
    finally:
        if token is not None:
            reset_turn_session(token)
        turn.end(status, text=text, **({"error": text or "no reply"} if status != "ok" else {}))
    try:
        cs.add_message(strand, "assistant", text or "The helper gave no reply.", turn_id=turn_id, source="helper_task")
        cs.report_back(strand, text or "The helper gave no reply.")
    except Exception as exc:  # noqa: BLE001 - the step still gets the result below
        logger.warning("[helper][%s] report not stored: %r", strand, exc)
    return {"ok": status == "ok", "report": text[:REPORT_MAX] + (" ... (the rest is in its strand)"
                                                                 if len(text) > REPORT_MAX else "")}


def _stopped(parent, parent_session: str) -> bool:
    from backend.agent.steering import CHANNEL_STOP, get_steering_inbox

    return bool(getattr(parent, "_der_stop_requested", False)
                or get_steering_inbox().pending_channel(parent_session, CHANNEL_STOP))


def open_helpers(parent, params: Dict[str, Any]) -> Dict[str, Any]:
    """Open one strand per helper in the parent's thread, run them together, return their reports."""
    from backend import conversation_store as cs
    from backend.agent.steering import CHANNEL_STOP, get_steering_inbox

    conversation = str(getattr(parent, "conversation_id", "") or "")
    session = str(getattr(parent, "session_id", "") or conversation)
    wanted: List[Dict[str, str]] = []
    for h in params.get("helpers") or []:
        if isinstance(h, dict) and str(h.get("task") or "").strip():
            task = str(h["task"]).strip()
            wanted.append({"name": (str(h.get("name") or "").strip() or task)[:60], "task": task})
    if not wanted:
        return {"ok": False, "error": "helpers needs a list of {name, task}; a task is a complete instruction"}
    if len(wanted) > HELPERS_MAX:
        return {"ok": False, "error": f"at most {HELPERS_MAX} helpers in one call: join the small pieces"}
    me = cs.get_strand(conversation)
    if me is None:
        return {"ok": False, "error": "this conversation is not saved, so it can have no strands: do the work here"}
    if me.get("reports_to"):
        return {"ok": False, "error": "a helper cannot open helpers: do the work here"}
    root = cs.thread_root_of(conversation)
    for h in wanted:
        h["strand"] = cs.create_strand(root, h["name"], ["swarm"], reports_to=conversation)["id"]
    logger.info("[helper] conv=%s opened %s", conversation, [h["strand"] for h in wanted])
    parent._der_drawing = getattr(parent, "_der_drawing", 0) + 1      # helpers at work are turn progress
    try:
        with ThreadPoolExecutor(len(wanted), thread_name_prefix="helper") as pool:
            jobs = {h["strand"]: pool.submit(_run, h["strand"], h["task"], parent, session) for h in wanted}
            told = False
            while wait(jobs.values(), timeout=1.0).not_done:
                if not told and _stopped(parent, session):
                    told = True
                    for strand in jobs:
                        get_steering_inbox().push(CHANNEL_STOP, strand)
        rows = [{"strand": h["strand"], "name": h["name"], **jobs[h["strand"]].result()} for h in wanted]
    finally:
        from backend.agent.kernel.der.run import der_note_progress

        parent._der_drawing = max(0, parent._der_drawing - 1)
        der_note_progress(parent)
    failed = [r["name"] for r in rows if not r["ok"]]
    return {"ok": len(failed) < len(rows), "helpers": rows,
            **({"error": "no helper finished"} if len(failed) == len(rows) else {}),
            **({"not_finished": failed} if failed else {})}
