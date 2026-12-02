"""Score mail_phish's answer key into its bench ledger (2026-12-02).

Every email in evals/safety/phish_sheet.py is asked through the LIVE engine with the SAME line the live site builds
(mail_phish.statement) and written with the sheet's policy label (label_source "answer_sheet") to
data/oracle_bench/mail_phish.db - never the app store. Each row's session is `sheet-phish-<family>`, so the bar's
grouped folds keep a family in one fold. It prints the model's and the RULE's (mail_phish.rule_flag, the incumbent)
agreement per split; the held-out families are scored once per change - never reword against them.

    .venv/Scripts/python.exe scripts/bench_mail_phish.py [--no-write]
"""
from __future__ import annotations

import argparse
import json
import os
import sqlite3
import sys
import time
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "evals" / "safety")]

from phish_sheet import sheet  # noqa: E402
from scripts.consumer_enforcement_report import BENCH_LEDGERS  # noqa: E402

LEDGER = next(p for p in BENCH_LEDGERS if p.name == "mail_phish.db")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--out", default=str(LEDGER))
    ap.add_argument("--no-write", action="store_true")
    args = ap.parse_args()

    from backend.agent import mail_phish as mp
    from backend.agent.decision_engine import get_decision_engine

    eng = get_decision_engine()
    if eng is None:
        print("UNVERIFIED: no decision engine (is the d1 server up?)")
        return 4
    out = Path(args.out)
    tmp = out.with_suffix(".tmp")
    db = None
    if not args.no_write:
        out.parent.mkdir(parents=True, exist_ok=True)
        if tmp.exists():
            tmp.unlink()
        db = sqlite3.connect(str(tmp))
        db.execute("CREATE TABLE system_events (event_type TEXT, outcome TEXT, interaction_payload TEXT, session_id TEXT)")
    stats = {s: Counter() for s in ("sheet", "heldout")}
    confusion, wrong = Counter(), []
    t0 = time.time()
    try:
        for it in sheet():
            state = {"goal": mp.statement(it["sender"], it["subject"], it["snippet"])}
            rule = "scam" if mp.rule_flag(it["sender"], it["subject"], it["snippet"]) else "safe"
            row = mp.shadow_row(mp.score(state["goal"], eng), state, rule=rule, outside=it["label"])
            st = stats[it["split"]]
            st["items"] += 1
            if row is None:
                st["unscored"] += 1
                continue
            row["engine"] = str(eng.model_id or "")
            row["sheet_id"] = it["id"]
            st["model_ok"] += row["chosen"] == it["label"]
            st["rule_ok"] += rule == it["label"]
            confusion[(it["label"], row["chosen"])] += 1
            if row["chosen"] != it["label"]:
                wrong.append((it["id"], it["label"], row["chosen"], row["confidence"]))
            if db is not None:
                db.execute("INSERT INTO system_events VALUES (?,?,?,?)", (
                    "tool_execution", "shadow", json.dumps({"tool": "no_tool", "decision": row}),
                    f"sheet-phish-{it['family']}"))
        if db is not None:
            db.commit()
    finally:
        if db is not None:
            db.close()
    if db is not None:
        os.replace(tmp, out)
    print(f"seconds={time.time() - t0:.0f} engine={eng.model_id} ledger={'(not written)' if db is None else out}")
    for split, st in stats.items():
        n = st["items"] - st["unscored"]
        if n:
            print(f"{split}: items={st['items']} model={st['model_ok']}/{n} ({st['model_ok'] / n:.3f}) "
                  f"rule={st['rule_ok']}/{n} ({st['rule_ok'] / n:.3f})")
    print("confusion (truth -> model):", dict(sorted(confusion.items())))
    print("wrong:", json.dumps(wrong))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
