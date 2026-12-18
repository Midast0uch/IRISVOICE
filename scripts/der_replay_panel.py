"""Build a standalone local DER replay report. Raw traces can contain private data."""
import argparse
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time
from types import SimpleNamespace as NS

ROOT = Path(__file__).resolve().parents[1]
STAMP = re.compile(r"\d{4}-\d\d-\d\d (\d\d:\d\d:\d\d)")
EVENT = re.compile(r"\[(DER(?::streak-gate)?|run_node|blueprint|progress|goal-contract|authority|workbench|ApiHttpx|AMEND|lints|AgentKernel.infer)\] (.*)")
WARNING = re.compile(r"FAILED:|FIRED|write refused|request error|Aborted \d|split .*resolved: failed|unrecoverable|no progress|stopped before|verdict=(?:same|worse)|status=failed|measurement failed|inference failed|empty response|exhausted expanded|answer cut by")
TASK = re.compile(r"node (start|done) step=(\S+)")
COVER = "Explorer added step"


def read_run(path):
    rows, active, tokens = [], set(), 0
    clock = "unknown"
    # The next step is only attributable when the log names it or just
    # one node is active. Never assign parallel tools to the last starter.
    with path.open(encoding="utf8", errors="replace") as stream:
        for line_no, line in enumerate(stream, 1):
            stamp = STAMP.search(line[:70])
            if stamp:
                clock = stamp[1]
            usage = re.search(r"\[ApiHttpxTransport\] tokens recorded=(\d+)", line)
            if usage:
                tokens += int(usage[1])
            hit = EVENT.search(line)
            if not hit:
                continue
            kind, msg = hit.groups()
            task = TASK.search(msg)
            if task and task[1] == "start":
                active.add(task[2])
            if kind == "run_node" and " -> " not in msg and "done:" not in msg and not WARNING.search(msg):
                continue
            if kind == "DER" and not re.search(r"node (start|done)|revision|split|export|Explorer added|continuation gate|grade:|Aborted|graph expanded", msg):
                continue
            if kind == "ApiHttpx" and not re.search("request error|hedge result|resending|empty response|exhausted expanded|hidden reasoning model=", msg):
                continue
            if kind == "AgentKernel.infer" and "inference failed" not in msg:
                continue
            if kind == "goal-contract" and "node settled" not in msg and "fact open:" not in msg:
                continue
            step = re.search(r"\bstep=([\w-]+)", msg)
            who = step[1] if step else (" / ".join(sorted(active)) or "turn")
            if task and task[1] == "done":
                active.discard(task[2])
            msg = re.sub(r"^conv=\S+ ", "", msg)
            rows.append([clock, line_no, kind, who, msg[:460], bool(WARNING.search(msg))])
    trial = path.with_suffix("") / "trial.json"
    result = json.loads(trial.read_text(encoding="utf8")) if trial.exists() else {}
    unavailable = sum(1 for r in rows if "measurement failed" in r[4])
    return dict(name=path.stem, rows=rows, tokens=tokens, unavailable=unavailable, seconds=result.get("reply_s"),
                status=(result.get("reply") or {}).get("status", "no final receipt"))


def coverage_replay(runs):
    """Reconstruct only the pending-check boundary, never fake the model or queue outcome."""
    from backend.agent.kernel.der.recovery import _plan_steps_open

    cases = []
    for run in runs:
        pending = None
        for _, line, kind, _, msg, _ in run["rows"]:
            if TASK.search(msg):
                pending = None
            if COVER in msg and "Cover the open required fact" in msg:
                pending = line
            if pending and "FIRED (coverage_" in msg:
                step = NS(step_id="fact", _cover_fact=True)
                queue = NS(items=[step], completed_ids=set(), vetoed_ids=set(), failed_ids=set())
                states = {}
                for state in ("pending", "completed", "failed", "vetoed"):
                    if state != "pending":
                        getattr(queue, state + "_ids").add(step.step_id)
                    states[state] = _plan_steps_open(NS(steps=[]), queue)
                    if state != "pending":
                        getattr(queue, state + "_ids").clear()
                cases.append(dict(name=run["name"], start=pending, end=line, states=states))
                pending = None
    return cases


def overlay_replay(path):
    """Pair exported measurements only with their exact stored program revision."""
    from backend.workspace.media import lints

    versions = json.loads(path.read_text(encoding="utf8"))["versions"]
    for key, exports in versions.items():
        if not key.endswith("-export"):
            continue
        source = key.removesuffix("-export")
        revisions = {v["n"]: v for v in versions.get(source, [])}
        for export in exports:
            meta = export.get("meta") or {}
            rev = meta.get("from_version")
            body = (revisions.get(rev) or {}).get("body")
            if not body or not meta.get("review"):
                continue
            try:
                program = json.loads(body)
            except (ValueError, TypeError):
                continue
            if not isinstance(program, dict) or not program.get("overlays"):
                continue
            prior = [a["finding"] for a in meta["review"].get("areas", []) if a.get("area") == "safe"]
            measured = lints.text_lints(program)
            boxes = [b for b in measured.get("ink_clipped_at_edge", []) if "overlay" in b]
            if prior or boxes:
                yield [path.parent.name, source, rev, prior, boxes]


def validate(name):
    start = time.monotonic()
    cmd = [sys.executable, "-m", "scripts.validate_der_" + name]
    try:
        res = subprocess.run(cmd, cwd=ROOT, capture_output=True, encoding="utf8", errors="replace",
                             env={**os.environ, "PYTHONUTF8": "1"}, timeout=180)
        status = "passed" if res.returncode == 0 else "failed"
        detail = (res.stdout + "\n" + res.stderr)[-5000:]
    except (OSError, subprocess.TimeoutExpired) as exc:
        status, detail = "unavailable", str(exc)
    return [name, status, round(time.monotonic() - start, 2), detail]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("logs", nargs="+", type=Path)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--validate", action="store_true", help="also run the offline DER harnesses")
    parser.add_argument("--board", action="append", type=Path, default=[], help="local board.json for geometry replay")
    args = parser.parse_args()
    if args.out.suffix.lower() != ".html" or args.out.resolve() in {p.resolve() for p in args.logs}:
        parser.error("choose a separate .html output")
    runs = [read_run(p) for p in args.logs]
    cases = coverage_replay(runs)
    checks = [validate(n) for n in ("integrity", "tool_resolution", "vision_routing")] if args.validate else []
    boxes = [row for board in args.board for row in overlay_replay(board)]
    data = json.dumps(dict(runs=runs, checks=checks, cases=cases, boxes=boxes)).replace("<", "\\u003c")
    args.out.write_text(HTML.replace("/*DATA*/", data), encoding="utf8")
    print(args.out, [(x["name"], len(x["rows"])) for x in runs], cases, [x[:3] for x in checks])
    return int(any(x[1] != "passed" for x in checks))


HTML = r"""<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'">
<title>IRIS · DER replay</title>
<style>
*{box-sizing:border-box}body{background:#0d1219;color:#e3ecf6;font:15px/1.55 system-ui;margin:3vw auto;width:min(94%,1300px)}
h1{font-size:32px;margin:5px 0}h2{font-size:18px}small,b{color:#78deca;letter-spacing:.08em}p,summary{color:#afbed1}section,details{background:#151f2b;padding:14px 20px;border-radius:10px;margin:10px 0}
select,input,button{background:#202e3f;color:white;border:1px solid #425369;font:inherit;border-radius:6px;padding:7px 11px;max-width:100%}
button,summary,select{cursor:pointer}button:hover,button.active{background:#215c5a;border-color:#78deca}
nav{display:flex;gap:8px;flex-wrap:wrap;margin:12px 0}.bad{color:#ffaf87}pre{white-space:pre-wrap;overflow-wrap:anywhere}
table{border-collapse:collapse;width:100%;font-size:13px}td,th{padding:9px;text-align:left;border-bottom:1px solid #243343;vertical-align:top}
th{position:sticky;top:0;background:#1c2838}td:last-child{font-family:Consolas,monospace;overflow-wrap:anywhere;min-width:260px}
td:first-child{white-space:nowrap}tr:hover{background:#18232f}#scroll{max-height:62vh;overflow:auto}#stats{font-size:16px}
</style>
<small>IRIS &nbsp; / &nbsp; ENGINEERING &nbsp; / &nbsp; LOCAL SNAPSHOT</small>
<h1>DER replay</h1>
<p>Recorded events and offline decisions. No connection to the running agent. Keep this file private.</p>
<div id="checks"></div><section id="cases"><b>DECISION REPLAY</b>
<p>Coverage steering fired after a fact check was queued, before any node started. Replay isolates that one check with the original plan settled. Select its state to run through the recorded results of the current queue helper.</p>
<nav id="jumps"></nav><nav id="states"></nav><div id="answer"></div></section>
<section id="geometry"><b>OVERLAY REVIEW</b>
<p>Stored safety findings vs current placement on the same version. Coordinates use the top-left corner. Box margins do not prove visible pixels were cut. Moving layers require frame review.</p></section>
<h2>Execution trace</h2><nav id="runs"></nav><div id="stats"></div>
<nav><input id="search" placeholder="Search tools, steps or facts" aria-label="Search trace"><select id="kind" aria-label="Event type"></select><button id="issues">Show warnings</button><button id="next">Next warning ↓</button><button id="reset">Reset</button></nav>
<p id="count"></p><div id="scroll"><table><thead><tr><th>Local time · line</th><th>Source</th><th>Step or active set</th><th>Recorded detail</th></tr></thead><tbody id="events"></tbody></table></div>
<p>Time uses the most recent log timestamp. Slashes show concurrent nodes, not attribution. Warnings are event matches and may have recovered. Token totals sum transport records, including repeated input. Older logs omit discarded calls. A blank duration means there is no completion record. A successful tool call alone cannot establish which images reached the model or whether the work was good.</p>
<script>
const data=/*DATA*/, $=id=>document.getElementById(id)
function add(parent,tag,label,cls=''){const el=document.createElement(tag);el.textContent=label;el.className=cls;parent.append(el);return el}
let run,filtered=[],only=false,cursor=-1
for(const [name,key,version,old,boxes] of data.boxes){
 const el=add($('geometry'),'details','');el.open=true
 add(el,'summary',name+' · '+key+' · v'+version)
 add(el,'p','Recorded · '+(old.join(' / ')||'No safety finding stored'))
 add(el,'pre','Replay · '+(boxes.map(b=>'Overlay '+b.overlay+' at '+b.at_s+' s · '+b.sides.join(' + ')+' margin · x,y,w,h = '+b.box.join(', ')).join('\n')||'No static margin crossing'))}
$('geometry').hidden=!data.boxes.length
for(const [name,state,seconds,detail] of data.checks){const el=add($('checks'),'details','');add(el,'summary',name.replaceAll('_',' ')+'  ·  '+state+'  ·  '+seconds+' s',state==='passed'?'':'bad');add(el,'pre',detail)}
function render(){
 const q=$('search').value.toLowerCase(),k=$('kind').value
 filtered=run.rows.filter(r=>(!only||r[5])&&(!k||k===r[2])&&r.join(' ').toLowerCase().includes(q))
 $('count').textContent=filtered.length+' events shown  ·  '+filtered.filter(r=>r[5]).length+' warnings'
 $('events').replaceChildren();cursor=-1;$('scroll').scrollTop=0
 for(const [time,line,kind,node,msg,bad] of filtered){
 const tr=add($('events'),'tr','',bad?'bad':'');tr.id='r'+line
 for(const value of [time+' · '+line,kind,node,msg])add(tr,'td',value)}
 $('issues').classList.toggle('active',only)
}
function reset(){only=false;$('search').value='';$('kind').value='';render()}
function select(r){
 run=r;for(const b of $('runs').children)b.classList.toggle('active',b.textContent===r.name)
 $('stats').textContent=[r.status,r.seconds==null?'No recorded duration':Math.round(r.seconds)+' s',r.tokens.toLocaleString()+' tokens recorded',r.unavailable+' measurement errors'].join('   ·   ')
 $('kind').replaceChildren();add($('kind'),'option','All events').value=''
 for(const k of new Set(run.rows.map(r=>r[2])))add($('kind'),'option',k)
 reset()
}
function jump(i){if(i<0)return;cursor=i;const row=$('r'+filtered[i][1]);row.scrollIntoView({block:'center'});row.animate([{background:'#5d4f37'},{background:'transparent'}],1500)}
$('search').oninput=render;$('kind').onchange=render;$('issues').onclick=()=>{only=!only;render()};$('reset').onclick=reset
$('next').onclick=()=>{let n=filtered.findIndex((r,i)=>i>cursor&&r[5]);jump(n<0?filtered.findIndex(r=>r[5]):n)}
for(const r of data.runs)add($('runs'),'button',r.name).onclick=()=>select(r)
select(data.runs.at(-1))
function scenario(c){
 $('states').replaceChildren()
 for(const [s,n] of Object.entries(c.states))add($('states'),'button',s).onclick=e=>{
 for(const b of $('states').children)b.classList.toggle('active',b===e.target)
 $('answer').textContent=c.name+'  ·  '+n+' open  ·  '+(n?'Coverage steering waits for this check.':'This check no longer blocks coverage steering. Other conditions still apply.')}
 $('states').firstChild.click()
}
for(const c of data.cases)add($('jumps'),'button',c.name+' · lines '+c.start+'–'+c.end).onclick=()=>{select(data.runs.find(r=>r.name===c.name));scenario(c);jump(filtered.findIndex(r=>r[1]===c.start))}
if(data.cases.length)scenario(data.cases.at(-1));else $('cases').hidden=true
</script>"""

if __name__ == "__main__":
    sys.exit(main())
