"""Ask the keeper to restart part of IRIS - the agent's own path (self-heal step 4, owner 2026-12-02: "the agent can
do it by its own"; the launcher stays the owner's manual switch).

    python scripts/keeper_request.py restart backend  --reason "applied the edit to backend/main.py"
    python scripts/keeper_request.py restart frontend --reason "..."

It writes ONE command line to KEEPER_DIR/command (the keeper, scripts/backend_watchdog.py, checks it every 2 s) and
marks the running turn's resume ticket "restart requested", so the turn the restart cuts off is resumed with "the
restart you asked for is done" - never a second restart request. It returns at once: the backend this command
runs inside is about to stop. Standard library only (it runs from the agent's run_command).
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

TARGETS = ("backend", "frontend")
ACTIONS = ("restart",)   # update / pull / rollback arrive with the live copy (design section 5, step 3)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("action", choices=ACTIONS)
    ap.add_argument("target", choices=TARGETS)
    ap.add_argument("--reason", default="requested by the agent")
    args = ap.parse_args()

    from backend.agent import resume_ticket

    kd = resume_ticket.keeper_dir()
    kd.mkdir(parents=True, exist_ok=True)
    cmd = {"action": args.action, "target": args.target, "reason": args.reason[:300], "at": time.time()}
    resume_ticket.mark_restart_requested(f"{args.target}: {args.reason[:200]}")
    tmp = kd / "command.tmp"
    tmp.write_text(json.dumps(cmd), encoding="utf-8")
    tmp.replace(kd / "command")
    print(f"queued: {args.action} {args.target} - the keeper acts within ~2 s; this turn resumes after the restart")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
