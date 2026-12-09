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

logger = logging.getLogger(__name__)

# A cut is a drop in STRUCTURE, not in brightness: on the dark board a real cut moved the mean
# gray by only 0.01-0.04 (B7, measured 2026-12-08). Correlation of consecutive normalized 48x27
# thumbnails at 10 fps: hard cuts 0.02-0.12, transitions and fast moves 0.3-0.6, holds ~1.
CUT_CORR = 0.25          # below: a hard cut
SOFT_CORR = 0.6          # below (and above CUT_CORR): a transition or a fast move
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


def frame_lints(ffmpeg: str, path: str, native_fps: float = 30.0) -> Dict[str, Any]:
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
    # B19 reference study (2026-12-08): the references carry a real tonal range and a
    # bright field; B19 was near-black in every frame. A cut that changes almost nothing
    # is not a cut. Both are measured here, from the same decode.
    med = np.median(gray, axis=(1, 2)) * 255
    p50 = np.percentile(gray, 50, axis=(1, 2)) * 255
    p99 = np.percentile(gray, 99, axis=(1, 2)) * 255
    cut_energy = [round(float(np.abs(f[i] - f[i - 1]).mean() * 255), 1) for i in merged if 0 < i < len(f)]
    # ── the reference-study facts (2026-12-09) ────────────────────────────────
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
    return {"hard_cuts": len(merged), "cuts_per_min": round(len(merged) / max(secs, 1e-6) * 60, 1),
            "cut_times_s": [round(c / 10.0, 1) for c in merged[:40]], "soft_changes": len(soft),
            "shots_measured": len(prints),
            "unique_looks": len(looks), "uniform_pct": round(uniform * 100, 1),
            "dup_rate": round(float(same.mean()) if len(same) else 0.0, 3),
            "longest_freeze_s": round(best / fps2, 2),
            "luma_floor_share": round(float((med < 16).mean()), 2),
            "luma_median": round(float(np.median(med)), 1),
            "tonal_range": round(float(np.median(p99 - p50)), 1),
            "cut_energy_min": min(cut_energy) if cut_energy else None,
            "subject_area": subject_area, "depth_planes": depth_planes,
            "end_card_delta": end_card_delta, "actor_frames": actor_frames}


def program_text(prog: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Every text the program puts on screen: (size px at program height, box 0..1, backed)."""
    out = []
    for ly in prog.get("layers") or []:
        if ly.get("type") != "text":
            continue
        st = ly.get("style") or {}
        w, h = float(ly.get("w", .5)), float(ly.get("h", .2))
        box = (float(ly.get("x", .5)) - w / 2, float(ly.get("y", .5)) - h / 2, w, h)
        sizes = [int(st.get("size") or 72)] + ([28] if ly.get("sub") else []) + ([20] if ly.get("kicker") else [])
        out.append({"id": ly.get("id"), "on": ly.get("on"), "at": ly.get("at"), "box": box, "px": min(sizes),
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
            bleed.append({"layer": t["id"], "text": t["text"], "sides": sides,
                          "box": [round(v, 3) for v in (x, y, w, h)]})
    for i, ov in enumerate(prog.get("overlays") or []):
        if not isinstance(ov, dict) or not ov.get("w"):
            continue
        x, y = float(ov.get("x", .5)), float(ov.get("y", .5))
        w, h = float(ov["w"]), float(ov.get("h") or 0)
        sides = [s for s, bad in (("left", x - w / 2 < 0.08), ("top", y - h / 2 < 0.08),
                                 ("right", x + w / 2 > 0.92), ("bottom", y + h / 2 > 0.92)) if bad]
        if sides:
            bleed.append({"overlay": ov.get("id") or i, "sides": sides})
    out["ink_clipped_at_edge"] = bleed[:8]
    collisions = []
    for i, a in enumerate(texts):
        for b in texts[i + 1:]:
            if a.get("on") and b.get("on") and a["on"] != b["on"]:
                continue
            iou = _iou(a["box"], b["box"])
            if iou > 0.05:
                collisions.append({"a": a["text"], "b": b["text"], "iou": round(iou, 2),
                                   "at_s": a.get("at") or b.get("at")})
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
            if source_frame and ov.get("clip"):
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
                x, y = float(ov.get("x", .5)), float(ov.get("y", .5))
                w, h = float(ov.get("w") or 1), float(ov.get("h") or 1)
                x0, y0 = max(0, int((x - w / 2) * ww)), max(0, int((y - h / 2) * hh))
                crop = img[y0:max(y0 + 1, int((y + h / 2) * hh)), x0:max(x0 + 1, int((x + w / 2) * ww))]
                if crop.size < 16:
                    continue
                edge = float((np.abs(np.diff(crop, axis=0)).mean() + np.abs(np.diff(crop, axis=1)).mean()) / 2)
                if edge > BUSY_EDGE:
                    occl.append({"overlay": ov.get("id") or i, "at_s": at, "edge": round(edge, 3),
                                 "cover": round(w * h, 2)})
    except Exception as exc:  # noqa: BLE001 - a failed measurement is reported
        out["overlay_error"] = str(exc)[:160]
    out["overlay_continuity"] = spans[:8]
    out["overlay_occludes_subject"] = occl[:8]
    return out


def findings(m: Dict[str, Any], purpose: str = "promo") -> List[Dict[str, str]]:
    """Each measured number that crosses its line, with what to change."""
    notes = []

    def add(area, finding, fix):
        notes.append({"area": area, "finding": finding, "fix": fix})

    if m.get("unique_looks") is not None and m.get("shots_measured", 0) >= 6 and m["unique_looks"] <= 2:
        add("looks", f"{m['shots_measured']} shots share {m['unique_looks']} look(s)",
            "vary the picture: a 3D render, a designed frame, another grade or framing for some shots")
    if (m.get("uniform_pct") or 0) > 55:
        add("empty", f"{m['uniform_pct']} % of the frame is flat on average",
            "fill or frame tighter: step inside plates, add a layer, a texture or a graphic element")
    if m.get("min_text_pct") is not None and m["min_text_pct"] < TEXT_MIN_FRAC * 100:
        add("text", f"the smallest text is {m['min_text_px']} px ({m['min_text_pct']} % of the height): "
            f"'{m.get('min_text_of')}'", "make it at least 24 px at 1080 (or cut the words)")
    for o in (m.get("caption_overlaps") or [])[:4]:
        add("caption", f"text '{o['text']}' at {o['at_s']} s sits on busy picture (edge {o['edge']})",
            "give it a backing plate (style.bg), move it to a calm area, or blur/dim the shot behind it")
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
    if m.get("tonal_range") is not None and m["tonal_range"] < 90:
        add("tone", f"the median tonal range is {m['tonal_range']} (p99 - p50)",
            "one bright element per shot: a light, warm paper, a highlight")
    if m.get("cut_energy_min") is not None and m["cut_energy_min"] < 25:
        add("cuts", f"a cut changes almost nothing (L1 {m['cut_energy_min']})",
            "cut to a different composition, not to the same frame")
    for b in (m.get("ink_clipped_at_edge") or [])[:4]:
        add("safe", f"{(b.get('text') or b.get('overlay'))!r} touches the {', '.join(b['sides'])} frame edge",
            "keep text and banners inside 0.08..0.92, or make the bleed deliberate")
    for c in (m.get("text_collisions") or [])[:4]:
        add("text", f"'{c['a']}' covers '{c['b']}' (IoU {c['iou']}) at {c.get('at_s')}",
            "move one, shorten it, or back the top one")
    for e in (m.get("overlay_empty") or [])[:4]:
        add("overlay", f"overlay {e['overlay']} at {e.get('at_s')} has no ink",
            "fill it with words or a shape, or remove it")
    if m.get("subject_area") is not None and m["subject_area"] < 0.03:
        add("subject", f"the largest busy region is {m['subject_area']} of the frame",
            "give the frame one subject: a hero plate, a crop, a light")
    if m.get("end_card_delta") is not None and m["end_card_delta"] < 3:
        add("end", f"the last 1.5 s change by only {m['end_card_delta']}",
            "make the end card arrive (a reveal, a line, a mark) or cut sooner")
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
         native_fps: float = 30.0) -> Dict[str, Any]:
    m: Dict[str, Any] = {}
    try:
        m.update(frame_lints(ffmpeg, export_path, native_fps))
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
