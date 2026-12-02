"""Score mail_triage against what the owner DID with each email, into its bench ledger (2026-12-02).

The outside label is the owner's own action, read from Gmail (read-only: gmail_search through IRIS's own Gmail MCP
server and the stored credential): replied in the thread or starred = critical (needs action); opened = important
(worth a look); still unread = info (low). Only emails 2 to 60 days old - an email from this morning has had no time
for an answer. The line the Oracle reads never holds the outcome (mail_triage.statement).

Rows go to data/oracle_bench/mail_triage.db (git-ignored) - never the app store. Each row's session is
`mail-<sender domain>`, so the bar's grouped folds keep one sender in one fold. consumer_enforcement_report and
fit_oracle_calibration read the ledger (BENCH_LEDGERS). Temperature 0: a re-run rewrites the same rows.

    .venv/Scripts/python.exe scripts/bench_mail_triage.py [--source owner|actions] [--max N] [--no-write]

--source owner (default, owner's choice 2026-12-02, option A): the owner's OWN levels from the /oracle-labels page
(data/oracle_bench/mail_labels.json, label_source "user"). --source actions: the Gmail-action labels above - measured
too sparse for this owner (6 sent in a year, 10 starred, 6 opened in 60 days).
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import re
import sqlite3
import subprocess
import sys
import time
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from scripts.consumer_enforcement_report import BENCH_LEDGERS  # noqa: E402

LEDGER = next(p for p in BENCH_LEDGERS if p.name == "mail_triage.db")
GMAIL_SERVER = ROOT / "integrations" / "servers" / "gmail" / "index.js"


class Gmail:
    """IRIS's own Gmail MCP server, started with the stored credential; read-only calls only."""

    def __init__(self) -> None:
        from backend.integrations import oauth_flow
        from backend.integrations.credential_store import get_credential_store
        from backend.integrations.registry_loader import get_registry_loader

        cred = asyncio.run(get_credential_store().load("gmail"))
        cred = cred.to_dict() if hasattr(cred, "to_dict") else dict(cred)
        cfg = get_registry_loader().get_integration("gmail")
        o = cfg.oauth.to_dict() if hasattr(cfg.oauth, "to_dict") else dict(cfg.oauth)
        c = oauth_flow.client(str(o.get("provider")), o.get("client_id_env"), o)
        env = dict(os.environ, IRIS_CREDENTIAL=json.dumps(cred), IRIS_INTEGRATION_ID="gmail",
                   IRIS_OAUTH_CLIENT_ID=c["client_id"] or "", IRIS_OAUTH_CLIENT_SECRET=c["client_secret"] or "")
        self.p = subprocess.Popen(["node", str(GMAIL_SERVER)], env=env, stdin=subprocess.PIPE,
                                  stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        self.n = 0
        self._call("initialize", {})
        self._send({"jsonrpc": "2.0", "method": "notifications/initialized"})

    def _send(self, obj: dict) -> None:
        self.p.stdin.write((json.dumps(obj) + "\n").encode())
        self.p.stdin.flush()

    def _call(self, method: str, params: dict) -> dict:
        self.n += 1
        self._send({"jsonrpc": "2.0", "id": self.n, "method": method, "params": params})
        while True:
            line = self.p.stdout.readline()
            if not line:
                raise RuntimeError("the Gmail server stopped")
            msg = json.loads(line)
            if msg.get("id") == self.n:
                if msg.get("error"):
                    raise RuntimeError(str(msg["error"])[:300])
                return msg.get("result") or {}

    def search(self, query: str, limit: int) -> list:
        out, token = [], None
        while len(out) < limit:
            args = {"query": query, "maxResults": min(100, limit - len(out))}
            if token:
                args["pageToken"] = token
            res = self._call("tools/call", {"name": "gmail_search", "arguments": args})
            text = "".join(p.get("text", "") for p in res.get("content") or [] if p.get("type") == "text")
            if res.get("isError"):
                raise RuntimeError(text[:300])
            data = json.loads(text or "{}")
            out += data.get("messages") or []
            token = data.get("nextPageToken")
            if not token:
                break
        return out

    def close(self) -> None:
        self.p.kill()


def _domain(sender: str) -> str:
    m = re.search(r"@([\w.-]+)", sender or "")
    return (m.group(1).lower() if m else "unknown")[:60]


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--out", default=str(LEDGER))
    ap.add_argument("--max", type=int, default=300, help="emails to label and score")
    ap.add_argument("--no-write", action="store_true", help="score and print only")
    ap.add_argument("--source", choices=("owner", "actions"), default="owner")
    args = ap.parse_args()

    from backend.agent import mail_triage as mt
    from backend.agent.decision_engine import get_decision_engine

    eng = get_decision_engine()
    if eng is None:
        print("UNVERIFIED: no decision engine (is the d1 server up?)")
        return 4
    if args.source == "owner":
        path = ROOT / "data" / "oracle_bench" / "mail_labels.json"
        owner = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
        items = [(v["statement"], v["level"], v.get("rule") or "important", v.get("from", ""))
                 for v in owner.values() if v.get("level") and v.get("statement")][: args.max]
        source = "user"
        print(f"owner labels={len(items)} ({path})")
    else:
        gm = Gmail()
        try:
            replied = {m.get("threadId") for m in gm.search("in:sent newer_than:60d", 500)}
            mails = gm.search("-in:sent -in:chats -in:drafts older_than:2d newer_than:60d", args.max)
        finally:
            gm.close()
        items = [(mt.statement(m.get("from", ""), m.get("subject", ""), m.get("snippet", ""), m.get("labels") or []),
                  mt.outcome_level(m.get("labels") or [], m.get("threadId") in replied),
                  mt.rule_level(m.get("labels") or []), m.get("from", "")) for m in mails]
        source = mt.LABEL_SOURCE
        print(f"sent threads={len(replied)} emails={len(mails)}")

    out = Path(args.out)
    tmp = out.with_suffix(".tmp")
    db = None
    if not args.no_write:
        out.parent.mkdir(parents=True, exist_ok=True)
        if tmp.exists():
            tmp.unlink()
        db = sqlite3.connect(str(tmp))
        db.execute("CREATE TABLE system_events (event_type TEXT, outcome TEXT, interaction_payload TEXT, session_id TEXT)")
    truth, ok_model, ok_rule, confusion = Counter(), 0, 0, Counter()
    t0 = time.time()
    n = 0
    try:
        for goal, label, rule, sender in items:
            state = {"goal": goal}
            row = mt.shadow_row(mt.score(goal, eng), state, rule=rule, outside=label)
            if row is None:
                continue
            row["label_source"] = source
            n += 1
            row["engine"] = str(eng.model_id or "")
            truth[label] += 1
            ok_model += row["chosen"] == label
            ok_rule += row["rule_choice"] == label
            confusion[(label, row["chosen"])] += 1
            if db is not None:
                db.execute("INSERT INTO system_events VALUES (?,?,?,?)", (
                    "tool_execution", "shadow", json.dumps({"tool": "no_tool", "decision": row}),
                    f"mail-{_domain(sender)}"))
        if db is not None:
            db.commit()
    finally:
        if db is not None:
            db.close()
    if db is not None:
        os.replace(tmp, out)
    print(f"seconds={time.time() - t0:.0f} engine={eng.model_id} scored={n} ledger={'(not written)' if db is None else out}")
    if n:
        print(f"labels ({source}): {dict(truth)}")
        print(f"agreement with the owner's action: model={ok_model}/{n} ({ok_model / n:.3f}) "
              f"rule={ok_rule}/{n} ({ok_rule / n:.3f})")
        print("confusion (truth -> model):", dict(sorted(confusion.items())))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
