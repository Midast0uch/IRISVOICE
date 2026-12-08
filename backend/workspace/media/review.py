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

import statistics
from typing import Any, Dict, List, Optional

PURPOSE_LEN = {"promo": (30, 60), "social": (10, 35), "trailer": (45, 120), "explainer": (45, 180),
               "music-video": (60, 300), "podcast": (30, 3600), "vlog": (60, 900)}
FOOTAGE_TOOLS = {"board_film", "board_record", "video_import"}
DESIGN_TOOLS = {"image_export", "video_graphic", "scene_render"}


ACCENT_SHARE = 0.35     # effects on more than this share of shots read as wallpaper
FEATURES_TARGET = 5     # distinct features shown up close in a promo


def _shot_len(it: Dict[str, Any]) -> float:
    return max(0.1, (float(it["out"]) - float(it.get("in", 0))) / max(0.05, float(it.get("speed", 1) or 1)))


ALIVE_TOOLS = {"board_film", "board_record", "video_graphic", "video_card", "video_text", "scene_render"}


def review_program(prog: Dict[str, Any], index: Dict[str, Dict[str, Any]], total: float,
                   purpose: str = "promo", motion_probe=None) -> Dict[str, Any]:
    """`motion_probe(clip, in, out) -> float | None`: a clip's own movement, used when the media
    index does not know where the clip came from (clips made before the index existed)."""
    items = prog.get("items") or []
    layers = list(prog.get("layers") or [])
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
        return {"scores": {}, "ambition": 0.0, "notes": [{"area": "shots", "finding": "no shots yet",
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
    def _alive(it: Dict[str, Any]) -> bool:
        if it.get("motion") or it.get("effects"):
            return True
        tool = index.get(it.get("clip", ""), {}).get("tool")
        if tool:
            return tool in ALIVE_TOOLS
        if it.get("still") or motion_probe is None:
            return False
        m = motion_probe(it.get("clip"), float(it.get("in", 0)), float(it["out"]))
        return m is not None and m > 0.004

    alive = [_alive(it) for it in items]

    # the hook
    first = items[0]
    hook = bool(alive[0] or any(l.get("on") == first.get("id") or float(l.get("at", 99) or 99) < 2.5
                                for l in layers))
    scores["hook"] = 1.0 if hook and lens[0] <= 4.0 else 0.4 if hook else 0.0
    if scores["hook"] < 1:
        push("hook", "the first shot does not grab in 2-3 s",
             "open on motion or a bold claim - a punch-in on the best frame, a kinetic headline, a sound hit")

    scores["motion"] = sum(alive) / n
    still = [i for i, it in enumerate(items) if it.get("still") and not it.get("motion") and not it.get("effects")]
    if scores["motion"] < .8:
        push("motion", f"{n - sum(alive)} of {n} shots have no movement",
             "film the board in motion (board_film / board_record), or give stills a push, drift or parallax")
    if still:
        push("motion", f"shots {still} are frozen stills", "a still should move: slow push, pan, or layered depth")

    # rhythm
    cv = statistics.pstdev(lens) / max(1e-6, statistics.mean(lens)) if n > 1 else 0.0
    beat_locked = bool(prog.get("beat_s")) and all(
        abs((_l / prog["beat_s"]) - round(_l / prog["beat_s"])) < 0.08 for _l in lens) if prog.get("beat_s") else False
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
             "add designed elements: callout shapes and arrows, kinetic words, a logo bug, glowing panels")
    if layers and len(lay_types) == 1:
        push("layers", f"only {next(iter(lay_types))} layers",
             "mix kinds - an image-plate graphic, a shape that points, an html motion element")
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
    fx_shots = sum(1 for it in items if it.get("effects"))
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

    # Features: what the footage shows UP CLOSE (board_film records the plates its moves
    # stepped into or framed). A promo that never shows one feature at a time sells nothing.
    shown = set()
    for it in items:
        rec = index.get(it.get("clip", ""), {})
        for k in (rec.get("shows") or []):
            shown.add(str(k))
    if purpose in ("promo", "explainer", "trailer", "social"):
        scores["features"] = min(1.0, len(shown) / FEATURES_TARGET)
        if len(shown) < FEATURES_TARGET:
            push("features", f"{len(shown)} feature(s) shown up close ({sorted(shown) or 'none'})",
                 "give each key feature its own moment: board_film inside / frame on that plate, let it act, "
                 "name it with one callout - one take per feature")

    weights = {"hook": 1.2, "motion": 1.2, "content": 1.5, "features": 1.3, "layers": 1.0, "sources": 1.0,
               "rhythm": .8, "transitions": .5, "sound": .8, "style": .7, "length": .8}
    used = {k: w for k, w in weights.items() if k in scores}
    amb = sum(scores[k] * w for k, w in used.items()) / sum(used.values())
    level = "rich" if amb >= .75 else "solid" if amb >= .5 else "generic"
    return {"scores": {k: round(v, 2) for k, v in scores.items()}, "ambition": round(amb, 2), "level": level,
            "notes": notes}


VISION_PROMPT = ("You are a demanding creative director. These are frames of a product video in time "
                 "order. Name the three weakest moments and, for each, one bold change that would make "
                 "it feel crafted and premium. Be specific about what you see. Short.")


def vision_critique(sheet_png: str) -> Optional[str]:
    """Ask the live vision model about the contact sheet; None when no vision model is free."""
    try:
        from backend.agent.inference.router import resolve_vision_client

        _, client = resolve_vision_client()
        with open(sheet_png, "rb") as fh:
            text = client.analyze_screen(fh.read(), VISION_PROMPT)
        return str(text or "").strip()[:1500] or None
    except Exception:  # noqa: BLE001 - the critic works without vision
        return None
