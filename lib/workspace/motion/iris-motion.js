/* IRIS motion kit - injected into every video_graphic / layer page as window.M.
 * Every function is a PURE function of time t (seconds): the renderer steps frames with
 * window.render(t), so a timeline seeks exactly, never drifts, and any frame can be drawn
 * first. Ours (no third-party licence): easing, stagger, split text, SVG path draw, springs,
 * counters and a seekable timeline that the model composes instead of hand-writing tweens.
 */
(function () {
  'use strict';
  const clamp = (v, a, b) => Math.min(b, Math.max(a, v));
  const lerp = (a, b, p) => a + (b - a) * p;

  // ── easing ───────────────────────────────────────────────────────────────
  const pow = (k) => ({ in: (p) => Math.pow(p, k), out: (p) => 1 - Math.pow(1 - p, k),
    inOut: (p) => (p < 0.5 ? Math.pow(2 * p, k) / 2 : 1 - Math.pow(2 - 2 * p, k) / 2) });
  const q2 = pow(2), q3 = pow(3), q4 = pow(4), q5 = pow(5);
  function cubicBezier(x1, y1, x2, y2) {
    const bx = (t) => 3 * x1 * t * (1 - t) * (1 - t) + 3 * x2 * t * t * (1 - t) + t * t * t;
    const by = (t) => 3 * y1 * t * (1 - t) * (1 - t) + 3 * y2 * t * t * (1 - t) + t * t * t;
    return (p) => { let lo = 0, hi = 1; for (let i = 0; i < 30; i++) { const m = (lo + hi) / 2; if (bx(m) < p) lo = m; else hi = m; } return by((lo + hi) / 2); };
  }
  const ease = {
    linear: (p) => p,
    inQuad: q2.in, outQuad: q2.out, inOutQuad: q2.inOut,
    inCubic: q3.in, outCubic: q3.out, inOutCubic: q3.inOut,
    inQuart: q4.in, outQuart: q4.out, inOutQuart: q4.inOut,
    inQuint: q5.in, outQuint: q5.out, inOutQuint: q5.inOut,
    inSine: (p) => 1 - Math.cos((p * Math.PI) / 2), outSine: (p) => Math.sin((p * Math.PI) / 2),
    inOutSine: (p) => -(Math.cos(Math.PI * p) - 1) / 2,
    inExpo: (p) => (p === 0 ? 0 : Math.pow(2, 10 * p - 10)), outExpo: (p) => (p === 1 ? 1 : 1 - Math.pow(2, -10 * p)),
    inOutExpo: (p) => (p === 0 || p === 1 ? p : p < 0.5 ? Math.pow(2, 20 * p - 10) / 2 : (2 - Math.pow(2, -20 * p + 10)) / 2),
    inCirc: (p) => 1 - Math.sqrt(1 - p * p), outCirc: (p) => Math.sqrt(1 - Math.pow(p - 1, 2)),
    inBack: (p) => 2.70158 * p * p * p - 1.70158 * p * p,
    outBack: (p) => 1 + 2.70158 * Math.pow(p - 1, 3) + 1.70158 * Math.pow(p - 1, 2),
    inOutBack: (p) => { const c = 2.5949095; return p < 0.5 ? (Math.pow(2 * p, 2) * ((c + 1) * 2 * p - c)) / 2 : (Math.pow(2 * p - 2, 2) * ((c + 1) * (p * 2 - 2) + c) + 2) / 2; },
    outElastic: (p) => (p === 0 || p === 1 ? p : Math.pow(2, -10 * p) * Math.sin((p * 10 - 0.75) * ((2 * Math.PI) / 3)) + 1),
    outBounce: (p) => { const n = 7.5625, d = 2.75; if (p < 1 / d) return n * p * p; if (p < 2 / d) return n * (p -= 1.5 / d) * p + 0.75; if (p < 2.5 / d) return n * (p -= 2.25 / d) * p + 0.9375; return n * (p -= 2.625 / d) * p + 0.984375; },
    steps: (n) => (p) => Math.floor(p * n) / n,
    cubicBezier,
  };
  const easeOf = (e) => (typeof e === 'function' ? e : ease[e] || ease.outCubic);

  // progress of a tween that starts at `at` and lasts `dur` (0..1, eased)
  const progress = (t, at, dur, e) => easeOf(e)(clamp(dur > 0 ? (t - at) / dur : t >= at ? 1 : 0, 0, 1));
  const tween = (t, at, dur, from, to, e) => lerp(from, to, progress(t, at, dur, e));

  // delay of item i of n: each = seconds between items; from start|end|center|edges|random
  function stagger(i, each, opts) {
    const o = typeof opts === 'string' ? { from: opts } : opts || {};
    const n = o.n || 1, from = o.from || 'start';
    let k = i;
    if (from === 'end') k = n - 1 - i;
    else if (from === 'center') k = Math.abs(i - (n - 1) / 2);
    else if (from === 'edges') k = (n - 1) / 2 - Math.abs(i - (n - 1) / 2);
    else if (from === 'random') { const x = Math.sin((i + 1) * 12.9898 + (o.seed || 0) * 78.233) * 43758.5453; k = (x - Math.floor(x)) * (n - 1); }
    return k * each;
  }

  // a damped spring from `from` to `to` released at `at` - closed form, so it seeks exactly
  function spring(t, opts) {
    const o = opts || {};
    const from = o.from ?? 0, to = o.to ?? 1, at = o.at ?? 0, k = o.stiffness ?? 170, c = o.damping ?? 14, m = o.mass ?? 1;
    const x = t - at; if (x <= 0) return from;
    const w0 = Math.sqrt(k / m), z = c / (2 * Math.sqrt(k * m)), d = from - to, v0 = -(o.velocity ?? 0);
    let y;
    if (z < 1) { const wd = w0 * Math.sqrt(1 - z * z); y = Math.exp(-z * w0 * x) * (d * Math.cos(wd * x) + ((z * w0 * d + v0) / wd) * Math.sin(wd * x)); }
    else if (z === 1) y = Math.exp(-w0 * x) * (d + (v0 + w0 * d) * x);
    else { const r1 = -w0 * (z - Math.sqrt(z * z - 1)), r2 = -w0 * (z + Math.sqrt(z * z - 1)); const B = (v0 - r1 * d) / (r2 - r1); y = (d - B) * Math.exp(r1 * x) + B * Math.exp(r2 * x); }
    return to + y;
  }

  // ── text and SVG ──────────────────────────────────────────────────────────
  // split an element's text into spans once (chars | words | lines); returns the spans
  function splitText(el, by) {
    el = typeof el === 'string' ? document.querySelector(el) : el;
    if (!el) return [];
    by = by || 'chars';
    if (el.__split && el.__split.by === by) return el.__split.parts;
    const text = el.textContent;
    el.textContent = '';
    const parts = [];
    const span = (s, cls) => { const e = document.createElement('span'); e.className = cls; e.textContent = s; e.style.display = 'inline-block'; e.style.whiteSpace = 'pre'; el.appendChild(e); return e; };
    if (by === 'words' || by === 'lines') {
      text.split(/(\s+)/).forEach((w) => { if (/^\s+$/.test(w)) el.appendChild(document.createTextNode(w)); else if (w) parts.push(span(w, 'w')); });
      if (by === 'lines') {   // group words by their rendered top
        const rows = []; let top = null;
        for (const p of parts) { const y = p.offsetTop; if (top === null || Math.abs(y - top) > 2) { rows.push([]); top = y; } rows[rows.length - 1].push(p); }
        el.__split = { by, parts: rows }; return rows;
      }
    } else for (const ch of Array.from(text)) parts.push(span(ch, 'c'));
    el.__split = { by, parts };
    return parts;
  }
  // draw an SVG path / line / circle stroke from 0 to p (0..1)
  function drawPath(el, p) {
    el = typeof el === 'string' ? document.querySelector(el) : el;
    if (!el || !el.getTotalLength) return;
    const L = el.__len || (el.__len = el.getTotalLength());
    el.style.strokeDasharray = `${L} ${L}`;
    el.style.strokeDashoffset = String(L * (1 - clamp(p, 0, 1)));
  }
  // a number that counts from `from` to `to` (formatted)
  function counter(el, t, at, dur, from, to, opts) {
    const o = opts || {};
    el = typeof el === 'string' ? document.querySelector(el) : el;
    const v = tween(t, at, dur, from, to, o.ease || 'outExpo');
    let s = v.toFixed(o.decimals ?? 0);
    if (o.separator !== false) s = s.replace(/\B(?=(\d{3})+(?!\d))/g, o.separator || ',');
    const out = (o.prefix || '') + s + (o.suffix || '');
    if (el) el.textContent = out;
    return out;
  }

  // ── the timeline: declare tweens, then seek(t) applies all of them (pure) ──
  const DEF = { x: 0, y: 0, scale: 1, scaleX: 1, scaleY: 1, rotate: 0, skewX: 0, opacity: 1, blur: 0 };
  const TRANSFORM = ['x', 'y', 'scale', 'scaleX', 'scaleY', 'rotate', 'skewX'];
  const targetsOf = (tg) => (typeof tg === 'string' ? Array.from(document.querySelectorAll(tg)) : Array.isArray(tg) || tg instanceof NodeList ? Array.from(tg) : [tg]);
  function timeline() {
    const tracks = new Map();   // element -> prop -> [{at, dur, from, to, ease}]
    let end = 0;
    const add = (el, prop, tw) => { if (!tracks.has(el)) tracks.set(el, {}); const tr = tracks.get(el); (tr[prop] = tr[prop] || []).push(tw); tr[prop].sort((a, b) => a.at - b.at); end = Math.max(end, tw.at + tw.dur); };
    const last = (el, prop) => { const tr = tracks.get(el); const l = tr && tr[prop]; return l && l.length ? l[l.length - 1].to : undefined; };
    const api = {
      // to(targets, {x, y, scale, rotate, opacity, blur, '--var', any CSS number, attr: {...}}, at, dur, ease, {stagger})
      to(tg, props, at, dur, e, opts) { return api.fromTo(tg, null, props, at, dur, e, opts); },
      from(tg, props, at, dur, e, opts) {
        const els = targetsOf(tg), to = {};
        for (const k of Object.keys(props)) to[k] = k === 'attr' ? null : DEF[k] ?? 0;
        return api.fromTo(els, props, to, at, dur, e, opts);
      },
      fromTo(tg, from, to, at, dur, e, opts) {
        const els = targetsOf(tg), o = opts || {};
        els.forEach((el, i) => {
          const d = o.stagger ? stagger(i, o.stagger.each ?? o.stagger, { n: els.length, ...(o.stagger.each ? o.stagger : {}) }) : 0;
          for (const [k, v] of Object.entries(to)) {
            if (k === 'attr') { for (const [a, av] of Object.entries(v || {})) add(el, '@' + a, { at: at + d, dur, from: (from && from.attr && from.attr[a]) ?? last(el, '@' + a) ?? parseFloat(el.getAttribute(a)) ?? 0, to: av, ease: e }); continue; }
            const f = from && from[k] !== undefined ? from[k] : last(el, k) ?? DEF[k] ?? 0;
            add(el, k, { at: at + d, dur, from: f, to: v === null ? DEF[k] ?? 0 : v, ease: e });
          }
        });
        return api;
      },
      set(tg, props, at) { return api.fromTo(tg, props, props, at || 0, 0, 'linear'); },
      call(fn, at) { add(api, '#call', { at, dur: 0, from: 0, to: 0, fn }); return api; },
      duration: () => end,
      seek(t) {
        for (const [el, tr] of tracks) {
          if (el === api) { for (const c of tr['#call'] || []) if (t >= c.at) c.fn(t); continue; }
          const val = {};
          for (const [prop, list] of Object.entries(tr)) {
            let tw = list[0];
            for (const x of list) if (x.at <= t) tw = x;
            val[prop] = typeof tw.to === 'number' ? tween(t, tw.at, tw.dur, tw.from, tw.to, tw.ease) : t >= tw.at + tw.dur ? tw.to : tw.from;
          }
          const tf = [];
          if ('x' in val || 'y' in val) tf.push(`translate(${val.x ?? 0}px, ${val.y ?? 0}px)`);
          if ('rotate' in val) tf.push(`rotate(${val.rotate}deg)`);
          if ('skewX' in val) tf.push(`skewX(${val.skewX}deg)`);
          if ('scale' in val) tf.push(`scale(${val.scale})`);
          if ('scaleX' in val || 'scaleY' in val) tf.push(`scale(${val.scaleX ?? 1}, ${val.scaleY ?? 1})`);
          if (tf.length && el.style) el.style.transform = tf.join(' ');
          for (const [prop, v] of Object.entries(val)) {
            if (TRANSFORM.includes(prop)) continue;
            if (prop === 'opacity') el.style.opacity = v;
            else if (prop === 'blur') el.style.filter = `blur(${v}px)`;
            else if (prop === 'draw') drawPath(el, v);
            else if (prop[0] === '@') el.setAttribute(prop.slice(1), v);
            else if (prop.startsWith('--')) el.style.setProperty(prop, v);
            else if (el.style && prop in el.style) el.style[prop] = typeof v === 'number' && !/opacity|zIndex|fontWeight/.test(prop) ? v + 'px' : v;
          }
        }
        return api;
      },
    };
    return api;
  }
  // drive one or more timelines (or functions of t) from the frame-stepped renderer
  function play(...parts) {
    const prev = typeof window.render === 'function' ? window.render : null;
    window.render = (t) => { if (prev) prev(t); for (const p of parts) typeof p === 'function' ? p(t) : p.seek(t); };
    window.render(0);
  }

  window.M = { ease, easeOf, progress, tween, lerp, clamp, stagger, spring, splitText, drawPath, counter, timeline, play,
    version: 1 };
})();
