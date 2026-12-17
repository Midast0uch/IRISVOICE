"""Title, feature and end cards in the IRIS field look (workspace hub D26).

Plain picture: a title designer with a fixed style book. The agent gives words
(headline, sub line, kicker); the look - ink field, slow dust, brand glow, the
spine line, the type - is fixed here, so every video looks like IRIS whoever
wrote the words (D26: the result does not depend on the model's taste).

Cards are deterministic: `render(t)` sets the whole picture for time t, the
headless page is stepped frame by frame (no dropped frames) and the JPEG frames
are piped into FFmpeg. Lower thirds are one transparent PNG that FFmpeg fades
in and out over a board shot.
"""
from __future__ import annotations

import asyncio
import html
import logging
import subprocess
from pathlib import Path
from typing import Any, Dict, Optional

from backend.workspace.media import chromium
from backend.workspace.media import ffmpeg as ff

logger = logging.getLogger(__name__)

BRAND = "#8fb2ff"
CARD_MAX_S = 12.0

_BASE_CSS = """
*{margin:0;box-sizing:border-box}
html,body{width:100%;height:100%;background:#04050c;overflow:hidden}
body{font-family:'Inter','Segoe UI Variable Display','Segoe UI',system-ui,sans-serif;color:#eef2ff}
#bg{position:absolute;inset:0}
.wrap{position:absolute;inset:0;display:flex;flex-direction:column;justify-content:center;padding:0 9vw}
.kick{font:500 22px/1 'Cascadia Mono','Consolas',monospace;letter-spacing:.32em;text-transform:uppercase;color:var(--b)}
.head{font-weight:650;font-size:92px;line-height:1.02;letter-spacing:-.025em;margin-top:26px;max-width:16ch}
.sub{font-size:34px;line-height:1.35;color:rgba(222,230,255,.72);margin-top:30px;max-width:34ch}
.spine{position:absolute;left:9vw;height:2px;top:calc(50% - 170px);background:linear-gradient(90deg,var(--b),transparent);box-shadow:0 0 18px var(--b)}
.mark{position:absolute;right:6vw;bottom:7vh;font:600 26px/1 'Inter','Segoe UI',sans-serif;letter-spacing:.42em;color:rgba(238,242,255,.82)}
.mark i{display:inline-block;width:10px;height:10px;border-radius:50%;background:var(--b);box-shadow:0 0 14px var(--b);margin-right:16px;vertical-align:middle}
.center .wrap{align-items:center;text-align:center}
.center .head{max-width:20ch}.center .sub{max-width:40ch}
.center .spine{left:calc(50% - 160px);width:320px}
"""

_JS = """
const B = getComputedStyle(document.documentElement).getPropertyValue('--b').trim() || '#8fb2ff';
const cv = document.getElementById('bg'), g = cv.getContext('2d');
cv.width = innerWidth; cv.height = innerHeight;
const R = (i,k) => { const x = Math.sin((i+k)*127.1)*43758.5453; return x - Math.floor(x) };
const dust = Array.from({length: 220}, (_, i) => ({x: R(i,0), y: R(i,9), z: .3 + R(i,7)*.9, r: .5 + R(i,3)*1.4}));
const ease = (x) => x <= 0 ? 0 : x >= 1 ? 1 : 1 - Math.pow(1 - x, 3);
function render(t) {
  const D = window.__dur;
  const W = cv.width, H = cv.height;
  g.fillStyle = '#04050c'; g.fillRect(0, 0, W, H);
  const gl = g.createRadialGradient(W*.62, H*.42, 0, W*.62, H*.42, W*.62);
  gl.addColorStop(0, B + '33'); gl.addColorStop(1, '#04050c00');
  g.fillStyle = gl; g.fillRect(0, 0, W, H);
  for (const d of dust) {
    const x = ((d.x*W + t*14*d.z) % W + W) % W, y = ((d.y*H - t*6*d.z) % H + H) % H;
    g.globalAlpha = .18 + .5*d.z*(.6 + .4*Math.sin(t*1.3 + d.x*20)); g.fillStyle = B;
    g.beginPath(); g.arc(x, y, d.r*d.z, 0, 6.283); g.fill();
  }
  g.globalAlpha = 1;
  const inA = ease(t / .9), out = 1 - ease((t - (D - .6)) / .6);
  const a = Math.min(inA, out);
  const set = (sel, k, dy) => { const e = document.querySelector(sel); if (!e) return;
    const p = Math.min(ease((t - k) / .9), out); e.style.opacity = p; e.style.transform = `translateY(${(1-p)*dy}px)` };
  set('.kick', .05, 14); set('.head', .18, 26); set('.sub', .42, 20); set('.mark', .6, 0);
  const sp = document.querySelector('.spine'); if (sp) { sp.style.width = (window.__center ? 320 : 360 * ease(t/1.2)) + 'px'; sp.style.opacity = a }
}
window.render = render;
"""


def _card_html(kind: str, headline: str, sub: str = "", kicker: str = "", brand: str = BRAND,
               duration: float = 4.0) -> str:
    center = kind in ("title", "end")
    e = html.escape
    return (f"<!doctype html><html style='--b:{e(brand)}'><head><meta charset='utf-8'><style>{_BASE_CSS}</style></head>"
            f"<body class='{'center' if center else ''}'><canvas id='bg'></canvas><div class='spine'></div>"
            f"<div class='wrap'>{f'<div class=kick>{e(kicker)}</div>' if kicker else ''}"
            f"<div class='head'>{e(headline)}</div>{f'<div class=sub>{e(sub)}</div>' if sub else ''}</div>"
            f"<div class='mark'><i></i>IRIS</div>"
            f"<script>window.__dur={float(duration)};window.__center={'true' if center else 'false'};{_JS}</script>"
            f"</body></html>")


_LOWER_CSS = """
*{margin:0;box-sizing:border-box}html,body{width:100%;height:100%;background:transparent}
body{font-family:'Inter','Segoe UI Variable Display','Segoe UI',system-ui,sans-serif}
.lt{position:absolute;left:64px;bottom:64px;max-width:980px;padding:26px 34px 28px;border-radius:18px;
 background:linear-gradient(180deg,rgba(8,10,22,.86),rgba(4,5,12,.9));border:1px solid rgba(160,190,255,.22);
 box-shadow:0 24px 80px rgba(0,0,0,.55),0 0 0 1px rgba(0,0,0,.3)}
.lt:before{content:'';position:absolute;left:34px;right:34px;top:-1px;height:2px;background:linear-gradient(90deg,var(--b),transparent);box-shadow:0 0 14px var(--b)}
.k{font:500 17px/1 'Cascadia Mono','Consolas',monospace;letter-spacing:.3em;text-transform:uppercase;color:var(--b)}
.h{font-weight:650;font-size:48px;line-height:1.08;letter-spacing:-.02em;color:#f2f5ff;margin-top:14px}
.s{font-size:25px;line-height:1.35;color:rgba(222,230,255,.74);margin-top:12px}
"""


def _lower_html(headline: str, sub: str = "", kicker: str = "", brand: str = BRAND) -> str:
    e = html.escape
    return (f"<!doctype html><html style='--b:{e(brand)}'><head><meta charset='utf-8'><style>{_LOWER_CSS}</style></head><body>"
            f"<div class='lt'>{f'<div class=k>{e(kicker)}</div>' if kicker else ''}<div class='h'>{e(headline)}</div>"
            f"{f'<div class=s>{e(sub)}</div>' if sub else ''}</div></body></html>")


async def _fresh(page, html_text: str) -> None:
    """A NEW document for each render. set_content alone keeps the page's script scope, so
    the second layer's `const` threw and only the first layer of a batch was placed
    (measured 2026-12-07, layer test: titles stuck at the top-left)."""
    await page.goto("about:blank")
    await page.set_content(html_text, wait_until="load")


async def _render_card(page, html_text: str, seconds: float, out_mp4: str, fps: int, size) -> None:
    await _fresh(page, html_text)
    n = int(round(seconds * fps))
    proc = subprocess.Popen(
        [ff.ffmpeg_bin(), "-hide_banner", "-loglevel", "error", "-y", "-f", "image2pipe", "-framerate", str(fps),
         "-c:v", "mjpeg", "-i", "-", "-vf", f"scale={size[0]}:{size[1]},{ff.VIDEO_PIX}", *ff.video_encoder(),
         "-an", out_mp4], stdin=subprocess.PIPE, stderr=subprocess.PIPE)
    try:
        for i in range(n):
            await page.evaluate("(t) => window.render(t)", i / fps)
            proc.stdin.write(await _shot(page, type="jpeg", quality=93))
        proc.stdin.close()
        err = await asyncio.to_thread(proc.stderr.read)
        rc = await asyncio.to_thread(proc.wait, 300)
    except BaseException:
        proc.kill()
        raise
    if rc != 0:
        raise ff.MediaError(f"card encode failed: {err.decode('utf-8', 'replace')[-400:]}")


async def render_cards(cards: list, size=(1920, 1080), fps: int = 30, brand: str = BRAND) -> None:
    """cards: [{kind: title|feature|end|lower, headline, sub, kicker, seconds, out}]
    Renders all in one headless browser (one launch for the whole video)."""
    from playwright.async_api import async_playwright

    async with async_playwright() as pw:
        browser = await pw.chromium.launch(headless=True, args=["--force-color-profile=srgb"], **chromium.launch_kwargs(pw))
        try:
            page = await browser.new_page(viewport={"width": size[0], "height": size[1]}, device_scale_factor=1)
            for c in cards:
                if c["kind"] == "lower":
                    await _fresh(page, _lower_html(c["headline"], c.get("sub", ""), c.get("kicker", ""), brand))
                    await page.screenshot(path=c["out"], type="png", omit_background=True)
                    continue
                secs = max(1.5, min(float(c.get("seconds", 4.0)), CARD_MAX_S))
                await _render_card(page, _card_html(c["kind"], c["headline"], c.get("sub", ""),
                                                    c.get("kicker", ""), brand, secs), secs, c["out"], fps, size)
        finally:
            await browser.close()


def brand_color() -> str:
    """The user's brand glow (the same color the hub uses), else the IRIS default."""
    try:
        import json
        from pathlib import Path

        cfg = json.loads((Path(__file__).resolve().parents[3] / "data" / "iris_config.json").read_text(encoding="utf-8"))
        for key in ("brand_color", "glow_color"):
            v = (cfg.get("ui") or {}).get(key) or cfg.get(key)
            if isinstance(v, str) and v.startswith("#") and len(v) in (4, 7):
                return v
    except Exception:  # noqa: BLE001 - the default look is fine
        pass
    return BRAND


# ── motion graphics: any HTML/CSS/JS animation, filmed frame by frame ──────
GRAPHIC_MAX_S = 30.0
PROGRAM_MAX_S = 60.0      # a code plate: one continuous film (2026-12-16)
# Measure the drawn glyphs in screen space during the existing render. A moving
# entrance can cross the safe edge briefly, so report only sustained overruns.
_FILM_TEXT = """() => {
  const runs = new Map(), proto = CanvasRenderingContext2D.prototype
  // Source times, not Reel times. A continuous flight crosses a midpoint in either direction.
  const stops = []
  let truncated = false
  window.__recordFlight = depth => {
    const at = window.__filmTime, index = Math.round(depth)
    if (!Number.isFinite(at) || !Number.isSafeInteger(index) || index < 0) return
    const prev = stops[stops.length - 1]
    if (prev && prev.index === index && at - prev.last < .1) { prev.last = at; return }
    if (stops.length >= 32) { truncated = true; return }
    stops.push({index, at, last:at})
  }
  Object.defineProperty(window, '__flightTimes', {value: () => ({stops, truncated})})
  for (const method of ['fillText', 'strokeText']) {
    const draw = proto[method]
    proto[method] = function(text, x, y, maxWidth) {
      const result = draw.apply(this, arguments)
      if (!this.canvas.isConnected || this.canvas.hidden || this.globalAlpha < .5 ||
          typeof text !== 'string' || !text.trim() || !(window.__filmTime >= 0)) return result
      const m = this.measureText(text), t = this.getTransform(), W = innerWidth, H = innerHeight
      const scale = maxWidth > 0 && m.width > maxWidth ? maxWidth / m.width : 1
      const pts = []
      for (const dx of [-m.actualBoundingBoxLeft, m.actualBoundingBoxRight])
        for (const dy of [-m.actualBoundingBoxAscent, m.actualBoundingBoxDescent])
          pts.push(t.transformPoint({x:+x+dx*scale, y:+y+dy}))
      for (const [side, gap] of [['left', p=>p.x/W], ['right', p=>1-p.x/W],
                                 ['top', p=>p.y/H], ['bottom', p=>1-p.y/H]]) {
        const over = .04 - Math.min(...pts.map(gap))
        if (!(over > 0 && over < 1)) continue
        const key = side + ':' + text.slice(0,60), time = window.__filmTime
        if (!runs.has(key) && runs.size >= 64) continue
        let run = runs.get(key)
        if (!run || time-run.last > .1) runs.set(key, run={start:time,side,text:text.slice(0,60)})
        run.last = time
        if (time-run.start >= .5 && !window.__filmEdge)
          window.__filmEdge = JSON.stringify(run.text)+' at '+time.toFixed(1)+' s crosses the '+side+
            ' safe edge. Move inward by '+Math.ceil(over*(side==='left'||side==='right'?W:H))+' px or reduce type.'
      }
      return result
    }
  }
}"""
_STEP_JS = """(t) => {
  window.__filmTime = t
  for (const a of document.getAnimations()) { a.pause(); a.currentTime = t * 1000 }
  if (typeof window.render === 'function') return Promise.resolve(window.render(t)).then(() => undefined)
}"""


MOTION_KIT = Path(__file__).resolve().parents[3] / "lib" / "workspace" / "motion" / "iris-motion.js"
_kit_cache: Dict[str, Any] = {}


def with_motion_kit(html_text: str) -> str:
    """Put the IRIS motion kit (window.M: ease, stagger, splitText, drawPath, spring, counter,
    timeline + seek, play) into a graphic page before its own scripts, so the model composes
    motion instead of hand-writing every tween. A page without <head> gets it first."""
    try:
        mt = MOTION_KIT.stat().st_mtime
        if _kit_cache.get("mtime") != mt:
            js = MOTION_KIT.read_text(encoding="utf-8")
            if "</script" in js.lower():      # would close the inline tag early
                raise OSError("the motion kit contains </script")
            _kit_cache.update(mtime=mt, js=js)
    except OSError as exc:
        logger.warning("[media] motion kit missing: %s", exc)
        return html_text
    tag = "<script>" + _kit_cache["js"] + "</script>"
    low = html_text.lower()
    i = low.find("<head>")
    if i >= 0:
        return html_text[:i + 6] + tag + html_text[i + 6:]
    i = low.find("<html")
    if i >= 0:
        j = low.find(">", i)
        return html_text[:j + 1] + tag + html_text[j + 1:]
    return tag + html_text


async def _shot(page, **kw) -> bytes:
    """One screenshot; one retry. Run A5 (2026-12-07): the headless shell answered
    'Unable to capture screenshot' once mid-render and the whole clip was lost."""
    try:
        return await page.screenshot(**kw)
    except Exception as exc:  # noqa: BLE001 - one retry, then the error stands
        logger.warning("[media] screenshot retry: %s", str(exc)[:160])
        await asyncio.sleep(0.3)
        return await page.screenshot(**kw)


async def _render_graphic(page, html_text: str, seconds: float, out: str, fps: int, size, transparent: bool,
                          code_plate: bool = False, inspection=None, motion_review=None) -> Optional[str]:
    await _fresh(page, html_text)
    # a page that loads things first (the 3D scene: modules, models; a program: its pictures) says when it is ready
    await page.wait_for_function("() => window.__sceneReady !== false", timeout=120000)
    if code_plate and not await page.evaluate("typeof window.render === 'function'"):
        raise ValueError(await page.evaluate("window.__sceneError || 'Define window.render(t) on the code plate'"))
    if await page.evaluate("() => window.__sceneError || null"):
        raise RuntimeError("scene failed to load: " + str(await page.evaluate("() => window.__sceneError")))
    try:
        await page.evaluate("() => document.fonts && document.fonts.ready")
    except Exception:  # noqa: BLE001 - fonts are a nicety
        pass
    n = int(round(seconds * fps))
    if code_plate:
        await page.evaluate(_FILM_TEXT)
    lossless_input = transparent or inspection is not None
    checks = {round(i*(n-1)/12) for i in range(13)} if inspection is not None else set()
    if transparent:
        enc = ["-c:v", "png", "-pix_fmt", "rgba"]            # alpha kept (MOV + PNG, LGPL)
    else:
        enc = [*ff.video_encoder()]
    proc = subprocess.Popen(
        [ff.ffmpeg_bin(), "-hide_banner", "-loglevel", "error", "-y", "-f", "image2pipe", "-framerate", str(fps),
         "-c:v", "png" if lossless_input else "mjpeg", "-i", "-",
         "-vf", f"scale={size[0]}:{size[1]}" + ("" if transparent else "," + ff.VIDEO_PIX), *enc, "-an", out],
        stdin=subprocess.PIPE, stderr=subprocess.PIPE)
    previous = None
    texts: dict = {}
    try:
        for i in range(n):
            await asyncio.wait_for(page.evaluate(_STEP_JS, i / fps), timeout=45)
            if lossless_input:
                frame = await _shot(page, type="png", omit_background=transparent)
                if inspection is not None and inspection.get("frame") == 0 and i == 1:
                    inspection["neighbor"] = frame
                if i in checks:
                    try:
                        view = await page.evaluate("window.__textureView()")
                        score = (view.get("peak") or {}).get("pixels_per_texel", 0)
                        best = (inspection.get("peak") or {}).get("pixels_per_texel", 0)
                        if score > best or (not best and i == round((n-1)/2)):
                            inspection.update(view, frame=i, time=i/fps, reference=frame, neighbor=previous)
                        for row in await page.evaluate("window.__textView ? window.__textView(false) : []"):
                            seen = texts.get(row["object_id"])
                            if seen is None or ((row["visible"], not row.get("flush"))
                                                > (seen["visible"], not seen.get("flush"))):
                                texts[row["object_id"]] = dict(row, time=i / fps)
                        inspection["frames_checked"] = inspection.get("frames_checked", 0) + 1
                    except Exception as exc:  # Inspection cannot invalidate a usable render.
                        inspection["unavailable"] = str(exc)[:160]
                        checks.clear()
                if inspection is not None:
                    previous = frame
                proc.stdin.write(frame)
            else:
                proc.stdin.write(await _shot(page, type="jpeg", quality=93))
        proc.stdin.close()
        if texts:   # a text that is seen at some moment is fine
            try:
                for oid, seen in texts.items():
                    if seen["visible"] < .75 or seen.get("flush"):
                        await page.evaluate(_STEP_JS, seen["time"])
                        for row in await page.evaluate("window.__textView(true)"):
                            if row["object_id"] == oid:
                                seen.update({k: row.get(k) for k in ("clear_at", "in_front_at")})
                inspection["texts"] = list(texts.values())
            except Exception as exc:  # Inspection cannot invalidate a usable render.
                inspection["unavailable"] = str(exc)[:160]
        err = await asyncio.to_thread(proc.stderr.read)
        rc = await asyncio.to_thread(proc.wait, 600)
    except BaseException:
        if proc.poll() is None:
            proc.kill()
        await asyncio.to_thread(proc.wait)
        raise
    if rc != 0 or not Path(out).is_file() or Path(out).stat().st_size == 0:
        raise ff.MediaError(f"graphic encode failed (rc={rc}, {n} frames): {err.decode('utf-8', 'replace')[-400:]}")
    if code_plate:
        edge, flight, timing = await page.evaluate("""[
            ...[window.__filmEdge, window.__flightReview].map(
                value => typeof value === 'string' ? value.slice(0,240) : null),
            window.__flightTimes()]""")
        if motion_review is not None:
            if flight:
                motion_review["warning"] = flight
            if timing["stops"]:
                motion_review["camera"] = timing
        return edge


async def render_graphic(html_text: str, seconds: float, out: str, size=(1920, 1080), fps: int = 30,
                         transparent: bool = True, gl: bool = False, code_plate: bool = False, inspection=None,
                         motion_review=None) -> Optional[str]:
    """Film an HTML page frame by frame. CSS animations and transitions are stepped
    exactly (Web Animations API); a page may also define window.render(t). With
    `transparent`, the page background is see-through and the clip keeps alpha
    (MOV/PNG) for use as an overlay."""
    from playwright.async_api import async_playwright

    # A scene accepts 0.1 s. Stretching it to a graphic's minimum adds
    # frames after the requested cut and shifts the downstream timeline.
    seconds = max(0.1 if gl else 0.2, min(float(seconds), PROGRAM_MAX_S if code_plate else GRAPHIC_MAX_S))
    async with async_playwright() as pw:
        browser = await chromium.launch_renderer(pw, gl or code_plate)
        try:
            page = await browser.new_page(viewport={"width": size[0], "height": size[1]}, device_scale_factor=1)
            # no network: a graphic is self-contained (fonts from the system, images as data: URLs)
            if gl:   # the scene page loads three.js modules and model files from a local origin
                from backend.workspace.media.scene3d import route as _scene_route

                await page.route("**/*", _scene_route)
            else:
                await page.route("**/*", lambda r: r.abort() if not r.request.url.startswith(("data:", "about:")) else r.continue_())
            return await _render_graphic(page, html_text if gl or code_plate else with_motion_kit(html_text),
                                         seconds, out, fps, size, transparent, code_plate, inspection, motion_review)
        finally:
            await browser.close()


# ── text animation presets (the same renderer, ready-made styles) ──────────
TEXT_STYLES = ("headline", "lower", "kinetic", "typewriter", "label", "counter", "callout", "subtitle")
TEXT_ANIMS = ("rise", "fade", "scale", "slide", "blur", "none")


def text_html(text: str, style: str = "headline", *, sub: str = "", kicker: str = "", anim: str = "rise",
              position: str = "center", brand: str = BRAND, seconds: float = 4.0, color: str = "#f2f5ff",
              size_px: Optional[int] = None) -> str:
    """A transparent HTML text layer in the IRIS look, animated in and out with CSS."""
    e = html.escape
    pos = {"center": "align-items:center;justify-content:center;text-align:center",
           "left": "align-items:center;justify-content:flex-start;padding-left:8vw",
           "bottom": "align-items:flex-end;justify-content:center;padding-bottom:8vh;text-align:center",
           "bottom-left": "align-items:flex-end;justify-content:flex-start;padding:0 0 8vh 5vw",
           "top": "align-items:flex-start;justify-content:center;padding-top:8vh;text-align:center",
           "top-left": "align-items:flex-start;justify-content:flex-start;padding:6vh 0 0 5vw"}.get(position, "align-items:center;justify-content:center")
    out_at = max(0.4, seconds - 0.55)
    enter = {"rise": "from{opacity:0;transform:translateY(34px)}to{opacity:1;transform:none}",
             "fade": "from{opacity:0}to{opacity:1}",
             "scale": "from{opacity:0;transform:scale(.86)}to{opacity:1;transform:none}",
             "slide": "from{opacity:0;transform:translateX(-60px)}to{opacity:1;transform:none}",
             "blur": "from{opacity:0;filter:blur(18px)}to{opacity:1;filter:none}",
             "none": "from{opacity:1}to{opacity:1}"}.get(anim, "from{opacity:0}to{opacity:1}")
    fs = size_px or {"headline": 96, "lower": 46, "kinetic": 92, "typewriter": 64, "label": 30,
                     "counter": 150, "callout": 40, "subtitle": 40}.get(style, 80)
    css = (f"*{{margin:0;box-sizing:border-box}}html,body{{width:100%;height:100%;background:transparent}}"
           f"body{{display:flex;{pos};font-family:'Inter','Segoe UI Variable Display','Segoe UI',system-ui,sans-serif;color:{e(color)}}}"
           f"@keyframes in{{{enter}}}@keyframes out{{to{{opacity:0;transform:translateY(-12px)}}}}"
           f".t{{animation:in .8s cubic-bezier(.2,.8,.2,1) both,out .5s ease-in {out_at:.2f}s forwards}}"
           f".k{{font:500 {max(14, fs // 4)}px/1 'Cascadia Mono',Consolas,monospace;letter-spacing:.3em;text-transform:uppercase;color:{e(brand)};margin-bottom:{fs // 4}px}}"
           f".h{{font-weight:680;font-size:{fs}px;line-height:1.04;letter-spacing:-.025em;text-shadow:0 6px 40px rgba(0,0,0,.45)}}"
           f".s{{font-size:{max(18, int(fs * .36))}px;line-height:1.35;opacity:.78;margin-top:{fs // 4}px;max-width:36ch}}")
    k = f"<div class='k'>{e(kicker)}</div>" if kicker else ""
    s = f"<div class='s'>{e(sub)}</div>" if sub else ""
    if style == "kinetic":
        words = text.split()
        spans = "".join(f"<span style='display:inline-block;animation:in .55s cubic-bezier(.2,.8,.2,1) {0.12 + i * .16:.2f}s both'>{e(w)}&nbsp;</span>" for i, w in enumerate(words))
        body = f"<div class='t' style='animation-name:none,out'>{k}<div class='h'>{spans}</div>{s}</div>"
    elif style == "typewriter":
        n = max(1, len(text))
        dur = min(seconds * .6, .045 * n)
        css += (f"@keyframes type{{from{{width:0}}to{{width:{n}ch}}}}@keyframes caret{{50%{{border-color:transparent}}}}"
                f".tw{{font:500 {fs}px/1.2 'Cascadia Mono',Consolas,monospace;white-space:nowrap;overflow:hidden;width:{n}ch;"
                f"border-right:.08em solid {e(brand)};animation:type {dur:.2f}s steps({n}) both,caret .8s step-end infinite}}")
        body = f"<div class='t'>{k}<div class='tw'>{e(text)}</div>{s}</div>"
    elif style == "counter":
        try:
            target = float(text.replace(",", ""))
        except ValueError:
            target = 0.0
        body = (f"<div class='t'>{k}<div class='h' id='n'>0</div>{s}</div><script>const T={target};"
                f"const dec={len(text.split('.')[1]) if '.' in text else 0};"
                f"window.render=(t)=>{{const p=Math.min(1,t/{max(0.6, seconds * .55):.2f});const q=1-Math.pow(1-p,3);"
                f"document.getElementById('n').textContent=(T*q).toLocaleString('en-US',{{minimumFractionDigits:dec,maximumFractionDigits:dec}})}}</script>")
    elif style in ("lower", "callout", "subtitle", "label"):
        box = {"lower": "padding:24px 32px 26px;border-radius:18px;background:linear-gradient(180deg,rgba(8,10,22,.86),rgba(4,5,12,.9));border:1px solid rgba(160,190,255,.22);box-shadow:0 24px 80px rgba(0,0,0,.55)",
               "callout": f"padding:16px 22px;border-radius:14px;background:rgba(8,10,22,.9);border:1px solid {e(brand)};box-shadow:0 0 30px {e(brand)}55",
               "subtitle": "padding:8px 18px;border-radius:10px;background:rgba(0,0,0,.62)",
               "label": f"padding:10px 16px;border-radius:999px;background:rgba(8,10,22,.85);border:1px solid {e(brand)}88"}[style]
        body = f"<div class='t' style='{box}'>{k}<div class='h' style='font-size:{fs}px;font-weight:{600 if style != 'subtitle' else 500}'>{e(text)}</div>{s}</div>"
    else:
        body = f"<div class='t'>{k}<div class='h'>{e(text)}</div>{s}</div>"
    return f"<!doctype html><html><head><meta charset='utf-8'><style>{css}</style></head><body>{body}</body></html>"


async def render_graphics(jobs: list, size=(1920, 1080), fps: int = 30) -> None:
    """[{html, seconds, out}] -> transparent clips, all in ONE headless browser."""
    from playwright.async_api import async_playwright

    async with async_playwright() as pw:
        browser = await pw.chromium.launch(headless=True, args=["--force-color-profile=srgb"],
                                           **chromium.launch_kwargs(pw))
        try:
            page = await browser.new_page(viewport={"width": size[0], "height": size[1]}, device_scale_factor=1)
            await page.route("**/*", lambda r: r.abort() if not r.request.url.startswith(("data:", "about:")) else r.continue_())
            for j in jobs:
                await _render_graphic(page, j["html"], max(0.2, min(float(j["seconds"]), GRAPHIC_MAX_S)),
                                      j["out"], fps, size, True)
        finally:
            await browser.close()


async def render_stills(items: list, size=(1920, 1080)) -> None:
    """[{html, out}] -> transparent PNGs (subtitles and lower thirds at export)."""
    from playwright.async_api import async_playwright

    async with async_playwright() as pw:
        browser = await pw.chromium.launch(headless=True, args=["--force-color-profile=srgb"], **chromium.launch_kwargs(pw))
        try:
            page = await browser.new_page(viewport={"width": size[0], "height": size[1]}, device_scale_factor=1)
            for it in items:
                await _fresh(page, it["html"])
                await page.evaluate("() => { for (const a of document.getAnimations()) { a.pause(); a.currentTime = 2000 } }")
                await page.screenshot(path=it["out"], type="png", omit_background=True)
        finally:
            await browser.close()
