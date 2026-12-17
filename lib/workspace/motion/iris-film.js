// Film helpers for programs on a code plate: iris.keys, iris.flight, iris.rush, iris.xurorb.
// Everything is a pure function of what it is given, so any frame can be drawn alone.
(() => {
const clamp = (v, a = 0, b = 1) => Math.min(b, Math.max(a, v))
const EASE = {
  linear: p => p,
  smooth: p => p * p * p * (p * (p * 6 - 15) + 10),
  in: p => p * p * p,
  out: p => 1 - (1 - p) ** 3,
  // slow lean in, then a fall, then a soft landing: the move into a door
  dive: p => p < .62 ? .5 * (p / .62) ** 3.2 : 1 - .5 * ((1 - p) / .38) ** 2.6,
  // gone at once and settles: a whip, a drop, a pull-back
  snap: p => 1 - 2 ** (-10 * p) * (1 - p),
  // past the mark and back
  spring: p => 1 - Math.exp(-6 * p) * Math.cos(9 * p) * (1 - p),
}

// iris.keys(t, [[seconds, value, ease?], ...]): the value at t. `ease` is how it ARRIVES at that key.
iris.keys = (t, keys) => {
  if (t <= keys[0][0]) return keys[0][1]
  for (let i = 1; i < keys.length; i++) {
    const [at, value, ease = 'smooth'] = keys[i], [from, before] = keys[i - 1]
    if (t < at) {
      if (!EASE[ease]) throw Error('iris.keys: ease is one of ' + Object.keys(EASE).join(', '))
      return before + (value - before) * EASE[ease](clamp((t - from) / (at - from || 1e-6)))
    }
  }
  return keys[keys.length - 1][1]
}

// A door is where the next world is hidden: {x, y, w} in shares of the frame (centre x, centre y, width).
// It keeps the frame's shape, so a dive lands on the next world exactly. `turn` in degrees rolls the camera.
const doorOf = d => {
  const w = clamp(d.w, .0005, .98)
  return { w, x: clamp(d.x, w / 2, 1 - w / 2), y: clamp(d.y, w / 2, 1 - w / 2), turn: (d.turn || 0) * Math.PI / 180 }
}

// Screen = M * (point of the world): move to the centre, scale, roll.
const intoDoor = (g, W, H, d) => { g.translate(d.x * W, d.y * H); g.rotate(d.turn); g.scale(d.w, d.w); g.translate(-W / 2, -H / 2) }

// iris.flight(g, worlds, depth, options)
//   worlds: [{draw(g, depthHere), door: {x, y, w, turn?}, shape?(g) , under?(g)}, ...] outermost first.
//     draw paints the whole W x H of that world; `shape`(g, W, H, p) traces the opening inside the door (default: all
//     of it; p 0..1 is how far in the camera is, and at 1 the opening must hold the whole frame);
//     `over`(g) paints on top of the next world: glass, window bars.
//     `under` true draws the next world BEHIND this one (this one has a hole, like a window frame).
//   depth: 0 = the first world fills the frame, 1 = the second one does, 1.4 = on the way to the third.
iris.flight = (g, worlds, depth, { from = 3, reveal = .0 } = {}) => {
  const W = iris.width, H = iris.height, last = worlds.length - 1
  // Small easing overshoots are normal. A whole missing stop shifts every later cue.
  if (depth >= last + 1 && last >= 0 && Number.isFinite(window.__filmTime) && !window.__flightReview) {
    window.__flightReview = 'At ' + window.__filmTime.toFixed(2) + ' s the camera requests depth ' +
      Number(depth).toFixed(2) + ' but the last scene is ' + last +
      '. The camera clamps to the last scene. Available depths start at zero.'
  }
  depth = clamp(depth, 0, last)
  if (typeof window.__recordFlight === 'function') window.__recordFlight(depth)
  const here = Math.min(Math.floor(depth), Math.max(0, last - 1)), part = depth - here
  g.save()
  if (worlds[here].door) {
    // Scale by (1/w)^part and roll by -turn*part about the one point both frames share. Its place is solved by
    // carrying the door's centre to the frame's centre along the way.
    const d = doorOf(worlds[here].door), k = (1 / d.w) ** part, gone = d.w >= .98 ? part : (1 - 1 / k) / (1 - d.w)
    g.translate(W / 2, H / 2); g.rotate(-d.turn * part); g.scale(k, k)
    g.translate(-(W / 2 + (d.x - .5) * W * gone), -(H / 2 + (d.y - .5) * H * gone))
  }
  const paint = (i, size) => {
    const world = worlds[i], child = i < last && world.door && size * world.door.w * W > from
    const inner = () => {
      if (!child) return
      const d = doorOf(world.door)
      g.save(); intoDoor(g, W, H, d)
      // A world seen through a hole in this one needs no clip: it may paint past its own edges.
      if (world.shape || !world.under) {
        g.beginPath()
        if (world.shape) world.shape(g, W, H, clamp(depth - i)); else g.rect(0, 0, W, H)
        g.clip()
      }
      // `reveal`: how large (share of the frame) the opening is when the next world has fully faded in.
      g.globalAlpha *= reveal ? clamp(size * d.w / reveal) : 1
      paint(i + 1, size * d.w)
      g.restore()
    }
    g.save()
    if (world.under) inner()
    g.save(); world.draw(g, depth - i); g.restore()
    if (!world.under) inner()
    if (world.over) { g.save(); world.over(g, depth - i); g.restore() }
    g.restore()
  }
  paint(here, worlds[here].door ? (1 / doorOf(worlds[here].door).w) ** part : 1)
  g.restore()
}

// iris.rush(canvas, amount, x?, y?): speed blur out of a point, for the fall itself. amount 0..1.
const spare = document.createElement('canvas')
iris.rush = (canvas, amount, x = .5, y = .5) => {
  amount = clamp(amount)
  if (amount < .01) return
  const w = canvas.width, h = canvas.height, g = canvas.getContext('2d'), s = spare.getContext('2d')
  spare.width = w; spare.height = h
  g.save(); g.setTransform(1, 0, 0, 1, 0, 0)
  for (const step of [.5, 1, 2]) {      // doubling passes: eight samples for three draws
    s.clearRect(0, 0, w, h); s.drawImage(canvas, 0, 0)
    const k = 1 + .035 * amount * step
    g.globalAlpha = .5
    g.drawImage(spare, x * w * (1 - k), y * h * (1 - k), w * k, h * k)
  }
  g.restore()
}

// iris.xurorb(g, x, y, size, t, {color, alpha, speed, open, gather}): the IRIS logo, alive. The numbers are those
// of components/iris/orb/OrbCanvas.tsx (a contract test holds them together). As the logo it is closed: its twirls
// meet in eight petals (stage .45, the owner's choice) and it breathes a little around them; `open` 0..1 goes to the
// wide breath it has in the app. It always turns: never call it with a fixed t, except for a still picture.
// `gather` 0..1 brings its points home from far away.
const SHELLS = [
  { scale: 1.05, speed: 1.0, count: 80, alpha: .72, size: 1.0 },
  { scale: .70, speed: 1.45, count: 56, alpha: .55, size: .8 },
  { scale: .42, speed: .62, count: 32, alpha: .95, size: .7 },
]
const PULSE_S = 4.2, ORBIT_S = 28, BLOOM_ALPHA = .42, BLOOM_RADIUS = 2.4
iris.xurorb = (g, x, y, size, t, { color = '#00d4ff', alpha = 1, speed = 1, gather = 1, open = 0 } = {}) => {
  const breath = Math.sin(t / PULSE_S * Math.PI * 2), closed = .45 + .05 * breath
  const s = closed + (.52 + .48 * (.5 + .5 * breath) - closed) * clamp(open), far = 1 - clamp(gather)
  const dots = []
  for (const [n, shell] of SHELLS.entries()) {
    const now = (t * speed * shell.speed / ORBIT_S) % 1 * Math.PI * 2
    for (let i = 0; i <= shell.count; i++) {
      const lead = i === shell.count, a = now - (lead ? 0 : i / shell.count) * Math.PI * 2, fade = 1 - i / shell.count
      let px = (7 * Math.cos(a) - 3 * s * Math.cos(9 * a)) * 3.9 / 100 * size * shell.scale
      let py = (7 * Math.sin(a) - 3 * s * Math.sin(9 * a)) * 3.9 / 100 * size * shell.scale
      if (far) {        // each point comes from its own place, the outer ones last
        const seed = Math.sin((n * 97 + i) * 12.9898) * 43758.5453, r = seed - Math.floor(seed)
        const way = 1 - EASE.smooth(clamp((gather * 1.45) - .45 * r)), reach = 1 + way * (2 + 5 * r)
        const turn = way * (1.2 + r * 1.6), c = Math.cos(turn), q = Math.sin(turn)
        ;[px, py] = [(px * c - py * q) * reach, (px * q + py * c) * reach]
      }
      dots.push([x + px, y + py, lead ? size / 72 * shell.size : (.65 + fade * 1.8) * size / 200 * shell.size,
        lead ? shell.alpha : fade * .8 * shell.alpha * (.9 + .1 * (.5 + .5 * Math.sin(a * .5 + t * .3)))])
    }
  }
  g.save(); g.fillStyle = color
  const base = g.globalAlpha * alpha
  for (const [k, light] of [[1, 1], [BLOOM_RADIUS, BLOOM_ALPHA]]) {
    g.globalCompositeOperation = k === 1 ? 'source-over' : 'lighter'
    for (const [px, py, r, a] of dots) { g.globalAlpha = base * a * light; g.beginPath(); g.arc(px, py, r * k, 0, 7); g.fill() }
  }
  g.globalCompositeOperation = 'lighter'
  for (const [r, strength, stops] of [[size * .05 * 2.2, .13, [color]], [size * .05, .55, ['#ffffff', color]], [size * .022, .62, ['#ffffff', color]]]) {
    const glow = g.createRadialGradient(x, y, 0, x, y, r)
    stops.forEach((c, i) => glow.addColorStop(i * .55, c)); glow.addColorStop(1, 'transparent')
    g.globalAlpha = base * strength * clamp(gather * 2); g.fillStyle = glow; g.beginPath(); g.arc(x, y, r, 0, 7); g.fill()
  }
  g.restore()
}
})()
