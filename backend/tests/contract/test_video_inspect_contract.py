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


def test_frames_as_a_string_of_times_is_read():
    """B22 (2026-12-09): video_inspect frames="1,2" was iterated character by character and
    the tool crashed on float(',')."""
    assert vt._frame_times("1,2", 4.0) == [1.0, 2.0]
    assert vt._frame_times("1; 2.5", 4.0) == [1.0, 2.5]
    assert vt._frame_times([1, "2.5"], 4.0) == [1.0, 2.5]
    assert vt._frame_times(12, 4.0) == [round(4 * (i + .5) / 12, 2) for i in range(12)]
    assert len(vt._frame_times("not numbers", 4.0)) == 5          # the default stills


def test_write_file_makes_the_parent_folder(tmp_path):
    """B22 (2026-12-09): write_file to tools/motion_profile.py failed - the temp file is made
    in the target's folder, which did not exist."""
    from backend.mcp.builtin_servers import _atomic_write

    target = tmp_path / "tools" / "nested" / "motion_profile.py"
    _atomic_write(str(target), "print('ok')")
    assert target.read_text(encoding="utf-8") == "print('ok')"


def test_an_unknown_video_plate_error_lists_the_video_plates(tmp_path, monkeypatch):
    """B22 (2026-12-09): video_edit was called with an empty id and video_review with a stale
    one; the error named no plate, and the agent repeated the call."""
    from backend.workspace import board_service as bs
    from backend.workspace import board_tools as bt

    monkeypatch.setattr(bs, "_service", bs.BoardService(base_dir=tmp_path))
    ctx = bt.BoardToolContext(project_id="shop", turn_id="t1")
    plate = vt.video_edit({"op": "create", "title": "Promo"}, ctx)["address"]
    with pytest.raises(vt.BoardError) as e:
        vt._load(ctx, "obj:deadbeef0000")
    assert plate in str(e.value) and "video plates here" in str(e.value)
