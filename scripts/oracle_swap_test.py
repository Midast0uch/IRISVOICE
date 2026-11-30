#!/usr/bin/env python3
"""The Oracle answer key and swap test (2026-11-27).

WHY: a model swap re-earned every job from live traffic (weeks of 2-hour eval
passes; docs/architecture/oracle.md 10.2). The decision-model docs give the
cheaper method: keep inputs with KNOWN answers and run every candidate model on
them. This is that instrument, built on the existing replay (replay_consumer):
the question each key row asks is the live question, rendered by the same
job_input / D1Backend.decide path the app uses.

  build   freeze an answer key per job from the app store's recorded rows
          (state + options + the truth + where the truth came from) into
          data/oracle_key/<job>.jsonl, with a fixed held-out split by fold group.
  run     ask every key row of every job on a SERVED model and write one report
          card per job (accuracy by label source, held-out accuracy, tool class
          accuracy, fidelity, in-sample AUROC, the bar's own verdict, latency).
          --serve MODEL starts a private llama-server on a spare port for a
          candidate and stops it after; --port N uses a running server.
          --baseline FILE compares with an earlier run (the current model) and
          prints a swap verdict per job.

FIDELITY: on the model that wrote the rows, a fresh ask must reproduce the
recorded pick. A job below --min-fidelity on its own engine asks a different
question than the app does; its numbers are flagged, never compared.

The key holds recorded question text (user goals, page text), so it lives in
data/oracle_key/ (git-ignored), never in the repository.

Usage (.venv python; the store is encrypted):
    python scripts/oracle_swap_test.py build
    python scripts/oracle_swap_test.py run --port 8082 --out data/oracle_key/results/base.json
    python scripts/oracle_swap_test.py run --serve D:/m/new.gguf --mmproj D:/m/mmproj.gguf \
        --baseline data/oracle_key/results/base.json
"""

from __future__ import annotations

import argparse
import hashlib
import json
import statistics
import subprocess
import sys
import time
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

_REPO = Path(__file__).resolve().parents[1]
for p in (str(_REPO), str(_REPO / "scripts")):
    if p not in sys.path:
        sys.path.insert(0, p)

KEY_DIR = _REPO / "data" / "oracle_key"
# Jobs the Oracle exists for (owner, 2026-11-27): tool choice, the turn route,
# web intent, browser control. Each names the stamps whose rows ask the LIVE
# question in the declared shape, and how many rows the key keeps.
JOBS = {
    # tc-decide-v9: decided rows, labelled by the ACTION CLASS (the certified
    # role); tc-frame-v10: shadow rows, parity with the tool model's call
    "tool_choice": {"stamps": ["tc-decide-v9", "tc-frame-v10"], "limit": 800},
    "route_v2": {"stamps": ["route_v2/binary-v1", "route_v2/outcome-v1", "route_v2/outcome-v2"], "limit": 400},
    # v4 (2026-11-29): the same question, labelled by what the TASK needs; v3's
    # outcome label credited needless web use (118 of 166 "wrong" rows were local
    # tasks that crawled) - its rows still replay, but read their grade with care
    "web_intent": {"stamps": ["web_intent/v3", "web_intent/v4"], "limit": 400},
    # outcome-v1 labelled a failed forced click by the turn verdict alone
    # (wrong); only v2 rows carry the click's own outcome (2026-11-27)
    "browser_next": {"stamps": ["browser_next/v1", "browser_next/outcome-v3", "browser_next/outcome-v4"], "limit": 400},
}
HELDOUT_SHARE = 0.2
SPARE_PORT = 8093


def _split(group, key_id: str) -> str:
    """A fixed held-out split: every row of one eval task (fold group) lands
    on the same side, so held-out rows are tasks the key never tuned on."""
    h = hashlib.sha1(str(group or key_id).encode()).digest()[0] / 255.0
    return "heldout" if h < HELDOUT_SHARE else "train"


def _spread(rows, n):
    if len(rows) <= n:
        return list(rows)
    step = len(rows) / float(max(n, 1))
    return [rows[int(i * step)] for i in range(n)]


def _declared_choice(consumer: str) -> bool:
    from backend.agent.decision_engine import declared_type

    return declared_type(consumer) == "choice"


def build(args) -> int:
    import replay_consumer as rc
    from backend.agent.decision_backend_d1 import D1Backend  # noqa: F401 - import check

    KEY_DIR.mkdir(parents=True, exist_ok=True)
    mpath = KEY_DIR / "manifest.json"
    old = json.loads(mpath.read_text(encoding="utf-8")) if mpath.exists() else {}
    # a partial build (--jobs) keeps the other jobs of the same source engine
    keep = old.get("jobs", {}) if (args.jobs and old.get("source_engine") == args.engine) else {}
    manifest = {"built_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                "source_engine": args.engine, "jobs": dict(keep)}
    for job, spec in JOBS.items():
        if args.jobs and job not in args.jobs:
            continue
        rows = rc.load_rows(job, 0, set(spec["stamps"]), args.engine)
        if _declared_choice(job):
            # a choice job's row that fell into the yes/no branch of load_rows
            # has no menu with its reference: replaying it as yes/no asks a
            # question the app never asks
            rows = [r for r in rows if r["mode"] == "choice"]
        if job == "browser_next":
            # the live question names each element by its label; a row
            # without its full option list asks another question (fidelity
            # 111/400 measured 2026-11-27). Rows carry it from 2026-11-27.
            rows = [r for r in rows if r.get("option_text")]
        if job == "tool_choice":
            # the truth is the tool the tool model CALLED; keep only calls that
            # worked, so a failed call is never the right answer
            rows = [r for r in rows if r.get("brain_ok") is not False]
        # half the key for outside-labelled rows, half for parity rows, each
        # an even spread over its cohort; a side with fewer rows gives its
        # room to the other (real truth is scarce, so it is never thinned
        # below what exists when parity is short)
        limit = spec["limit"]
        outcome = [r for r in rows if r.get("outside_label") is not None or r.get("required")]
        parity = [r for r in rows if r.get("outside_label") is None and not r.get("required")]
        n_out = min(len(outcome), max(limit // 2, limit - len(parity)))
        n_par = min(len(parity), limit - n_out)
        rows = _spread(outcome, n_out) + _spread(parity, n_par)
        out = KEY_DIR / f"{job}.jsonl"
        counts = {"train": 0, "heldout": 0, "outcome": 0, "parity": 0, "action_class": 0}
        with out.open("w", encoding="utf-8") as fh:
            for i, r in enumerate(rows):
                key_id = f"{job}-{i:04d}"
                src = ("action_class" if r.get("required")
                       else "outcome" if r.get("outside_label") is not None else "parity")
                rec = {"key_id": key_id, "job": job, "stamp": r["stamp"], "mode": r["mode"],
                       "state": r["state"], "menu": r["menu"], "ref": r["ref"],
                       "option_text": r.get("option_text"), "required": r.get("required"),
                       "label_source": src, "label_source_raw": r.get("label_source"),
                       "outside_label": r.get("outside_label"),
                       "recorded": {"engine": args.engine, "chosen": r.get("chosen"),
                                    "confidence": r.get("confidence")},
                       "group": r.get("group"), "rule_key": r.get("rule_key"),
                       "split": _split(r.get("group"), key_id)}
                counts[rec["split"]] += 1
                counts[src] += 1
                fh.write(json.dumps(rec, default=str) + "\n")
        manifest["jobs"][job] = {"rows": len(rows), "stamps": spec["stamps"], **counts}
        print(f"{job}: {len(rows)} rows -> {out}  {counts}")
    (KEY_DIR / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    return 0


# ---------------------------------------------------------------- serving --

def _wait_ready(port: int, timeout_s: float) -> bool:
    end = time.time() + timeout_s
    while time.time() < end:
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/v1/models", timeout=5) as r:
                if r.status == 200:
                    return True
        except Exception:
            pass
        time.sleep(2)
    return False


def _serve(model: str, mmproj: str, port: int, ctx: int):
    """A private llama-server for a candidate, with the flags the app gives a
    d1 build (one batch = the whole prompt; no host prompt cache)."""
    from backend.agent.local_model_manager import LocalModelManager

    exe = LocalModelManager._find_llama_server_binary()
    if not exe:
        raise SystemExit("no llama-server binary found")
    cmd = [exe, "-m", model, "--host", "127.0.0.1", "--port", str(port),
           "-c", str(ctx), "-b", str(ctx), "-ub", str(ctx), "--cache-ram", "0",
           "-ngl", "99", "--parallel", "1"]
    if mmproj:
        cmd += ["--mmproj", mmproj]
    log = (_REPO / "logs").joinpath("oracle_swap_server.log")
    log.parent.mkdir(exist_ok=True)
    fh = log.open("w", encoding="utf-8", errors="replace")
    proc = subprocess.Popen(cmd, stdout=fh, stderr=subprocess.STDOUT)
    if not _wait_ready(port, 300):
        proc.terminate()
        raise SystemExit(f"candidate server not ready in 300 s (see {log})")
    return proc, fh


def _point_backend(port: int, model_name: str):
    """Aim the d1 backend at the test server. A candidate whose file name is
    not a known d1 build is accepted FOR THIS RUN ONLY (its stem token)."""
    import backend.agent.decision_backend_d1 as d1mod

    d1mod._server_port = lambda: port
    if model_name and not d1mod.is_d1_build(model_name):
        d1mod._D1_BUILD_TOKENS = tuple(d1mod._D1_BUILD_TOKENS) + (Path(model_name).stem.lower(),)


def _register_live_questions() -> None:
    """Each job registers its own instruction at its live call site; do the
    same here, or the backend asks its default question."""
    for mod, fn in (("backend.agent.explorer", "register_web_intent_consumer"),
                    ("backend.agent.browser_next_shadow", "register_browser_next_consumer")):
        try:
            getattr(__import__(mod, fromlist=[fn]), fn)()
        except Exception as exc:  # noqa: BLE001 - the fidelity line shows the cost
            print(f"  (could not register {fn}: {exc!r})")


# -------------------------------------------------------------- scoring ---

def _auroc(pos, neg):
    if not pos or not neg:
        return None
    wins = sum((p > q) + 0.5 * (p == q) for p in pos for q in neg)
    return wins / (len(pos) * len(neg))


def _same_pick(chosen, recorded) -> bool:
    if isinstance(chosen, bool):
        rec_yes = (recorded is True) or str(recorded).strip().lower() in ("yes", "true")
        return chosen == rec_yes
    return chosen == recorded


def _acc(xs):
    return round(sum(xs) / len(xs), 4) if xs else None


def score_job(job: str, rows, res, lat_ms, source_engine: str, engine_now: str,
              min_fidelity: float = 0.95) -> dict:
    import replay_consumer as rc

    by_id = {r["key_id"]: r for r in rows}
    ok_all, ok_out, ok_par, ok_held, cls_ok, fid = [], [], [], [], [], []
    ok_ac = []
    pos, neg = [], []
    per_row: dict = {}  # key_id -> [right, label source, class right or None]
    for conf, ok, chosen, _ref, meta in res:
        r = by_id.get(meta.get("key_id")) or {}
        ok_all.append(bool(ok))
        src = r.get("label_source")
        (ok_out if src == "outcome" else ok_ac if src == "action_class" else ok_par).append(bool(ok))
        if r.get("split") == "heldout":
            ok_held.append(bool(ok))
        (pos if ok else neg).append(float(conf))
        if meta.get("recorded") is not None:
            fid.append(_same_pick(chosen, meta["recorded"]))
        _cls = None
        if job == "tool_choice" and r.get("ref"):
            # parity rows only: the class of the tool the tool model called
            from backend.agent.tool_choice_action_class import UNKNOWN, classify_tool

            want, got = classify_tool(r.get("ref")), classify_tool(chosen)
            if UNKNOWN not in (want, got):
                cls_ok.append(want == got)
                _cls = want == got
        if meta.get("key_id"):
            per_row[meta["key_id"]] = [bool(ok), src or "parity", _cls]
    card = {"key_rows": len(rows), "scored": len(res),
            "accuracy": _acc(ok_all), "accuracy_outcome": _acc(ok_out),
            "accuracy_parity": _acc(ok_par), "accuracy_heldout": _acc(ok_held),
            "rows_outcome": len(ok_out), "rows_parity": len(ok_par), "rows_heldout": len(ok_held),
            "accuracy_action_class": _acc(ok_ac), "rows_action_class": len(ok_ac),
            "auroc_in_sample": (round(_auroc(pos, neg), 4) if _auroc(pos, neg) is not None else None),
            "latency_ms_p50": round(statistics.median(lat_ms), 1) if lat_ms else None,
            "latency_ms_p95": (round(sorted(lat_ms)[int(0.95 * (len(lat_ms) - 1))], 1)
                               if lat_ms else None)}
    card["per_row"] = per_row
    if cls_ok:
        card["class_accuracy"] = _acc(cls_ok)
        card["class_rows"] = len(cls_ok)
    if fid:
        card["fidelity"] = _acc(fid)
        card["fidelity_meaningful"] = (engine_now == source_engine)
        if card["fidelity_meaningful"]:
            card["faithful"] = card["fidelity"] >= min_fidelity
    try:
        status, gap, fit = rc.bar_fit(job, res)
        oof = fit.get("oof") or {}
        card["bar"] = {"status": status, "gap": gap, "oof_auroc": oof.get("auroc"),
                       "threshold": fit.get("threshold"), "precision": oof.get("precision_at_t"),
                       "wilson": oof.get("wilson_lb"), "rows_above": fit.get("rows_above"),
                       "reference": fit.get("reference")}
    except Exception as exc:  # noqa: BLE001 - the plain numbers still stand
        card["bar"] = {"status": "unavailable", "gap": repr(exc)}
    return card


def _same_rows(card: dict, base: dict) -> dict:
    """Each accuracy on the key rows BOTH runs could grade (2026-11-29: a
    candidate that picks a different element on a many-option outcome row is
    unscoreable there, so its overall accuracy covered other rows than the
    baseline's - browser_next read LOSES on a row-mix, not on the picks)."""
    a, b = card.get("per_row") or {}, base.get("per_row") or {}
    common = set(a) & set(b)
    if not common:
        return {}
    out = {}
    for k, pick in (("accuracy", lambda r: True),
                    ("accuracy_outcome", lambda r: r[1] == "outcome"),
                    ("accuracy_action_class", lambda r: r[1] == "action_class")):
        ids = [i for i in common if pick(a[i])]
        if ids:
            out[k] = (_acc([a[i][0] for i in ids]), _acc([b[i][0] for i in ids]))
    ids = [i for i in common if a[i][2] is not None and b[i][2] is not None]
    if ids:
        out["class_accuracy"] = (_acc([a[i][2] for i in ids]), _acc([b[i][2] for i in ids]))
    return out


def _verdict(card: dict, base: dict, args) -> str:
    """The swap rule: no job loses more than --max-drop accuracy (outcome
    rows first, else all rows; tool_choice also its class accuracy) and p95
    latency stays within --max-latency-x of the baseline."""
    if base.get("faithful") is False:
        return "NO VERDICT (the baseline replay does not ask the live question)"
    if not card.get("scored"):
        return "NO VERDICT (no key rows scored)"
    why = []
    pairs = _same_rows(card, base)
    for k in ("accuracy_outcome", "accuracy_action_class", "accuracy", "class_accuracy"):
        a, b = pairs.get(k, (card.get(k), base.get(k)))
        if a is not None and b is not None and a < b - args.max_drop:
            why.append(f"{k} {b:.3f}->{a:.3f}")
    a, b = card.get("latency_ms_p95"), base.get("latency_ms_p95")
    if a and b and a > b * args.max_latency_x:
        why.append(f"p95 {b:.0f}->{a:.0f} ms")
    return "HOLDS" if not why else "LOSES (" + "; ".join(why) + ")"


def run(args) -> int:
    import replay_consumer as rc
    from backend.agent.decision_backend_d1 import D1Backend

    manifest = json.loads((KEY_DIR / "manifest.json").read_text(encoding="utf-8"))
    source_engine = manifest["source_engine"]
    proc = fh = None
    port = args.port
    if args.serve:
        port = SPARE_PORT
        print(f"serving candidate {args.serve} on 127.0.0.1:{port} ...")
        proc, fh = _serve(args.serve, args.mmproj, port, args.ctx)
    try:
        _point_backend(port, args.serve or "")
        backend = D1Backend()
        if not backend.load():
            print(f"no d1 build answers on 127.0.0.1:{port}")
            return 2
        engine_now = backend.model_id
        _register_live_questions()
        lat: list = []
        orig = backend.decide

        def timed(*a, **k):
            t = time.perf_counter()
            ds = orig(*a, **k)
            if ds is not None:
                lat.append((time.perf_counter() - t) * 1000.0)
            return ds

        backend.decide = timed
        result = {"ran_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                  "engine": engine_now, "source_engine": source_engine,
                  "key_built_at": manifest["built_at"], "jobs": {}}
        for job in manifest["jobs"]:
            if args.jobs and job not in args.jobs:
                continue
            rows = [json.loads(x) for x in
                    (KEY_DIR / f"{job}.jsonl").read_text(encoding="utf-8").splitlines() if x.strip()]
            # replay_consumer reads `chosen` as the recorded pick
            for r in rows:
                r["chosen"] = r["recorded"]["chosen"]
                r["confidence"] = r["recorded"]["confidence"]
            live = rc.declaration_text(job)
            lat.clear()
            res = rc.run("current", job, rows, backend, live, {}, rc.live_instruction(job))
            card = score_job(job, rows, res, list(lat), source_engine, engine_now,
                             args.min_fidelity)
            result["jobs"][job] = card
            _print_card(job, card)
        if args.baseline:
            base = json.loads(Path(args.baseline).read_text(encoding="utf-8"))
            print(f"\nSWAP VERDICT vs {base.get('engine')} ({args.baseline}):")
            for job, card in result["jobs"].items():
                b = base.get("jobs", {}).get(job)
                v = _verdict(card, b, args) if b else "no baseline for this job"
                card["swap_verdict"] = v
                print(f"  {job:14s} {v}")
        out = Path(args.out) if args.out else (
            KEY_DIR / "results" / f"{engine_now.replace('/', '_')}-{time.strftime('%Y%m%d-%H%M%S')}.json")
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(result, indent=2, default=str), encoding="utf-8")
        print(f"\nresult -> {out}")
        return 0
    finally:
        if proc is not None:
            proc.terminate()
            try:
                proc.wait(timeout=20)
            except Exception:
                proc.kill()
            fh.close()


def _print_card(job: str, c: dict) -> None:
    def f(v):
        return "-" if v is None else (f"{v:.3f}" if isinstance(v, float) else str(v))

    bar = c.get("bar") or {}
    print(f"\n{job}: scored {c['scored']}/{c['key_rows']}  accuracy {f(c['accuracy'])} "
          f"(outcome {f(c['accuracy_outcome'])} n={c['rows_outcome']}, "
          f"parity {f(c['accuracy_parity'])} n={c['rows_parity']}, "
          + (f"action class {f(c['accuracy_action_class'])} n={c['rows_action_class']}, "
             if c.get("rows_action_class") else "") +
          f"held-out {f(c['accuracy_heldout'])} n={c['rows_heldout']})")
    extra = []
    if "class_accuracy" in c:
        extra.append(f"class accuracy {f(c['class_accuracy'])} n={c['class_rows']}")
    if "fidelity" in c:
        extra.append(f"fidelity {f(c['fidelity'])}"
                     + ("" if c.get("fidelity_meaningful") else " (other engine: not a check)")
                     + (" NOT FAITHFUL - these numbers do not count"
                        if c.get("faithful") is False else ""))
    if not c.get("scored"):
        print(f"\n{job}: no key rows (nothing replayable yet)")
        return
    extra.append(f"in-sample AUROC {f(c['auroc_in_sample'])}")
    extra.append(f"latency p50 {f(c['latency_ms_p50'])} ms p95 {f(c['latency_ms_p95'])} ms")
    print("   " + "; ".join(extra))
    print(f"   bar: {bar.get('status')} gap={bar.get('gap') or '-'} "
          f"oof_auroc={f(bar.get('oof_auroc'))} threshold={f(bar.get('threshold'))} "
          f"precision={f(bar.get('precision'))} wilson={f(bar.get('wilson'))} "
          f"rows_above={bar.get('rows_above')} ({bar.get('reference')} label)")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("build", help="freeze the answer key from the app store")
    b.add_argument("--engine", default="d1-2b-q4_k_m+systemone",
                   help="the engine whose recorded rows make the key")
    b.add_argument("--jobs", nargs="*", default=[])
    r = sub.add_parser("run", help="ask the key on a served model")
    r.add_argument("--port", type=int, default=8082, help="a running d1 server")
    r.add_argument("--serve", default="", help="candidate GGUF: start a private server")
    r.add_argument("--mmproj", default="", help="the candidate's vision projector")
    r.add_argument("--ctx", type=int, default=8192)
    r.add_argument("--jobs", nargs="*", default=[])
    r.add_argument("--out", default="")
    r.add_argument("--baseline", default="", help="an earlier result JSON to compare with")
    r.add_argument("--max-drop", type=float, default=0.02,
                   help="largest accuracy loss a job may take and still hold")
    r.add_argument("--min-fidelity", type=float, default=0.95,
                   help="share of recorded picks a replay on the source engine must "
                        "reproduce before its numbers count")
    r.add_argument("--max-latency-x", type=float, default=1.5,
                   help="largest p95 latency ratio a job may take and still hold")
    args = ap.parse_args()
    return build(args) if args.cmd == "build" else run(args)


if __name__ == "__main__":
    raise SystemExit(main())
