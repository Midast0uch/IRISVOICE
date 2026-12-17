"""FFmpeg for the board's media (workspace hub D14/D26): find it, pick an encoder,
run it with a time cap, probe the result.

FFmpeg does every pixel and sample in native code; this module only builds the
command and checks the outcome. The binary is: $IRIS_FFMPEG, then the bundled
copy (Wave 7, LGPL build), then PATH. The encoder is the best one the build has:
libx264 on a developer build, then the LGPL-safe hardware/OS encoders
(NVENC, AMF, QSV, Media Foundation), then OpenH264 and mpeg4 - so the shipped
LGPL build (CT-13) still exports without a code change.

Measured 2026-12-16 on a dark 1080p IRIS promo (SSIM against the source): libx264
0.984, NVENC 0.975, Media Foundation 0.970 at 20M, OpenH264 0.958. Media Foundation
ignores the full-range label of our frames and crushed the shadows (0.684) until
VIDEO_PIX converted the range, so every export goes through VIDEO_PIX.
"""
from __future__ import annotations

import time
import threading
import uuid
import functools
import json
import logging
import os
import shutil
import subprocess
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

logger = logging.getLogger(__name__)

# The last filter before an encoder: standard video range, 4:2:0.
VIDEO_PIX = "scale=out_range=tv,format=yuv420p"
_PIX_ARGS = ["-pix_fmt", "yuv420p", "-color_range", "tv"]
_ENCODERS = {
    "libx264": ["-preset", "medium", "-crf", "18"],
    "h264_nvenc": ["-preset", "p6", "-rc", "vbr", "-cq", "19", "-b:v", "0"],
    "h264_amf": ["-b:v", "20M"],
    "h264_qsv": ["-b:v", "20M"],
    "h264_mf": ["-rate_control", "u_vbr", "-b:v", "20M"],
    "libopenh264": ["-b:v", "20M"],
    "mpeg4": ["-q:v", "2"],
}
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


def _encodes(args: List[str]) -> bool:
    """Five small frames through this encoder: does it run on this PC?"""
    try:
        return subprocess.run([ffmpeg_bin(), "-v", "error", "-f", "lavfi", "-i", "testsrc=s=320x240:r=30:d=0.2",
                               *args, "-f", "null", "-"], capture_output=True, timeout=30).returncode == 0
    except (OSError, subprocess.SubprocessError) as exc:
        logger.info("[media] encoder trial failed: %r", exc)
        return False


@functools.lru_cache(maxsize=1)
def video_encoder() -> List[str]:
    """The encoder arguments for an H.264 export (quality first, then license-safe)."""
    out = subprocess.run([ffmpeg_bin(), "-hide_banner", "-encoders"], capture_output=True,
                         text=True, timeout=20).stdout
    have = {ln.split()[1] for ln in out.splitlines() if len(ln.split()) > 1 and ln.startswith(" V")}
    for enc, opts in _ENCODERS.items():
        if enc not in have:
            continue
        args = ["-c:v", enc, *opts, *_PIX_ARGS]
        # A build lists NVENC, AMF and QSV on every PC; only a trial shows the card is there.
        if enc in ("libx264", "mpeg4") or _encodes(args):
            return args
        logger.info("[media] encoder %s is listed but does not run here", enc)
    raise MediaError("this FFmpeg build has no H.264 or MPEG-4 encoder")


# Keep at most two encoders running and two queued. Each exits with its job.
_jobs = {}
_ready = threading.Condition()


def cancel(project: str, job_id: str) -> bool:
    """Only stop a live invocation owned by this project."""
    with _ready:
        job = _jobs.get(job_id)
        if not job or job["project"] != project:
            return False
        proc = job["proc"]
        if proc is not None:
            if proc.poll() is not None:
                return False
            proc.kill()
        job["cancelled"] = True
        _ready.notify_all()
        return True


def run(args: Sequence[str], *, timeout: float = 600, label: str = "ffmpeg",
        stdin: Optional[bytes] = None) -> subprocess.CompletedProcess:
    """Run a declared FFmpeg job on its caller's worker. No idle process."""
    from backend.workspace.board_service import board_scope, get_board_service

    cmd = [ffmpeg_bin(), "-hide_banner", "-loglevel", "error", "-y", *args]
    project, strand = board_scope.get()
    svc = get_board_service()
    started = time.perf_counter()
    job_id = uuid.uuid4().hex
    job = {"project": project, "proc": None, "cancelled": False}
    event = dict(project_id=project, job_id=job_id, module="iris.video", label=label)
    with _ready:
        if len(_jobs) >= 4:
            raise MediaError(f"{label}: media queue full. Retry after an export finishes.")
        _jobs[job_id] = job
    code = "spawn_error"
    try:
        svc._emit("module:job_progress", dict(event, state="queued"))
        with _ready:
            if not _ready.wait_for(lambda: job["cancelled"] or job_id in list(_jobs)[:2], timeout):
                raise subprocess.TimeoutExpired(cmd, timeout)
            if job["cancelled"]:
                raise MediaError(f"{label}: cancelled")
        with subprocess.Popen(cmd, stdin=subprocess.PIPE if stdin is not None else subprocess.DEVNULL,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE) as proc:
            with _ready:
                job["proc"] = proc
                if job["cancelled"]:
                    proc.kill()
            svc._emit("module:job_progress", dict(event, state="running"))
            try:
                stdout, stderr = proc.communicate(stdin, timeout=max(0, timeout - (time.perf_counter() - started)))
            except BaseException:
                proc.kill()
                proc.communicate()
                raise
            code = proc.returncode
        if job["cancelled"]:
            raise MediaError(f"{label}: cancelled")
        if code != 0:
            tail = stderr[-4096:].decode("utf-8", "replace").strip().splitlines()[-6:]
            raise MediaError(f"{label}: FFmpeg failed: {' | '.join(tail)[-600:]}")
        svc._emit("module:job_done", dict(event, exit_code=code))
        return subprocess.CompletedProcess(cmd, code, stdout, stderr)
    except (subprocess.TimeoutExpired, MediaError, OSError) as exc:
        if isinstance(exc, subprocess.TimeoutExpired):
            code = "timeout"
            reason = f"{label}: FFmpeg ran over {timeout:.0f} s"
        else:
            reason = str(exc)
        if job["cancelled"]:
            code = "cancelled"
        svc._emit("module:job_failed", dict(event, exit_code=code, reason=reason[-600:]))
        raise MediaError(reason) from exc
    finally:
        with _ready:
            del _jobs[job_id]
            _ready.notify_all()
        elapsed = (time.perf_counter() - started) * 1000
        logger.info("[media] project=%s strand=%s ffmpeg_exit=%s ms=%.1f",
                    project, strand or "board", code, elapsed)
        svc.measure(project, strand, ffmpeg_runs=1, ffmpeg_errors=int(code != 0), ffmpeg_ms=elapsed)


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


def black_spans(path: str, min_s: float = 0.6, *, sheet: Optional[Sequence[str]] = None) -> List[List[float]]:
    """Spans of an (almost) empty black picture - a recording that never painted shows
    here. pic_th 0.997: a dark design with a line of text (2-5 % lit pixels) is not black."""
    args = ["-nostats", "-i", path, "-vf", f"blackdetect=d={min_s}:pix_th=0.06:pic_th=0.997",
            "-an", "-f", "null", "-"]
    if sheet:
        # Both outputs use the same decoder. The null output runs to EOF
        # even when the sheet's separate filter chain has its one frame.
        cp = run(["-loglevel", "info", *args, *sheet], timeout=300, label="contact sheet")
        log = cp.stderr.decode("utf-8", "replace")
    else:
        log = subprocess.run([ffmpeg_bin(), "-hide_banner", *args], capture_output=True,
                             text=True, timeout=300).stderr
    spans = []
    for ln in log.splitlines():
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
