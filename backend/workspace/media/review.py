"""The video critic (workspace hub D29 step 2): it pushes against generic and minimal.

Plain picture: a demanding creative director who watches the cut and says what would
make it MORE - not a checklist that passes a thin video. It reads three things:

  1. the program (how the edit is built): shot rhythm, motion, effects, layers, transitions,
     sound design, length for its purpose;
  2. the media index (what made each part, and what the board HELD when it was filmed):
     footage of an empty board, a single source for everything, no designed parts;
  3. the frames of the last export, as a contact sheet the agent (and a vision model, when
     one is free) looks at with the craft critique.

Measured 2026-12-07 on the owner's verdicts: pixel statistics could not tell the empty-
board stills (A11) from the best cut (B1) - the Keel's text made empty frames "busy" and
B1's camera holds made it "static" - so emptiness is judged from the board's content at
film time, not from pixels.

Every finding comes with a provocation: a question or a lever that would lift it, often by
bringing in another plate. Scores are signals for the agent, never a gate.
"""
from __future__ import annotations

import logging
import statistics
from typing import Any, Dict, List, Optional

PURPOSE_LEN = {"promo": (30, 60), "social": (10, 35), "trailer": (45, 120), "explainer": (45, 180),
               "music-video": (60, 300), "podcast": (30, 3600), "vlog": (60, 900)}
FOOTAGE_TOOLS = {"board_film", "board_record", "video_import"}
DESIGN_TOOLS = {"image_export", "video_graphic", "scene_render"}


FEATURES_TARGET = 5  # structural breadth only, never verification
ACCENT_SHARE = 0.35     # effects on more than this share of shots read as wallpaper


def _shot_len(it: Dict[str, Any]) -> float:
    return max(0.1, (float(it["out"]) - float(it.get("in", 0))) / max(0.05, float(it.get("speed", 1) or 1)))




def review_program(prog: Dict[str, Any], index: Dict[str, Dict[str, Any]], total: float,
                   purpose: str = "promo", motion_probe=None) -> Dict[str, Any]:
    """Structural suggestions only. Source probes cannot verify final-frame actions."""
    items = prog.get("items") or []
    layers = list(prog.get("layers") or [])
    layers.extend({"type": "overlay", "src": ov.get("clip")} for ov in prog.get("overlays") or [])
    # old programs kept captions inside their shots: they are caption layers too
    layers += [{"type": "text", "from_caption": True, "on": it.get("id")} for it in (prog.get("items") or [])
               if it.get("caption")]
    look = prog.get("look")
    n = len(items)
    scores: Dict[str, float] = {}
    notes: List[Dict[str, str]] = []

    def push(area: str, finding: str, provocation: str) -> None:
        notes.append({"area": area, "finding": finding, "push": provocation})

    if not n:
        return {"scores": {}, "ambition": 0.0, "evidence": {"viewer_understanding": "unverified"},
                "notes": [{"area": "shots", "finding": "no shots yet",
                                                          "push": "start from the strongest moment you can film"}]}
    lens = [_shot_len(it) for it in items]

    # length for its purpose
    lo, hi = PURPOSE_LEN.get(purpose, (20, 600))
    scores["length"] = 1.0 if lo <= total <= hi else max(0.0, 1 - abs(total - (lo if total < lo else hi)) / hi)
    if total > hi:
        push("length", f"{total:.0f} s for a {purpose} (sweet spot {lo}-{hi} s)",
             "cut to the strongest beats - what would you keep if it had to be half as long?")
    elif total < lo:
        push("length", f"{total:.0f} s is short for a {purpose}", "is there a peak and a resolve, or does it stop early?")

    # life per shot: a move, an effect, footage that moves by itself, or an animated part
    # Unknown is distinct from a measured hold. The exported composite has separate pixel evidence.
    movement = []
    for it in items:
        m = motion_probe(it.get("clip"), float(it.get("in", 0)), float(it["out"])) if motion_probe else None
        movement.append(None if m is None else bool(m > 0.004))
    observed = [m for m in movement if m is not None]
    if observed:
        scores["motion"] = sum(observed) / len(observed)
    if not observed or not all(observed):
        push("motion", f"Source movement detected in {sum(observed)} shots, unknown for {n - len(observed)}",
             "inspect the final composite around the intended actions. Keep deliberate holds")

    # rhythm
    cv = statistics.pstdev(lens) / max(1e-6, statistics.mean(lens)) if n > 1 else 0.0
    from backend.workspace.media import reel

    clock = reel.resolve_composition(prog)
    beat_locked = clock["beat"].get("aligned_share") == 1.0
    joins = []
    for i, it in enumerate(items[:-1]):
        speed = float(it.get("speed") or 1)
        if not (it.get("still") or it.get("freeze")) and speed > .25:
            continue
        start = clock["shots"][i]["start"]
        cut = clock["cuts"][i]
        overlap = reel._tr(prog, i + 1)[1]
        joins.append({"shot": it.get("id", i), "next": items[i + 1].get("id", i + 1),
                      "type": "still" if it.get("still") or it.get("freeze") else "slow motion",
                      "speed": speed, "source_s": round(lens[i] * speed, 3),
                      "output_s": [start, cut], "overlap_s": overlap})
        if len(joins) == 4:
            break
    for join in joins:
        if join["type"] == "slow motion":
            push("motion", f"{join['shot']} stretches {join['source_s']}s at {join['speed']}x "
                 f"before {join['next']}. This is moving footage, not a held frame.",
                 "Check the subject position and direction through the cut. A still holds one exact frame.")
    scores["rhythm"] = min(1.0, cv / 0.3) if not beat_locked else max(0.7, min(1.0, cv / 0.3))
    if cv < 0.15 and n > 3:
        push("rhythm", f"every shot is about {statistics.mean(lens):.1f} s - a metronome",
             "vary it: hold the hero shot, cut fast through the build, land the peak on a drop")

    # layers: designed elements on top of the footage
    lay_types = {l.get("type") for l in layers}
    per_shot = len(layers) / n
    caption_only = layers and all(l.get("from_caption") for l in layers)
    scores["layers"] = min(1.0, per_shot / 1.5) * (0.6 if caption_only else 1.0) * (1.0 if len(lay_types) > 1 else 0.7)
    if per_shot < 1:
        push("layers", f"{len(layers)} layers over {n} shots",
             "A single overlay can span several shots. Check whether the viewer can follow the subject before adding anything.")
    if layers and len(lay_types) == 1:
        push("layers", f"only {next(iter(lay_types))} layers",
             "Inspect the composite for competing elements. Keep a consistent treatment where it helps recognition.")
    if caption_only:
        push("layers", "every layer is a caption", "let some layers be graphics that MOVE with the picture (keys)")

    # sources: footage, designed parts, other plates
    tools = [index.get(it.get("clip", ""), {}).get("tool") for it in items] + \
            [index.get(str(l.get("src", "")), {}).get("tool") for l in layers if l.get("src")]
    kinds = {t for t in tools if t}
    footage = sum(1 for it in items if index.get(it.get("clip", ""), {}).get("tool") in FOOTAGE_TOOLS)
    scores["sources"] = min(1.0, len(kinds) / 4)
    if not footage:
        push("sources", "no real footage of the product", "film it working: board_film through the plates, or board_record yourself building it")
    if not kinds & DESIGN_TOOLS:
        push("sources", "nothing was designed for this video",
             "open an image plate for a background or a title frame, or write a video_graphic motion element")
    if len(kinds) < 3:
        push("sources", f"made from {len(kinds) or 'unknown'} source kind(s)",
             "assemble from more workshops - board footage, an image plate, a graphic, a 3D render, a sound")

    # what the footage SHOWS: the board's content when it was filmed
    empty = []
    for i, it in enumerate(items):
        rec = index.get(it.get("clip", ""), {})
        if rec.get("tool") in ("board_film", "board_record", "board_view") and rec.get("content_plates", 99) < 4:
            empty.append(i)
    scores["content"] = 1 - len(empty) / n
    if empty:
        push("content", f"shots {empty} film a board with almost nothing on it",
             "stage a real project first (board_add code, a diff, tasks in states, a page, a picture, a comment) - see craft_guide board demo-stage")

    # transitions and sound
    kinds_tr = {((it.get("transition") or prog.get("transition") or {}).get("kind") or "cut") for it in items[1:]}
    scores["transitions"] = min(1.0, len(kinds_tr) / 2) if n > 2 else 1.0
    if n > 3 and len(kinds_tr) < 2 and not look:
        push("transitions", f"one transition kind ({next(iter(kinds_tr))}) all through",
             "match transitions to meaning: cuts for energy, a smooth slide for a turn, fade-black before the reveal")
    hits = sum(1 for a in prog.get("audio") or [] if index.get(str(a.get("src", "")), {}).get("tool") == "video_sound")
    if look and (__import__("backend.workspace.media.reel", fromlist=["LOOKS"]).LOOKS.get(look) or {}).get("cut_sound"):
        hits += max(0, n - 1)
    voice = any(it.get("voice") for it in items)
    scores["sound"] = min(1.0, (1 if prog.get("music") else 0) * .5 + min(hits, 4) / 8 + (.25 if voice else 0))
    if hits < 2:
        push("sound", "no sound design", "hits on reveals, whooshes on moves, a riser into the peak (video_sound)")
    if not prog.get("music"):
        push("sound", "no music bed", "music sets the pace - video_music or the user's track at a promo window")
    # Effects are ACCENTS (owner 2026-12-08, B12: a shake on every beat-matched clip for the
    # whole video). The old score rose with the share of shots carrying an effect - it paid
    # for wallpaper. A look or grade is the style; effects earn on a few chosen hits.
    fx_shots = sum(1 for it in items if set(reel.shot_effects(prog, it)) & {"punch", "shake", "glitch", "flash"})
    fx_share = fx_shots / n
    graded = bool(look or any(it.get("color") for it in items))
    accent = 1.0 if 0 < fx_shots and fx_share <= ACCENT_SHARE else (0.5 if not fx_shots else
                                                                    max(0.0, 1 - (fx_share - ACCENT_SHARE) * 2))
    scores["style"] = min(1.0, (.5 if graded else 0) + .5 * accent)
    if not graded and not fx_shots:
        push("style", "no look, grade or accents",
             "commit to a style - a look or grade for the whole film, and an accent on the 2-4 biggest hits")
    elif fx_share > ACCENT_SHARE and n > 3:
        push("style", f"effects on {fx_shots} of {n} shots - wallpaper, not accent",
             "keep shake / flash / glitch for the 2-4 biggest moments (hook, drop, reveal, end); let the rest "
             "move with camera motion and cut on meaning, not on every beat")

    # Instructions are intentions. Only retain observed state changes inside the used source range.
    requested = {kind for it in items for kind in index.get(it.get("clip", ""), {}).get("shows", [])}
    scores["features"] = min(1.0, len(requested) / FEATURES_TARGET)
    starts = [s["start"] for s in clock["shots"]]
    actions = []
    for i, it in enumerate(items):
        rec = index.get(it.get("clip", ""), {})
        if it.get("freeze"):
            continue
        for event in rec.get("actions") or []:
            if (event.get("changed") and event.get("visible")
                    and float(it.get("in", 0)) <= event["start"] < event["end"] <= float(it["out"])):
                speed = max(.05, float(it.get("speed") or 1))
                lo, hi = (float(it["out"]) - event["end"], float(it["out"]) - event["start"]) if it.get("reverse") else (
                    event["start"] - float(it.get("in", 0)), event["end"] - float(it.get("in", 0)))
                actions.append({**event, "shot": i, "output_s": [round(starts[i] + t / speed, 3) for t in (lo, hi)]})
    actions.sort(key=lambda a: a["output_s"][0])
    if actions and not (prog.get("subtitles") or "text" in lay_types):
        push("features", "No separate caption track or text layer for recorded actions",
             "Watch muted. Check embedded labels and overlays first. If the benefit is unclear, "
             "name it at the action and hold through the result without covering the control.")
    if not actions and any(t in FOOTAGE_TOOLS for t in tools):
        push("features", "No visible state change verified in the used source intervals",
             "check the subject before and after its action in the finished composition")

    weights = {"hook": 1.2, "motion": 1.2, "content": 1.5, "layers": 1.0, "sources": 1.0,
               "rhythm": .8, "transitions": .5, "sound": .8, "style": .7, "length": .8}
    used = {k: w for k, w in weights.items() if k in scores}
    amb = sum(scores[k] * w for k, w in used.items()) / sum(used.values())
    level = "rich" if amb >= .75 else "solid" if amb >= .5 else "generic"
    return {"scores": {k: round(v, 2) for k, v in scores.items()}, "ambition": round(amb, 2), "level": level,
            "evidence": {"requested_kinds": sorted(requested), "source_motion": movement, "source_actions": actions[:32],
                         "viewer_understanding": "unverified", "joins": joins,
                         "beat": clock["beat"]}, "notes": notes}


def focus_action(evidence):
    actions = evidence.get("source_actions") or []
    return next((a for a in actions if a.get("action") in ("edit", "accept", "connect")),
                actions[0] if actions else None)


def self_review(evidence, findings):
    """Start with a specific observation. A lint is a lead, never a verdict."""
    from ..craft import SELF_REVIEW

    event = focus_action(evidence)
    if event:
        focus = (f"Inspect {event['output_s']} seconds in the finished cut around {event.get('action', 'the action')}. "
                 "With sound off, can a newcomer tell which control changed what, and why? "
                 "Check the caption and transition against the before and after frames. "
                 "Could they remember only the example and miss the feature?")
    elif evidence.get("joins"):
        join = evidence["joins"][0]
        focus = (f"Inspect {join['shot']} into {join['next']} at {join['output_s'][1]}s. "
                 f"The source is {join['type']}. Check subject position, direction and timing on both sides.")
    elif findings:
        first = findings[0]
        clue = first["finding"] if isinstance(first, dict) else first.partition(" -> ")[0]
        focus = f"Measured: {clue[:180]}. Does this help the intended effect or obscure it?"
    else:
        focus = "Which moment carries the idea without its caption? Check the moments on either side."
    return focus + " " + SELF_REVIEW


VISION_PROMPT = ("Review these frames in reading order. What do you notice first and what changes? "
                 "Ask one question about the least clear moment. Cite the frame number and visible evidence. "
                 "Suggest one precise edit and say what to preserve, or explain why the choice works. "
                 "Do not infer sound or motion between samples. Be brief.")


VISION_UNAVAILABLE = 0   # counted, never silent (CLAUDE.md hidden failures rule 4)


def vision_critique(sheet_png: str) -> Optional[str]:
    """Ask the live vision model about the contact sheet; None when no vision model is free."""
    try:
        from backend.agent.inference.router import resolve_vision_client

        _, client = resolve_vision_client()
        with open(sheet_png, "rb") as fh:
            text = client.analyze_screen(fh.read(), VISION_PROMPT)
        return str(text or "").strip()[:1500] or None
    except Exception as exc:  # noqa: BLE001 - the critic works without vision, but says so
        global VISION_UNAVAILABLE
        VISION_UNAVAILABLE += 1
        logging.getLogger(__name__).info("[review] vision critique unavailable (%d so far): %r",
                                         VISION_UNAVAILABLE, exc)
        return None
