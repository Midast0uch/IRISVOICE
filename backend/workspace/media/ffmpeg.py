"""FFmpeg for the board's media (workspace hub D14/D26): find it, pick an encoder,
run it with a time cap, probe the result.

FFmpeg does every pixel and sample in native code; this module only builds the
command and checks the outcome. The binary is: $IRIS_FFMPEG, then the bundled
copy (Wave 7, LGPL build), then PATH. The encoder is the best one the build has:
libx264 on a developer build, then the LGPL-safe hardware/OS encoders
(Media Foundation, NVENC, AMF, QSV), then mpeg4 - so the shipped LGPL build
(CT-13) still exports without a code change.
"""
from __future__ import annotations

import functools
import json
import logging
import os
import shutil
import subprocess
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

logger = logging.getLogger(__name__)

_ENCODER_ORDER = ("libx264", "h264_mf", "h264_nvenc", "h264_amf", "h264_qsv", "libopenh264", "mpeg4")
_REPO = Path(__file__).resolve().parents[3]


class MediaError(RuntimeError):
    pass


@functools.lru_cache(maxsize=1)
def ffmpeg_bin() -> str:
    for cand in (os.environ.get("IRIS_FFMPEG"),
                 str(_REPO / "resources" / "ffmpeg" / ("ffmpeg.exe" if os.name == "nt" else "ffmpeg")),
                 shutil.which("ffmpeg")):
        if cand and Path(cand).is_file():
            return cand
    raise MediaError("FFmpeg is not installed (set IRIS_FFMPEG or put ffmpeg on PATH)")


@functools.lru_cache(maxsize=1)
def ffprobe_bin() -> str:
    ff = Path(ffmpeg_bin())
    probe = ff.with_name("ffprobe" + ff.suffix)
    if probe.is_file():
        return str(probe)
    found = shutil.which("ffprobe")
    if not found:
        raise MediaError("ffprobe is not installed next to ffmpeg")
    return found


@functools.lru_cache(maxsize=1)
def video_encoder() -> List[str]:
    """The encoder arguments for an H.264 export (quality first, then license-safe)."""
    out = subprocess.run([ffmpeg_bin(), "-hide_banner", "-encoders"], capture_output=True,
                         text=True, timeout=20).stdout
    have = {ln.split()[1] for ln in out.splitlines() if len(ln.split()) > 1 and ln.startswith(" V")}
    for enc in _ENCODER_ORDER:
        if enc not in have:
            continue
        if enc == "libx264":
            return ["-c:v", "libx264", "-preset", "medium", "-crf", "18", "-pix_fmt", "yuv420p"]
        if enc == "mpeg4":
            return ["-c:v", "mpeg4", "-q:v", "2", "-pix_fmt", "yuv420p"]
        return ["-c:v", enc, "-b:v", "12M", "-pix_fmt", "yuv420p"]
    raise MediaError("this FFmpeg build has no H.264 or MPEG-4 encoder")


def run(args: Sequence[str], *, timeout: float = 600, label: str = "ffmpeg",
        stdin: Optional[bytes] = None) -> subprocess.CompletedProcess:
    """Run FFmpeg; raise MediaError with the tail of its log on failure or timeout."""
    cmd = [ffmpeg_bin(), "-hide_banner", "-loglevel", "error", "-y", *args]
    try:
        cp = subprocess.run(cmd, capture_output=True, timeout=timeout, input=stdin)
    except subprocess.TimeoutExpired as exc:
        raise MediaError(f"{label}: FFmpeg ran over {timeout:.0f} s") from exc
    if cp.returncode != 0:
        tail = cp.stderr.decode("utf-8", "replace").strip().splitlines()[-6:]
        logger.warning("[media] %s failed rc=%s: %s", label, cp.returncode, " | ".join(tail))
        raise MediaError(f"{label}: FFmpeg failed: {' | '.join(tail)[-600:]}")
    return cp


def probe(path: str) -> Dict[str, Any]:
    """Duration, streams, size and frame rate of a media file."""
    cp = subprocess.run([ffprobe_bin(), "-v", "error", "-show_format", "-show_streams", "-of", "json", path],
                        capture_output=True, text=True, timeout=60)
    if cp.returncode != 0:
        raise MediaError(f"ffprobe failed on {path}: {cp.stderr.strip()[-300:]}")
    data = json.loads(cp.stdout or "{}")
    streams = data.get("streams") or []
    v = next((s for s in streams if s.get("codec_type") == "video"), {})
    a = next((s for s in streams if s.get("codec_type") == "audio"), {})
    fr = v.get("avg_frame_rate") or "0/1"
    num, _, den = fr.partition("/")
    return {
        "duration": float((data.get("format") or {}).get("duration") or 0.0),
        "bytes": int((data.get("format") or {}).get("size") or 0),
        "video": {"codec": v.get("codec_name"), "width": v.get("width"), "height": v.get("height"),
                  "alpha": str(v.get("pix_fmt") or "").startswith(("rgba", "bgra", "argb", "yuva", "pal8", "ya")),
                  "fps": round(float(num) / float(den), 3) if float(den or 0) else 0.0} if v else None,
        "audio": {"codec": a.get("codec_name"), "rate": int(a.get("sample_rate") or 0),
                  "channels": a.get("channels")} if a else None,
    }


def loudness(path: str) -> Optional[float]:
    """Integrated loudness in LUFS (EBU R128), or None without an audio stream."""
    cp = subprocess.run([ffmpeg_bin(), "-hide_banner", "-nostats", "-i", path, "-map", "0:a:0?",
                         "-af", "ebur128", "-f", "null", "-"], capture_output=True, text=True, timeout=300)
    val = None
    for ln in cp.stderr.splitlines():
        s = ln.strip()
        if s.startswith("I:") and "LUFS" in s:
            try:
                val = float(s.split()[1])
            except (IndexError, ValueError):
                pass
    return val


def black_spans(path: str, min_s: float = 0.6) -> List[List[float]]:
    """Spans of an (almost) empty black picture - a recording that never painted shows
    here. pic_th 0.997: a dark design with a line of text (2-5 % lit pixels) is not black."""
    cp = subprocess.run([ffmpeg_bin(), "-hide_banner", "-nostats", "-i", path, "-vf",
                         f"blackdetect=d={min_s}:pix_th=0.06:pic_th=0.997", "-an", "-f", "null", "-"],
                        capture_output=True, text=True, timeout=300)
    spans = []
    for ln in cp.stderr.splitlines():
        if "black_start:" in ln:
            try:
                parts = dict(p.split(":") for p in ln.split("]")[-1].split() if ":" in p)
                spans.append([round(float(parts["black_start"]), 2), round(float(parts["black_end"]), 2)])
            except (KeyError, ValueError):
                continue
    return spans


def frame_png(path: str, t: float, out_png: str, width: int = 960) -> str:
    """One frame as PNG (for the vision check and the plate poster)."""
    run(["-ss", f"{max(0.0, t):.3f}", "-i", path, "-frames:v", "1", "-vf", f"scale={width}:-2", out_png],
        timeout=60, label="frame")
    return out_png
