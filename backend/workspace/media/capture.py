"""The board stage recorder (workspace hub D27): the agent sees and films the REAL board.

Plain picture: a camera operator on the set. IRIS opens its own board page
(app/workspace/stage) in a headless Chromium on 127.0.0.1, moves the real field
through `window.__irisStage` (fit, fly to a region, step inside a plate, open a
comment...), and the browser streams the painted frames (CDP screencast, JPEG,
with their paint times). FFmpeg turns the frames into a clip at a steady frame
rate. The same stage gives `board_view` its picture.

Why not the hub's own sandbox renderer (design.md "Animation pipeline"): that is
for animations the agent writes; a promo shows the product itself, with its
glow, trails and motion. Chromium is already installed for IRIS's browser tools
(Playwright), so this adds no runtime.

Runs in a worker thread with its own event loop (`run_stage`); one stage at a
time (a lock), frames go to disk as they arrive (bounded memory), a shot is
capped at SHOT_MAX_S.
"""
from __future__ import annotations

import asyncio
import base64
import logging
import os
import shutil
import tempfile
import threading
import time
from pathlib import Path
from typing import Any, Awaitable, Callable, Dict, List, Optional

from backend.workspace.media import chromium
from backend.workspace.media import ffmpeg as ff

logger = logging.getLogger(__name__)

SHOT_MAX_S = 60.0
LOAD_TIMEOUT_S = 150.0      # a cold Next dev server compiles the stage page first
STAGE_ACTIONS = frozenset({"fit", "region", "frame", "zoom", "inside", "fill", "out", "select",
                           "thread", "xur", "narrate", "clear", "keel", "reveal", "pace", "pointer",
                           "click", "hidePointer", "pan"})
_lock = threading.Lock()


def frontend_url() -> str:
    return os.environ.get("IRIS_FRONTEND_URL", "http://127.0.0.1:3000").rstrip("/")


class StageError(RuntimeError):
    pass


class Stage:
    """One open stage page. Use only inside `run_stage`."""

    def __init__(self, page, cdp, size):
        self.page = page
        self.cdp = cdp
        self.size = size

    async def act(self, do: str, arg: Any = None) -> None:
        if do == "wait":
            await asyncio.sleep(float(arg or 0))
            return
        if do not in STAGE_ACTIONS:
            raise StageError(f"unknown stage action {do!r}")
        ok = await self.page.evaluate(
            "([d, a]) => { const s = window.__irisStage; if (!s || !s[d]) return false; "
            "if (d === 'fit') s.fit(); else s[d](a); return true }", [do, arg])
        if not ok:
            raise StageError(f"the stage has no action {do}")

    async def prepare(self, start: Any = "fit", pace: Any = None, chrome: bool = True) -> None:
        """Before a take: the camera pace, the clean screen (no header) and the first framing,
        reached at once so the clip opens on a settled picture."""
        if not chrome:
            await self.page.evaluate("() => document.querySelector('.iris-field-root')?.classList.add('stage-clean')")
        await self.act("pace", 0.5)
        if isinstance(start, dict):
            await self.act(start.get("do", "fit"), start.get("arg"))
        elif start and start != "none":
            await self.act(str(start) if str(start) in STAGE_ACTIONS else "fit")
        await asyncio.sleep(0.6)
        await self.act("pace", pace if pace is not None else 0.16)

    async def objects(self) -> List[Dict[str, Any]]:
        return await self.page.evaluate("() => window.__irisStage.objects()")

    async def threads(self) -> List[str]:
        return await self.page.evaluate("() => window.__irisStage.threads()")

    async def screenshot(self, out_png: str) -> str:
        await self.page.screenshot(path=out_png, type="png")
        return out_png

    async def record(self, steps: List[Dict[str, Any]], seconds: float, out_mp4: str, fps: int = 30,
                     stop_evt: Optional[threading.Event] = None, max_s: float = SHOT_MAX_S) -> Dict[str, Any]:
        """Film `seconds` of the stage while `steps` ([{at, do, arg}]) run on their times.
        With `stop_evt`: film until it is set (or `max_s`) - a recording of IRIS at work."""
        seconds = max(0.5, min(float(seconds), max_s))
        tmp = Path(tempfile.mkdtemp(prefix="iris_shot_"))
        frames: List[tuple] = []
        loop = asyncio.get_running_loop()

        def on_frame(ev: Dict[str, Any]) -> None:
            n = len(frames)
            p = tmp / f"f{n:05d}.jpg"
            p.write_bytes(base64.b64decode(ev["data"]))
            frames.append((float(ev["metadata"].get("timestamp") or time.time()), p))
            loop.create_task(self.cdp.send("Page.screencastFrameAck", {"sessionId": ev["sessionId"]}))

        self.cdp.on("Page.screencastFrame", on_frame)
        w, h = self.size
        ui_px: List[float] = []
        tracks: List[Dict[str, Any]] = []
        t0 = time.perf_counter()

        async def sample_ui() -> None:
            """The plate type and real plate screen boxes, twice a second (__irisStage)."""
            while True:
                try:
                    v = await self.page.evaluate(
                        "() => (window.__irisStage && window.__irisStage.uiPx) ? window.__irisStage.uiPx() : null")
                    if v is not None:
                        ui_px.append(float(v))
                    positions = await self.page.evaluate(
                        "() => (window.__irisStage && window.__irisStage.targets) ? window.__irisStage.targets() : []")
                    if positions:
                        tracks.append({"t": round(time.perf_counter() - t0, 2), "targets": positions})
                except Exception:  # noqa: BLE001 - a missed sample is not a failed take
                    pass
                await asyncio.sleep(0.5)

        sampler = asyncio.ensure_future(sample_ui())
        try:
            await self.cdp.send("Page.startScreencast", {"format": "jpeg", "quality": 92,
                                                        "maxWidth": w, "maxHeight": h, "everyNthFrame": 1})
            for st in sorted(steps, key=lambda s: float(s.get("at", 0))):
                wait = float(st.get("at", 0)) - (time.perf_counter() - t0)
                if wait > 0:
                    await asyncio.sleep(wait)
                await self.act(st["do"], st.get("arg"))
            if stop_evt is not None:
                while not stop_evt.is_set() and time.perf_counter() - t0 < seconds:
                    await asyncio.sleep(0.25)
                seconds = max(0.5, time.perf_counter() - t0)
            else:
                rest = seconds - (time.perf_counter() - t0)
                if rest > 0:
                    await asyncio.sleep(rest)
            await self.cdp.send("Page.stopScreencast")
            await asyncio.sleep(0.15)
        finally:
            sampler.cancel()
            self.cdp.remove_listener("Page.screencastFrame", on_frame)
        try:
            if len(frames) < 2:
                raise StageError("the stage painted no frames (is the board page loading?)")
            # A frame lasts until the next paint: an ffconcat list keeps real timing,
            # then fps= makes a steady rate (a still board repeats its last frame).
            lines = ["ffconcat version 1.0"]
            for i, (ts, p) in enumerate(frames):
                nxt = frames[i + 1][0] if i + 1 < len(frames) else frames[0][0] + seconds
                lines += [f"file '{p.name}'", f"duration {max(0.001, nxt - ts):.4f}"]
            lines.append(f"file '{frames[-1][1].name}'")
            (tmp / "list.ffconcat").write_text("\n".join(lines), encoding="utf-8")
            ff.run(["-f", "concat", "-safe", "0", "-i", str(tmp / "list.ffconcat"),
                    "-vf", f"fps={fps},scale={w}:{h}:flags=lanczos,format=yuv420p", "-t", f"{seconds:.3f}",
                    *ff.video_encoder(), "-an", out_mp4], timeout=300, label="shot")
            ui = sorted(ui_px)
            return {"path": out_mp4, "frames": len(frames), "seconds": seconds,
                    "paint_fps": round(len(frames) / seconds, 1),
                    # B22 (2026-12-09): the film stayed wide and the plate type was about 4 px on
                    # screen. The take now reports the smallest type it showed (min, median).
                    "ui_px": ({"min": round(ui[0], 1), "p50": round(ui[len(ui) // 2], 1)} if ui else None),
                    # B25: SVG callouts need measured plate positions, not guessed coordinates.
                    "tracks": tracks[-600:]}
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


async def _with_stage(project_id: str, fn: Callable[[Stage], Awaitable[Any]], size=(1920, 1080)) -> Any:
    from playwright.async_api import async_playwright

    url = f"{frontend_url()}/workspace/stage?project={project_id}&clean=1"
    async with async_playwright() as pw:
        browser = await pw.chromium.launch(headless=True, args=["--hide-scrollbars", "--force-color-profile=srgb"], **chromium.launch_kwargs(pw))
        try:
            ctx = await browser.new_context(viewport={"width": size[0], "height": size[1]},
                                            device_scale_factor=1, color_scheme="dark")
            page = await ctx.new_page()
            try:
                await page.goto(url, wait_until="domcontentloaded", timeout=LOAD_TIMEOUT_S * 1000)
                await page.wait_for_function("() => window.__irisStage && window.__irisStage.loaded()",
                                             timeout=LOAD_TIMEOUT_S * 1000)
            except Exception as exc:  # noqa: BLE001 - say what the agent can act on
                raise StageError(f"the board page did not open at {url} ({type(exc).__name__}); "
                                 f"is the IRIS frontend running?") from exc
            await page.evaluate("() => window.__irisStage.fit()")
            await asyncio.sleep(1.6)                         # the camera settles, plates paint
            cdp = await ctx.new_cdp_session(page)
            return await fn(Stage(page, cdp, size))
        finally:
            await browser.close()


# ── a recording of IRIS at work (board_record start / stop) ────────────────
RECORD_MAX_S = float(os.environ.get("IRIS_BOARD_RECORD_MAX_S", "300"))
_recorder: Dict[str, Any] = {}


def recording_active() -> bool:
    t = _recorder.get("thread")
    return bool(t and t.is_alive())


def record_start(project_id: str, out_mp4: str, *, pace: Any = None, chrome: bool = True,
                 size=(1920, 1080), max_s: float = RECORD_MAX_S) -> None:
    """Start filming the live board in the background; the agent keeps working (its board
    changes play on the stage as they happen: plates arriving, IRIS's light, narration)."""
    if recording_active():
        raise StageError("a recording is already running (board_record action=stop first)")
    stop_evt = threading.Event()
    box: Dict[str, Any] = {}

    async def film(stage):
        await stage.prepare("fit", pace, chrome)
        return await stage.record([], max_s, out_mp4, stop_evt=stop_evt, max_s=max_s)

    def worker():
        try:
            box["info"] = run_stage(project_id, film, size=size)
        except Exception as exc:  # noqa: BLE001 - reported at stop
            box["error"] = f"{type(exc).__name__}: {exc}"
            logger.warning("[media] recording failed project=%s: %s", project_id, exc)

    t = threading.Thread(target=worker, name=f"board-record-{project_id}", daemon=True)
    _recorder.clear()
    _recorder.update({"thread": t, "stop": stop_evt, "box": box, "out": out_mp4, "project": project_id,
                      "t0": time.time()})
    t.start()


def record_stop(timeout: float = 240.0) -> Dict[str, Any]:
    t = _recorder.get("thread")
    if not t:
        raise StageError("no recording is running (board_record action=start first)")
    _recorder["stop"].set()
    t.join(timeout)
    if t.is_alive():
        raise StageError("the recording did not finish encoding in time")
    box = _recorder.get("box") or {}
    out = _recorder.get("out")
    _recorder.clear()
    if box.get("error"):
        raise StageError(box["error"])
    return dict(box.get("info") or {}, path=out)


def run_stage(project_id: str, fn: Callable[[Stage], Awaitable[Any]], size=(1920, 1080)) -> Any:
    """Open the stage for `project_id`, run `fn(stage)`, close it. Blocking: call
    from a worker thread (asyncio.to_thread). One stage at a time."""
    if not _lock.acquire(timeout=900):
        raise StageError("another recording holds the stage")
    try:
        return asyncio.run(_with_stage(project_id, fn, size))
    finally:
        _lock.release()
