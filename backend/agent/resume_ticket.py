"""Resume tickets - the agent continues its task after a restart (self-heal step 2, owner 2026-12-02: "the agent
continues at all times"; design docs/plans/2026-12-02-self-heal-keeper-design.md section 6).

A user turn writes a ticket when it starts (TurnEmitter with notify_end) and removes it when it ends - ANY end: done,
failed or cancelled. A ticket that survives means the backend died mid-turn (a crash, a hang the keeper restarted,
an update). At the next start ``resume_all`` puts ONE turn into that conversation: why IRIS restarted (the keeper's
last_exit.json), what was asked, and "check what is already done, then finish" - so a send is not repeated.

Bounded: at most MAX_TICKETS live tickets, a ticket older than MAX_AGE_S is dropped, and a task resumed
MAX_RESUMES times without finishing is not resumed again (a task that kills the backend every time would loop
forever) - the owner gets a notification instead. The file is tiny and written in place (os.replace) at turn start
and end: it must be on disk BEFORE a crash, so it is not on a lane.
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import threading
import time
import uuid
from pathlib import Path
from typing import Any, Dict, List

logger = logging.getLogger("resume_ticket")

MAX_TICKETS = 10
MAX_AGE_S = 6 * 3600
MAX_RESUMES = 3
START_DELAY_S = 20.0   # let the models and the connections come up first
RESUME_MARK = re.compile(r"^\[IRIS restarted - resume (\d+)\]")
_lock = threading.Lock()
# Only real TurnEmitter tickets participate. A user-supplied resume prefix
# cannot select a snapshot or activate the recovery path.
_active = set()
_recovering = {}


def keeper_dir() -> Path:
    env = os.environ.get("IRIS_KEEPER_DIR")
    if env:
        return Path(env)
    return Path(r"D:\IRIS\keeper") if Path(r"D:\IRIS").is_dir() else Path(__file__).resolve().parents[2] / "data" / "keeper"


def _path() -> Path:
    return keeper_dir() / "resume.json"


def _load() -> Dict[str, Dict[str, Any]]:
    try:
        data = json.loads(_path().read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as exc:
        logger.warning("[resume] tickets unreadable (%r): starting empty", exc)
        return {}


def _save(tickets: Dict[str, Dict[str, Any]]) -> None:
    p = _path()
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(tickets, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, p)


def write(turn_id: str, conversation_id: str, prompt: str) -> None:
    """A user turn started. Never raises (a ticket never blocks a turn)."""
    try:
        if not (prompt or "").strip() or not conversation_id:
            return
        m = RESUME_MARK.match(prompt.strip())
        resumes = int(m.group(1)) if m else 0
        original = _original(prompt) if m else prompt
        with _lock:
            t = _load()
            t[str(turn_id)] = {"conversation_id": str(conversation_id), "prompt": original[:2000],
                               "resumes": resumes, "at": time.time()}
            while len(t) > MAX_TICKETS:
                t.pop(min(t, key=lambda k: t[k].get("at", 0)))
            _save(t)
            _active.intersection_update(t)
            _active.add(str(turn_id))
    except Exception as exc:  # noqa: BLE001
        logger.warning("[resume][%s] ticket not written: %r", turn_id, exc)


def clear(turn_id: str) -> None:
    """The turn ended (any status). Never raises."""
    try:
        with _lock:
            _active.discard(str(turn_id))
            _recovering.pop(str(turn_id), None)
            t = _load()
            if t.pop(str(turn_id), None) is not None:
                _save(t)
    except Exception as exc:  # noqa: BLE001
        logger.warning("[resume][%s] ticket not cleared: %r", turn_id, exc)


def checkpoint(turn, conversation, binding, queue, inflight):
    """A dispatch fence on the DER worker. Save goals, never executable calls or permissions."""
    if turn not in _active:
        return
    try:
        hidden = {sid for kids in queue.split_pending.values() for sid in kids}
        rows = []
        for op in queue.items:
            sid = op.step_id
            if (sid in hidden or getattr(op, "_folded_into", "") or getattr(op, "_node_cancelled", "")
                    or getattr(op, "_race_lost", "") or str(op.result or "").startswith("[SUPERSEDED:")):
                continue
            status = ("failed" if sid in queue.failed_ids else "vetoed" if sid in queue.vetoed_ids
                      else "settled" if sid in queue.completed_ids else
                      "interrupted" if sid in inflight or sid in queue.split_pending else "pending")
            row = dict(id=sid, goal=op.description, after=list(op.depends_on),
                       order=list(op.soft_depends_on), critical=op.critical, status=status,
                       expected=op.expected_output, inputs=op.inputs, outputs=op.outputs,
                       approach=op.approach, tools=op.tools)
            for key in ("_origin_kind", "_part_spec", "_part_output", "_part_tools", "_part_check", "_cover_fact"):
                if hasattr(op, key):
                    row[key] = getattr(op, key)
            row["effects"] = [c["slip"] for c in (getattr(op, "node_call_log", None) or ())
                              if isinstance(c, dict) and c.get("slip")][-5:] or getattr(op, "_recovered_slips", [])
            row["note"] = getattr(op, "_clm_note", "")
            focus = getattr(op, "_working_note", "")
            if focus:
                row["working_note"] = focus
            if status == "settled":
                row["result"] = str(op.result or "")[:400]
            # A parallel checkpoint may see a note before this operation
            # settles. Its inputs can invalidate the note, never authorize work.
            if status == "settled" or focus:
                if hasattr(op, "_recovered_inputs"):
                    row["files"], row["plates"] = op._recovered_inputs
                else:
                    row["files"] = {**(getattr(op, "_workbench_reads", None) or {}),
                                    **(getattr(op, "_file_observations", None) or {})}
                    plates = getattr(op, "_board_observations", None) or {}
                    if status != "settled":
                        plates = plates.copy()
                    row["plates"] = [[p, oid, stamp] for (p, oid), stamp in
                                     plates.items()]
                    prior = getattr(op, "_recovered_focus", None)
                    if prior and focus == prior[0] and not row["files"] and not row["plates"]:
                        row["files"], row["plates"] = prior[1:]
            rows.append(row)
        graph = dict(task=queue.objective, binding=list(binding), rows=rows, delivery=queue.delivery_part,
                     origin=_recovering.get(turn, {}).get("graph", {}).get("origin", turn))
        if len(json.dumps(graph)) > 512_000:
            raise ValueError("recovery graph too large")
        with _lock:
            t = _load()
            if t.get(turn, {}).get("conversation_id") != conversation:
                return
            t[turn].update(graph=graph, at=time.time())
            _save(t)
    except Exception as exc:
        logger.warning("[resume][%s] checkpoint unavailable: %r", turn, exc)


def fence_effect(turn, step, name, params, *, mutating=True):
    """Remember the request fingerprint before dispatch. A crash gives no evidence of success."""
    if turn not in _active:
        return True
    from backend.agent.tool_decision import _make_idempotency_key

    params = params or {}
    if name in ("run_python", "run_python_pair"):
        params = {k: v for k, v in params.items() if not k.startswith("_wb_")}
    key = _make_idempotency_key("", name, params)
    target = ""
    if mutating:
        oid = params.get("object_id")
        path = params.get("path") or params.get("file_path")
        if isinstance(oid, str) and oid:
            target = _make_idempotency_key("", "plate", oid.removeprefix("obj:"))
        elif isinstance(path, str) and path:
            target = _make_idempotency_key("", "file", os.path.normcase(os.path.normpath(path)))
    with _lock:
        recovered = _recovering.get(turn)
        if recovered and mutating:
            # Different arguments can repeat the same interrupted write. An
            # unaddressed legacy effect only identifies the operation type.
            if any((target == address if target and address else name == tool)
                   for tool, address in recovered["unresolved"]):
                return False
        if recovered and key in recovered["prior_effects"]:
            # The same request may be a new verification on a distinct node.
            # Unknown outcomes and repeated mutations stay fenced across nodes.
            previous = recovered["effects"][key][0]
            if (name != "run_command" or previous == step or previous not in recovered["checked"]
                    or step == recovered.get("repeated", {}).get(key)):
                return False
        try:
            t = _load()
            if turn not in t:
                return False
            effects = t[turn].setdefault("effects", {})
            if key not in effects or effects[key][0] != step:
                if len(effects) >= 2048:
                    return False
                effects[key] = [step, name]
                if mutating:
                    t[turn].setdefault("targets", {})[key] = target
                _save(t)
                if recovered and key in recovered["prior_effects"]:
                    recovered.setdefault("repeated", {})[key] = step
            return True
        except Exception as exc:
            logger.warning("[resume][%s] effect fence unavailable: %r", turn, exc)
            return False


def recovered_plan(turn, conversation):
    """Re-enter ordinary DER with operation identities intact and a fresh contract."""
    tk = _recovering.get(turn)
    if not tk or tk["conversation_id"] != conversation:
        return None
    from backend.core_models import ExecutionPlan, PlanStep

    graph = tk["graph"]
    if not graph["rows"]:
        return None
    steps = [PlanStep(r["id"], i, r["goal"], depends_on=r["after"], critical=r["critical"],
                      expected_output=r["expected"], inputs=r["inputs"], outputs=r["outputs"],
                      approach=r["approach"], tools=r["tools"])
             for i, r in enumerate(graph["rows"], 1)]
    plan = ExecutionPlan(turn, graph["task"], "do_it_myself", "", steps, plan_title="Resume interrupted work")
    plan._recovery = graph
    return plan


def restore_queue(graph, queue, turn=None):
    """Restore scheduling history. Old observations can invalidate, never certify, work."""
    from backend.agent.goal_contract import stale_inputs

    queue.delivery_part = graph["delivery"]
    ids = {it.step_id for it in queue.items}
    rows = graph["rows"]
    stale = stale_inputs([({k: tuple(v) if v is not None else None for k, v in r.get("files", {}).items()},
                            {(p, oid): tuple(v) for p, oid, v in r.get("plates", ())}) for r in rows])
    affected = {rows[i]["id"] for i in stale}
    while affected:
        downstream = {r["id"] for r in rows if affected.intersection(r["after"])} - affected
        if not downstream:
            break
        affected.update(downstream)
    for i, (op, row) in enumerate(zip(queue.items, rows)):
        op.soft_depends_on = [s for s in row["order"] if s in ids]
        for key in ("_origin_kind", "_part_spec", "_part_output", "_part_tools", "_part_check", "_cover_fact"):
            if key in row:
                setattr(op, key, row[key])
        op._recovered_slips = row["effects"]
        op._clm_note = row.get("note", "")
        op._working_note = "" if op.step_id in affected else row.get("working_note", "")
        status = row["status"]
        if status == "settled" and op.step_id not in affected:
            op.result = row["result"]
            op._recovered_inputs = row.get("files", {}), row.get("plates", [])
            queue.completed_ids.append(op.step_id)
        elif status in ("failed", "vetoed"):
            (queue.failed_ids if status == "failed" else queue.vetoed_ids).append(op.step_id)
        elif op._working_note:
            # A second restart before redispatch still needs the original stamps.
            op._recovered_focus = op._working_note, row.get("files", {}), row.get("plates", [])
        if op.node_record:
            op.node_record.prior_summary = " ".join([
                "Inputs changed." if op.step_id in affected else status, *row["effects"], op._clm_note])[:1200]
        if op.step_id in affected or status == "interrupted":
            op.review_feedback = "Interrupted or changed inputs. Reconcile existing effects before continuing."
    if turn in _recovering:
        _recovering[turn]["entered"] = True


def _claim(tk):
    """Replace a surviving ticket atomically, before starting the REST turn."""
    from backend.agent.agent_kernel import get_agent_kernel
    from backend.conversation_store import tool_results_for_turn
    from backend.agent.tool_bridge import get_agent_tool_bridge
    from backend.workspace.projects import get_project_service

    conv = tk["conversation_id"]
    pid, root, workdir = tk["graph"]["binding"]
    projects = get_project_service()
    project = projects.get(pid or "personal")
    actual = os.path.normpath(project["path"]) if project.get("path") else ""
    if (not project.get("online") or root != actual or workdir not in ("", actual)
            or projects.project_of_conversation(conv) not in (None, project["id"])):
        raise ValueError("project unavailable or changed; reconnect before resuming")
    interrupted = {r["id"]: r for r in tk["graph"]["rows"] if r["status"] == "interrupted"}
    tk["graph"].setdefault("origin", tk["turn_id"])
    tk["graph"]["prior_tools"] = sorted({tool for _, tool in tk.get("effects", {}).values()})
    if interrupted:
        for sid, name in tk.get("effects", {}).values():
            if sid in interrupted:
                interrupted[sid]["effects"].append(f"{name} dispatched, outcome unknown")
        for record in tool_results_for_turn(conv, tk["turn_id"]):
            if record["step_id"] in interrupted and not record["cut"]:
                interrupted[record["step_id"]]["effects"].append(
                    f"{record['tool']} recorded tool_result:{record['id']}")
        for row in interrupted.values():
            row["effects"] = row["effects"][-5:]
    kernel = get_agent_kernel(conversation_id=conv, session_id=conv)
    bridge = kernel._tool_bridge or get_agent_tool_bridge()
    if ((getattr(bridge, "_session_project_ids", {}) or {}).get(conv) not in (None, pid)
            or (getattr(bridge, "_session_workdirs", {}) or {}).get(conv) not in (None, workdir)):
        raise ValueError("live project binding changed")
    kernel._tool_bridge = bridge
    bridge.set_session_project(conv, actual, pid)
    bridge.bind_project_workdir(conv, actual if workdir else None)
    turn = str(uuid.uuid4())
    with _lock:
        tickets = _load()
        old = tickets.pop(tk["turn_id"], None)
        if not old:
            raise ValueError("ticket already claimed")
        unresolved = {tuple(pair) for pair in old.get("unresolved", ())}
        for key, (sid, tool) in old.get("effects", {}).items():
            if sid in interrupted and (key in old.get("targets", {}) or "targets" not in old):
                unresolved.add((tool, old.get("targets", {}).get(key, "")))
        tickets[turn] = dict(old, graph=tk["graph"], unresolved=sorted(unresolved),
                             resumes=old.get("resumes", 0) + 1, at=time.time())
        _save(tickets)
        _active.discard(tk["turn_id"])
        _active.add(turn)
        checked = {r["id"] for r in tk["graph"]["rows"] if r["status"] == "settled"
                   and "run_command exit_zero" in r["effects"]
                   and sum(1 for sid, tool in old.get("effects", {}).values()
                           if sid == r["id"] and tool == "run_command") == 1}
        _recovering[turn] = dict(tk, prior_effects=frozenset(old.get("effects", {})), checked=checked,
                                unresolved=unresolved)
    return turn


def mark_restart_requested(reason: str) -> int:
    """The agent asked the keeper for a restart (scripts/keeper_request.py): mark the live tickets, so the resumed turn
    is told the restart is DONE and does not ask again. Returns how many were marked. Never raises."""
    try:
        with _lock:
            t = _load()
            for v in t.values():
                v["restart_requested"] = str(reason)[:300]
            if t:
                _save(t)
            return len(t)
    except Exception as exc:  # noqa: BLE001
        logger.warning("[resume] restart mark failed: %r", exc)
        return 0


def _original(prompt: str) -> str:
    """The user's request inside a resume prompt."""
    m = re.search(r"The request was: «(.*)»", prompt, re.S)
    return m.group(1) if m else prompt


def resume_prompt(ticket: Dict[str, Any], why: str) -> str:
    n = int(ticket.get("resumes", 0)) + 1
    asked = ticket.get("restart_requested")
    cause = (f"YOU asked for this restart ({asked}) and it is DONE - do not request it again" if asked
             else f"the backend restarted ({why})")
    return (f"[IRIS restarted - resume {n}] Your previous turn in this conversation stopped because {cause}. "
            f"The request was: «{ticket.get('prompt', '')}». Check what was already done - do not repeat an action "
            f"that already happened, such as sending a message - then finish the request.")


def _why() -> str:
    try:
        rec = json.loads((keeper_dir() / "last_exit.json").read_text(encoding="utf-8"))
        return str(rec.get("why") or "a restart")
    except (OSError, ValueError):
        return "a restart"


def take_pending(*, retain_graphs=False) -> List[Dict[str, Any]]:
    """The tickets to resume now (removed from the file), newest last. Stale ones are dropped."""
    with _lock:
        t = _load()
        if not t:
            return []
        now = time.time()
        out = [dict(v, turn_id=k) for k, v in sorted(t.items(), key=lambda kv: kv[1].get("at", 0))
               if now - float(v.get("at", 0)) <= MAX_AGE_S]
        keep = {v["turn_id"] for v in out if retain_graphs and v.get("graph")}
        _save({k: v for k, v in t.items() if k in keep})
    return out


def _healthy() -> bool:
    import http.client

    try:
        conn = http.client.HTTPConnection("127.0.0.1", int(os.environ.get("IRIS_BACKEND_PORT", "8090")), timeout=3)
        try:
            conn.request("GET", "/health")
            return conn.getresponse().status == 200
        finally:
            conn.close()
    except OSError:
        return False


async def resume_all() -> int:
    """At backend start: run one resume turn per surviving ticket, one after another. Returns how many ran.
    It starts as soon as the backend answers /health (2026-12-02: a fixed 20 s wait was 20 s of a 1 min 42 s
    recovery); START_DELAY_S is only the upper bound."""
    if not await asyncio.to_thread(lambda: _path().exists()):
        return 0
    waited = 0.0
    while waited < START_DELAY_S * 3 and not await asyncio.to_thread(_healthy):
        await asyncio.sleep(1.0)
        waited += 1.0
    tickets = await asyncio.to_thread(take_pending, retain_graphs=True)
    if not tickets:
        return 0
    why = _why()
    ran = 0
    for tk in tickets:
        if int(tk.get("resumes", 0)) >= MAX_RESUMES:
            await asyncio.to_thread(clear, tk["turn_id"])
            try:
                from backend import notifications

                notifications.notify("error", "A task stopped IRIS again and again", source="crash", message=(
                    f"It was resumed {MAX_RESUMES} times and never finished, so IRIS stopped resuming it: "
                    f"{str(tk.get('prompt', ''))[:200]}"), key=f"resume-stop:{tk.get('turn_id')}")
            except Exception as exc:  # noqa: BLE001
                logger.warning("[resume] stop notice failed: %r", exc)
            continue
        try:
            from backend.api.chat import ChatRequest, chat

            logger.info("[resume][%s] resuming in conv=%s (resume %d): %s", tk.get("turn_id"),
                        tk.get("conversation_id"), int(tk.get("resumes", 0)) + 1, why)
            turn = await asyncio.to_thread(_claim, tk) if tk.get("graph") else None
            await chat(ChatRequest(text=resume_prompt(tk, why), thread_id=tk["conversation_id"],
                                   turn_id=turn, speak=False))
            if turn:
                if not _recovering.get(turn, {}).get("entered"):
                    raise RuntimeError("resume did not enter DER; retaining checkpoint")
                await asyncio.to_thread(clear, turn)
            ran += 1
        except Exception as exc:  # noqa: BLE001 - one ticket never stops the next
            logger.warning("[resume][%s] resume failed: %r", tk.get("turn_id"), exc)
    return ran
