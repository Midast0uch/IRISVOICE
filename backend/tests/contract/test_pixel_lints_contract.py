"""Pixel lints in video_review (owner 2026-12-08: "video_review scores countable proxies; add
pixel lints any model can act on: hard-cut count, unique looks, percent of frame near-uniform,
minimum text height, caption-versus-UI overlap, duplicate-frame rate").

A synthetic cut with known facts: busy test pattern 2 s | flat blue 2 s (a freeze, flat) | the
pattern again 2 s - two hard cuts, two looks, a 2 s freeze; text layers of known sizes; a caption
over busy picture without a backing plate and one with a plate. Measured on real cuts first:
on the dark board a real cut moved the mean gray by only 0.01-0.04, so cuts are read from
structure (thumbnail correlation), which a mean-difference detector misses (B7: 0 cuts found).
"""
from __future__ import annotations

import subprocess

import numpy as np
import pytest

from backend.workspace.media import ffmpeg as ff
from backend.workspace.media import lints


@pytest.fixture(scope="module")
def cut(tmp_path_factory):
    out = tmp_path_factory.mktemp("lints") / "cut.mp4"
    try:
        exe = ff.ffmpeg_bin()
    except Exception:  # noqa: BLE001
        pytest.skip("no ffmpeg")
    subprocess.run([exe, "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=s=640x360:r=30:d=2",
                    "-f", "lavfi", "-i", "color=c=#1030c0:s=640x360:r=30:d=2",
                    "-f", "lavfi", "-i", "testsrc2=s=640x360:r=30:d=2",
                    "-filter_complex", "[0][1][2]concat=n=3:v=1:a=0,format=yuv420p", str(out)], check=True)
    return str(out)


def test_cuts_looks_flat_area_and_freezes_are_counted(cut):
    m = lints.frame_lints(ff.ffmpeg_bin(), cut, 30)
    assert m["hard_cuts"] == 2 and m["cut_times_s"] == [2.0, 4.0], m
    assert m["unique_looks"] == 2, m
    assert m["longest_freeze_s"] >= 1.5 and 0.2 < m["dup_rate"] < 0.5, m
    assert 25 < m["uniform_pct"] < 75, m


def test_small_text_and_unbacked_text_over_busy_picture_are_found():
    prog = {"size": [1920, 1080], "items": [{"id": "s1", "clip": "media:busy", "in": 0, "out": 3}],
            "layers": [{"id": "l1", "type": "text", "on": "s1", "x": .5, "y": .8, "w": .5, "h": .15,
                        "text": "tiny words", "style": {"size": 18}},
                       {"id": "l2", "type": "text", "on": "s1", "x": .5, "y": .2, "w": .5, "h": .15,
                        "text": "backed", "style": {"size": 64, "bg": "rgba(0,0,0,.8)"}}]}
    rng = np.random.default_rng(1)
    busy = lambda clip, t: rng.random((180, 320)).astype(np.float32)  # noqa: E731 - a UI-like busy frame
    m = lints.text_lints(prog, busy)
    assert m["min_text_px"] == 18 and m["min_text_of"] == "tiny words"
    assert [o["layer"] for o in m["caption_overlaps"]] == ["l1"], "only the unbacked text is flagged"
    notes = {n["area"] for n in lints.findings(m)}
    assert {"text", "caption"} <= notes
    calm = lints.text_lints(prog, lambda clip, t: np.full((180, 320), .1, np.float32))
    assert calm["caption_overlaps"] == []
