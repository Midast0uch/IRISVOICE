"""The audio effect chain (owner's step 5, 2026-12-08): reverb, echo, EQ, high / low pass,
compression, pitch (length kept), telephone, chorus, reverse, stereo width - on any sound in
the mix (a sound effect, a voice line, other music) and on the music bed.

Pinned: an invalid effect is refused with its path before a render; a program with every
effect on really renders through FFmpeg (the chain is valid syntax, the length is kept - the
pitch shift must not stretch the sound); video_edit audio_add keeps the fx.
"""
from __future__ import annotations

import subprocess

import pytest

from backend.workspace.media import ffmpeg as ff
from backend.workspace.media import reel

ALL_FX = {"reverb": .5, "echo": {"delay_ms": 250, "decay": .4}, "eq": {"low_db": 3, "mid_db": -2, "high_db": 2},
          "highpass": 80, "lowpass": 12000, "compress": 4, "pitch": -5, "telephone": True, "chorus": True,
          "reverse": True, "width": 1.6}


def test_an_invalid_effect_is_refused_with_its_path():
    errs = " | ".join(reel.validate_audio_fx({"reverb": 3, "pitch": 30, "boom": 1, "echo": {"delay_ms": 5}},
                                             "audio[0].fx"))
    for part in ("audio[0].fx.reverb", "audio[0].fx.pitch", "audio[0].fx.boom", "audio[0].fx.echo"):
        assert part in errs, part
    assert reel.validate_audio_fx(ALL_FX) == []


def test_every_effect_renders_and_keeps_the_length(tmp_path):
    try:
        clip, tone = tmp_path / "c.mp4", tmp_path / "t.wav"
        subprocess.run([ff.ffmpeg_bin(), "-v", "error", "-y", "-f", "lavfi", "-i", "color=c=#223344:s=320x180:d=3",
                        "-r", "30", "-pix_fmt", "yuv420p", str(clip)], check=True, timeout=120)
        subprocess.run([ff.ffmpeg_bin(), "-v", "error", "-y", "-f", "lavfi", "-i", "sine=f=440:d=2", str(tone)],
                       check=True, timeout=120)
    except (FileNotFoundError, subprocess.CalledProcessError) as exc:
        pytest.skip(f"no ffmpeg here: {exc}")
    pitched = tmp_path / "p.wav"
    chain = ",".join(["aresample=48000"] + reel.audio_fx_chain({"pitch": -5}))
    subprocess.run([ff.ffmpeg_bin(), "-v", "error", "-y", "-i", str(tone), "-af", chain, str(pitched)],
                   check=True, timeout=120)
    assert abs(ff.probe(str(pitched))["duration"] - 2.0) < 0.1, "the pitch shift stretched the sound"
    prog = {"reel": 1, "fps": 30, "size": [320, 180],
            "items": [{"clip": str(clip), "in": 0, "out": 3}],
            "audio": [{"src": str(tone), "at": 0.5, "in": 0, "out": 2, "fx": ALL_FX}],
            "music": {"src": str(tone), "gain_db": -18, "fx": {"lowpass": 9000, "compress": 2, "width": 1.3}},
            "mix": {"loudness": -14}}
    assert reel.validate(prog) == []
    out = tmp_path / "out.mp4"
    reel.render(prog, str(out), "draft")
    p = ff.probe(str(out))
    assert out.stat().st_size > 0 and abs(p["duration"] - 3.0) < 0.2


def test_audio_add_keeps_the_effects():
    from backend.workspace.video_tools import AUDIO_KEYS

    assert "fx" in AUDIO_KEYS


def test_free_voice_clips_duck_the_bed_but_sound_effects_do_not():
    """B25 (2026-12-10): five TTS lines were free audio clips; duck:true never engaged."""
    prog = {"reel": 1, "fps": 30, "size": [320, 180],
            "items": [{"clip": "a.mp4", "in": 0, "out": 3}],
            "audio": [{"src": "voice.wav", "kind": "voice", "at": 0}],
            "music": {"src": "music.wav", "duck": True}}
    args = reel.compile_program(prog, "out.mp4")
    graph = args[args.index("-filter_complex") + 1]
    assert "sidechaincompress" in graph and "[vo_free0]" in graph
    prog["audio"][0]["kind"] = "whoosh"
    args = reel.compile_program(prog, "out.mp4")
    assert "sidechaincompress" not in args[args.index("-filter_complex") + 1]


def test_media_made_by_video_voice_is_treated_as_voice(tmp_path, monkeypatch):
    from backend.workspace import board_tools as bt
    from backend.workspace import video_tools as vt

    monkeypatch.setattr(vt, "media_index", lambda _ctx: {"media:v": {"tool": "video_voice"}})
    prog = {"reel": 1, "fps": 30, "size": [320, 180],
            "items": [{"clip": "media:a", "in": 0, "out": 2}],
            "layers": [], "overlays": [], "subtitles": [],
            "audio": [{"src": "media:v", "at": 0}]}
    ctx = bt.BoardToolContext(project_id="shop", turn_id="t-voice")
    resolved = vt._resolved(ctx, prog, render=False, tmp=tmp_path, stills=[], graphics=[])
    assert resolved["audio"][0]["kind"] == "voice"
    assert "kind" in vt.AUDIO_KEYS
