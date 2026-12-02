"""Extra-step shape across ALL recorded tool calls (data/conversations.db tool_results): per step, the calls, the
repeats of the same tool+target inside the step, the repeats of an EARLIER step's call in the same turn, and calls
whose result equals the previous call's result. Grouped by the step's first tool (a proxy for the task kind)."""
import collections
import hashlib
import sqlite3

c = sqlite3.connect(r"file:C:\dev\IRISVOICE\data\conversations.db?mode=ro", uri=True)
rows = c.execute("select conversation_id, turn_id, step_id, call_ord, tool, target, content from tool_results "
                 "order by conversation_id, turn_id, created_at").fetchall()
print("rows", len(rows))
by_turn = collections.defaultdict(list)
for conv, turn, step, ordn, tool, target, content in rows:
    by_turn[(conv, turn)].append((step or "", tool or "", (target or "").strip(),
                                  hashlib.md5((content or "").encode("utf-8", "replace")).hexdigest()))

kind_stats = collections.defaultdict(collections.Counter)
step_sizes = collections.Counter()
for (conv, turn), calls in by_turn.items():
    seen_step = collections.defaultdict(set)
    seen_result = collections.defaultdict(set)
    steps = collections.OrderedDict()
    for step, tool, target, h in calls:
        steps.setdefault(step, []).append((tool, target, h))
    kind = calls[0][1] if calls else "?"
    k = kind_stats[kind]
    k["turns"] += 1
    k["calls"] += len(calls)
    k["steps"] += len(steps)
    for step, cs in steps.items():
        step_sizes[min(len(cs), 15)] += 1
        for tool, target, h in cs:
            key = (tool, target)
            if key in seen_step[step]:
                k["in_step_repeat"] += 1
            elif target and any(key in s for st, s in seen_step.items() if st != step):
                k["cross_step_repeat"] += 1
            if h in seen_result[step]:
                k["same_result_again"] += 1
            seen_step[step].add(key)
            seen_result[step].add(h)
        if len(cs) >= 12:
            k["steps_at_cap"] += 1

print(f"{'first tool':<22}{'turns':>6}{'calls':>7}{'steps':>6}{'call/step':>10}{'in-step rep':>12}{'x-step rep':>11}"
      f"{'same result':>12}{'steps>=12':>10}")
for kind, k in sorted(kind_stats.items(), key=lambda kv: -kv[1]["calls"])[:14]:
    print(f"{kind:<22}{k['turns']:>6}{k['calls']:>7}{k['steps']:>6}{k['calls'] / max(1, k['steps']):>10.1f}"
          f"{k['in_step_repeat']:>12}{k['cross_step_repeat']:>11}{k['same_result_again']:>12}{k['steps_at_cap']:>10}")
tot = sum(kind_stats.values(), collections.Counter())
print("ALL", dict(tot))
print("calls per step (15 = 15+):", dict(sorted(step_sizes.items())))
