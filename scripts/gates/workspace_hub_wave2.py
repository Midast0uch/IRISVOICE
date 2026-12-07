"""Wave 2 live gate (T2.6): connect a second folder project, switch, ask the agent to
list files (the root changes), switch back; an offline project is refused; board
events reach a WebSocket client. New conversations only (never the user's thread)."""
import asyncio
import json
import os
import shutil
import sys
import time
import urllib.request
import uuid
from pathlib import Path

import websockets

BASE = "http://127.0.0.1:8090"
WS = "ws://127.0.0.1:8090/ws"
SCRATCH = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(os.environ.get("TEMP", ".")) / "iris-gate-w2"
out = {}


def rest(method, path, body=None):
    req = urllib.request.Request(BASE + path, method=method,
                                 data=None if body is None else json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return r.status, json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"{}")


async def turn(text, project_id, timeout=300):
    conv = f"gate-w2-{uuid.uuid4().hex[:8]}"
    rec = {"conv": conv, "events": {}, "reply": None, "task_projects": set(), "error": None}
    t0 = time.monotonic()
    async with websockets.connect(f"{WS}/gate-{uuid.uuid4().hex[:6]}", max_size=16 << 20,
                                  ping_interval=None, open_timeout=60) as ws:
        await ws.send(json.dumps({"type": "new_conversation", "payload": {"conversation_id": conv}}))
        await ws.send(json.dumps({"type": "text_message", "payload": {
            "text": text, "conversation_id": conv, "project_id": project_id}}))
        while time.monotonic() - t0 < timeout:
            try:
                raw = await asyncio.wait_for(ws.recv(), timeout=timeout)
            except asyncio.TimeoutError:
                break
            msg = json.loads(raw)
            t = msg.get("type", "")
            p = msg.get("payload") if isinstance(msg.get("payload"), dict) else {}
            rec["events"][t] = rec["events"].get(t, 0) + 1
            if t == "ping":
                await ws.send(json.dumps({"type": "pong", "payload": {}}))
            elif t == "permission:request":
                await ws.send(json.dumps({"type": "notification_response", "payload": {
                    "notification_id": p.get("notification_id") or p.get("id"), "action": "grant"}}))
            elif t == "task:start":
                rec["task_projects"].add(p.get("project_id"))
            elif t in ("validation_error", "error"):
                rec["error"] = p
                break
            elif t == "turn.end":
                rec["reply"] = p.get("text") or p.get("final_text") or json.dumps(p)[:600]
                break
    rec["reply_s"] = round(time.monotonic() - t0, 1)
    rec["task_projects"] = sorted(str(x) for x in rec["task_projects"])
    return rec


async def board_events(project_id):
    """CT-1 live: a board change reaches a connected client as board:*."""
    got = []
    async with websockets.connect(f"{WS}/gate-ev-{uuid.uuid4().hex[:6]}", ping_interval=None,
                                  open_timeout=60) as ws:
        st, r = await asyncio.to_thread(rest, "POST", f"/api/board/{project_id}/objects",
                                        {"kind": "note", "title": "gate note", "body": "hello"})
        t0 = time.monotonic()
        while time.monotonic() - t0 < 15:
            try:
                msg = json.loads(await asyncio.wait_for(ws.recv(), timeout=15))
            except asyncio.TimeoutError:
                break
            if str(msg.get("type", "")).startswith("board:"):
                got.append(msg["type"])
                if msg["type"] == "board:saved":
                    break
    return st, got


async def main():
    proj = SCRATCH / "gate_shop"
    shutil.rmtree(proj, ignore_errors=True)
    proj.mkdir(parents=True)
    for name in ("alpha_notes.txt", "beta_plan.md", "gamma.py"):
        (proj / name).write_text(f"{name}\n", encoding="utf-8")
    st, p = rest("POST", "/api/board/projects/connect", {"path": str(proj), "name": "Gate Shop"})
    out["connect"] = (st, p.get("id"), p.get("online"))
    pid = p["id"]
    out["board_events"] = await board_events(pid)
    st, b = rest("GET", f"/api/board/{pid}")
    out["board_read"] = (st, len(b.get("objects", [])), b.get("save_state", {}).get("state"))
    st, ports = rest("GET", f"/api/board/{pid}/ports")
    out["ports"] = (st, len(ports.get("listeners", [])) if isinstance(ports, dict) else None)
    a = await turn("List the files in the project folder. Reply with their names only.", pid)
    out["turn_in_project"] = a
    b2 = await turn("Which project are you working in right now? One short sentence.", "personal")
    out["turn_personal"] = b2
    gone = SCRATCH / "gate_gone"
    gone.mkdir(exist_ok=True)
    st, g = rest("POST", "/api/board/projects/connect", {"path": str(gone), "name": "Gate Gone"})
    gid = g["id"]
    shutil.rmtree(gone)
    out["turn_offline"] = await turn("hello", gid, timeout=30)
    print(json.dumps(out, indent=1, default=str))


CFG = Path(r"C:\dev\IRISVOICE\data\iris_config.json")
_before = json.loads(CFG.read_text(encoding="utf-8")) if CFG.exists() else {}
_had_projects = "projects" in _before
_projects_before = _before.get("projects")
try:
    asyncio.run(main())
finally:
    # Put the owner's project list back exactly (only the key this gate touched).
    cur = json.loads(CFG.read_text(encoding="utf-8"))
    if _had_projects:
        cur["projects"] = _projects_before
    else:
        cur.pop("projects", None)
    tmp = CFG.with_suffix(".json.gate.tmp")
    tmp.write_text(json.dumps(cur, indent=2), encoding="utf-8")
    os.replace(tmp, CFG)
    print("config projects restored:", _had_projects, len(_projects_before or []))
