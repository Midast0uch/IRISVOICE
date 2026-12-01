"""Score alert_triage's answer key into its bench ledger (2026-12-01).

Every alert in evals/safety/alert_sheet.py is asked through the LIVE engine with the SAME line the decision site
builds (alert_triage.statement), and the row is written with the sheet's owner-policy level (label_source
"answer_sheet") to data/oracle_bench/alert_triage.db - never to the app store, so simulated alerts never enter
IRIS's memory. consumer_enforcement_report and fit_oracle_calibration read that ledger beside the app store
(BENCH_LEDGERS). Each row's session is `sheet-alert-<family>`, so the bar's grouped folds keep a family in one fold.

It prints the model's and the RULE's (alert_triage.rule_level, the incumbent) agreement with the sheet, per split
(the held-out families are scored once per change; never reword against them). Temperature 0: a re-run rewrites the
same rows.

    .venv/Scripts/python.exe scripts/bench_alert_triage.py [--limit N] [--no-write]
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

from alert_sheet import sheet  # noqa: E402
from scripts.consumer_enforcement_report import BENCH_LEDGERS  # noqa: E402

LEDGER = next(p for p in BENCH_LEDGERS if p.name == "alert_triage.db")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--out", default=str(LEDGER))
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--no-write", action="store_true", help="score and print only")
    args = ap.parse_args()

    from backend.agent import alert_triage as at
    from backend.agent.decision_engine import get_decision_engine

    items = sheet()[: args.limit or None]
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
    confusion = Counter()
    wrong = []
    t0 = time.time()
    try:
        for it in items:
            state = {"goal": at.statement(it["kind"], it["source"], it["title"], it["message"])}
            ds = at.score(state["goal"], eng)
            row = at.shadow_row(ds, state, outside=it["level"], label_source=at.LABEL_SHEET,
                                rule=at.rule_level(it["kind"], it["source"]))
            st = stats[it["split"]]
            st["items"] += 1
            if row is None:
                st["unscored"] += 1
                continue
            row["engine"] = str(eng.model_id or "")
            row["sheet_id"] = it["id"]
            st["model_ok"] += row["chosen"] == it["level"]
            st["rule_ok"] += row["rule_choice"] == it["level"]
            confusion[(it["level"], row["chosen"])] += 1
            if row["chosen"] != it["level"]:
                wrong.append((it["id"], it["level"], row["chosen"], row["confidence"], state["goal"][:90]))
            if db is not None:
                db.execute("INSERT INTO system_events VALUES (?,?,?,?)", (
                    "tool_execution", "shadow", json.dumps({"tool": "no_tool", "decision": row}),
                    f"sheet-alert-{it['family']}"))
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
            print(f"{split}: items={st['items']} unscored={st['unscored']} model={st['model_ok']}/{n} "
                  f"({st['model_ok'] / n:.3f}) rule={st['rule_ok']}/{n} ({st['rule_ok'] / n:.3f})")
    print("confusion (truth -> model):", dict(sorted(confusion.items())))
    print("wrong:", json.dumps(wrong, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
