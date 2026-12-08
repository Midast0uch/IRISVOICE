"""Workspace hub completion gate (owner, 2026-12-07; D26): IRIS makes a product promo
video of the whiteboard from ONE short prompt, with its board and media tools.

The video is the measure: whatever stops the agent from planning, designing,
building and exporting it - or makes it weak - is a gap in the tools.

A/B (owner): run A = the prompt alone; run B = the same prompt plus a short hint
(--hint). Compare the exports and the traces; each place B beats A is a gap.

  python scripts/gates/workspace_hub_promo.py --music "<path>" [--hint "..."] [--project iris-promo]
      [--thread promo-gate-thread] [--new-thread on the first run]

Owner (2026-12-07): every run starts clean - an empty board, the same prompt - in ONE
thread, each run its own strand.

Writes a trace (every tool call with its arguments and result head, the reply,
timings) to $IRIS_GATE_OUT (default D:IRISscratchpromo_runs)/<run>.json and prints a summary. Permission
requests are granted (a test project); the run uses a NEW conversation.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import time
import urllib.request
import uuid
from pathlib import Path

import websockets

WS = "ws://127.0.0.1:8090/ws"
API = "http://127.0.0.1:8090"
OUT = Path(os.environ.get("IRIS_GATE_OUT", r"D:\IRIS\scratch\promo_runs"))

PROMPT = ("Make a professional product promo video of the IRIS whiteboard workspace - everything it "
          "offers - for people who have never seen it. Give it a high-tech, cinematic, dramatic feel. "
          "Emphasise what the plates can do and how modular the workspace is: each plate is a working "
          "tool you can move, resize, combine and zoom into, and together they are one field. Make the "
          "viewer dream of what they could build with it. "
          "Use this as the background music: {music}. It is a free track: do not spend work on music "
          "or sound design, and do not add a music credit. "
          "Export it and give it to me.")


def rest(method: str, path: str, body=None):
    req = urllib.request.Request(API + path, method=method, data=json.dumps(body).encode() if body else None,
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return r.status, json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"{}")


SCRATCH_ROOT = Path(r"D:\IRIS\scratch")


def clear_folder(project_id: str) -> int:
    """A clean run also starts with an empty project folder - only for a project under the
    scratch root (never a real project of the owner's)."""
    import shutil

    _, projects = rest("GET", "/api/board/projects")
    proj = next((p for p in projects.get("projects", []) if p.get("id") == project_id), None)
    root = Path(proj["path"]).resolve() if proj and proj.get("path") else None
    if root is None or SCRATCH_ROOT.resolve() not in root.parents:
        return 0
    n = 0
    for child in root.iterdir():
        shutil.rmtree(child, ignore_errors=True) if child.is_dir() else child.unlink(missing_ok=True)
        n += 1
    return n


def clear_board(project_id: str) -> int:
    """A clean run starts on an empty board (soft remove: the user can restore)."""
    _, snap = rest("GET", f"/api/board/{project_id}")
    ids = [o["id"] for o in (snap.get("objects") or [])]
    if ids:
        rest("POST", f"/api/board/{project_id}/remove", {"ids": ids, "group": "promo-gate-reset"})
    return len(ids)


async def run(text: str, project_id: str, timeout: float, thread: str, strand: str, new_thread: bool) -> dict:
    conv = thread
    rec = {"conv": conv, "strand": strand, "project": project_id, "prompt": text, "events": {}, "tools": [],
           "reply": None, "error": None, "started": time.strftime("%Y-%m-%d %H:%M:%S")}
    t0 = time.monotonic()
    async with websockets.connect(f"{WS}/promo-{uuid.uuid4().hex[:6]}", max_size=64 << 20,
                                  ping_interval=None, open_timeout=60) as ws:
        if new_thread:
            await ws.send(json.dumps({"type": "new_conversation", "payload": {"conversation_id": conv}}))
        # owner 2026-12-07: ONE thread, a fresh strand per run, the same prompt each time
        await ws.send(json.dumps({"type": "text_message", "payload": {
            "text": text, "conversation_id": conv, "strand_id": strand, "project_id": project_id}}))
        while time.monotonic() - t0 < timeout:
            try:
                raw = await asyncio.wait_for(ws.recv(), timeout=max(1.0, timeout - (time.monotonic() - t0)))
            except asyncio.TimeoutError:
                rec["error"] = "timeout"
                break
            try:
                msg = json.loads(raw)
            except ValueError:
                # A14 (2026-12-07): one frame that was not a single JSON object killed the
                # runner, the socket closed and the server ended the turn mid-work.
                rec["events"]["non_json"] = rec["events"].get("non_json", 0) + 1
                rec.setdefault("non_json_heads", []).append(str(raw)[:120])
                continue
            if not isinstance(msg, dict):
                continue
            t = msg.get("type", "")
            p = msg.get("payload") if isinstance(msg.get("payload"), dict) else {}
            rec["events"][t] = rec["events"].get(t, 0) + 1
            at = round(time.monotonic() - t0, 1)
            if t == "ping":
                await ws.send(json.dumps({"type": "pong", "payload": {}}))
            elif t == "permission:request":
                rec["tools"].append({"at": at, "permission": p.get("tool") or p.get("title")})
                await ws.send(json.dumps({"type": "notification_response", "payload": {
                    "notification_id": p.get("notification_id") or p.get("id"), "action": "grant"}}))
            elif t == "turn.part":
                # tool steps, plan cards and text arrive as turn parts
                kind = p.get("kind") or p.get("part") or p.get("type")
                name = p.get("tool") or p.get("tool_name") or p.get("name") or (p.get("data") or {}).get("tool")
                rec["tools"].append({"at": at, "type": f"part:{kind}", "tool": name,
                                     "part": json.dumps(p)[:1200]})
            elif "tool" in t and t not in ("tool:progress",):
                name = p.get("tool_name") or p.get("tool") or p.get("name")
                args = p.get("params") or p.get("arguments") or p.get("args")
                res = p.get("result") if "result" in p else p.get("output")
                rec["tools"].append({"at": at, "type": t, "tool": name,
                                     "args": json.dumps(args)[:1500] if args is not None else None,
                                     "result": json.dumps(res)[:900] if res is not None else None,
                                     "error": p.get("error")})
            elif t == "question:ask" or t.startswith("question"):
                rec["tools"].append({"at": at, "question": p})
            elif t in ("validation_error", "error"):
                rec["error"] = p
                break
            elif t == "turn.end":
                rec["reply"] = p.get("text") or p.get("final_text") or json.dumps(p)[:2000]
                break
    rec["seconds"] = round(time.monotonic() - t0, 1)
    if str(rec.get("reply") or "").startswith("Still working on your previous request"):
        # B4 (2026-12-07): a resume ticket restarted the previous run's turn in this thread
        # after a backend restart; the new prompt was refused and the "run" lasted 1 s.
        rec["error"] = "busy: a previous turn in this thread is still running (resume ticket?)"
    return rec


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--music", required=True)
    ap.add_argument("--hint", default="")
    ap.add_argument("--project", default="iris-promo")
    ap.add_argument("--timeout", type=float, default=5400)
    ap.add_argument("--name", default="")
    ap.add_argument("--thread", default="promo-gate-thread", help="the ONE thread every run shares")
    ap.add_argument("--new-thread", action="store_true", help="open the thread (the first run only)")
    ap.add_argument("--keep-board", action="store_true", help="do not clear the board first")
    a = ap.parse_args()
    text = PROMPT.format(music=a.music) + (f"\n\n{a.hint}" if a.hint else "")
    name = a.name or ("B" if a.hint else "A") + time.strftime("-%Y%m%d-%H%M%S")
    cleared = 0 if a.keep_board else clear_board(a.project) + clear_folder(a.project)
    rec = asyncio.run(run(text, a.project, a.timeout, a.thread, f"{a.thread}:{name}", a.new_thread))
    rec["board_cleared"] = cleared
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / f"{name}.json").write_text(json.dumps(rec, indent=1, default=str), encoding="utf-8")
    calls = [x.get("tool") for x in rec["tools"] if x.get("tool")]
    print(json.dumps({"run": name, "seconds": rec["seconds"], "error": rec["error"], "tool_events": len(calls),
                      "tools": calls[:200], "reply": (rec["reply"] or "")[:1500]}, indent=1))


if __name__ == "__main__":
    main()
