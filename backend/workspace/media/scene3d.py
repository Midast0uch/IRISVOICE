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
          "icosahedron", "dodecahedron", "octahedron", "text", "image", "model", "character")
CHAR_CLIPS = ("idle", "walk", "run", "wave", "point", "talk", "cheer", "sit")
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
const mixers = [];
window.__CLIPS = [];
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
  for (const mx of mixers) mx.mixer.setTime(t * (mx.o.anim_speed || 1));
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
