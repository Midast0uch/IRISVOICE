"""video_inspect (2026-12-08, from the B19 study): 10 single frames per call was too few to
read a cut, and frames=1 crashed on an int. One tiled contact sheet comes back, and `frames`
takes a count as well as a list of times."""
from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from backend.workspace import video_tools as vt
from backend.workspace.media import ffmpeg as ff


def test_an_unchanged_export_is_reused():
    """B20 (2026-12-08): one export takes ~200 s; the same cut was exported many times."""
    from backend.workspace import video_tools as vt

    obj = {"head_version": 5}
    head = {"meta": {"from_version": 5, "preset": "final", "path": r"C:\x\a.mp4"}}
    assert vt._export_current(obj, head, "final", path_of=lambda p: True) == r"C:\x\a.mp4"
    assert vt._export_current(obj, head, "draft", path_of=lambda p: True) is None
    assert vt._export_current({"head_version": 6}, head, "final", path_of=lambda p: True) is None
    assert vt._export_current(obj, head, "final", path_of=lambda p: False) is None
    assert vt._export_current(obj, {"meta": {"from_version": 5, "path": r"C:\x\a.mp4"}}, "final",
                              path_of=lambda p: True) is None      # old export: no preset recorded


def test_a_look_fills_a_layer_type_and_elements():
    """2026-12-08: the look's grade reached the shot colour, but its type and element
    tokens were never used."""
    from backend.workspace import video_tools as vt

    lk = {"type": {"size": 64, "color": "#FF6A2B"}, "elements": {"stroke": "#FF6A2B"}}
    t = vt._layer_with_look({"id": "l1", "type": "text", "style": {"color": "#FFFFFF"}}, lk)
    assert t["style"] == {"size": 64, "color": "#FFFFFF"}     # the layer's own colour wins
    s = vt._layer_with_look({"id": "l2", "type": "shape", "fill": "#000000"}, lk)
    assert s["stroke"] == "#FF6A2B" and s["fill"] == "#000000"


def test_a_graphic_is_cached_by_its_content(tmp_path, monkeypatch):
    """2026-12-09: a preview resolved the same captions and layers on every call; the
    rendered clip is reused when the html, length and fps are the same."""
    from backend.workspace import video_tools as vt

    monkeypatch.setattr(vt, "_GRAPHIC_CACHE_DIR", tmp_path)
    assert vt._cached_graphic("<div>x</div>", 2.0, 24) is None
    (tmp_path / f"{vt._graphic_key('<div>x</div>', 2.0, 24)}.mov").write_bytes(b"x")
    assert vt._cached_graphic("<div>x</div>", 2.0, 24)
    assert vt._cached_graphic("<div>x</div>", 3.0, 24) is None


def test_a_contact_sheet_and_a_frame_count(tmp_path):
    try:
        exe = ff.ffmpeg_bin()
    except Exception:  # noqa: BLE001
        pytest.skip("no ffmpeg")
    out = tmp_path / "clip.mp4"
    subprocess.run([exe, "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=s=320x180:r=30:d=4",
                    "-pix_fmt", "yuv420p", str(out)], check=True)
    r = vt._inspect_file(out, 12)
    assert r["contact_sheet"] and Path(r["contact_sheet"]).is_file()
    assert len(r["frames"]) == 10 and r["duration"] == pytest.approx(4, abs=0.2)
    assert vt._inspect_file(out, [1.0])["frames"][0]["t"] == 1.0
