"""Gate report: per arm, pass and reply_s per eval run, and the tool model's prompt / hidden reasoning / seconds."""
import glob
import json
import re
import statistics
from pathlib import Path

G = Path(r"C:\Users\midas\AppData\Local\Temp\claude\32ff40d20d387743\2ab24523-9247-43e0-ba5c-ae1d933d3023\scratchpad\gate")
arms = {}
for line in (G / "arms.txt").read_text().splitlines():
    if line.strip() and line.split()[0] in ("off", "on"):
        arms[line.split()[0]] = Path(r"C:\dev\IRISVOICE") / line.split(None, 1)[1]

DONE = re.compile(r"call done role=(\w+) model=\S+ ([0-9.]+)s ok=True")
USE = re.compile(r"real usage role=(\w+) provider=\S+ prompt=(\d+) completion=(\d+)")
HID = re.compile(r"hidden reasoning model=\S+ reasoning_tokens=(\d+)")
for arm in ("off", "on"):
    runs = []
    for f in sorted(G.glob(f"{arm}-*.txt")):
        t = f.read_text(errors="replace")
        task = f.name.split("-", 1)[1].rsplit("-", 1)[0]
        m = re.search(r"(PASS|FAIL)\b", t)
        rs = re.search(r"reply_s[=: ]+([0-9.]+)", t)
        runs.append((task, m.group(1) if m else "?", float(rs.group(1)) if rs else None))
    print(f"== {arm}")
    for task in sorted({r[0] for r in runs}):
        rr = [r for r in runs if r[0] == task]
        ok = sum(1 for r in rr if r[1] == "PASS")
        rep = [r[2] for r in rr if r[2] is not None]
        print(f"  {task:<26} pass {ok}/{len(rr)}  reply_s median {statistics.median(rep) if rep else 'n/a'}  all {rep}")
    log = arms.get(arm)
    if log and log.exists():
        prompts, hids, secs = [], [], []
        hid = None
        pend = None
        for line in open(log, encoding="utf-8", errors="replace"):
            m = HID.search(line)
            if m:
                hid = int(m.group(1)); continue
            m = DONE.search(line)
            if m:
                pend = (m.group(1), float(m.group(2)), hid); hid = None; continue
            m = USE.search(line)
            if m and pend and pend[0] == "tool_execution" == m.group(1):
                prompts.append(int(m.group(2))); hids.append(pend[2] or 0); secs.append(pend[1]); pend = None
        if prompts:
            print(f"  tool model: calls {len(prompts)}, median prompt {statistics.median(prompts):.0f}, "
                  f"mean hidden reasoning {statistics.mean(hids):.0f}, median s {statistics.median(secs):.1f}, "
                  f"total s {sum(secs):.0f}")
        sa = sum(1 for line in open(log, encoding="utf-8", errors="replace") if "set aside" in line)
        print(f"  set-aside events: {sa}")
