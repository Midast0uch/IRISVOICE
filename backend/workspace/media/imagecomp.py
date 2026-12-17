"""The image plate's compositor (workspace hub T8.2, REQ-25 AC1, D28).

Plain picture: a layered design file, like a Photoshop or Figma frame. The plate's body is
a JSON program - a canvas and a stack of layers - and this module draws it in ONE page of
the headless browser, so layers really blend with each other (CSS mix-blend-mode), masks
cut them (CSS mask), and filters adjust each one (blur, brightness, contrast, saturate,
hue, drop shadow, glow). The same layer kinds as the video's layers (layers.py).

Program:
  {"image": 1, "w": 1080, "h": 1350, "bg": "#04050c" | {"gradient": ["#0b1020", "#2a1b5e"], "angle": 135},
   "layers": [{"id": "l1", "type": "text|image|shape|html", "x": .5, "y": .5, "w": .8, "h": .2,
               "scale": 1, "rotation": 0, "opacity": 1, "blend": "normal|multiply|screen|overlay|...",
               "effects": {...}, "mask": {"shape": "circle|rounded|fade-bottom|fade-top|fade-left|fade-right",
                                          "radius": 40}, "crop": [l, t, r, b] (fractions), "hidden": false, ...}]}
"""
from __future__ import annotations

import html as _html
import json
import logging
import math
import re
from pathlib import Path
from typing import Any, Dict, List, Optional

from backend.workspace.media import layers as lay

logger = logging.getLogger(__name__)

BLENDS_CSS = {"normal": "normal", "multiply": "multiply", "screen": "screen", "overlay": "overlay",
              "lighten": "lighten", "darken": "darken", "add": "plus-lighter", "difference": "difference",
              "color-dodge": "color-dodge", "soft-light": "soft-light", "hard-light": "hard-light"}
MASKS = ("circle", "rounded", "fade-bottom", "fade-top", "fade-left", "fade-right")
CANVAS_MAX = 8192


def _bg_css(bg: Any) -> str:
    if isinstance(bg, dict) and bg.get("gradient"):
        cols = ", ".join(_html.escape(str(c)) for c in bg["gradient"])
        if bg.get("radial"):
            return f"radial-gradient(circle at 50% 40%, {cols})"
        return f"linear-gradient({float(bg.get('angle', 135))}deg, {cols})"
    return _html.escape(str(bg or "transparent"))


def _mask_css(mask: Dict[str, Any]) -> str:
    shp = mask.get("shape")
    if shp == "circle":
        return "clip-path:circle(50% at 50% 50%);"
    if shp == "rounded":
        return f"clip-path:inset(0 round {float(mask.get('radius', 40))}px);"
    d = {"fade-bottom": "to bottom", "fade-top": "to top", "fade-left": "to left", "fade-right": "to right"}.get(shp)
    if d:
        g = f"linear-gradient({d}, #000 {float(mask.get('from', 55))}%, transparent)"
        return f"-webkit-mask-image:{g};mask-image:{g};"
    return ""


def _filter_css(fx: Dict[str, Any], brand: str) -> str:
    fl = []
    if fx.get("blur"):
        fl.append(f"blur({float(fx['blur'])}px)")
    for k, css in (("brightness", "brightness"), ("contrast", "contrast"), ("saturate", "saturate")):
        if fx.get(k) is not None:
            fl.append(f"{css}({float(fx[k])})")
    if fx.get("hue"):
        fl.append(f"hue-rotate({float(fx['hue'])}deg)")
    if fx.get("grayscale"):
        fl.append(f"grayscale({float(fx['grayscale'])})")
    if fx.get("sepia"):
        fl.append(f"sepia({float(fx['sepia'])})")
    if fx.get("invert"):
        fl.append(f"invert({float(fx['invert'])})")
    if fx.get("shadow"):
        s = float(fx["shadow"])
        fl.append(f"drop-shadow(0 {10 * s:.0f}px {30 * s:.0f}px rgba(0,0,0,{.7 * s:.2f}))")
    if fx.get("glow"):
        fl.append(f"drop-shadow(0 0 {26 * float(fx['glow']):.0f}px {brand})")
    return f"filter:{' '.join(fl)};" if fl else ""


def compose_html(program: Dict[str, Any], brand: str = "#8fb2ff") -> str:
    """One page that draws the whole picture at its canvas size."""
    W, H = int(program.get("w", 1920)), int(program.get("h", 1080))
    parts: List[str] = []
    for ly in program.get("layers") or []:
        if ly.get("hidden"):
            continue
        if ly.get("type") == "image":
            ly = dict(ly, _data=lay._data_url(str(ly["src"])))
        content = lay._content(ly, W, H, brand)
        x, y = float(ly.get("x", .5)) * W, float(ly.get("y", .5)) * H
        tr = (f"transform:translate({x}px,{y}px) translate(-50%,-50%) "
              f"rotate({float(ly.get('rotation', 0))}deg) scale({float(ly.get('scale', 1))});")
        crop = ""
        if ly.get("crop"):
            l, t, r, b = (float(v) * 100 for v in ly["crop"])
            crop = f"clip-path:inset({t}% {r}% {b}% {l}%);"
        mask = _mask_css(ly.get("mask") or {})
        if crop and mask.startswith("clip-path:"):
            # Two clip paths on one element override each other. Clip the
            # original box first, then intersect it with the outer crop.
            content = f'<div style="{mask}">{content}</div>'
            mask = ""
        style = (f"position:absolute;left:0;top:0;{tr}opacity:{float(ly.get('opacity', 1))};"
                 f"mix-blend-mode:{BLENDS_CSS.get(ly.get('blend') or 'normal', 'normal')};"
                 f"{_filter_css(ly.get('effects') or {}, brand)}{mask}{crop}")
        parts.append(f"<div data-id='{_html.escape(str(ly.get('id', '')))}' style=\"{style}\">{content}</div>")
    css = ("*{margin:0;box-sizing:border-box}html,body{width:100%;height:100%;overflow:hidden;background:transparent}"
           f"#C{{position:relative;width:{W}px;height:{H}px;overflow:hidden;background:{_bg_css(program.get('bg'))};"
           "isolation:isolate}"
           ".k{font:500 20px/1 'Cascadia Mono',Consolas,monospace;letter-spacing:.3em;text-transform:uppercase;margin-bottom:14px}"
           ".h{line-height:1.05;letter-spacing:-.02em}"
           ".s{font-size:28px;line-height:1.35;opacity:.8;margin-top:14px}")
    return (f"<!doctype html><html><head><meta charset='utf-8'><style>{css}</style>{program.get('styles', '')}</head><body>"
            f"<div id='C'>{''.join(parts)}</div></body></html>")


def validate(program: Dict[str, Any]) -> List[str]:
    errs = []
    W, H = int(program.get("w", 0) or 0), int(program.get("h", 0) or 0)
    if not (16 <= W <= CANVAS_MAX and 16 <= H <= CANVAS_MAX):
        errs.append(f"w/h: 16..{CANVAS_MAX}")
    for i, ly in enumerate(program.get("layers") or []):
        p = f"layers[{i}]"
        if ly.get("type") not in lay.LAYER_TYPES:
            errs.append(f"{p}.type: one of {list(lay.LAYER_TYPES)}")
        if ly.get("blend") and ly["blend"] not in BLENDS_CSS:
            errs.append(f"{p}.blend: one of {list(BLENDS_CSS)}")
        if ly.get("effects") is not None:
            effects = ly["effects"]
            if not isinstance(effects, dict):
                errs.append(f"{p}.effects: give a map such as {{'hue': 30}}")
            else:
                for key, value in effects.items():
                    if key not in ("blur", "brightness", "contrast", "saturate", "hue", "grayscale", "sepia",
                                   "invert", "shadow", "glow"):
                        errs.append(f"{p}.effects.{key}: unknown filter. Use hue in degrees for a color shift.")
                        continue
                    if value is None:
                        continue
                    try:
                        amount = float(value)
                    except (ValueError, TypeError, OverflowError):
                        amount = math.nan
                    if not math.isfinite(amount) or (key != "hue" and amount < 0):
                        errs.append(f"{p}.effects.{key}: use a finite number, nonnegative except for hue")
        if ly.get("type") == "shape" and ly.get("shape") and ly["shape"] not in lay.SHAPES:
            errs.append(f"{p}.shape: one of {list(lay.SHAPES)}")
        st = ly.get("style")
        if ly.get("type") == "shape" and isinstance(st, dict) and any(k in st for k in ("fill", "color", "background")):
            # A shape paints from its own fill/stroke; a color in style was accepted and drawn
            # nowhere (live iris-496: the "dark green background" edit saved style.fill, the
            # poster stayed #2a2a2a and the reply said it was done).
            paint = next(st[k] for k in ("fill", "background", "color") if k in st)
            errs.append(f"{p}.style: a shape is painted by fill and stroke, not style; set fill instead: "
                        f"fill={paint!r} beside layer, without style")
        m = (ly.get("mask") or {}).get("shape")
        if m and m not in MASKS:
            errs.append(f"{p}.mask.shape: one of {list(MASKS)}")
        if ly.get("crop") and (len(ly["crop"]) != 4 or any(not 0 <= float(v) < 1 for v in ly["crop"])):
            errs.append(f"{p}.crop: [left, top, right, bottom] fractions 0..1")
    return errs


_CODE_RUNTIME = """(() => {
const layers = new Map()
window.iris = {width:innerWidth, height:innerHeight,
clip(ref) {throw Error("iris.clip needs one video plate address or media name as plain quoted text, got "+ref)},
picture(ref) {throw Error("iris.picture needs one plate address or media name as plain quoted text, got "+ref)},
// Coordinate-based value noise. Sampling order and frame rate cannot change a mark.
noise(seed=0) {
  if(!Number.isSafeInteger(seed)) throw Error('Use an integer noise seed')
  function hash(x,y) {
    let h=Math.imul(x,0x1f123bb5)^Math.imul(y,0x5f356495)^seed
    h=Math.imul(h^(h>>>16),0x7feb352d)
    h=Math.imul(h^(h>>>15),0x846ca68b)
    return ((h^(h>>>16))>>>0)/4294967295
  }
  return (x,y,octaves=1)=>{
    if(!Number.isInteger(octaves)||octaves<1||octaves>10) throw Error('Use 1 to 10 noise octaves')
    let value=0,weight=1,total=0
    for(let i=0;i<octaves;i++){
      const a=Math.floor(x),b=Math.floor(y),u=x-a,v=y-b
      const f=u*u*(3-2*u),g=v*v*(3-2*v)
      const lo=hash(a,b)*(1-f)+hash(a+1,b)*f,hi=hash(a,b+1)*(1-f)+hash(a+1,b+1)*f
      value+=weight*(lo+(hi-lo)*g)
      total+=weight
      weight*=.5
      x=x*2+17
      y=y*2-31
    }
    return value/total
  }
},
paint(name,sample) {
  const canvas=iris.layer(name),ctx=canvas.getContext('2d')
  if(!ctx) throw Error(name+' already uses WebGL. Use a separate paint layer.')
  const {width:w,height:h}=canvas,frame=ctx.createImageData(w,h),pixels=frame.data
  for(let y=0,i=0;y<h;y++) for(let x=0;x<w;x++){
    const c=sample((x+.5)/w,(y+.5)/h,x,y)
    if(!c || !Number.isFinite(c[0]+c[1]+c[2]+(c[3]??255)))
      throw Error(name+' needs [r,g,b] or [r,g,b,a] at '+x+','+y)
    pixels[i++]=c[0]; pixels[i++]=c[1]; pixels[i++]=c[2]; pixels[i++]=c[3]??255
  }
  ctx.putImageData(frame,0,0)
  return ctx
},
layer(name) {
  if (typeof name !== 'string' || !name.trim() || name.length>80) throw Error('Give the layer a short name')
  if (layers.has(name)) return layers.get(name)
  if (layers.size >= 16 || (layers.size+1)*innerWidth*innerHeight > 33554432)
    throw Error('Use fewer layers or a smaller canvas (16 layers, 32 megapixels total)')
  const canvas=document.createElement('canvas')
  canvas.width=innerWidth
  canvas.height=innerHeight
  layers.set(name,canvas)
  document.body.appendChild(canvas)
  return canvas
}}
window.collectLayers=async t=>{
  await window.__pictures
  if(window.__sceneError) throw Error(window.__sceneError)
  if(typeof window.render==='function') await window.render(t)
  return [...layers].map(([name,c])=>{
    if(c.width!==iris.width || c.height!==iris.height)
      throw Error(name+' must use iris.width and iris.height')
    return [name,c.toDataURL('image/png').split(',')[1],c.hidden]
  })
}
})()"""


_PICTURE_RE = re.compile(r"""iris\.picture\(\s*(['"`])([^'"`$]{1,300})\1\s*\)""")
PICTURES_MAX = 12
_CLIP_RE = re.compile(r"""iris\.clip\(\s*(['"`])([^'"`$]{1,300})\1\s*\)""")
CLIPS_MAX, CLIP_MAX_S, CLIP_FPS, CLIP_W = 4, 8.0, 15, 1280
FILM_JS = Path(__file__).resolve().parents[3] / "lib" / "workspace" / "motion" / "iris-film.js"


def program_pictures(source: str) -> List[str]:
    """The picture plates a program draws: every iris.picture('...') it names."""
    return list(dict.fromkeys(m.group(2).strip() for m in _PICTURE_RE.finditer(source)))


def program_clips(source: str) -> List[str]:
    """The video plates a program draws: every iris.clip('...') it names."""
    return list(dict.fromkeys(m.group(2).strip() for m in _CLIP_RE.finditer(source)))


# The program starts when its pictures are decoded, so it can draw and measure them at once.
_PICTURES_JS = """window.__sceneReady=false
// One after another: twelve 4K plates decoded at once made the browser refuse a sound one (2026-12-16), and the
// error named a picture that was fine. Only a picture that does not load at all is refused.
const load=(ref,url)=>new Promise((done,fail)=>{
  const image=new Image()
  image.onload=async()=>{ try { await image.decode() } catch(e) {} image.naturalWidth?done(image):image.onerror() }
  image.onerror=()=>fail(Error(ref+' is not a picture this page can draw'))
  image.src=url
})
window.__pictures=(async()=>{
  const list=[]
  for(const [ref,url] of Object.entries(PICS)) list.push([ref,await load(ref,url)])
  for(const [ref,c] of Object.entries(CLIPS)){ const frames=[]; for(const u of c.frames) frames.push(await load(ref,u)); list.push([ref,{fps:c.fps,frames}]) }
  return list
})().then(list=>{
  const known=new Map(list)
  iris.clip=ref=>{
    const c=known.get(String(ref).trim())
    if(!c||!c.frames) throw Error('iris.clip: '+ref+' was not loaded. Write its address as plain quoted text.')
    const n=c.frames.length
    return {seconds:n/c.fps,width:c.frames[0].width,height:c.frames[0].height,
      at:(t,loop=true)=>{const i=Math.floor(t*c.fps); return c.frames[loop?((i%n)+n)%n:Math.min(n-1,Math.max(0,i))]}}
  }
  iris.picture=ref=>{
    const image=known.get(String(ref).trim())
    if(!image) throw Error('iris.picture: '+ref+' was not loaded. Write its address as plain quoted text.')
    return image
  }
  const program=document.createElement('script'); program.textContent=SOURCE
  document.body.appendChild(program)
}).catch(e=>{window.__sceneError=String(e.message||e)}).finally(()=>{window.__sceneReady=true})"""


def _film_js() -> str:
    js = FILM_JS.read_text(encoding="utf-8")
    if "</script" in js.lower():      # would close the inline tag early
        raise OSError("iris-film.js contains </script")
    return js


def code_page(source: str, pictures: Optional[Dict[str, str]] = None, clips: Optional[Dict[str, Any]] = None) -> str:
    """One offline Three.js runtime for individual layers and frame-accurate movies.
    `pictures`: {reference: data URL} for iris.picture; `clips`: {reference: {fps, frames: [data URL]}} for iris.clip."""
    from backend.workspace.media.scene3d import THREE_JS

    return ("""<!doctype html><meta charset="utf-8"><meta http-equiv="Content-Security-Policy"
        content="default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; img-src data: blob:">
        <style>body{margin:0;overflow:hidden}canvas{position:absolute;inset:0;width:100%;height:100%;object-fit:contain}</style><body>
        <script>window.onerror = msg => {window.__sceneError=String(msg)}</script>"""
        + "<script>" + THREE_JS.read_text(encoding="utf-8") + "</script><script>" + _CODE_RUNTIME
        + "</script><script>" + _film_js() + "</script><script>" + (
            "{const PICS=" + json.dumps(pictures or {}).replace("</", "<\\/") + ",CLIPS=" + json.dumps(clips or {}) + ",SOURCE="
            + json.dumps(source).replace("</", "<\\/") + "\n" + _PICTURES_JS + "}"
            if pictures or clips else source.replace("</script", "<\\/script")) + "</script>")


async def code_layers(source: str, w: int, h: int, t: float, pictures: Optional[Dict[str, str]] = None,
                      clips: Optional[Dict[str, Any]] = None):
    """A code plate draws named transparent canvases. No server-side JS execution."""
    import asyncio
    import base64
    from playwright.async_api import async_playwright
    from backend.workspace.media import chromium

    async with async_playwright() as pw:
        br = await chromium.launch_renderer(pw, True)
        try:
            pg = await br.new_page(viewport={"width": w, "height": h}, service_workers="block")
            await pg.route("**/*", lambda route: route.abort())
            errors = []
            pg.on("pageerror", lambda err: errors.append(str(err)[:300]) if not errors else None)
            pg.on("console", lambda msg: errors.append(msg.text[:300]) if msg.type == "error" and not errors else None)

            async def draw():
                await pg.set_content(code_page(source, pictures, clips))
                return await pg.evaluate("t => window.collectLayers(t)", t)
            layers = await asyncio.wait_for(draw(), timeout=45)
            if errors:
                raise ValueError(errors[0])
            if not layers or len(layers) > 16:
                raise ValueError("Draw into iris.layer('name') canvases in window.render(t)")
            result = {}
            for name, encoded, hidden in layers:
                data = base64.b64decode(encoded, validate=True)
                if not data.startswith(b"\x89PNG\r\n\x1a\n"):
                    raise ValueError(f"Invalid layer {name}")
                result[name] = (data, hidden)
            return result
        finally:
            await br.close()


def _ink_depth(a, b) -> float:
    """How far two drawn boxes reach into each other, as a share of the smaller one's height.
    Letters that interlock share few pixels: "NIGHT DESK" on "Opens at 8 pm" shared 105, 0.97 %
    of the smaller text, and nobody could read it as two lines (iris-523, 2026-12-15)."""
    if not a or not b:
        return 0.0
    dx = min(a[2], b[2]) - max(a[0], b[0])
    dy = min(a[3], b[3]) - max(a[1], b[1])
    return round(max(0, min(dx, dy)) / max(1, min(a[3] - a[1], b[3] - b[1])), 3)


async def _layer_overlap(el, indices, highlight=None):
    """Isolate two painted boxes in the same page, preserving transforms and clips."""
    from io import BytesIO
    from PIL import Image, ImageChops

    masks = []
    try:
        for index in indices:
            await el.evaluate("""(root, index) => {
                root.style.setProperty('background','transparent','important')
                for (const [i,box] of Array.from(root.children).entries()) {
                    box.dataset.originalOpacity ??= box.style.opacity
                    box.style.setProperty('opacity',i === index ? box.dataset.originalOpacity : '0','important')
                }
            }""", index)
            png = await el.screenshot(type="png", omit_background=True)
            with Image.open(BytesIO(png)) as im:
                masks.append(im.getchannel("A") if "A" in im.getbands() else Image.new("L", im.size, 255))
        with ImageChops.darker(*masks) as common, common.point([0]*128 + [255]*128) as core:
            if highlight:
                # Only the disposable plate preview gets an overlay. Agent
                # exports keep their original pixels and the same measurement.
                with Image.open(highlight) as image, image.convert("RGBA") as marked:
                    marked.paste((255, 184, 52, 255), mask=core)
                    marked.save(highlight, "PNG")
            return {"pixels": core.histogram()[255], "bounds_xyxy": core.getbbox(),
                    "layer_pixels": [sum(m.histogram()[128:]) for m in masks],
                    "depth": _ink_depth(*(m.point([0]*128 + [255]*128).getbbox() for m in masks)),
                    "scope": "Isolated pair, alpha >= 128 in both. Other layers excluded."}
    finally:
        for mask in masks:
            mask.close()


# Text the canvas edge cuts, measured on the drawn letters (a Range, not the layout box), with the
# centre that brings it back inside a 4 % margin. Every T17 poster showed "K / pm" of "NIGHT DESK /
# Opens at 8 pm" and nothing said so (found by eye, iris-518, 2026-12-15).
_CUT_TEXT_JS = """() => [...document.querySelectorAll('#C > div')].flatMap(box => {
  const r = document.createRange(); r.selectNodeContents(box);
  const t = [...r.getClientRects()].filter(q => q.width > 1 && q.height > 1);
  if (!(box.innerText || '').trim() || !t.length || +getComputedStyle(box).opacity === 0) return [];
  const a = {l: Math.min(...t.map(q => q.left)), t: Math.min(...t.map(q => q.top)),
             r: Math.max(...t.map(q => q.right)), b: Math.max(...t.map(q => q.bottom))};
  const W = innerWidth, H = innerHeight, sides = [];
  if (a.l < -1) sides.push('left'); if (a.r > W + 1) sides.push('right');
  if (a.t < -1) sides.push('top'); if (a.b > H + 1) sides.push('bottom');
  if (!sides.length) return [];
  const fit = (lo, hi, size) => hi - lo > size * .92 ? null : lo < size * .04 ? size * .04 - lo : hi > size * .96 ? size * .96 - hi : 0;
  return [{id: box.dataset.id, sides, dx: fit(a.l, a.r, W), dy: fit(a.t, a.b, H), w: W, h: H}];
})"""


def _cut_text(program: Dict[str, Any], found: list) -> list:
    by_id = {str(ly.get("id", "")): ly for ly in program.get("layers") or []}
    out = []
    for f in found or []:
        ly = by_id.get(f["id"]) or {}
        moves = [f"{axis}={float(ly.get(axis, .5)) + f['d' + axis] / f[size]:.3f}"
                 for axis, size in (("x", "w"), ("y", "h")) if f["d" + axis]]
        big = f["dx"] is None or f["dy"] is None
        out.append({"layer": f["id"], "name": ly.get("name") or f["id"], "text": str(ly.get("text") or "")[:40],
                    "sides": f["sides"],
                    "fits": "a smaller style.size" if big else f"{', '.join(moves)} (x, y = the CENTRE of its box)"})
    return out[:6]


async def render(program: Dict[str, Any], out: str, fmt: str = "png", scale: float = 1.0,
                 brand: str = "#8fb2ff", quality: int = 92, *, overlap=None, highlight=False,
                 cut_text: list | None = None) -> Dict[str, Any] | None:
    """Draw the picture to `out` (png / jpeg / webp via FFmpeg from the PNG). `cut_text`, a list, is
    filled with the text layers the canvas edge cuts."""
    from playwright.async_api import async_playwright

    from backend.workspace.media import chromium
    from backend.workspace.media.scenes import _fresh

    W, H = int(program.get("w", 1920)), int(program.get("h", 1080))
    async with async_playwright() as pw:
        br = await chromium.launch_renderer(pw, "drawing_svg" in program)
        try:
            pg = await br.new_page(viewport={"width": W, "height": H}, device_scale_factor=float(scale))
            await pg.route("**/*", lambda r: r.abort() if not r.request.url.startswith(("data:", "about:")) else r.continue_())
            png = out if fmt == "png" else out + ".png"
            if "drawing_svg" in program:
                import base64
                from pathlib import Path
                root = Path(__file__).resolve().parents[3]
                js = (root / "lib/workspace/paint.js").read_bytes()
                wasm = (root / "public/iris-paper.wasm").read_bytes()
                # Execute only our bundled module. The drawing is inert image data.
                result = await pg.evaluate("""async ([module, bytes, body, w, h]) => {
                    const {paint} = await import('data:text/javascript;base64,' + module)
                    const c = document.createElement('canvas')
                    c.width = w
                    c.height = h
                    await paint(c, body, Uint8Array.from(atob(bytes), x => x.charCodeAt(0)))
                    return c.toDataURL().split(',')[1]
                }""", [base64.b64encode(js).decode(), base64.b64encode(wasm).decode(),
                       program["drawing_svg"], int(W * scale), int(H * scale)])
                Path(png).write_bytes(base64.b64decode(result))
            else:
                await _fresh(pg, compose_html(program, brand))
                el = await pg.query_selector("#C")
                await el.screenshot(path=png, type="png", omit_background=True)
                if cut_text is not None:
                    try:
                        cut_text += _cut_text(program, await pg.evaluate(_CUT_TEXT_JS))
                    except Exception as exc:  # noqa: BLE001 - the picture stands without the measurement
                        logger.warning("[image] cut-text check failed: %r", exc)
                if overlap and fmt == "png":
                    try:
                        return await _layer_overlap(el, overlap, png if highlight else None)
                    except Exception as exc:  # The full PNG already exists.
                        return {"unavailable": str(exc)[:180]}
        finally:
            await br.close()
    if fmt != "png":
        from backend.workspace.media import ffmpeg as ff

        args = ["-i", png] + (["-q:v", str(max(2, int((100 - quality) / 4)))] if fmt == "jpeg" else
                              ["-quality", str(quality)] if fmt == "webp" else [])
        ff.run([*args, out], timeout=60, label="image encode")
        import os

        os.remove(png)


def covering_layer(program: Dict[str, Any]) -> Dict[str, Any] | None:
    """The plain layer that hides the canvas colour completely, if any. Live iris-518
    (2026-12-15): bg was set to green under a full-size grey rectangle, the poster stayed grey,
    and the reply said the background is now dark green."""
    for ly in program.get("layers") or []:
        fill = str(ly.get("fill") or "none").strip().lower()
        solid = fill.startswith("#") and len(fill) in (4, 7)
        if (ly.get("type") == "shape" and (ly.get("shape") or "rect") == "rect" and solid and not ly.get("hidden")
                and float(ly.get("w") or 0) * float(ly.get("scale") or 1) >= 1
                and float(ly.get("h") or 0) * float(ly.get("scale") or 1) >= 1
                and float(ly.get("x", .5)) == .5 and float(ly.get("y", .5)) == .5
                and float(ly.get("opacity", 1)) >= 1 and (ly.get("blend") or "normal") == "normal"
                and not any(ly.get(k) for k in ("mask", "crop", "rotation", "radius", "effects"))):
            return ly
    return None


def summary(program: Dict[str, Any]) -> Dict[str, Any]:
    cover = covering_layer(program)
    return {"canvas": [program.get("w"), program.get("h")], "bg": program.get("bg"),
            **({"bg_not_visible": f"layer {cover.get('id')} {cover.get('name') or ''!s} covers the whole canvas "
                                  f"with {cover['fill']}".replace("  ", " ")} if cover else {}),
            "layers": [{"id": l.get("id"), "type": l.get("type"),
                        **({"name": l["name"]} if l.get("name") else {}),
                        **({"text": str(l.get("text"))[:40]} if l.get("text") else {}),
                        "box": [l.get("x", .5), l.get("y", .5), l.get("w"), l.get("h")],
                        # Paint values: a colour edit left no trace in any result,
                        # and the reply said the change was unconfirmed (iris-499).
                        **{k: l[k] for k in ("fill", "stroke") if isinstance(l.get(k), str)},
                        **({"color": l["style"]["color"]} if isinstance(l.get("style"), dict)
                           and isinstance(l["style"].get("color"), str) else {}),
                        **({"blend": l["blend"]} if l.get("blend") else {}),
                        **({"hidden": True} if l.get("hidden") else {})} for l in program.get("layers") or []]}


def dumps(program: Dict[str, Any]) -> str:
    return json.dumps(program, indent=1)
