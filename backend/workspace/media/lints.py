"""Pixel lints for an exported cut (owner 2026-12-08): countable facts any model can act on,
measured on the real frames and the real program - not taste.

  hard_cuts        cuts between frames (a jump in picture), and the cuts per minute
  unique_looks     how many visually distinct looks the shots have (colour layout + light)
  uniform_pct      the share of the frame that is near-flat (empty background), on average
  min_text_px      the smallest text the program puts on screen, in pixels at the export height
  caption_overlaps text without a backing plate placed over busy picture (UI behind the words)
  dup_rate         the share of frames identical to the one before; longest_freeze_s

Plain picture: a lab report next to the critic's opinion. The critic says "push the weakest
part"; the lints say "11 % of the frame is empty", "the smallest words are 19 px". Each finding
carries what to change. Bounded: two small ffmpeg decodes and at most PROBES_MAX source frames.
"""
from __future__ import annotations

import logging
import subprocess
from typing import Any, Callable, Dict, List, Optional

from backend.workspace.media import reel as _reel

logger = logging.getLogger(__name__)

# A cut is a drop in STRUCTURE, not in brightness: on the dark board a real cut moved the mean
# gray by only 0.01-0.04 (B7, measured 2026-12-08). Correlation of consecutive normalized 48x27
# thumbnails at 10 fps: hard cuts 0.02-0.12, transitions and fast moves 0.3-0.6, holds ~1.
CUT_CORR = 0.25          # below: a hard cut
SOFT_CORR = 0.6          # below (and above CUT_CORR): a transition or a fast move
CUT_ENERGY_MIN = 25.0    # a cut below this L1 change changes almost nothing
LOW_ENERGY_CUT_SHARE = 0.6   # this share of low-energy cuts: the cuts are not cuts (B22 1.00, refs 0.26 / 0.42)
DARK_MEDIAN = 40.0       # a frame whose median luma is under this is a dark field
LIGHT_MEDIAN = 128.0     # ... and over this a light field: its range lives in the ink, not in a highlight
UI_PX_MIN = 10.0         # plate type under this on screen cannot be read (B22 stayed at about 4 px)
BEAT_TOLERANCE_S = _reel.BEAT_TOLERANCE_S  # the same tolerance in read tools and critics
MOTION_ONE_WAY = 0.75    # a measured tendency, not a required ratio of pushes and pull-backs
LOOK_DIST = 0.12         # distance between shot fingerprints that makes a different look
FLAT_STD = 0.02          # block std (0..1) under which a block reads as flat
DUP_EPS = 1.5 / 255      # max |delta| under which two frames are the same frame
FREEZE_S = 1.5           # a run of identical frames longer than this is a freeze
TEXT_MIN_FRAC = 0.022    # text smaller than 2.2 % of the frame height is hard to read on a phone
BUSY_EDGE = 0.06         # mean edge strength behind a caption that reads as busy UI
PROBES_MAX = 12


def _decode(ffmpeg: str, path: str, fps: float, w: int, h: int, fmt: str):
    import numpy as np

    ch = 3 if fmt == "rgb24" else 1
    cp = subprocess.run([ffmpeg, "-hide_banner", "-loglevel", "error", "-i", path, "-vf",
                         f"fps={fps},scale={w}:{h},format={fmt}", "-f", "rawvideo", "-"],
                        capture_output=True, timeout=300)
    a = np.frombuffer(cp.stdout, dtype=np.uint8)
    n = a.size // (w * h * ch)
    return a[: n * w * h * ch].reshape(n, h, w, ch).astype(np.float32) / 255.0


def frame_lints(ffmpeg: str, path: str, native_fps: float = 30.0, prog=None) -> Dict[str, Any]:
    """Cuts, looks, flat area and duplicate frames from the exported file."""
    import numpy as np

    f = _decode(ffmpeg, path, 10, 192, 108, "rgb24")
    if len(f) < 2:
        return {"error": "too few frames to measure"}
    gray = f.mean(axis=3)
    t = gray.reshape(len(gray), 27, 4, 48, 4).mean(axis=(2, 4)).reshape(len(gray), -1)
    z = (t - t.mean(1, keepdims=True)) / np.maximum(t.std(1, keepdims=True), 1e-3)
    corr = (z[1:] * z[:-1]).mean(1)
    # a flat frame has no structure to correlate (its noise would read as cuts): flat->flat is
    # no change; flat<->detailed is a change of picture, scored by the brightness jump
    flat = t.std(1) < 0.01
    both, one = flat[1:] & flat[:-1], flat[1:] ^ flat[:-1]
    jump = np.abs(t[1:].mean(1) - t[:-1].mean(1))
    corr = np.where(both, np.where(jump > 0.08, 0.0, 1.0), np.where(one, 0.0, corr))

    def runs(mask) -> List[int]:          # one event per run (a cut can span two sampled frames)
        out: List[int] = []
        for i in np.nonzero(mask)[0].tolist():
            if not out or i + 1 - out[-1] > 2:
                out.append(i + 1)
        return out

    merged = runs(corr < CUT_CORR)
    soft = [s for s in runs((corr >= CUT_CORR) & (corr < SOFT_CORR)) if all(abs(s - c) > 2 for c in merged)]
    secs = len(f) / 10.0
    # looks: one fingerprint per shot (3x3 colour layout + overall light), greedy clusters
    bounds = [0] + sorted(set(merged + soft)) + [len(f)]
    prints = []
    for a, b in zip(bounds, bounds[1:]):
        if b - a < 1:
            continue
        mid = f[(a + b) // 2]
        grid = mid.reshape(3, 36, 3, 64, 3).mean(axis=(1, 3)).ravel()
        prints.append(np.concatenate([grid, [mid.mean(), mid.std()]]))
    looks: List[Any] = []
    for p in prints:
        if not any(float(np.sqrt(((p - q) ** 2).mean())) < LOOK_DIST for q in looks):
            looks.append(p)
    # flat share: 12x12-pixel blocks whose spread is under FLAT_STD
    blocks = gray[:, :108, :192].reshape(len(gray), 9, 12, 16, 12).std(axis=(2, 4))
    uniform = float((blocks < FLAT_STD).mean())
    # duplicates at the native rate (small gray)
    g = _decode(ffmpeg, path, min(30.0, native_fps or 30.0), 96, 54, "gray")[..., 0]
    same = (np.abs(np.diff(g, axis=0)).max(axis=(1, 2)) < DUP_EPS) if len(g) > 1 else np.zeros(0, bool)
    run = best = 0
    for s in same.tolist():
        run = run + 1 if s else 0
        best = max(best, run)
    fps2 = min(30.0, native_fps or 30.0)
    # Reuse decoded frames. Exclude transition overlaps and comparisons across a cut.
    motion = []
    similar = []
    if prog and prog.get("items"):
        shots = _reel.resolve_composition(prog)["shots"]
        previous = None
        streak = 0
        for i, shot in enumerate(shots):
            start = max(shot["start"], shots[i-1]["end"] if i else 0)
            end = min(shot["end"], shots[i+1]["start"] if i+1 < len(shots) else shot["end"])
            # Different files can contain the same picture. Compare the
            # existing 10 Hz fingerprints within unobscured shot interiors.
            samples = {int((start + (end - start) * u) * 10) for u in (.25, .5, .75)}
            indices = [k for k in sorted(samples) if 0 <= k < len(z) and not flat[k]]
            if not indices or end - start < .1:
                previous, streak = None, 0
            else:
                current = z[indices]
                # Compare corresponding pictures across edits even when
                # a transition shifts the shared content off the midpoint.
                match = previous is not None and (previous @ current.T).max() >= .90 * z.shape[1]
                streak = streak + 1 if match else 1
                previous = current
                if streak == 3:
                    similar.append({"first": i - 2, "last": i, "from": shots[i-2]["start"], "to": end})
                elif streak > 3:
                    similar[-1].update(last=i, to=end)
            lo, hi = int(np.ceil(start * fps2)), int(np.floor(end * fps2)) - 1
            part = same[lo:hi] if hi > lo and hi <= len(same) else None
            motion.append({"shot": i, "changed_fraction": round(1 - float(part.mean()), 3)
                           if part is not None and len(part) else None})
    # B19 reference study (2026-12-08): the references carry a real tonal range and a
    # bright field; B19 was near-black in every frame. A cut that changes almost nothing
    # is not a cut. Both are measured here, from the same decode.
    med = np.median(gray, axis=(1, 2)) * 255
    p50 = np.percentile(gray, 50, axis=(1, 2)) * 255
    p99 = np.percentile(gray, 99, axis=(1, 2)) * 255
    cut_energy = [round(float(np.abs(f[i] - f[i - 1]).mean() * 255), 1) for i in merged if 0 < i < len(f)]    # ── the reference-study facts (2026-12-09) ────────────────────────────────
    # subject_area: the largest connected busy region, as a share of the frame
    try:
        import cv2

        shares = []
        for b in blocks < FLAT_STD:                    # True = flat block
            n, _lab, stats, _c = cv2.connectedComponentsWithStats((~b).astype("uint8"), connectivity=8)
            areas = stats[1:, cv2.CC_STAT_AREA] if n > 1 else []
            shares.append(float(max(areas)) / 144.0 if len(areas) else 0.0)
        subject_area = round(float(np.median(shares)), 3)
    except Exception:  # noqa: BLE001 - a missing detector is reported, never fatal
        subject_area = None
    # depth_plane_count: how many sharpness levels a frame separates into (1..3, an estimate:
    # a real out-of-focus area is what makes a second plane, not noise)
    try:
        edge = (np.abs(np.diff(gray, axis=1, prepend=gray[:, :1]))
                + np.abs(np.diff(gray, axis=2, prepend=gray[:, :, :1])))
        sharp = edge.reshape(len(gray), 9, 12, 16, 12).mean(axis=(2, 4))
        busy = ~(blocks < FLAT_STD)          # a flat block says nothing about focus
        vals = np.concatenate([s[b] for s, b in zip(sharp, busy) if b.any()]) if busy.any() else np.zeros(1)
        spread = float(np.percentile(vals, 95) / max(np.percentile(vals, 20), 1e-6))
        depth_planes = 1 + int(spread > 3) + int(spread > 8)
    except Exception:  # noqa: BLE001
        depth_planes = None
    # end_card_delta: how much the last 1.5 s changes - a dead tail is a bug, a hold is not
    end_card_delta = (round(float(np.abs(f[-1] - f[max(0, len(f) - 15)]).mean() * 255), 1)
                      if len(f) > 2 else None)
    # actor_presence: frames with a skin-tone area (a face or a hand) - a heuristic with no
    # model file. Cursors are NOT detected.
    actor_frames = None
    try:
        rgb = f[::10] * 255
        r, g, b = rgb[..., 0], rgb[..., 1], rgb[..., 2]
        skin = (r > 95) & (g > 40) & (b > 20) & (r > g) & (r > b) & (np.abs(r - g) > 15)
        actor_frames = int(sum(1 for s in skin if s.mean() > 0.01))
    except Exception:  # noqa: BLE001
        actor_frames = None
    return {"similar_shots": similar[:8], "shot_motion": motion, "hard_cuts": len(merged), "cuts_per_min": round(len(merged) / max(secs, 1e-6) * 60, 1),
            "cut_times_s": [round(c / 10.0, 1) for c in merged[:40]], "soft_changes": len(soft),
            "shots_measured": len(prints),
            "unique_looks": len(looks), "uniform_pct": round(uniform * 100, 1),
            "dup_rate": round(float(same.mean()) if len(same) else 0.0, 3),
            "longest_freeze_s": round(best / fps2, 2),
            "luma_floor_share": round(float((med < 16).mean()), 2),
            "luma_median": round(float(np.median(med)), 1),
            "tonal_range": round(float(np.median(p99 - p50)), 1),
            "cut_energy_min": min(cut_energy) if cut_energy else None,
            # B22 vs the references (2026-12-09): the LOWEST cut energy flags professional films
            # too (ref-1 7.8, ref-2 0.2 - a text swap on the same ground changes little). What
            # separates is the SHARE of cuts that change almost nothing: B22 1.00, ref-1 0.26,
            # ref-2 0.42.
            "low_energy_cut_share": (round(sum(e < CUT_ENERGY_MIN for e in cut_energy) / len(cut_energy), 2)
                                     if cut_energy else None),
            "subject_area": subject_area, "depth_planes": depth_planes,
            "end_card_delta": end_card_delta, "actor_frames": actor_frames}


def _line_px(text: str, px: int, bold: bool) -> float:
    """Width of one line in the layer font (Segoe UI, letter-spacing -0.02em)."""
    try:
        from PIL import ImageFont

        font = _FONTS.get((px, bold)) or _FONTS.setdefault(
            (px, bold), ImageFont.truetype("segoeuib.ttf" if bold else "segoeui.ttf", px))
        if len(_FONTS) > 64:
            _FONTS.clear()
        return font.getlength(text) - 0.02 * px * len(text)
    except Exception:  # noqa: BLE001 - no such font on this machine: a mean glyph width
        return 0.55 * px * len(text)


_FONTS: Dict[tuple, Any] = {}


def _drawn_height(ly: Dict[str, Any], W: int, H: int) -> tuple:
    """(top, bottom) of a text layer's letters around its y, 0..1, as layers.py draws it: `w` wraps
    the text, `h` does nothing. Live iris-515 (2026-12-15): a title declared 0.15 high wrapped to two
    lines, 0.36 of the frame, and the caption printed on it passed the collision lint."""
    st = ly.get("style") or {}
    size, weight = int(float(st.get("size") or 72)), st.get("weight", 680)
    bold = not isinstance(weight, (int, float)) or weight >= 600
    pad = int(float(st.get("pad", 22))) if st.get("bg") else 0
    room = max(1.0, float(ly.get("w", .5)) * W - (2 * (pad + 10) if pad else 0))
    lines = 0
    for part in str(ly.get("text") or "").split("\n"):
        line = ""
        for word in part.split() or [""]:
            longer = f"{line} {word}".strip()
            if line and _line_px(longer, size, bold) > room:
                lines, line = lines + 1, word
            else:
                line = longer
        lines += 1
    half = (lines * size * 1.05 + 2 * pad + (52 if ly.get("sub") else 0) + (30 if ly.get("kicker") else 0)) / 2
    # the line box is taller than its letters: measured 0.19 em empty above capitals, 0.10 em below
    top = half - (0 if pad or ly.get("kicker") else 0.15 * size)
    bottom = half - (0 if pad or ly.get("sub") else 0.10 * size)
    return top / H, bottom / H


def program_text(prog: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Every text the program puts on screen: (size px at program height, box 0..1, backed).
    `box` has the layout width and the DRAWN height; `y` is the layer's own y (its centre)."""
    out = []
    W, H = (int(v) for v in (prog.get("size") or [1920, 1080])[:2])
    for ly in prog.get("layers") or []:
        if ly.get("type") != "text":
            continue
        st = ly.get("style") or {}
        w = float(ly.get("w", .5))
        top, bottom = _drawn_height(ly, W, H)
        y = float(ly.get("y", .5))
        box = (float(ly.get("x", .5)) - w / 2, y - top, w, top + bottom)
        sizes = [int(st.get("size") or 72)] + ([28] if ly.get("sub") else []) + ([20] if ly.get("kicker") else [])
        out.append({"id": ly.get("id"), "on": ly.get("on"), "at": ly.get("at"), "box": box, "px": min(sizes),
                    "y": y,
                    "backed": bool(st.get("bg")), "text": str(ly.get("text") or "")[:40]})
    return out


def _iou(a, b) -> float:
    ax, ay, aw, ah = a
    bx, by, bw, bh = b
    x0, y0 = max(ax, bx), max(ay, by)
    x1, y1 = min(ax + aw, bx + bw), min(ay + ah, by + bh)
    inter = max(0.0, x1 - x0) * max(0.0, y1 - y0)
    union = aw * ah + bw * bh - inter
    return inter / union if union > 0 else 0.0


def _clear_of(a: Dict[str, Any], b: Dict[str, Any]) -> str:
    """Where the later text `b` clears `a`, inside the safe area - below it, else above it."""
    (_, ay, _, ah), (_, by, _, h) = a["box"], b["box"]
    top, bottom = b["y"] - by, by + h - b["y"]
    below, above = ay + ah + 0.02 + top, ay - 0.02 - bottom
    y = below if below + bottom <= 0.92 else above if above - top >= 0.08 else None
    if y is None:
        return (f": no room above or below {a['id']} at these sizes (heights {ah:.2g} and {h:.2g} of the frame) - "
                f"make a text smaller or wider")
    return f": layer {b['id']} fits at y={y:.3f}"


def _fits_at(b: Dict[str, Any]) -> str:
    """The numbers that put a text box inside the safe area. "Keep it inside 0.08..0.92" left
    the arithmetic to the model: iris-514 (Inkling) reasoned 137 s about it and set x 0.1 with
    w 0.8, because nothing said that x is the CENTRE of the box."""
    if not b.get("layer") or len(b.get("box") or ()) != 4:
        return ""
    x, y, w, h = b["box"]
    mid = {"x": 0.0, "y": float(b.get("y", y + h / 2)) - (y + h / 2)}     # letters sit off the y centre
    out = []
    for axis, lo, size, hit in (("x", x, w, {"left", "right"}), ("y", y, h, {"top", "bottom"})):
        if not hit & set(b["sides"]):
            continue
        if axis == "y" and size > 0.82:
            out.append("a smaller style.size or a larger w")     # the drawn height is not a field
            continue
        fit = min(size, 0.82)          # 0.01 inside the edge, so a rounded value still fits
        centre = min(max(lo + size / 2, 0.09 + fit / 2), 0.91 - fit / 2)
        out.append(f"{axis}={centre + mid[axis]:.3g}" + (f" with {'w' if axis == 'x' else 'h'}={fit:.2g}" if fit < size else ""))
    return f": layer {b['layer']} fits at {', '.join(out)} (x, y = the CENTRE of its box)" if out else ""


def text_lints(prog: Dict[str, Any], source_frame: Optional[Callable[[str, float], Any]] = None) -> Dict[str, Any]:
    """Smallest text, and unbacked text over busy picture (edge strength of the SOURCE shot
    behind the text box - measured without the text itself)."""
    import numpy as np

    from backend.workspace.media import reel

    H = int(prog.get("h") or (prog.get("size") or [1920, 1080])[1] or 1080)
    texts = program_text(prog)
    out: Dict[str, Any] = {"texts": len(texts)}
    if texts:
        small = min(texts, key=lambda t: t["px"])
        out.update(min_text_px=small["px"], min_text_pct=round(small["px"] / H * 100, 2), min_text_of=small["text"])
    overlaps = []
    if source_frame and prog.get("items"):
        starts = reel.timeline(prog) if prog.get("items") else []
        ids = {it.get("id"): i for i, it in enumerate(prog["items"])}
        for t in [t for t in texts if not t["backed"]][:PROBES_MAX]:
            i = ids.get(t["on"])
            if i is None:
                continue
            it = prog["items"][i]
            if not it.get("clip"):
                continue
            src_t = float(it.get("in") or 0) + 0.5 * float(reel._len(it)) * float(it.get("speed") or 1)
            img = source_frame(str(it["clip"]), src_t)
            if img is None:
                continue
            hh, ww = img.shape
            x, y, w, h = t["box"]
            x0, y0 = max(0, int(x * ww)), max(0, int(y * hh))
            crop = img[y0:max(y0 + 1, int((y + h) * hh)), x0:max(x0 + 1, int((x + w) * ww))]
            if crop.size < 16:
                continue
            edge = float((np.abs(np.diff(crop, axis=0)).mean() + np.abs(np.diff(crop, axis=1)).mean()) / 2)
            if edge > BUSY_EDGE:
                overlaps.append({"layer": t["id"], "text": t["text"], "at_s": round(starts[i], 1), "edge": round(edge, 3)})
    out["caption_overlaps"] = overlaps
    # 2026-12-08 (B19): text bled past the frame edge, an overlay band carried no ink, and
    # one label printed on top of body copy. All three are in the program, so they are exact.
    bleed = []
    for t in texts:
        x, y, w, h = t["box"]
        sides = [s for s, bad in (("left", x < 0.08), ("top", y < 0.08),
                                 ("right", x + w > 0.92), ("bottom", y + h > 0.92)) if bad]
        if sides:
            bleed.append({"layer": t["id"], "text": t["text"], "sides": sides, "y": t["y"],
                          "box": [round(v, 3) for v in (x, y, w, h)]})
    for i, ov in enumerate(prog.get("overlays") or []):
        if not isinstance(ov, dict) or not ov.get("w"):
            continue
        # A moving or tracked layer has no single static placement.
        if ov.get("attach") or ov.get("keys") or ov.get("opacity") == 0:
            continue
        x, y, w, h = reel.overlay_box(ov)
        sides = [s for s, bad in (("left", x < 0.08), ("top", y < 0.08),
                                  ("right", x + w > 0.92), ("bottom", y + h > 0.92)) if bad]
        if sides:
            bleed.append({"overlay": ov.get("id") or i, "sides": sides,
                          "box": [x, y, w, h], "at_s": ov.get("at", 0)})
    out["ink_clipped_at_edge"] = bleed[:8]
    collisions = []
    plays = {ly["id"]: (ly["at"], ly["at"] + ly["length"])
             for ly in reel.resolve_composition(prog)["layers"]} if prog.get("items") else {}
    for i, a in enumerate(texts):
        for b in texts[i + 1:]:
            if a.get("on") and b.get("on") and a["on"] != b["on"]:
                continue
            ta, tb = plays.get(a["id"]), plays.get(b["id"])
            if ta and tb and min(ta[1], tb[1]) - max(ta[0], tb[0]) <= 0.1:
                continue                               # never on screen together
            iou = _iou(a["box"], b["box"])
            if iou > 0.02:      # drawn heights are exact, so a small overlap is already letters on letters
                collisions.append({"a": a["text"], "b": b["text"], "iou": round(iou, 2),
                                   "at_s": max(ta[0], tb[0]) if ta and tb else a.get("at") or b.get("at"),
                                   "fits": _clear_of(a, b)})
    out["text_collisions"] = collisions[:8]
    empty = []
    for i, ov in enumerate(prog.get("overlays") or []):
        if not isinstance(ov, dict):
            continue
        ink = any(ov.get(k) for k in ("text", "sub", "kicker", "html", "src", "fill", "stroke", "shape", "clip"))
        if not ink:
            empty.append({"overlay": ov.get("id") or i, "at_s": ov.get("at")})
    out["overlay_empty"] = empty[:8]
    # overlay_continuity: an overlay that spans shots but lands on no cut is a sticker; one
    # that starts and ends on cuts is designed. overlay_occludes_subject: busy picture under
    # a wide overlay (the reference study, 2026-12-09).
    spans, occl = [], []
    try:
        from backend.workspace.media import reel

        starts = reel.timeline(prog) if prog.get("items") else []
        bounds = starts + [round(reel.total_length(prog), 3)] if starts else []
        for i, ov in enumerate(prog.get("overlays") or []):
            if not isinstance(ov, dict):
                continue
            at = float(ov.get("at", 0) or 0)
            ln = max(0.0, float(ov.get("out", 0) or 0) - float(ov.get("in", 0) or 0))
            if ln <= 0:
                continue
            span = sum(1 for a, b in zip(bounds, bounds[1:]) if a < at + ln and b > at)
            near_in = min((abs(at - t) for t in bounds), default=99)
            near_out = min((abs(at + ln - t) for t in bounds), default=99)
            if span > 1 and min(near_in, near_out) > 0.3:
                spans.append({"overlay": ov.get("id") or i, "shots": span, "at_s": at,
                              "off_cut_s": round(min(near_in, near_out), 2)})
            if (source_frame and ov.get("clip") and not ov.get("attach")
                    and not ov.get("keys") and ov.get("opacity") != 0):
                idx = next((k for k, (a, b) in enumerate(zip(bounds, bounds[1:])) if a <= at < b), None)
                if idx is None:
                    continue
                it = prog["items"][idx]
                if not it.get("clip"):
                    continue
                src_t = float(it.get("in") or 0) + 0.5 * float(reel._len(it)) * float(it.get("speed") or 1)
                img = source_frame(str(it["clip"]), src_t)
                if img is None:
                    continue
                hh, ww = img.shape
                x, y, w, h = reel.overlay_box(ov)
                x0, y0 = max(0, int(x * ww)), max(0, int(y * hh))
                x1, y1 = min(ww, int((x + w) * ww)), min(hh, int((y + h) * hh))
                if x1 - x0 < 2 or y1 - y0 < 2:
                    continue
                crop = img[y0:y1, x0:x1]
                if crop.size < 16:
                    continue
                edge = float((np.abs(np.diff(crop, axis=0)).mean() + np.abs(np.diff(crop, axis=1)).mean()) / 2)
                if edge > BUSY_EDGE:
                    occl.append({"overlay": ov.get("id") or i, "at_s": at, "edge": round(edge, 3),
                                 "cover": round(crop.size / img.size, 2)})
    except Exception as exc:  # noqa: BLE001 - a failed measurement is reported
        out["overlay_error"] = str(exc)[:160]
    out["overlay_continuity"] = spans[:8]
    out["overlay_occludes_subject"] = occl[:8]
    # The end of the piece and its longest take, from the program (exact, no pixels).
    # B22 vs the references (2026-12-09): ref-2 ends on a still logo (end_card_delta 1.1) - a
    # hold, which the docstring always said is not a bug; B22's end card sat on the live board
    # (delta 10.1) and was the weak one. A still tail is a finding only when nothing designed
    # is on screen at the end. B22 was also ONE 45 s clip: the references cut 19 and 40 times.
    try:
        from backend.workspace.media import reel

        items = prog.get("items") or []
        resolved = reel.resolve_composition(prog)
        total = float(resolved["total_s"])
        lens = [float(s["length"]) for s in resolved["shots"]]
        out["total_s"] = round(total, 2)
        out["longest_take_pct"] = round(max(lens) / total, 2) if lens and total > 0 else None
        # B23 (2026-12-09): four-beat items missed the beat because their transition overlaps
        # moved the cuts by 0.03-0.22 s. The shared Reel resolution measures the real cuts.
        beat = resolved["beat"]
        if beat:
            out["beat_offset_p50_s"] = beat["offset_p50_s"]
            out["beat_offset_max_s"] = beat["offset_max_s"]
            out["beat_aligned_share"] = beat["aligned_share"]
        # Camera direction is a tendency to notice, never a quota. Tiny zooms are holds.
        pushes = pulls = 0
        for it in items:
            motion = it.get("motion") or {}
            if not isinstance(motion, dict):
                continue
            f0, f1 = motion.get("from") or {}, motion.get("to") or {}
            if not isinstance(f0, dict) or not isinstance(f1, dict):
                continue
            delta = float(f1.get("zoom", 1.0)) - float(f0.get("zoom", 1.0))
            if abs(delta) < 0.02:
                continue
            pushes += int(delta > 0)
            pulls += int(delta < 0)
        moves = pushes + pulls
        out["motion_moves"] = moves
        out["motion_push_share"] = round(pushes / moves, 2) if moves else None
        out["motion_pull_share"] = round(pulls / moves, 2) if moves else None
        # Effects are accents. On B23 six shots used punch/flash; each four-beat punch added
        # several zoom pulses, which read as a shake on the music.
        accented = 0
        for it in items:
            if {"punch", "shake", "glitch", "flash"} & set(reel.shot_effects(prog, it)):
                accented += 1
        out["effect_accent_shots"] = accented
        out["effect_accent_share"] = round(accented / len(items), 2) if items else None
        # B20 held one html layer across most of the film; B23 restarted nine text layers with
        # their shots. The shared resolver applies the renderer's `on` / absolute timing rules.
        layer_spans, hard_short = [], 0
        for ly in resolved["layers"]:
            if ly.get("type") not in ("text", "html", "shape", "image"):
                continue
            span, ln = int(ly["span_shots"]), float(ly["length"])
            layer_spans.append(span)
            if span <= 1 and ln <= 3.0 and not ly["has_enter"] and not ly["has_exit"]:
                hard_short += 1
        out["layers_measured"] = len(layer_spans)
        out["layer_longest_span_shots"] = max(layer_spans) if layer_spans else 0
        out["layer_single_shot_share"] = (round(sum(s <= 1 for s in layer_spans) / len(layer_spans), 2)
                                          if layer_spans else None)
        out["layers_hard_short"] = hard_short
        on_end = False
        for ly in prog.get("layers") or []:
            if not isinstance(ly, dict):
                continue
            at, ln = float(ly.get("at") or 0), float(ly.get("length") or 0)
            if ln > 0 and at < total - 0.05 and at + ln >= total - 0.5:
                on_end = True
        for ov in prog.get("overlays") or []:
            if not isinstance(ov, dict):
                continue
            at, ln = float(ov.get("at") or 0), float(ov.get("out") or 0) - float(ov.get("in") or 0)
            if ln > 0 and at < total - 0.05 and at + ln >= total - 0.5:
                on_end = True
        if items and (items[-1].get("caption") or items[-1].get("vo")):
            on_end = True
        out["end_card_present"] = on_end
    except Exception as exc:  # noqa: BLE001 - a failed measurement is reported
        out["program_error"] = str(exc)[:160]
    return out


def findings(m: Dict[str, Any], purpose: str = "promo") -> List[Dict[str, str]]:
    """Each measured number that crosses its line, with what to change."""
    notes = []

    def add(area, finding, fix):
        notes.append({"area": area, "finding": finding, "fix": fix})

    # Calibration on B22 against two professional references (2026-12-09; the same code on the
    # three films). A number alone is not a finding: each line below is a RELATION the
    # references satisfy and B22 does not.
    looks, shots = m.get("unique_looks"), int(m.get("shots_measured") or 0)
    if looks is not None and shots >= 2 and looks < min(3, shots):
        # the old line needed 6 shots: B22 (4 shots, 1 look) - the flattest film - got nothing
        add("looks", f"{shots} shots share {looks} look(s)",
            "vary the picture: a 3D render, a designed frame, another grade or framing for some shots")
    dark = (m.get("luma_median") or 0) < DARK_MEDIAN
    if (m.get("uniform_pct") or 0) > 55 and dark:
        # ref-2 is 59 % flat on a white field and is professional: flat is empty only in the dark
        add("empty", f"{m['uniform_pct']} % of the frame is flat on a dark field",
            "fill or frame tighter: step inside plates, add a layer, a texture or a graphic element")
    if m.get("min_text_pct") is not None and m["min_text_pct"] < TEXT_MIN_FRAC * 100:
        add("text", f"the smallest text is {m['min_text_px']} px ({m['min_text_pct']} % of the height): "
            f"'{m.get('min_text_of')}'", "make it at least 24 px at 1080 (or cut the words)")
    for o in (m.get("caption_overlaps") or [])[:4]:
        add("caption", f"text '{o['text']}' at {o['at_s']} s sits on busy picture (edge {o['edge']})",
            "give it a backing plate (style.bg), move it to a calm area, or blur/dim the shot behind it")
    for span in (m.get("similar_shots") or [])[:2]:
        add("rhythm", f"shots {span['first'] + 1}-{span['last'] + 1} share similar sampled frames "
            f"at {span['from']:.2f}-{span['to']:.2f} s",
            "compare those frames for repeated source material or an intentional hold")
    if (m.get("longest_freeze_s") or 0) > FREEZE_S:
        add("freeze", f"the picture freezes for {m['longest_freeze_s']} s",
            "a still needs life: a motion push, a layer that moves, or cut sooner")
    if m.get("hard_cuts") == 0 and purpose in ("promo", "social", "trailer"):
        add("cuts", "no hard cuts measured: one long take or only dissolves",
            "if that is not the idea, cut on the strongest moments")
    if (m.get("luma_floor_share") or 0) >= 0.5:
        add("tone", f"{int(m['luma_floor_share'] * 100)} % of the frames are almost black "
            f"(median luma {m.get('luma_median')})",
            "lift the grade, add a bright field or a light source - the picture has no range")
    if m.get("tonal_range") is not None and m["tonal_range"] < 90 and (m.get("luma_median") or 0) < LIGHT_MEDIAN:
        # ref-2 is high-key white (range 8.3): a light field carries its range in the ink
        add("tone", f"the median tonal range is {m['tonal_range']} (p99 - p50)",
            "one bright element per shot: a light, warm paper, a highlight")
    share = m.get("low_energy_cut_share")
    if share is not None and share >= LOW_ENERGY_CUT_SHARE and (m.get("hard_cuts") or 0) >= 2:
        add("cuts", f"{share:.0%} of the cuts change almost nothing (L1 under {CUT_ENERGY_MIN:.0f})",
            "cut to a different composition, not to the same frame")
    take = m.get("longest_take_pct")
    if (take is not None and take >= 0.8 and (m.get("total_s") or 0) >= 20 and looks is not None
            and looks <= 2):
        add("cuts", f"one clip holds {take:.0%} of the {m.get('total_s')} s piece and the picture has "
            f"{looks} look(s)",
            "film separate shots (one board_film or clip per move), or cut the take into items with "
            "in/out and set a designed frame between them")
    if m.get("ui_px") is not None and m["ui_px"] < UI_PX_MIN:
        # B22 stayed wide: about 4 px. A take that steps inside a plate shows 11 px or more.
        add("legibility", f"the plate type is {m['ui_px']} px on screen through the filmed takes",
            "step inside a plate or fill it (inside / fill / zoom) for the close shots; film the wide "
            "field only to establish the space")
    aligned = m.get("beat_aligned_share")
    if aligned is not None and aligned < 0.5:
        add("rhythm", f"only {aligned:.0%} of the cuts land within {BEAT_TOLERANCE_S:.2f} s of the music "
            f"(median drift {m.get('beat_offset_p50_s')} s, worst {m.get('beat_offset_max_s')} s)",
            "if these cuts are meant to ride the music, use beat lengths (video_edit beats) and check "
            "the transition overlaps; a deliberate off-beat cut can stay")
    moves = int(m.get("motion_moves") or 0)
    push, pull = m.get("motion_push_share"), m.get("motion_pull_share")
    if moves >= 6 and max(push or 0, pull or 0) >= MOTION_ONE_WAY:
        direction = "push in" if (push or 0) >= (pull or 0) else "pull back"
        share = max(push or 0, pull or 0)
        add("motion", f"{share:.0%} of the {moves} zoom moves {direction}",
            "a hold, a move in the other direction, or a lateral move can reset the eye; change the "
            "camera where the idea changes, not to fill a quota")
    accents = int(m.get("effect_accent_shots") or 0)
    if accents >= 5 and (m.get("effect_accent_share") or 0) >= 0.3:
        add("motion", f"{accents} shots add a punch, shake, glitch or flash "
            f"({m.get('effect_accent_share'):.0%} of the film); each punch can pulse on every beat",
            "keep these accents for the few moments that need emphasis; a clean cut, a hold, or an "
            "unpulsed camera move can carry the others")
    if (int(m.get("layers_measured") or 0) >= 4 and (m.get("total_s") or 0) >= 15
            and (m.get("layer_single_shot_share") or 0) >= 0.75
            and int(m.get("layer_longest_span_shots") or 0) <= 1):
        detail = (f"; {m['layers_hard_short']} short layers also have no enter/exit"
                  if m.get("layers_hard_short") else "")
        add("continuity", f"{m['layers_measured']} text/graphic layers restart with their shots; none "
            f"carries an element across a cut{detail}",
            "when several shots share one idea, hold an element across the cut or repeat its "
            "entrance/exit treatment; separate ideas can keep separate layers")
    for b in (m.get("ink_clipped_at_edge") or [])[:4]:
        if "overlay" in b and b.get("box"):
            # A container can include transparent padding. Geometry alone
            # cannot prove that lettering was cut or needs a repair.
            x, y, w, h = b["box"]
            add("overlay", f"overlay {b['overlay']} at {b['at_s']} s extends into the "
                f"{', '.join(b['sides'])} margin (top-left {x:g},{y:g}, size {w:g}x{h:g})",
                "check visible content in the composite; the box includes transparent padding")
            continue
        add("safe", f"{(b.get('text') or b.get('overlay'))!r} touches the {', '.join(b['sides'])} frame edge",
            f"keep text and banners inside 0.08..0.92{_fits_at(b)}, or make the bleed deliberate")
    for c in (m.get("text_collisions") or [])[:4]:
        add("text", f"'{c['a']}' covers '{c['b']}' (IoU {c['iou']}) at {c.get('at_s')}",
            f"move one, shorten it, or back the top one{c.get('fits') or ''}")
    for e in (m.get("overlay_empty") or [])[:4]:
        add("overlay", f"overlay {e['overlay']} at {e.get('at_s')} has no ink",
            "fill it with words or a shape, or remove it")
    if m.get("subject_area") is not None and m["subject_area"] < 0.03:
        add("subject", f"the largest busy region is {m['subject_area']} of the frame",
            "give the frame one subject: a hero plate, a crop, a light")
    if (m.get("end_card_delta") is not None and m["end_card_delta"] < 3
            and m.get("end_card_present") is False):
        add("end", f"the film stops on a still frame (the last 1.5 s change by {m['end_card_delta']}) "
            "and nothing designed is on screen",
            "end on a designed card (video_card style end, a mark, a wordmark) or cut sooner")
    for s in (m.get("overlay_continuity") or [])[:4]:
        add("overlay", f"overlay {s['overlay']} spans {s['shots']} shots but lands on no cut "
            f"({s['off_cut_s']} s off)",
            "start and end it on cuts, or give it a job that justifies crossing them")
    for o in (m.get("overlay_occludes_subject") or [])[:4]:
        add("overlay", f"overlay {o['overlay']} at {o['at_s']} s covers busy picture "
            f"(edge {o['edge']}, {int(o['cover'] * 100)}% of frame)",
            "shrink it, move it off the subject, or back it opaquely")
    return notes


def lint(ffmpeg: str, export_path: str, prog: Dict[str, Any], source_frame=None, purpose: str = "promo",
         native_fps: float = 30.0, ui_px: Optional[float] = None) -> Dict[str, Any]:
    """`ui_px`: the plate type a filmed board showed on screen (board_film records it per take)."""
    m: Dict[str, Any] = {}
    if ui_px is not None:
        m["ui_px"] = ui_px
    try:
        m.update(frame_lints(ffmpeg, export_path, native_fps, prog))
    except Exception as exc:  # noqa: BLE001 - a failed measurement is reported, not raised
        logger.warning("[lints] frame measurement failed path=%s: %r", export_path, exc)
        m["frame_error"] = str(exc)[:160]
    try:
        m.update(text_lints(prog, source_frame))
    except Exception as exc:  # noqa: BLE001
        logger.warning("[lints] text measurement failed: %r", exc)
        m["text_error"] = str(exc)[:160]
    m["findings"] = findings(m, purpose)
    return m
