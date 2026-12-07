"""Where the music hits (workspace hub D26): tempo, beats, bars and loud sections.

Plain picture: a drummer tapping along and writing down where each bar starts and
where the song gets big. The agent uses it to cut on the beat and to put the big
reveal on the drop - storyboarding against real music, not guessed times.

FFmpeg decodes to 11.025 kHz mono float; numpy does the rest in vectorised native
code (an onset envelope from spectral flux, tempo from its autocorrelation, beat
phase by the strongest comb, sections from smoothed loudness). A 3-minute track
takes well under a second. No new dependency.
"""
from __future__ import annotations

import subprocess
from typing import Any, Dict, List

from backend.workspace.media import ffmpeg as ff

SR = 11025
HOP = 256
WIN = 1024


def analyze(path: str, max_s: float = 900.0) -> Dict[str, Any]:
    import numpy as np

    cp = subprocess.run([ff.ffmpeg_bin(), "-hide_banner", "-loglevel", "error", "-t", f"{max_s:.0f}", "-i", path,
                         "-ac", "1", "-ar", str(SR), "-f", "f32le", "-"], capture_output=True, timeout=120)
    if cp.returncode != 0:
        raise ff.MediaError(f"could not decode {path}: {cp.stderr.decode('utf-8', 'replace')[-200:]}")
    x = np.frombuffer(cp.stdout, dtype=np.float32)
    dur = len(x) / SR
    if dur < 2:
        return {"duration": round(dur, 2), "bpm": None, "beats": [], "bars": [], "sections": []}
    n = 1 + (len(x) - WIN) // HOP
    idx = np.arange(WIN)[None, :] + HOP * np.arange(n)[:, None]
    frames = x[idx] * np.hanning(WIN)[None, :].astype(np.float32)
    mag = np.log1p(np.abs(np.fft.rfft(frames, axis=1)) * 10)
    flux = np.maximum(0, np.diff(mag, axis=0)).sum(axis=1)
    flux = np.concatenate([[0.0], flux])
    flux = flux - np.convolve(flux, np.ones(16) / 16, mode="same")
    flux = np.maximum(flux, 0)
    fps = SR / HOP
    # tempo: autocorrelation peak between 70 and 180 BPM (prefer the 90-140 band)
    nfft = 1 << int(np.ceil(np.log2(2 * len(flux))))
    spec = np.fft.rfft(flux, nfft)
    ac = np.fft.irfft(spec * np.conj(spec), nfft)[:len(flux)]          # O(n log n), not O(n^2)
    lags = np.arange(len(ac))
    bpm_of = 60 * fps / np.maximum(lags, 1)
    band = (bpm_of >= 70) & (bpm_of <= 180)
    weight = np.exp(-0.5 * ((bpm_of - 118) / 40) ** 2)
    score = np.where(band, ac * weight, 0)
    lag = int(np.argmax(score))
    # sub-frame tempo: a parabola through the peak (a whole-frame lag is +-1 BPM at 128)
    if 1 <= lag < len(score) - 1 and score[lag - 1] > 0 and score[lag + 1] > 0:
        a, b, c = score[lag - 1], score[lag], score[lag + 1]
        den = a - 2 * b + c
        period = float(lag + (0.5 * (a - c) / den if den else 0.0))
    else:
        period = float(lag)
    # refine against the whole track: the period whose beat grid collects the most onset energy
    cands = period * np.linspace(0.985, 1.015, 61)

    def grid_energy(pp: float) -> float:
        best = 0.0
        for o in np.linspace(0, pp, 24, endpoint=False):
            idx = np.round(np.arange(o, len(flux) - 1, pp)).astype(int)
            best = max(best, float(flux[idx].sum()))
        return best

    period = float(cands[int(np.argmax([grid_energy(pp) for pp in cands]))])
    # beat phase: the offset whose comb of beats collects the most onset energy
    offsets = np.linspace(0, period, max(8, int(period * 4)), endpoint=False)
    comb = [flux[np.round(np.arange(o, len(flux) - 1, period)).astype(int)].sum() for o in offsets]
    phase = float(offsets[int(np.argmax(comb))])
    grid = np.arange(phase, len(flux) - 1, period)
    beats = grid / fps
    # bars: the beat of every 4 whose comb is strongest is the downbeat
    bar_phase = int(np.argmax([flux[np.round(grid[k::4]).astype(int)].sum() for k in range(4)]))
    bars = beats[bar_phase::4]
    # sections: smoothed loudness, labelled quiet / build / full by its level
    rms = np.sqrt((frames ** 2).mean(axis=1) + 1e-12)
    win = int(fps * 2)
    sm = np.convolve(rms, np.ones(win) / win, mode="same")
    lo, hi = np.percentile(sm, 30), np.percentile(sm, 75)
    label = np.where(sm >= hi, "full", np.where(sm <= lo, "quiet", "build"))
    sections: List[Dict[str, Any]] = []
    start = 0
    for i in range(1, len(label) + 1):
        if i == len(label) or label[i] != label[start]:
            t0, t1 = start / fps, i / fps
            if sections and (t1 - t0) < 3.0:          # merge short blips into the previous section
                sections[-1]["end"] = round(t1, 2)
            else:
                sections.append({"start": round(t0, 2), "end": round(t1, 2), "energy": str(label[start])})
            start = i
    merged: List[Dict[str, Any]] = []
    for s in sections:
        if merged and merged[-1]["energy"] == s["energy"]:
            merged[-1]["end"] = s["end"]
        else:
            merged.append(s)
    # snap section starts to the nearest bar: an edit lands on the music
    if len(bars):
        for s in merged:
            s["start_bar"] = round(float(bars[np.argmin(np.abs(bars - s["start"]))]), 3)
    drops = [s["start_bar"] for s in merged if s["energy"] == "full" and "start_bar" in s]
    # Promo windows (owner 2026-12-07: "it's a promo, not a vlog" - never stretch the edit
    # to the whole track): for each common promo length, where to START the music so its
    # first drop lands about a third in and the cut ends on a bar.
    windows = []
    if len(bars) and drops:
        for L in (15, 30, 45, 60):
            if L > dur:
                continue
            want = max(0.0, drops[0] - L / 3.0)
            start = float(bars[np.argmin(np.abs(bars - want))])
            end = float(bars[np.argmin(np.abs(bars - (start + L)))])
            if end - start < L * 0.8 or end > dur:
                end = min(dur, start + L)
            windows.append({"seconds": round(end - start, 2), "music_in": round(start, 3),
                            "music_out": round(end, 3), "drop_at": round(drops[0] - start, 2)})
    return {
        "duration": round(dur, 2),
        "bpm": round(60 * fps / period, 1) if period else None,
        "beat_seconds": round(period / fps, 4) if period else None,
        "beats": [round(float(b), 3) for b in beats[:600]],
        "bars": [round(float(b), 3) for b in bars[:200]],
        "sections": merged,
        "drops": drops,
        "promo_windows": windows,
    }
