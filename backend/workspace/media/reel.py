"""IRIS Reel - the edit program and its FFmpeg compiler (D14, REQ-8 AC5-AC7, D26).

Plain picture: an edit decision list on paper, and a projectionist who follows it
exactly. The program is plain JSON on the video plate (each edit a version); this
module turns it into ONE FFmpeg filter graph; FFmpeg does every pixel in native code.

The program is a general editor, not a template - the agent chooses the style:

  {"reel": 1, "fps": 30, "size": [1920, 1080],
   "items": [ {                                         # the main track, in order
      "clip": "<file>", "in": 0, "out": 6, "still": false,   # still = an image held for out-in s
      "speed": 1.0, "reverse": false,
      "motion": {"from": {"zoom": 1, "x": .5, "y": .5}, "to": {"zoom": 1.2, "x": .6, "y": .45},
                 "ease": "inout"},                       # a camera move inside the shot
      "color": {"brightness": 0, "contrast": 1, "saturation": 1, "gamma": 1,
                "temperature": 6500, "grade": "teal_orange", "vignette": .3,
                "grain": 6, "blur": 0, "sharpen": .6},
      "transition": {"kind": "smoothleft", "dur": .5},   # INTO this item ("cut" = none)
      "caption": "<png>", "caption_in": .5, "caption_out": 5,
      "vo": "<wav>", "vo_at": .35 } ],
   "overlays": [ {"clip": "<file>", "at": 3, "in": 0, "out": 4, "still": false,
                  "x": .05, "y": .05, "w": .3, "h": .3,  # fractions of the frame
                  "keys": {"x": [[0, .05], [2, .6]], "y": [...], "opacity": [...]},
                  "opacity": 1, "fade_in": .3, "fade_out": .3} ],
   "audio": [ {"src": "<file>", "at": 2, "in": 0, "out": 1.2, "gain_db": -6,
               "fade_in": 0, "fade_out": .2} ],
   "subtitles": [ {"png": "<png>", "t0": 1, "t1": 3.5} ],
   "music": {"src": "<file>", "gain_db": -20, "duck": true},
   "mix": {"loudness": -14}, "fade": {"in": .5, "out": .7}}

Only LGPL filters are used (CT-13): trim, setpts, reverse, fps, scale, crop, zoompan,
pad, format, eq, colortemperature, colorbalance, curves, vignette, noise, gblur,
unsharp, overlay, fade, xfade, concat, colorchannelmixer, adelay, atrim, asetpts,
volume, amix, apad, sidechaincompress, afade, loudnorm, aevalsrc, anoisesrc, lowpass,
highpass, bandpass, aecho, atempo, areverse.
"""
from __future__ import annotations

import logging
import math
import wave
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from backend.workspace.media import ffmpeg as ff

logger = logging.getLogger(__name__)

VO_RATE = 48000
BEAT_TOLERANCE_S = 0.06  # about two frames at 30 fps; B23's cuts drifted up to 0.22 s off the grid
TRANSITIONS = (
    "cut", "fade", "fadeblack", "fadewhite", "dissolve", "distance", "pixelize", "radial",
    "wipeleft", "wiperight", "wipeup", "wipedown", "slideleft", "slideright", "slideup", "slidedown",
    "smoothleft", "smoothright", "smoothup", "smoothdown", "circleopen", "circleclose", "circlecrop",
    "rectcrop", "vertopen", "vertclose", "horzopen", "horzclose", "diagtl", "diagtr", "diagbl", "diagbr",
    "hlslice", "hrslice", "vuslice", "vdslice", "hblur", "zoomin", "squeezeh", "squeezev",
    "coverleft", "coverright", "revealleft", "revealright",
)
def tone(contrast: float = 1.0, brightness: float = 0.0, saturation: float = 1.0, gamma: float = 1.0) -> str:
    """Brightness / contrast / gamma / saturation with LGPL filters (CT-13). FFmpeg's `eq` is a
    GPL filter (configure: eq_filter_deps="gpl") - an LGPL build does not have it, so a reel that
    used it could not render there (owner check, 2026-12-08). The luma is shaped by lutyuv with
    eq's own formula; saturation by hue=s."""
    parts = []
    if contrast != 1.0 or brightness or gamma != 1.0:
        expr = (f"clip(pow(max((val/maxval-0.5)*{float(contrast):.4f}+0.5+{float(brightness):.4f},0),"
                f"{1.0 / max(0.05, float(gamma)):.4f})*maxval,minval,maxval)")
        parts.append(f"lutyuv=y='{expr}'")   # quoted: the commas stay inside the value
    if saturation != 1.0:
        parts.append(f"hue=s={float(saturation):.3f}")
    return ",".join(parts)


GRADES = {
    "none": "",
    "teal_orange": "colorbalance=rs=-.08:gs=-.02:bs=.12:rh=.12:gh=.02:bh=-.10," + tone(contrast=1.06, saturation=1.12),
    "warm": "colortemperature=temperature=5200," + tone(saturation=1.08),
    "cool": "colortemperature=temperature=8200," + tone(saturation=1.02),
    "mono": tone(contrast=1.12, saturation=0),
    "vintage": "curves=preset=vintage," + tone(saturation=.85),
    "punch": tone(contrast=1.14, saturation=1.22) + ",unsharp=5:5:.5",
    "film": "curves=preset=medium_contrast," + tone(saturation=.92) + ",noise=alls=5:allf=t",
    "neon": tone(contrast=1.18, saturation=1.45, gamma=.95) + ",colorbalance=bs=.15:rh=.08",
    "soft": tone(contrast=.92, brightness=.03, saturation=.9) + ",gblur=sigma=.6",
}
EASES = ("linear", "in", "out", "inout")
# Shot effects (owner 2026-12-07: "any style as if it was using Final Cut or Premiere").
# Beat effects use the program's beat grid (beats/music_in, set when the music is added).
EFFECTS = ("punch", "shake", "glitch", "flash", "chroma", "drift")

# ── the audio effect chain (owner's step 5, 2026-12-08) ───────────────────────
# One chain for every sound in the mix - a sound effect, a voice line, other music, the bed.
# LGPL filters only (CT-13): aecho, the biquads (equalizer, highpass, lowpass), acompressor,
# asetrate + atempo (pitch with the length kept), chorus, areverse, extrastereo.
AUDIO_FX = {
    "reverb": "0..1 - room size and tail",
    "echo": "{delay_ms 20..2000, decay 0..0.9}",
    "eq": "{low_db, mid_db, high_db} -24..24",
    "highpass": "Hz 20..8000 - remove rumble / thin it out",
    "lowpass": "Hz 200..20000 - soften / muffle",
    "compress": "ratio 1.5..20 - even out and add punch",
    "pitch": "semitones -12..12 (length kept)",
    "telephone": "true - a phone / radio band",
    "chorus": "true - a doubled, wider voice",
    "reverse": "true - a reversed swell",
    "width": "0..3 - stereo width (1 = as is)",
}


def validate_audio_fx(fx, path: str = "fx") -> List[str]:
    if fx in (None, {}):
        return []
    if not isinstance(fx, dict):
        return [f"{path}: an object of effects {sorted(AUDIO_FX)}"]
    errs = [f"{path}.{k}: one of {sorted(AUDIO_FX)}" for k in fx if k not in AUDIO_FX]

    def rng(k, lo, hi):
        v = fx.get(k)
        if v is not None and not (isinstance(v, (int, float)) and lo <= float(v) <= hi):
            errs.append(f"{path}.{k}: {lo}..{hi}")

    rng("reverb", 0, 1)
    rng("highpass", 20, 8000)
    rng("lowpass", 200, 20000)
    rng("compress", 1.5, 20)
    rng("pitch", -12, 12)
    rng("width", 0, 3)
    if "echo" in fx:
        e = fx["echo"] if isinstance(fx["echo"], dict) else {}
        if not (20 <= float(e.get("delay_ms", 0) or 0) <= 2000 and 0 <= float(e.get("decay", -1)) <= 0.9):
            errs.append(f"{path}.echo: {{delay_ms 20..2000, decay 0..0.9}}")
    if "eq" in fx:
        e = fx["eq"] if isinstance(fx["eq"], dict) else {}
        for b in ("low_db", "mid_db", "high_db"):
            if b in e and not -24 <= float(e[b]) <= 24:
                errs.append(f"{path}.eq.{b}: -24..24")
    return errs


def audio_fx_chain(fx) -> List[str]:
    """The filters for one sound's effects, in a fixed order (clean up, shape, colour, space)."""
    if not isinstance(fx, dict) or not fx:
        return []
    ch: List[str] = []
    if fx.get("reverse"):
        ch.append("areverse")
    if fx.get("pitch"):
        r = 2 ** (float(fx["pitch"]) / 12.0)
        ch += [f"asetrate={int(VO_RATE * r)}", f"aresample={VO_RATE}"]
        t = 1.0 / r                       # keep the length: atempo takes 0.5..2 per stage
        while t < 0.5:
            ch.append("atempo=0.5")
            t /= 0.5
        while t > 2.0:
            ch.append("atempo=2.0")
            t /= 2.0
        ch.append(f"atempo={t:.5f}")
    if fx.get("telephone"):
        ch += ["highpass=f=300", "lowpass=f=3400"]
    if fx.get("highpass"):
        ch.append(f"highpass=f={float(fx['highpass']):.0f}")
    if fx.get("lowpass"):
        ch.append(f"lowpass=f={float(fx['lowpass']):.0f}")
    eq = fx.get("eq") if isinstance(fx.get("eq"), dict) else {}
    for f0, key in ((120, "low_db"), (1000, "mid_db"), (8000, "high_db")):
        if eq.get(key):
            ch.append(f"equalizer=f={f0}:t=q:w=1:g={float(eq[key]):.1f}")
    if fx.get("compress"):
        ch.append(f"acompressor=threshold=0.1:ratio={float(fx['compress']):.1f}:attack=5:release=120:makeup=2")
    if fx.get("chorus"):
        ch.append("chorus=0.6:0.9:50|60:0.4|0.32:0.25|0.4:2|2.3")
    if isinstance(fx.get("echo"), dict):
        e = fx["echo"]
        ch.append(f"aecho=0.8:0.85:{float(e.get('delay_ms', 250)):.0f}:{float(e.get('decay', 0.4)):.2f}")
    if fx.get("reverb"):
        a = float(fx["reverb"])
        d1, d2, d3 = (int(40 + 60 * a), int(80 + 140 * a), int(120 + 260 * a))
        ch.append(f"aecho=0.8:0.88:{d1}|{d2}|{d3}:{0.25 + 0.3 * a:.2f}|{0.18 + 0.25 * a:.2f}|{0.1 + 0.2 * a:.2f}")
    if fx.get("width") is not None and float(fx["width"]) != 1.0:
        ch.append(f"extrastereo=m={float(fx['width']):.2f}")
    return ch

_BEAT_FX_MAX = 24          # beat events per shot (bounded expressions)
# Looks: a whole-video style in one word. Each fills only what a shot did not set itself.
LOOKS = {
    "tech": {"grade": "teal_orange", "vignette": 0.25, "effects": [], "caption_anim": "rise",
             "transition": {"kind": "smoothleft", "dur": 0.35}, "cut_sound": "whoosh"},
    "energetic": {"grade": "punch", "effects": [], "caption_anim": "scale",
                  "transition": {"kind": "zoomin", "dur": 0.3}, "cut_sound": "swipe"},
    "cinematic": {"grade": "film", "vignette": 0.45, "effects": ["drift"], "caption_anim": "blur",
                  "transition": {"kind": "fadeblack", "dur": 0.6}, "cut_sound": None},
    "clean": {"grade": None, "effects": ["drift"], "caption_anim": "fade",
              "transition": {"kind": "fade", "dur": 0.4}, "cut_sound": None},
}


def shot_effects(program, item):
    """Grades are global. Repeated beat hits must be authored on the shot."""
    return item.get("effects", LOOKS.get(program.get("look"), {}).get("effects")) or []


def _local_beats(program: Dict[str, Any], start: float, length: float, every: int = 1) -> List[float]:
    """Beat times inside one shot, in the shot's own seconds (0..length)."""
    m_in = float((program.get("music") or {}).get("in", 0) or 0)
    out = []
    for k, b in enumerate(program.get("beats") or []):
        t = float(b) - m_in - start
        if 0.02 <= t < length - 0.02 and k % max(1, every) == 0:
            out.append(round(t, 3))
    return out[:_BEAT_FX_MAX]


def _windows(times: List[float], dur: float) -> str:
    return "+".join(f"between(t,{t:.3f},{t + dur:.3f})" for t in times) or "0"
ITEM_MAX_S = 600.0


class ProgramError(ValueError):
    pass


# ── voice, music, sound (made here: no licensed assets needed) ─────────────

def synth_voice(text: str, out_wav: str) -> Optional[float]:
    """Speak `text` with IRIS's TTS into a WAV. Returns seconds, or None when TTS is off."""
    import numpy as np

    from backend.agent import tts as _tts

    audio = _tts.get_tts_manager().synthesize(text)
    if audio is None or not len(audio):
        logger.warning("[reel] tts returned no audio chars=%d", len(text or ""))
        return None
    pcm = (np.clip(audio, -1.0, 1.0) * 32767).astype("<i2").tobytes()
    with wave.open(out_wav, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(int(_tts.OUTPUT_SAMPLE_RATE))
        w.writeframes(pcm)
    return len(audio) / float(_tts.OUTPUT_SAMPLE_RATE)


MUSIC_MOODS = ("ambient", "pulse", "cinematic", "bright")


def music_bed(seconds: float, out_wav: str, mood: str = "ambient", bpm: int = 100) -> str:
    """A procedural music bed. ambient = soft pad; pulse = pad + soft kick and hats
    (a tech-product beat); cinematic = low drones and a slow swell; bright = major pad, light pulse."""
    dur = max(2.0, seconds + 1.0)
    beat = 60.0 / max(60, min(160, int(bpm)))
    if mood in ("ambient", "pulse"):
        notes = [(110.0, 0.0), (164.81, 1.3), (220.0, 2.1), (261.63, 0.7), (329.63, 2.9), (493.88, 4.2)]
    elif mood == "bright":
        notes = [(130.81, 0.0), (196.0, 1.1), (261.63, 2.0), (329.63, 0.6), (392.0, 2.7), (587.33, 3.9)]
    elif mood == "cinematic":
        notes = [(55.0, 0.0), (82.41, 1.7), (110.0, 0.9), (164.81, 2.4), (207.65, 3.3)]
    else:
        raise ProgramError(f"mood is one of {list(MUSIC_MOODS)}")
    swell = "0.06" if mood != "cinematic" else "0.025"
    pad = "+".join(f"0.10*sin(2*PI*{f}*t)*(0.55+0.45*sin(2*PI*{swell}*t+{ph}))" for f, ph in notes)
    if mood == "cinematic":
        pad = f"({pad})*min(1,t/6)"
    parts = [pad]
    if mood in ("pulse", "bright"):
        # kick: a 55->45 Hz thump each beat; hats: filtered-noise ticks on the off-beats
        kick = f"0.55*sin(2*PI*(45+40*exp(-mod(t,{beat})*30))*mod(t,{beat}))*exp(-mod(t,{beat})*9)"
        parts.append(kick if mood == "pulse" else f"0.5*{kick}")
    expr = "+".join(parts)
    args = ["-f", "lavfi", "-i", f"aevalsrc='{expr}|{expr}':s={VO_RATE}:d={dur:.2f}"]
    filt = "[0:a]lowpass=f=1800,aecho=0.8:0.7:90|160:0.22|0.16[p]"
    if mood in ("pulse", "bright"):
        args += ["-f", "lavfi", "-i", f"anoisesrc=d={dur:.2f}:c=white:r={VO_RATE}:a=0.5"]
        hat = (f"[1:a]highpass=f=7000,volume='0.18*exp(-mod(t+{beat / 2},{beat})*60)':eval=frame,"
               f"aformat=channel_layouts=stereo[h];[p][h]amix=inputs=2:normalize=0[p2]")
        filt += ";" + hat
        last = "p2"
    else:
        last = "p"
    filt += f";[{last}]afade=t=in:d=2,afade=t=out:st={max(0.0, dur - 3):.2f}:d=3[out]"
    ff.run([*args, "-filter_complex", filt, "-map", "[out]", "-c:a", "pcm_s16le", out_wav], timeout=180, label="music")
    return out_wav


SOUNDS = ("whoosh", "riser", "impact", "tick", "chime", "swipe")


def sound_effect(kind: str, out_wav: str, seconds: Optional[float] = None) -> str:
    """Short sound effects for cuts and reveals, made from noise and tones."""
    if kind not in SOUNDS:
        raise ProgramError(f"sound is one of {list(SOUNDS)}")
    d = float(seconds or {"whoosh": .9, "riser": 2.5, "impact": 1.4, "tick": .12, "chime": 1.6, "swipe": .45}[kind])
    r = VO_RATE
    if kind in ("whoosh", "swipe", "riser"):
        env = {"whoosh": f"sin(PI*t/{d})", "swipe": f"sin(PI*t/{d})", "riser": f"pow(t/{d},1.6)"}[kind]
        args = ["-f", "lavfi", "-i", f"anoisesrc=d={d}:c=pink:r={r}:a=0.8",
                "-af", f"bandpass=f=1200:width_type=o:w=2.4,volume='{env}':eval=frame,"
                       f"lowpass=f=6000,aecho=0.6:0.5:40:0.2"]
    elif kind == "impact":
        args = ["-f", "lavfi", "-i", f"aevalsrc='0.9*sin(2*PI*(40+70*exp(-t*12))*t)*exp(-t*3.2)':s={r}:d={d}",
                "-af", "lowpass=f=900,aecho=0.8:0.6:60|120:0.3|0.2"]
    elif kind == "tick":
        args = ["-f", "lavfi", "-i", f"aevalsrc='0.6*sin(2*PI*2400*t)*exp(-t*90)':s={r}:d={d}"]
    else:  # chime
        args = ["-f", "lavfi", "-i", f"aevalsrc='0.25*(sin(2*PI*1046.5*t)+0.6*sin(2*PI*1568*t)+0.4*sin(2*PI*2093*t))*exp(-t*2.4)':s={r}:d={d}",
                "-af", "aecho=0.7:0.6:120:0.25"]
    ff.run([*args, "-ac", "2", "-c:a", "pcm_s16le", out_wav], timeout=60, label="sound")
    return out_wav


# ── program checks ─────────────────────────────────────────────────────────

def _len(it: Dict[str, Any]) -> float:
    return max(0.1, (float(it["out"]) - float(it.get("in", 0.0))) / max(0.05, float(it.get("speed", 1.0) or 1.0)))


def _tr(program: Dict[str, Any], i: int) -> Tuple[str, float]:
    """The transition INTO item i (i >= 1)."""
    it = program["items"][i]
    t = it.get("transition") or LOOKS.get(program.get("look"), {}).get("transition") or program.get("transition") or {}
    kind = t.get("kind") or "cut"
    return (kind, 0.0) if kind == "cut" else (kind, float(t.get("dur", 0.5)))


def timeline(program: Dict[str, Any]) -> List[float]:
    starts, t = [], 0.0
    for i, it in enumerate(program["items"]):
        if i:
            t -= _tr(program, i)[1]
        starts.append(t)
        t += _len(it)
    return starts


def total_length(program: Dict[str, Any]) -> float:
    if not program.get("items"):
        return 0.0
    return timeline(program)[-1] + _len(program["items"][-1])


def resolve_composition(program: Dict[str, Any]) -> Dict[str, Any]:
    """The resolved composition clock for the renderer, read tools and critics (REQ-26).

    Shot starts already include transition overlaps. Layer `on` binds to a shot; an explicit
    length may extend it. Absolute at/length can cross cuts. An overlap of <=0.5 s in the next
    shot is a transition, not evidence that an element is held across the cut.
    """
    items = program.get("items") or []
    starts = timeline(program) if items else []
    lens = [_len(it) for it in items]
    total = total_length(program) if items else 0.0
    shots = [{"id": it.get("id"), "index": i, "start": round(starts[i], 3),
              "end": round(starts[i] + lens[i], 3), "length": round(lens[i], 3),
              "clip": it.get("clip"), "in": it.get("in", 0.0), "out": it.get("out")}
             for i, it in enumerate(items)]
    out: Dict[str, Any] = {"shots": shots, "cuts": [round(t, 3) for t in starts[1:]],
                           "total_s": round(total, 3), "layers": [], "skipped_layers": [], "beat": {}}
    ids = {it.get("id"): i for i, it in enumerate(items)}
    bounds = starts + [total] if starts else []
    for index, ly in enumerate(program.get("layers") or []):
        if not isinstance(ly, dict):
            out["skipped_layers"].append({"id": f"index:{index}", "reason": "not an object"})
            continue
        lid = str(ly.get("id") or f"index:{index}")
        idx = ids.get(ly.get("on"))
        if ly.get("on") and idx is None:
            out["skipped_layers"].append({"id": lid, "reason": "shot not found"})
            continue
        if idx is not None:
            at = starts[idx] + float(ly.get("at_offset") or 0)
            ln = float(ly.get("length") or lens[idx])
        else:
            at, ln = float(ly.get("at") or 0), float(ly.get("length") or 3.0)
        ln = max(0.2, min(ln, total - at))
        if ln <= 0.2 or at >= total:
            out["skipped_layers"].append({"id": lid, "reason": "outside the composition"})
            continue
        span = sum(1 for a, b in zip(bounds, bounds[1:])
                   if min(at + ln, b) - max(at, a) > 0.5)
        out["layers"].append({"id": ly.get("id"), "index": index, "type": ly.get("type"),
                              "on": ly.get("on"), "at": at, "length": ln,
                              "span_shots": span, "has_enter": bool(ly.get("enter")),
                              "has_exit": bool(ly.get("exit"))})
    beats = [float(b) for b in (program.get("beats") or [])]
    music = program.get("music") or {}
    music_in = float(music.get("in") or 0) if isinstance(music, dict) else 0.0
    offsets = sorted(min(abs(cut + music_in - b) for b in beats)
                     for cut in starts[1:]) if beats else []
    if offsets:
        out["beat"] = {"aligned_share": round(sum(o <= BEAT_TOLERANCE_S for o in offsets) / len(offsets), 3),
                       "offset_p50_s": round(offsets[len(offsets) // 2], 3),
                       "offset_max_s": round(offsets[-1], 3)}
    return out


def layer_times(program: Dict[str, Any], ids: Optional[List[str]] = None, cap: int = 12) -> List[str]:
    """When each picture layer plays, in words: 'l3 "Visit us" plays 3-4 s of 4 s'."""
    clock = resolve_composition(program)
    words = {str(ly.get("id")): str(ly.get("text") or ly.get("type") or "layer")[:40]
             for ly in program.get("layers") or [] if isinstance(ly, dict)}
    rows = [(str(ly["id"]), f"plays {ly['at']:.4g}-{ly['at'] + ly['length']:.4g} s of {clock['total_s']:.4g} s")
            for ly in clock["layers"]]
    rows += [(ly["id"], f"does not play: {ly['reason']}") for ly in clock["skipped_layers"]]
    return [f'{i} "{words.get(i, "")}" {when}' for i, when in rows if ids is None or i in ids][:cap]


def validate(program: Dict[str, Any], check_files: bool = True) -> List[str]:
    """Problems with a program, by JSON path (empty = renderable)."""
    errs: List[str] = []
    W, H = program.get("size") or [1920, 1080]
    if not (16 <= int(W) <= 3840 and 16 <= int(H) <= 3840) or int(W) % 2 or int(H) % 2:
        errs.append("size: even numbers, 16..3840")
    items = program.get("items") or []
    if not items:
        errs.append("items: at least one item")

    def f_ok(path: str, ref: Any) -> None:
        if check_files and (not ref or not Path(str(ref)).is_file()):
            errs.append(f"{path}: no such file")

    for i, it in enumerate(items):
        p = f"items[{i}]"
        f_ok(p + ".clip", it.get("clip"))
        if float(it.get("out", 0)) <= float(it.get("in", 0)):
            errs.append(f"{p}: out must be after in")
        if _len(it) > ITEM_MAX_S:
            errs.append(f"{p}: longer than {ITEM_MAX_S:.0f} s")
        sp = float(it.get("speed", 1.0) or 1.0)
        if it.get("freeze") and (it.get("still") or it.get("reverse") or sp != 1):
            errs.append(f"{p}.freeze: use forward video at speed 1")
        if not 0.1 <= sp <= 8:
            errs.append(f"{p}.speed: 0.1..8")
        m = it.get("motion")
        if m:
            if m.get("ease", "inout") not in EASES:
                errs.append(f"{p}.motion.ease: one of {list(EASES)}")
            for end in ("from", "to"):
                z = float((m.get(end) or {}).get("zoom", 1.0))
                if not 1.0 <= z <= 4.0:
                    errs.append(f"{p}.motion.{end}.zoom: 1..4")
        bad_fx = [e for e in (it.get("effects") or []) if e not in EFFECTS]
        if bad_fx:
            errs.append(f"{p}.effects: {bad_fx} - one of {list(EFFECTS)}")
        c = it.get("color") or {}
        if c.get("grade") and c["grade"] not in GRADES:
            errs.append(f"{p}.color.grade: one of {list(GRADES)}")
        if i:
            kind, dur = _tr(program, i)
            if kind not in TRANSITIONS:
                errs.append(f"{p}.transition.kind: one of {list(TRANSITIONS)}")
            if dur and (dur >= _len(it) / 2 or dur >= _len(items[i - 1]) / 2):
                errs.append(f"{p}.transition.dur: shorter than half of both items")
        if it.get("caption"):
            f_ok(p + ".caption", it["caption"])
        if it.get("vo"):
            f_ok(p + ".vo", it["vo"])
    for j, ov in enumerate(program.get("overlays") or []):
        f_ok(f"overlays[{j}].clip", ov.get("clip"))
        if float(ov.get("out", 1)) <= float(ov.get("in", 0)):
            errs.append(f"overlays[{j}]: out must be after in")
    for j, a in enumerate(program.get("audio") or []):
        f_ok(f"audio[{j}].src", a.get("src"))
        errs += validate_audio_fx(a.get("fx"), f"audio[{j}].fx")
    errs += validate_audio_fx((program.get("music") or {}).get("fx"), "music.fx")
    for j, s in enumerate(program.get("subtitles") or []):
        f_ok(f"subtitles[{j}].png", s.get("png"))
        if float(s.get("t1", 0)) <= float(s.get("t0", 0)):
            errs.append(f"subtitles[{j}]: t1 must be after t0")
    if (program.get("music") or {}).get("src"):
        f_ok("music.src", program["music"]["src"])
    return errs


# ── expression helpers ─────────────────────────────────────────────────────

def _ease(p: str, kind: str) -> str:
    if kind == "linear":
        return p
    if kind == "in":
        return f"({p})*({p})"
    if kind == "out":
        return f"(1-(1-({p}))*(1-({p})))"
    return f"if(lt({p},0.5),2*({p})*({p}),1-pow(-2*({p})+2,2)/2)"


def overlay_box(ov):
    """Frame fractions, top-left origin. Text layers have a different anchor."""
    return tuple(float(ov.get(k, default)) for k, default in (("x", 0), ("y", 0), ("w", 1), ("h", 1)))


def attachment_keys(program, shots, i, overlay, record):
    """Resolve tracked coordinates after trim, retime, center crop and camera zoom."""
    import math

    link, shot, item = overlay["attach"], shots[i], program["items"][i]
    if record.get("track_space") != "viewport" or not record.get("size"):
        raise ProgramError("attachment needs a viewport track: film the target again")
    if set(item.get("effects") or []) & {"punch", "drift", "shake"}:
        raise ProgramError("attachment cannot follow procedural camera effects. Use explicit motion")
    start = float(overlay.get("at", 0))
    end = start + float(overlay["out"]) - float(overlay.get("in", 0))
    lo = max(shot["start"], shots[i-1]["end"] if i else 0)
    hi = min(shot["end"], shots[i+1]["start"] if i+1 < len(shots) else shot["end"])
    if start < lo - .001 or end > hi + .001:
        raise ProgramError(f"attachment must stay in the unblended interval {lo}..{hi}")
    def pair(name, default):
        v = link.get(name, default)
        if not isinstance(v, list) or len(v) != 2 or not all(
                isinstance(x, (int, float)) and math.isfinite(x) and
                (-1 if name == "offset" else 0) <= x <= 1 for x in v):
            raise ProgramError(f"attach.{name} needs two normalized coordinates")
        return v

    anchor = pair("anchor", [.5, .5])
    pivot = pair("pivot", [.5, .5])
    offset = pair("offset", [0, 0])
    sw, sh = record["size"]
    w, h = program["size"]
    ratio = (sw / sh) / (w / h)
    crop = (max(1, ratio), max(1, 1 / ratio))
    speed = float(item.get("speed", 1))
    motion = item.get("motion") or {}
    left, right = motion.get("from") or {}, motion.get("to") or {}
    rows = []
    tracks = record.get("tracks") or []
    for sample in tracks:
        t = sample["t"]
        local = (float(item["out"]) - t if item.get("reverse") else t - float(item.get("in", 0))) / speed
        clock = shot["start"] + local
        box = next((r["box"] for r in sample["targets"] if r["id"] == link.get("target")), None)
        rows.append((clock - start, box, local))
    rows.sort(key=lambda r: r[0])
    # Include one sample bracketing each boundary. Never bridge a lost observation.
    duration = end - start
    rows = [r for j, r in enumerate(rows) if (j == 0 or rows[j-1][0] < duration)
            and (j+1 == len(rows) or rows[j+1][0] > 0)]
    if (not rows or rows[0][0] > .55/speed or rows[-1][0] < duration - .55/speed or
            any(b[0]-a[0] > .75/speed for a,b in zip(rows, rows[1:]))):
        raise ProgramError("missing track samples during attachment")
    keys = {"x": [], "y": []}
    for when, box, local in rows:
        if not box:
            raise ProgramError(f"attachment target lost at {when+start:.3f}s")
        p = max(0., min(1., local / shot["length"]))
        ease = motion.get("ease", "inout")
        if ease == "in":
            p *= p
        elif ease == "out":
            p = 1 - (1-p)**2
        elif ease != "linear":
            p = 2*p*p if p < .5 else 1-2*(1-p)**2
        def value(k, default):
            return float(left.get(k, default))*(1-p) + float(right.get(k, default))*p
        zoom = max(1., min(10., value("zoom", 1)))
        for axis, key in enumerate(("x", "y")):
            point = box[axis] + anchor[axis]*(box[axis+2]-box[axis])
            origin = max(0., min(1-1/zoom, value(key,.5)-.5/zoom))
            screen = ((point-.5)*crop[axis]+.5-origin)*zoom
            if 0 <= when <= duration and not 0 <= screen <= 1:
                raise ProgramError(f"attachment anchor cropped at {when+start:.3f}s")
            coord = screen + offset[axis] - pivot[axis]*float(overlay.get(("w","h")[axis],1))
            line = keys[key]
            if len(line) >= 2 and line[-1][1] == line[-2][1] == coord:
                line.pop()
            line.append([when, coord])
    return keys


def _keys_expr(keys: List[List[float]], var: str, scale: float = 1.0) -> str:
    """Piecewise-linear value over `var` from [[t, v], ...] (held before the first and after the last)."""
    ks = sorted(([float(k[0]), float(k[1]) * scale] for k in keys), key=lambda k: k[0])
    if len(ks) == 1:
        return f"{ks[0][1]:.4f}"
    expr = f"{ks[-1][1]:.4f}"
    for (t0, v0), (t1, v1) in reversed(list(zip(ks, ks[1:]))):
        seg = f"({v0:.4f}+({v1 - v0:.4f})*({var}-{t0:.4f})/{max(1e-3, t1 - t0):.4f})"
        expr = f"if(lt({var},{t1:.4f}),{seg},{expr})"
    return f"if(lt({var},{ks[0][0]:.4f}),{ks[0][1]:.4f},{expr})"


def _color_chain(c: Dict[str, Any]) -> List[str]:
    out = []
    eq = {k: float(c[k]) for k in ("brightness", "contrast", "saturation", "gamma") if c.get(k) is not None}
    if eq and tone(**eq):
        out.append(tone(**eq))
    if c.get("temperature"):
        out.append(f"colortemperature=temperature={int(c['temperature'])}")
    if c.get("grade") and GRADES.get(c["grade"]):
        out.append(GRADES[c["grade"]])
    if c.get("blur"):
        out.append(f"gblur=sigma={float(c['blur']):.2f}")
    if c.get("sharpen"):
        out.append(f"unsharp=5:5:{float(c['sharpen']):.2f}")
    if c.get("vignette"):
        out.append(f"vignette=angle={0.2 + 0.6 * min(1.0, float(c['vignette'])):.3f}")
    if c.get("grain"):
        out.append(f"noise=alls={int(c['grain'])}:allf=t")
    return out


# ── the compiler ───────────────────────────────────────────────────────────

def compile_program(program: Dict[str, Any], out_path: str, preset: str = "final", *,
                    preview_frames=()) -> List[str]:
    """The FFmpeg arguments that render `program` to `out_path` (pure: no I/O)."""
    W, H = (int(v) for v in (program.get("size") or [1920, 1080]))
    fps = int(program.get("fps") or 30)
    if preset == "draft":
        k = 960 / max(W, H)
        W, H = int(W * k) // 2 * 2, int(H * k) // 2 * 2
    items = program["items"]
    starts = timeline(program)
    total = total_length(program)
    args: List[str] = []
    fl: List[str] = []
    n_in = 0

    def add_input(*a: str) -> int:
        nonlocal n_in
        args.extend(a)
        n_in += 1
        return n_in - 1

    def clip_input(ref: str, still: bool, length: float) -> int:
        if still:
            return add_input("-loop", "1", "-framerate", str(fps), "-t", f"{length + 0.1:.3f}", "-i", str(ref))
        return add_input("-i", str(ref))

    # main track
    vl = []
    for i, it in enumerate(items):
        L = _len(it)
        still = bool(it.get("still"))
        ci = clip_input(it["clip"], still, L)
        a, b = float(it.get("in", 0.0)), float(it["out"])
        ch = [] if still else [f"trim=start={a:.3f}:end={b:.3f}", "setpts=PTS-STARTPTS"]
        if it.get("freeze") and not still:
            ch = [f"trim=start={a:.6f}", "trim=end_frame=1", "setpts=PTS-STARTPTS",
                  f"tpad=stop_mode=clone:stop_duration={L + 1:.6f}", f"trim=duration={L:.6f}"]
        if it.get("reverse") and not still:
            ch.append("reverse")
        sp = float(it.get("speed", 1.0) or 1.0)
        if sp != 1.0 and not still:
            ch.append(f"setpts=PTS/{sp:.4f}")
        ch.append(f"fps={fps}")
        fx = set(shot_effects(program, it))
        m = it.get("motion") or ({"from": {"zoom": 1.0}, "to": {"zoom": 1.0}} if "punch" in fx else None)
        if "drift" in fx and not it.get("motion"):
            m = {"from": {"zoom": 1.06, "x": 0.47, "y": 0.5}, "to": {"zoom": 1.12, "x": 0.53, "y": 0.5}, "ease": "linear"}
        if m:
            # upscale first so the moving crop stays smooth, then zoompan one frame per frame
            up = 1.5
            ch.append(f"scale={int(W * up) // 2 * 2}:{int(H * up) // 2 * 2}:force_original_aspect_ratio=increase,"
                      f"crop={int(W * up) // 2 * 2}:{int(H * up) // 2 * 2}")
            f0, f1 = m.get("from") or {}, m.get("to") or {}
            n = max(1, int(round(L * fps)) - 1)
            e = _ease(f"min(1,on/{n})", m.get("ease", "inout"))
            z0, z1 = float(f0.get("zoom", 1)), float(f1.get("zoom", 1))
            x0, x1 = float(f0.get("x", .5)), float(f1.get("x", .5))
            y0, y1 = float(f0.get("y", .5)), float(f1.get("y", .5))
            z = f"({z0}+({z1 - z0})*{e})"
            if "punch" in fx:
                # a quick zoom hit on each beat that decays over ~0.2 s (on = output frame)
                hits = _local_beats(program, starts[i], L)
                if hits:
                    z = f"{z}*(1+0.045*(" + "+".join(
                        f"gte(on,{round(h * fps)})*max(0,1-(on-{round(h * fps)})/{max(2, round(0.2 * fps))})"
                        for h in hits) + "))"
            x = f"max(0,min(iw-iw/zoom,({x0}+({x1 - x0})*{e})*iw-iw/zoom/2))"
            y = f"max(0,min(ih-ih/zoom,({y0}+({y1 - y0})*{e})*ih-ih/zoom/2))"
            ch.append(f"zoompan=z='{z}':x='{x}':y='{y}':d=1:s={W}x{H}:fps={fps}")
        else:
            ch.append(f"scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H}")
        ch += _color_chain(it.get("color") or {})
        if "shake" in fx:            # a hand-held feel: a small, smooth wander of the frame
            ch.append(f"crop=w=iw-28:h=ih-28:x='14+11*sin(t*23)+4*sin(t*61)':y='14+9*cos(t*19)+3*cos(t*53)',"
                      f"scale={W}:{H}")
        if "chroma" in fx:
            ch.append("rgbashift=rh=3:bh=-3")
        if "glitch" in fx:           # an RGB split for 2-3 frames on each beat
            ch.append(f"rgbashift=rh=14:gv=4:bh=-14:enable='{_windows(_local_beats(program, starts[i], L), 3 / fps)}'")
        if "flash" in fx:            # a white hit on every bar (4 beats)
            ch.append(tone(brightness=0.38) + f":enable='{_windows(_local_beats(program, starts[i], L, 4), 2 / fps)}'")
        # one time base for every item: xfade refuses inputs whose time bases differ
        if it.get("alpha"):
            # a see-through clip (a graphic, animated text, a PNG) sits on the program's background
            ch += [f"trim=duration={L:.3f}", "setpts=PTS-STARTPTS", "setsar=1", "format=rgba"]
            fl.append(f"[{ci}:v]" + ",".join(ch) + f"[va{i}]")
            bg = str(program.get("background") or "#000000").replace("#", "0x")
            fl.append(f"color=c={bg}:s={W}x{H}:r={fps}:d={L:.3f},format=yuv420p[bg{i}]")
            fl.append(f"[bg{i}][va{i}]overlay=0:0:eof_action=repeat,trim=duration={L:.3f},format=yuv420p,"
                      f"setsar=1,settb=1/{fps}[v{i}]")
        else:
            ch += [f"trim=duration={L:.3f}", "setpts=PTS-STARTPTS", "setsar=1", "format=yuv420p", f"settb=1/{fps}"]
            fl.append(f"[{ci}:v]" + ",".join(ch) + f"[v{i}]")
        lab = f"v{i}"
        if it.get("caption") and str(it["caption"]).lower().endswith((".mov", ".webm")):
            # an animated caption clip (it moves in and out by itself), timed to the shot
            oi = add_input("-i", str(it["caption"]))
            fl.append(f"[{oi}:v]format=rgba,scale={W}:{H},fps={fps},trim=duration={L:.3f},setpts=PTS-STARTPTS[c{i}]")
            fl.append(f"[v{i}][c{i}]overlay=0:0:eof_action=pass,format=yuv420p,settb=1/{fps}[vc{i}]")
            lab = f"vc{i}"
        elif it.get("caption"):
            oi = add_input("-loop", "1", "-framerate", str(fps), "-t", f"{L:.3f}", "-i", str(it["caption"]))
            c_in = float(it.get("caption_in", 0.5))
            c_out = float(it.get("caption_out", max(c_in + 1.0, L - 0.6)))
            fl.append(f"[{oi}:v]format=rgba,scale={W}:{H},fade=in:st={c_in:.2f}:d=0.45:alpha=1,"
                      f"fade=out:st={c_out:.2f}:d=0.45:alpha=1[c{i}]")
            fl.append(f"[v{i}][c{i}]overlay=0:0:shortest=1,format=yuv420p,settb=1/{fps}[vc{i}]")
            lab = f"vc{i}"
        vl.append(lab)
    cur, acc = vl[0], _len(items[0])
    for i in range(1, len(items)):
        kind, T = _tr(program, i)
        if kind == "cut":
            fl.append(f"[{cur}][{vl[i]}]concat=n=2:v=1:a=0,settb=1/{fps}[x{i}]")
        else:
            fl.append(f"[{cur}][{vl[i]}]xfade=transition={kind}:duration={T:.3f}:offset={acc - T:.3f},settb=1/{fps}[x{i}]")
        acc += _len(items[i]) - T
        cur = f"x{i}"
    # overlay track(s): picture in picture, logos, motion graphics, keyframed
    for j, ov in enumerate(program.get("overlays") or []):
        at = float(ov.get("at", 0))
        a, b = float(ov.get("in", 0)), float(ov.get("out", 4))
        L = b - a
        oi = clip_input(ov["clip"], bool(ov.get("still")), L)
        ox, oy, ow, oh = overlay_box(ov)
        ch = [] if ov.get("still") else [f"trim=start={a:.3f}:end={b:.3f}", "setpts=PTS-STARTPTS"]
        ch += [f"fps={fps}", f"scale={max(2, int(W * ow)) // 2 * 2}:{max(2, int(H * oh)) // 2 * 2}", "format=rgba"]
        op = float(ov.get("opacity", 1))
        if op < 1:
            ch.append(f"colorchannelmixer=aa={op:.3f}")
        if ov.get("fade_in"):
            ch.append(f"fade=in:st=0:d={float(ov['fade_in']):.2f}:alpha=1")
        if ov.get("fade_out"):
            ch.append(f"fade=out:st={max(0.0, L - float(ov['fade_out'])):.2f}:d={float(ov['fade_out']):.2f}:alpha=1")
        ch.append(f"setpts=PTS+{at:.3f}/TB")
        fl.append(f"[{oi}:v]" + ",".join(ch) + f"[ov{j}]")
        keys = ov.get("keys") or {}
        tv = f"(t-{at:.3f})"
        x = _keys_expr(keys["x"], tv, W) if keys.get("x") else f"{ox * W:.1f}"
        y = _keys_expr(keys["y"], tv, H) if keys.get("y") else f"{oy * H:.1f}"
        fl.append(f"[{cur}][ov{j}]overlay=x='{x}':y='{y}':eval=frame:eof_action=pass:"
                  f"enable='between(t,{at:.3f},{at + L:.3f})',format=yuv420p[o{j}]")
        cur = f"o{j}"
    # picture layers (REQ-24): each a full-frame transparent clip rendered on its own (layers.py),
    # laid over the footage at its time - normal, or a real blend mode against a neutral canvas
    for k, ly in enumerate(program.get("layers_rendered") or []):
        at, L = float(ly["at"]), float(ly["length"])
        li = add_input("-i", str(ly["clip"]))
        ch = ["format=rgba", f"fps={fps}", f"scale={W}:{H}", f"trim=duration={L:.3f}", "setpts=PTS-STARTPTS"]
        if ly.get("glitch"):
            ch.append("rgbashift=rh=12:gv=3:bh=-12:enable='lt(mod(t,0.9),0.07)'")
        if ly.get("chroma"):
            ch.append("rgbashift=rh=3:bh=-3")
        mode = ly.get("blend") or "normal"
        if mode == "normal":
            ch.append(f"setpts=PTS+{at:.3f}/TB")
            fl.append(f"[{li}:v]" + ",".join(ch) + f"[ly{k}]")
            fl.append(f"[{cur}][ly{k}]overlay=0:0:eof_action=pass:enable='between(t,{at:.3f},{at + L:.3f})',"
                      f"format=yuv420p[lo{k}]")
        else:
            neutral = {"add": "black", "screen": "black", "lighten": "black", "multiply": "white",
                       "darken": "white", "overlay": "0x808080"}[mode]
            fmode = {"add": "addition"}.get(mode, mode)
            ch.append(f"setpts=PTS+{at:.3f}/TB")
            fl.append(f"[{li}:v]" + ",".join(ch) + f"[ly{k}]")
            fl.append(f"color=c={neutral}:s={W}x{H}:r={fps}:d={total:.3f},format=rgba[cv{k}]")
            fl.append(f"[cv{k}][ly{k}]overlay=0:0:eof_action=pass,format=gbrp[lc{k}]")
            fl.append(f"[{cur}]format=gbrp[lb{k}]")
            fl.append(f"[lb{k}][lc{k}]blend=all_mode={fmode}:shortest=0,format=yuv420p,settb=1/{fps}[lo{k}]")
        cur = f"lo{k}"
    for j, s in enumerate(program.get("subtitles") or []):
        t0, t1 = float(s["t0"]), float(s["t1"])
        si = add_input("-loop", "1", "-framerate", str(fps), "-t", f"{t1:.3f}", "-i", str(s["png"]))
        fl.append(f"[{si}:v]format=rgba,scale={W}:{H}[sb{j}]")
        fl.append(f"[{cur}][sb{j}]overlay=0:0:eof_action=pass:enable='between(t,{t0:.3f},{t1:.3f})',format=yuv420p[s{j}]")
        cur = f"s{j}"
    fade = program.get("fade", {"in": 0.5, "out": 0.7}) or {}
    vf = []
    if fade.get("in"):
        vf.append(f"fade=t=in:d={float(fade['in']):.2f}")
    if fade.get("out"):
        vf.append(f"fade=t=out:st={max(0.0, total - float(fade['out'])):.3f}:d={float(fade['out']):.2f}")
    vf.append(f"trim=duration={total:.3f}")
    fl.append(f"[{cur}]" + ",".join([*vf, ff.VIDEO_PIX]) + "[vout]")
    if preview_frames:
        # Decode and composite once, in chronological order, without mixing or encoding audio.
        select = "+".join(f"eq(n,{frame})" for frame in preview_frames)
        fl.append(f"[vout]fps={fps},select='{select}'[samples]")
        return [*args, "-filter_complex", ";".join(fl), "-map", "[samples]",
                "-fps_mode", "passthrough", "-frames:v", str(len(preview_frames)), out_path]
    # audio: voice per item, free audio clips (sound effects, other music), music bed
    al = []
    for i, it in enumerate(items):
        if not it.get("vo"):
            continue
        vi = add_input("-i", str(it["vo"]))
        ms = int(round((starts[i] + float(it.get("vo_at", 0.35))) * 1000))
        fl.append(f"[{vi}:a]aresample={VO_RATE},aformat=channel_layouts=stereo,adelay={ms}|{ms}[vo{i}]")
        al.append(f"[vo{i}]")
    fx = []
    for j, a in enumerate(program.get("audio") or []):
        ai = add_input("-i", str(a["src"]))
        ms = int(round(float(a.get("at", 0)) * 1000))
        ch = [f"aresample={VO_RATE}", "aformat=channel_layouts=stereo"]
        if a.get("in") is not None or a.get("out") is not None:
            ch += [f"atrim=start={float(a.get('in', 0)):.3f}" + (f":end={float(a['out']):.3f}" if a.get("out") is not None else ""),
                   "asetpts=PTS-STARTPTS"]
        ch += audio_fx_chain(a.get("fx"))
        if a.get("gain_db"):
            ch.append(f"volume={float(a['gain_db']):.1f}dB")
        if a.get("fade_in"):
            ch.append(f"afade=t=in:d={float(a['fade_in']):.2f}")
        if a.get("fade_out") and a.get("out") is not None:
            ln = float(a["out"]) - float(a.get("in", 0))
            ch.append(f"afade=t=out:st={max(0.0, ln - float(a['fade_out'])):.2f}:d={float(a['fade_out']):.2f}")
        ch.append(f"adelay={ms}|{ms}")
        if a.get("kind") == "voice" or a.get("voice") is True:
            # Free narration belongs to the same sidechain key as per-shot `vo` (B25).
            fl.append(f"[{ai}:a]" + ",".join(ch) + f"[vo_free{j}]")
            al.append(f"[vo_free{j}]")
        else:
            fl.append(f"[{ai}:a]" + ",".join(ch) + f"[fx{j}]")
            fx.append(f"[fx{j}]")
    music = program.get("music") or {}
    if al:
        fl.append(f"{''.join(al)}amix=inputs={len(al)}:normalize=0:dropout_transition=0,apad=whole_dur={total:.3f}[voice]")
    if music.get("src"):
        mi = add_input("-i", str(music["src"]))
        m_in = float(music.get("in", 0) or 0)            # start the bed inside the track (a promo window)
        fl.append(f"[{mi}:a]aresample={VO_RATE},aformat=channel_layouts=stereo,"
                  f"atrim=start={m_in:.3f}:end={m_in + total:.3f},asetpts=PTS-STARTPTS,"
                  + "".join(f"{f}," for f in audio_fx_chain(music.get("fx")))
                  + f"volume={float(music.get('gain_db', -20)):.1f}dB,afade=t=in:d=0.3[bed]")
        if al and music.get("duck", True):
            fl.append("[voice]asplit=2[voice1][key]")
            fl.append("[bed][key]sidechaincompress=threshold=0.03:ratio=6:attack=40:release=600[ducked]")
            mixin = ["[voice1]", "[ducked]"]
        else:
            mixin = (["[voice]"] if al else []) + ["[bed]"]
    else:
        mixin = ["[voice]"] if al else []
    mixin += fx
    has_audio = bool(mixin)
    if has_audio:
        lufs = float((program.get("mix") or {}).get("loudness", -14))
        fl.append(f"{''.join(mixin)}amix=inputs={len(mixin)}:normalize=0:duration=longest,"
                  f"apad=whole_dur={total:.3f},loudnorm=I={lufs}:TP=-1.5:LRA=11,"
                  f"afade=t=in:d=0.3,afade=t=out:st={max(0.0, total - 1.0):.3f}:d=1.0,atrim=0:{total:.3f}[aout]")
    args += ["-filter_complex", ";".join(fl), "-map", "[vout]"]
    if has_audio:
        args += ["-map", "[aout]", "-c:a", "aac", "-b:a", "192k", "-ar", str(VO_RATE)]
    if preset == "draft":
        args += ["-c:v", "libx264", "-preset", "ultrafast", "-crf", "28", "-pix_fmt", "yuv420p", "-color_range", "tv"] \
            if "libx264" in " ".join(ff.video_encoder()) else ff.video_encoder()
    else:
        args += ff.video_encoder()
    args += ["-r", str(fps), "-t", f"{total:.3f}", "-movflags", "+faststart", out_path]
    return args


def render(program: Dict[str, Any], out_path: str, preset: str = "final") -> Dict[str, Any]:
    errs = validate(program)
    if errs:
        raise ProgramError("the edit program has problems: " + "; ".join(errs))
    ff.run(compile_program(program, out_path, preset), timeout=1800, label="reel export")
    out = {"path": out_path, "expected_s": round(total_length(program), 3)}
    # loudnorm in one pass lands short of the target on sparse speech (measured: -17.1
    # for a -14 target); measure the export and correct it exactly (audio only, video copied).
    target = float((program.get("mix") or {}).get("loudness", -14))
    got = ff.loudness(out_path)
    if got is not None and abs(got - target) > 0.7:
        tmp = str(Path(out_path).with_suffix(".level.mp4"))
        ff.run(["-i", out_path, "-map", "0", "-c:v", "copy", "-af",
                f"volume={target - got:.2f}dB,alimiter=limit=0.89:level=false", "-c:a", "aac", "-b:a", "192k",
                "-movflags", "+faststart", tmp], timeout=600, label="loudness")
        Path(tmp).replace(out_path)
        out["loudness_corrected_from"] = got
    return out
