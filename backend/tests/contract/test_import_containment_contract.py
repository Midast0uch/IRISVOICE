"""Owner 2026-12-14: file IMPORTS come only from the project folder, the user's Pictures,
Videos and Music, IRIS's work folder and IRIS_IMPORT_DIRS - with no approval prompt.
Agent output (possibly injected) must not pull any file on the machine into the board.
Exports and save_as are unchanged and never need approval.

All three read sites share board_tools.import_path: video_tools._media_path (every media
field), video_import, and board_add file_path.
"""
import pathlib

import pytest

from backend.workspace import board_service as bs
from backend.workspace import board_tools as bt


@pytest.fixture
def setup(tmp_path, monkeypatch):
    s = bs.BoardService(base_dir=tmp_path / "store")
    monkeypatch.setattr(bs, "_service", s)
    home = tmp_path / "home"
    for d in ("Pictures", "Videos", "Music", "Documents", ".ssh"):
        (home / d).mkdir(parents=True)
    monkeypatch.setattr(pathlib.Path, "home", classmethod(lambda cls: home))
    monkeypatch.delenv("IRIS_EXPORT_DIR", raising=False)
    monkeypatch.delenv("IRIS_IMAGE_EXPORT_DIR", raising=False)
    monkeypatch.delenv(bt.IMPORT_DIRS_ENV, raising=False)
    project = tmp_path / "project"
    (project / "assets").mkdir(parents=True)
    wav = b"RIFF0000WAVEdata"
    (project / "assets" / "music.wav").write_bytes(wav)
    (home / "Music" / "song.wav").write_bytes(wav)
    (home / ".ssh" / "id_rsa").write_text("PRIVATE KEY")
    (home / "Documents" / "notes.txt").write_text("private")
    ctx = bt.BoardToolContext(project_id="shop", project_root=str(project))
    return ctx, project, home


def test_project_and_media_folders_import_without_prompts(setup):
    from backend.workspace.video_tools import _media_path

    ctx, project, home = setup
    assert _media_path(ctx, "assets/music.wav").is_file()
    assert _media_path(ctx, str(home / "Music" / "song.wav")).is_file()


@pytest.mark.parametrize("target", ["{home}/.ssh/id_rsa", "{home}/Documents/notes.txt",
                                    "../home/.ssh/id_rsa"])
def test_any_other_path_is_refused_at_every_read_site(setup, target):
    from backend.workspace.video_tools import _media_path, video_import

    ctx, project, home = setup
    path = target.format(home=home)
    with pytest.raises(bs.BoardError, match="outside"):
        _media_path(ctx, path)
    assert "outside" in video_import({"path": path}, ctx)["error"]
    out = bt.run("board_add", {"kind": "file", "title": "x", "file_path": path}, ctx)
    assert out["ok"] is False and "outside" in str(out)


def test_a_link_inside_the_project_cannot_escape_it(setup):
    import os

    ctx, project, home = setup
    link = project / "escape"
    try:
        os.symlink(home / ".ssh", link, target_is_directory=True)
    except (OSError, NotImplementedError):
        try:
            import _winapi                      # a junction needs no privilege on Windows
            _winapi.CreateJunction(str(home / ".ssh"), str(link))
        except (ImportError, OSError):
            pytest.skip("no symlink or junction possible here")
    with pytest.raises(bs.BoardError, match="outside"):
        bt.import_path("escape/id_rsa", str(project))


def test_an_owner_listed_folder_imports_without_prompts(setup, monkeypatch, tmp_path):
    ctx, project, home = setup
    extra = tmp_path / "shared"
    extra.mkdir()
    (extra / "clip.wav").write_bytes(b"RIFF0000WAVEdata")
    monkeypatch.setenv(bt.IMPORT_DIRS_ENV, str(extra))
    assert bt.import_path(str(extra / "clip.wav"), str(project)).is_file()
