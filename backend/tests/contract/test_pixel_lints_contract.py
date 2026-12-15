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


def test_a_finding_is_a_relation_the_references_satisfy():
    """B22 against two professional references (2026-12-09), the same code on the three films.
    The old lines flagged ref-2 three times (59 % flat, range 8.3, a still logo end) and gave
    B22 - 4 shots, 1 look - no looks finding at all. Each line is now a relation: the measured
    numbers of the three films are the fixture."""
    b22 = {"shots_measured": 4, "unique_looks": 1, "uniform_pct": 68.8, "luma_median": 7.3,
           "tonal_range": 64.7, "hard_cuts": 2, "low_energy_cut_share": 1.0, "longest_take_pct": 1.0,
           "total_s": 45.0, "end_card_delta": 10.1, "end_card_present": True}
    assert {"looks", "empty", "tone", "cuts"} <= {n["area"] for n in lints.findings(b22)}
    ref1 = {"shots_measured": 44, "unique_looks": 22, "uniform_pct": 32.3, "luma_median": 51.0,
            "tonal_range": 137.7, "hard_cuts": 19, "low_energy_cut_share": 0.26, "longest_take_pct": 0.12,
            "total_s": 91.8, "end_card_delta": 15.6, "end_card_present": True}
    ref2 = {"shots_measured": 80, "unique_looks": 20, "uniform_pct": 59.0, "luma_median": 241.3,
            "tonal_range": 8.3, "hard_cuts": 47, "low_energy_cut_share": 0.42, "longest_take_pct": 0.05,
            "total_s": 86.8, "end_card_delta": 1.1, "end_card_present": True}
    assert lints.findings(ref1) == [] and lints.findings(ref2) == []
    # a still tail is a finding only when nothing designed is on screen at the end
    assert "end" in {n["area"] for n in lints.findings(dict(ref2, end_card_present=False))}
    # one long take with real variety is a crafted take, not a finding
    varied = dict(b22, unique_looks=6)
    assert not [n for n in lints.findings(varied) if "one clip holds" in n["finding"]]


def test_the_longest_take_and_the_end_card_come_from_the_program():
    one = {"items": [{"id": "s1", "clip": "media:a", "in": 0, "out": 45}],
           "layers": [{"id": "l1", "type": "text", "at": 41.0, "length": 4.0, "text": "IRIS"}]}
    m = lints.text_lints(one)
    assert m["longest_take_pct"] == 1.0 and m["end_card_present"] is True
    cut = {"items": [{"id": "s1", "clip": "media:a", "in": 0, "out": 15},
                     {"id": "s2", "clip": "media:a", "in": 15, "out": 45}]}
    m = lints.text_lints(cut)
    assert m["longest_take_pct"] == 0.67 and m["end_card_present"] is False


def test_type_too_small_to_read_is_a_finding():
    """B22 filmed the wide field: the plate type was about 4 px on screen, while a take that
    steps inside a plate shows 11 px or more (2026-12-09). The take measures it (ui_px)."""
    ref = {"shots_measured": 44, "unique_looks": 22, "uniform_pct": 32.3, "luma_median": 51.0,
           "tonal_range": 137.7, "hard_cuts": 19, "low_energy_cut_share": 0.26, "longest_take_pct": 0.12,
           "total_s": 91.8, "end_card_delta": 15.6, "end_card_present": True}
    assert "legibility" in {n["area"] for n in lints.findings(dict(ref, ui_px=4.0))}
    assert "legibility" not in {n["area"] for n in lints.findings(dict(ref, ui_px=11.5))}
    assert "legibility" not in {n["area"] for n in lints.findings(ref)}


def test_beat_drift_one_way_motion_and_restarted_layers_are_findings():
    """B23 (2026-12-09): four-beat items missed the grid after transition overlaps, every
    zoom pushed in, and nine captions restarted with their shots. These are observations
    with options, not a required editing style."""
    items = []
    for i in range(10):
        it = {"id": f"s{i}", "clip": "media:a", "in": 0, "out": 2,
              "motion": {"from": {"zoom": 1.0}, "to": {"zoom": 1.1}},
              **({"effects": ["punch"]} if i < 6 else {})}
        if i:
            it["transition"] = {"kind": "dissolve", "dur": 0.25}
        items.append(it)
    layers = [{"id": f"l{i}", "type": "text", "on": f"s{i}", "text": f"Caption {i}"}
              for i in range(6)]
    prog = {"items": items, "layers": layers, "music": {"in": 0},
            "beats": [i * 0.5 for i in range(80)]}
    m = lints.text_lints(prog)
    assert m["beat_aligned_share"] < 0.5 and m["motion_push_share"] == 1.0
    assert m["effect_accent_shots"] == 6 and m["effect_accent_share"] == 0.6
    assert m["layer_longest_span_shots"] == 1 and m["layers_hard_short"] == 6
    notes = lints.findings(m)
    assert {"rhythm", "motion", "continuity"} <= {n["area"] for n in notes}
    assert any("punch, shake, glitch or flash" in n["finding"] for n in notes)


def test_held_elements_and_varied_motion_do_not_force_a_style():
    """The B20 shape: a long graphic carries continuity while short captions can still come
    and go. On-beat cuts and mixed camera directions produce none of the three findings."""
    items = [{"id": f"s{i}", "clip": "media:a", "in": 0, "out": 2,
              "motion": {"from": {"zoom": 1.0 if i % 2 == 0 else 1.1},
                         "to": {"zoom": 1.1 if i % 2 == 0 else 1.0}}}
             for i in range(10)]
    layers = [{"id": "held", "type": "html", "at": 0, "length": 18}]
    layers += [{"id": f"l{i}", "type": "text", "on": f"s{i}", "text": f"Caption {i}",
                "enter": {"anim": "rise"}, "exit": {"anim": "fade"}} for i in range(4)]
    prog = {"items": items, "layers": layers, "music": {"in": 0},
            "beats": [i * 0.5 for i in range(80)]}
    m = lints.text_lints(prog)
    assert m["beat_aligned_share"] == 1.0 and m["motion_push_share"] == 0.5
    assert m["layer_longest_span_shots"] >= 2
    areas = {n["area"] for n in lints.findings(m)}
    assert not {"rhythm", "motion", "continuity"} & areas


def test_the_safe_edge_finding_gives_numbers_that_clear_it():
    """Live iris-514 (Inkling, 2026-12-15): "keep text inside 0.08..0.92" left the arithmetic to
    the model; it set x 0.1 with w 0.8 and the title stayed on the edge. The finding names the
    layer and the centre that fits, and setting exactly those values clears the finding."""
    import re

    def prog(x, y, w, h):
        return {"size": [640, 360], "items": [{"id": "s1", "clip": "media:a", "in": 0, "out": 3}],
                "layers": [{"id": "l2", "type": "text", "on": "s1", "x": x, "y": y, "w": w, "h": h,
                            "text": "Studio ident"}]}

    live = [n for n in lints.findings(lints.text_lints(prog(.15, .5, .4, .15))) if n["area"] == "safe"]
    assert len(live) == 1 and "layer l2 fits at x=0.29 (x, y = the CENTRE" in live[0]["fix"], live
    for box in ((.15, .5, .4, .15), (.97, .5, .333, .1), (.5, .02, .3, .17), (.1, .95, 1.0, .3), (.1, .5, .8, .15)):
        note, = [n for n in lints.findings(lints.text_lints(prog(*box))) if n["area"] == "safe"]
        fixed = dict(zip("xywh", box))
        fixed.update({k: float(v) for k, v in re.findall(r"\b([xywh])=([0-9.]*[0-9])", note["fix"])})
        assert not lints.text_lints(prog(**fixed))["ink_clipped_at_edge"], (box, note["fix"])


def _texts(*layers, size=(640, 360)):
    return {"size": list(size), "items": [{"id": "s1", "clip": "media:a", "in": 0, "out": 4}],
            "layers": [{"type": "text", "length": 4, "at": 0, "id": f"l{i + 2}", **ly} for i, ly in enumerate(layers)]}


TITLE = {"text": "Studio ident", "x": .29, "y": .5, "w": .4, "h": .15}


def test_a_caption_printed_on_a_wrapped_title_is_a_collision():
    """Live iris-515 (Inkling, 2026-12-15): the title wrapped to two lines (drawn 0.33-0.69, declared
    0.15 high), the caption at y 0.72 printed over "ident", the lint read the declared height and the
    reply said the overlap was fixed. The check reads the drawn size; the numbers it gives clear it."""
    import re

    prog = _texts(TITLE, {"text": "Visit us", "at": "3.0", "length": 1.0, "y": .72})
    _x, y, _w, h = lints.program_text(prog)[0]["box"]
    assert abs(y - .328) < .02 and abs(y + h - .689) < .02, (y, y + h)      # the pixels of the export
    note, = [n for n in lints.findings(lints.text_lints(prog)) if n["area"] == "text"]
    prog["layers"][1]["y"] = float(re.search(r"layer l3 fits at y=([0-9.]+)", note["fix"]).group(1))
    m = lints.text_lints(prog)
    assert not m["text_collisions"], m["text_collisions"]
    assert not [b for b in m["ink_clipped_at_edge"] if b["layer"] == "l3"], (m, note)


def test_texts_that_never_share_the_screen_or_the_space_do_not_collide():
    assert not lints.text_lints(_texts({**TITLE, "length": 2}, {"text": "Visit us", "at": 2.5, "length": 1,
                                                              "x": .29, "y": .5}))["text_collisions"]
    side = {"text": "Hi", "x": .8, "y": .5, "w": .2}
    assert not lints.text_lints(_texts(TITLE, side))["text_collisions"]
