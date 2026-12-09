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


def test_tone_and_cut_energy_are_measured(cut):
    """2026-12-08 (B19 reference study): the references have a real tonal range; B19 was
    near-black in every frame, and one 'cut' changed almost nothing."""
    m = lints.frame_lints(ff.ffmpeg_bin(), cut, 30)
    assert m["luma_floor_share"] == 0.0 and m["luma_median"] > 16
    assert m["tonal_range"] > 40
    assert m["cut_energy_min"] is not None and m["cut_energy_min"] > 0
    assert 0 <= m["subject_area"] <= 1 and 1 <= m["depth_planes"] <= 3
    assert m["end_card_delta"] >= 0 and (m["actor_frames"] is None or m["actor_frames"] >= 0)


def test_overlay_continuity_and_occlusion_are_found():
    """2026-12-09: an overlay that spans shots but lands on no cut, over busy picture."""
    prog = {"size": [1920, 1080],
            "items": [{"id": "s1", "clip": "media:a", "in": 0, "out": 1.5},
                      {"id": "s2", "clip": "media:a", "in": 1.5, "out": 3.0}],
            "overlays": [{"id": "o1", "clip": "media:x", "at": 0.5, "in": 0, "out": 2.0,
                          "x": .5, "y": .5, "w": .9, "h": .9}]}
    rng = np.random.default_rng(2)
    busy = lambda clip, t: rng.random((180, 320)).astype(np.float32)  # noqa: E731
    m = lints.text_lints(prog, busy)
    assert m["overlay_continuity"] and m["overlay_continuity"][0]["shots"] == 2
    assert m["overlay_occludes_subject"]
    assert "overlay" in {n["area"] for n in lints.findings(m)}


def test_edge_bleed_empty_overlay_and_text_collision_are_found():
    prog = {"size": [1920, 1080], "items": [{"id": "s1", "clip": "media:a", "in": 0, "out": 3}],
            "layers": [{"id": "l1", "type": "text", "on": "s1", "x": .02, "y": .5, "w": .3, "h": .1,
                        "text": "bleeds left", "style": {"size": 60}},
                       {"id": "l2", "type": "text", "on": "s1", "x": .5, "y": .5, "w": .4, "h": .2,
                        "text": "body", "style": {"size": 40}},
                       {"id": "l3", "type": "text", "on": "s1", "x": .5, "y": .5, "w": .2, "h": .1,
                        "text": "on top", "style": {"size": 40}}],
            "overlays": [{"id": "o1", "at": 1.0, "x": .5, "y": .95, "w": .9, "h": .1}]}
    m = lints.text_lints(prog)
    assert m["ink_clipped_at_edge"][0]["layer"] == "l1"
    assert "left" in m["ink_clipped_at_edge"][0]["sides"]
    assert any(o.get("overlay") == "o1" for o in m["ink_clipped_at_edge"])
    assert m["overlay_empty"] == [{"overlay": "o1", "at_s": 1.0}]
    assert any(c["a"] == "body" and c["b"] == "on top" for c in m["text_collisions"])
    areas = {n["area"] for n in lints.findings(m)}
    assert {"safe", "overlay", "text"} <= areas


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
