"""Video layers (workspace hub REQ-24, D28): every element is its own layer.

Plain picture: the stack of transparent sheets in an animation studio. Each sheet -
a title, a logo, an image, an arrow, a block of code - is drawn and moved on its own,
then laid over the footage. Nothing is painted into the shot underneath.

A picture layer (text, image, shape, html) is rendered by the headless browser as its
OWN full-frame transparent clip, one frame at a time: `window.render(t)` places it from
its keyframes (x, y, scale, rotation, opacity), plays its entrance and exit, and applies
its CSS filters (blur, drop shadow, glow, brightness, contrast, saturate, hue). FFmpeg
then lays each clip over the footage at its time, with its blend mode (reel.py).

Layer (stored in the video plate's program, `layers`):
  {"id": "l3", "type": "text"|"image"|"shape"|"html",
   "at": 2.0 | "on": "s4", "length": 3.5,                     # time: absolute, or a shot's span
   "x": .5, "y": .5, "w": .4, "h": .2,                         # box (fractions), centred on x, y
   "keys": {"x": [[t, v, "ease"]...], "y":..., "scale":..., "rotation":..., "opacity":...},
   "enter": {"anim": "fade|rise|drop|slide-left|slide-right|scale|blur|pop|wipe", "dur": .5},
   "exit":  {"anim": ..., "dur": .4},
   "effects": {"blur": 0, "shadow": 0..1, "glow": 0..1, "brightness": 1, "contrast": 1,
               "saturate": 1, "hue": 0, "glitch": false, "chroma": false},
   "blend": "normal|screen|add|multiply|overlay|lighten|darken",
   text:  "text", "sub", "kicker", "style": {font, size, weight, color, align, bg, radius, pad},
   image: "src" (media), "fit": "contain|cover", "radius"
   shape: "shape": "rect|circle|line|arrow|underline", "fill", "stroke", "stroke_w", "radius"
   html:  "html" (a fragment drawn inside the box; its CSS animations run on the same clock)}
"""
from __future__ import annotations

import base64
import html as _html
import json
import mimetypes
from pathlib import Path
from typing import Any, Dict

LAYER_TYPES = ("text", "image", "shape", "html")
ENTER_ANIMS = ("none", "fade", "rise", "drop", "slide-left", "slide-right", "scale", "blur", "pop", "wipe")
BLENDS = ("normal", "screen", "add", "multiply", "overlay", "lighten", "darken")
SHAPES = ("rect", "circle", "line", "arrow", "underline")
KEY_PROPS = ("x", "y", "scale", "rotation", "opacity")

_JS = r"""
const L = window.__layer, D = window.__dur;
const el = document.getElementById('L');
const ease = {linear: p => p, in: p => p*p, out: p => 1-(1-p)*(1-p),
  inout: p => p < .5 ? 2*p*p : 1-Math.pow(-2*p+2, 2)/2,
  back: p => { const c = 1.70158; return 1 + (c+1)*Math.pow(p-1, 3) + c*Math.pow(p-1, 2) }};
function val(prop, t, dflt) {
  const ks = (L.keys || {})[prop];
  if (!ks || !ks.length) return dflt;
  if (t <= ks[0][0]) return ks[0][1];
  for (let i = 1; i < ks.length; i++) {
    if (t <= ks[i][0]) {
      const [t0, v0] = ks[i-1], [t1, v1, e] = ks[i];
      const p = (ease[e] || ease.inout)((t - t0) / Math.max(1e-3, t1 - t0));
      return v0 + (v1 - v0) * p;
    }
  }
  return ks[ks.length-1][1];
}
function phase(t) {              // entrance / exit progress (0 = hidden, 1 = shown)
  const en = L.enter || {anim: 'fade', dur: .45}, ex = L.exit || {anim: 'fade', dur: .35};
  const ed = Math.max(.01, en.dur ?? .45), xd = Math.max(.01, ex.dur ?? .35);
  if (en.anim !== 'none' && t < ed) return [en.anim, ease.out(Math.max(0, t / ed))];
  if (ex.anim !== 'none' && t > D - xd) return [ex.anim, ease.in(Math.max(0, (D - t) / xd))];
  return ['none', 1];
}
function render(t) {
  const W = innerWidth, H = innerHeight;
  let x = val('x', t, L.x ?? .5) * W, y = val('y', t, L.y ?? .5) * H;
  // a layer without position keys stays fully inside the frame (3% margin): A13 put a wide
  // headline at a left position and its words ran off the edge ("lates land in ...")
  const keys = L.keys || {}, m = .03;
  const bw = el.offsetWidth * val('scale', t, 1), bh = el.offsetHeight * val('scale', t, 1);
  if (!keys.x) x = Math.min(Math.max(x, bw / 2 + m * W), W - bw / 2 - m * W);
  if (!keys.y) y = Math.min(Math.max(y, bh / 2 + m * H), H - bh / 2 - m * H);
  let s = val('scale', t, 1), r = val('rotation', t, 0), o = val('opacity', t, L.opacity ?? 1);
  let blur = (L.effects || {}).blur || 0, clip = '';
  const [a, p] = phase(t);
  if (a === 'fade') o *= p;
  else if (a === 'rise') { o *= p; y += (1 - p) * 40; }
  else if (a === 'drop') { o *= p; y -= (1 - p) * 40; }
  else if (a === 'slide-left') { o *= p; x += (1 - p) * W * .12; }
  else if (a === 'slide-right') { o *= p; x -= (1 - p) * W * .12; }
  else if (a === 'scale') { o *= p; s *= .85 + .15 * p; }
  else if (a === 'pop') { o *= Math.min(1, p * 2); s *= ease.back(p); }
  else if (a === 'blur') { o *= p; blur += (1 - p) * 18; }
  else if (a === 'wipe') { clip = `inset(0 ${(1 - p) * 100}% 0 0)`; }
  el.style.transform = `translate(${x}px,${y}px) translate(-50%,-50%) rotate(${r}deg) scale(${s})`;
  el.style.opacity = Math.max(0, Math.min(1, o));
  const f = L.effects || {}, fl = [];
  if (blur) fl.push(`blur(${blur}px)`);
  if (f.brightness != null) fl.push(`brightness(${f.brightness})`);
  if (f.contrast != null) fl.push(`contrast(${f.contrast})`);
  if (f.saturate != null) fl.push(`saturate(${f.saturate})`);
  if (f.hue) fl.push(`hue-rotate(${f.hue}deg)`);
  if (f.shadow) fl.push(`drop-shadow(0 ${8*f.shadow}px ${24*f.shadow}px rgba(0,0,0,${.7*f.shadow}))`);
  if (f.glow) fl.push(`drop-shadow(0 0 ${22*f.glow}px ${window.__brand})`);
  el.style.filter = fl.join(' ');
  el.style.clipPath = clip;
  for (const a of document.getAnimations()) { a.pause(); a.currentTime = t * 1000; }
}
window.render = render;
"""


def _data_url(path: str) -> str:
    mime = mimetypes.guess_type(path)[0] or "image/png"
    return f"data:{mime};base64,{base64.b64encode(Path(path).read_bytes()).decode('ascii')}"


def _content(layer: Dict[str, Any], W: int, H: int, brand: str) -> str:
    e = _html.escape
    typ = layer.get("type")
    w, h = float(layer.get("w", .5)) * W, float(layer.get("h", .2)) * H
    if typ == "text":
        st = layer.get("style") or {}
        size = int(st.get("size") or 72)
        k = f"<div class='k' style='color:{e(st.get('accent') or brand)}'>{e(layer.get('kicker') or '')}</div>" \
            if layer.get("kicker") else ""
        sub = f"<div class='s'>{e(layer.get('sub') or '')}</div>" if layer.get("sub") else ""
        box = ""
        if st.get("bg"):
            box = (f"background:{e(st['bg'])};border-radius:{int(st.get('radius', 16))}px;"
                   f"padding:{int(st.get('pad', 22))}px {int(st.get('pad', 22)) + 10}px;")
        return (f"<div style='width:{w:.0f}px;text-align:{e(st.get('align') or 'left')};{box}"
                f"font-family:{e(st.get('font') or 'Inter, Segoe UI Variable Display, Segoe UI, system-ui, sans-serif')};"
                f"color:{e(st.get('color') or '#f2f5ff')}'>{k}"
                f"<div class='h' style='font-size:{size}px;font-weight:{int(st.get('weight', 680))}'>{e(layer.get('text') or '')}</div>{sub}</div>")
    if typ == "image":
        fit = "cover" if layer.get("fit") == "cover" else "contain"
        return (f"<img src='{layer['_data']}' style='width:{w:.0f}px;height:{h:.0f}px;object-fit:{fit};"
                f"border-radius:{int(layer.get('radius', 0))}px;display:block'>")
    if typ == "shape":
        fill = e(str(layer.get("fill") or "none"))
        shp = layer.get("shape") or "rect"
        # A rect over the whole frame is a background, not a callout box: no outline and square
        # corners unless asked (iris-504..506 posters had a 4 px brand frame and 18 px corners).
        full = shp == "rect" and float(layer.get("w", .5)) >= 1 and float(layer.get("h", .2)) >= 1
        stroke = e(str(layer.get("stroke") or ("none" if full else brand)))
        sw = float(layer.get("stroke_w", 0 if full and not layer.get("stroke") else 4))
        if shp == "circle":
            body = f"<ellipse cx='{w/2}' cy='{h/2}' rx='{w/2-sw}' ry='{h/2-sw}' fill='{fill}' stroke='{stroke}' stroke-width='{sw}'/>"
        elif shp in ("line", "underline"):
            yy = h - sw if shp == "underline" else h / 2
            body = f"<line x1='{sw}' y1='{yy}' x2='{w-sw}' y2='{yy}' stroke='{stroke}' stroke-width='{sw}' stroke-linecap='round'/>"
        elif shp == "arrow":
            body = (f"<defs><marker id='m' viewBox='0 0 10 10' refX='8' refY='5' markerWidth='6' markerHeight='6' orient='auto'>"
                    f"<path d='M0 0L10 5L0 10z' fill='{stroke}'/></marker></defs>"
                    f"<line x1='{sw}' y1='{h/2}' x2='{w-sw*3}' y2='{h/2}' stroke='{stroke}' stroke-width='{sw}' marker-end='url(#m)'/>")
        else:
            rad = float(layer.get("radius", 0 if full else 18))
            body = f"<rect x='{sw}' y='{sw}' width='{w-2*sw}' height='{h-2*sw}' rx='{rad}' fill='{fill}' stroke='{stroke}' stroke-width='{sw}'/>"
        # Inline SVG adds the font descender to the transformed layer box.
        return f"<svg style='display:block' width='{w}' height='{h}' viewBox='0 0 {w} {h}'>{body}</svg>"
    if typ == "html":
        return f"<div style='width:{w:.0f}px;height:{h:.0f}px;position:relative'>{layer.get('html') or ''}</div>"
    raise ValueError(f"unknown layer type {typ!r}")


def layer_html(layer: Dict[str, Any], length: float, W: int, H: int, brand: str) -> str:
    """The page that draws ONE layer for `length` seconds (transparent background)."""
    lay = dict(layer)
    if lay.get("type") == "image":
        lay["_data"] = _data_url(str(lay["src"]))
    content = _content(lay, W, H, brand)
    meta = {k: lay.get(k) for k in ("x", "y", "keys", "enter", "exit", "effects", "opacity")}
    css = ("*{margin:0;box-sizing:border-box}html,body{width:100%;height:100%;background:transparent;overflow:hidden}"
           "#L{position:absolute;left:0;top:0;will-change:transform,opacity,filter}"
           ".k{font:500 20px/1 'Cascadia Mono',Consolas,monospace;letter-spacing:.3em;text-transform:uppercase;margin-bottom:14px}"
           ".h{line-height:1.05;letter-spacing:-.02em;text-shadow:0 6px 40px rgba(0,0,0,.45)}"
           ".s{font-size:28px;line-height:1.35;opacity:.8;margin-top:14px}")
    return (f"<!doctype html><html><head><meta charset='utf-8'><style>{css}</style></head><body>"
            f"<div id='L'>{content}</div>"
            f"<script>window.__layer={json.dumps(meta)};window.__dur={float(length)};"
            f"window.__brand={json.dumps(brand)};{_JS}</script></body></html>")


_DICT_FIELDS = ("effects", "enter", "exit", "keys", "style")
_STYLE_NUMBERS = ("size", "weight", "radius", "pad")
_WEIGHTS = {"thin": 100, "light": 300, "normal": 400, "regular": 400, "medium": 500, "semibold": 600,
            "semi-bold": 600, "bold": 700, "extrabold": 800, "extra-bold": 800, "black": 900, "heavy": 900}


def normalize_layer(layer: Dict[str, Any]) -> Dict[str, Any]:
    """The object fields of a layer as objects. B8 (2026-12-08): a layer's effects were stored
    as JSON text ('{"shadow": 0.6}'); the export read fx.get(...) and every export after that
    edit failed - while the step log said "ok". JSON text is parsed; a bare word for
    enter/exit is the animation name; anything else stays for validate_layer to refuse."""
    out = dict(layer)
    for k in _DICT_FIELDS:
        v = out.get(k)
        if isinstance(v, str):
            t = v.strip()
            if t.startswith("{"):
                try:
                    out[k] = json.loads(t)
                    continue
                except ValueError:
                    pass
            if k in ("enter", "exit") and t and " " not in t:
                out[k] = {"anim": t}
            elif not t:
                out.pop(k, None)
    st = out.get("style")
    if isinstance(st, dict):
        # CSS words and units: {"weight": "bold"} was saved as it came and int("bold") then
        # failed every export (iris-513, 2026-12-15).
        st = out["style"] = dict(st)
        for k in _STYLE_NUMBERS:
            if isinstance(st.get(k), str):
                t = st[k].strip().lower().removesuffix("px").strip()
                st[k] = _WEIGHTS.get(t, t) if k == "weight" else t
                try:
                    st[k] = int(float(st[k]))
                except ValueError:
                    pass                         # validate_layer names it
    return out


def validate_layer(layer: Dict[str, Any], path: str) -> list:
    errs = []
    for k in _DICT_FIELDS:
        if layer.get(k) is not None and not isinstance(layer.get(k), dict):
            errs.append(f"{path}.{k}: an object, e.g. {{\"shadow\": 0.6}}")
    if errs:
        return errs
    for k in _STYLE_NUMBERS:
        v = (layer.get("style") or {}).get(k)
        if v is not None and not isinstance(v, (int, float)):
            errs.append(f"{path}.style.{k}: a number, e.g. {'700' if k == 'weight' else '40'} (got {v!r})")
    if layer.get("type") not in LAYER_TYPES + ("clip",):
        errs.append(f"{path}.type: one of {list(LAYER_TYPES + ('clip',))}")
    for which in ("enter", "exit"):
        a = (layer.get(which) or {}).get("anim")
        if a and a not in ENTER_ANIMS:
            errs.append(f"{path}.{which}.anim: one of {list(ENTER_ANIMS)}")
    if layer.get("blend") and layer["blend"] not in BLENDS:
        errs.append(f"{path}.blend: one of {list(BLENDS)}")
    if layer.get("type") == "shape" and layer.get("shape") and layer["shape"] not in SHAPES:
        errs.append(f"{path}.shape: one of {list(SHAPES)}")
    bad_keys = [k for k in (layer.get("keys") or {}) if k not in KEY_PROPS]
    if bad_keys:
        errs.append(f"{path}.keys: {bad_keys} - one of {list(KEY_PROPS)}")
    if float(layer.get("length", 1) or 0) <= 0:
        errs.append(f"{path}.length: above 0")
    return errs
