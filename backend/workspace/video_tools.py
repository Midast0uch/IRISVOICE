"""The agent's media tools for the board (workspace hub T5.1/T5.6, D14, D26, D27).

Small steps the agent combines itself - nothing here plans a video or picks a style:

  board_view    a picture of the real board (the stage), to look at it
  board_film    film the real board while stage moves run (fly, zoom, step inside, pointer...)
  video_graphic film any HTML/CSS/JS animation the agent writes (motion graphics, with alpha)
  video_text    animated text in a preset style (headline, kinetic, typewriter, counter, lower...)
  video_card    a full-frame title / feature / end card in the IRIS look
  video_voice   a voice-over line in IRIS's voice
  video_music   a music bed (ambient, pulse, cinematic, bright)
  video_sound   a sound effect (whoosh, riser, impact, tick, chime, swipe)
  video_import  a user's own image, video or audio file into the board's media
  video_edit    the video PLATE: its edit program (IRIS Reel), one edit per call, each a version
  video_export  render the plate's program to an MP4 for the user, checked
  video_inspect duration, streams, loudness, black spans and frames of a clip or export

Media made by these tools is stored in the board's blob store and named
`media:<sha256>`; the program refers to media by that name, so a video plate is
plain JSON the user can read, undo and version like any other plate.
"""
from __future__ import annotations

import asyncio
import copy
import json
import logging
import mimetypes
import os
import re
import subprocess
import tempfile
import threading
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

from backend.workspace import board_tools as bt
from backend.workspace import placement
from backend.workspace.board_service import BoardError, get_board_service
from backend.workspace.media import ffmpeg as ff

logger = logging.getLogger(__name__)

CARD_STYLES = ("title", "feature", "end")
FILM_MAX_S = 60.0
VOICE_MAX_CHARS = 600
PROGRAM_ITEMS_MAX = 80
OVERLAYS_MAX = 80
SIZES = {"landscape": [1920, 1080], "vertical": [1080, 1920], "square": [1080, 1080], "4k": [3840, 2160]}
# Also a list written as text ("[1080, 1350]") or as a Python/JSON value: B17 (2026-12-08)
# sent size as the text "[1080, 1350]" and image_edit refused it three times.
_WH_RE = re.compile(r"^\s*[\[\('\"{]?\s*(\d{3,4})\s*[x×*, ]\s*(\d{3,4})\s*[\]\)'\"}]?\s*$", re.I)


def parse_wh(value) -> Optional[List[int]]:
    """A size written as text or a pair - "1920x1080", "1080 x 1920", "1920*1080",
    "[1080, 1350]", [1080, 1350] - as [w, h] (even, 256..4096), else None. B6 (2026-12-07):
    a blueprint said 1920x1080, image_edit refused the text, and the step repeated the same
    refused call until the loop guard closed it."""
    m = _WH_RE.match(str(value or ""))
    if not m:
        return None
    w, h = int(m.group(1)), int(m.group(2))
    if not (256 <= w <= 4096 and 256 <= h <= 4096):
        return None
    return [w - w % 2, h - h % 2]


def _size_of(value) -> Optional[List[int]]:
    """A named size (landscape, vertical, square, 4k) or a WxH text."""
    got = SIZES.get(str(value or "landscape"))
    return list(got) if got else parse_wh(value)
ITEM_KEYS = ("in", "out", "still", "freeze", "speed", "reverse", "motion", "color", "transition", "caption",
             "voice", "voice_at", "effects", "look")
OVERLAY_KEYS = ("attach", "clip", "at", "in", "out", "still", "x", "y", "w", "h", "keys", "opacity", "fade_in", "fade_out")
AUDIO_KEYS = ("src", "at", "in", "out", "gain_db", "fade_in", "fade_out", "fx", "kind")


def _err(msg: str, **extra: Any) -> Dict[str, Any]:
    return {"ok": False, "error": msg, **extra}


def _work_dir() -> Path:
    d = Path(tempfile.gettempdir()) / "iris_media"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _tmp(prefix: str, ext: str) -> Path:
    """A unique work file. A5 (2026-12-07): eleven parallel video_text calls built names from
    the millisecond clock; two shared a file and one lost it (FileNotFoundError)."""
    import uuid

    return _work_dir() / f"{prefix}_{int(time.time() * 1000)}_{uuid.uuid4().hex[:8]}{ext}"


_GRAPHIC_CACHE_DIR: Optional[Path] = None


def _graphic_cache() -> Path:
    global _GRAPHIC_CACHE_DIR
    if _GRAPHIC_CACHE_DIR is None:
        _GRAPHIC_CACHE_DIR = _work_dir() / "graphics_cache"
        _GRAPHIC_CACHE_DIR.mkdir(parents=True, exist_ok=True)
    return _GRAPHIC_CACHE_DIR


def _graphic_key(html: str, seconds: float, fps: int) -> str:
    import hashlib

    return hashlib.sha1(f"{fps}|{seconds:.3f}|{html}".encode("utf-8", "replace")).hexdigest()[:24]


def _cached_graphic(html: str, seconds: float, fps: int) -> Optional[str]:
    """A rendered graphic from an earlier call (same html, length and fps), or None.
    2026-12-09: a preview resolves the same captions and layers on every call."""
    p = _graphic_cache() / f"{_graphic_key(html, seconds, fps)}.mov"
    return str(p) if p.is_file() and p.stat().st_size > 0 else None


def _keep_graphics(graphics: list, fps: int) -> None:
    import shutil

    added = False
    for g in graphics:
        try:
            src = Path(str(g.get("out") or ""))
            if not src.is_file():
                continue
            dest = _graphic_cache() / f"{_graphic_key(str(g.get('html') or ''), float(g.get('seconds') or 1), fps)}.mov"
            if not dest.exists():
                shutil.copyfile(str(src), str(dest))
                added = True
        except (OSError, ValueError) as exc:      # a cache miss is never a failure
            logger.debug("[video] graphic cache write failed: %s", exc)
    if added:
        _prune_graphics_cache()


def _prune_graphics_cache(max_files: int = 500) -> None:
    """Keep the cache bounded (a cache is never unbounded): the newest max_files stay."""
    try:
        files = sorted(_graphic_cache().iterdir(), key=lambda p: p.stat().st_mtime, reverse=True)
        for p in files[max_files:]:
            p.unlink(missing_ok=True)
    except OSError as exc:
        logger.debug("[video] graphic cache prune failed: %s", exc)


def _render_graphics(graphics: list, size, fps: int) -> None:
    if not graphics:
        return
    from backend.workspace.media import scenes

    _run_async(scenes.render_graphics(graphics, size=size, fps=fps))
    _keep_graphics(graphics, fps)


_INDEX_LOCK = threading.Lock()


def _board_content(ctx) -> Dict[str, Any]:
    """What the board held when it was filmed or pictured: content plates by kind (plan beads
    and media plates are not content to show), and the empty regions (the critic reads it)."""
    try:
        objs = [o for o in get_board_service().read(ctx.project_id)["objects"]
                if not (o.get("layout") or {}).get("parked")]
        kinds: Dict[str, int] = {}
        for o in objs:
            if o["kind"] in ("task", "audio") or str(o.get("id", "")).endswith(("-export", "-draft", "-render")):
                continue
            kinds[o["kind"]] = kinds.get(o["kind"], 0) + 1
        regions = {placement.region_of(k) for k in kinds}
        return {"content_plates": sum(kinds.values()), "kinds": kinds,
                "empty_regions": sorted({"build", "make", "media", "run"} - regions)}
    except Exception as exc:  # noqa: BLE001 - the index is a hint, never a failure
        logger.debug("[video] board content read failed: %s", exc)
        return {}


THIN_BOARD = 4   # fewer content plates than this: a picture or film shows mostly empty field


def _board_says(res: Dict[str, Any], content: Dict[str, Any]) -> Dict[str, Any]:
    """A picture or film says what the board held (promo gate A13, 2026-12-07: board_view
    never said the board was empty, and a step spent six minutes making distinct stills of
    empty field). The result carries the content count; a thin board adds a warning."""
    if not content:
        return res
    res["board"] = {"content_plates": content.get("content_plates", 0), "kinds": content.get("kinds", {}),
                    "empty_regions": content.get("empty_regions", [])}
    n = int(content.get("content_plates", 0) or 0)
    if n < THIN_BOARD:
        warn = (f"the board holds {n} content plate(s) (empty regions: {content.get('empty_regions', [])}): "
                "this shows mostly empty field. Stage real content first (board_add documents, code, "
                "diagrams, pages, images, tasks), then film it")
        res["warning_board"] = warn
    return res


def media_index(ctx) -> Dict[str, Dict[str, Any]]:
    """media:<name> -> {tool, ...} for what this board's tools made (blobs/media_index.jsonl)."""
    f = get_board_service().blob_path(ctx.project_id, "0" * 64).parent / "media_index.jsonl"
    out: Dict[str, Dict[str, Any]] = {}
    try:
        with f.open(encoding="utf-8") as records:
            for ln in records:
                try:
                    rec = json.loads(ln)
                    key = rec["media"]
                    if not isinstance(key, str):
                        continue
                    prior = out.get(key, {})
                    origins = prior.get("plate_origins", [])
                    source = rec.get("scene") or rec.get("design") or rec.get("page")
                    version = rec.get("scene_version") or rec.get("from_version") or rec.get("page_version")
                    if isinstance(source, str) and type(version) is int and version > 0:
                        origin = (source, version)
                        if origin not in origins and len(origins) < 2:
                            origins.append(origin)  # two distinct origins suffice to establish ambiguity
                    if origins:
                        rec["plate_origins"] = origins
                    variants = prior.get("source_revisions", {})
                    src = rec.get("source")
                    if isinstance(src, dict) and isinstance(src.get("sha256"), str):
                        variants[src["sha256"]] = {k: rec.get(k) for k in
                                                   ("size", "fps", "seconds", "alpha", "mime")}
                        if rec.get("code_plate"):
                            variants[src["sha256"]].update(code_plate=rec["code_plate"],
                                                           code_version=rec.get("code_version"))
                            if rec.get("camera"):
                                variants[src["sha256"]]["camera"] = rec["camera"]
                    if variants:
                        rec["source_revisions"] = variants
                    out[key] = rec
                except (ValueError, KeyError, TypeError):
                    continue
    except OSError:
        pass
    return out


def _index(ctx, media: str, origin: Optional[str], extra: Optional[Dict[str, Any]] = None) -> bool:
    if not origin:
        return False
    try:
        f = get_board_service().blob_path(ctx.project_id, "0" * 64).parent / "media_index.jsonl"
        f.parent.mkdir(parents=True, exist_ok=True)
        rec = {"media": media, "tool": origin, "turn_id": ctx.turn_id, "at": time.time(), **(extra or {})}
        from backend.workspace.board_service import board_part
        part = board_part.get()
        if part and ctx.turn_id == part[0]:
            rec.update(step=part[1], part=part[2])
        with _INDEX_LOCK, open(f, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(rec) + "\n")
        return True
    except OSError as exc:
        logger.warning("[video] project=%s media index write failed: %s", ctx.project_id, exc)
        return False


def _store(ctx: bt.BoardToolContext, path: Path, mime: str, save_as: Any = None,
           origin: Optional[str] = None, extra: Optional[Dict[str, Any]] = None,
           *, exclusive: bool = False) -> Dict[str, Any]:
    """Keep a made file in the board's blob store; return its media name, and - in a
    project with a folder - a copy at <project>/iris-media/<name> ("file").

    Measured 2026-12-07 (promo gate A3, IRIS's own spoken brief): "nothing ever got
    saved into the assets folder, so there was no footage" - the agent works in files
    and its checks look for files; a media: name alone was invisible to them."""
    data = path.read_bytes()
    blob = get_board_service().put_blob(ctx.project_id, data, mime)
    out: Dict[str, Any] = {"media": _mname(blob['sha256']), "bytes": blob["bytes"]}
    indexed = _index(ctx, out["media"], origin, {**(extra or {}), **({"save_as": str(save_as)[:80]} if save_as else {})})
    if indexed and origin == "scene_render" and extra and extra.get("scene"):
        out["output_ref"] = f"{extra['scene']}@v{extra['scene_version']}#render:{out['media'][6:]}"
    if indexed and origin == "video_graphic" and extra and extra.get("code_plate"):
        out["output_ref"] = f"{bt._addr(extra['code_plate'])}@v{extra['code_version']}#graphic:{out['media'][6:]}"
    if ctx.project_root and Path(ctx.project_root).is_dir():
        try:
            dest = _save_path(ctx, save_as or Path("iris-media") / path.name)
            dest.parent.mkdir(parents=True, exist_ok=True)
            with dest.open("xb" if exclusive else "wb") as f:
                f.write(data)
            out["file"] = str(dest)
        except (OSError, BoardError) as exc:
            out["save_error"] = str(exc)
            logger.warning("[video] project copy failed project=%s: %s", ctx.project_id, exc)
    try:
        path.unlink()
    except OSError:
        pass
    return out


MEDIA_NAME_LEN = 16


def _mname(sha: str) -> str:
    """A media name short enough to survive result digests. A9 (2026-12-07): the 64-char
    hash came back as "media:3d051f…6f144c" and the edit could not name the clip."""
    return f"media:{sha[:MEDIA_NAME_LEN]}"


def _save_path(ctx: bt.BoardToolContext, save_as: Any) -> Path:
    """`save_as` -> a path inside the project folder (never outside it)."""
    root = Path(ctx.project_root).resolve()
    p = Path(str(save_as))
    p = (p if p.is_absolute() else root / p).resolve()
    if root != p and root not in p.parents:
        raise BoardError(f"save_as must be inside the project folder ({root})")
    return p


def _media_path(ctx: bt.BoardToolContext, ref: str) -> Path:
    """A media: name, or a file path (absolute, or in the project folder) - a path is
    stored in the board's media on first use. Run A5 (2026-12-07): the agent passed
    'assets/music.mp3' to video_beats and was refused."""
    ref = str(ref or "").strip()
    if ref.startswith("obj:"):
        # A plate reference (D40): pinned board data, never a file path.
        from backend.workspace import plateref
        return plateref.resolve(ctx, ref)
    if ref.startswith("media:"):
        key = ref[6:].strip().lower()
        if not re.fullmatch(r"[0-9a-f]{8,64}", key):
            raise BoardError(f"{ref!r} is not a media name (media:<16 hex>)")
        if len(key) == 64:
            p = get_board_service().blob_path(ctx.project_id, key)
            if p.exists():
                return p
        d = get_board_service().blob_path(ctx.project_id, "0" * 64).parent
        hits = [h for h in (d.glob(f"{key}*") if d.is_dir() else []) if not h.name.endswith(".tmp")]
        if len(hits) == 1:
            return hits[0]
        if len(hits) > 1:
            raise BoardError(f"{ref} names {len(hits)} files; give more of the name")
        raise BoardError(f"no media {ref} on this board")
    p = bt.import_path(ref, ctx.project_root) if ref else Path()
    if ref and p.is_file():
        if p.stat().st_size > 2 * 1024 ** 3:
            raise BoardError("files over 2 GB are not used")
        blob = get_board_service().put_blob(ctx.project_id, p.read_bytes(),
                                            mimetypes.guess_type(str(p))[0] or "application/octet-stream")
        return get_board_service().blob_path(ctx.project_id, blob["sha256"])
    raise BoardError(f"{ref!r} is not a media: name or a file that exists")


def _stage_arg(arg: Any, ctx: bt.BoardToolContext) -> Any:
    """Addresses from board_read -> the ids the stage takes."""
    def one(a: Any) -> Any:
        if isinstance(a, str):
            if a.startswith("obj:"):
                return bt._oid(a, ctx)
            for pre in ("thread:", "region:"):
                if a.startswith(pre):
                    return a[len(pre):]
        return a
    if isinstance(arg, dict):
        return {k: one(v) if k in ("target", "to") else v for k, v in arg.items()}
    return [one(a) for a in arg] if isinstance(arg, list) else one(arg)


_CLOSE_MOVES = ("inside", "fill", "frame", "reveal", "select", "zoom", "click")


def _shown(steps: List[Dict[str, Any]], ctx: bt.BoardToolContext) -> Dict[str, Any]:
    """What a take shows UP CLOSE: the plates its moves step into, fill, frame, reveal,
    select, zoom to or click (owner 2026-12-08: show each key feature on its own). The
    critic counts distinct features across the cut from this."""
    ids: List[str] = []
    for st in steps:
        if st.get("do") not in _CLOSE_MOVES:
            continue
        args = st.get("arg") if isinstance(st.get("arg"), list) else [st.get("arg")]
        ids += [a for a in args if isinstance(a, str) and a]
    if not ids:
        return {}
    try:
        objs = {o["id"]: o for o in get_board_service().read(ctx.project_id)["objects"]}
    except Exception as exc:  # noqa: BLE001 - the index is a hint, never a failure
        logger.debug("[video] shown plates read failed: %s", exc)
        return {}
    kinds = sorted({str(objs[i]["kind"]) for i in ids if i in objs})
    return {"shows": kinds, "shows_plates": [bt._addr(i) for i in dict.fromkeys(ids) if i in objs][:12]}


_DO_KEYS = ("do", "move", "action", "type", "name", "op", "verb")
# the words a model reaches for -> the stage's own moves (run A5, 2026-12-07: reset,
# focus, open, hover were refused one by one while the agent guessed)
_MOVE_ALIASES = {
    "reset": "fit", "overview": "fit", "home": "fit", "all": "fit", "zoom_to_fit": "fit", "fit_all": "fit",
    "focus": "reveal", "goto": "reveal", "go_to": "reveal", "show": "reveal", "center": "reveal", "fly": "reveal",
    "flyto": "reveal", "fly_to": "reveal", "zoom_to": "reveal",
    "open": "inside", "enter": "inside", "step_in": "inside", "expand": "fill", "fullscreen": "fill",
    "maximize": "fill", "exit": "out", "close": "out", "back": "out", "step_out": "out", "leave": "out",
    "hover": "pointer", "cursor": "pointer", "move_pointer": "pointer", "point": "pointer", "tap": "click",
    "press": "click", "sleep": "wait", "pause": "wait", "hold": "wait", "say": "narrate", "caption": "narrate",
    "speed": "pace", "highlight": "select", "comment": "thread", "deselect": "clear", "zoomto": "zoom",
}
_ARG_KEYS = ("arg", "args", "target", "value", "to", "id", "object_id", "object", "region", "plate",
             "ids", "text", "scale", "zoom", "k", "speed", "on")


def _norm_moves(raw: Any, spacing: float = 2.0) -> List[Dict[str, Any]]:
    """Stage moves in the shapes a model writes -> [{at, do, arg}].

    Measured 2026-12-07 (promo gate run A3): the model sent moves as strings and as
    dicts keyed `move`/`action`; three refusals in a row then locked board_film for
    the whole turn (the tool budget). Accepted now: {"at", "do", "arg"} and its key
    aliases, "fit", "zoom:0.4", "inside obj:x", [at, do, arg]. A move with no time
    gets one `spacing` s after the previous."""
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except ValueError:
            raw = [m for m in re.split(r"[;\n]+", raw) if m.strip()]
    if isinstance(raw, dict):
        raw = [raw]
    out: List[Dict[str, Any]] = []
    t = 0.0
    for m in raw or []:
        at, do, arg = None, None, None
        if isinstance(m, str):
            parts = re.split(r"[:=\s]+", m.strip(), maxsplit=1)
            do, arg = parts[0], (parts[1] if len(parts) > 1 else None)
        elif isinstance(m, (list, tuple)) and m:
            if isinstance(m[0], (int, float)):
                at, do, arg = float(m[0]), (m[1] if len(m) > 1 else None), (m[2] if len(m) > 2 else None)
            else:
                do, arg = m[0], (m[1] if len(m) > 1 else None)
        elif isinstance(m, dict):
            at = m.get("at", m.get("t", m.get("time", m.get("start"))))
            do = next((m[k] for k in _DO_KEYS if m.get(k)), None)
            arg = next((m[k] for k in _ARG_KEYS if k in m and m[k] is not None), None)
        if isinstance(arg, str):
            a = arg.strip()
            if re.fullmatch(r"-?\d+(\.\d+)?", a):
                arg = float(a)
            elif a.lower() in ("true", "false"):
                arg = a.lower() == "true"
        at = float(at) if at is not None else (t + spacing if out else 0.0)
        name = str(do or "").strip()
        key = name.lower().replace("-", "_").replace(" ", "_")
        if key in ("zoom_in", "zoomin"):
            name, arg = "zoom", arg if isinstance(arg, (int, float)) else 1.15
        elif key in ("zoom_out", "zoomout"):
            name, arg = "zoom", arg if isinstance(arg, (int, float)) else 0.45
        else:
            # A thread id opens an existing comment. A structured request creates one.
            name = "comment" if key == "comment" and isinstance(arg, dict) else _MOVE_ALIASES.get(key, name)
        out.append({"at": at, "do": name, "arg": arg})
        t = at
    return out


# At most two headless renders at once (Chromium is ~150-300 MB each; A5 ran eleven in
# parallel, every one took 61 s, and one screenshot failed under the load).
_RENDER_SLOTS = threading.BoundedSemaphore(int(os.environ.get("IRIS_MEDIA_RENDERS", "2")))


def _run_async(coro) -> Any:
    with _RENDER_SLOTS:
        return asyncio.run(coro)


# ── look and film ──────────────────────────────────────────────────────────

def board_view(params: Dict[str, Any], ctx: bt.BoardToolContext) -> Dict[str, Any]:
    """A PNG of the real board, after optional stage moves (REQ-22 AC5)."""
    from backend.workspace.media import capture

    # one picture (moves, save_as) or several in ONE call: shots = [{name, moves, save_as}].
    # A8 (2026-12-07): ten pictures took ten calls plus copies; the step hit its 12-call limit
    # three times and the turn gave up before the edit.
    shots = params.get("shots")
    if not shots:
        shots = [{"name": "view", "moves": params.get("moves"), "save_as": params.get("save_as")}]
    if not isinstance(shots, list) or len(shots) > 24:
        return _err("shots is a list of at most 24 {name, moves, save_as}")
    plan = []
    for i, sh in enumerate(shots):
        sh = sh if isinstance(sh, dict) else {"moves": sh}
        mv = _norm_moves(sh.get("moves"))
        bad = [m["do"] for m in mv if m["do"] not in capture.STAGE_ACTIONS | {"wait"}]
        if bad:
            return _err(f"shot {i}: unknown stage moves {bad}; one of {sorted(capture.STAGE_ACTIONS | {'wait'})}")
        name = re.sub(r"[^A-Za-z0-9_-]+", "_", str(sh.get("name") or f"view{i + 1}"))[:40]
        plan.append((name, mv, sh.get("save_as"), _tmp(f"view_{name}", ".png")))
    size = tuple(params.get("size") or (1920, 1080)) if isinstance(params.get("size"), list) else (1920, 1080)

    targets = []

    async def shoot(stage):
        for _, mv, _, out in plan:
            await stage.act("clear")
            await stage.act("out")
            await stage.act("fit")
            for m in mv:
                await stage.act(m["do"], _stage_arg(m["arg"], ctx))
            await asyncio.sleep(1.6)
            # The same viewport coordinates used by board_film, measured after the camera settles.
            targets.append(await stage.page.evaluate("() => window.__irisStage.targets([], true)"))
            await stage.screenshot(str(out))

    if capture.recording_active():
        return _err("a board_record recording holds the stage: stop it first (board_record action=stop)")
    capture.run_stage(ctx.project_id, shoot, size=size)
    pictures = []
    board_now = _board_content(ctx)
    for (name, _, save_as, out), boxes in zip(plan, targets, strict=True):
        keep = _work_dir() / f"board_{ctx.project_id}_{name}_{int(time.time())}.png"
        keep.write_bytes(out.read_bytes())
        pictures.append({"name": name, "image_path": str(keep), "targets": boxes,
                         **_store(ctx, out, "image/png", save_as, "board_view", board_now)})
    if len(pictures) == 1:
        return _board_says({"ok": True, **pictures[0],
                            "note": "Real board. targets lists up to 16 visible plates with [left,top,right,bottom] "
                                    "as fractions of this frame. box includes chrome. mediaBox is the largest "
                                    "visible image, video or canvas element when present."},
                           board_now)
    return _board_says({"ok": True, "pictures": pictures}, board_now)


def board_record(params: Dict[str, Any], ctx: bt.BoardToolContext) -> Dict[str, Any]:
    """Film the live board WHILE IRIS works on it: start, do the work, stop -> a clip."""
    from backend.workspace.media import capture

    action = str(params.get("action") or "")
    try:
        if action == "start":
            out = _tmp("record", ".mp4")
            size = SIZES.get(str(params.get("size") or "landscape"), SIZES["landscape"])
            capture.record_start(ctx.project_id, str(out), pace=params.get("pace"),
                                 chrome=bool(params.get("chrome", True)), size=tuple(size))
            return {"ok": True, "recording": True, "max_seconds": capture.RECORD_MAX_S,
                    "next": "do the board work now (board_add, board_layout ...); then board_record action=stop"}
        if action == "stop":
            info = capture.record_stop()
            out = Path(info["path"])
            board_now = _board_content(ctx)
            stored = _store(ctx, out, "video/mp4", params.get("save_as"), "board_record", board_now)
            return _board_says({"ok": True, **stored, "seconds": round(float(info.get("seconds", 0)), 2),
                                "paint_fps": info.get("paint_fps")}, board_now)
    except capture.StageError as exc:
        return _err(str(exc))
    return _err("action is start or stop")


def board_film(params: Dict[str, Any], ctx: bt.BoardToolContext) -> Dict[str, Any]:
    """Film the real board for `seconds` while the moves run at their times."""
    from backend.workspace.media import capture, lints

    seconds = float(params.get("seconds") or 0)
    if not 1.0 <= seconds <= FILM_MAX_S:
        return _err(f"seconds must be 1..{FILM_MAX_S:.0f}")
    moves = _norm_moves(params.get("moves"))
    bad = [m["do"] for m in moves if m["do"] not in capture.STAGE_ACTIONS | {"wait"}]
    if bad:
        return _err(f"unknown stage moves {bad}; one of {sorted(capture.STAGE_ACTIONS | {'wait'})}. "
                    'Example: [{"at": 0, "do": "region", "arg": "build"}, {"at": 2, "do": "inside", "arg": "obj:..."}]')
    steps = [{"at": m["at"], "do": m["do"], "arg": _stage_arg(m["arg"], ctx)} for m in moves]
    late = [s["at"] for s in steps if s["at"] >= seconds]
    if late:
        return _err(f"moves at {late} s start after the clip ends ({seconds} s)")
    size = SIZES.get(str(params.get("size") or "landscape"), SIZES["landscape"])
    out = _tmp("film", ".mp4")

    async def film(stage):
        await stage.prepare(params.get("start") or "fit", params.get("pace"), bool(params.get("chrome", True)))
        targets = params.get("targets") or []
        if not isinstance(targets, list) or len(targets) > 16 or not all(isinstance(t, str) for t in targets):
            raise BoardError("targets: up to 16 plate ids")
        return await stage.record(steps, seconds, str(out), targets=_stage_arg(targets, ctx))

    if capture.recording_active():
        return _err("a board_record recording holds the stage: stop it first (board_record action=stop)")
    info = capture.run_stage(ctx.project_id, film, size=tuple(size))
    black = ff.black_spans(str(out), 0.8)
    board_now = _board_content(ctx)
    stored = _store(ctx, out, "video/mp4", params.get("save_as"), "board_film",
                    {**board_now, **_shown(steps, ctx), "ui_px": info.get("ui_px"),
                     "track_space": "viewport", "size": list(size), "actions": info.get("actions", []),
                     "tracks": info.get("tracks") or []})
    res = _board_says({"ok": True, **stored, "seconds": round(seconds, 2), "paint_fps": info["paint_fps"],
                       **({"ui_px": info["ui_px"]} if info.get("ui_px") else {}),
                       "track_space": "viewport", "actions": info.get("actions", []),
                       "tracks": info.get("tracks") or []}, board_now)
    if info.get("tracks"):
        res["tracking_note"] = ("tracks: [{t, targets: [{id, box]}] - each plate's real [x0,y0,x1,y1] "
                                "relative to the full captured frame including chrome. Clipped edges can "
                                "extend outside 0..1. Use them for SVG callouts and traces")
    if black:
        res["warning"] = f"black picture at {black}: the board may not have painted; film again"
    if info["paint_fps"] < 12:
        res["note"] = f"the board painted {info['paint_fps']} frames/s: motion may look stepped; use speed or slower moves"
    if (info.get("ui_px") or {}).get("p50") and info["ui_px"]["p50"] < lints.UI_PX_MIN:
        res["note"] = (f"the plate type is {info['ui_px']['p50']} px on screen through this take: too small to read. "
                       "Step inside a plate or fill it (inside / fill / zoom) for the close shots; film the "
                       "wide field only to establish the space")
    return res


# ── make media ─────────────────────────────────────────────────────────────

def _blank_sheet(sheet: str) -> Optional[str]:
    """Why an opaque film is empty, or None. iris-569: two films of one flat white reached the board, and only a
    vision model's word stopped them."""
    try:
        from PIL import Image

        with Image.open(sheet) as im:
            if all(hi - lo < 8 for lo, hi in im.convert("RGB").getextrema()):
                return ("every frame is one flat colour: window.render(t) drew nothing that shows. Draw into "
                        "iris.layer('Name').getContext('2d') over the whole of iris.width x iris.height")
    except OSError as exc:
        logger.warning("[video] blank check failed sheet=%s: %s", sheet, exc)
    return None


def _still_stretch(sheet: str, seconds: float, n: int, cols: int) -> str:
    """Find a sustained hold in the existing sheet. A changing caption can hide a static set."""
    from PIL import Image, ImageChops, ImageStat

    try:
        with Image.open(sheet) as im:
            tiles = im.convert("L").resize((80 * cols, 45 * (n // cols)))
    except OSError as exc:
        logger.warning("[video] motion check failed sheet=%s: %s", sheet, exc)
        return ""
    start = 0
    longest = (0, 0)
    for i in range(n):
        x, y = i % cols * 80, i // cols * 45
        frame = tiles.crop((x, y, x + 80, y + 45))
        if i:
            # iris-583: median luma change 0-1/255 for four intervals, even as type appeared.
            diff = ImageChops.difference(previous, frame)
            if ImageStat.Stat(diff).median[0] > 1 or sum(diff.histogram()[12:]) > 80 * 45 / 4:
                start = i
            if i - start > longest[1] - longest[0]:
                longest = start, i
        previous = frame
    a, b = ((i + .5) * seconds / n for i in longest)
    if b - a > 4:
        return (f"Almost no movement from {a:.1f} to {b:.1f} s. Move the subject or camera through that "
                "stretch while keeping words readable.")
    return ""


def program_pictures(ctx: bt.BoardToolContext, source: str) -> Dict[str, str]:
    """{reference: data URL} for every picture plate a drawing program names with iris.picture."""
    import base64
    from backend.workspace.media import imagecomp

    refs = imagecomp.program_pictures(source)
    if len(refs) > imagecomp.PICTURES_MAX:
        raise BoardError(f"a program draws at most {imagecomp.PICTURES_MAX} pictures (it names {len(refs)})")
    found = {}
    for ref in refs:
        data = _media_path(ctx, ref).read_bytes()
        mime = ("image/png" if data[:4] == b"\x89PNG" else "image/jpeg" if data[:2] == b"\xff\xd8"
                else "image/webp" if data[8:12] == b"WEBP" else "image/gif" if data[:4] == b"GIF8"
                else "image/svg+xml" if b"<svg" in data[:2000] else "")
        if not mime:
            raise BoardError(f"iris.picture: {ref} is not a picture")
        if mime == "image/png" and len(data) > 1_500_000:      # a 4K set: a tenth of the page, no visible loss
            import io

            from PIL import Image

            with Image.open(io.BytesIO(data)) as im:
                if im.mode == "RGB" or im.convert("RGBA").getchannel("A").getextrema()[0] == 255:
                    small = io.BytesIO()
                    im.convert("RGB").save(small, "JPEG", quality=93, subsampling=0)
                    data, mime = small.getvalue(), "image/jpeg"
        found[ref] = f"data:{mime};base64," + base64.b64encode(data).decode("ascii")
    return found


def program_clips(ctx: bt.BoardToolContext, source: str) -> Dict[str, Any]:
    """{reference: {fps, frames: [data URL]}} for every video plate a drawing program names with iris.clip."""
    import base64
    from backend.workspace.media import imagecomp as ic

    refs = ic.program_clips(source)
    if len(refs) > ic.CLIPS_MAX:
        raise BoardError(f"a program draws at most {ic.CLIPS_MAX} clips (it names {len(refs)})")
    found = {}
    for ref in refs:
        with tempfile.TemporaryDirectory(prefix="iris_clip_") as tmp:
            run = subprocess.run(
                [ff.ffmpeg_bin(), "-hide_banner", "-loglevel", "error", "-t", str(ic.CLIP_MAX_S), "-i",
                 str(_media_path(ctx, ref)), "-vf", f"fps={ic.CLIP_FPS},scale='min({ic.CLIP_W},iw)':-2", "-q:v", "4",
                 str(Path(tmp) / "%04d.jpg")], capture_output=True, timeout=120)
            frames = [p.read_bytes() for p in sorted(Path(tmp).glob("*.jpg"))]
        if not frames:
            raise BoardError(f"iris.clip: {ref} is not a video ({run.stderr.decode('utf-8', 'replace')[:160]})")
        found[ref] = {"fps": ic.CLIP_FPS, "frames": ["data:image/jpeg;base64," + base64.b64encode(f).decode("ascii")
                                                     for f in frames]}
    return found


def video_graphic(params: Dict[str, Any], ctx: bt.BoardToolContext) -> Dict[str, Any]:
    """Film any self-contained HTML animation (CSS animations or window.render(t))."""
    from backend.workspace.media import scenes

    htm = str(params.get("html") or "")
    code_id = params.get("object_id")
    if code_id:
        from backend.workspace.media import imagecomp
        if htm:
            return _err("Choose either a JavaScript code plate or HTML")
        code_id = bt._oid(code_id, ctx)
        board = get_board_service().read(ctx.project_id)
        obj = next((o for o in board["objects"] if o["id"] == code_id and o["kind"] == "code"), None)
        if not obj:
            return _err("Provide a JavaScript code plate with window.render(t)")
        js = bt._text_head(ctx, board["heads"][code_id])
        if not js:
            return _err("The JavaScript code plate is empty")
        try:
            htm = imagecomp.code_page(js, program_pictures(ctx, js), program_clips(ctx, js))
        except BoardError as exc:
            return _err(str(exc))
    if "<" not in htm:
        return _err("html is required: a full page whose CSS animations (or window.render(t)) draw the graphic")
    seconds = max(0.2, min(float(params.get("seconds") or 4),
                           scenes.PROGRAM_MAX_S if code_id else scenes.GRAPHIC_MAX_S))
    transparent = bool(params.get("transparent", True))
    size = _size_of(params.get("size"))
    if size is None:
        return _err("Choose landscape, vertical, square, 4k or a frame size such as 1440x1024 (256..4096).")
    out = _tmp("graphic", ".mov" if transparent else ".mp4")
    mime = "video/quicktime" if transparent else "video/mp4"
    requested = Path(str(params.get("save_as") or Path("iris-media") / out.name))
    if requested.name in ("", ".."):
        return _err("save_as requires a file name")
    movie = requested.with_suffix(out.suffix)
    source = requested if requested.suffix.lower() in (".html", ".htm") else requested.with_suffix(".html")
    data = htm.encode("utf-8")
    try:
        blob = get_board_service().put_blob(ctx.project_id, data, "text/html")
        meta = {"source": blob, "mime": mime, "seconds": seconds, "alpha": transparent,
                "size": list(size), "fps": 30}
        if code_id:
            meta.update(code_plate=code_id, code_version=obj["head_version"])
        motion_notes = {}
        edge = _run_async(scenes.render_graphic(htm, seconds, str(out), size=tuple(size),
                                                fps=meta["fps"], transparent=transparent, code_plate=bool(code_id),
                                                motion_review=motion_notes))
        n, cols = (20, 4) if seconds > 20 else (9, 3)
        sheet, _ = _contact_sheet(out, seconds, n=n, cols=cols)
        blank = _blank_sheet(sheet) if sheet and not transparent else None
        if blank:
            return _err(blank)
        motion = _still_stretch(sheet, seconds, n, cols) if sheet and code_id and not transparent and seconds > 4 else ""
        if motion_notes.get("warning"):
            motion = (motion_notes["warning"] + " " + motion).strip()
        if motion_notes.get("camera"):
            meta["camera"] = motion_notes["camera"]
        stored = _store(ctx, out, mime, str(movie), "video_graphic", meta, exclusive=movie != requested)
    finally:
        try:
            out.unlink(missing_ok=True)
        except OSError as exc:
            logger.warning("[video] graphic cleanup failed project=%s: %s", ctx.project_id, exc)
    if ctx.project_root and Path(ctx.project_root).is_dir():
        try:
            dest = _save_path(ctx, source)
            dest.parent.mkdir(parents=True, exist_ok=True)
            # A derived sibling may already be an independently authored file.
            try:
                with dest.open("xb") as f:
                    f.write(data)
            except FileExistsError:
                if dest.stat().st_size != len(data) or dest.read_bytes() != data:
                    raise BoardError(f"source already exists with different content: {dest}")
            stored["source_file"] = str(dest)
        except (OSError, BoardError) as exc:
            stored["source_save_error"] = str(exc)
    return {"ok": True, **stored, **meta, **({"contact_sheet": sheet} if sheet else {}),
            **({"motion_review": motion} if motion else {}), **({"text_review": edge} if edge else {}),
            "use": "video_edit op=overlay_add (alpha) or op=add (full frame)"}


def video_text(params: Dict[str, Any], ctx: bt.BoardToolContext) -> Dict[str, Any]:
    from backend.workspace.media import scenes

    text = str(params.get("text") or "").strip()
    style = str(params.get("style") or "headline")
    if not text:
        return _err("text is required")
    if style not in scenes.TEXT_STYLES:
        return _err(f"style is one of {list(scenes.TEXT_STYLES)}")
    anim = str(params.get("animation") or "rise")
    if anim not in scenes.TEXT_ANIMS:
        return _err(f"animation is one of {list(scenes.TEXT_ANIMS)}")
    seconds = float(params.get("seconds") or 4)
    htm = scenes.text_html(text, style, sub=str(params.get("sub") or ""), kicker=str(params.get("kicker") or ""),
                           anim=anim, position=str(params.get("position") or "center"),
                           brand=str(params.get("accent") or scenes.brand_color()), seconds=seconds,
                           color=str(params.get("color") or "#f2f5ff"), size_px=params.get("size_px"))
    size = SIZES.get(str(params.get("size") or "landscape"), SIZES["landscape"])
    out = _tmp("text", ".mov")
    _run_async(scenes.render_graphic(htm, seconds, str(out), size=tuple(size), transparent=True))
    return {"ok": True, **_store(ctx, out, "video/quicktime", params.get("save_as"), "video_text"), "seconds": round(seconds, 2), "alpha": True,
            "use": "video_edit op=overlay_add with at = when it appears"}


def video_card(params: Dict[str, Any], ctx: bt.BoardToolContext) -> Dict[str, Any]:
    from backend.workspace.media import scenes

    style = str(params.get("style") or "feature")
    headline = str(params.get("headline") or "").strip()
    if style not in CARD_STYLES:
        return _err(f"style is one of {list(CARD_STYLES)}")
    if not headline:
        return _err("headline is required")
    seconds = max(1.5, min(float(params.get("seconds") or 4.0), scenes.CARD_MAX_S))
    out = _tmp("card", ".mp4")
    _run_async(scenes.render_cards([{"kind": style, "headline": headline, "sub": str(params.get("sub") or ""),
                                     "kicker": str(params.get("kicker") or ""), "seconds": seconds,
                                     "out": str(out)}], brand=str(params.get("accent") or scenes.brand_color())))
    return {"ok": True, **_store(ctx, out, "video/mp4", params.get("save_as"), "video_card"), "seconds": round(seconds, 2)}


def video_voice(params: Dict[str, Any], ctx: bt.BoardToolContext) -> Dict[str, Any]:
    from backend.workspace.media import reel

    text = " ".join(str(params.get("text") or "").split())
    if not text:
        return _err("text is required")
    if len(text) > VOICE_MAX_CHARS:
        return _err(f"one line at most {VOICE_MAX_CHARS} characters; split it")
    out = _tmp("voice", ".wav")
    secs = reel.synth_voice(text, str(out))
    if secs is None:
        return _err("IRIS's voice is off or not loaded (Settings > Voice); make the video without voice or try again")
    return {"ok": True, **_store(ctx, out, "audio/wav", params.get("save_as"), "video_voice"),
            "kind": "voice", "seconds": round(secs, 2)}


def video_music(params: Dict[str, Any], ctx: bt.BoardToolContext) -> Dict[str, Any]:
    from backend.workspace.media import reel

    seconds = float(params.get("seconds") or 0)
    if not 2 <= seconds <= 900:
        return _err("seconds must be 2..900 (the length of the video)")
    mood = str(params.get("mood") or "ambient")
    if mood not in reel.MUSIC_MOODS:
        return _err(f"mood is one of {list(reel.MUSIC_MOODS)}")
    out = _tmp("music", ".wav")
    reel.music_bed(seconds, str(out), mood, int(params.get("bpm") or 100))
    media_seconds = ff.probe(str(out))["duration"]
    return {"ok": True, **_store(ctx, out, "audio/wav", params.get("save_as"), "video_music"),
            "seconds": round(seconds, 2), "media_seconds": round(media_seconds, 3),
            "mood": mood, "note": "seconds is the requested cut length. The bed includes a tail."}


def video_sound(params: Dict[str, Any], ctx: bt.BoardToolContext) -> Dict[str, Any]:
    from backend.workspace.media import reel

    kind = str(params.get("kind") or "")
    if kind not in reel.SOUNDS:
        return _err(f"kind is one of {list(reel.SOUNDS)}")
    out = _tmp("sound", ".wav")
    reel.sound_effect(kind, str(out), params.get("seconds"))
    secs = ff.probe(str(out))["duration"]
    return {"ok": True, **_store(ctx, out, "audio/wav", params.get("save_as"), "video_sound"), "kind": kind, "seconds": round(secs, 2),
            "use": "video_edit op=audio_add with at = the moment it plays"}


def video_import(params: Dict[str, Any], ctx: bt.BoardToolContext) -> Dict[str, Any]:
    """A file of the user's into the board's media: from the project folder, Pictures, Videos,
    Music or IRIS_IMPORT_DIRS (board_tools.import_path); never any path on the machine."""
    raw = str(params.get("path") or "").strip()
    if not raw:
        return _err("path is required")
    try:
        p = bt.import_path(raw, ctx.project_root)
    except BoardError as exc:
        return _err(str(exc))
    if not p.is_file():
        return _err(f"no such file: {raw}")
    mime = mimetypes.guess_type(str(p))[0] or "application/octet-stream"
    if not mime.startswith(("image/", "video/", "audio/")):
        return _err(f"{p.name} is not an image, video or audio file")
    if p.stat().st_size > 2 * 1024 ** 3:
        return _err("files over 2 GB are not imported")
    info = ff.probe(str(p)) if not mime.startswith("image/") else {"duration": 0.0}
    svc = get_board_service()
    blob = svc.put_blob(ctx.project_id, p.read_bytes(), mime)
    kind = mime.split("/")[0]
    _index(ctx, _mname(blob['sha256']), "video_import", {"kind": kind, "name": p.name})
    out = {"ok": True, "media": _mname(blob['sha256']), "bytes": blob["bytes"], "kind": kind,
           "seconds": round(info["duration"], 2), "still": kind == "image"}
    if params.get("plate", True):
        # the file gets its own plate (an audio track, a source video, a picture) so the
        # user sees and plays what the video is made from
        board_kind = {"audio": "audio", "video": "video", "image": "image"}[kind]
        res = svc.upsert(ctx.project_id, kind=board_kind, title=str(params.get("title") or p.stem)[:60],
                         blob=dict(blob, name=p.name), meta={"path": str(p), "duration": out["seconds"]},
                         by="agent", source={"turn_id": ctx.turn_id, "imported": str(p)},
                         layout=placement.place_new(svc.read(ctx.project_id)["objects"], board_kind),
                         group=ctx.turn_id)
        out["plate"] = bt._addr(res["object"]["id"])
    return out


def video_beats(params: Dict[str, Any], ctx: bt.BoardToolContext) -> Dict[str, Any]:
    """Tempo, beats, bars and loud sections of a music track (cut on the music)."""
    from backend.workspace.media import beats

    ref = str(params.get("media") or "")
    if params.get("object_id"):
        oid = bt._oid(params["object_id"], ctx)
        blob = (get_board_service().read(ctx.project_id)["heads"].get(oid) or {}).get("blob")
        if not blob:
            return _err(f"{bt._addr(oid)} has no audio file")
        ref = _mname(blob['sha256'])
    if not ref:
        return _err("give media or object_id")
    r = beats.analyze(str(_media_path(ctx, ref)))
    a, b = float(params.get("from", 0)), float(params.get("to", r["duration"]))
    r["beats"] = [t for t in r["beats"] if a <= t <= b][:400]
    r["bars"] = [t for t in r["bars"] if a <= t <= b]
    return {"ok": True, **r,
            "use": "cut on bars; put the big reveal on a drop; audio_add with in= a section start to begin the music there"}


# ── the video plate (its edit program) ─────────────────────────────────────

def _caption_layer(prog: Dict[str, Any], cap: Dict[str, Any], shot_id: str) -> Dict[str, Any]:
    style = cap.get("style") or "lower"
    pos = cap.get("position") or ("center" if style in ("headline", "kinetic") else "bottom-left")
    xy = {"center": (.5, .5), "bottom-left": (.3, .82), "bottom": (.5, .84), "left": (.3, .5),
          "top": (.5, .16), "top-left": (.3, .16)}.get(pos, (.3, .82))
    big = style in ("headline", "kinetic")
    return {"id": _next_id(prog, "l"), "type": "text", "on": shot_id, "x": xy[0], "y": xy[1],
            "w": .8 if big else .52, "h": .3 if big else .16, "text": cap.get("headline", ""),
            "sub": cap.get("sub", ""), "kicker": cap.get("kicker", ""),
            "style": {"size": 96 if big else 46, "align": "center" if big else "left",
                      **({} if big else {"bg": "rgba(6,8,18,.82)", "radius": 16, "pad": 22})},
            "enter": {"anim": cap.get("animation") or ("rise" if big else "slide-right"), "dur": .5},
            "exit": {"anim": "fade", "dur": .35}, "effects": {"shadow": .6}, "from_caption": True}


def _new_program(size: List[int], fps: int) -> Dict[str, Any]:
    return {"reel": 1, "fps": fps, "size": size, "items": [], "overlays": [], "audio": [],
            "subtitles": [], "transition": {"kind": "fade", "dur": 0.5}, "music": None,
            "mix": {"loudness": -14}, "fade": {"in": 0.5, "out": 0.7}, "looks": {}}


def _load(ctx: bt.BoardToolContext, oid: str, *, data=None):
    if data is None:
        data = get_board_service().read(ctx.project_id)
    oid = bt._oid(oid, ctx)
    # An export / draft / render plate is the FILE an edit program made; the program is the
    # plate without the suffix. B6 (2026-12-08): video_review was given "obj:<id>-draft" and
    # refused it ("is a video file, not an edit program") - the review loop stalled.
    for suffix in ("-draft", "-export", "-render"):
        if oid.endswith(suffix) and any(o["id"] == oid[: -len(suffix)] for o in data["objects"]):
            oid = oid[: -len(suffix)]
            break
    obj = next((o for o in data["objects"] if o["id"] == oid), None)
    if obj is None or obj["kind"] != "video":
        # B22 (2026-12-09): video_edit was called with an empty id and video_review with a
        # stale one; the error named neither, and the agent repeated the call.
        plates = [bt._addr(o["id"]) for o in data["objects"] if o["kind"] == "video" and not o.get("removed_at")]
        raise BoardError(f"no video plate obj:{oid} on this board (video_edit op=create makes one)"
                         + (f"; video plates here: {plates[-8:]}" if plates else ""))
    body = (data["heads"].get(oid) or {}).get("body") or ""
    try:
        prog = json.loads(body)
        assert prog.get("reel") == 1
    except Exception as exc:  # noqa: BLE001
        raise BoardError(f"obj:{oid} is a video file (a clip), not an edit program: put it on a program "
                         "plate with video_edit items=[{{clip: 'media:...'}}]") from exc
    for k in ("overlays", "audio", "subtitles", "layers"):
        prog.setdefault(k, [])
    prog.setdefault("looks", {})
    # every shot and layer has an id (shot:s3, layer:l2) - one edit changes one element (REQ-24 AC3)
    for it in prog["items"]:
        if not it.get("id"):
            it["id"] = _next_id(prog, "s")
    for ly in prog["layers"]:
        if not ly.get("id"):
            ly["id"] = _next_id(prog, "l")
    return obj, prog


def _next_id(prog: Dict[str, Any], kind: str) -> str:
    n = int(prog.get("next_id", 1) or 1)
    prog["next_id"] = n + 1
    return f"{kind}{n}"


LAYER_KEYS = ("type", "at", "on", "at_offset", "length", "x", "y", "w", "h", "keys", "enter", "exit", "effects", "blend",
              "opacity", "text", "sub", "kicker", "style", "src", "fit", "radius", "shape", "fill", "stroke",
              "stroke_w", "html")
LAYERS_MAX = 120


def _layer_from(params: Dict[str, Any], prog: Dict[str, Any], ctx) -> Dict[str, Any]:
    from backend.workspace.media import layers as lay

    ly = {k: params[k] for k in LAYER_KEYS if k in params and params[k] is not None}
    ly.setdefault("type", "text")
    if ly.get("on", "").startswith("shot:") if isinstance(ly.get("on"), str) else False:
        ly["on"] = ly["on"][5:]
    if ly["type"] == "image":
        src = _media_path(ctx, str(ly.get("src") or ""))
        head = src.read_bytes()[:16]
        if not (head.startswith((b"\x89PNG", b"\xff\xd8\xff", b"GIF8", b"<svg", b"<?xml"))
                or (head.startswith(b"RIFF") and head[8:12] == b"WEBP")):
            raise BoardError("an image layer needs a picture (PNG, JPG, GIF, WebP, SVG); a video goes in "
                             "as op=overlay_add (picture in picture) or a shot")
    ly = lay.normalize_layer(ly)
    errs = lay.validate_layer(ly, "layer")
    if errs:
        raise BoardError("; ".join(errs))
    if not ly.get("on") and ly.get("at") is None:
        raise BoardError("a layer needs at (seconds on the video) or on (a shot id, e.g. s3)")
    _start_in_shot(ly, prog)
    return ly


def _start_in_shot(ly: Dict[str, Any], prog: Dict[str, Any]) -> None:
    """`on` with `at`: the start inside the shot (at_offset). The renderer reads only
    at_offset for a bound layer, so `at` used to be dropped without a word and the layer
    played from the shot's first frame. `at` is a time on the video when it falls inside the
    shot, else seconds into the shot."""
    from backend.workspace.media import reel

    k = next((n for n, it in enumerate(prog["items"]) if it.get("id") == ly.get("on")), None)
    if k is None or ly.get("at") is None:
        return
    at, start, length = float(ly.pop("at")), reel.timeline(prog)[k], reel._len(prog["items"][k])
    offset = at - start if start <= at < start + length else at
    if not 0 <= offset < length:
        raise BoardError(f"at {at:g} s is outside shot {ly['on']} ({start:g}-{start + length:g} s); "
                         f"leave out `on` to place the layer by its time on the video")
    ly["at_offset"] = round(offset, 3)


def _media_len(ctx, ref: str) -> float:
    return float(ff.probe(str(_media_path(ctx, ref)))["duration"])


_MOVING_CODECS = frozenset({"h264", "hevc", "vp8", "vp9", "av1", "mpeg4", "mpeg2video", "prores", "theora"})


def _is_still(ctx, ref: str) -> bool:
    p = ff.probe(str(_media_path(ctx, ref)))
    v = p.get("video") or {}
    # A moving picture is never a still, even when its probe duration reads 0: reel loops a
    # still with -loop 1, which the video demuxer does not have (B20 2026-12-08: "Option loop
    # not found" on an 18 s h264 blob the caller had marked still).
    if v.get("codec") in _MOVING_CODECS:
        return False
    return p["duration"] <= 0.05 or (v.get("codec") in ("png", "mjpeg", "webp", "gif") and p["duration"] < 0.2)


def _has_alpha(ctx, ref: str) -> bool:
    return bool((ff.probe(str(_media_path(ctx, ref))).get("video") or {}).get("alpha"))


def _summary(ctx: bt.BoardToolContext, prog: Dict[str, Any]) -> Dict[str, Any]:
    from backend.workspace.media import reel

    items, warnings = [], []
    starts = reel.timeline(prog) if prog["items"] else []
    for i, it in enumerate(prog["items"]):
        L = reel._len(it)
        row = {"index": i, "id": it.get("id"), "at": round(starts[i], 2), "seconds": round(L, 2), "clip": it["clip"]}
        for k in ("motion", "color", "transition", "speed", "still", "look"):
            if it.get(k):
                row[k] = it[k] if k != "color" else ",".join(f"{a}={b}" for a, b in it[k].items())
        if it.get("caption"):
            row["caption"] = (it["caption"] or {}).get("headline")
        if it.get("voice"):
            vl = float(it.get("voice_seconds") or 0) + float(it.get("voice_at", 0.35))
            row["voice_seconds"] = it.get("voice_seconds")
            if vl > L - 0.2:
                warnings.append(f"item {i}: the voice ({vl:.1f} s) runs past the shot ({L:.1f} s): "
                                f"lengthen the shot, slow it (speed < 1), or shorten the line")
        items.append(row)
    total = reel.total_length(prog) if prog["items"] else 0.0
    for j, ov in enumerate(prog["overlays"]):
        end = float(ov.get("at", 0)) + float(ov.get("out", 0)) - float(ov.get("in", 0))
        if end > total + 0.05:
            warnings.append(f"overlay {j} ends at {end:.1f} s, after the video ({total:.1f} s)")
    out = {"items": items, "total_seconds": round(total, 2), "size": prog["size"], "fps": prog["fps"],
           "overlays": [{"index": j, "at": o.get("at"), "seconds": round(float(o.get("out", 0)) - float(o.get("in", 0)), 2),
                         "box": [o.get("x", 0), o.get("y", 0), o.get("w", 1), o.get("h", 1)]} for j, o in enumerate(prog["overlays"])],
           "audio": [{"index": j, "at": a.get("at")} for j, a in enumerate(prog["audio"])],
           "subtitles": len(prog["subtitles"]), "transition": prog.get("transition"),
           "layers": [{"id": l.get("id"), "type": l.get("type"), **({"on": l["on"]} if l.get("on") else {"at": l.get("at")}),
                       **({"text": str(l.get("text"))[:40]} if l.get("text") else {}), "blend": l.get("blend") or "normal"}
                      for l in prog.get("layers") or []],
            "music": bool(prog.get("music")),
            "resolved": reel.resolve_composition(prog)}
    if total > 90:
        warnings.append(f"the video runs {total:.0f} s: a promo usually runs 30-60 s (the music never sets "
                        "the length - video_beats promo_windows gives where to start it for a short cut)")
    if warnings:
        out["warnings"] = warnings
    errs = reel.validate(_resolved(ctx, prog, render=False), check_files=False) if prog["items"] else []
    if errs:
        out["problems"] = errs
    return out


def _clean_caption(cap: Any) -> Optional[Dict[str, str]]:
    if not cap:
        return None
    if isinstance(cap, str):
        cap = {"headline": cap}
    c = {k: str(cap.get(k, "")) for k in ("headline", "sub", "kicker", "style", "position") if cap.get(k)}
    return c or None


def _apply_item_fields(ctx, it: Dict[str, Any], params: Dict[str, Any]) -> None:
    for k in ("in", "out", "speed", "voice_at"):
        if params.get(k) is not None:
            it[k] = float(params[k])
    if "freeze" in params:
        if type(params["freeze"]) is not bool:
            raise BoardError("freeze is true or false")
        it["freeze"] = params["freeze"]
    for k in ("reverse", "still"):
        if params.get(k) is not None:
            it[k] = bool(params[k])
    for k in ("motion", "color", "transition", "effects"):
        if k in params:
            v = params[k]
            if v:
                it[k] = v
            else:
                it.pop(k, None)
    if "look" in params:                 # a named look from the program's `looks`
        if params["look"]:
            it["look"] = str(params["look"])
        else:
            it.pop("look", None)
    if "caption" in params:
        cap = _clean_caption(params["caption"])
        if cap:
            it["caption"] = cap
        else:
            it.pop("caption", None)
    if "voice" in params:
        if params["voice"]:
            it["voice"] = str(params["voice"])
            it["voice_seconds"] = round(_media_len(ctx, it["voice"]), 2)
            it.setdefault("voice_at", 0.35)
        else:
            for k in ("voice", "voice_seconds", "voice_at"):
                it.pop(k, None)


def video_edit(params: Dict[str, Any], ctx: bt.BoardToolContext) -> Dict[str, Any]:
    """One edit on a video plate's program; each edit is a new version (undoable)."""
    svc = get_board_service()
    op = str(params.get("op") or "")
    if op == "create":
        title = str(params.get("title") or "").strip()
        if not title:
            return _err("create needs a title")
        size = _size_of(params.get("size") or "landscape")
        if size is None:
            return _err(f"size is one of {list(SIZES)} or WxH like 1920x1080")
        prog = _new_program(list(size), int(params.get("fps") or 30))
        lay = placement.place_new(svc.read(ctx.project_id)["objects"], "video")
        res = svc.upsert(ctx.project_id, kind="video", title=title, body=json.dumps(prog, indent=1),
                         by="agent", source=bt.creation_source(ctx), layout=lay, group=ctx.turn_id)
        return {"ok": True, "address": bt._addr(res["object"]["id"]), "version": res["version"],
                "program": _summary(ctx, prog)}
    oid = bt._oid(params.get("object_id"), ctx)
    snapshot = svc.read(ctx.project_id) if op == "source" else None
    obj, prog = _load(ctx, oid, data=snapshot)
    items: List[Dict[str, Any]] = prog["items"]
    placed: List[str] = []      # layers this call added or changed

    if op == "source":
        group = str(params.get("group") or "items")
        if group not in ("items", "overlays"):
            return _err("group must be items or overlays")
        pos = int(params.get("index", 0))
        if not 0 <= pos < len(prog[group]):
            return _err(f"no {group} entry at {pos}")
        entry = prog[group][pos]
        source = entry.get("graphic_source")
        from backend.workspace.composition import code_source, resolve_inputs
        if not source:
            clip = entry.get("clip")
            if isinstance(clip, str) and "offset" not in params:
                inputs = resolve_inputs(ctx.project_id, snapshot, [], media=[clip])
                if inputs and inputs[0].get("id"):
                    return {"ok": True, "inputs": inputs,
                            "next": "Inspect the recorded version before changing this use."}
                if inputs and inputs[0]["status"] == "ambiguous":
                    return _err("Several plate revisions produced these bytes. Choose an exact output_ref.")
            return _err("No source revision bound to this use. It may be flattened.")
        catalog = media_index(ctx)
        revisions = catalog.get(entry.get("clip"), {}).get("source_revisions", {})
        if not isinstance(source, dict) or str(source.get("sha256")) not in revisions:
            return _err("No verified source link for this rendered clip.")
        revision = revisions[source["sha256"]]
        if revision.get("code_plate") and "offset" not in params:
            binding = code_source(revision, {o["id"]: o for o in snapshot["objects"]})
            resolve_inputs(ctx.project_id, snapshot, [binding], catalog)
            return {"ok": True, "source": source, **binding,
                    "next": ("Source unavailable. Use offset=0 for the archived HTML."
                             if binding.get("status") == "unavailable" else
                             "Check intent before replacing this use. Use board_open on the code plate, "
                             "video_graphic object_id to refilm or offset=0 for the archived HTML.")}
        file = svc.blob_path(ctx.project_id, source["sha256"])
        try:
            with file.open(encoding="utf-8", newline="") as stream:
                offset = max(0, int(params.get("offset", 0)))
                stream.seek(offset)
                html = stream.read(8192)
                following = stream.tell()
                more = bool(stream.read(1))
        except (OSError, UnicodeError, OverflowError) as exc:
            return _err(f"cannot read graphic source: {exc}")
        return {"ok": True, "source": source, "html": html, "next_offset": following if more else None}

    if op in ("read", "storyboard", "preview"):
        # 2026-12-08 (B19/B20 study): the agent could only read the plate's raw body, cut at a
        # size limit, so it never saw the shot list as structure. This is the program's
        # shape; video_inspect reads the rendered file. op=storyboard is the cheap look:
        # one labelled frame per shot from the sources, no render. op=preview renders the
        # COMPOSITE at chosen times (all overlays, layers and text), one frame each.
        if op == "storyboard":
            sheets = _program_sheet(ctx, prog)
            return ({"ok": True, "address": bt._addr(obj["id"]), "storyboard": sheets[0],
                     "storyboards": sheets, "shots": len(items)}
                    if sheets else _err("no shot could be sampled into a storyboard"))
        if op == "preview":
            import math

            times = params.get("at")
            try:
                # Serialized arguments must not turn "12" into two previews at 1 and 2.
                if isinstance(times, str):
                    times = json.loads(times) if times.lstrip().startswith("[") else times.split(",")
                if times is None:
                    times = []
                if not isinstance(times, (list, tuple)):
                    times = [times]
                if any(isinstance(x, bool) for x in times[:4]):
                    raise ValueError
                times = [float(x) for x in times[:4]]
                if not all(math.isfinite(x) and x >= 0 for x in times):
                    raise ValueError
            except (TypeError, ValueError, OverflowError):
                return _err("at: use non-negative seconds, e.g. 1.5 or [0, 1.5, 3], or omit at for the midpoint")
            if not times:
                from backend.workspace.media import reel as _reel

                times = [round(_reel.total_length(prog) / 2, 2)]
            frames, setup_s = _composed_frames(ctx, prog, times)
            if not frames:
                return _err("no frame could be rendered")
            return {"ok": True, "address": bt._addr(obj["id"]), "frames": frames, "setup_seconds": setup_s,
                    "version": obj["head_version"], "contact_sheet": _preview_sheet(frames),
                    "note": "the composite at each time (shots, overlays, layers, text)"}
        from backend.workspace.media import reel

        shots, starts = [], []
        try:
            starts = [round(t, 3) for t in reel.timeline(prog)]
        except (KeyError, TypeError, ValueError):
            starts = []
        for i, it in enumerate(items):
            length = max(0.1, (float(it.get("out", 0)) - float(it.get("in", 0)))
                         / max(0.05, float(it.get("speed", 1) or 1)))
            shots.append({"index": i, "id": it.get("id"), "start_s": starts[i] if i < len(starts) else None,
                          "seconds": round(length, 2), "clip": it.get("clip"),
                          "in": it.get("in"), "out": it.get("out"),
                          "graphic_source": it.get("graphic_source"),
                          "look": it.get("look"),
                          "speed": it.get("speed", 1), "still": bool(it.get("still")), "freeze": bool(it.get("freeze")),
                          "effects": reel.shot_effects(prog, it),
                          "transition": reel._tr(prog, i)[0] if i else "cut"})
        keep = ("fps", "size", "background", "look", "looks", "transition", "fade", "mix", "music", "bpm", "beat_s")
        return {"ok": True, "address": bt._addr(obj["id"]), "version": obj.get("head_version"),
                "total_seconds": round(reel.total_length(prog), 2),
                "settings": {k: prog.get(k) for k in keep if prog.get(k) is not None},
                "shots": shots,
                "layers": [{k: ly.get(k) for k in ("id", "type", "on", "at", "length", "text", "x", "y", "w", "h")
                            if ly.get(k) is not None} for ly in prog.get("layers") or []],
                "overlays": [{k: ov.get(k) for k in ("id", "clip", "graphic_source", "attach", "at", "in", "out", "x", "y", "w", "h")
                              if ov.get(k) is not None} for ov in prog.get("overlays") or []],
                "audio": [{k: a.get(k) for k in ("src", "at", "in", "out", "gain_db", "fade_in", "fade_out", "fx")
                           if a.get(k) is not None} for a in prog.get("audio") or []],
                "subtitles": prog.get("subtitles") or []}

    # Resolve once per batch. A rendered hash alone cannot identify its authored source.
    index = None

    def bind_source(entry, requested):
        nonlocal index
        entry.pop("graphic_source", None)
        clip = entry["clip"]
        if not clip.startswith("media:") and not requested:
            return
        if index is None:
            index = media_index(ctx)
        variants = index.get(clip, {}).get("source_revisions", {})
        if not variants and not requested:
            return
        sha = requested or (next(iter(variants)) if len(variants) == 1 else None)
        if not isinstance(sha, str) or sha not in variants:
            raise BoardError(f"{clip}: choose source_sha256 from {list(variants)[:8]}")
        if not svc.blob_path(ctx.project_id, sha).is_file():
            raise BoardError(f"missing graphic source for {clip}: {sha}")
        entry["graphic_source"] = {"sha256": sha, **variants[sha]}

    def apply(op: str, params: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        """One edit on `prog` in memory; an error result, or None when it applied."""
        def idx(seq: list, key: str = "index") -> int:
            i = params.get(key)
            if i is None or not (0 <= int(i) < len(seq)):
                raise BoardError(f"{key} must be 0..{len(seq) - 1}")
            return int(i)

        if op == "add":
            clip = str(params.get("clip") or "")
            _media_path(ctx, clip)                      # the clip must exist (a still too)
            still = _is_still(ctx, clip)   # the file decides: a moving picture never loops as a still
            length = 3600.0 if still else _media_len(ctx, clip)
            it: Dict[str, Any] = {"clip": clip, "in": 0.0, "out": float(params.get("seconds") or 4.0) if still else length}
            if still:
                it["still"] = True
            if _has_alpha(ctx, clip):
                it["alpha"] = True
            if len(items) >= PROGRAM_ITEMS_MAX:
                return _err(f"a program holds at most {PROGRAM_ITEMS_MAX} items")
            _apply_item_fields(ctx, it, {k: params[k] for k in ITEM_KEYS if k in params and k != "still"})
            if params.get("beats"):
                if not prog.get("beat_s"):
                    return _err("beats needs the music first (op=music) - it carries the beat grid")
                n = float(params["beats"])
                it["out"] = float(it.get("in", 0)) + n * float(prog["beat_s"]) * float(it.get("speed", 1) or 1)
            if not still and not 0 <= it["in"] < it["out"] <= length + 0.05:
                return _err(f"in/out must be inside the clip (0..{length:.2f} s)")
            pos = int(params["index"]) if params.get("index") is not None else len(items)
            it["id"] = _next_id(prog, "s")
            cap = it.pop("caption", None)
            bind_source(it, params.get("source_sha256"))
            items.insert(max(0, min(pos, len(items))), it)
            if cap:
                # the caption is its OWN text layer on this shot - movable, restylable, never baked in
                prog["layers"].append(_caption_layer(prog, cap, it["id"]))
        elif op == "update":
            it = items[idx(items)]
            # A full take follows the replacement's duration. Preserve intentional trims.
            full_take = False
            if (params.get("clip") and params["clip"] != it["clip"]
                    and params.get("out") is None and not it.get("still") and not it.get("in")):
                try:
                    full_take = it["out"] == _media_len(ctx, it["clip"])
                except (BoardError, ff.MediaError, OSError):
                    # Replacing missing media must still work. Keep the known cut.
                    pass
            _apply_item_fields(ctx, it, {k: params[k] for k in ITEM_KEYS if k in params})
            if params.get("clip"):
                it["clip"] = str(params["clip"])
                it["alpha"] = _has_alpha(ctx, it["clip"])
            # the file decides: a moving picture is never a still (B20, 2026-12-08)
            if it.get("still") and not _is_still(ctx, str(it.get("clip") or "")):
                it.pop("still", None)
            if params.get("clip") or params.get("source_sha256"):
                bind_source(it, params.get("source_sha256"))
            if not it.get("still"):
                length = _media_len(ctx, it["clip"])
                if full_take:
                    it["out"] = length
                if not 0 <= float(it.get("in", 0)) < float(it["out"]) <= length + 0.05:
                    return _err(f"in/out must be inside the clip (0..{length:.2f} s)")
        elif op == "remove":
            items.pop(idx(items))
        elif op == "move":
            it = items.pop(idx(items))
            items.insert(max(0, min(int(params.get("to", 0)), len(items))), it)
        elif op == "layer_add":
            if len(prog["layers"]) >= LAYERS_MAX:
                return _err(f"at most {LAYERS_MAX} layers")
            ly = _layer_from(params, prog, ctx)
            ly["id"] = _next_id(prog, "l")
            prog["layers"].append(ly)
            placed.append(ly["id"])
        elif op in ("layer_update", "layer_remove", "layer_move"):
            lid = str(params.get("layer") or params.get("id") or "").removeprefix("layer:")
            k = next((n for n, l in enumerate(prog["layers"]) if l.get("id") == lid), None)
            if k is None:
                return _err(f"no layer {lid!r}; layers: {[l.get('id') for l in prog['layers']]}")
            if op == "layer_remove":
                prog["layers"].pop(k)
            elif op == "layer_move":          # z-order: 0 = bottom, last = top
                ly = prog["layers"].pop(k)
                prog["layers"].insert(max(0, min(int(params.get("to", len(prog["layers"]))), len(prog["layers"]))), ly)
            else:
                merged = {**prog["layers"][k], **{kk: params[kk] for kk in LAYER_KEYS if kk in params}}
                if merged.get("on") and "at" not in params:
                    merged.pop("at", None)       # an older time never moves a bound layer
                ly = _layer_from(merged, prog, ctx)
                ly["id"] = lid
                prog["layers"][k] = ly
                placed.append(lid)
        elif op == "overlay_add":
            if len(prog["overlays"]) >= OVERLAYS_MAX:
                return _err(f"at most {OVERLAYS_MAX} overlays")
            clip = str(params.get("clip") or "")
            _media_path(ctx, clip)
            still = _is_still(ctx, clip)   # the file decides: a moving picture never loops as a still
            ln = float(params.get("seconds") or 4.0) if still else _media_len(ctx, clip)
            ov = {"clip": clip, "at": float(params.get("at", 0)), "in": 0.0, "out": ln}
            if still:
                ov["still"] = True
            ov.update({k: params[k] for k in OVERLAY_KEYS if k in params and k not in ("clip",)})
            bind_source(ov, params.get("source_sha256"))
            prog["overlays"].append(ov)
        elif op == "overlay_update":
            ov = prog["overlays"][idx(prog["overlays"])]
            ov.update({k: params[k] for k in OVERLAY_KEYS if k in params})
            if "clip" in params or params.get("source_sha256"):
                bind_source(ov, params.get("source_sha256"))
        elif op == "overlay_remove":
            prog["overlays"].pop(idx(prog["overlays"]))
        elif op == "audio_add":
            src = str(params.get("src") or params.get("clip") or "")
            _media_path(ctx, src)
            prog["audio"].append({"src": src, **{k: params[k] for k in AUDIO_KEYS if k in params and k != "src"}})
        elif op == "audio_update":
            prog["audio"][idx(prog["audio"])].update({k: params[k] for k in AUDIO_KEYS if k in params})
        elif op == "audio_remove":
            prog["audio"].pop(idx(prog["audio"]))
        elif op == "subtitle_add":
            text = str(params.get("text") or "").strip()
            t0, t1 = float(params.get("t0", 0)), float(params.get("t1", 0))
            if not text or t1 <= t0:
                return _err("subtitle_add needs text, t0 and t1 > t0")
            prog["subtitles"].append({"text": text, "t0": t0, "t1": t1})
        elif op == "subtitle_remove":
            prog["subtitles"].pop(idx(prog["subtitles"]))
        elif op == "transition":
            kind = params.get("kind") or "cut"
            prog["transition"] = {"kind": kind, "dur": float(params.get("dur", 0.5))}
        elif op == "music":
            src = params.get("music") or params.get("src")
            if src:
                _media_path(ctx, str(src))
                prog["music"] = {"src": str(src), "gain_db": float(params.get("gain_db", -20)),
                                 "duck": bool(params.get("duck", True)), "in": float(params.get("in") or 0),
                                 **({"fx": params["fx"]} if params.get("fx") else {})}
                # the beat grid travels with the program: shots can be `beats` long and the beat
                # effects (punch, glitch, flash) land on the music
                try:
                    from backend.workspace.media import beats as _beats

                    bt_map = _beats.analyze(str(_media_path(ctx, str(src))))
                    prog["bpm"], prog["beat_s"] = bt_map.get("bpm"), bt_map.get("beat_seconds")
                    prog["beats"] = bt_map.get("beats", [])[:600]
                except Exception as exc:  # noqa: BLE001 - music without a grid still plays
                    logger.warning("[video] beat grid failed project=%s: %s", ctx.project_id, exc)
            else:
                prog["music"] = None
        elif op == "settings":
            if params.get("size"):
                size = _size_of(params["size"])
                if size is None:
                    return _err(f"size is one of {list(SIZES)} or WxH like 1920x1080")
                prog["size"] = list(size)
            if params.get("fps"):
                prog["fps"] = int(params["fps"])
            if params.get("background"):
                if not re.fullmatch(r"#[0-9A-Fa-f]{6}", str(params["background"])):
                    return _err("background is a color #rrggbb")
                prog["background"] = str(params["background"])
            if params.get("lufs") is not None:
                prog["mix"] = {"loudness": float(params["lufs"])}
            if "look" in params:
                from backend.workspace.media.reel import LOOKS
                if params["look"] and params["look"] not in LOOKS:
                    return _err(f"look is one of {list(LOOKS)}")
                prog["look"] = params["look"] or None
            if "fade" in params:
                prog["fade"] = params["fade"] or {}
            if isinstance(params.get("looks"), dict):
                # a named look is a set of render tokens (the same keys as an item's color):
                # {ink-macro: {grade: teal_orange, contrast: 8, vignette: .45}}; a shot names it.
                prog.setdefault("looks", {}).update(
                    {str(k): v for k, v in params["looks"].items() if isinstance(v, dict)})
        else:
            return _err("op is create, read, storyboard, preview, add, update, remove, move, overlay_add, overlay_update, overlay_remove, "
                        "audio_add, audio_update, audio_remove, subtitle_add, subtitle_remove, transition, music or settings")
        return None

    # Many edits in ONE call (A9, 2026-12-07: 22 shots = 22 calls hit the step limit before
    # the edit was assembled): items / overlays / sounds / subtitles lists. All apply, then
    # one version is saved; the first bad element refuses the whole batch (nothing saved).
    batch = [(k, o) for k, o in (("items", "add"), ("overlays", "overlay_add"), ("sounds", "audio_add"),
                                  ("subtitles", "subtitle_add"), ("layers", "layer_add"))
             if isinstance(params.get(k), list)]
    if batch:
        n = 0
        for key, default_op in batch:
            for i, el in enumerate(params[key]):
                if not isinstance(el, dict):
                    return _err(f"{key}[{i}] must be an object")
                try:
                    e = apply(str(el.get("op") or default_op), {**el, "object_id": params.get("object_id")})
                except (BoardError, ff.MediaError, ValueError, TypeError) as exc:
                    e = {"error": str(exc)}
                if e:
                    return _err(f"{key}[{i}]: {e['error']} (nothing saved)")
                n += 1
        op = "batch"
    else:
        e = apply(op, params)
        if e:
            return e
    _missing = sorted({str(it.get("look")) for it in prog["items"]
                       if it.get("look") and it["look"] not in (prog.get("looks") or {})})
    if _missing:
        return _err(f"no look {_missing}; define it with settings looks={{<name>: {{grade, contrast, ...}}}} "
                    f"or use one of {list(prog.get('looks') or {})}")
    from backend.workspace.media import reel
    # an empty program is fine while it is being built (music and look first): export needs shots
    bad = [e for e in reel.validate(_resolved(ctx, prog, render=False), check_files=False)
           if not e.startswith("items: at least one")]
    if bad and op not in ("remove", "overlay_remove", "audio_remove", "subtitle_remove"):
        return _err("this edit would break the program: " + "; ".join(bad))
    from backend.workspace import plateref
    try:
        pinned = plateref.pin_program(ctx.project_id, prog)    # D40: references save pinned
    except BoardError as exc:
        return _err(str(exc))
    res = svc.upsert(ctx.project_id, object_id=oid, kind="video", title=obj["title"],
                     expected_head=params.get("_repair_head"),
                     body=json.dumps(prog, indent=1), by="agent", group=ctx.turn_id)
    out = {"ok": True, "address": bt._addr(oid), "version": res["version"],
           # when each touched layer plays: iris-513 asked for the LAST second, bound the caption
           # to the shot's start and closed the step without seeing that it plays 0-1 s
           **({"placed": reel.layer_times(prog, placed)} if placed else {}),
           "program": _summary(ctx, prog)}
    if pinned:
        out["references_pinned"] = [p for _, p in pinned][:plateref.REFS_SHOWN]
    return out


_TYPE_KEYS = ("size", "weight", "color", "align", "font", "tracking", "bg", "radius", "pad")
_ELEMENT_KEYS = ("fill", "stroke", "stroke_w", "radius", "blend")


def _layer_with_look(ly: Dict[str, Any], lk: Dict[str, Any]) -> Dict[str, Any]:
    """A named look's type and element tokens, applied to a layer.
    2026-12-08: the look's grade reached the shot colour, but its type and elements were
    never used. The layer's own values win; the look fills what it left open."""
    if not isinstance(lk, dict) or not lk:
        return ly
    typ = {k: v for k, v in (lk.get("type") or {}).items() if k in _TYPE_KEYS} if ly.get("type") == "text" else {}
    if typ:
        ly = dict(ly, style={**typ, **(ly.get("style") or {})})
    if ly.get("type") in ("shape", "html", "image"):
        el = {k: v for k, v in (lk.get("elements") or {}).items() if k in _ELEMENT_KEYS and not ly.get(k)}
        if el:
            ly = dict(ly, **el)
    return ly


def _resolved(ctx, prog: Dict[str, Any], render: bool = True, tmp: Optional[Path] = None,
              stills: Optional[list] = None, graphics: Optional[list] = None,
              only_at: Optional[List[float]] = None) -> Dict[str, Any]:
    """The stored program -> the renderer's program (media names -> files, captions and
    subtitles -> PNG layers to make). With render=False, files are not looked up.
    only_at keeps the picture-making work of the times given (a frame preview) - the items
    stay, so the timeline is unchanged; captions, layers and subtitles off those times drop."""
    from backend.workspace.media import scenes

    run = copy.deepcopy(prog)
    path = (lambda r: str(_media_path(ctx, r))) if render else (lambda r: r)
    brand = scenes.brand_color()
    from backend.workspace.media import reel

    if only_at:
        starts = reel.timeline(prog) if prog.get("items") else []
        active: set = set()
        for t in only_at:
            for i, it in enumerate(run["items"]):
                a = starts[i] if i < len(starts) else 0.0
                ln = max(0.1, (float(it.get("out", 0)) - float(it.get("in", 0)))
                         / max(0.05, float(it.get("speed", 1) or 1)))
                if a <= t < a + ln:
                    active.add(it.get("id"))
        for it in run["items"]:
            if it.get("id") not in active:
                it.pop("caption", None)

        run["subtitles"] = [s for s in (run.get("subtitles") or [])
                            if any(float(s.get("t0", 0)) <= t <= float(s.get("t1", 0)) for t in only_at)]

    look = reel.LOOKS.get(run.get("look") or "") or {}
    fps = int(prog.get("fps") or 30)
    if look and look.get("transition"):
        run["transition"] = dict(look["transition"])
    for i, it in enumerate(run["items"]):
        it["clip"] = path(it["clip"])
        if it.get("voice"):
            it["vo"] = path(it.pop("voice"))
            it["vo_at"] = float(it.get("voice_at", 0.35))
        own = (run.get("looks") or {}).get(str(it.get("look") or "")) or {}
        if own:                             # the shot's named look wins over the global one
            it["color"] = {**own, **(it.get("color") or {})}
        if look:                                   # a look fills only what the shot left open
            if not it.get("color") and (look.get("grade") or look.get("vignette")):
                it["color"] = {k: v for k, v in (("grade", look.get("grade")), ("vignette", look.get("vignette"))) if v}
            it["effects"] = list(reel.shot_effects(run, it))
        cap = it.pop("caption", None)
        if cap and render:
            L = reel._len(it)
            # captions MOVE (owner 2026-12-07: A10's captions were static pictures that faded)
            anim = cap.get("animation") or look.get("caption_anim") or "rise"
            html = scenes.text_html(cap.get("headline", ""), cap.get("style") or "lower",
                                    sub=cap.get("sub", ""), kicker=cap.get("kicker", ""),
                                    anim=anim if anim in scenes.TEXT_ANIMS else "rise",
                                    position=cap.get("position") or "bottom-left",
                                    brand=brand, seconds=L)
            cached = _cached_graphic(html, L, fps)
            clip = Path(cached) if cached else tmp / f"cap{i}.mov"
            if not cached:
                graphics.append({"html": html, "seconds": L, "out": str(clip)})
            it["caption"] = str(clip)
    attached = any(o.get("attach") for o in run["overlays"])
    origins = media_index(ctx) if run["audio"] or attached else {}
    shots = reel.resolve_composition(run)["shots"] if attached else []
    for ov in run["overlays"]:
        ov["clip"] = path(ov["clip"])
        if ov.get("attach"):
            link = ov["attach"]
            shot = next((s for s in shots if isinstance(link, dict) and s["id"] == link.get("shot")), None)
            if not shot:
                raise BoardError("attach needs a current shot id and target")
            i = shot["index"]
            record = origins.get(prog["items"][i]["clip"], {})
            ov["keys"] = reel.attachment_keys(run, shots, i, ov, record)
    for a in run["audio"]:
        # B25: TTS was added as free audio clips; ducking only listened to per-shot `vo`.
        # Preserve the clip's origin so narration joins the sidechain key without an extra agent step.
        if not a.get("kind") and (origins.get(str(a.get("src"))) or {}).get("tool") == "video_voice":
            a["kind"] = "voice"
        a["src"] = path(a["src"])
    subs = []
    for j, s in enumerate(run.get("subtitles") or []):
        if render:
            png = tmp / f"sub{j}.png"
            stills.append({"html": scenes.text_html(s["text"], "subtitle", anim="none", position="bottom",
                                                     brand=brand, seconds=10), "out": str(png)})
            subs.append({"png": str(png), "t0": s["t0"], "t1": s["t1"]})
        else:
            subs.append({"png": "x", "t0": s["t0"], "t1": s["t1"]})
    run["subtitles"] = subs
    if run.get("music"):
        run["music"] = dict(run["music"], src=path(run["music"]["src"]))
    # picture layers (REQ-24): each renders as its own transparent clip at its own time
    run["layers_rendered"] = []
    if run.get("layers") and run["items"]:
        from backend.workspace.media import layers as lay

        resolved = reel.resolve_composition(run)
        layer_times = {ly["index"]: ly for ly in resolved["layers"]}
        W, H = (int(v) for v in run.get("size") or [1920, 1080])
        from backend.workspace.media import layers as _lay

        item_look = {it.get("id"): str(it.get("look") or "") for it in run["items"]}
        for layer_index, ly in enumerate(run.pop("layers")):
            ly = _lay.normalize_layer(ly)        # a layer stored before normalize_layer (B8)
            timing = layer_times.get(layer_index)
            if timing is None:
                continue                          # its shot was removed, or it is outside the cut
            at, ln = timing["at"], timing["length"]
            if only_at and not any(at <= t < at + ln for t in only_at):
                continue
            if ly.get("from_caption") and look.get("caption_anim"):
                ly = dict(ly, enter={"anim": look["caption_anim"], "dur": .5})
            if not render:
                continue
            if ly.get("type") == "image":
                ly = dict(ly, src=str(_media_path(ctx, str(ly["src"]))))
            ly = _layer_with_look(ly, (run.get("looks") or {}).get(item_look.get(ly.get("on")) or ""))
            html = lay.layer_html(ly, ln, W, H, brand)
            cached = _cached_graphic(html, ln, fps)
            clip = Path(cached) if cached else tmp / f"layer_{ly.get('id', len(graphics))}.mov"
            if not cached:
                graphics.append({"html": html, "seconds": ln, "out": str(clip)})
            fx = ly.get("effects") if isinstance(ly.get("effects"), dict) else {}
            run["layers_rendered"].append({"clip": str(clip), "at": at, "length": ln,
                                           "blend": ly.get("blend") or "normal",
                                           "glitch": bool(fx.get("glitch")), "chroma": bool(fx.get("chroma"))})
    else:
        run.pop("layers", None)
    if render and not only_at and look.get("cut_sound") and len(run["items"]) > 1:
        # sound design on the cuts: one effect, placed at every transition
        snd = tmp / f"cut_{look['cut_sound']}.wav"
        reel.sound_effect(look["cut_sound"], str(snd))
        starts = reel.timeline(run)
        for i in range(1, len(run["items"])):
            _, T = reel._tr(run, i)
            run["audio"].append({"src": str(snd), "at": max(0.0, starts[i] - 0.25 + T / 2), "gain_db": -9})
    return run


# ── export and check ───────────────────────────────────────────────────────

def _lineage(ctx, oid: str, obj: Dict[str, Any], prog: Dict[str, Any]) -> Dict[str, Any]:
    """Where an output came from (D29): the turn, the program version, the lenses read and
    the look - what node chains (Stage C) extract from, and what "make another like this"
    forks."""
    from backend.workspace import blueprint, craft

    bp = blueprint.turn_record(ctx.turn_id)
    from backend.workspace import plateref

    return {"turn_id": ctx.turn_id, "session_id": ctx.session_id, "program": f"{bt._addr(oid)}@v{obj['head_version']}",
            "references": plateref.refs_in(prog)[:plateref.REFS_SHOWN],
            "lenses": craft.lenses_used(ctx.turn_id), "look": prog.get("look"),
            "blueprint": {"plate": bp.get("plate"), "seed": bp.get("seed"), "taste": bp.get("taste")} if bp else None}


def _export_dir() -> Path:
    d = Path(os.environ.get("IRIS_EXPORT_DIR") or (Path.home() / "Videos" / "IRIS"))
    d.mkdir(parents=True, exist_ok=True)
    return d


def _contact_sheet(path: Path, dur: float, n: int = 24, cols: int = 4, *,
                   scan_black: bool = False) -> tuple[Optional[str], List[List[float]]]:
    """Many frames in ONE picture (a 4x6 grid): one call shows the whole cut's look and
    pacing. 2026-12-08 (B19 study): 10 single frames per call was too few to read a cut, and
    each call re-decoded the file."""
    rows = max(1, (n + cols - 1) // cols)
    out = _tmp("sheet", ".png")
    args = ["-vf", f"fps={n / max(dur, 0.1):.4f},scale={1280 // cols}:-2,tile={cols}x{rows}",
            "-frames:v", "1", str(out)]
    try:
        if scan_black:
            return str(out), ff.black_spans(str(path), sheet=args)
        ff.run(["-i", str(path), *args], timeout=120, label="contact sheet")
    except ff.MediaError as exc:
        logger.warning("[video] contact sheet failed path=%s: %s", path, exc)
        return None, ff.black_spans(str(path)) if scan_black else []
    return str(out), []


def _frame_times(frames: Any, dur: float) -> List[float]:
    """The times `frames` asks for. A count gives that many even stills; a list of times is
    used as is. B22 (2026-12-09): frames="1,2" (a string of times) was iterated character by
    character and the tool crashed on float(','). A string of numbers is read as a list."""
    if isinstance(frames, (int, float)) and not isinstance(frames, bool):
        n = max(1, min(int(frames), 24))                 # frames=12: twelve even stills
        return [round(dur * (i + 0.5) / n, 2) for i in range(n)]
    if isinstance(frames, str):
        frames = re.split(r"[\s,;]+", frames.strip())
    out: List[float] = []
    for f in frames or []:
        try:
            t = float(str(f).strip())
        except ValueError:
            continue
        if 0 <= t <= max(dur, 0.0):
            out.append(round(t, 2))
    return out or [round(dur * f, 2) for f in (0.08, 0.3, 0.5, 0.7, 0.92)]


def _inspect_file(path: Path, frames: Optional[List[float]] = None) -> Dict[str, Any]:
    p = ff.probe(str(path))
    dur = p["duration"]
    if p["audio"] and not p["video"]:
        return {**p, "loudness_lufs": ff.loudness(str(path)), "frames": [],
                "note": "Compare integrated LUFS with the intended target and check duration and channels. Listen for timing and distortion."}
    ts = _frame_times(frames, dur)
    shots = []
    for t in ts[:10]:
        png = _work_dir() / f"frame_{path.stem}_{float(t):.2f}.png"
        try:
            shots.append({"t": t, "image_path": ff.frame_png(str(path), float(t), str(png))})
        except ff.MediaError as exc:
            shots.append({"t": t, "error": str(exc)[:160]})
    sheet, spans = _contact_sheet(path, dur, scan_black=True)
    return {"duration": round(dur, 2), "video": p["video"], "audio": p["audio"], "bytes": p["bytes"],
            "loudness_lufs": ff.loudness(str(path)) if p["audio"] else None,
            "black_spans": spans,
            **({"contact_sheet": sheet} if sheet else {}),
            "frames": shots, "note": "contact_sheet: 24 frames in one picture; frames: up to 10 single stills"}


def _export_current(obj: Dict[str, Any], head: Optional[Dict[str, Any]], preset: str,
                    path_of=lambda p: Path(p).is_file()) -> Optional[str]:
    """The export file when it was made from the CURRENT program version with the same
    preset. 2026-12-08 (B20): one export takes ~200 s and the same cut was exported again
    and again. An old export has no preset recorded, so it is never reused."""
    meta = (head or {}).get("meta") or {}
    if meta.get("from_version") != obj.get("head_version") or meta.get("preset") != preset:
        return None
    p = str(meta.get("path") or "")
    return p if p and path_of(p) else None


def _source_frame_fn(ctx: bt.BoardToolContext):
    """A clip's frame at t as a small gray array - what the lints read behind a caption."""
    def _src_frame(clip: str, t: float):
        import numpy as np

        try:
            src_path = str(_media_path(ctx, clip))
        except BoardError:
            return None
        cp = subprocess.run([ff.ffmpeg_bin(), "-hide_banner", "-loglevel", "error", "-ss", f"{max(0.0, t):.2f}",
                             "-i", src_path, "-frames:v", "1", "-vf",
                             "scale=320:180,format=gray", "-f", "rawvideo", "-"], capture_output=True, timeout=60)
        return (np.frombuffer(cp.stdout, dtype=np.uint8).reshape(180, 320).astype(np.float32) / 255
                if len(cp.stdout) == 320 * 180 else None)
    return _src_frame


def _ui_px(ctx: bt.BoardToolContext, prog: Dict[str, Any]) -> Optional[float]:
    """The plate type on screen through a cut: the median take's median (board_film records
    ui_px per take in the media index). None when no take measured it."""
    idx = media_index(ctx)
    vals = sorted(float(((idx.get(str(it.get("clip"))) or {}).get("ui_px") or {}).get("p50") or 0)
                  for it in (prog.get("items") or []) if isinstance(it, dict))
    vals = [v for v in vals if v > 0]
    return round(vals[len(vals) // 2], 1) if vals else None


def _export_lints(ctx: bt.BoardToolContext, prog: Dict[str, Any], path: Path,
                  purpose: str = "promo") -> Dict[str, Any]:
    """The pixel lints of a finished render. B22 (2026-12-09): they ran only in video_review;
    the review step did not complete, so the agent never learned that 100 % of its frames were
    almost black and that the whole film was one look. Every export now carries them."""
    from backend.workspace.media import lints

    try:
        # T17.5: the real purpose and the filmed plate type size, as video_review measures them
        m = lints.lint(ff.ffmpeg_bin(), str(path), prog, _source_frame_fn(ctx), purpose,
                       float(prog.get("fps") or 30), ui_px=_ui_px(ctx, prog))
    except Exception as exc:  # noqa: BLE001 - an export never fails on its critic
        logger.warning("[video] lints skipped path=%s: %s", path, exc)
        return {"unavailable": ["review"], "findings": [], "areas": [], "measured": {}}
    unavailable = [key for key in ("error", "frame_error", "text_error", "overlay_error") if key in m]
    return {"unavailable": unavailable, "findings": [f"{n['finding']} -> {n['fix']}" for n in (m.get("findings") or [])[:6]],
            "areas": [dict(n) for n in (m.get("findings") or [])[:6]],
            "measured": {k: m.get(k) for k in ("hard_cuts", "unique_looks", "uniform_pct", "luma_median",
                                                "tonal_range", "longest_take_pct", "min_text_px", "shot_motion", "similar_shots", "longest_freeze_s",
                                                "effect_accent_shots", "effect_accent_share",
                                                "beat_offset_p50_s", "beat_aligned_share")}}


def video_export(params: Dict[str, Any], ctx: bt.BoardToolContext) -> Dict[str, Any]:
    from backend.workspace.media import reel, scenes

    svc = get_board_service()
    oid = bt._oid(params.get("object_id"), ctx)
    obj, prog = _load(ctx, oid)
    if not prog["items"]:
        return _err("the program is empty: add items first")
    preset = "draft" if params.get("draft") else "final"
    exp_id = f"{oid}-export" if preset == "final" else f"{oid}-draft"
    head = svc.read(ctx.project_id)["heads"].get(exp_id) or {}
    kept = _export_current(obj, head, preset)
    if kept:
        meta = head["meta"]
        stamp = Path(kept).stat()
        if meta.get("file_stamp") == [stamp.st_size, stamp.st_mtime_ns] and meta.get("checks_passed") is True:
            return {"ok": True, "path": kept, "plate": bt._addr(exp_id), "reused": True,
                    "version": head["n"], "from_version": meta["from_version"],
                    "check": {k: meta.get(k) for k in ("duration", "video", "audio", "loudness_lufs")},
                    "critic": {"unavailable": (meta.get("review") or {}).get("unavailable", ["unknown"]),
                               "lints": (meta.get("review") or {}).get("findings", []),
                               "lint_areas": (meta.get("review") or {}).get("areas", []),
                               "measured": (meta.get("review") or {}).get("measured", {})},
                    "note": "the program and checked file are unchanged"}
    tmp = Path(tempfile.mkdtemp(prefix="iris_export_", dir=_work_dir()))
    stills: list = []
    graphics: list = []
    run = _resolved(ctx, prog, render=True, tmp=tmp, stills=stills, graphics=graphics)
    if stills:
        _run_async(scenes.render_stills(stills, size=tuple(prog["size"])))
    if graphics:
        _render_graphics(graphics, tuple(prog["size"]), int(prog.get("fps") or 30))
    # "IRIS — Product Promo" lost its dash and became "IRIS  Product Promo" (A10): one space
    name = re.sub(r"\s+", " ", re.sub(r"[^A-Za-z0-9 _.-]+", " ", str(params.get("name") or obj["title"]))).strip() or "IRIS video"
    # B20 (2026-12-08): a name that already ends in .mp4 became "....mp4.mp4"
    name = re.sub(r"\.(mp4|mov|webm)$", "", name, flags=re.I).strip() or "IRIS video"
    if preset == "draft":
        name += " (draft)"
    out = _export_dir() / f"{name}.mp4"
    if out.exists():
        out = _export_dir() / f"{name} {time.strftime('%Y-%m-%d %H%M%S')}.mp4"
    t0 = time.perf_counter()
    rendered = reel.render(run, str(out), preset)
    took = time.perf_counter() - t0
    check = _inspect_file(out)
    problems = []
    if abs(check["duration"] - rendered["expected_s"]) > 0.25:
        problems.append(f"duration {check['duration']} s, the program says {rendered['expected_s']} s")
    has_sound = any(it.get("voice") for it in prog["items"]) or prog.get("music") or prog["audio"]
    if has_sound and not check["audio"]:
        problems.append("no audio stream although the program has sound")
    lufs = check.get("loudness_lufs")
    target = float((prog.get("mix") or {}).get("loudness", -14))
    if lufs is not None and abs(lufs - target) > 1.5:
        problems.append(f"loudness {lufs} LUFS, target {target}")
    long_black = [s for s in check["black_spans"] if s[1] - s[0] > 1.2]
    if long_black:
        problems.append(f"black picture at {long_black}")
    # the critic rides along with every render (A13: the turn ended before its own review step,
    # so the agent never learned its shots filmed an empty board)
    critic: Dict[str, Any] = {}
    try:
        from backend.workspace.media import review

        rv = review.review_program(prog, media_index(ctx), check["duration"])
        critic = {"level": rv.get("level"), "ambition": rv.get("ambition"),
                  "evidence": rv.get("evidence"), "push_next": [f"{n['finding']} -> {n['push']}" for n in sorted(
                      rv.get("notes", []), key=lambda n: _CRITIC_ORDER.get(n["area"], 9))[:3]],
                  "more": "video_review for every note and the contact sheet"}
    except Exception as exc:  # noqa: BLE001 - an export never fails on its critic
        logger.debug("[video] critic skipped plate=%s: %s", oid, exc)
    lint_notes = _export_lints(ctx, prog, out, str(params.get("purpose") or "promo"))
    if not critic:
        lint_notes.setdefault("unavailable", []).append("program")
    if lint_notes.get("unavailable"):
        critic["unavailable"] = lint_notes["unavailable"]
    elif critic:
        critic["self_review"] = review.self_review(rv["evidence"], lint_notes.get("findings"))
    if lint_notes.get("findings"):
        critic["lints"] = lint_notes["findings"]
        critic["lint_areas"] = lint_notes["areas"]
    if lint_notes.get("measured"):
        critic["measured"] = lint_notes["measured"]
    stamp = out.stat()
    blob = svc.put_blob(ctx.project_id, out.read_bytes(), "video/mp4")
    lay = next((o["layout"] for o in svc.read(ctx.project_id)["objects"] if o["id"] == exp_id), None)
    res = svc.upsert(ctx.project_id, object_id=exp_id, kind="video",
                     title=f"{obj['title']} ({'export' if preset == 'final' else 'draft'})",
                     blob=dict(blob, name=out.name), meta={"path": str(out), "from_version": obj["head_version"],
                                                           "preset": preset,
                                                           "shot_starts": [round(t, 4) for t in reel.timeline(prog)],
                                                           "file_stamp": [stamp.st_size, stamp.st_mtime_ns],
                                                           "checks_passed": not problems, "audio": check.get("audio"),
                                                           "video": check.get("video"),
                                                           "review": lint_notes,
                                                           "loudness_lufs": check.get("loudness_lufs"),
                                                           "duration": check["duration"],
                                                           "lineage": _lineage(ctx, oid, obj, prog)},
                     by="agent", source={"turn_id": ctx.turn_id},
                     layout=None if lay else placement.place_new(svc.read(ctx.project_id)["objects"], "video"),
                     group=ctx.turn_id)
    svc.link(ctx.project_id, oid, exp_id, "produced", by="agent", group=ctx.turn_id)
    logger.info("[video] export project=%s plate=%s preset=%s dur=%.2f took=%.1fs problems=%d",
                ctx.project_id, oid, preset, check["duration"], took, len(problems))
    return {"ok": not problems, "path": str(out), "plate": bt._addr(exp_id), "version": res["version"],
            "from_version": obj["head_version"],
            **({"error": "exported, but the checks found problems: " + "; ".join(str(p) for p in problems)[:600]
                + " - fix them and export again",
                # input feedback, not tool failure: the export worked and named what to change,
                # so a repair does not spend the failure budget and ban the tool (B20, 2026-12-08)
                "fix": problems} if problems else {}),
            "render_seconds": round(took, 1), "check": check, **({"critic": critic} if critic else {}),
            **({"problems": problems} if problems else
               # Name only what the checks measured. The look, motion and meaning stay unjudged (T10.6).
               {"verified": "duration, audio stream, loudness and no long black picture measured; "
                            "look, motion and meaning are unjudged - inspect check.frames"})}


def _program_sheet(ctx, prog: Dict[str, Any], cols: int = 4, width: int = 320,
                   per_sheet: int = 24) -> List[str]:
    """Pictures of the cut's shots - a frame from each item's middle, taken from the sources,
    labelled (shot, start, look, media) and letterboxed, one sheet per 24 shots. No render.
    2026-12-08 (B20): an export takes ~200 s and was the only way to see the whole cut; this
    costs about a second per shot and never hides a bad shot."""
    from PIL import Image, ImageDraw

    starts: List[float] = []
    try:
        from backend.workspace.media import reel

        starts = [round(t, 2) for t in reel.timeline(prog)]
    except Exception:  # noqa: BLE001 - the labels are a hint, not a contract
        starts = []
    tiles = []
    for i, it in enumerate(prog.get("items") or []):
        label = (f"s{i + 1} {starts[i] if i < len(starts) else '?'}s "
                 f"{it.get('look') or '-'} {str(it.get('clip'))[-8:]}")
        im = None
        try:
            src = _media_path(ctx, str(it.get("clip") or ""))
            a, b = float(it.get("in", 0) or 0), float(it.get("out", 0) or 0)
            t = a if it.get("freeze") else a + max(0.0, b - a) / 2
            png = _work_dir() / f"sb_{int(time.time() * 1000)}_{i}.png"
            ff.frame_png(str(src), t, str(png), width=width)
            im = Image.open(png).convert("RGB")
        except Exception as exc:  # noqa: BLE001 - one unsampleable shot is a red tile, not a hole
            logger.debug("[video] storyboard shot=%s: %s", it.get("id"), exc)
        tiles.append((im, label))
    if not tiles:
        return []
    tw = max((im.size[0] for im, _ in tiles if im), default=width)
    th = max((im.size[1] for im, _ in tiles if im), default=width * 9 // 16)
    bar = 14
    out: List[str] = []
    for page, off in enumerate(range(0, len(tiles), per_sheet)):
        chunk = tiles[off:off + per_sheet]
        rows = (len(chunk) + cols - 1) // cols
        sheet = Image.new("RGB", (cols * tw, rows * (th + bar)), (5, 7, 11))
        dr = ImageDraw.Draw(sheet)
        for k, (im, label) in enumerate(chunk):
            x, y = (k % cols) * tw, (k // cols) * (th + bar)
            if im is None:
                dr.rectangle([x, y, x + tw - 1, y + th - 1], fill=(60, 12, 12))
            else:
                sheet.paste(im, (x + (tw - im.size[0]) // 2, y + (th - im.size[1]) // 2))
            dr.text((x + 4, y + th + 1), label[:52], fill=(200, 210, 225))
        path = _work_dir() / f"storyboard_{int(time.time())}_{page}.png"
        sheet.save(path)
        out.append(str(path))
    logger.info("[video] storyboard project=%s shots=%d sheets=%d", ctx.project_id, len(tiles), len(out))
    return out


def _preview_sheet(frames):
    """Frames in request order, for native and Workbench vision."""
    from PIL import Image

    sheet = _tmp("review", ".png")
    with Image.open(frames[0]["image_path"]) as first:
        w, h = first.size
    k = min(1.0, 400 / max(w, h))
    w, h = max(1, round(w * k)), max(1, round(h * k))
    with Image.new("RGB", (4 * w, ((len(frames) + 3) // 4) * h)) as grid:
        for i, frame in enumerate(frames):
            with Image.open(frame["image_path"]) as src:
                src.thumbnail((w, h))
                grid.paste(src, (i % 4 * w, i // 4 * h))
        grid.save(sheet)
    return str(sheet)


def _composed_frames(ctx, prog: Dict[str, Any], times: List[float]):
    """The COMPOSITE at each time - shots, overlays, layers and text - through the real
    program, resolved ONCE. 2026-12-08: the storyboard shows only the base shots, and a full
    export takes ~200 s; here only the picture work at these times is rendered."""
    from backend.workspace.media import reel, scenes

    import math

    fps = int(prog.get("fps") or 30)
    total = reel.total_length(prog)
    if not times or total <= 0 or any(t < 0 or t > total for t in times):
        raise BoardError(f"preview times must be inside the {total:.3f}s timeline")
    last = max(0, math.ceil(total * fps - 1e-6) - 1)
    requested = [min(last, math.ceil(t * fps - 1e-6)) for t in times]
    frames = sorted(set(requested))
    with tempfile.TemporaryDirectory(prefix="iris_frame_", dir=_work_dir()) as folder:
        tmp = Path(folder)
        stills: list = []
        graphics: list = []
        t0 = time.perf_counter()
        run = _resolved(ctx, prog, render=True, tmp=tmp, stills=stills, graphics=graphics,
                        only_at=[n / fps for n in frames])
        if stills:
            _run_async(scenes.render_stills(stills, size=tuple(prog["size"])))
        if graphics:
            _render_graphics(graphics, tuple(prog["size"]), int(prog.get("fps") or 30))
        setup_s = round(time.perf_counter() - t0, 1)
        args = reel.compile_program(run, str(tmp / "sample_%d.png"), "draft", preview_frames=frames)
        t1 = time.perf_counter()
        ff.run(args, timeout=900, label="frame preview")
        elapsed = round(time.perf_counter() - t1, 1)
        paths = {}
        for i, n in enumerate(frames, 1):
            sample = tmp / f"sample_{i}.png"
            if not sample.is_file():
                raise BoardError("preview did not produce every requested frame")
            paths[n] = str(sample.replace(_tmp("preview", ".png")))
        return [{"t": t, "frame": n, "image_path": paths[n], "seconds": elapsed}
                for t, n in zip(times, requested)], setup_s


def video_inspect(params: Dict[str, Any], ctx: bt.BoardToolContext) -> Dict[str, Any]:
    ref = str(params.get("media") or "").strip()
    revision = {}
    if params.get("object_id"):
        oid = bt._oid(params["object_id"], ctx)
        head = get_board_service().read(ctx.project_id)["heads"].get(oid) or {}
        blob = head.get("blob")
        if not blob:
            # a cut program (no export yet): a storyboard from its sources, no render
            try:
                obj, prog = _load(ctx, oid)
            except BoardError as exc:
                return _err(str(exc))
            sheets = _program_sheet(ctx, prog)
            if not sheets:
                made = [o["id"] for o in get_board_service().read(ctx.project_id)["objects"]
                        if o.get("kind") == "video" and o["id"].endswith(("-export", "-draft", "-render"))]
                return _err(f"{oid} has no video file and no shot could be sampled"
                            + (f"; exported plates: {made[-5:]}" if made else " (export it first)"))
            return {"ok": True, "address": bt._addr(obj["id"]), "version": obj.get("head_version"),
                    "storyboard": sheets[0], "storyboards": sheets, "shots": len(prog.get("items") or []),
                    "note": "a storyboard from the sources (one frame per shot, labelled), no render - "
                            "video_export for the real file"}
        ref = "media:" + blob["sha256"]
        revision = {"address": bt._addr(oid), "version": head.get("n"),
                    "from_version": (head.get("meta") or {}).get("from_version")}
    if not ref:
        return _err("give media or object_id")
    try:
        path = _media_path(ctx, ref)
    except BoardError as exc:
        return _err(str(exc))
    return {"ok": True, **revision, **_inspect_file(path, params.get("frames"))}


# what matters most first: a cut of an empty board is weak whatever its transitions are
_CRITIC_ORDER = {"content": 0, "motion": 1, "hook": 2, "sources": 3, "layers": 4, "length": 5,
                 "sound": 6, "rhythm": 7, "style": 8, "transitions": 9}


def video_review(params: Dict[str, Any], ctx: bt.BoardToolContext) -> Dict[str, Any]:
    """The critic: what would make this cut MORE (D29). Reads the program, what made each part,
    what the board held when it was filmed, and the last export's frames."""
    from backend.workspace.media import reel, review

    oid = bt._oid(params.get("object_id"), ctx)
    try:
        obj, prog = _load(ctx, oid)
    except BoardError as exc:
        return _err(str(exc))
    total = reel.total_length(prog) if prog["items"] else 0.0
    out = review.review_program(prog, media_index(ctx), total, str(params.get("purpose") or "promo"))
    heads = get_board_service().read(ctx.project_id)["heads"]
    head = next((h for suffix in ("export", "draft")
                 if (h := heads.get(f"{oid}-{suffix}")) and h.get("blob")
                 and h.get("meta", {}).get("from_version") == obj["head_version"]), {})
    out["evidence"]["output"] = {"version": obj["head_version"], "hash": head["blob"]["sha256"],
                                  "preset": head["meta"].get("preset")} if head else "no current render"
    out["version"] = obj["head_version"]
    joins = out["evidence"].get("joins") or []
    times = []
    for join in joins:
        start, cut = join["output_s"]
        end = cut + join["overlap_s"]
        times.extend([max(start, cut - .25), (cut + end) / 2, min(total - .05, end + .25)])
    if head.get("blob"):
        try:
            src = _media_path(ctx, _mname(head["blob"]["sha256"]))
            dur = max(1.0, ff.probe(str(src))["duration"])
            sheet = _work_dir() / f"review_{oid.replace(':', '_')}_{time.time_ns()}.png"
            vf = f"fps=12/{dur:.2f},scale=480:-2,tile=4x3"
            if times:
                fps = int(prog.get("fps") or 30)
                indices = sorted({max(0, min(int(dur * fps) - 2, round(t * fps)))
                                  for t in times + _frame_times(12, dur)})
                out["sample_times"] = [round(i / fps, 3) for i in indices]
                select = "+".join(f"eq(n,{i})" for i in indices)
                vf = f"select='{select}',scale=400:-2,tile=4x{(len(indices)+3)//4}"
            ff.run(["-i", str(src), "-vf", vf, "-frames:v", "1", str(sheet)],
                   timeout=120, label="contact sheet")
            out["contact_sheet"] = str(sheet)
            # A regular contact sheet can miss a short interaction entirely.
            event = review.focus_action(out["evidence"])
            if event:
                lo, hi = event["output_s"]
                frames = out["action_frames"] = []
                for phase, t in (("before", lo - .35), ("during", (lo + hi) / 2), ("after", hi + .5)):
                    t = max(0., min(t, total - 2 / max(1, float(prog.get("fps") or 30))))
                    try:
                        path = sheet.with_name(f"{sheet.stem}_{phase}.png")
                        frames.append({"phase": phase, "t": t, "image_path": ff.frame_png(str(src), t, str(path))})
                    except ff.MediaError as exc:
                        frames.append({"phase": phase, "t": t, "error": str(exc)[:180]})
            # pixel lints (owner 2026-12-08): countable facts on the real frames and program
            from backend.workspace.media import lints

            out["lints"] = lints.lint(ff.ffmpeg_bin(), str(src), prog, _source_frame_fn(ctx),
                                      str(params.get("purpose") or "promo"), float(prog.get("fps") or 30),
                                      ui_px=_ui_px(ctx, prog))
            if params.get("vision"):
                v = review.vision_critique(str(sheet))
                out["vision"] = v or "no vision model was free; look at contact_sheet yourself"
        except (ff.MediaError, BoardError) as exc:
            out["contact_sheet_error"] = str(exc)[:200]
    elif prog["items"] and total > 0:
        # Never present an older export as the current edit. Sample this revision once.
        samples = sorted(set(times + _frame_times(4, total)))
        try:
            frames, _ = _composed_frames(ctx, prog, samples)
            sheet = _preview_sheet(frames)
            out.update(contact_sheet=str(sheet), sample_times=samples, preview_only=True)
            if params.get("vision"):
                out["vision"] = review.vision_critique(str(sheet)) or "vision unavailable"
        except (ff.MediaError, BoardError, OSError) as exc:
            out["contact_sheet_error"] = str(exc)[:200]
    else:
        out["frames"] = "the timeline has no shots"
    out["ok"] = True
    out["self_review"] = review.self_review(
        out["evidence"], out.get("lints", {}).get("findings")) if out.get("contact_sheet") else out.get(
        "frames", "Inspect the current render directly before judging it.")
    return out


HANDLERS = {
    "video_review": video_review,
    "board_view": board_view, "board_film": board_film, "board_record": board_record,
    "video_graphic": video_graphic, "video_text": video_text, "video_card": video_card,
    "video_voice": video_voice, "video_music": video_music, "video_sound": video_sound,
    "video_import": video_import, "video_beats": video_beats, "video_edit": video_edit, "video_export": video_export,
    "video_inspect": video_inspect,
}
