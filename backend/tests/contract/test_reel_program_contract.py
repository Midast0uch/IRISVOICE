"""CT-13 and the Reel program contract (workspace hub D14, REQ-23).

  CT-13: every FFmpeg filter the Reel compiler can emit - with every feature on -
         is in the LGPL list (no GPL-only filter), and the local FFmpeg has it.
  Timeline: the output length is the sum of the shots minus the transition
         overlaps (a cut overlaps nothing), so the export check can compare.
  Validation: a bad program is refused at its JSON path, before FFmpeg runs.
Pure: compile_program does no I/O; only the last test asks ffmpeg -filters.
"""
import re
import shutil
import subprocess

import pytest

from backend.workspace.media import reel

LGPL_FILTERS = {
    # "eq" left 2026-12-08: FFmpeg builds it only with --enable-gpl (eq_filter_deps="gpl")
    "trim", "setpts", "reverse", "fps", "scale", "crop", "zoompan", "pad", "format", "lutyuv", "hue",
    "colortemperature", "colorbalance", "curves", "vignette", "noise", "gblur", "unsharp", "overlay",
    "fade", "xfade", "concat", "colorchannelmixer", "setsar", "settb", "color", "adelay", "atrim",
    "asetpts", "volume", "amix", "apad", "sidechaincompress", "afade", "loudnorm", "aresample",
    "aformat", "asplit", "anull",
    # REQ-24 / D28 (2026-12-07): shot effects and picture layers
    "rgbashift", "blend",
    # the audio effect chain (owner's step 5, 2026-12-08) - LGPL audio filters
    "aecho", "equalizer", "highpass", "lowpass", "acompressor", "asetrate", "atempo", "chorus",
    "areverse", "extrastereo",
}


def _full_program():
    return {"reel": 1, "fps": 30, "size": [1920, 1080], "background": "#04050c",
            "items": [
                {"clip": "a.mp4", "in": 0, "out": 5, "motion": {"from": {"zoom": 1}, "to": {"zoom": 1.3, "x": .6}},
                 "color": {"brightness": .02, "contrast": 1.1, "saturation": 1.1, "gamma": 1, "temperature": 6000,
                           "grade": g, "vignette": .4, "grain": 6, "blur": .5, "sharpen": .6},
                 "caption": "cap.png", "vo": "vo.wav", "effects": list(reel.EFFECTS)}
                for g in reel.GRADES if g != "none"] + [
                {"clip": "b.mov", "in": 0, "out": 3, "alpha": True, "speed": 1.5, "reverse": True,
                 "transition": {"kind": "smoothleft", "dur": .5}},
                {"clip": "c.png", "in": 0, "out": 3, "still": True, "transition": {"kind": "cut"}}],
            "overlays": [{"clip": "g.mov", "at": 1, "in": 0, "out": 3, "x": .1, "y": .1, "w": .3, "h": .3,
                          "opacity": .8, "fade_in": .3, "fade_out": .3, "keys": {"x": [[0, .1], [2, .6]]}},
                         {"clip": "logo.png", "still": True, "at": 2, "in": 0, "out": 2}],
            "audio": [{"src": "s.wav", "at": 2, "in": 0, "out": 1, "gain_db": -3, "fade_in": .1, "fade_out": .2,
                       "fx": {"reverb": .5, "echo": {"delay_ms": 250, "decay": .4}, "eq": {"low_db": 3, "mid_db": -2, "high_db": 2}, "highpass": 80, "lowpass": 12000, "compress": 4, "pitch": -5, "telephone": True, "chorus": True, "reverse": True, "width": 1.6}}],
            "subtitles": [{"png": "sub.png", "t0": 1, "t1": 3}],
            "music": {"src": "m.wav", "gain_db": -18, "duck": True, "in": 11.0,
                      "fx": {"lowpass": 9000, "compress": 2, "width": 1.3}}, "mix": {"loudness": -14},
            "beats": [11.2, 11.7, 12.2, 12.6, 13.1, 13.6, 14.0, 14.5],
            "layers_rendered": [{"clip": f"l{m}.mov", "at": 1, "length": 2, "blend": m, "glitch": True, "chroma": True}
                                for m in ("normal", "screen", "add", "multiply", "overlay", "lighten", "darken")]}


def _filters_used(args):
    graph = args[args.index("-filter_complex") + 1]
    # split on , and ; outside single quotes (expressions like 'if(lt(t,1),0,1)' hold commas)
    parts, cur, quoted = [], "", False
    for ch in graph:
        if ch == "'":
            quoted = not quoted
        if ch in ",;" and not quoted:
            parts.append(cur)
            cur = ""
        else:
            cur += ch
    parts.append(cur)
    names = set()
    for chain in (parts,):
        for part in chain:
            part = re.sub(r"^(\[[^\]]+\])+", "", part.strip())
            m = re.match(r"([a-z0-9_]+)", part)
            if m:
                names.add(m.group(1))
    return names


def test_ct13_every_filter_is_lgpl():
    used = _filters_used(reel.compile_program(_full_program(), "out.mp4"))
    assert used - LGPL_FILTERS == set(), f"filters outside the LGPL list: {used - LGPL_FILTERS}"


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="no ffmpeg on this machine")
def test_ct13_the_local_ffmpeg_has_every_filter():
    out = subprocess.run(["ffmpeg", "-hide_banner", "-filters"], capture_output=True, text=True, timeout=30).stdout
    have = {ln.split()[1] for ln in out.splitlines() if len(ln.split()) > 2 and not ln.startswith(" =")}
    used = _filters_used(reel.compile_program(_full_program(), "out.mp4"))
    assert used - have == set(), f"filters this FFmpeg lacks: {used - have}"


def test_timeline_length_is_shots_minus_overlaps():
    p = {"reel": 1, "items": [{"clip": "a", "in": 0, "out": 4},
                              {"clip": "b", "in": 1, "out": 5, "transition": {"kind": "fade", "dur": .5}},
                              {"clip": "c", "in": 0, "out": 2, "speed": 2, "transition": {"kind": "cut"}}]}
    assert reel.timeline(p) == [0.0, 3.5, 7.5]
    assert reel.total_length(p) == pytest.approx(8.5)          # 4 + 4 - .5 + 2/2


def test_resolved_composition_has_one_clock_for_cuts_layers_and_beats():
    """REQ-26 AC2: render, read and critics share transition-adjusted timing and layer spans."""
    p = {"items": [{"id": "s1", "clip": "a", "in": 0, "out": 2},
                   {"id": "s2", "clip": "b", "in": 0, "out": 2,
                    "transition": {"kind": "dissolve", "dur": .25}}],
         "layers": [{"id": "shot", "type": "text", "on": "s1"},
                    {"id": "held", "type": "html", "at": .5, "length": 2.5},
                    {"id": "extended", "type": "text", "on": "s1", "length": 3.0}],
         "music": {"in": .25}, "beats": [.25, .75, 1.25, 1.75, 2.0, 2.25]}
    r = reel.resolve_composition(p)
    assert r["cuts"] == [1.75] and r["total_s"] == 3.75
    assert [s["start"] for s in r["shots"]] == [0.0, 1.75]
    layers = {ly["id"]: ly for ly in r["layers"]}
    assert layers["shot"]["span_shots"] == 1          # a .25 s transition is not continuity
    assert layers["held"]["span_shots"] == 2          # an absolute layer crosses the cut
    assert layers["extended"]["span_shots"] == 2      # an explicit length can extend `on`
    assert layers["extended"]["at"] == 0 and layers["extended"]["length"] == 3.0
    assert r["beat"]["aligned_share"] == 1.0 and r["beat"]["offset_max_s"] == 0


def test_resolved_composition_bounds_empty_and_missing_layer_targets():
    r = reel.resolve_composition({"items": [{"id": "s1", "clip": "a", "in": 0, "out": 1}],
                                  "layers": [{"id": "gone", "type": "text", "on": "missing"},
                                             {"id": "late", "type": "text", "at": 4, "length": 2}]})
    assert r["layers"] == []
    assert [s["id"] for s in r["skipped_layers"]] == ["gone", "late"]
    assert reel.resolve_composition({"items": []})["cuts"] == []


@pytest.mark.parametrize("bad,path", [
    ({"items": []}, "items"),
    ({"items": [{"clip": "a", "in": 3, "out": 2}]}, "items[0]"),
    ({"items": [{"clip": "a", "in": 0, "out": 2, "speed": 20}]}, "items[0].speed"),
    ({"items": [{"clip": "a", "in": 0, "out": 2, "motion": {"to": {"zoom": 9}}}]}, "items[0].motion.to.zoom"),
    ({"items": [{"clip": "a", "in": 0, "out": 2, "color": {"grade": "sepia-ish"}}]}, "items[0].color.grade"),
    ({"items": [{"clip": "a", "in": 0, "out": 2}, {"clip": "b", "in": 0, "out": 2,
                                                   "transition": {"kind": "spin3d", "dur": .5}}]}, "items[1].transition.kind"),
    ({"items": [{"clip": "a", "in": 0, "out": 1}, {"clip": "b", "in": 0, "out": 1,
                                                   "transition": {"kind": "fade", "dur": .8}}]}, "items[1].transition.dur"),
    ({"size": [1921, 1080], "items": [{"clip": "a", "in": 0, "out": 2}]}, "size"),
])
def test_a_bad_program_is_refused_at_its_path(bad, path):
    errs = reel.validate(dict({"reel": 1}, **bad), check_files=False)
    assert any(e.startswith(path) for e in errs), errs


def test_layers_in_one_page_each_get_placed():
    """Layer test (2026-12-07): set_content kept the page's script scope, so the SECOND layer
    of a batch threw ("Identifier 'L' has already been declared") and sat at the top-left."""
    import asyncio

    from backend.workspace.media import chromium, layers as lay
    from backend.workspace.media.scenes import _fresh

    async def run():
        from playwright.async_api import async_playwright

        async with async_playwright() as pw:
            br = await pw.chromium.launch(headless=True, **chromium.launch_kwargs(pw))
            pg = await br.new_page(viewport={"width": 1920, "height": 1080})
            boxes = []
            for x in (.25, .75):
                await _fresh(pg, lay.layer_html({"type": "text", "text": "T", "x": x, "y": .5, "w": .2, "h": .1},
                                                3.0, 1920, 1080, "#8fb2ff"))
                await pg.evaluate("(t) => window.render(t)", 1.5)
                boxes.append(await pg.evaluate("() => document.getElementById('L').getBoundingClientRect().x"))
            await br.close()
            return boxes

    first, second = asyncio.run(run())
    assert first > 100 and second > first + 600, (first, second)


def test_a_layer_without_position_keys_stays_inside_the_frame():
    """A13 (2026-12-07): a wide headline at a left position ran off the frame's edge."""
    import asyncio

    from backend.workspace.media import chromium, layers as lay
    from backend.workspace.media.scenes import _fresh

    async def run():
        from playwright.async_api import async_playwright

        async with async_playwright() as pw:
            br = await pw.chromium.launch(headless=True, **chromium.launch_kwargs(pw))
            pg = await br.new_page(viewport={"width": 1920, "height": 1080})
            await _fresh(pg, lay.layer_html({"type": "text", "text": "Plates land in the right region", "x": .3,
                                             "y": .82, "w": .8, "h": .3, "style": {"size": 96, "align": "center"}},
                                            3.0, 1920, 1080, "#8fb2ff"))
            await pg.evaluate("(t) => window.render(t)", 1.5)
            r = await pg.evaluate("() => { const b = document.getElementById('L').getBoundingClientRect(); return [b.left, b.right] }")
            await br.close()
            return r

    left, right = asyncio.run(run())
    assert left >= 0 and right <= 1920, (left, right)


def test_a_full_frame_rect_is_a_background_without_a_frame():
    """Live iris-504..506 (2026-12-15): a "Background" rect over the whole poster drew a 4 px brand
    outline and 18 px rounded corners, so the edges showed a blue frame and dark corners. A rect
    over the whole frame has no outline and square corners unless asked; a callout box keeps both."""
    from backend.workspace.media import layers

    full = layers._content({"type": "shape", "shape": "rect", "fill": "#0e3b2a", "w": 1, "h": 1},
                           1080, 1350, "#8fb2ff")
    assert "stroke='none'" in full and "stroke-width='0.0'" in full and "rx='0.0'" in full, full
    assert "x='0.0' y='0.0' width='1080.0' height='1350.0'" in full, full
    box = layers._content({"type": "shape", "shape": "rect", "fill": "#222", "w": .4, "h": .2},
                          1080, 1350, "#8fb2ff")
    assert "stroke='#8fb2ff'" in box and "rx='18.0'" in box, box
    asked = layers._content({"type": "shape", "shape": "rect", "w": 1, "h": 1, "stroke": "#fff", "radius": 6},
                            1080, 1350, "#8fb2ff")
    assert "stroke='#fff'" in asked and "rx='6.0'" in asked and "stroke-width='4.0'" in asked, asked


def test_every_encoder_this_pc_can_run_keeps_the_shadows(tmp_path, monkeypatch):
    """2026-12-16, first run on the LGPL FFmpeg: Media Foundation came first and crushed a dark promo to
    SSIM 0.684, because our frames are full range and it ignores the label. Every encoder that runs
    here must keep a dark picture, and one that does not run here is skipped."""
    import subprocess

    from backend.workspace.media import ffmpeg as ff

    from PIL import Image

    shot = tmp_path / "dark.jpg"           # a JPEG frame is full range, as our renderer's frames are
    Image.linear_gradient("L").resize((640, 360)).point(lambda v: 6 + v // 7).convert("RGB").save(shot, quality=95)

    def mean(path):
        raw = ff.run(["-i", str(path), "-frames:v", "1", "-pix_fmt", "rgb24", "-f", "rawvideo", "-"], label="read").stdout
        return sum(raw) / len(raw)

    listed = subprocess.run([ff.ffmpeg_bin(), "-hide_banner", "-encoders"], capture_output=True, text=True).stdout
    tried = 0
    for enc, opts in ff._ENCODERS.items():
        args = ["-c:v", enc, *opts, *ff._PIX_ARGS]
        if f" {enc} " not in listed or not ff._encodes(args):
            continue
        tried += 1
        out = tmp_path / f"{enc}.mp4"
        ff.run(["-loop", "1", "-i", str(shot), "-t", "0.5", "-r", "30", "-vf", ff.VIDEO_PIX, *args, str(out)], label=enc)
        assert abs(mean(out) - mean(shot)) < 2, (enc, mean(out), mean(shot))
    assert tried, "no encoder ran"
    ff.video_encoder.cache_clear()
    monkeypatch.setattr(ff, "_encodes", lambda args: "libopenh264" in args)
    monkeypatch.setitem(ff._ENCODERS, "libx264", [])
    got = ff.video_encoder()
    ff.video_encoder.cache_clear()
    assert got[1] in ("libx264", "libopenh264", "mpeg4")
