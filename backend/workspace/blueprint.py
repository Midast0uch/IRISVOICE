"""The blueprint (workspace hub, 2026-12-07): plan the whole piece as structured data before
any production tool runs - for ANY medium the goal needs (a live UI, a custom motion graphic,
board footage, a 3D render, a sound, an image, a page, or a mix).

Plain picture: an architect's drawing set. Before the crew pours concrete, every room, every
material and every fixture is drawn and specified; the crew then builds parts in order, and a
change is a revision of the drawing, not an improvisation on site. One drawing format serves
every building - the parts and the design system change with the goal, not the format.

Why (owner, after promo gate A14): the agent discovered its tools while producing, steps
spent their calls asking "what options does board_film take", and the plan was a sketch of
six lines made before anything was explored. When a skilled maker builds a video in
JavaScript, the film is first written as data - scenes with times, a palette, a type scale,
the motion style, what moves in each scene - and only then built. That structure is what
carries quality from one model to another.

One schema for all media:
  goal, audience, concept, design (the shared system: any keys the goal needs - palette,
  type, motion, sound, camera, materials ...), taste (the seed draw), parts: [{id, make,
  media, tools, details[], check, after[]}], deliver (the part that hands the result over).

The detail standard is enforced, not suggested: every part carries at least three CONCRETE
details (a number, a colour, exact words, a tool parameter, or a full specification), a
check, and only real tools. A blueprint that misses the standard is returned with a fix list,
not stored - the smallest things that align with the goal are part of the plan.

Written blueprints become DAG steps (der/run.py der_settle_proposals pops them when the step
settles): each part one step, its `after` edges hard dependencies, the design system the
brief every step sees. The plan's sketch steps that have not started are superseded.
"""
from __future__ import annotations

import json
import logging
import random
import re
import secrets
import threading
from collections import OrderedDict
from typing import Any, Dict, List, Optional, Tuple

from backend.workspace import craft

logger = logging.getLogger(__name__)

PARTS_MAX = 16   # B13 (2026-12-08): a whole-studio plan wrote 13 parts and was refused at 12
DETAILS_MIN = 3
DESIGN_KEYS_MIN = 3
BRIEF_MAX = 6000    # the design system is the contract every step builds to; 1500 cut most of it
                    # (B20 2026-12-08: design 4725 chars, looks started at 1093 - only the first
                    # look reached the parts, and cut_grammar/finish/motion/sound never did)
CATALOG_MAX = 5000
_TURNS_MAX = 200

_lock = threading.Lock()
_pending: "OrderedDict[str, List[Dict[str, Any]]]" = OrderedDict()   # turn -> goals not yet grafted
_turns: "OrderedDict[str, Dict[str, Any]]" = OrderedDict()          # turn -> {plate, seed, brief, compiled}

_REVIEW_TOOLS = {"video_review", "video_inspect", "page_check", "image_export", "board_view"}
_LOOK_TOOLS = _REVIEW_TOOLS | {"video_beats", "board_read", "board_open", "board_blueprint", "scene_render"}
_CONCRETE_RE = re.compile(r"\d|#[0-9a-fA-F]{3}|[\"'“‘]|\b[a-z]+_[a-z_]+\b")
# Depth floor (2026-12-08): a timed part says WHEN. A plan that names a detail but no
# in/out, hold or sync point leaves the timing field empty.
_TIMED_RE = re.compile(r"\b\d+(?:\.\d+)?\s*(?:s|sec|secs|seconds?|ms|fps|frames?)\b"
                       r"|\b\d{1,2}:\d{2}(?:\.\d+)?\b|\b\d+(?:\.\d+)?\s*[-–>]\s*\d+(?:\.\d+)?\s*s\b", re.I)
_TIMED_WORDS_RE = re.compile(r"\b(video|film|promo|promotion|trailer|reel|audio|soundtrack|music|"
                             r"animation|animatic|motion|commercial|documentary|podcast)\b", re.I)
# a look is a named set of render-able tokens; grade must be an object the video engine can apply
_LOOK_KEYS = frozenset({"palette", "grade", "background", "type", "elements", "framing", "motion"})


def _remember(turn_id: Optional[str], **kw: Any) -> Dict[str, Any]:
    key = turn_id or "-"
    with _lock:
        rec = _turns.setdefault(key, {"compiled": set()})
        rec.update(kw)
        _turns.move_to_end(key)
        while len(_turns) > _TURNS_MAX:
            _turns.popitem(last=False)
        return rec


def turn_record(turn_id: Optional[str]) -> Dict[str, Any]:
    with _lock:
        rec = _turns.get(turn_id or "-") or {}
        return {k: v for k, v in rec.items() if k != "compiled"}


def pop_pending(turn_id: Optional[str]) -> Tuple[List[Dict[str, Any]], str]:
    """(goals, brief) written by this turn and not yet grafted into its plan."""
    with _lock:
        goals = _pending.pop(turn_id or "-", [])
        brief = (_turns.get(turn_id or "-") or {}).get("brief", "")
    return goals, brief


# ── the taste draw ─────────────────────────────────────────────────────────────

def taste_axes() -> Dict[str, List[str]]:
    p = craft.CRAFT_DIR / "_taste.md"
    try:
        text = p.read_text(encoding="utf-8")
    except OSError:
        return {}
    out: Dict[str, List[str]] = {}
    for m in re.finditer(r"^## (.+?)\n(.*?)(?=^## |\Z)", text, re.S | re.M):
        opts = [ln[2:].strip() for ln in m.group(2).splitlines() if ln.startswith("- ")]
        if opts:
            out[m.group(1).strip().lower()] = opts
    return out


def seed(params: Dict[str, Any], turn_id: Optional[str]) -> Dict[str, Any]:
    """Goal-first by default; an explicit seed reproduces a full taste for a remake."""
    raw = params.get("seed")
    explicit = isinstance(raw, (int, float)) or (isinstance(raw, str) and raw.isdigit())
    s = int(raw) if explicit else secrets.randbits(32)
    rng = random.Random(s)
    axes = taste_axes()
    taste = {axis: rng.choice(opts) for axis, opts in axes.items()} if explicit else {}
    sparks: Dict[str, str] = {}
    if not explicit:
        for axis in rng.sample(list(axes), min(3, len(axes))):
            sparks[axis] = rng.choice(axes[axis])
    media = params.get("media") or []
    media = [media] if isinstance(media, str) else list(media)
    lenses, lens_options = [], {}
    for m in media:
        m = str(m).strip().lower()
        if m in craft.media():
            names = sorted(craft._parse(m)["lenses"])
            if names:
                if explicit:
                    pick = rng.choice(names)
                    lenses.append(f"{m}/{pick}")
                    craft.note_lens(turn_id, m, pick)
                else:
                    lens_options[m] = names
    _remember(turn_id, seed=s, taste=taste, lenses=lenses)
    return {"ok": True, "seed": s, "taste": taste, "lenses": lenses,
            "sparks": sparks, "lens_options": lens_options,
            "note": ("goal first: derive the detailed style from the user's prompt and the real material. "
                     "For creative assets prefer editable code or native programs. Name the technique, "
                     "what the next plate consumes and one visible check. Preserve precision edits on rebuild. "
                     "Sparks and lens options are optional prompts when you are stuck: mix them, invent "
                     "your own, or discard them. An explicit seed reproduces a full taste and lens draw "
                     "for a remake (lineage).")}


# ── the tool catalog ───────────────────────────────────────────────────────────

BATCH_NOTE = ("WORK IN BATCHES: video_edit takes items=[...] (shots), layers=[...], sounds=[...], "
              "subtitles=[...], overlays=[...] - many in ONE call, each shaped like its single op. "
              "Keep ONE plate per thing: open and edit the plate you (or an earlier part) made - the "
              "board list in your brief has its address; never create a second one with the same title.")


def catalog_text(names: Optional[List[str]] = None) -> str:
    """Every media tool with its purpose and parameters, compact - read before planning, so
    no step discovers its tools while producing."""
    from backend.agent.node_executor import NODE_BOARD_TOOLS
    from backend.agent.tool_registry import ORACLE_HINTS, resolve_tool

    lines = []
    for n in names or list(NODE_BOARD_TOOLS):
        spec = resolve_tool(n)
        if spec is None:
            continue
        req = list(spec.required or [])
        opt = [k for k in (spec.parameters or {}) if k not in req]
        hint = ORACLE_HINTS.get(n) or spec.description.split(". ")[0]
        line = f"- {n}: {hint[:110]}"
        if req:
            line += f" | needs {', '.join(req)}"
        if opt:
            line += f" | also {', '.join(opt[:7])}"
        lines.append(line)
    # B6 (2026-12-07): the assembly part added ONE clip per video_edit call (11 clips + 8
    # layers = 19 calls, six continuations) - the batch parameters sat past the 7 listed
    # here; another part made a second video plate with the same title.
    text = BATCH_NOTE + "\n" + "\n".join(lines)
    return text[:CATALOG_MAX]


# ── write / read ───────────────────────────────────────────────────────────────

def _known_tools() -> set:
    from backend.agent.node_executor import NODE_BOARD_TOOLS, NODE_TOOLS

    return set(NODE_TOOLS) | set(NODE_BOARD_TOOLS) | {"run_python"}


def _concrete(d: str) -> bool:
    return bool(_CONCRETE_RE.search(d)) or len(d.split()) >= 7


def _flat_exploration(exp: Any) -> Dict[str, str]:
    """The exploration as {dimension: sentence}, from the shapes a model writes. B22
    (2026-12-09): it came as a nested map, every dimension read "missing or thin", and the
    refusal was one of the two that kept the blueprint out of the run. Accepted: a flat dict,
    a list of {dimension, idea}, a list of "dimension: sentence" strings, one wrapper key
    holding the dimensions, and a value that is itself an object (its idea / choice / note /
    what / brings field, else its text values joined)."""
    if isinstance(exp, str):
        try:
            exp = json.loads(exp)
        except ValueError:
            exp = [p for p in re.split(r"[;\n]+", exp) if p.strip()]
    if isinstance(exp, list):
        out: Dict[str, str] = {}
        for i, e in enumerate(exp):
            if isinstance(e, dict):
                out[str(e.get("dimension") or e.get("name") or e.get("dim") or i)] = _exploration_text(e)
            elif isinstance(e, str):
                k, sep, v = e.partition(":")
                out[k.strip() if sep else str(i)] = v.strip() if sep else k.strip()
        exp = out
    if not isinstance(exp, dict):
        return {}
    if len(exp) == 1 and isinstance(next(iter(exp.values())), dict):
        exp = next(iter(exp.values()))
    return {str(k).strip().lower().replace(" ", "_").replace("-", "_"): _exploration_text(v)
            for k, v in exp.items()}


def _exploration_text(v: Any) -> str:
    if isinstance(v, dict):
        for k in ("idea", "choice", "note", "what", "brings", "text", "sentence"):
            if v.get(k):
                return str(v[k])
        return " ".join(str(x) for x in v.values() if isinstance(x, (str, int, float)) and str(x).strip())
    return str(v or "")


def validate(bp: Dict[str, Any]) -> Tuple[List[str], List[str], List[Dict[str, Any]]]:
    """(fixes that block, advice, parts in dependency order)."""
    import difflib

    fix: List[str] = []
    advice: List[str] = []
    for key in ("goal", "concept"):
        if len(str(bp.get(key) or "").split()) < 4:
            fix.append(f"{key}: say it in a full sentence (what, for whom, the feeling)")
    design = bp.get("design")
    if not isinstance(design, dict) or len([v for v in design.values() if v]) < DESIGN_KEYS_MIN:
        fix.append(f"design: the shared system every part follows, at least {DESIGN_KEYS_MIN} keys the goal "
                   "needs (e.g. palette with hex values, type with sizes, motion with easing and timing, "
                   "sound, camera, materials, voice)")
    parts = bp.get("parts")
    # B5 (2026-12-07): 8 detailed parts were refused as "not 2 to 12 parts" - they came as a
    # JSON string / an object keyed by part id, not a list. The shape is not the standard.
    if isinstance(parts, str):
        try:
            parts = json.loads(parts)
        except ValueError:
            pass
    if isinstance(parts, dict):
        parts = [dict(v, id=v.get("id") or k) if isinstance(v, dict) else v for k, v in parts.items()]
    bp["parts"] = parts
    if not isinstance(parts, list) or not 2 <= len(parts) <= PARTS_MAX:
        got = (f"got {type(parts).__name__}" + (f" of {len(parts)}" if hasattr(parts, "__len__") else "")
               + f"; the blueprint's fields: {sorted(bp)}")
        fix.append(f"parts: 2 to {PARTS_MAX} parts in blueprint.parts (group small items into one part's "
                   f"details) - {got}")
        return fix, advice, []
    known = _known_tools()
    _timed_piece = bool(_TIMED_WORDS_RE.search(f"{bp.get('goal') or ''} {bp.get('concept') or ''}"))
    ids: Dict[str, Dict[str, Any]] = {}
    for i, p in enumerate(parts):
        if not isinstance(p, dict):
            fix.append(f"part {i}: an object {{id, make, media, tools, details, check, after}}")
            continue
        pid = re.sub(r"[^A-Za-z0-9_-]+", "-", str(p.get("id") or f"p{i + 1}"))[:32]
        if pid in ids:
            fix.append(f"part {pid}: the id is used twice")
        p["id"] = pid
        ids[pid] = p
        if len(str(p.get("make") or "").split()) < 4:
            fix.append(f"part {pid}: make - what this part is, in a sentence")
        details = [str(d).strip() for d in (p.get("details") or []) if str(d).strip()]
        concrete = [d for d in details if _concrete(d)]
        if len(concrete) < DETAILS_MIN:
            fix.append(f"part {pid}: at least {DETAILS_MIN} concrete details (has {len(concrete)}) - the "
                       "smallest things that serve the goal: exact words, seconds or frames, hex colours, "
                       "sizes and positions, easing, the transition in and out, sync points, the tool "
                       "parameters")
        p["details"] = details
        if "relationships" in p:
            relations = p["relationships"]
            if not isinstance(relations, list) or len(relations) > 8 or any(
                not isinstance(r, str) or not r.strip() or len(r) > 300 for r in relations
            ):
                fix.append(f"part {pid}: relationships are up to 8 short statements (300 characters each)")
        if _timed_piece and not any(_TIMED_RE.search(d) for d in details):
            first = details[0] if details else "no details"
            fix.append(f"part {pid}: timing - no in/out, hold or sync point in your details "
                       f"(first: {first[:70]!r}) - write e.g. '0.0-3.2 s' or 'holds 1.5 s at 12.0 s'")
        # B22 (2026-12-09): the demo project was a code file `atlas/retry.py`; the part's check
        # named board_view and was still refused as a script five times (the `.py` of the file
        # name matched), the direction step closed, and the film ran with NO blueprint. A word
        # that RUNS a checker (run_command, bash, python, node, ocr) is refused whatever else the
        # check says; a file name or the word "script" reads as a checker only when the check
        # names no look tool. A refusal names the word that triggered it.
        check = str(p.get("check") or "")
        named = [t for t in _LOOK_TOOLS if t in check]
        run_hit = _RUN_RE.search(check)
        file_hit = _FILE_RE.search(check)
        if run_hit or (file_hit and not named):
            trigger = (run_hit or file_hit).group(0)
            fix.append(f"part {pid}: check - name the look tool that shows it ({', '.join(sorted(_LOOK_TOOLS))}) "
                       f"and what you will see; no checker scripts (this check reads as one because of {trigger!r})")
        elif len(check.split()) < 3:
            fix.append(f"part {pid}: check - too short ({check[:60]!r}): name the look tool and what you "
                       "will see (e.g. 'board_view shows 6 plates in 3 regions')")
        elif not _CONCRETE_RE.search(check):
            fix.append(f"part {pid}: check - no number, size or exact words ({check[:60]!r}): give a count, "
                       "a size or the exact text you expect")
        elif not any(t in check for t in _LOOK_TOOLS):
            look = _look_tool_for(str(p.get("media") or ""), p.get("tools") or [])
            p["check"] = f"{check} (look with {look})"
            advice.append(f"part {pid}: check - added the look tool {look}")
        raw_tools = p.get("tools") or []
        if isinstance(raw_tools, str):
            raw_tools = re.split(r"[,;]", raw_tools)
        tools = []
        for t in raw_tools:
            # "board_film (camera moves)", "tools.video_edit", "Video_Edit" -> the tool name
            m = re.match(r"\s*(?:tools\.)?([A-Za-z_][A-Za-z0-9_]*)", str(t or ""))
            if m and m.group(1).lower() not in tools:
                tools.append(m.group(1).lower())
        real = [t for t in tools if t in known]
        if not real:
            fix.append(f"part {pid}: tools - which IRIS tools make it (the catalog in your brief)")
        for t in tools:
            if t not in known:
                near = difflib.get_close_matches(t, sorted(known), n=3, cutoff=0.4)
                note = f"part {pid}: no tool {t!r}" + (f" - did you mean {near}?" if near else "")
                # B8 (2026-12-08): a sound blueprint was refused twice over tool names and the
                # direction step gave up - the plan ran on the planner's sketch. A name that
                # is not an IRIS tool blocks only when the part names no real tool at all.
                (fix if not real else advice).append(note)
        p["tools"] = real or tools
    # Looks (2026-12-08): a look is a named set of choices (palette, grade, type, field,
    # elements), each part names one, and one look for the whole piece is flat. The count
    # comes from the structure (the acts), so this checks the floor, not a taste number.
    names: List[str] = []
    if isinstance(design, dict):
        looks = design.get("looks")
        if isinstance(looks, str):
            try:
                looks = json.loads(looks)
            except ValueError:
                looks = None
        if isinstance(looks, list):
            looks = {str(x): {} for x in looks}
        design["looks"] = looks if isinstance(looks, dict) else {}
        names = sorted(design["looks"])
        for lname, tok in design["looks"].items():
            if not isinstance(tok, dict) or not tok:
                fix.append(f"look {lname}: an object of tokens ({', '.join(sorted(_LOOK_KEYS))})")
                continue
            unknown = sorted(set(tok) - _LOOK_KEYS)
            if unknown:
                fix.append(f"look {lname}: unknown keys {unknown} - one of {sorted(_LOOK_KEYS)}")
            gr = tok.get("grade")
            if gr is not None:
                if not isinstance(gr, dict):
                    fix.append(f"look {lname}: grade - an object {{preset, contrast, saturation, "
                               "temperature, vignette, grain}} so the render can apply it")
                elif [k for k, v in gr.items() if k != "preset" and not isinstance(v, (int, float))]:
                    fix.append(f"look {lname}: grade numbers - every value except preset must be a number")
            for tkey in ("type", "elements"):
                if tok.get(tkey) is not None and not isinstance(tok.get(tkey), dict):
                    fix.append(f"look {lname}: {tkey} - an object so the layers can use it")
            bg = tok.get("background")
            if bg is not None and not re.fullmatch(r"#[0-9A-Fa-f]{6}", str(bg)):
                fix.append(f"look {lname}: background - a colour #rrggbb")
        _visual = bool(re.search(r"\b(video|film|promo|poster|image|page|board|scene|3d|motion)\b",
                                 str(bp.get("goal") or ""), re.I)) or any(
            str(p.get("media") or "").lower() in ("video", "image", "page", "board", "motion", "scene", "3d")
            for p in ids.values())
        if _visual:
            if len(names) < 2:
                fix.append("design.looks: name at least 2 looks, e.g. {ink-hero: {palette, grade, type}, "
                           "paper-detail: {...}} - one look for the whole piece is flat")
            for pid, p in ids.items():
                lk = str(p.get("look") or "").strip()
                if not lk:
                    fix.append(f"part {pid}: look - name the look from design.looks ({names or 'declare them first'})")
                elif names and lk not in names:
                    fix.append(f"part {pid}: look {lk!r} is not in design.looks ({names})")
            used = sorted({str(p.get("look")) for p in ids.values() if p.get("look")})
            if len(ids) >= 3 and len(used) < 2:
                fix.append(f"parts: use at least 2 different looks (now {used}) - one look for {len(ids)} "
                           "parts is monotone")
            if len(used) < 2:
                advice.append("looks: one look per act, adjacent acts differing on at least two rungs "
                              "(framing, hero element, field, grade, palette)")
    order: List[Dict[str, Any]] = []
    indeg = {pid: 0 for pid in ids}
    for pid, p in ids.items():
        after = [a for a in (p.get("after") or []) if isinstance(a, str)]
        bad = [a for a in after if a not in ids]
        if bad:
            fix.append(f"part {pid}: after names unknown parts {bad}")
        p["after"] = [a for a in after if a in ids and a != pid]
    # The result is handed over last. iris-567: the delivery named no part before it, ran first, and
    # exported an empty cut until its step gave up.
    last = ids.get(str(bp.get("deliver") or ""))
    if last is not None and not last["after"]:
        later, grew = {last["id"]}, True
        while grew:
            more = {pid for pid, p in ids.items() if pid not in later and later & set(p["after"])}
            later, grew = later | more, bool(more)
        last["after"] = [pid for pid in ids if pid not in later]
    for pid, p in ids.items():
        indeg[pid] = len(p["after"])
    ready = [pid for pid, n in indeg.items() if n == 0]
    while ready:
        cur = ready.pop(0)
        order.append(ids[cur])
        for pid, p in ids.items():
            if cur in p["after"]:
                indeg[pid] -= 1
                if indeg[pid] == 0:
                    ready.append(pid)
    if len(order) < len(ids):
        fix.append(f"parts: the after edges form a loop among {sorted(set(ids) - {p['id'] for p in order})}")
    deliver = str(bp.get("deliver") or "")
    if deliver not in ids:
        fix.append("deliver: name the part that hands the finished result to the user (export, page, file)")
    if ids and not any(set(p.get("tools") or []) & _REVIEW_TOOLS for p in ids.values()):
        advice.append("no part looks at the result (video_review, video_inspect, page_check, image_export, "
                      "board_view): make, look, push - two passes beat one")
    if not bp.get("taste"):
        advice.append("no recorded taste: derive it from the goal; board_blueprint op=seed is optional "
                      "for sparks or for reproducing an earlier piece")
    # Variety before choice (owner 2026-12-08: "more variety and creativity with the
    # blueprints"): the concepts the director weighed; the chosen one is `concept`.
    alts = [str(a) for a in (bp.get("alternatives") or []) if len(str(a).split()) >= 4]
    if len(alts) < 2:
        advice.append("alternatives: sketch 2-3 different concepts (structure, tone, look) before you "
                      "choose - list them; the chosen one is your concept")
    # Each key feature gets its own moment (owner 2026-12-08: "actually showing the individual
    # key features"). For a piece about a product, a blueprint names them and the part that
    # shows each one.
    if _PRODUCT_RE.search(str(bp.get("goal") or "")):
        feats = bp.get("features")
        if isinstance(feats, dict):
            feats = [dict(v, feature=k) if isinstance(v, dict) else {"feature": k, "how": str(v)}
                     for k, v in feats.items()]
        feats = [f for f in (feats or []) if isinstance(f, dict) and str(f.get("feature") or "").strip()]
        bp["features"] = feats
        if len(feats) < FEATURES_MIN:
            fix.append(f"features: at least {FEATURES_MIN} key features, each with its own moment - "
                       "[{feature, part: the part id that shows it, how: what the viewer sees it DO}]")
        for f in feats:
            name = str(f.get("feature"))[:40]
            # B13: one feature is often shown by several parts - a list (or "parts") is fine
            raw = f.get("part") if f.get("part") is not None else f.get("parts")
            plist = [_match_part(str(x), ids) for x in (raw if isinstance(raw, list) else [raw]) if x is not None]
            if not plist or any(x not in ids for x in plist):
                fix.append(f"features '{name}': part - the id(s) of the part(s) that show it ({sorted(ids)})")
            else:
                f["part"] = plist[0] if len(plist) == 1 else plist
            if len(str(f.get("how") or "").split()) < 4:
                fix.append(f"features '{name}': how - what the viewer sees this feature do, in a sentence")
    # The exploration (owner 2026-12-08): no medium is forced; instead the blueprint shows that
    # every style dimension was CONSIDERED for this piece - what it would bring, or why not here -
    # and which lenses (several may work together) it combines. B13/B14 promos were board footage
    # + text with the same effects every time; nothing in the plan had weighed the rest.
    exp = _flat_exploration(bp.get("exploration"))
    bp["exploration"] = exp
    thin = [d for d in EXPLORE if len(str(exp.get(d) or "").split()) < 4]
    if thin:
        fix.append("exploration: for each dimension, what it could bring to THIS piece (or why not here), in a "
                   "sentence with something concrete - missing or thin: " + ", ".join(thin) + ". Dimensions: "
                   + "; ".join(f"{d} ({h})" for d, h in EXPLORE.items() if d in thin))
    lenses = bp.get("lenses")
    if not (isinstance(lenses, list) and lenses) and not isinstance(lenses, str):
        advice.append("lenses: name the lens or lenses this piece combines (craft_guide lens=...) - several "
                      "styles can work together, one per department or blended")
    # Acts (2026-12-08): the piece's own gate per act - seconds, look, parts, check - so the
    # agent commits to a critic gate up front instead of judging at the end. Advice when
    # absent (old plans stay valid); refused when present and incomplete.
    acts = bp.get("acts")
    if acts is None:
        advice.append("acts: name each act {id, seconds: [start, end], look, parts, check} so each act "
                      "has its own gate (the deliver part runs them)")
    else:
        if isinstance(acts, dict):
            acts = [dict(v, id=v.get("id") or k) if isinstance(v, dict) else v for k, v in acts.items()]
        if not isinstance(acts, list):
            fix.append("acts: a list of {id, seconds: [start, end], look, parts: [part ids], check}")
            acts = []
        seen_parts = set()
        for i, a in enumerate(acts):
            if not isinstance(a, dict):
                fix.append(f"act {i}: an object {{id, seconds, look, parts, check}}")
                continue
            aid = str(a.get("id") or f"a{i + 1}")
            a["id"] = aid
            secs = a.get("seconds")
            try:
                ok_secs = (isinstance(secs, (list, tuple)) and len(secs) == 2
                           and float(secs[0]) < float(secs[1]))
            except (TypeError, ValueError):
                ok_secs = False
            if not ok_secs:
                fix.append(f"act {aid}: seconds - [start, end] in order")
            lk = str(a.get("look") or "")
            if names and lk not in names:
                fix.append(f"act {aid}: look - one of design.looks ({names})")
            aprts = [str(x) for x in (a.get("parts") or [])]
            bad = [x for x in aprts if x not in ids]
            if not aprts:
                fix.append(f"act {aid}: parts - which parts make this act")
            elif bad:
                fix.append(f"act {aid}: parts names unknown {bad}")
            seen_parts.update(x for x in aprts if x in ids)
            chk = str(a.get("check") or "")
            if len(chk.split()) < 3 or not _CONCRETE_RE.search(chk) or not any(t in chk for t in _LOOK_TOOLS):
                fix.append(f"act {aid}: check - measurable, naming a look tool and what you will see")
        if acts and ids and sorted(set(ids) - seen_parts):
            fix.append(f"acts: every part in one act - missing {sorted(set(ids) - seen_parts)}")
        for a, b in zip(acts, acts[1:]):
            if isinstance(a, dict) and isinstance(b, dict) and a.get("look") and a.get("look") == b.get("look"):
                advice.append(f"acts: {a.get('id')} and {b.get('id')} share look {a.get('look')} - vary one")
        bp["acts"] = acts
    return fix, advice, order


# the style dimensions a blueprint weighs (not a list to use - a list to consider)
EXPLORE = {
    "motion_design": "motion graphics: kinetic type, line draws, counters, callouts, shape animation - motion kit",
    "effects": "which accents, where, and why there (glow, grain, glitch, light leak, punch ...)",
    "transitions": "how shots hand over: cuts, match cuts, wipes, graphic transitions, sound bridges",
    "camera": "camera moves and angles, inside clips too: push, orbit, parallax, tracking, framing",
    "elements": "graphic elements and UI: shapes, lines, highlights, masks, lower thirds",
    "three_d": "Use low-poly for deliberate facets or physically based rendering for convincing materials. "
               "Build real geometry for changing viewpoints. Check light and surface detail against adjacent plates.",
    "images_2d": "Choose photorealism for observed detail, watercolor for expressive edges or vector for precision. "
                 "Record technique in design and source, export and reuse in part relationships.",
    "type": "type and fonts: faces, weights, sizes, how words move",
    "sound": "sound: music, design, voice, silence",
    "library": "the studio library: which items to start from (board_library) and what to save",
}


def _render(bp: Dict[str, Any], order: List[Dict[str, Any]]) -> str:
    lines = [f"# Blueprint: {bp.get('goal')}", "", f"**Concept:** {bp.get('concept')}"]
    if bp.get("audience"):
        lines.append(f"**Audience:** {bp['audience']}")
    if bp.get("taste"):
        lines.append(f"**Taste:** {json.dumps(bp['taste'], ensure_ascii=False)}")
    if bp.get("alternatives"):
        lines += ["", "## Concepts weighed"] + [f"- {a}" for a in bp["alternatives"]]
    if bp.get("lenses"):
        lines.append(f"**Lenses:** {bp['lenses'] if isinstance(bp['lenses'], str) else ', '.join(map(str, bp['lenses']))}")
    if bp.get("exploration"):
        lines += ["", "## Exploration (every dimension weighed)"] + [
            f"- **{k}:** {v}" for k, v in bp["exploration"].items()]
    lines += ["", "## Design system"] + [f"- **{k}:** {v}" for k, v in (bp.get("design") or {}).items()]
    if bp.get("features"):
        lines += ["", "## Key features (one moment each)"] + [
            f"- **{f.get('feature')}** - part {f.get('part')}: {f.get('how')}" for f in bp["features"]]
    lines += ["", "## Parts"]
    for p in order:
        dl = "".join(f"\n  - {d}" for d in p["details"])
        dl += "".join(f"\n  - Keep connected: {r}" for r in p.get("relationships", []))
        lines.append(f"### {p['id']} ({p.get('media') or '-'}){' - delivers' if p['id'] == bp.get('deliver') else ''}"
                     f"\n{p['make']}\n- tools: {', '.join(p['tools'])}\n- after: {', '.join(p['after']) or 'start'}"
                     f"\n- details:{dl}\n- check: {p['check']}")
    if bp.get("acts"):
        lines += ["", "## Acts (each with its own gate)"] + [
            f"- **{a.get('id')}** {a.get('seconds')} - look {a.get('look')} - parts {a.get('parts')} - "
            f"check: {a.get('check')}" for a in bp["acts"] if isinstance(a, dict)]
    lines += ["", "```json", json.dumps(bp, ensure_ascii=False, indent=1), "```"]
    return "\n".join(lines)


def _brief(bp: Dict[str, Any], address: str, left=()) -> str:
    design = "; ".join(f"{k}: {v}" for k, v in (bp.get("design") or {}).items())
    taste = ", ".join(f"{k}: {v}" for k, v in (bp.get("taste") or {}).items()) if isinstance(bp.get("taste"), dict) else ""
    text = (f"BLUEPRINT {address} - build your part to it exactly, down to the smallest detail.\n"
            f"Concept: {bp.get('concept')}\nAudience: {bp.get('audience') or '-'}"
            + (("\nThe plan left these open. Settle the ones your part touches and hold to them: " + "; ".join(left))
               if left else "")
            + f"\nDesign system: {design}"
            + (f"\nTaste: {taste}" if taste else ""))
    return text[:BRIEF_MAX]


def _goal_text(p: Dict[str, Any], address: str, delivers: bool, features=(), left=()) -> str:
    from .craft import SELF_REVIEW

    det = "\n".join(f"- {d}" for d in p["details"])
    if left:
        det += ("\nThe plan left these open. Decide each one BEFORE you make this part, as exactly as the "
                "details above, and look for it in the result:\n" + "\n".join(f"- {x}" for x in left))
    tools = set(p["tools"])
    if tools.intersection({"page_check", "image_export", "video_inspect"}):
        det += ("\nVerify one intended change and one invariant. In Workbench combine allowed reads in one "
                "script, keep the baseline, and check the values. If wrong, patch one cause at the version "
                "read, stop on a branch, then reopen and repeat the same check. Report unresolved gaps.")
        if "page_check" in tools:
            det += ("\nFor interactions use page_check(click, observe, expected_text) with CSS selectors. "
                    "Check each view's interaction.passed, problems and version. ok only means the check ran.")
        if "image_export" in tools:
            det += ("\nFollow board_open code_source to the JS plate. Compare rebuild source_pixels with "
                    "image_export export_pixels on the same PNG use. Verify the baseline revision and inspect the image.")
        if "video_inspect" in tools:
            det += ("\nInspect the actual export. Match from_version to the cut and compare loudness_lufs, "
                    "channels and duration with intent. A music source can have a longer tail.")
    if "scene_edit" in p["tools"]:
        det += ("\nBuild the whole part before refining it. Batch additions in objects and lights. "
                "Check a still at the intended camera angle. For motion check the key moments. "
                "Fix concrete faults together in one update, e.g. lights=[{id:'key', intensity:2}]. "
                "Once the part meets its brief, pass its address to the next step. Avoid repeated lighting studies.")
    if any(name.startswith(("image_", "blender_")) for name in p["tools"]):
        det += ("\nChoose the technique for the final viewing distance and next plate. Keep editable layers. "
                "For repeatable detail use JavaScript and Three.js on a code plate, image_edit from_code then "
                "rebuild (craft_guide medium=image topic=code-to-layers). "
                "For textured work, compare two small light or material studies first. "
                "If the silhouette needs depth, separate pigment from grayscale elevation. "
                "Pass named layer media as image and height_map on a scene_edit plane. "
                "Keep vector edges for type and marks. "
                "Does the assembled frame match in lighting, edge softness, texture scale and perspective? "
                "Inspect a close view and a changed camera angle where applicable.")
    if p.get("relationships"):
        det += "\nPreserve and verify in the composed result:\n" + "\n".join(
            f"- {r}" for r in p["relationships"])
    mine = [f for f in features or () if p["id"] in (f.get("part") if isinstance(f.get("part"), list)
                                                      else [str(f.get("part"))])]
    show = ("\nKey features this part SHOWS, each with its own moment:\n"
            + "\n".join(f"- {f.get('feature')}: {f.get('how')}" + "".join(
                f" | {key}: {str(f[key])[:180]}" for key in ("before", "result", "caption", "transition") if f.get(key))
                for f in mine)
            + "\nShow the starting state, the action and what becomes possible because of it. "
              "Keep the subject visible through the transition. Check the result without narration. "
              "Label the action at the moment it happens when captions are requested.") if mine else ""
    return (f"Make blueprint part '{p['id']}' on the board ({p.get('media') or 'media'}): {p['make']}\n"
            f"Every detail, exactly:\n{det}{show}\nTools: {', '.join(p['tools'])}\nDone when: {p['check']}"
            + ("\nInspect the result against these relationships. Repair the weakest mismatch at its source "
               "and recheck the same evidence. Say what could not be observed." if p.get("relationships") else "")
            + ("\n" + SELF_REVIEW if delivers or _REVIEW_TOOLS.intersection(p["tools"]) else "")
            + ("\nThis part DELIVERS the result. Verify the final artifact before handing it over. "
               "For a video plate run board_blueprint op=diff: no row may be missing, and every "
               "changed row needs a reason (repair the artifact, or write the blueprint again with the "
               "change). If the blueprint has acts, run each act's check as you finish that act."
               if delivers else "")
            + f"\n(Blueprint {address}; read it with board_blueprint op=read if you need the whole plan.)")


def _look_tool_for(media: str, tools) -> str:
    """The look tool that shows a part, from what it makes."""
    m = (media or "").lower() + " " + " ".join(str(t) for t in tools or [])
    for words, look in ((("page", "ui", "site", "web"), "page_check"),
                        (("image", "poster", "graphic still", "image_edit", "background"), "image_export"),
                        (("audio", "music", "sound", "beat", "voice"), "video_beats"),
                        (("board", "stage", "plate", "layout", "field"), "board_view")):
        if any(w in m for w in words):
            return look
    return "video_inspect"


_SCRIPT_RE = re.compile(r"\.py\b|\bpython\b|\bscripts?\b|run_command|\bbash\b|\bnode\s|\.js\b|\bocr\b", re.I)
# B22 (2026-12-09): the same rule in two strengths (see validate). A checker is something that
# RUNS; a file name alone may be the subject of the piece (a demo project's `retry.py`).
_RUN_RE = re.compile(r"\bpython\b|run_command|\bbash\b|\bnode\s|\bocr\b", re.I)
_FILE_RE = _SCRIPT_RE
_FIELDS = ("goal", "audience", "concept", "design", "taste", "parts", "deliver", "features", "alternatives",
           "exploration", "lenses", "acts")
_PRODUCT_RE = re.compile(r"\b(promo|product|launch|demo|explainer|showcase|walkthrough|tour|features?|"
                         r"advert|commercial|trailer)\b", re.I)
FEATURES_MIN = 3
_PART_ALIASES = ("steps", "shots", "scenes", "sections", "components", "elements", "plan")


def _match_part(ref: str, ids: Dict[str, Dict[str, Any]]) -> str:
    """A feature's part reference -> a part id. B14 (2026-12-08): 15 refusals - the features
    named parts by a longer name or their description ("p2 - stage the code", "the cut") while
    the ids were p1..p10. Exact id; an id the reference starts with or contains as a word; the
    part whose `make` shares the most words with it."""
    r = (ref or "").strip()
    if r in ids:
        return r
    low = r.lower()
    for pid in sorted(ids, key=len, reverse=True):
        if re.match(rf"{re.escape(pid.lower())}\b", low) or re.search(rf"\b{re.escape(pid.lower())}\b", low):
            return pid
    words = set(re.findall(r"[a-z]{4,}", low))
    best, score = r, 0
    for pid, p in ids.items():
        n = len(words & set(re.findall(r"[a-z]{4,}", str(p.get("make") or "").lower())))
        if n > score:
            best, score = pid, n
    return best if score >= 2 else r


def _parts_list(parts) -> List[Dict[str, Any]]:
    if isinstance(parts, str):
        try:
            parts = json.loads(parts)
        except ValueError:
            return []
    if isinstance(parts, dict):
        parts = [dict(v, id=v.get("id") or k) for k, v in parts.items() if isinstance(v, dict)]
    return [p for p in (parts or []) if isinstance(p, dict)]


def _merge_attempt(bp: Dict[str, Any], prev: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """A write may send only what it fixes. B9 (2026-12-08): after a fix list the direction
    step re-sent only the corrected parts, and the write was refused for a missing goal,
    concept and design - the fields it had already written. A write merges with this turn's
    last attempt (refused or accepted): a field left out keeps its last value; a part with a
    known id replaces that part in place, a new id is added, the others stay."""
    if not prev:
        return bp
    out = dict(bp)
    for k in ("goal", "audience", "concept", "design", "taste", "deliver", "features", "alternatives",
              "exploration", "lenses"):
        if k not in out and prev.get(k):          # left out keeps its value; sent empty stays empty
            out[k] = prev[k]
    given = _parts_list(bp.get("parts"))
    before = _parts_list(prev.get("parts"))
    if not given:
        out["parts"] = before
    elif before and len(given) < len(before) and {str(p.get("id")) for p in given} & {str(p.get("id")) for p in before}:
        # B13 (2026-12-08): a rewrite with RENAMED parts was appended to the old ones (13 ->
        # 24 -> 32 parts); a list sharing no id with the last attempt is a replacement.
        by_id = {str(p.get("id")): p for p in given}
        merged = [by_id.pop(str(p.get("id")), p) for p in before]
        out["parts"] = merged + list(by_id.values())
    return out


# Without these no step can follow the plan: what is made, from what, in which order, to one shared
# design system, and what the user gets. Everything else the standard asks for is a choice, and a choice
# is made best by the step that draws the part, looks at it and corrects it.
# MEASURED: iris-529 was refused about 45 times in 18 minutes and made no poster; iris-563 (a 10 s film)
# wrote its plan twice in full, 4.5 minutes each, over look keys and a still with no seconds.
_BLOCKS = ("parts: 2 to", "an object {id, make", "the id is used twice", "tools - which IRIS tools",
           "after names unknown", "form a loop", "deliver: name", "design: the shared system")
OPEN_MAX, OPEN_CHARS = 8, 260


def _open_points(fix: List[str], bp: Dict[str, Any], order: List[Dict[str, Any]]
                 ) -> Tuple[List[str], Dict[str, List[str]], List[str]]:
    """(fixes that block, the open points of each part, the open points of the whole piece).

    The detail standard stays whole: a point the plan left open reaches the step that makes the part as a
    decision to take before it draws, never as advice nobody reads."""
    by_id = {p["id"]: p for p in order}
    block: List[str] = []
    mine: Dict[str, List[str]] = {}
    shared: List[str] = []
    for f in fix:
        m = re.match(r"part ([^:]+): (.*)", f, re.S)
        part = by_id.get(m.group(1)) if m else None
        key = f.split(":", 1)[0]
        if (any(w in f for w in _BLOCKS) or (key in ("goal", "concept") and not bp.get(key))
                or (part is not None and m.group(2).startswith("make -") and not part.get("make"))):
            block.append(f)
        elif part is None:
            shared.append(f[:OPEN_CHARS])
        elif not (m.group(2).startswith("timing") and str(part.get("media") or "").lower() in ("image", "page")):
            mine.setdefault(part["id"], []).append(m.group(2)[:OPEN_CHARS])     # a still has no seconds
    return block, {k: v[:OPEN_MAX] for k, v in mine.items()}, shared[:OPEN_MAX]


def write(params: Dict[str, Any], ctx) -> Dict[str, Any]:
    from backend.workspace import board_tools as bt

    bp = params.get("blueprint")
    if isinstance(bp, str):
        try:
            bp = json.loads(bp)
        except ValueError:
            return bt._err("blueprint: a JSON object")
    if not isinstance(bp, dict):
        bp = {}
    # B10 (2026-12-08): writes were refused twice "2 to 12 parts" - the fields can arrive
    # next to `blueprint` (blueprint={goal...}, parts=[...]) or under another name.
    bp = dict(bp)
    for k in _FIELDS:
        if k not in bp and k in params:
            bp[k] = params[k]
    if "parts" not in bp:
        for alias in _PART_ALIASES:
            src = bp.get(alias) if alias in bp else params.get(alias)
            if src:
                bp["parts"] = src
                break
    rec = turn_record(ctx.turn_id)
    if rec.get("film") or rec.get("page"):
        sent = {**{k: params[k] for k in ("look", "facts", "beats", "interaction", "materials") if params.get(k)}, **bp}
        bp = {**(rec.get("attempt") or {}), **{k: v for k, v in sent.items() if v}}     # only what was named is resent
        _remember(ctx.turn_id, attempt=json.loads(json.dumps(bp, default=str)))
        return _write_short(bp, rec.get("film") or rec["page"], ctx)
    bp = _merge_attempt(bp, rec.get("attempt"))
    if not bp.get("taste") and rec.get("taste"):
        bp["taste"] = rec["taste"]
    if rec.get("seed") is not None:
        bp.setdefault("seed", rec["seed"])
    _remember(ctx.turn_id, attempt=json.loads(json.dumps(bp, default=str)))
    fix, advice, order = validate(bp)
    fix, open_parts, open_shared = _open_points(fix, bp, order)
    if fix:
        logger.info("[blueprint] write refused turn=%s fixes=%d: %s", ctx.turn_id, len(fix), " | ".join(fix[:8])[:900])
        return {"ok": False, "error": "no step can follow this plan yet. Write again and send ONLY the fields named "
                                      "here; the rest is kept",
                "fix": fix[:20], "advice": advice}
    open_points = [f"{pid}: {x}" for pid, xs in open_parts.items() for x in xs] + open_shared
    if open_points:
        logger.info("[blueprint] saved with %d open point(s) turn=%s: %s", len(open_points), ctx.turn_id,
                    " | ".join(open_points)[:900])
    for p in order:   # a part let through with a thin check still says how to look at it
        if not str(p.get("check") or "").strip():
            p["check"] = f"look at it with {_look_tool_for(str(p.get('media') or ''), p.get('tools') or [])}"
        if "relationships" in p:
            rel = p["relationships"] if isinstance(p["relationships"], list) else [p["relationships"]]
            p["relationships"] = [str(r).strip()[:300] for r in rel if str(r or "").strip()][:8]
    body = _render(bp, order)
    target = params.get("object_id") or rec.get("plate")
    if target:
        res = bt.board_update({"object_id": target, "body": body}, ctx)
    else:
        res = bt.board_add({"kind": "document", "title": f"Blueprint: {str(bp.get('goal'))[:60]}", "body": body}, ctx)
    if not res.get("ok"):
        return res
    address = res["address"]
    brief = _brief(bp, address, open_shared)
    with _lock:
        cur = _turns.setdefault(ctx.turn_id or "-", {"compiled": set()})
        done = cur["compiled"]
        new = [p for p in order if p["id"] not in done]
        goals = [{"id": p["id"], "goal": _goal_text(p, address, p["id"] == bp.get("deliver"), bp.get("features"),
                                                   open_parts.get(p["id"], ())),
                  "after": [a for a in p["after"]], "why": f"blueprint part {p['id']}", "origin": "blueprint",
                  "tools": list(p["tools"]), "check": p["check"]}
                 for p in new]
        done.update(p["id"] for p in new)
        if goals:
            _pending.setdefault(ctx.turn_id or "-", []).extend(goals)
            _pending.move_to_end(ctx.turn_id or "-")
            while len(_pending) > _TURNS_MAX:
                _pending.popitem(last=False)
    _remember(ctx.turn_id, plate=address, plate_version=res.get("version"), brief=brief, project=ctx.project_id)
    return {"ok": True, "address": address, "version": res.get("version"),
            "order": [p["id"] for p in order], "new_steps": [g["id"] for g in goals], "advice": advice,
            **({"open": open_points} if open_points else {}),
            "note": ("the new parts join the plan as steps when this step settles (in dependency order; "
                     "the plan's sketch steps that have not started give way to them). Every step sees the "
                     "design system as its brief. Revise: write again (same plate, a new version) - new "
                     "part ids become new steps.")}


# ── the short blueprint of a film (2026-12-16) ─────────────────────────────────
# Owner: "make free writing and blueprint work together one is for structure and the other is for creativity".
# The long form made a 10 s film into 4 to 9 parts and no film (iris-563, 566, 567). This one says WHAT the film
# is - look, facts, beats, materials - and never how to draw it. Each material becomes a finished plate, then ONE
# step writes the whole film around them. iris-577: the local model draws a crude desk by hand and builds a good
# one as a 3D scene, so the set is a material.
FILM_MATERIALS_MAX, FILM_MATERIALS_LONG, FILM_LONG_S = 3, 6, 20


_OWN_LOGO_RE = re.compile(r"(?i)\bxur[-_ ]?orb|\biris[-_ ]?(?:logo|orb)\b")


def film_materials_max(seconds: float) -> int:
    return FILM_MATERIALS_LONG if seconds > FILM_LONG_S else FILM_MATERIALS_MAX


def film_direction(seconds: float, music: bool = False) -> str:
    """What the direction step of a film is asked for."""
    long = seconds > FILM_LONG_S
    return (
        "Write the short blueprint of this film with ONE call: board_blueprint op=write. It says what the film is, never "
        "how to draw it. Decide one idea and one main subject. concept: the idea in a sentence. look: palette (hex "
        "colours), the one light source, the type. For a recurring subject define look.subject once: name, "
        "silhouette, proportions, face, exact colours and signature details. Each place is built separately. "
        "If the same foreground figure can travel unchanged, make it once as a transparent picture and leave "
        "space for it in every set. Otherwise use the same design wherever it appears. "
        "facts: copy requested dialogue and typed comments verbatim, "
        "even when the user allows original marketing copy elsewhere. Show the comment only when entered. "
        f"beats: {'six to ten' if long else 'three or four'}, each with its seconds [start, end], what it shows and what "
        "moves; together they fill the whole length, the first already moves. Give each sentence one beat only. "
        "Reserve a requested logo ending for the logo and name alone. For a change on screen, design the set "
        "in its BEFORE state. Show the same framing before and after the edit so the viewer sees its effect. "
        + ("Something new happens at least every five seconds, and one moment is clearly the biggest"
           + (": it falls on the drop of the music, about a quarter of the way in. " if music else ". ") if long else "")
        + "materials: what the film must have before it can be made, whether the user gave it or not. "
        + ("One for each place the film visits" if long else "Normally ONE: the set")
        + ", as a 3D scene of the whole place with its objects and characters (kind scene). Choose a scene for anything "
        "with a body: rendered surfaces, light and shadow give it the look of an animated feature, and the same thing "
        "drawn from flat shapes looks like clip art. Add a picture (kind picture) only for a thing that moves by itself "
        "in front of a set or a mark the film needs; "
        f"{film_materials_max(seconds)} materials at most, none when the film is only type and shape. "
        + ("When the camera travels from place to place, say in each scene's make where the next place is hidden in it (a "
           "window, a screen, a globe, a picture on the wall). Keep controls and captions clear of that opening. "
           "For a pullback to the work, arrange the actual earlier images as plates in the film instead of "
           "building a new scene with imitations. " if long else "")
        + "The IRIS logo (the XurOrb) is ready and alive in every film: never make it or list it. "
        "If the user names or brings a plate, find it with board_read and give its address as use: it is then used as it "
        "is. make: in two or three sentences what the material shows: each thing with the parts that make it "
        "recognisable, its real surfaces, the main light and the rim light, what is near, in the middle and far, and the "
        "empty side left for the words. Keep editable lettering in facts and beats, separate from scenery.")


def expect_film(turn_id: Optional[str], *, seconds: float, size: str, title: str, music: bool = False) -> None:
    """This turn's blueprint is the short one of a film."""
    _remember(turn_id, film={"seconds": seconds, "size": size, "title": title, "music": bool(music)})


def page_direction(turn_id: Optional[str], title: str) -> str:
    _remember(turn_id, page={"title": title})
    return ("Save a short board_blueprint op=write for the requested page or browser game. Give its concept, "
            "look, exact facts and materials (up to two pictures or scenes to make, [] if drawn in HTML). "
            "For an interaction, plan one meaningful click: click and observe are CSS selectors, expected_text "
            "is the exact visible result. A game needs a playable loop and a start or restart action. "
            "Use an empty interaction object for a static page. The next step writes the whole page.")


def film_score(ctx, seconds: float, wanted: str = "", *, mood: str = "") -> Dict[str, Any]:
    """The music of a film: the track on the board (the one named, else the newest), or a made bed, and the part of it
    whose drop falls about a quarter of the way in. {} when there is none to use."""
    from backend.workspace import video_tools as vt
    from backend.workspace.board_service import get_board_service
    from backend.workspace.media import beats

    try:
        ref = wanted
        if not ref:
            board = get_board_service().read(ctx.project_id)
            tracks = [o for o in board["objects"] if o["kind"] == "audio"]
            blob = (board["heads"].get(tracks[-1]["id"]) or {}).get("blob") if tracks else None
            ref = vt._mname(blob["sha256"]) if blob else ""
        if not ref:
            from backend.workspace.media.reel import MUSIC_MOODS

            ref = vt.video_music({"seconds": seconds, "mood": mood if mood in MUSIC_MOODS else None}, ctx).get("media") or ""
        grid = beats.analyze(str(vt._media_path(ctx, ref)))
    except Exception as exc:  # noqa: BLE001 - the film is made without music, and says so
        logger.warning("[blueprint] no music for the film turn=%s: %r", ctx.turn_id, exc)
        return {}
    step, bars = float(grid.get("beat_seconds") or 0.5), grid.get("bars") or [0.0]
    latest = max(0.0, float(grid["duration"]) - seconds)
    best = None
    for drop in grid.get("drops") or []:
        for bar in bars:
            if 0 <= bar <= latest and 0 < drop - bar < seconds * 0.6:
                off = abs((drop - bar) / seconds - 0.27)
                if best is None or off < best[0]:
                    best = (off, bar, drop - bar)
    start, drop_at = (best[1], round(best[2], 2)) if best else (min(bars[0], latest), None)
    parts = [{"at": round(max(0.0, x["start_bar"] - start), 2), "energy": x["energy"]} for x in grid.get("sections") or []
             if x["end"] > start and x["start"] < start + seconds]
    return {"src": ref, "in": round(start, 3), "bpm": grid.get("bpm"), "beat": round(step, 4), "drop_at": drop_at,
            "parts": parts}


def score_text(score: Dict[str, Any]) -> str:
    if not score:
        return ""
    return (f"Music: {score['bpm']:g} bpm from 0 s, so a beat every {score['beat']:g} s and a bar every "
            f"{score['beat'] * 4:g} s. " + (f"It drops at {score['drop_at']:g} s: the biggest moment of the film lands "
                                            "exactly there. " if score.get("drop_at") else "")
            + "Parts: " + ", ".join(f"{x['energy']} from {x['at']:g} s" for x in score["parts"])
            + ". Move the beats of the plan to the nearest bar. The track is added for you.")


def focus_film_plan(tools, messages, seconds: int):
    """After reading the only reference, keep the local writer on the short film form."""
    last = messages[-1]
    if last.get("role") != "tool" or last.get("name") != "board_open":
        return None
    menu = {t["function"]["name"]: t for t in tools if "function" in t}
    if set(menu) != {"board_read", "board_open", "board_blueprint"}:
        return None
    plan = menu["board_blueprint"]
    schema = plan["function"].get("parameters", {}).get("properties", {}).get("blueprint", {})
    if not {"beats", "materials"} <= schema.get("properties", {}).keys():
        return None
    try:
        ref = json.JSONDecoder().raw_decode(str(last.get("content", "")).lstrip())[0]
    except ValueError:
        return None
    if not isinstance(ref, dict) or not ref.get("ok") or ref.get("kind") != "image":
        return None
    addresses = {a for m in messages if m.get("name") == "board_read"
                 for a in re.findall(r"obj:[a-f0-9]{12}", str(m.get("content", "")))}
    if len(addresses) != 1 or ref.get("address") not in addresses:
        return None
    # Never mutate the shared tool catalog or the conversation history.
    from copy import deepcopy
    if not FILM_LONG_S < seconds <= 60:
        return None
    fn = deepcopy(plan["function"])
    fields = fn["parameters"]["properties"]["blueprint"]["properties"]
    fn["strict"] = True
    fields["beats"].update(minItems=2, maxItems=10, description=f"Six to ten distinct shots. End exactly at {seconds} seconds. Stop the list there.")
    fields["materials"]["items"]["properties"]["use"]["description"] = (
        "Empty string for a new material. Only a separate existing picture gets its board address.")
    return {"type": "function", "function": fn}, (
        f"The references are ready. Write board_blueprint now. Six beats spanning the full {seconds} seconds. "
        "Use the empty string for use on each new scene. Add the opened image as a separate picture with "
        "its own id and use address. Use short concrete sentences. Do not calculate camera paths or write code.")


def film_tool(tool: Dict[str, Any], *, page: bool = False) -> Dict[str, Any]:
    """board_blueprint as the film's direction step sees it: only the fields of the short form."""
    def obj(props, required):
        return {"type": "object", "properties": props, "required": required}

    text = {"type": "string"}
    pair = {"type": "array", "items": {"type": "number"}, "minItems": 2, "maxItems": 2}
    schema = {"type": "function", "function": {
        "name": tool["function"]["name"], "description": "Save the film's short blueprint (op=write).",
        "parameters": obj({
            "op": {"type": "string", "enum": ["write"]},
            "blueprint": obj({
                "concept": text,
                "look": obj({"palette": {"type": "array", "items": text}, "light": text, "type": text, "subject": text},
                            ["palette", "light", "type"]),
                "facts": {"type": "array", "items": text},
                "beats": {"type": "array", "items": obj({"seconds": pair, "shows": text, "moves": text},
                                                        ["seconds", "shows", "moves"])},
                "materials": {"type": "array", "maxItems": FILM_MATERIALS_LONG, "items": obj(
                    {"id": text, "kind": {"type": "string", "enum": ["scene", "picture"]}, "make": text,
                     "use": {"type": "string", "description": "the obj: address of a plate that is already there"}},
                    ["id", "kind", "make"])}},
                ["concept", "look", "facts", "beats", "materials"])}, ["op", "blueprint"])}}
    if page:
        schema["function"]["description"] = "Save the short blueprint for the page or game."
        bp = schema["function"]["parameters"]["properties"]["blueprint"]
        del bp["properties"]["beats"]
        bp["properties"]["interaction"] = obj({"click": text, "observe": text, "expected_text": text}, [])
        bp["properties"]["materials"]["maxItems"] = 2
        bp["required"].remove("beats")
        bp["required"].append("interaction")
    else:
        from backend.workspace.media.reel import MUSIC_MOODS

        schema["function"]["parameters"]["properties"]["blueprint"]["properties"]["music_mood"] = {
            "type": "string", "enum": list(MUSIC_MOODS), "description": "Mood for an original score when music is requested."}
    return schema


def _list(value: Any) -> List[Any]:
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except ValueError:
            return [value] if value.strip() else []
    if isinstance(value, dict):
        value = [dict(v, id=v.get("id") or k) if isinstance(v, dict) else v for k, v in value.items()]
    return value if isinstance(value, list) else []


def _film_beats(raw: Any, seconds: float) -> List[Dict[str, Any]]:
    """The beats in order, laid end to end over the film's length."""
    beats = []
    for b in _list(raw):
        if not isinstance(b, dict) or not str(b.get("shows") or "").strip():
            continue
        s = b.get("seconds")
        if isinstance(s, str):
            s = re.findall(r"\d+(?:\.\d+)?", s)
        try:
            start, end = float(s[0]), float(s[1])
        except (TypeError, ValueError, IndexError, KeyError):
            start = end = -1.0
        beats.append({"start": start, "end": end, "shows": str(b["shows"]).strip()[:300],
                      "moves": str(b.get("moves") or "").strip()[:300]})
    if any(b["end"] <= b["start"] or b["start"] < 0 for b in beats):
        for i, b in enumerate(beats):       # no usable times: equal shares
            b["start"], b["end"] = seconds * i / len(beats), seconds * (i + 1) / len(beats)
    beats.sort(key=lambda b: b["start"])
    if beats:
        scale, at = seconds / beats[-1]["end"], 0.0
        for b in beats:
            b["start"], b["end"] = round(at, 1), round(max(at + 0.1, b["end"] * scale), 1)
            at = b["end"]
    return beats


def _write_short(bp: Dict[str, Any], spec: Dict[str, Any], ctx) -> Dict[str, Any]:
    """Compile the short blueprint into materials followed by one complete program."""
    from backend.workspace import board_tools as bt
    from backend.workspace import video_tools as vt
    from backend.workspace.board_service import BoardError

    page = "seconds" not in spec
    final = "page" if page else "film"
    seconds, title = float(spec.get("seconds", 0)), spec["title"]
    beats = [] if page else _film_beats(bp.get("beats"), seconds)
    interaction = bp.get("interaction") or {}
    facts = [str(f).strip()[:160] for f in _list(bp.get("facts")) if str(f).strip()][:8]
    look = bp.get("look") or bp.get("design") or {}
    fix = []
    if len(str(bp.get("concept") or "").split()) < 4:
        fix.append(f"concept: the one idea of the {final} in a sentence")
    if page and interaction:
        keys = ("click", "observe", "expected_text")
        if not isinstance(interaction, dict) or not all(isinstance(interaction.get(k), str)
                and 0 < len(interaction[k].strip()) <= 300 for k in keys):
            fix.append("interaction: click and observe selectors and expected_text")
        else:
            interaction = {k: interaction[k].strip() for k in keys}
    if not page and len(beats) < 2:
        fix.append("beats: at least two, each {seconds: [start, end], shows, moves}")
    made: Dict[str, Dict[str, str]] = {}
    to_make: List[Dict[str, str]] = []
    for i, m in enumerate(_list(bp.get("materials"))):
        if not isinstance(m, dict):
            continue
        mid = re.sub(r"[^A-Za-z0-9_-]+", "-", str(m.get("id") or "")).strip("-")[:32] or f"m{i + 1}"
        if mid == final or mid in made or any(t["id"] == mid for t in to_make):
            mid = f"{mid}-{i + 1}"
        make, use = str(m.get("make") or "").strip()[:700], str(m.get("use") or "").strip()
        if make and re.fullmatch(r"(?i)(?:obj:|media:)?(?:new|none|null|n/?a|todo|tbd|make|create|-+)?", use):
            use = ""        # "obj:new", "none", "-": not an address, so it is to be made (iris-581)
        if not page and not use and _OWN_LOGO_RE.search(mid):
            logger.info("[blueprint] the IRIS logo is ready, not made turn=%s", ctx.turn_id)
            continue        # the film draws the living orb with iris.xurorb; iris-581 invented another one
        if use:
            try:
                made[mid] = {"ref": use, "path": str(vt._media_path(ctx, use)), "make": make}
            except BoardError as exc:
                fix.append(f"material {mid}: use - {exc}")
        elif len(make.split()) >= 4 and len(to_make) < (2 if page else film_materials_max(seconds)):
            to_make.append({"id": mid, "make": make, "kind": "scene" if m.get("kind") == "scene" else "picture"})
    if fix:
        logger.info("[blueprint] %s write refused turn=%s: %s", final, ctx.turn_id, " | ".join(fix)[:600])
        return {"ok": False, "error": f"no {final} can be made from this yet. Write again and send ONLY the fields named "
                                      "here; the rest is kept", "fix": fix}
    # Palette, light and type already used 597 of the shared 600 characters in iris-611.
    # Keep the recurring subject intact across the separately composed sets and the edit.
    subject = str(look.get("subject") or "").strip()[:400] if isinstance(look, dict) else ""
    look_text = ("; ".join(f"{k}: {', '.join(map(str, v)) if isinstance(v, list) else v}"
                           for k, v in look.items() if k != "subject")
                 if isinstance(look, dict) else str(look))[:600]
    if subject:
        look_text += f". Same design whenever present: {subject}"
    plan = "\n".join(f"- {b['start']:g} to {b['end']:g} s: {b['shows']}" + (f" Moves: {b['moves']}" if b["moves"] else "")
                     for b in beats)
    listed = ([f"- **{m['id']}** ({m['kind']}): {m['make']}" for m in to_make]
              + [f"- **{k}**: {v['ref']} (already there)" for k, v in made.items()]) or ["- none"]
    body = "\n".join([f"# Blueprint: {title}", "", f"**Idea:** {bp['concept']}", "", f"**Look:** {look_text}", "",
                      "## Facts", *([f"- {f}" for f in facts] or ["- none"]), "",
                      "## Interaction" if page else f"## Beats ({seconds:g} s)", str(interaction) if page else plan, "",
                      "## Materials", *listed])
    # Keep the submitted direction (including unabridged material descriptions) and
    # the normalized step ids. Only the compiled brief needs prompt-size limits.
    structured = {**bp, "deliver": final, "request": spec, "timeline": beats,
                  "parts": [*to_make, {"id": final, "after": [m["id"] for m in to_make]}]}
    body += "\n\n```json\n" + json.dumps(structured, ensure_ascii=False) + "\n```"
    rec = turn_record(ctx.turn_id)
    res = (bt.board_update({"object_id": rec["plate"], "body": body}, ctx) if rec.get("plate") else
           bt.board_add({"kind": "document", "title": f"Blueprint: {title}"[:80], "body": body}, ctx))
    if not res.get("ok"):
        return res
    score = film_score(ctx, seconds, mood=bp.get("music_mood", "")) if spec.get("music") else {}
    goals = []
    for m in to_make:
        scene = m["kind"] == "scene"
        size = "landscape" if page else "4k" if spec["size"] == "landscape" else spec["size"]
        start = (f"Create the 3D scene that is a place in a film, size {size}, and render its still. It must look like a "
                 "frame of a modern animated feature: full, rounded forms, every object and character built from many "
                 "parts, real materials, one warm main light, a cool rim light that cuts each thing from the dark behind "
                 "it, small things near the camera and something far away. Nothing may look like a plain box or a bare "
                 "wall. " if scene
                 else "Create one picture of a single thing for a film: the thing alone, whole and large in the frame, on "
                      "a transparent ground. ")
        if page:
            start = "Make one finished illustration for a web page. " + ("Render a scene still. " if scene else "")
        goals.append({
            "id": m["id"], "after": [], "origin": "blueprint", "why": f"{final} material {m['id']}", "critical": False,
            "tools": ["scene_edit", "scene_render"] if scene else ["board_add", "image_edit", "image_export"],
            "output": "scene_still" if scene else "code_image",
            "spec": {"part": m["id"], "title": f"{title} - {m['id']}", "size": size if scene else "1024x1024"},
            "goal": f"{start}{m['make']} Look: {look_text}. No words, letters or logos in it: the {final} adds them."})
    if page:
        goals.append({"id": "page", "after": [m["id"] for m in to_make], "soft": True, "origin": "blueprint",
                      "why": "the interactive page", "tools": ["board_add", "board_update", "page_check"],
                      "output": "web_page", "spec": {"title": title, "interaction": interaction},
                      "goal": f"Make {title}. {bp['concept']} Look: {look_text}. Facts: {'; '.join(facts)}. "
                              f"Implement this interaction: {interaction}."})
    else:
        goals.append({
            "id": "film", "after": [m["id"] for m in to_make], "soft": True, "origin": "blueprint", "why": "the film",
            "tools": ["board_add", "video_graphic", "video_edit", "video_export"], "output": "short_film",
            "spec": {"part": "film", **spec, "score": score},
            "goal": (f"Make the film {title}, {seconds:g} seconds.\nIdea: {bp['concept']}\nLook: {look_text}\n"
                     f"Facts, word for word: {'; '.join(facts) or 'none'}\nBeats:\n{plan}\n"
                     "Use the user's exact wording for typed or spoken lines if this plan paraphrases them. "
                     "Keep supplied controls separate from scenery and show each message once.") + (f"\n{score_text(score)}" if score else "")})
    with _lock:
        cur = _turns.setdefault(ctx.turn_id or "-", {"compiled": set()})
        new = [g for g in goals if g["id"] not in cur["compiled"]]
        cur["compiled"].update(g["id"] for g in new)
        if new:
            _pending.setdefault(ctx.turn_id or "-", []).extend(new)
            _pending.move_to_end(ctx.turn_id or "-")
            while len(_pending) > _TURNS_MAX:
                _pending.popitem(last=False)
    _remember(ctx.turn_id, plate=res["address"], plate_version=res.get("version"),
              brief="", project=ctx.project_id, made=made)
    logger.info("[blueprint] %s saved turn=%s beats=%d to_make=%s ready=%s", final, ctx.turn_id, len(beats),
                [(m["id"], m["kind"]) for m in to_make], list(made))
    return {"ok": True, "address": res["address"], "version": res.get("version"), "order": [g["id"] for g in goals],
            "note": f"Saved. The materials and then the {final} are made next, as their own steps. Finish this step."}


def note_made(turn_id: Optional[str], part: str, ref: str, path: str = "", make: str = "", *,
              visible_bounds: Optional[Dict[str, Any]] = None) -> None:
    """A material is ready: the film step draws it by this reference."""
    with _lock:
        rec = _turns.get(turn_id or "-")
        if rec is not None and part and ref:
            material = {"ref": ref, "path": path, "make": make[:300]}
            if visible_bounds:
                material["visible_bounds"] = visible_bounds
            rec["made"] = {**(rec.get("made") or {}), part: material}


INVENTORY_MAX = 1800
COMPOSITION_SUMMARY_MAX = 700


def _composition_summary(turn_id: Optional[str], project: str, catalog=None) -> str:
    """A small, current composition brief for a later node (REQ-26), never a render."""
    try:
        from backend.workspace import composition

        state = composition.snapshot(project, turn_id=turn_id, catalog=catalog)
    except Exception as exc:  # noqa: BLE001 - the address/media inventory still stands
        logger.debug("[blueprint] composition summary skipped: %r", exc)
        return ""
    roots = state.get("roots") or []
    comp = state.get("composition") or {}
    if not roots and not state.get("error"):
        return ""
    lines = [f"COMPOSITION STATE (board rev {state.get('rev')}):"]
    if comp.get("id"):
        line = (f"- {comp['id']}@v{comp.get('version')}: {comp.get('total_s', '?')} s, "
                f"{len(comp.get('shots') or [])} shots, {len(comp.get('layers') or [])} layers; "
                f"cuts {comp.get('cuts') or []}")
        beat = comp.get("beat") or {}
        if beat:
            line += (f"; beat aligned {beat.get('aligned_share'):.0%}, "
                     f"median drift {beat.get('offset_p50_s')} s")
        if comp.get("error"):
            line += f"; ERROR {comp['error']}"
        lines.append(line)
    elif roots:
        lines.append("- choose a root explicitly: " + ", ".join(
            f"{r['id']}@v{r.get('head_version')}" for r in roots))
    for use in state.get("graphic_sources", []):
        for row in use.get("inputs", []):
            if row.get("id"):
                lines.append(f"- {use['code_plate']} uses {row['id']}@v{row['version']} ({row['status']})")
            else:
                lines.append(f"- {row['ref']}: {row['status']} origin")
        if use.get("status") in {"changed", "unavailable", "unknown"}:
            current = use.get("current_version")
            lines.append(f"- {use['group']}[{use['index']}] uses {use['code_plate']} "
                         f"v{use['code_version'] or '?'}, source {use['status']}"
                         + (f" at v{current}" if current else "") + ". Check intent before replacing.")
    for ref in state.get("references", []):
        if ref.get("status") in {"changed", "unavailable", "missing"}:
            lines.append(f"- uses {ref['ref']}: source {ref['status']}"
                         + (f" (now v{ref['current_version']})" if ref.get("current_version") else "")
                         + ". Re-pin only if the newer version is intended.")
    for comment in (state.get("user_intent") or {}).get("open_comments") or []:
        lines.append(f"- comment {comment.get('object_id')}@v{comment.get('version')}: {comment.get('text')}")
    for export in state.get("exports") or []:
        if export.get("stale"):
            lines.append(f"- STALE export {export.get('id')}: from v{export.get('from_version')}, "
                         f"current v{export.get('current_version')}")
    for source in state.get("sources") or []:
        if not source.get("available"):
            lines.append(f"- unavailable source: {source.get('id')}")
    if state.get("truncated"):
        lines.append(f"- state truncated; omitted: {state.get('omitted')}")
    return "\n".join(lines)[:COMPOSITION_SUMMARY_MAX]


def inventory(turn_id: Optional[str]) -> str:
    """What is on the board now - the content plates (address, kind, title) and the media this
    board's tools made (media:<name>) - for a blueprint step's brief. B5 (2026-12-07): part
    steps spent their calls finding what earlier parts made (board_find x10 in one attempt,
    recall_memory for "p2-beatmap"); the board itself is the record. Never raises."""
    project = turn_record(turn_id).get("project")
    if not project:
        return ""
    try:
        from backend.workspace import board_tools as bt
        from backend.workspace.board_service import get_board_service

        data = get_board_service().read(project)
        lines = []
        for o in data["objects"]:
            if o.get("kind") == "task" and (o.get("source") or {}).get("card_id"):
                continue                                   # plan cards are the plan, not content
            if (o.get("layout") or {}).get("parked"):
                continue
            lines.append(f"- {bt._addr(o['id'])} {o.get('kind')}: {str(o.get('title') or '')[:70]}")
        media: List[str] = []
        catalog = {}
        try:
            from backend.workspace.video_tools import media_index

            ctx = bt.BoardToolContext(project_id=project, turn_id=turn_id)
            media = []
            catalog = media_index(ctx)
            for name, info in list(catalog.items())[-14:]:
                info = info or {}
                label = info.get("save_as") or (f"from {info['design']}" if info.get("design") else "")
                media.append(f"- {name} ({info.get('tool', '?')}{': ' + str(label)[:50] if label else ''})")
        except Exception:  # noqa: BLE001 - the plates alone still help
            media = []
        text = "ON THE BOARD NOW (use these addresses; do not search for them):\n" + "\n".join(lines[:40])
        if media:
            text += "\nMEDIA MADE SO FAR (pass these names to the media tools):\n" + "\n".join(media)
        summary = _composition_summary(turn_id, project, catalog)
        suffix = (("\n" + summary) if summary else "") + "\n" + BATCH_NOTE
        return text[:max(0, INVENTORY_MAX - len(suffix))] + suffix
    except Exception:  # noqa: BLE001
        return ""


def read(params: Dict[str, Any], ctx) -> Dict[str, Any]:
    from backend.workspace import board_tools as bt

    target = params.get("object_id") or turn_record(ctx.turn_id).get("plate")
    if not target:
        docs = [o["id"] for o in bt.get_board_service().read(ctx.project_id)["objects"]
                if o["kind"] == "document" and o["title"].startswith("Blueprint: ")]
        if len(docs) > 1:
            return bt._err("Choose a blueprint by object_id.", candidates=docs[:12])
        target = docs[0] if docs else None
    if not target:
        return bt._err("no blueprint for this turn yet: op=write first (op=catalog and op=seed help)")
    got = bt.board_open({"object_id": target}, ctx)
    if not got.get("ok"):
        return got
    body = str(((got.get("plate") or {}).get("body")) or got.get("body") or got.get("content") or "")
    m = re.search(r"```json\n(.*?)\n```", body, re.S)
    if m:
        try:
            return {"ok": True, "address": bt._addr(bt._oid(target, ctx)), "blueprint": json.loads(m.group(1))}
        except ValueError:
            pass
    return {"ok": True, "address": str(target), "text": body[:6000],
            **({"truncated": True, "next": "board_open object_id for the full text"} if len(body) > 6000 else {})}


def _hexes(value) -> set:
    return {h.lower() for h in re.findall(r"#[0-9a-fA-F]{3,8}\b", json.dumps(value, default=str))}


def _diff_video(bp: Dict[str, Any], obj: Dict[str, Any], prog: Dict[str, Any],
                export: Optional[Dict[str, Any]], measured: Optional[Dict[str, Any]] = None) -> List[Dict[str, Any]]:
    """Claim-to-evidence rows for a video plate: the program against its export and the
    blueprint's machine-readable promises. 2026-12-08 (B19): the export was built from cut
    v25 while the agent read v28, and the cut's duck/SFX/voice/LUFS disagreed with the plan.
    `measured` (from the export file) holds size, fps and lufs when the file is on disk."""
    from backend.workspace.media import reel

    measured = measured or {}
    rows: List[Dict[str, Any]] = []

    def row(claim: str, planned: Any, found: Any, status: str, evidence: str = "") -> None:
        rows.append({"claim": claim, "planned": planned, "found": found, "status": status,
                     **({"evidence": evidence} if evidence else {})})

    total = round(reel.total_length(prog), 2)
    meta = (export or {}).get("meta") or {}
    exp_id = str((export or {}).get("id") or "")
    row("export plate", "one export of this cut", exp_id or "none", "aligned" if export else "missing")
    if export:
        cur = int(obj.get("head_version") or 0)
        made = meta.get("from_version")
        row("export from version", f"v{cur} (the cut now)", f"v{made}",
            "aligned" if made == cur else "changed",
            "export the cut again - the file is older than the program" if made != cur else "")
        if meta.get("duration") is not None:
            ed = float(meta["duration"])
            row("duration", f"{total} s (program)", f"{ed:.2f} s (export)",
                "aligned" if abs(ed - total) <= 0.3 else "changed")
    size = list(prog.get("size") or [])
    if measured.get("size") and size:
        ok = list(measured["size"]) == size and abs(float(measured.get("fps") or 0)
                                                   - float(prog.get("fps") or 0)) < 0.5
        row("size/fps", f"{size[0]}x{size[1]} {prog.get('fps')} fps",
            f"{measured['size'][0]}x{measured['size'][1]} {measured.get('fps')} fps",
            "aligned" if ok else "changed")
    target = float((prog.get("mix") or {}).get("loudness", -14))
    if measured.get("lufs") is not None:
        lufs = float(measured["lufs"])
        row("loudness", f"{target} LUFS", f"{lufs:.1f} LUFS",
            "aligned" if abs(lufs - target) <= 1.5 else "changed")
    cues = {"music": 1 if prog.get("music") else 0,
            "sfx": len(prog.get("audio") or []),
            "voice": sum(1 for it in prog.get("items") or [] if it.get("voice"))}
    row("sound", "what the blueprint's sound says", ", ".join(f"{k} {v}" for k, v in cues.items() if v) or "none",
        "unverifiable", "the plan's sound text is not machine-readable yet - a human or the critic compares it")
    parts = {str(p.get("id")): p for p in _parts_list(bp.get("parts"))}
    deliver = str(bp.get("deliver") or "")
    row("deliver part", "a part in the plan", deliver or "none",
        "unverifiable" if not bp else "aligned" if deliver in parts else "missing")
    for f in bp.get("features") or []:
        if not isinstance(f, dict):
            continue
        raw = f.get("part") if f.get("part") is not None else f.get("parts")
        plist = [str(x) for x in (raw if isinstance(raw, list) else [raw])]
        bad = [x for x in plist if x not in parts]
        row(f"feature '{str(f.get('feature'))[:32]}'", str(f.get("how") or "show the feature")[:240],
            "planned in " + (", ".join(plist) or "no part"),
            "missing" if bad else "unverifiable", f"unknown part(s) {bad}" if bad else
            "A plan link cannot prove the viewer saw it. Inspect the action and result in the current cut "
            "and cite the time range." + (f" Check caption: {str(f['caption'])[:180]}" if f.get("caption") else ""))
    wanted = _hexes(bp.get("design"))
    if wanted:
        body = json.dumps(prog, default=str).lower()
        unused = sorted(h for h in wanted if h not in body)
        row("design palette", f"{len(wanted)} hex values", f"{len(wanted) - len(unused)} in the program",
            "aligned" if not unused else "changed", ("not used: " + ", ".join(unused[:8])) if unused else "")
    return rows


def diff(params: Dict[str, Any], ctx) -> Dict[str, Any]:
    """op=diff: the blueprint against the made video, as rows a step can act on. The agent
    either repairs the artifact or writes the blueprint again with the change and a reason."""
    from pathlib import Path

    from backend.workspace import board_tools as bt
    from backend.workspace import video_tools as vt
    from backend.workspace.board_service import BoardError, get_board_service
    from backend.workspace.media import ffmpeg as ff
    from backend.workspace.media import reel

    data = get_board_service().read(ctx.project_id)
    plate = str(params.get("video") or "")
    if not plate:
        from backend.workspace import composition

        state = composition.snapshot(ctx.project_id, turn_id=ctx.turn_id)
        plate = str((state.get("composition") or {}).get("id") or "")
    if not plate:
        return bt._err("no unique video plate to diff: make one first, name it in the blueprint deliver "
                       "target, or pass video=<address>", fix=["pass video=<address> when several cuts exist"])
    try:
        obj, prog = vt._load(ctx, plate)
    except BoardError as exc:
        return bt._err(str(exc))
    export = next((o for o in data["objects"] if o["id"] == f"{obj['id']}-export"), None)
    if export:
        # the export's path/from_version/duration live on its head version, not the object row
        head = data["heads"].get(export["id"]) or {}
        export = dict(export, meta=head.get("meta") or export.get("meta") or {})
    measured: Dict[str, Any] = {}
    path = str(((export or {}).get("meta") or {}).get("path") or "")
    if path and Path(path).is_file():
        p = ff.probe(path)
        v = p.get("video") or {}
        measured = {"size": [v.get("width"), v.get("height")], "fps": v.get("fps"),
                    "lufs": ff.loudness(path) if p.get("audio") else None}
    bpr = read({"object_id": params.get("object_id")}, ctx)
    bp = bpr.get("blueprint") or {}
    rows = _diff_video(bp, obj, prog, export, measured)
    counts: Dict[str, int] = {}
    for r in rows:
        counts[r["status"]] = counts.get(r["status"], 0) + 1
    return {"ok": True, "blueprint": bpr.get("address"), "plate": bt._addr(obj["id"]),
            "version": int(obj.get("head_version") or 0),
            "export": bt._addr(export["id"]) if export else None,
            "rows": rows, "counts": counts,
            "program": {"total_s": round(reel.total_length(prog), 2),
                        "shots": len(prog.get("items") or []), "overlays": len(prog.get("overlays") or []),
                        "subtitles": len(prog.get("subtitles") or []), "layers": len(prog.get("layers") or []),
                        "audio": len(prog.get("audio") or []), "music": prog.get("music")},
            "next": ("repair the artifact, or write the blueprint again with the change and a reason - "
                     "a deliberate change is fine, a silent one is not")}


def board_blueprint(params: Dict[str, Any], ctx) -> Dict[str, Any]:
    op = str(params.get("op") or ("write" if params.get("blueprint") or params.get("parts") else "read")).lower()
    if op == "catalog":
        return {"ok": True, "tools": catalog_text(),
                "next": "tool_help name=<tool> for one tool's full parameters"}
    if op == "seed":
        return seed(params, ctx.turn_id)
    if op in ("write", "revise"):
        return write(params, ctx)
    if op == "read":
        return read(params, ctx)
    if op == "diff":
        return diff(params, ctx)
    return {"ok": False, "error": "op is catalog, seed, write, revise or read"}
