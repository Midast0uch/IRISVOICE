"""IRIS Scene - our own 3D engine (workspace hub T8.5, REQ-25 AC4; owner: "our own version of 3D
image generation, rigging and scene creation" - no Blender).

Plain picture: a small film set in a box. The scene program is the set list - props (shapes,
text and image panels), their materials, the lights, the camera and how everything moves -
written as JSON. Rendering opens the set in the headless browser with three.js (r160, the
repo's own copy, software GL through SwiftShader) and films it frame by frame: frame i is
exactly time i / fps, so a render is reproducible and lines up with the music.

Program (one schema; the agent writes it through scene_edit):
  {scene: 1, w, h, fps, seconds, background: "#hex" | "transparent", fog?: {color, near, far},
   ground?: {color, shadow: bool},
   camera: {fov, position: [x,y,z], target: [x,y,z], orbit?: {turns, radius, height, start_deg},
            keys?: {position: [[t, [x,y,z]], ...], target: [...], fov: [[t, v], ...]}},
   lights: [{id, type: ambient|hemisphere|directional|point|spot, color, intensity, position,
             target, ground_color, shadow}],
   objects: [{id, shape, size, material: {color, metalness, roughness, emissive,
              emissive_intensity, opacity, wireframe, flat}, position, rotation (degrees), scale,
              parent, text, font_px, image (data URL), spin: {axis, turns}, float: {amp, period},
              keys: {position|rotation|scale: [[t, [x,y,z]], ...], opacity: [[t, v], ...]},
              ease: inout|linear}],
   rigs: [{id, base: [x,y,z], bones: [lengths], thickness, color, angles?: [[t, [deg...]], ...],
           ik?: {target: [x,y,z] | keys [[t, [x,y,z]], ...], iterations}}]}

Rigging: a rig is a chain of bones; `angles` poses it by keys (forward kinematics) and `ik`
solves the chain to reach a moving target every frame (cyclic coordinate descent).
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List

SHAPES = ("box", "sphere", "cylinder", "cone", "torus", "torusknot", "plane", "capsule", "ring",
          "icosahedron", "dodecahedron", "octahedron", "text", "image", "model", "character", "creature")
CHAR_CLIPS = ("idle", "walk", "run", "wave", "point", "talk", "cheer", "sit")
RIGS = ("humanoid", "quadruped", "bird", "serpent", "tentacle", "custom")
RIG_CLIPS = {"humanoid": CHAR_CLIPS, "quadruped": ("idle", "walk", "run", "sit", "wag"),
             "bird": ("idle", "fly", "walk", "peck"), "serpent": ("slither", "idle", "strike"),
             "tentacle": ("idle", "swim"), "custom": ()}
TEXTURES = ("plain", "skin", "fabric", "denim", "knit", "plaid", "stripes", "dots", "leather", "fur", "scales",
            "wood", "marble", "metal", "camo", "checker")
CLOTHES = ("shirt", "longsleeve", "jacket", "pants", "shorts", "skirt", "dress", "shoes", "gloves", "hat",
           "glasses", "cape", "collar", "saddle", "coat")
EXPRESSIONS = ("neutral", "smile", "sad", "surprised", "angry", "talk", "sleepy", "wink")
CHAR_BUILDS = ("slim", "regular", "strong")
CHAR_HAIR = ("none", "short", "long", "bun")
LIGHTS = ("ambient", "hemisphere", "directional", "point", "spot")
OBJECTS_MAX = 200
SECONDS_MAX = 30.0
THREE_JS = Path(__file__).resolve().parents[3] / "node_modules" / "three" / "build" / "three.min.js"
# WebGL in the headless shell needs software GL (measured 2026-12-08: the default launch
# rendered a blank canvas; with SwiftShader the cube's centre pixel was the mint material).
GL_ARGS = ["--use-angle=swiftshader", "--enable-unsafe-swiftshader", "--ignore-gpu-blocklist"]


def new_program(w: int = 1920, h: int = 1080, seconds: float = 4.0, background: str = "#0b0e14") -> Dict[str, Any]:
    return {"scene": 1, "w": int(w), "h": int(h), "fps": 30, "seconds": float(seconds), "background": background,
            "camera": {"fov": 40, "position": [0, 1.6, 6], "target": [0, 0.4, 0]},
            "lights": [{"id": "key", "type": "directional", "color": "#ffffff", "intensity": 2.2,
                        "position": [4, 6, 3], "shadow": True},
                       {"id": "fill", "type": "hemisphere", "color": "#dfe8ff", "ground_color": "#1a1f2e",
                        "intensity": 0.9}],
            "objects": [], "rigs": []}


def _vec(v: Any, n: int = 3) -> bool:
    return isinstance(v, (list, tuple)) and len(v) == n and all(isinstance(x, (int, float)) for x in v)


def _keys_ok(keys: Any, n: int) -> bool:
    if not isinstance(keys, list) or not keys:
        return False
    for k in keys:
        if not (isinstance(k, (list, tuple)) and len(k) == 2 and isinstance(k[0], (int, float))):
            return False
        if n == 1 and not isinstance(k[1], (int, float)):
            return False
        if n > 1 and not _vec(k[1], n):
            return False
    return True


def validate(prog: Dict[str, Any]) -> List[str]:
    """Readable errors with the JSON path, or []."""
    errs: List[str] = []
    if prog.get("scene") != 1:
        errs.append("scene: 1")
    if not (0.1 <= float(prog.get("seconds") or 0) <= SECONDS_MAX):
        errs.append(f"seconds: 0.1..{SECONDS_MAX:.0f}")
    cam = prog.get("camera") or {}
    for k in ("position", "target"):
        if k in cam and not _vec(cam[k]):
            errs.append(f"camera.{k}: [x, y, z]")
    for k, v in (cam.get("keys") or {}).items():
        if not _keys_ok(v, 1 if k == "fov" else 3):
            errs.append(f"camera.keys.{k}: [[t, value], ...]")
    ids = set()
    for i, li in enumerate(prog.get("lights") or []):
        if li.get("type") not in LIGHTS:
            errs.append(f"lights[{i}].type: one of {list(LIGHTS)}")
    objs = prog.get("objects") or []
    if len(objs) > OBJECTS_MAX:
        errs.append(f"objects: at most {OBJECTS_MAX}")
    for i, o in enumerate(objs):
        path = f"objects[{i}]"
        if not o.get("id"):
            errs.append(f"{path}.id: required")
        elif o["id"] in ids:
            errs.append(f"{path}.id: {o['id']!r} is used twice")
        ids.add(o.get("id"))
        if o.get("shape") not in SHAPES:
            errs.append(f"{path}.shape: one of {list(SHAPES)}")
        for k in ("position", "rotation", "scale"):
            if k in o and not _vec(o[k]):
                errs.append(f"{path}.{k}: [x, y, z]")
        for k, v in (o.get("keys") or {}).items():
            if k not in ("position", "rotation", "scale", "opacity"):
                errs.append(f"{path}.keys.{k}: one of position, rotation, scale, opacity")
            elif not _keys_ok(v, 1 if k == "opacity" else 3):
                errs.append(f"{path}.keys.{k}: [[t, value], ...]")
        if o.get("shape") == "text" and not str(o.get("text") or "").strip():
            errs.append(f"{path}.text: the words on the panel")
        tex = (o.get("material") or {}).get("texture")
        if tex and tex not in TEXTURES:
            errs.append(f"{path}.material.texture: one of {list(TEXTURES)}")
        if o.get("shape") == "creature":
            rig = o.get("rig") or "humanoid"
            if rig not in RIGS:
                errs.append(f"{path}.rig: one of {list(RIGS)}")
            known = set(RIG_CLIPS.get(rig, ())) | set((o.get("clips_def") or {}).keys()) | {"retarget"}
            for c in [o.get("clip")] + [L.get("clip") for L in (o.get("clips") or []) if isinstance(L, dict)]:
                if c and c not in known:
                    errs.append(f"{path}.clip {c!r}: one of {sorted(known)}")
            if rig == "custom" and not o.get("bones"):
                errs.append(f"{path}.bones: a custom rig lists its bones [{{name, parent, pos, dir, len, r, shape}}]")
            for k, c in enumerate(o.get("clothes") or []):
                if (c or {}).get("type") not in CLOTHES:
                    errs.append(f"{path}.clothes[{k}].type: one of {list(CLOTHES)}")
                if (c or {}).get("texture") and c["texture"] not in TEXTURES:
                    errs.append(f"{path}.clothes[{k}].texture: one of {list(TEXTURES)}")
            if (o.get("skin") or {}).get("texture") and o["skin"]["texture"] not in TEXTURES:
                errs.append(f"{path}.skin.texture: one of {list(TEXTURES)}")
            if o.get("expression") and o["expression"] not in EXPRESSIONS:
                errs.append(f"{path}.expression: one of {list(EXPRESSIONS)}")
            if o.get("retarget") and not (o["retarget"] or {}).get("src"):
                errs.append(f"{path}.retarget.src: the animation file (Mixamo fbx / glb)")
        if o.get("shape") == "character":
            if o.get("clip") and o["clip"] not in CHAR_CLIPS:
                errs.append(f"{path}.clip: one of {list(CHAR_CLIPS)}")
            if o.get("build") and o["build"] not in CHAR_BUILDS:
                errs.append(f"{path}.build: one of {list(CHAR_BUILDS)}")
            if o.get("hair") and o["hair"] not in CHAR_HAIR:
                errs.append(f"{path}.hair: one of {list(CHAR_HAIR)}")
            if o.get("height") is not None and not 0.3 <= float(o["height"]) <= 5:
                errs.append(f"{path}.height: 0.3..5 (units; 1.8 = a person)")
        if o.get("shape") == "model":
            ext = "." + str(o.get("format") or "").lower().lstrip(".")
            if ext not in LOADERS:
                errs.append(f"{path}.format: one of {sorted(e.lstrip('.') for e in LOADERS)}")
            if not str(o.get("src") or "").strip():
                errs.append(f"{path}.src: the model file (a media: name or a path)")
        if o.get("shape") == "image" and not str(o.get("image") or "").startswith("data:image/"):
            errs.append(f"{path}.image: a picture (scene_edit resolves a media: name or a file path)")
    for i, o in enumerate(objs):
        if o.get("parent") and o["parent"] not in ids:
            errs.append(f"objects[{i}].parent: no object {o['parent']!r}")
    for i, r in enumerate(prog.get("rigs") or []):
        bones = r.get("bones") or []
        if not (bones and all(isinstance(b, (int, float)) and b > 0 for b in bones) and len(bones) <= 12):
            errs.append(f"rigs[{i}].bones: 1-12 bone lengths above 0")
        ik = r.get("ik") or {}
        tgt = ik.get("target")
        if ik and not (_vec(tgt) or _keys_ok(tgt, 3)):
            errs.append(f"rigs[{i}].ik.target: [x, y, z] or keys [[t, [x, y, z]], ...]")
        if r.get("angles") and not _keys_ok(r["angles"], len(bones)):
            errs.append(f"rigs[{i}].angles: [[t, [one angle per bone in degrees]], ...]")
    return errs


_RUNTIME = r"""
const P = window.__PROG;
const W = P.w, H = P.h;
const renderer = new THREE.WebGLRenderer({canvas: document.getElementById('c'), antialias: true,
  alpha: P.background === 'transparent', preserveDrawingBuffer: true});
renderer.setSize(W, H, false);
renderer.shadowMap.enabled = true;
renderer.outputColorSpace = THREE.SRGBColorSpace;
const scene = new THREE.Scene();
if (P.background !== 'transparent') scene.background = new THREE.Color(P.background || '#0b0e14');
if (P.fog) scene.fog = new THREE.Fog(P.fog.color || '#0b0e14', P.fog.near || 5, P.fog.far || 30);
const cam = new THREE.PerspectiveCamera((P.camera || {}).fov || 40, W / H, 0.05, 500);
const D2R = Math.PI / 180;
const ease = (u, kind) => kind === 'linear' ? u : u * u * (3 - 2 * u);
function sample(keys, t, kind) {
  if (!keys || !keys.length) return null;
  if (t <= keys[0][0]) return keys[0][1];
  for (let i = 1; i < keys.length; i++) {
    if (t <= keys[i][0]) {
      const [t0, a] = keys[i - 1], [t1, b] = keys[i];
      const u = ease((t - t0) / Math.max(1e-6, t1 - t0), kind);
      return Array.isArray(a) ? a.map((x, j) => x + (b[j] - x) * u) : a + (b - a) * u;
    }
  }
  return keys[keys.length - 1][1];
}
function panel(text, px) {
  const c = document.createElement('canvas'); const g = c.getContext('2d');
  g.font = `700 ${px}px Inter, Segoe UI, sans-serif`;
  const lines = String(text).split('\n');
  const w = Math.max(...lines.map(l => g.measureText(l).width)) + px; const h = lines.length * px * 1.25 + px * .5;
  c.width = Math.ceil(w); c.height = Math.ceil(h);
  g.font = `700 ${px}px Inter, Segoe UI, sans-serif`; g.textBaseline = 'top'; g.fillStyle = '#ffffff';
  lines.forEach((l, i) => g.fillText(l, px / 2, px * .25 + i * px * 1.25));
  const tex = new THREE.CanvasTexture(c); tex.colorSpace = THREE.SRGBColorSpace;
  return [tex, c.width / c.height];
}
function geometry(o) {
  const s = o.size || [];
  switch (o.shape) {
    case 'box': return new THREE.BoxGeometry(s[0] || 1, s[1] || s[0] || 1, s[2] || s[0] || 1);
    case 'sphere': return new THREE.SphereGeometry(s[0] || 0.6, 48, 32);
    case 'cylinder': return new THREE.CylinderGeometry(s[0] || 0.5, s[1] ?? s[0] ?? 0.5, s[2] || 1, 48);
    case 'cone': return new THREE.ConeGeometry(s[0] || 0.5, s[1] || 1, 48);
    case 'torus': return new THREE.TorusGeometry(s[0] || 0.6, s[1] || 0.2, 32, 96);
    case 'torusknot': return new THREE.TorusKnotGeometry(s[0] || 0.5, s[1] || 0.16, 200, 24);
    case 'plane': case 'image': case 'text': return new THREE.PlaneGeometry(s[0] || 2, s[1] || 1.2);
    case 'capsule': return new THREE.CapsuleGeometry(s[0] || 0.35, s[1] || 0.8, 8, 24);
    case 'ring': return new THREE.RingGeometry(s[0] || 0.4, s[1] || 0.7, 64);
    case 'icosahedron': return new THREE.IcosahedronGeometry(s[0] || 0.7, s[1] || 0);
    case 'dodecahedron': return new THREE.DodecahedronGeometry(s[0] || 0.7, 0);
    case 'octahedron': return new THREE.OctahedronGeometry(s[0] || 0.7, 0);
  }
  return new THREE.BoxGeometry(1, 1, 1);
}
function material(o, tex) {
  const m = o.material || {};
  if (!tex && m.texture && m.texture !== 'plain') return surface(m, m.color);
  const base = {color: tex ? '#ffffff' : (m.color || '#6ee7b7'), metalness: m.metalness ?? 0.2,
    roughness: m.roughness ?? 0.45, emissive: m.emissive || '#000000', emissiveIntensity: m.emissive_intensity ?? 1,
    transparent: (m.opacity ?? 1) < 1 || !!tex || !!(o.keys && o.keys.opacity), opacity: m.opacity ?? 1,
    wireframe: !!m.wireframe, flatShading: !!m.flat, side: ['plane', 'image', 'text', 'ring'].includes(o.shape) ? THREE.DoubleSide : THREE.FrontSide};
  if (tex) {
    // a text or image panel shows its own colours: unlit, so the lights never grey it out
    return new THREE.MeshBasicMaterial({map: tex, transparent: true, opacity: m.opacity ?? 1,
      side: THREE.DoubleSide, toneMapped: false});
  }
  return new THREE.MeshStandardMaterial(base);
}
const nodes = {};
// ── surfaces: procedural textures for any material (owner: "detail to texture of all kinds") ──
function rng(seed) { let a = seed >>> 0; return () => { a += 0x6D2B79F5; let t = a; t = Math.imul(t ^ t >>> 15, t | 1); t ^= t + Math.imul(t ^ t >>> 7, t | 61); return ((t ^ t >>> 14) >>> 0) / 4294967296; }; }
function shade(hex, k) { const c = new THREE.Color(hex); const h = {}; c.getHSL(h); c.setHSL(h.h, h.s, Math.max(0, Math.min(1, h.l + k))); return '#' + c.getHexString(); }
const TEX_KINDS = ['plain', 'skin', 'fabric', 'denim', 'knit', 'plaid', 'stripes', 'dots', 'leather', 'fur', 'scales', 'wood', 'marble', 'metal', 'camo', 'checker'];
function makeTexture(spec) {
  const kind = spec.kind || 'plain', c1 = spec.color || '#888888', c2 = spec.color2 || shade(c1, -0.18), c3 = spec.color3 || shade(c1, 0.15);
  const S = 256, cv = document.createElement('canvas'); cv.width = cv.height = S; const g = cv.getContext('2d'); const r = rng(spec.seed || 7);
  g.fillStyle = c1; g.fillRect(0, 0, S, S);
  const line = (x0, y0, x1, y1, col, w, a) => { g.globalAlpha = a; g.strokeStyle = col; g.lineWidth = w; g.beginPath(); g.moveTo(x0, y0); g.lineTo(x1, y1); g.stroke(); g.globalAlpha = 1; };
  const dot = (x, y, rad, col, a) => { g.globalAlpha = a; g.fillStyle = col; g.beginPath(); g.arc(x, y, rad, 0, Math.PI * 2); g.fill(); g.globalAlpha = 1; };
  if (kind === 'skin') { for (let i = 0; i < 900; i++) dot(r() * S, r() * S, r() * 2 + 0.5, r() < .5 ? c2 : c3, 0.08); }
  else if (kind === 'fabric') { for (let i = 0; i < S; i += 4) { line(0, i, S, i, c2, 1.5, 0.25); line(i, 0, i, S, c3, 1.5, 0.18); } }
  else if (kind === 'denim') { for (let i = -S; i < S; i += 5) line(i, 0, i + S, S, c2, 2, 0.35); for (let i = 0; i < 1500; i++) dot(r() * S, r() * S, 0.8, '#ffffff', 0.08); }
  else if (kind === 'knit') { for (let y = 0; y < S; y += 12) for (let x = 0; x < S; x += 12) { line(x, y, x + 6, y + 10, c2, 3, 0.5); line(x + 12, y, x + 6, y + 10, c2, 3, 0.5); } }
  else if (kind === 'plaid') { for (let i = 0; i < S; i += 64) { g.globalAlpha = .35; g.fillStyle = c2; g.fillRect(i, 0, 24, S); g.fillRect(0, i, S, 24); g.globalAlpha = 1; line(i + 40, 0, i + 40, S, c3, 2, .6); line(0, i + 40, S, i + 40, c3, 2, .6); } }
  else if (kind === 'stripes') { for (let i = 0; i < S; i += 32) { g.fillStyle = c2; g.fillRect(0, i, S, 16); } }
  else if (kind === 'dots') { for (let y = 16; y < S; y += 32) for (let x = (y / 32 % 2) * 16 + 16; x < S; x += 32) dot(x, y, 7, c2, 1); }
  else if (kind === 'leather') { for (let i = 0; i < 260; i++) dot(r() * S, r() * S, r() * 9 + 3, c2, 0.12); for (let i = 0; i < 40; i++) { const x = r() * S, y = r() * S; line(x, y, x + r() * 30 - 15, y + r() * 30 - 15, c2, 1, .3); } }
  else if (kind === 'fur') { for (let i = 0; i < 2600; i++) { const x = r() * S, y = r() * S, a = r() * .6 + 1.2; line(x, y, x + Math.cos(a) * 7, y + Math.sin(a) * 7, r() < .5 ? c2 : c3, 1.2, .5); } }
  else if (kind === 'scales') { for (let y = 0; y < S + 16; y += 16) for (let x = (y / 16 % 2) * 12; x < S + 24; x += 24) { g.globalAlpha = .8; g.strokeStyle = c2; g.lineWidth = 2; g.beginPath(); g.arc(x, y, 12, 0, Math.PI); g.stroke(); g.globalAlpha = 1; } }
  else if (kind === 'wood') { for (let y = 0; y < S; y += 2) { const w = Math.sin(y * 0.09 + Math.sin(y * 0.013) * 4) * 0.5 + 0.5; line(0, y, S, y + r() * 2, w > .6 ? c2 : c3, 2, .35); } }
  else if (kind === 'marble') { for (let k = 0; k < 7; k++) { let x = r() * S, y = 0; g.globalAlpha = .45; g.strokeStyle = c2; g.lineWidth = r() * 2 + .5; g.beginPath(); g.moveTo(x, y); while (y < S) { x += (r() - .5) * 18; y += 8; g.lineTo(x, y); } g.stroke(); g.globalAlpha = 1; } }
  else if (kind === 'metal') { for (let y = 0; y < S; y++) line(0, y, S, y, r() < .5 ? c2 : c3, 1, .12); }
  else if (kind === 'camo') { for (let i = 0; i < 40; i++) dot(r() * S, r() * S, r() * 26 + 10, [c2, c3, shade(c1, -.3)][i % 3], .85); }
  else if (kind === 'checker') { for (let y = 0; y < S; y += 32) for (let x = 0; x < S; x += 32) if ((x + y) / 32 % 2) { g.fillStyle = c2; g.fillRect(x, y, 32, 32); } }
  const t = new THREE.CanvasTexture(cv); t.wrapS = t.wrapT = THREE.RepeatWrapping; t.repeat.set(spec.scale || 2, spec.scale || 2);
  t.colorSpace = THREE.SRGBColorSpace; t.anisotropy = 4; return t;
}
function surface(spec, fallback) {
  spec = (typeof spec === 'string') ? {color: spec} : (spec || {});
  const kind = spec.texture || spec.kind || 'plain';
  const color = spec.color || fallback || '#999999';
  const rough = {metal: .35, leather: .55, skin: .55, marble: .25, scales: .4}[kind] ?? .75;
  const m = new THREE.MeshStandardMaterial({color: kind === 'plain' ? color : '#ffffff', roughness: spec.roughness ?? rough,
    metalness: spec.metalness ?? (kind === 'metal' ? .85 : 0), side: THREE.DoubleSide});
  if (kind !== 'plain') m.map = makeTexture({kind, color, color2: spec.color2, color3: spec.color3, scale: spec.scale, seed: spec.seed});
  return m;
}

// ── rigs: one skeleton schema for any creature (owner: "characters won't always be humanoid") ──
// a bone: {name, parent, pos [x,y,z] from the parent, dir (the segment's direction), len, r,
//          shape capsule|sphere|box|cone|none, at (sphere centre offset), w, d}
function rigSpec(o) {
  const H = o.height || ({humanoid: 1.8, quadruped: 0.8, bird: 0.5, serpent: 0.25, tentacle: 1.0})[o.rig] || 1;
  const bw = ({slim: .85, regular: 1, strong: 1.25})[o.build || 'regular'] || 1;
  const D = [0, -1, 0], U = [0, 1, 0], F = [0, 0, 1];
  const S = {bones: [], face: null, upper: [], lower: [], chains: [], wear: {}};
  const add = (b) => { S.bones.push(b); return b; };
  if (o.rig === 'custom') { S.bones = o.bones || []; S.face = o.face_bone || null; return S; }
  if (o.rig === 'quadruped') {
    const L = o.length || H * 2;
    add({name: 'hips', pos: [0, H, -L * .45], dir: F, len: L * .5, r: H * .28 * bw});
    add({name: 'chest', parent: 'hips', pos: [0, 0, L * .5], dir: F, len: L * .42, r: H * .3 * bw});
    add({name: 'neck', parent: 'chest', pos: [0, H * .05, L * .4], dir: [0, .65, .76], len: H * .45, r: H * .13 * bw});
    add({name: 'head', parent: 'neck', pos: [0, H * .3, H * .34], shape: 'sphere', r: H * .2, at: [0, 0, H * .05]});
    add({name: 'snout', parent: 'head', pos: [0, -H * .04, H * .12], dir: F, len: H * .22, r: H * .09});
    for (const [s, x] of [['L', 1], ['R', -1]]) {
      add({name: 'ear' + s, parent: 'head', pos: [x * H * .1, H * .14, -H * .02], dir: [x * .3, 1, -.2], len: H * .16, r: H * .045, shape: 'cone'});
      add({name: 'frontLeg' + s, parent: 'chest', pos: [x * H * .2 * bw, -H * .12, L * .3], dir: D, len: H * .48, r: H * .08 * bw});
      add({name: 'frontShin' + s, parent: 'frontLeg' + s, pos: [0, -H * .48, 0], dir: D, len: H * .45, r: H * .06 * bw});
      add({name: 'backLeg' + s, parent: 'hips', pos: [x * H * .2 * bw, -H * .1, L * .05], dir: D, len: H * .5, r: H * .1 * bw});
      add({name: 'backShin' + s, parent: 'backLeg' + s, pos: [0, -H * .5, 0], dir: D, len: H * .43, r: H * .06 * bw});
    }
    const tail = []; let prev = 'hips', pos = [0, H * .08, 0];
    for (let i = 0; i < 4; i++) { const n = 'tail' + i; add({name: n, parent: prev, pos, dir: [0, .35, -1], len: H * .18, r: H * (.07 - i * .012)}); tail.push(n); prev = n; pos = [0, H * .063, -H * .17]; }
    S.chains.push(tail); S.face = 'head'; S.upper = ['chest', 'neck', 'head', 'frontLegL', 'frontLegR']; S.lower = ['hips', 'backLegL', 'backLegR'];
    S.wear = {collar: ['neck'], saddle: ['hips', 'chest'], coat: ['hips', 'chest', 'neck']};
    return S;
  }
  if (o.rig === 'bird') {
    add({name: 'hips', pos: [0, H, 0], dir: [0, .25, 1], len: H * .55, r: H * .25 * bw});
    add({name: 'neck', parent: 'hips', pos: [0, H * .14, H * .52], dir: [0, 1, .25], len: H * .25, r: H * .1});
    add({name: 'head', parent: 'neck', pos: [0, H * .25, H * .06], shape: 'sphere', r: H * .15});
    add({name: 'beak', parent: 'head', pos: [0, 0, H * .13], dir: F, len: H * .16, r: H * .045, shape: 'cone'});
    add({name: 'tail', parent: 'hips', pos: [0, H * .02, -H * .05], dir: [0, .1, -1], len: H * .3, r: H * .03, shape: 'box', w: H * .28, d: H * .03});
    for (const [s, x] of [['L', 1], ['R', -1]]) {
      add({name: 'wing' + s, parent: 'hips', pos: [x * H * .2, H * .12, H * .3], dir: [x, 0, -.2], len: H * .45, r: H * .03, shape: 'box', w: H * .04, d: H * .3});
      add({name: 'wingTip' + s, parent: 'wing' + s, pos: [x * H * .45, 0, -H * .09], dir: [x, 0, -.4], len: H * .4, r: H * .02, shape: 'box', w: H * .03, d: H * .22});
      add({name: 'leg' + s, parent: 'hips', pos: [x * H * .1, -H * .15, H * .2], dir: D, len: H * .5, r: H * .025});
      add({name: 'foot' + s, parent: 'leg' + s, pos: [0, -H * .5, 0], dir: F, len: H * .14, r: H * .02});
    }
    S.face = 'head'; S.upper = ['neck', 'head', 'wingL', 'wingR', 'wingTipL', 'wingTipR']; S.lower = ['hips', 'legL', 'legR'];
    return S;
  }
  if (o.rig === 'serpent') {
    const n = o.segments || 14, seg = (o.length || 3) / n; let prev = null; const chain = [];
    for (let i = 0; i < n; i++) { const nm = 'seg' + i; add({name: nm, parent: prev, pos: prev ? [0, 0, -seg] : [0, H, (o.length || 3) / 2], dir: [0, 0, -1], len: seg * 1.05, r: H * (1 - i / (n * 1.25))}); chain.push(nm); prev = nm; }
    add({name: 'head', parent: 'seg0', pos: [0, 0, H * .3], shape: 'sphere', r: H * 1.15, at: [0, 0, H * .3]});
    S.chains.push(chain); S.face = 'head'; S.upper = chain.slice(0, n >> 1).concat(['head']); S.lower = chain.slice(n >> 1);
    return S;
  }
  if (o.rig === 'tentacle') {
    add({name: 'mantle', pos: [0, H, 0], shape: 'sphere', r: H * .35, at: [0, H * .2, 0]});
    const arms = o.arms || 8, seg = H * .22;
    for (let a = 0; a < arms; a++) { const ang = a / arms * Math.PI * 2, dx = Math.cos(ang), dz = Math.sin(ang); let prev = 'mantle'; const chain = [];
      for (let i = 0; i < 6; i++) { const nm = `arm${a}_${i}`; add({name: nm, parent: prev, pos: i ? [dx * seg * .55, -seg * .8, dz * seg * .55] : [dx * H * .25, -H * .1, dz * H * .25], dir: [dx * .55, -.8, dz * .55], len: seg, r: H * (.08 - i * .011)}); chain.push(nm); prev = nm; }
      S.chains.push(chain); }
    S.face = 'mantle'; return S;
  }
  // humanoid
  const u = H / 8, hs = o.head || 1;
  add({name: 'hips', pos: [0, 4 * u, 0], shape: 'sphere', r: .72 * u * bw, at: [0, .05 * u, 0]});
  add({name: 'spine', parent: 'hips', pos: [0, .1 * u, 0], dir: U, len: 1.2 * u, r: .66 * u * bw});
  add({name: 'chest', parent: 'spine', pos: [0, 1.2 * u, 0], dir: U, len: 1.1 * u, r: .76 * u * bw});
  add({name: 'neck', parent: 'chest', pos: [0, 1.1 * u, 0], dir: U, len: .38 * u, r: .22 * u});
  add({name: 'head', parent: 'neck', pos: [0, .38 * u, 0], shape: 'sphere', r: .55 * u * hs, at: [0, .52 * u * hs, 0]});
  for (const [s, x] of [['L', 1], ['R', -1]]) {
    add({name: 'upperArm' + s, parent: 'chest', pos: [x * .95 * u * bw, .9 * u, 0], dir: D, len: 1.45 * u, r: .24 * u * bw});
    add({name: 'lowerArm' + s, parent: 'upperArm' + s, pos: [0, -1.45 * u, 0], dir: D, len: 1.25 * u, r: .2 * u * bw});
    add({name: 'hand' + s, parent: 'lowerArm' + s, pos: [0, -1.25 * u, 0], shape: 'sphere', r: .22 * u, at: [0, -.15 * u, 0]});
    add({name: 'thigh' + s, parent: 'hips', pos: [x * .42 * u * bw, -.15 * u, 0], dir: D, len: 2 * u, r: .32 * u * bw});
    add({name: 'shin' + s, parent: 'thigh' + s, pos: [0, -2 * u, 0], dir: D, len: 1.85 * u, r: .26 * u * bw});
    add({name: 'foot' + s, parent: 'shin' + s, pos: [0, -1.85 * u, 0], dir: F, len: .95 * u, r: .16 * u});
  }
  S.face = 'head';
  S.upper = ['spine', 'chest', 'neck', 'head', 'upperArmL', 'lowerArmL', 'handL', 'upperArmR', 'lowerArmR', 'handR'];
  S.lower = ['hips', 'thighL', 'shinL', 'footL', 'thighR', 'shinR', 'footR'];
  S.wear = {shirt: ['spine', 'chest', 'upperArmL', 'upperArmR'], longsleeve: ['spine', 'chest', 'upperArmL', 'upperArmR', 'lowerArmL', 'lowerArmR'],
    jacket: ['spine', 'chest', 'upperArmL', 'upperArmR', 'lowerArmL', 'lowerArmR'], pants: ['hips', 'thighL', 'thighR', 'shinL', 'shinR'],
    shorts: ['hips', 'thighL', 'thighR'], shoes: ['footL', 'footR'], gloves: ['handL', 'handR'], dress: ['spine', 'chest', 'hips']};
  return S;
}

// one skinned surface from a set of bones (inflate > 1 for clothing)
function skinnedSurface(spec, bones, index, names, inflate, material) {
  const BGU = window.__BGU; const geos = [];
  const Y = new THREE.Vector3(0, 1, 0);
  for (const b of spec.bones) {
    if (!names.includes(b.name) || b.shape === 'none') continue;
    const r = (b.r || 0.1) * inflate, len = b.len || 0;
    let g, along = false;
    if (b.shape === 'sphere' || !len) { g = new THREE.SphereGeometry(r, 24, 16); const at = b.at || [0, 0, 0]; g.translate(at[0], at[1], at[2]); }
    else if (b.shape === 'box') { g = new THREE.BoxGeometry((b.w || r * 2) * inflate, len, (b.d || r * 2) * inflate); g.translate(0, len / 2, 0); along = true; }
    else if (b.shape === 'cone') { g = new THREE.ConeGeometry(r, len, 16); g.translate(0, len / 2, 0); along = true; }
    else { g = new THREE.CapsuleGeometry(r, Math.max(0.001, len - 2 * r), 6, 16); g.translate(0, len / 2, 0); along = true; }
    g = g.index ? g.toNonIndexed() : g;
    const n = g.attributes.position.count, si = new Uint16Array(n * 4), sw = new Float32Array(n * 4);
    const own = index[b.name], par = b.parent != null && index[b.parent] != null ? index[b.parent] : own;
    for (let i = 0; i < n; i++) {
      const t = along ? g.attributes.position.getY(i) / Math.max(1e-6, len) : 1;
      const wp = (along && par !== own && t < 0.22) ? 0.5 * (1 - Math.max(0, t) / 0.22) : 0;   // blend into the parent at the joint
      si[i * 4] = own; si[i * 4 + 1] = par; sw[i * 4] = 1 - wp; sw[i * 4 + 1] = wp;
    }
    if (along) { const d = new THREE.Vector3(...(b.dir || [0, -1, 0])).normalize(); g.applyQuaternion(new THREE.Quaternion().setFromUnitVectors(Y, d)); }
    g.applyMatrix4(bones[b.name].matrixWorld);
    g.setAttribute('skinIndex', new THREE.Uint16BufferAttribute(si, 4)); g.setAttribute('skinWeight', new THREE.Float32BufferAttribute(sw, 4));
    g.deleteAttribute('uv') ; const uv = new Float32Array(n * 2); const p = g.attributes.position;
    for (let i = 0; i < n; i++) { uv[i * 2] = Math.atan2(p.getX(i), p.getZ(i)) / (Math.PI * 2) + .5; uv[i * 2 + 1] = p.getY(i); }
    g.setAttribute('uv', new THREE.Float32BufferAttribute(uv, 2));
    geos.push(g);
  }
  if (!geos.length) return null;
  const merged = BGU.mergeGeometries(geos, false); merged.computeVertexNormals();
  const mesh = new THREE.SkinnedMesh(merged, material); mesh.castShadow = true; mesh.receiveShadow = true;
  return mesh;
}

// face: eyes with lids, pupils, brows and a mouth, driven by expression weights
const EXPRESSIONS = {neutral: {}, smile: {smile: 1}, sad: {smile: -0.8, brow_sad: 1}, surprised: {open: .7, brow_up: 1, wide: 1},
  angry: {smile: -0.4, brow_angry: 1}, talk: {talk: 1}, sleepy: {blink: .7}, wink: {wink: 1}};
function makeFace(head, R, o) {
  const fc = Object.assign({eye: '#1b1d22', white: '#f4f4f0', brow: '#2b2b33', mouth: '#3a1418'}, o.face_colors || {});
  const F = {lids: [], pupils: [], brows: [], group: new THREE.Group()};
  const zf = R * 0.92, ys = R * .15;
  for (const sx of [-1, 1]) {
    const eye = new THREE.Mesh(new THREE.SphereGeometry(R * .2, 16, 12), new THREE.MeshStandardMaterial({color: fc.white, roughness: .3}));
    eye.position.set(sx * R * .36, ys, zf * .82); F.group.add(eye);
    const pupil = new THREE.Mesh(new THREE.SphereGeometry(R * .1, 12, 8), new THREE.MeshStandardMaterial({color: fc.eye, roughness: .2}));
    pupil.position.set(0, 0, R * .13); eye.add(pupil); F.pupils.push(pupil);
    const lid = new THREE.Mesh(new THREE.SphereGeometry(R * .215, 16, 8, 0, Math.PI * 2, 0, Math.PI / 2), new THREE.MeshStandardMaterial({color: o.face_skin || '#e0b18e', roughness: .6}));
    lid.position.copy(eye.position); lid.scale.y = .05; F.group.add(lid); F.lids.push({lid, sx});
    const brow = new THREE.Mesh(new THREE.BoxGeometry(R * .34, R * .06, R * .06), new THREE.MeshStandardMaterial({color: fc.brow}));
    brow.position.set(sx * R * .36, ys + R * .3, zf * .86); F.group.add(brow); F.brows.push({brow, sx, y: brow.position.y});
  }
  const arcM = new THREE.MeshStandardMaterial({color: fc.mouth, roughness: .5});
  F.mouth = new THREE.Mesh(new THREE.TorusGeometry(R * .26, R * .035, 8, 24, Math.PI), arcM); F.mouth.position.set(0, -R * .32, zf * .9); F.group.add(F.mouth);
  F.cavity = new THREE.Mesh(new THREE.CircleGeometry(R * .2, 24), arcM); F.cavity.position.set(0, -R * .36, zf * .93); F.group.add(F.cavity);
  head.add(F.group); return F;
}
function applyFace(F, w, t) {
  const blinkAuto = (t % 3.2) < .14 ? 1 : 0;
  const blink = Math.max(w.blink || 0, w.no_auto_blink ? 0 : blinkAuto);
  F.lids.forEach(({lid, sx}) => { const b = sx < 0 && w.wink ? 1 : blink; lid.scale.y = .05 + b * .95 - (w.wide || 0) * .04; });
  const look = w.look || [0, 0]; F.pupils.forEach(p => { p.position.x = look[0] * .06; p.position.y = look[1] * .06; });
  F.brows.forEach(({brow, sx, y}) => { brow.position.y = y + (w.brow_up || 0) * .06 - (w.brow_angry || 0) * .02;
    brow.rotation.z = sx * ((w.brow_angry || 0) * -.35 + (w.brow_sad || 0) * .35); });
  const s = w.smile || 0; F.mouth.rotation.z = s >= 0 ? Math.PI : 0; F.mouth.scale.set(1, Math.max(.15, Math.abs(s)), 1);
  const open = Math.max(w.open || 0, (w.talk || 0) * (0.5 + 0.5 * Math.sin(t * 18)));
  F.cavity.scale.set(.8, Math.max(.02, open), 1); F.cavity.visible = open > .03;
}

// clips per rig; a clip: degrees per bone at evenly spaced times over its period
function rigClips(o, spec, bones, root) {
  const q = (e) => new THREE.Quaternion().setFromEuler(new THREE.Euler(e[0] * D2R, (e[1] || 0) * D2R, (e[2] || 0) * D2R));
  const make = (name, T, rot, rootY) => {
    const tracks = [];
    for (const [b, keys] of Object.entries(rot)) { if (!bones[b]) continue;
      const times = keys.map((_, i) => keys.length > 1 ? i * T / (keys.length - 1) : 0); const vals = [];
      keys.forEach(e => { const k = q(e); vals.push(k.x, k.y, k.z, k.w); });
      tracks.push(new THREE.QuaternionKeyframeTrack(bones[b].name + '.quaternion', times, vals)); }
    if (rootY) { const b0 = spec.bones[0], base = bones[b0.name].position; const times = rootY.map((_, i) => i * T / (rootY.length - 1));
      const vals = []; rootY.forEach(dy => vals.push(base.x, base.y + dy, base.z)); tracks.push(new THREE.VectorKeyframeTrack(bones[b0.name].name + '.position', times, vals)); }
    return new THREE.AnimationClip(`${o.id}_${name}`, T, tracks);
  };
  const A = (n) => [n, 0, 0], Z = (n) => [0, 0, n], Yr = (n) => [0, n, 0];
  const H = o.height || 1;
  const wave = (chain, amp, T, axis, phase) => { const rot = {}; chain.forEach((b, i) => { const ks = []; for (let k = 0; k <= 8; k++) { const v = amp * Math.sin(k / 8 * Math.PI * 2 + i * (phase ?? .7)); ks.push(axis === 'y' ? Yr(v) : axis === 'z' ? Z(v) : A(v)); } rot[b] = ks; }); return rot; };
  const C = {};
  const rig = o.rig || 'humanoid';
  if (rig === 'humanoid') {
    C.idle = make('idle', 3, {chest: [A(0), A(2), A(0)], upperArmL: [Z(6), Z(9), Z(6)], upperArmR: [Z(-6), Z(-9), Z(-6)], head: [Yr(0), Yr(5), Yr(0)]});
    C.walk = make('walk', 1, {thighL: [A(-25), A(25), A(-25)], thighR: [A(25), A(-25), A(25)], shinL: [A(10), A(40), A(10)], shinR: [A(40), A(10), A(40)],
      upperArmL: [A(25), A(-25), A(25)], upperArmR: [A(-25), A(25), A(-25)], lowerArmL: [A(-15), A(-15), A(-15)], lowerArmR: [A(-15), A(-15), A(-15)]}, [0, H * .012, 0, H * .012, 0]);
    C.run = make('run', .6, {chest: [A(10), A(10), A(10)], thighL: [A(-45), A(40), A(-45)], thighR: [A(40), A(-45), A(40)], shinL: [A(20), A(80), A(20)], shinR: [A(80), A(20), A(80)],
      upperArmL: [A(45), A(-45), A(45)], upperArmR: [A(-45), A(45), A(-45)], lowerArmL: [A(-70), A(-70), A(-70)], lowerArmR: [A(-70), A(-70), A(-70)]}, [0, H * .03, 0, H * .03, 0]);
    C.wave = make('wave', 1.2, {upperArmR: [Z(-160), Z(-160), Z(-160)], lowerArmR: [Z(-25), Z(25), Z(-25)], head: [Z(0), Z(5), Z(0)]});
    C.point = make('point', 2, {upperArmR: [A(-85), A(-88), A(-85)], chest: [Yr(-12), Yr(-12), Yr(-12)], head: [Yr(-15), Yr(-15), Yr(-15)]});
    C.talk = make('talk', 2, {head: [A(0), A(6), A(-3), A(0)], upperArmR: [A(-30), A(-45), A(-30), A(-30)], lowerArmR: [A(-40), A(-65), A(-40), A(-40)]});
    C.cheer = make('cheer', 1, {upperArmL: [Z(150), Z(165), Z(150)], upperArmR: [Z(-150), Z(-165), Z(-150)]}, [0, H * .04, 0]);
    C.sit = make('sit', 1, {thighL: [A(-90), A(-90)], thighR: [A(-90), A(-90)], shinL: [A(90), A(90)], shinR: [A(90), A(90)]}, [-H * .23, -H * .23]);
  } else if (rig === 'quadruped') {
    C.idle = make('idle', 3, Object.assign({neck: [A(0), A(-4), A(0)], head: [Yr(0), Yr(8), Yr(0)]}, wave(spec.chains[0] || [], 10, 3, 'y')));
    C.walk = make('walk', 1, {frontLegL: [A(-22), A(22), A(-22)], backLegR: [A(-22), A(22), A(-22)], frontLegR: [A(22), A(-22), A(22)], backLegL: [A(22), A(-22), A(22)],
      frontShinL: [A(0), A(25), A(0)], frontShinR: [A(25), A(0), A(25)], backShinL: [A(25), A(0), A(25)], backShinR: [A(0), A(25), A(0)], neck: [A(0), A(-5), A(0)]});
    C.run = make('run', .5, {frontLegL: [A(-40), A(40), A(-40)], frontLegR: [A(-35), A(45), A(-35)], backLegL: [A(40), A(-40), A(40)], backLegR: [A(45), A(-35), A(45)], chest: [A(-5), A(5), A(-5)]}, [0, H * .08, 0]);
    C.sit = make('sit', 1, {backLegL: [A(-75), A(-75)], backLegR: [A(-75), A(-75)], backShinL: [A(80), A(80)], backShinR: [A(80), A(80)], hips: [A(30), A(30)]}, [-H * .3, -H * .3]);
    C.wag = make('wag', .5, wave(spec.chains[0] || [], 25, .5, 'y', .9));
  } else if (rig === 'bird') {
    C.idle = make('idle', 2, {neck: [A(0), A(-8), A(0)], head: [Yr(0), Yr(20), Yr(-10), Yr(0)]});
    C.fly = make('fly', .5, {wingL: [Z(-35), Z(40), Z(-35)], wingR: [Z(35), Z(-40), Z(35)], wingTipL: [Z(-20), Z(25), Z(-20)], wingTipR: [Z(20), Z(-25), Z(20)], legL: [A(-60), A(-60), A(-60)], legR: [A(-60), A(-60), A(-60)]}, [0, H * .15, 0]);
    C.walk = make('walk', .6, {legL: [A(-25), A(25), A(-25)], legR: [A(25), A(-25), A(25)], neck: [A(10), A(-10), A(10)]});
    C.peck = make('peck', 1, {neck: [A(0), A(55), A(0), A(0)], head: [A(0), A(25), A(0), A(0)]});
  } else if (rig === 'serpent') {
    C.slither = make('slither', 1.6, wave(spec.chains[0] || [], 14, 1.6, 'y', .6));
    C.idle = make('idle', 3, wave(spec.chains[0] || [], 4, 3, 'y', .4));
    C.strike = make('strike', 1.2, {seg0: [A(0), A(-35), A(10), A(0)], seg1: [A(0), A(-20), A(5), A(0)], seg2: [A(0), A(-10), A(0), A(0)]});
  } else if (rig === 'tentacle') {
    const all = {}; spec.chains.forEach((ch, i) => Object.assign(all, wave(ch, 14, 2, i % 2 ? 'x' : 'z', .8)));
    C.idle = make('idle', 2, all);
    const swim = {}; spec.chains.forEach(ch => ch.forEach((b, i) => { swim[b] = [A(0), A(-25 + i * 4), A(0)]; }));
    C.swim = make('swim', 1, swim, [0, H * .15, 0]);
  }
  for (const [name, def] of Object.entries(o.clips_def || {})) C[name] = make(name, def.T || def.seconds || 1, def.bones || {}, def.rootY);
  if (!Object.keys(C).length && spec.bones.length) C.idle = make('idle', 2, {[spec.bones[0].name]: [A(0), A(3), A(0)]});
  return C;
}
function maskClip(clip, names, bones) {
  const keep = new Set(names.map(n => bones[n] && bones[n].name).filter(Boolean));
  return new THREE.AnimationClip(clip.name + '_masked', clip.duration, clip.tracks.filter(t => keep.has(t.name.split('.')[0])));
}
const MIXAMO = {hips: 'Hips', spine: 'Spine', chest: 'Spine2', neck: 'Neck', head: 'Head',
  upperArmL: 'LeftArm', lowerArmL: 'LeftForeArm', handL: 'LeftHand', upperArmR: 'RightArm', lowerArmR: 'RightForeArm', handR: 'RightHand',
  thighL: 'LeftUpLeg', shinL: 'LeftLeg', footL: 'LeftFoot', thighR: 'RightUpLeg', shinR: 'RightLeg', footR: 'RightFoot'};
function retargetNames(spec, o, srcBones) {
  const have = new Set(srcBones.map(b => b.name)); const out = {};
  for (const b of spec.bones) {
    const mine = `${o.id}_${b.name}`; const want = (o.retarget && o.retarget.map && o.retarget.map[b.name]) || MIXAMO[b.name];
    const cands = [want, want && 'mixamorig:' + want, want && 'mixamorig' + want, want && 'mixamorig_' + want].filter(Boolean)
      .concat(srcBones.map(s => s.name).filter(n => n.endsWith('_' + b.name)));
    const hit = cands.find(c => have.has(c)); if (hit) out[mine] = hit;
  }
  return out;
}
function buildCreature(o) {
  const spec = rigSpec(o); const root = new THREE.Group(); root.name = o.id;
  const bones = {}, list = [], index = {};
  spec.bones.forEach((b, i) => { const bone = new THREE.Bone(); bone.name = `${o.id}_${b.name}`; bone.position.set(...(b.pos || [0, 0, 0]));
    (b.parent && bones[b.parent] ? bones[b.parent] : root).add(bone); bones[b.name] = bone; list.push(bone); index[b.name] = i; });
  root.updateMatrixWorld(true);
  const skeleton = new THREE.Skeleton(list);
  const skin = o.skin || {};
  const body = skinnedSurface(spec, bones, index, spec.bones.map(b => b.name), 1, surface(skin, skin.color || ({humanoid: '#e0b18e'})[o.rig || 'humanoid'] || '#8a8f99'));
  const meshes = [];
  if (body) { root.add(body); body.bind(skeleton, new THREE.Matrix4()); meshes.push(body); }
  for (const c of (o.clothes || [])) {
    const type = c.type || 'shirt'; const names = c.bones || spec.wear[type] || [];
    const inflate = ({jacket: 1.22, coat: 1.25, gloves: 1.1, shoes: 1.15})[type] || 1.12;
    const m = skinnedSurface(spec, bones, index, names, inflate, surface(c, c.color || '#4a5568'));
    if (m) { m.name = `${o.id}_${type}`; root.add(m); m.bind(skeleton, new THREE.Matrix4()); meshes.push(m); }
    if (type === 'skirt' || type === 'dress') { const hb = spec.bones.find(b => b.name === 'hips'); if (hb) {
      const r = hb.r || .2; const g = new THREE.CylinderGeometry(r * 1.1, r * (type === 'dress' ? 2.2 : 1.8), r * (type === 'dress' ? 3.4 : 2.2), 32, 1, true);
      const sk = new THREE.Mesh(g, surface(c, c.color)); sk.position.y = -r * (type === 'dress' ? 1.6 : 1.0); bones.hips.add(sk); sk.castShadow = true; } }
    if (type === 'hat' && bones.head) { const hb = spec.bones.find(b => b.name === 'head'); const R = hb.r || .1; const at = hb.at || [0, 0, 0];
      const crown = new THREE.Mesh(new THREE.CylinderGeometry(R * .8, R * .85, R * .7, 24), surface(c, c.color)); crown.position.set(at[0], at[1] + R * .85, at[2]);
      const brim = new THREE.Mesh(new THREE.CylinderGeometry(R * 1.35, R * 1.35, R * .06, 32), surface(c, c.color)); brim.position.set(at[0], at[1] + R * .55, at[2]);
      bones.head.add(crown, brim); }
    if (type === 'glasses' && bones.head) { const hb = spec.bones.find(b => b.name === 'head'); const R = hb.r || .1; const at = hb.at || [0, 0, 0];
      for (const sx of [-1, 1]) { const lens = new THREE.Mesh(new THREE.TorusGeometry(R * .22, R * .03, 8, 24), surface(c, c.color || '#111111'));
        lens.position.set(at[0] + sx * R * .36, at[1] + R * .15, at[2] + R * .95); bones.head.add(lens); } }
    if (type === 'cape' && bones.chest) { const cb = spec.bones.find(b => b.name === 'chest'); const R = cb.r || .2;
      const cape = new THREE.Mesh(new THREE.PlaneGeometry(R * 2.4, R * 5, 4, 8), surface(c, c.color)); cape.position.set(0, -R * 1.2, -R * .9); cape.rotation.x = .08; bones.chest.add(cape); }
  }
  let face = null;
  if (spec.face && bones[spec.face] && o.face !== false) {
    const hb = spec.bones.find(b => b.name === spec.face); const g = new THREE.Group(); const at = hb.at || [0, 0, 0]; g.position.set(...at);
    if (o.rig === 'quadruped' || o.rig === 'bird') g.rotation.x = 0; bones[spec.face].add(g);
    face = makeFace(g, hb.r || .1, Object.assign({face_skin: skin.color}, o));
  }
  const clips = rigClips(o, spec, bones, root);
  return {root, spec, bones, clips, skeleton, meshes, face};
}

const mixers = [];
const creatures = [];
window.__CLIPS = [];
function retargeted(o, cr) {
  const src = (window.__LOADED || {})[o.id + '__src']; if (!src || !window.__SKU) return null;
  let sk = null; src.obj.traverse(c => { if (!sk && c.isSkinnedMesh) sk = c; });
  const target = cr.meshes[0]; if (!sk || !target) return null;
  const pick = o.retarget.clip; const clip = typeof pick === 'number' ? src.clips[pick] : (src.clips.find(c => c.name === pick) || src.clips[0]);
  if (!clip) return null;
  const names = retargetNames(cr.spec, o, sk.skeleton.bones);
  const out = window.__SKU.retargetClip(target, sk, clip, {names, fps: 30});
  out.name = `${o.id}_retarget`; return out;
}
// ── characters: a bone skeleton (THREE.Bone) with parts on the bones, and clips ──
function makeCharacter(o) {
  const H = o.height || 1.8, u = H / 8;
  const bw = ({slim: 0.85, regular: 1, strong: 1.25})[o.build || 'regular'] || 1;
  const hs = o.head || 1;
  const C = Object.assign({skin: '#e0b18e', hair: '#2b2b33', shirt: '#6ee7b7', pants: '#2a3348', shoes: '#15171c'}, o.colors || {});
  const mat = (c, r) => new THREE.MeshStandardMaterial({color: c, roughness: r ?? 0.6});
  const root = new THREE.Group(); root.name = o.id;
  const bone = (name, parent, x, y) => { const b = new THREE.Bone(); b.name = `${o.id}_${name}`; b.position.set(x, y, 0); (parent || root).add(b); return b; };
  const limb = (b, len, r, color) => { const m = new THREE.Mesh(new THREE.CapsuleGeometry(r, Math.max(0.01, len - 2 * r), 6, 16), mat(color)); m.position.y = -len / 2; b.add(m); return m; };
  const B = {};
  B.hips = bone('hips', null, 0, 4 * u);
  B.spine = bone('spine', B.hips, 0, 0.15 * u); B.chest = bone('chest', B.spine, 0, 1.1 * u);
  B.neck = bone('neck', B.chest, 0, 1.25 * u); B.head = bone('head', B.neck, 0, 0.3 * u);
  const pelvis = new THREE.Mesh(new THREE.BoxGeometry(1.5 * u * bw, 0.9 * u, 0.85 * u), mat(C.pants)); pelvis.position.y = -0.1 * u; B.hips.add(pelvis);
  const torso = new THREE.Mesh(new THREE.CapsuleGeometry(0.75 * u * bw, 1.2 * u, 6, 16), mat(C.shirt)); torso.scale.z = 0.62; torso.position.y = 0.95 * u; B.spine.add(torso);
  const neckM = new THREE.Mesh(new THREE.CylinderGeometry(0.2 * u, 0.22 * u, 0.4 * u, 16), mat(C.skin)); neckM.position.y = 0.1 * u; B.neck.add(neckM);
  const headM = new THREE.Mesh(new THREE.SphereGeometry(0.5 * u * hs, 32, 24), mat(C.skin, 0.5)); headM.scale.set(0.9, 1.05, 0.95); headM.position.y = 0.55 * u * hs; B.head.add(headM);
  for (const sx of [-1, 1]) { const eye = new THREE.Mesh(new THREE.SphereGeometry(0.06 * u * hs, 12, 8), mat('#111318', 0.3)); eye.position.set(sx * 0.17 * u * hs, 0.62 * u * hs, 0.44 * u * hs); B.head.add(eye); }
  if ((o.hair || 'short') !== 'none') {
    const cap = new THREE.Mesh(new THREE.SphereGeometry(0.53 * u * hs, 32, 16, 0, Math.PI * 2, 0, Math.PI * (o.hair === 'long' ? 0.62 : 0.48)), mat(C.hair, 0.8));
    cap.position.y = 0.6 * u * hs; cap.rotation.x = -0.25; B.head.add(cap);
    if (o.hair === 'long') { const back = new THREE.Mesh(new THREE.CapsuleGeometry(0.4 * u * hs, 0.9 * u, 6, 12), mat(C.hair, 0.8)); back.position.set(0, 0.1 * u, -0.28 * u * hs); B.head.add(back); }
    if (o.hair === 'bun') { const bun = new THREE.Mesh(new THREE.SphereGeometry(0.22 * u * hs, 16, 12), mat(C.hair, 0.8)); bun.position.set(0, 1.08 * u * hs, -0.25 * u * hs); B.head.add(bun); }
  }
  for (const [side, sx] of [['L', 1], ['R', -1]]) {
    B['upperArm' + side] = bone('upperArm' + side, B.chest, sx * 0.95 * u * bw, 1.0 * u);
    B['lowerArm' + side] = bone('lowerArm' + side, B['upperArm' + side], 0, -1.45 * u);
    B['hand' + side] = bone('hand' + side, B['lowerArm' + side], 0, -1.25 * u);
    limb(B['upperArm' + side], 1.45 * u, 0.24 * u * bw, C.shirt); limb(B['lowerArm' + side], 1.25 * u, 0.2 * u * bw, C.skin);
    const hand = new THREE.Mesh(new THREE.SphereGeometry(0.22 * u, 16, 12), mat(C.skin)); hand.position.y = -0.18 * u; B['hand' + side].add(hand);
    B['thigh' + side] = bone('thigh' + side, B.hips, sx * 0.42 * u * bw, -0.15 * u);
    B['shin' + side] = bone('shin' + side, B['thigh' + side], 0, -2.0 * u);
    B['foot' + side] = bone('foot' + side, B['shin' + side], 0, -1.85 * u);
    limb(B['thigh' + side], 2.0 * u, 0.32 * u * bw, C.pants); limb(B['shin' + side], 1.85 * u, 0.26 * u * bw, C.pants);
    const foot = new THREE.Mesh(new THREE.BoxGeometry(0.42 * u, 0.3 * u, 0.95 * u), mat(C.shoes, 0.5)); foot.position.set(0, -0.12 * u, 0.25 * u); B['foot' + side].add(foot);
  }
  // clips: degrees per bone at evenly spaced times over one period; QuaternionKeyframeTracks
  const q = (e) => new THREE.Quaternion().setFromEuler(new THREE.Euler(e[0] * D2R, (e[1] || 0) * D2R, (e[2] || 0) * D2R));
  const clip = (name, T, rot, hipsY) => {
    const tracks = [];
    for (const [b, keys] of Object.entries(rot)) {
      const times = keys.map((_, i) => keys.length > 1 ? i * T / (keys.length - 1) : 0);
      const vals = []; keys.forEach(e => { const k = q(e); vals.push(k.x, k.y, k.z, k.w); });
      tracks.push(new THREE.QuaternionKeyframeTrack(B[b].name + '.quaternion', times, vals));
    }
    if (hipsY) { const times = hipsY.map((_, i) => i * T / (hipsY.length - 1));
      const vals = []; hipsY.forEach(dy => vals.push(0, 4 * u + dy * u, 0));
      tracks.push(new THREE.VectorKeyframeTrack(B.hips.name + '.position', times, vals)); }
    return new THREE.AnimationClip(`${o.id}_${name}`, T, tracks);
  };
  const A = (n) => [n, 0, 0];
  const clips = {
    idle: clip('idle', 3, {chest: [A(0), A(2), A(0)], upperArmL: [[0, 0, 6], [0, 0, 9], [0, 0, 6]], upperArmR: [[0, 0, -6], [0, 0, -9], [0, 0, -6]], head: [[0, 0, 0], [0, 5, 0], [0, 0, 0]]}),
    walk: clip('walk', 1, {thighL: [A(-25), A(25), A(-25)], thighR: [A(25), A(-25), A(25)], shinL: [A(10), A(40), A(10)], shinR: [A(40), A(10), A(40)],
      upperArmL: [A(25), A(-25), A(25)], upperArmR: [A(-25), A(25), A(-25)], lowerArmL: [A(-15), A(-15), A(-15)], lowerArmR: [A(-15), A(-15), A(-15)]}, [0, 0.1, 0, 0.1, 0]),
    run: clip('run', 0.6, {chest: [A(10), A(10), A(10)], thighL: [A(-45), A(40), A(-45)], thighR: [A(40), A(-45), A(40)], shinL: [A(20), A(80), A(20)], shinR: [A(80), A(20), A(80)],
      upperArmL: [A(45), A(-45), A(45)], upperArmR: [A(-45), A(45), A(-45)], lowerArmL: [A(-70), A(-70), A(-70)], lowerArmR: [A(-70), A(-70), A(-70)]}, [0, 0.25, 0, 0.25, 0]),
    wave: clip('wave', 1.2, {upperArmR: [[0, 0, -160], [0, 0, -160], [0, 0, -160]], lowerArmR: [[0, 0, -25], [0, 0, 25], [0, 0, -25]], head: [[0, 0, 0], [0, 0, 5], [0, 0, 0]]}),
    point: clip('point', 2, {upperArmR: [A(-85), A(-88), A(-85)], lowerArmR: [A(0), A(0), A(0)], chest: [[0, -12, 0], [0, -12, 0], [0, -12, 0]], head: [[0, -15, 0], [0, -15, 0], [0, -15, 0]]}),
    talk: clip('talk', 2, {head: [A(0), A(6), A(-3), A(0)], upperArmR: [A(-30), A(-45), A(-30), A(-30)], lowerArmR: [A(-40), A(-65), A(-40), A(-40)], upperArmL: [A(-10), A(-15), A(-20), A(-10)], lowerArmL: [A(-30), A(-35), A(-50), A(-30)]}),
    cheer: clip('cheer', 1, {upperArmL: [[0, 0, 150], [0, 0, 165], [0, 0, 150]], upperArmR: [[0, 0, -150], [0, 0, -165], [0, 0, -150]], lowerArmL: [[0, 0, 10], [0, 0, 20], [0, 0, 10]], lowerArmR: [[0, 0, -10], [0, 0, -20], [0, 0, -10]]}, [0, 0.35, 0]),
    sit: clip('sit', 1, {thighL: [A(-90), A(-90)], thighR: [A(-90), A(-90)], shinL: [A(90), A(90)], shinR: [A(90), A(90)]}, [-1.9, -1.9]),
  };
  return {root, clips, bones: B};
}
for (const o of P.objects || []) {
  if (o.shape === 'creature') {
    const cr = buildCreature(o); nodes[o.id] = cr.root; creatures.push({o, cr});
    const mixer = new THREE.AnimationMixer(cr.root); const acts = {};
    const layers = (o.clips && o.clips.length) ? o.clips : [{clip: o.retarget ? 'retarget' : (o.clip || Object.keys(cr.clips)[0]), weight: 1}];
    for (const L of layers) {
      let clip = L.clip === 'retarget' ? retargeted(o, cr) : cr.clips[L.clip];
      if (!clip) continue;
      if (L.mask) clip = maskClip(clip, Array.isArray(L.mask) ? L.mask : (cr.spec[L.mask] || []), cr.bones);
      const a = mixer.clipAction(clip); a.play(); a.setEffectiveWeight(L.weight ?? 1); acts[L.clip] = a; window.__CLIPS.push(clip);
    }
    mixers.push({mixer, o, acts});
    continue;
  }
  if (o.shape === 'character') {
    const ch = makeCharacter(o);
    nodes[o.id] = ch.root;
    ch.root.traverse(c => { if (c.isMesh) { c.castShadow = true; c.receiveShadow = true; } });
    const mixer = new THREE.AnimationMixer(ch.root);
    const chosen = ch.clips[o.clip || 'idle'] || ch.clips.idle;
    mixer.clipAction(chosen).play();
    mixers.push({mixer, o});
    window.__CLIPS.push(chosen);
    continue;
  }
  if (o.shape === 'model') {
    const m = (window.__LOADED || {})[o.id];
    if (!m) { nodes[o.id] = new THREE.Group(); continue; }
    const node = m.obj;
    if (o.fit) {   // scale the model so its largest side is `fit` units, standing on y = 0
      const box = new THREE.Box3().setFromObject(node), size = box.getSize(new THREE.Vector3());
      const k = o.fit / Math.max(1e-6, size.x, size.y, size.z); node.scale.multiplyScalar(k);
      const b2 = new THREE.Box3().setFromObject(node), c = b2.getCenter(new THREE.Vector3());
      const inner = new THREE.Group(); node.position.sub(new THREE.Vector3(c.x, b2.min.y, c.z)); inner.add(node);
      nodes[o.id] = inner;
    } else nodes[o.id] = node;
    nodes[o.id].traverse(c => { if (c.isMesh) { c.castShadow = true; c.receiveShadow = true; } });
    if (m.clips && m.clips.length) {
      const mixer = new THREE.AnimationMixer(node);
      const pick = typeof o.clip === 'number' ? m.clips[o.clip] : (m.clips.find(c => c.name === o.clip) || m.clips[0]);
      mixer.clipAction(pick).play();
      mixers.push({mixer, o});
    }
    continue;
  }
  let tex = null, aspect = null;
  if (o.shape === 'text') [tex, aspect] = panel(o.text || '', o.font_px || 96);
  if (o.shape === 'image') { const img = new Image(); img.src = o.image; tex = new THREE.Texture(img);
    img.onload = () => { tex.needsUpdate = true }; tex.colorSpace = THREE.SRGBColorSpace; }
  const geo = (o.shape === 'text' && !o.size) ? new THREE.PlaneGeometry(aspect * (o.height || 0.6), o.height || 0.6) : geometry(o);
  const mesh = new THREE.Mesh(geo, material(o, tex));
  mesh.castShadow = true; mesh.receiveShadow = true;
  nodes[o.id] = mesh;
}
for (const o of P.objects || []) (o.parent ? nodes[o.parent] : scene).add(nodes[o.id]);
if (P.ground) {
  const g = new THREE.Mesh(new THREE.PlaneGeometry(60, 60), new THREE.MeshStandardMaterial({color: P.ground.color || '#141922', roughness: 0.9}));
  g.rotation.x = -Math.PI / 2; g.receiveShadow = true; scene.add(g);
}
for (const l of P.lights || []) {
  let L;
  const c = l.color || '#ffffff', i = l.intensity ?? 1;
  if (l.type === 'ambient') L = new THREE.AmbientLight(c, i);
  else if (l.type === 'hemisphere') L = new THREE.HemisphereLight(c, l.ground_color || '#202430', i);
  else if (l.type === 'directional') L = new THREE.DirectionalLight(c, i);
  else if (l.type === 'point') L = new THREE.PointLight(c, i * 10, 0, 2);
  else L = new THREE.SpotLight(c, i * 10, 0, (l.angle || 30) * D2R, 0.3, 2);
  if (l.position) L.position.set(...l.position);
  if (L.target && l.target) { L.target.position.set(...l.target); scene.add(L.target); }
  if (l.shadow && L.shadow) { L.castShadow = true; L.shadow.mapSize.set(1024, 1024); }
  scene.add(L);
}
const rigs = [];
for (const r of P.rigs || []) {
  const root = new THREE.Object3D(); root.position.set(...(r.base || [0, 0, 0])); scene.add(root);
  const joints = []; let parent = root;
  const mat = new THREE.MeshStandardMaterial({color: r.color || '#7aa2ff', roughness: 0.4, metalness: 0.3});
  (r.bones || []).forEach((len, i) => {
    const j = new THREE.Object3D(); if (i > 0) j.position.y = r.bones[i - 1]; parent.add(j);
    const seg = new THREE.Mesh(new THREE.CapsuleGeometry(r.thickness || 0.08, Math.max(0.01, len - 2 * (r.thickness || 0.08)), 6, 16), mat);
    seg.position.y = len / 2; seg.castShadow = true; j.add(seg);
    joints.push(j); parent = j;
  });
  const tip = new THREE.Object3D(); tip.position.y = (r.bones || [1]).slice(-1)[0]; parent.add(tip);
  rigs.push({spec: r, joints, tip});
}
function solveIK(rig, target, iters) {
  const tgt = new THREE.Vector3(...target), tipW = new THREE.Vector3(), jW = new THREE.Vector3();
  for (let n = 0; n < (iters || 12); n++) {
    for (let k = rig.joints.length - 1; k >= 0; k--) {
      const j = rig.joints[k];
      rig.tip.getWorldPosition(tipW); j.getWorldPosition(jW);
      const a = tipW.clone().sub(jW).normalize(), b = tgt.clone().sub(jW).normalize();
      const q = new THREE.Quaternion().setFromUnitVectors(a, b);
      const pq = new THREE.Quaternion(); j.parent.getWorldQuaternion(pq);
      const wq = new THREE.Quaternion(); j.getWorldQuaternion(wq);
      j.quaternion.copy(pq.clone().invert().multiply(q.multiply(wq)));
      j.updateMatrixWorld(true);
    }
  }
}
window.render = (t) => {
  for (const o of P.objects || []) {
    const n = nodes[o.id], k = o.keys || {};
    const pos = sample(k.position, t, o.ease) || o.position || [0, 0, 0];
    const rot = sample(k.rotation, t, o.ease) || o.rotation || [0, 0, 0];
    const sc = sample(k.scale, t, o.ease) || o.scale || [1, 1, 1];
    n.position.set(...pos);
    if (o.float) n.position.y += (o.float.amp || 0.1) * Math.sin(2 * Math.PI * t / (o.float.period || 2));
    n.rotation.set(rot[0] * D2R, rot[1] * D2R, rot[2] * D2R);
    if (o.spin) { const ax = o.spin.axis || 'y'; n.rotation[ax] += 2 * Math.PI * (o.spin.turns || 1) * t / P.seconds; }
    n.scale.set(...sc);
    const op = sample(k.opacity, t, o.ease); if (op !== null && n.material) n.material.opacity = op;
  }
  for (const mx of mixers) {
    for (const [name, keys] of Object.entries(mx.o.blend_keys || {})) {   // clip weights over time
      const w = sample(keys, t, 'inout'); if (w !== null && mx.acts && mx.acts[name]) mx.acts[name].setEffectiveWeight(w);
    }
    mx.mixer.setTime(t * (mx.o.anim_speed || 1));
  }
  for (const {o, cr} of creatures) {
    if (!cr.face) continue;
    const w = Object.assign({}, EXPRESSIONS[o.expression || 'neutral'] || {});
    for (const [k, keys] of Object.entries(o.face_keys || {})) { const v = sample(keys, t, 'inout'); if (v !== null) w[k] = v; }
    applyFace(cr.face, w, t);
  }
  for (const r of rigs) {
    const ang = sample(r.spec.angles, t, 'inout');
    if (ang) r.joints.forEach((j, i) => { j.rotation.set(0, 0, (ang[i] || 0) * D2R) });
    const ik = r.spec.ik;
    if (ik) { const tg = Array.isArray(ik.target[0]) ? sample(ik.target, t, 'inout') : ik.target; scene.updateMatrixWorld(true); solveIK(r, tg, ik.iterations); }
  }
  const C = P.camera || {};
  let cp = sample((C.keys || {}).position, t, 'inout') || C.position || [0, 1.6, 6];
  if (C.orbit) { const a = ((C.orbit.start_deg || 0) * D2R) + 2 * Math.PI * (C.orbit.turns ?? 1) * t / P.seconds;
    const rad = C.orbit.radius || 6; cp = [Math.sin(a) * rad, C.orbit.height ?? 1.6, Math.cos(a) * rad]; }
  cam.position.set(...cp);
  const fov = sample((C.keys || {}).fov, t, 'inout'); if (fov !== null) { cam.fov = fov; cam.updateProjectionMatrix(); }
  cam.lookAt(...(sample((C.keys || {}).target, t, 'inout') || C.target || [0, 0, 0]));
  renderer.render(scene, cam);
};
window.__exportScene = async (fmt) => {
  const E = window.__EXPORTERS[fmt];
  const mod = await import('three/addons/' + E[1]);
  const ex = new mod[E[0]]();
  const clips = [].concat(...Object.values(window.__LOADED || {}).map(m => m.clips || []), window.__CLIPS || []);
  let out;
  if (fmt === 'glb' || fmt === 'gltf') out = await ex.parseAsync(scene, {binary: fmt === 'glb', animations: clips});
  else if (fmt === 'stl') out = ex.parse(scene, {binary: true});
  else if (fmt === 'ply') out = await new Promise(res => ex.parse(scene, res, {binary: true}));
  else if (fmt === 'usdz') out = await ex.parse(scene);
  else out = ex.parse(scene);
  if (typeof out === 'string') return btoa(unescape(encodeURIComponent(out)));
  if (!(out instanceof ArrayBuffer || ArrayBuffer.isView(out))) return btoa(unescape(encodeURIComponent(JSON.stringify(out))));
  const bytes = out instanceof ArrayBuffer ? new Uint8Array(out) : new Uint8Array(out.buffer, out.byteOffset, out.byteLength);
  let bin = ''; for (let i = 0; i < bytes.length; i += 32768) bin += String.fromCharCode.apply(null, bytes.subarray(i, i + 32768));
  return btoa(bin);
};
window.__sceneReady = true;
window.render(0);
"""


ORIGIN = "https://iris.local"
THREE_ROOT = Path(__file__).resolve().parents[3] / "node_modules" / "three"
# Blender's exchange formats (owner 2026-12-08: "handle all file types that blender typically
# uses"). `.blend` itself is Blender's memory dump - no reader exists outside Blender.
LOADERS = {".glb": ("GLTFLoader", "loaders/GLTFLoader.js"), ".gltf": ("GLTFLoader", "loaders/GLTFLoader.js"),
           ".fbx": ("FBXLoader", "loaders/FBXLoader.js"), ".obj": ("OBJLoader", "loaders/OBJLoader.js"),
           ".stl": ("STLLoader", "loaders/STLLoader.js"), ".ply": ("PLYLoader", "loaders/PLYLoader.js"),
           ".dae": ("ColladaLoader", "loaders/ColladaLoader.js"), ".usdz": ("USDZLoader", "loaders/USDZLoader.js"),
           ".3mf": ("ThreeMFLoader", "loaders/3MFLoader.js")}
EXPORTERS = {"glb": ("GLTFExporter", "exporters/GLTFExporter.js"), "gltf": ("GLTFExporter", "exporters/GLTFExporter.js"),
             "obj": ("OBJExporter", "exporters/OBJExporter.js"), "stl": ("STLExporter", "exporters/STLExporter.js"),
             "ply": ("PLYExporter", "exporters/PLYExporter.js"), "usdz": ("USDZExporter", "exporters/USDZExporter.js")}
EXPORT_MIME = {"glb": "model/gltf-binary", "gltf": "model/gltf+json", "obj": "text/plain", "stl": "model/stl",
               "ply": "application/octet-stream", "usdz": "model/vnd.usdz+zip"}
_SERVE: Dict[str, Any] = {}      # token -> (folder, {alias: real path}) for model files and their siblings


def serve_url(path: Path, ext: str) -> str:
    """A URL the page can load a model from; its folder is served too (a .gltf's .bin and
    textures resolve). A media blob has no extension: it gets an alias with `ext`."""
    import hashlib

    path = Path(path).resolve()
    token = hashlib.sha1(str(path.parent).encode("utf-8")).hexdigest()[:12]
    folder, aliases = _SERVE.setdefault(token, (path.parent, {}))
    name = path.name if path.suffix.lower() == ext else f"{path.name}{ext}"
    if name != path.name:
        aliases[name] = path
    while len(_SERVE) > 64:
        _SERVE.pop(next(iter(_SERVE)))
    return f"{ORIGIN}/file/{token}/{name}"


_TYPES = {".js": "text/javascript", ".json": "application/json", ".wasm": "application/wasm",
          ".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".webp": "image/webp"}


async def route(r) -> None:
    """The page's network: three.js from node_modules, model files from their folders, data:
    and about: - nothing else (a scene is self-contained)."""
    from urllib.parse import unquote

    url = r.request.url
    if url.startswith(("data:", "about:")):
        await r.continue_()
        return
    try:
        if url.startswith(ORIGIN + "/three/"):
            f = (THREE_ROOT / unquote(url[len(ORIGIN) + 7:].split("?")[0])).resolve()
            ok = str(f).startswith(str(THREE_ROOT.resolve()))
        elif url.startswith(ORIGIN + "/file/"):
            token, _, name = url[len(ORIGIN) + 6:].split("?")[0].partition("/")
            folder, aliases = _SERVE.get(token, (None, {}))
            name = unquote(name)
            f = aliases.get(name) or ((folder / name).resolve() if folder else None)
            ok = f is not None and (name in aliases or str(f).startswith(str(Path(folder).resolve())))
        else:
            ok, f = False, None
        if ok and f is not None and f.is_file():
            await r.fulfill(status=200, body=f.read_bytes(), headers={
                "Content-Type": _TYPES.get(f.suffix.lower(), "application/octet-stream"),
                "Access-Control-Allow-Origin": "*"})
            return
    except Exception:  # noqa: BLE001 - a missing file is a 404 for the loader to report
        pass
    if url.startswith(ORIGIN):
        await r.fulfill(status=404, body=b"", headers={"Access-Control-Allow-Origin": "*"})
    else:
        await r.abort()


def html(prog: Dict[str, Any], models: Dict[str, str] = None) -> str:
    """The page that renders the program: an ES module graph (three r160 + the loaders and
    exporters it needs) served from ORIGIN by `route`; window.__sceneReady turns true once
    every model is loaded."""
    bg = "transparent" if prog.get("background") == "transparent" else (prog.get("background") or "#0b0e14")
    data = json.dumps(prog).replace("</", "<\\/")
    imports = json.dumps({"imports": {"three": f"{ORIGIN}/three/build/three.module.min.js",
                                      "three/addons/": f"{ORIGIN}/three/examples/jsm/"}})
    loaders = json.dumps({k: list(v) for k, v in LOADERS.items()})
    exporters = json.dumps({k: list(v) for k, v in EXPORTERS.items()})
    boot = f"""
import * as THREE from 'three';
window.THREE = THREE;
const LOADERS = {loaders};
window.__EXPORTERS = {exporters};
window.__LOADED = {{}};
try {{
  const objs = (window.__PROG.objects || []);
  if (objs.some(o => o.shape === 'creature')) window.__BGU = await import('three/addons/utils/BufferGeometryUtils.js');
  if (objs.some(o => o.shape === 'creature' && o.retarget)) window.__SKU = await import('three/addons/utils/SkeletonUtils.js');
  for (const [id, url] of Object.entries(window.__MODELS || {{}})) {{
    const ext = '.' + url.split('?')[0].split('.').pop().toLowerCase();
    const [name, path] = LOADERS[ext];
    const mod = await import('three/addons/' + path);
    const res = await new mod[name]().loadAsync(url);
    let obj, clips = [];
    if (res && res.scene) {{ obj = res.scene; clips = res.animations || []; }}
    else if (res && res.isBufferGeometry) {{
      if (!res.attributes.normal) res.computeVertexNormals();
      obj = new THREE.Mesh(res, new THREE.MeshStandardMaterial({{color: '#c8ccd4', roughness: 0.5, vertexColors: !!res.attributes.color}}));
    }} else {{ obj = res; clips = (res && res.animations) || []; }}
    window.__LOADED[id] = {{obj, clips}};
  }}
}} catch (e) {{ window.__sceneError = String(e && e.message || e); }}
"""
    return (f"<!doctype html><html><head><meta charset='utf-8'><style>html,body{{margin:0;background:{bg}}}"
            f"canvas{{display:block;width:100vw;height:100vh}}</style>"
            f"<script type='importmap'>{imports}</script></head><body><canvas id='c' "
            f"width='{int(prog['w'])}' height='{int(prog['h'])}'></canvas>"
            f"<script>window.__PROG={data};window.__MODELS={json.dumps(models or {})};"
            f"window.__sceneReady=false;</script>"
            f"<script type='module'>{boot}\n{_RUNTIME}</script></body></html>")
