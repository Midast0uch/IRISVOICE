"""The studio library and the motion kit (owner 2026-12-08: "we don't have a motion graphics
library or effects, transitions, JavaScript templates ... they should have a tag or metadata in
a JSON structure so all agents know what it is so it can build its own library, or give them a
base library start"; and "raise the floor of motion code": easing, stagger, split text, SVG path
draw, springs, counters, a seekable timeline - ours, GSAP's licence is not open).
"""
from __future__ import annotations

import pytest

from backend.workspace import board_service as bs
from backend.workspace import board_tools as bt
from backend.workspace import library


@pytest.fixture
def ctx(tmp_path, monkeypatch):
    monkeypatch.setattr(bs, "_service", bs.BoardService(base_dir=tmp_path / "boards"))
    monkeypatch.setattr(library, "user_dir", lambda: tmp_path / "library")
    return bt.BoardToolContext(project_id="shop", turn_id="t-lib")


def test_every_base_item_is_tagged_valid_and_covers_every_kind():
    items = library.items()
    assert {it["kind"] for it in items.values()} == set(library.KINDS)
    for it in items.values():
        assert library.validate(it) == [], (it["id"], library.validate(it))


def test_list_get_fill_and_save_build_the_agents_own_shelf(ctx):
    r = bt.run("board_library", {"op": "list", "kind": "motion"}, ctx)
    assert r["ok"] and r["count"] >= 4 and all(i["kind"] == "motion" for i in r["items"])
    assert bt.run("board_library", {"op": "list", "tag": "turntable"}, ctx)["items"][0]["id"] == "hero-object-turntable"
    g = bt.run("board_library", {"op": "get", "id": "kinetic-title-split",
                                 "fill": {"text": "IRIS", "color": "#7aa2ff", "size": 140}}, ctx)
    assert g["ok"] and "{{" not in g["item"]["params"]["html"] and ">IRIS<" in g["item"]["params"]["html"]
    bad = bt.run("board_library", {"op": "save", "item": {"id": "x", "kind": "vibe"}}, ctx)
    assert bad["ok"] is False and any("kind" in f for f in bad["fix"])
    mine = dict(g["item"], id="kinetic-title-iris", parent="kinetic-title-split", tags=["kinetic", "brand"],
                description="The IRIS wordmark rising letter by letter in brand blue.", slots={})
    s1 = bt.run("board_library", {"op": "save", "item": mine}, ctx)
    s2 = bt.run("board_library", {"op": "save", "item": mine}, ctx)
    assert s1["ok"] and s2["version"] == 2
    got = bt.run("board_library", {"op": "get", "id": "kinetic-title-iris"}, ctx)["item"]
    assert got["made_by"] == "agent" and got["parent"] == "kinetic-title-split"


def test_the_motion_kit_seeks_exactly_and_a_library_graphic_renders(ctx, tmp_path):
    """A timeline is a pure function of t: seek(1.0) after seek(0.2) equals seek(1.0) fresh, and
    a base motion item rendered through video_graphic moves (frames differ)."""
    import asyncio

    from playwright.async_api import async_playwright

    from backend.workspace.media import chromium, scenes

    page_html = scenes.with_motion_kit(
        "<html><head></head><body><div id='a'>x</div><svg><path id='p' d='M0 0 L100 0'/></svg></body></html>")

    async def probe():
        async with async_playwright() as pw:
            br = await pw.chromium.launch(headless=True, **chromium.launch_kwargs(pw))
            try:
                pg = await br.new_page()
                await pg.set_content(page_html)
                return await pg.evaluate("""() => {
                  const tl = M.timeline().fromTo('#a', {x: 0, opacity: 0}, {x: 100, opacity: 1}, 0.5, 1, 'outCubic');
                  tl.seek(1.0); const a = document.getElementById('a').style.cssText;
                  tl.seek(0.2); tl.seek(1.0); const b = document.getElementById('a').style.cssText;
                  tl.seek(0); const c = document.getElementById('a').style.opacity;
                  M.drawPath('#p', 0.5);
                  return {a, b, c, dash: document.getElementById('p').style.strokeDashoffset,
                          spring: [M.spring(0, {at: 0.1}), M.spring(5, {at: 0.1})], count: M.counter(null, 2, 0, 1, 0, 12500),
                          stag: [M.stagger(0, .1, {n: 5, from: 'center'}), M.stagger(2, .1, {n: 5, from: 'center'})],
                          chars: M.splitText('#a', 'chars').length};
                }""")
            finally:
                await br.close()

    try:
        r = asyncio.run(probe())
    except Exception as exc:  # noqa: BLE001
        if "Executable doesn't exist" in str(exc):
            pytest.skip("no headless browser here")
        raise
    assert r["a"] == r["b"] and r["c"] == "0" and float(r["dash"]) == pytest.approx(50, abs=0.5)
    assert r["spring"][0] == 0 and abs(r["spring"][1] - 1) < 1e-3 and r["count"] == "12,500"
    assert r["stag"] == [pytest.approx(0.2), 0] and r["chars"] == 1
    g = bt.run("board_library", {"op": "get", "id": "counter-stat",
                                 "fill": {"to": 98, "suffix": "%", "label": "tasks passed", "color": "#7aa2ff"}}, ctx)
    out = bt.run("video_graphic", dict(g["item"]["params"], transparent=False), ctx)
    assert out["ok"], out
    from backend.workspace import video_tools as vt
    from backend.workspace.media import ffmpeg as ff
    import subprocess

    src = vt._media_path(ctx, out["media"])
    frames = [subprocess.run([ff.ffmpeg_bin(), "-v", "error", "-ss", str(t), "-i", str(src), "-frames:v", "1", "-vf",
                              "scale=96:54,format=gray", "-f", "rawvideo", "-"], capture_output=True).stdout
              for t in (0.05, 1.0)]
    assert sum(abs(a - b) for a, b in zip(*frames)) > 500, "the counter did not move"
