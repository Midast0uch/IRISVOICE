'use client'

/**
 * The field (concept v2, D16; REQ-2, REQ-16, REQ-17, REQ-19, REQ-21, REQ-22 AC3).
 *
 * Every pointer, wheel and key decision goes through the pure router in
 * input.ts (D18: one owner per gesture). The camera runs outside React (a ref
 * and one rAF loop that stops when the hub is hidden); React re-renders only
 * when the VISIBLE set of plates, the zoom level or the selection changes, so
 * 500 objects stay light (C5, REQ-2 AC5).
 */
import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { boardApi, sendCommentNow, type BoardKind, type BoardObject, type CommentThread } from '@/lib/workspace/boardApi'
import { readLensDrop, hasLensDrag } from '@/lib/lens/dragPayload'
import { lensToUpsert } from '@/lib/workspace/addLensItem'
import { brandFrom, trailColor, xurPoint, type Brand } from '@/components/chat/spine/spineModel'
import {
  DEFAULT_SCALE, clampScale, follow, fractionInView, frameRect, intersects, levelFor, normalizeScreenBox,
  screenBoxVisible, screenToWorld, visibleWorld, wheelFactor, worldToScreen, zoomAt,
  type Cam, type Rect, type ZoomLevel,
} from './camera'
import {
  AgentQueue, becameDrag, isClick, nextState, ownerAt, routeKey, routeWheel,
  type Hit, type HitKind, type InputState, type Owner,
} from './input'
import { REGIONS, defaultSize, placeNew, rectOf, regionOfKind, regionRects, snap, type RegionId } from './layout'
import { GLYPH, Plate, type PlateAction } from './Plate'

const RM = typeof window !== 'undefined' && window.matchMedia?.('(prefers-reduced-motion: reduce)').matches
const MIN_W = 180
const MIN_H = 80

export interface FieldFilter { kinds: Set<string>; by: 'all' | 'agent' | 'user'; status: 'all' | 'open' | 'review' | 'done' }

export interface FieldHandle {
  /** Bring a plate into view and select it (Keel beads, Waits-for-you, find, chat links). */
  reveal: (objectId: string) => void
  fit: () => void
  /**
   * The stage (workspace hub D27): the same moves a person makes, for the video
   * recorder and the board view. Each one drives the real field - nothing here is
   * a mock-up of the board.
   */
  stage: {
    reveal: (id: string) => void
    region: (id: RegionId) => void
    frame: (ids: string[]) => void
    zoom: (s: number) => void
    inside: (id: string) => void
    fill: (id: string) => void
    out: () => void
    select: (ids: string[]) => void
    thread: (threadId: string) => void
    xur: (id: string) => void
    narrate: (text: string) => void
    clear: () => void
    pace: (k: number) => void
    pan: (d: [number, number] | number) => void
    /** A plate address, a screen point, or {at | target, size} - size 2-3 is a film-sized cursor */
    pointer: (target: string | [number, number] | { at?: [number, number]; target?: string; size?: number }) => void
    click: () => void
    hidePointer: () => void
    /** The smallest plate type on screen, in px (what a film's viewer can read); null when none */
    uiPx: () => number | null
    /** Real plate rectangles in stage-normalised coordinates, for SVG overlays and traces. */
    targets: (priority?: string[], includeMedia?: boolean) => {
      id: string; box: [number, number, number, number]; mediaBox?: [number, number, number, number]
    }[]
  }
}

interface Props {
  projectId: string
  objects: BoardObject[]
  comments: CommentThread[]
  filter: FieldFilter
  livePorts?: number[]
  brandColor?: string
  /** True on the stage (a film or a board view): a page plate runs when the camera is close to it. */
  stage?: boolean
  onReady?: (h: FieldHandle) => void
  onUndo: () => void
  onRedo: () => void
  onError: (msg: string) => void
  onPark: (ids: string[]) => void
  onOwnWindow: (o: BoardObject) => void
  onDock: (o: BoardObject) => void
}

interface Drag {
  owner: Owner
  pointerId: number
  x0: number
  y0: number
  t0: number
  plateId?: string
  started: boolean
  cam0?: Cam
  /** world positions at the start, per moved plate */
  starts?: Record<string, { x: number; y: number; w: number; h: number }>
  marquee?: boolean
  hit: Hit
}

const seenKey = (p: string) => `iris.board.seen.${p}`
function loadSeen(p: string): Record<string, number> {
  try { return JSON.parse(localStorage.getItem(seenKey(p)) || '{}') } catch { return {} }
}

export function Field(props: Props) {
  const { projectId, objects, comments, filter } = props
  // One transient batch per mounted field, no requests from individual plates.
  const viewers = React.useMemo(() => {
    let loads = 0, failures = 0, ms = 0
    let timer: ReturnType<typeof setTimeout> | undefined
    function flush() {
      clearTimeout(timer)
      timer = undefined
      if (!loads && !failures) return
      void boardApi.viewerCounts(projectId, {loads, failures, load_ms: Math.round(ms)})
        .catch(() => { /* offline diagnostics are disposable */ })
      loads = failures = ms = 0
    }
    return {flush, sample(elapsed: number | null) {
      if (elapsed === null) failures++
      else { loads++; ms += elapsed }
      timer ??= setTimeout(flush, 60_000)
    }}
  }, [projectId])
  useEffect(() => viewers.flush, [viewers])
  const fieldRef = useRef<HTMLDivElement>(null)
  const worldRef = useRef<HTMLDivElement>(null)
  const bgRef = useRef<HTMLCanvasElement>(null)
  const fxRef = useRef<HTMLCanvasElement>(null)
  const mapRef = useRef<HTMLCanvasElement>(null)
  const cam = useRef<Cam>({ x: 40, y: 20, s: DEFAULT_SCALE })
  const goal = useRef<Cam>({ x: 40, y: 20, s: DEFAULT_SCALE })
  const size = useRef<{ w: number; h: number }>({ w: 800, h: 600 })
  const [level, setLevel] = useState<ZoomLevel>('mid')
  const levelRef = useRef<ZoomLevel>('mid')
  const [visible, setVisible] = useState<Set<string>>(new Set())
  const [selected, setSelected] = useState<Set<string>>(new Set())
  const [inputState, setInputState] = useState<InputState>('BOARD')
  const [insideId, setInsideId] = useState<string | null>(null)
  const [fillId, setFillId] = useState<string | null>(null)
  const fillFrom = useRef<InputState>('BOARD')
  const [dragIds, setDragIds] = useState<Set<string>>(new Set())
  const [preview, setPreview] = useState<Record<string, { x: number; y: number; w: number; h: number }>>({})
  const [guides, setGuides] = useState<{ v: number[]; h: number[] }>({ v: [], h: [] })
  const [hotRegion, setHotRegion] = useState<RegionId | null>(null)
  const [marquee, setMarquee] = useState<Rect | null>(null)
  const [toast, setToast] = useState<{ msg: string; undo?: () => void } | null>(null)
  const [narr, setNarr] = useState<string | null>(null)
  const [lens, setLens] = useState<{ threadId?: string; newFor?: string } | null>(null)
  const [find, setFind] = useState<string | null>(null)
  const [menu, setMenu] = useState<{ x: number; y: number; wx: number; wy: number } | null>(null)
  const [guideSeen, setGuideSeen] = useState(true)
  const [seen, setSeen] = useState<Record<string, number>>({})
  const [glideIds] = useState<Set<string>>(new Set())
  const [versionsFor, setVersionsFor] = useState<string | null>(null)
  const [showTips, setShowTips] = useState(false)
  useEffect(() => {
    let used = false
    try { used = localStorage.getItem('iris.board.tipsUsed') === '1' } catch { /* show them */ }
    if (used) return
    setShowTips(true)
    const t = setTimeout(() => setShowTips(false), 15000)
    return () => clearTimeout(t)
  }, [])
  useEffect(() => {
    if (!dragIds.size) return
    setShowTips(false)
    try { localStorage.setItem('iris.board.tipsUsed', '1') } catch { /* fine */ }
  }, [dragIds])
  const drag = useRef<Drag | null>(null)
  const followK = useRef(0.16)                       // camera follow per frame; the stage may slow it (pace)
  const [pointer, setPointer] = useState<{ x: number; y: number; click: number; size: number } | null>(null)
  const space = useRef(false)
  const scrollPans = useRef(false)
  const agentQ = useRef(new AgentQueue())
  const xur = useRef({ p: [400, 60] as [number, number], from: [400, 60] as [number, number],
    to: [400, 60] as [number, number], t0: 0, dur: 1, trail: [] as [number, number][] })
  const brand = useRef<Brand>(brandFrom(props.brandColor))
  // Callbacks from the hub, read through a ref so effects do not re-subscribe on every render.
  const cb = useRef(props)
  cb.current = props
  const lastPt = useRef<{ x: number; y: number }>({ x: 0, y: 0 })
  const toastT = useRef<ReturnType<typeof setTimeout> | undefined>(undefined)
  const narrT = useRef<ReturnType<typeof setTimeout> | undefined>(undefined)

  useEffect(() => { brand.current = brandFrom(props.brandColor) }, [props.brandColor])
  useEffect(() => {
    setSeen(loadSeen(projectId))
    try { setGuideSeen(localStorage.getItem('iris.board.guide') === 'done') } catch { setGuideSeen(true) }
    try { scrollPans.current = localStorage.getItem('iris.board.scrollPans') === '1' } catch { /* default */ }
  }, [projectId])

  // ── data views ────────────────────────────────────────────────────────────
  const byId = useMemo(() => {
    const m: Record<string, BoardObject> = {}
    for (const o of objects) m[o.id] = o
    return m
  }, [objects])
  const effective = useCallback((o: BoardObject): BoardObject => {
    const pv = preview[o.id]
    return pv ? { ...o, layout: { ...o.layout, ...pv } } : o
  }, [preview])
  const onField = useMemo(() => objects.filter((o) => !o.layout.parked), [objects])
  const threadsBy = useMemo(() => {
    const m: Record<string, CommentThread[]> = {}
    for (const t of comments) (m[t.object_id] ||= []).push(t)
    return m
  }, [comments])
  const regions = useMemo(() => regionRects(onField), [onField])
  // Expanded regions can share a corner. Keep the original columns and lift
  // each label above plates spanning its header, including other regions.
  const labelY = useMemo(() => {
    const y = {} as Record<RegionId,number>
    for (const {id,base} of REGIONS) {
      y[id] = regions[id].y
      for (const {layout:p} of onField) {
        if (p.x < base.x + 520 && p.x+p.w > base.x && p.y+p.h > y[id])
          y[id] = Math.min(y[id],p.y-60)
      }
    }
    y.make = Math.min(y.make, y.media-100)
    return y
  }, [regions,onField])
  const dimmed = useCallback((o: BoardObject): boolean => {
    if (filter.kinds.size && !filter.kinds.has(o.kind)) return true
    if (filter.by !== 'all' && (filter.by === 'agent') !== (o.source?.by === 'agent')) return true
    if (filter.status === 'review' && o.status !== 'review' && o.kind !== 'diff') return true
    if (filter.status === 'done' && o.status !== 'learned') return true
    if (filter.status === 'open' && o.status === 'learned') return true
    return false
  }, [filter])
  const filtering = filter.kinds.size > 0 || filter.by !== 'all' || filter.status !== 'all'

  // ── camera + visible set ─────────────────────────────────────────────────
  const recomputeVisible = useCallback(() => {
    const v = visibleWorld(cam.current, size.current.w, size.current.h)
    const next = new Set<string>()
    for (const o of onField) if (intersects(v, rectOf(effective(o)), 200)) next.add(o.id)
    setVisible((prev) => (prev.size === next.size && [...next].every((id) => prev.has(id)) ? prev : next))
  }, [onField, effective])

  const applyCam = useCallback(() => {
    const w = worldRef.current
    if (w) {
      w.style.transform = `translate(${cam.current.x}px,${cam.current.y}px) scale(${cam.current.s})`
      w.style.setProperty('--inv', String(1 / cam.current.s))           // labels that keep a screen size
    }
    const lv = levelFor(cam.current.s, levelRef.current)
    if (lv !== levelRef.current) { levelRef.current = lv; setLevel(lv) }
  }, [])

  const cancelCamera = () => { goal.current = { ...cam.current } }        // REQ-19 AC6: input stops a move

  /** The screen point a button/key zoom keeps still: the selection, else the plates in view. */
  const zoomAnchor = (): [number, number] => {
    const sel = [...selectedRef.current].map((id) => byIdRef.current[id]).filter(Boolean)
    const v = visibleWorld(cam.current, size.current.w, size.current.h)
    const pool = sel.length ? sel : Object.values(byIdRef.current).filter((o) => !o.layout.parked && intersects(v, rectOf(o)))
    if (!pool.length) return [size.current.w / 2, size.current.h / 2]
    const x = pool.reduce((a, o) => a + o.layout.x + o.layout.w / 2, 0) / pool.length
    const y = pool.reduce((a, o) => a + o.layout.y + o.layout.h / 2, 0) / pool.length
    return worldToScreen(cam.current, x, y)
  }

  const frameObject = useCallback((id: string, onlyIfNeeded: boolean) => {
    const o = byId[id]
    if (!o) return
    const r = rectOf(o)
    if (onlyIfNeeded && fractionInView(cam.current, r, size.current.w, size.current.h) >= 0.6) return
    goal.current = frameRect(r, size.current.w, size.current.h, 0, 50, 1.2)
  }, [byId])

  // "Fit" frames the WORK (the plates), not the empty regions around it; an empty
  // board frames the regions so the user sees where things will go.
  const fitAll = useCallback(() => {
    const rs = onField.length ? onField.map(rectOf) : Object.values(regions)
    const x = Math.min(...rs.map((r) => r.x)), y = Math.min(...rs.map((r) => r.y))
    const x2 = Math.max(...rs.map((r) => r.x + r.w)), y2 = Math.max(...rs.map((r) => r.y + r.h))
    goal.current = frameRect({ x: x - 40, y: y - 60, w: x2 - x + 80, h: y2 - y + 100 }, size.current.w, size.current.h, 0, 30, 1.0)
  }, [regions, onField])

  // restore the last view per project (REQ-16 AC9 "opens where the user left it")
  useEffect(() => {
    try {
      const saved = JSON.parse(localStorage.getItem(`iris.board.cam.${projectId}`) || 'null') as Cam | null
      if (saved && Number.isFinite(saved.s)) { cam.current = { ...saved }; goal.current = { ...saved } }
    } catch { /* default view */ }
    applyCam()
  }, [projectId, applyCam])
  useEffect(() => {
    const t = setInterval(() => {
      try { localStorage.setItem(`iris.board.cam.${projectId}`, JSON.stringify(goal.current)) } catch { /* quota */ }
    }, 2000)
    return () => clearInterval(t)
  }, [projectId])

  // the frame loop: camera follow, background, trails, Xur, minimap
  useEffect(() => {
    let raf = 0
    let lastVis = 0
    const dust = Array.from({ length: 260 }, (_, i) => {
      const r = (k: number) => { const x = Math.sin((i + k) * 127.1) * 43758.5453; return x - Math.floor(x) }
      return { x: r(0) * 2800 - 300, y: r(99) * 1600 - 300, z: 0.3 + r(7) * 0.9, r: 0.4 + r(3) * 1.1 }
    })
    const fit = (cv: HTMLCanvasElement | null): [CanvasRenderingContext2D, number, number] | null => {
      if (!cv) return null
      const rect = cv.getBoundingClientRect()
      const dpr = Math.min(2, window.devicePixelRatio || 1)
      const w = Math.max(1, Math.round(rect.width * dpr)), h = Math.max(1, Math.round(rect.height * dpr))
      if (cv.width !== w || cv.height !== h) { cv.width = w; cv.height = h }
      const c = cv.getContext('2d')
      if (!c) return null
      c.setTransform(dpr, 0, 0, dpr, 0, 0)
      return [c, rect.width, rect.height]
    }
    const loop = (now: number) => {
      raf = requestAnimationFrame(loop)
      if (document.hidden || !fieldRef.current?.offsetParent) return            // stop work when hidden
      const fr = fieldRef.current.getBoundingClientRect()
      size.current = { w: fr.width, h: fr.height }
      const panning = drag.current?.owner === 'field' && drag.current.started && !drag.current.marquee
      cam.current = panning || RM ? { ...goal.current } : follow(cam.current, goal.current, followK.current)
      applyCam()
      if (now - lastVis > 120) { lastVis = now; recomputeVisible() }
      const B = brand.current
      const c = cam.current
      const bg = fit(bgRef.current)
      if (bg) {
        const [g, w, h] = bg
        g.clearRect(0, 0, w, h)
        const showDust = levelRef.current !== 'far' || onField.length < 300
        if (showDust) for (const d of dust) {
          const sx = (((d.x * c.s * d.z + c.x * d.z) % (w + 200)) + w + 200) % (w + 200) - 100
          const sy = (((d.y * c.s * d.z + c.y * d.z) % (h + 200)) + h + 200) % (h + 200) - 100
          g.fillStyle = `rgba(170,195,255,${0.07 + 0.17 * d.z})`
          g.beginPath(); g.arc(sx, sy, d.r * (0.6 + c.s * 0.5), 0, 6.283); g.fill()
        }
        for (const def of REGIONS) {
          const r = regions[def.id]
          const [ax, ay] = worldToScreen(c, r.x + r.w / 2, r.y + r.h / 2)
          const rad = Math.max(r.w, r.h) * c.s * 0.62
          const grad = g.createRadialGradient(ax, ay, 0, ax, ay, rad)
          grad.addColorStop(0, trailColor(B, def.hue, hotRegion === def.id ? 0.13 : 0.055))
          grad.addColorStop(1, 'transparent')
          g.fillStyle = grad
          g.fillRect(ax - rad, ay - rad, rad * 2, rad * 2)
        }
      }
      const fx = fit(fxRef.current)
      if (fx) {
        const [g, w, h] = fx
        g.clearRect(0, 0, w, h)
        // links: light flows along the dependency (REQ-16 AC3)
        for (const o of onField) {
          for (const l of o.links || []) {
            const t = byId[l.to]
            if (!t || t.layout.parked || t.removed_at) continue
            const a = effective(o), b = effective(t)
            const p0 = worldToScreen(c, a.layout.x + a.layout.w, a.layout.y + 26)
            const p1 = worldToScreen(c, b.layout.x, b.layout.y + 26)
            g.strokeStyle = l.kind === 'user' ? trailColor(B, 0.5, 0.18) : trailColor(B, 0.6, 0.26)
            g.lineWidth = 1
            const dx = (p1[0] - p0[0]) * 0.5
            g.beginPath(); g.moveTo(p0[0], p0[1]); g.bezierCurveTo(p0[0] + dx, p0[1], p1[0] - dx, p1[1], p1[0], p1[1]); g.stroke()
            if (!RM) for (let i = 0; i < 3; i++) {
              const tt = ((now / 3000) + i / 3) % 1, u = 1 - tt
              const px = u * u * u * p0[0] + 3 * u * u * tt * (p0[0] + dx) + 3 * u * tt * tt * (p1[0] - dx) + tt * tt * tt * p1[0]
              const py = u * u * u * p0[1] + 3 * u * u * tt * p0[1] + 3 * u * tt * tt * p1[1] + tt * tt * tt * p1[1]
              g.fillStyle = trailColor(B, 1 - tt, 0.6); g.beginPath(); g.arc(px, py, 1.4, 0, 6.283); g.fill()
            }
          }
        }
        // alignment guides while dragging (REQ-17 AC2)
        g.strokeStyle = trailColor(B, 0.8, 0.5); g.setLineDash([4, 4])
        for (const v of guidesRef.current.v) { const [x] = worldToScreen(c, v, 0); g.beginPath(); g.moveTo(x, 0); g.lineTo(x, h); g.stroke() }
        for (const hh of guidesRef.current.h) { const [, y] = worldToScreen(c, 0, hh); g.beginPath(); g.moveTo(0, y); g.lineTo(w, y); g.stroke() }
        g.setLineDash([])
        // the Xur: IRIS on the field (REQ-16 AC2)
        const X = xur.current
        const t = Math.min(1, (now - X.t0) / X.dur), e = t < 0.5 ? 2 * t * t : 1 - Math.pow(-2 * t + 2, 2) / 2
        if (t < 1) {
          const mid: [number, number] = [(X.from[0] + X.to[0]) / 2, Math.min(X.from[1], X.to[1]) - 140]
          const u = 1 - e
          X.p = [u * u * X.from[0] + 2 * u * e * mid[0] + e * e * X.to[0], u * u * X.from[1] + 2 * u * e * mid[1] + e * e * X.to[1]]
        }
        const sp = worldToScreen(c, X.p[0], X.p[1])
        X.trail.push(sp); if (X.trail.length > 24) X.trail.shift()
        X.trail.forEach((q, i) => { const f = i / X.trail.length; g.fillStyle = trailColor(B, f, f * 0.5); g.beginPath(); g.arc(q[0], q[1], 0.4 + f * 1.2, 0, 6.283); g.fill() })
        // owner 2026-12-07: smaller - a marker, not a cursor that hides the work
        const R = Math.min(11, Math.max(5, 7 * c.s + 2))
        const rot = RM ? 0.6 : (now / 30000) * Math.PI * 12 * (t < 1 ? 2.4 : 1)
        for (let i = 0; i < 48; i++) {
          const a = rot - (i / 48) * Math.PI * 2
          const [x, y] = xurPoint(a, 0.55)
          const f = 1 - i / 48
          g.fillStyle = trailColor(B, f, 0.15 + f * 0.75)
          g.beginPath(); g.arc(sp[0] + x * R / 10, sp[1] + y * R / 10, Math.max(0.5, (0.35 + f * 1.4) * (R / 12)), 0, 6.283); g.fill()
        }
      }
      const mp = fit(mapRef.current)
      if (mp) {
        const [g, w, h] = mp
        g.clearRect(0, 0, w, h)
        const all = Object.values(regions)
        const X0 = Math.min(...all.map((r) => r.x)), Y0 = Math.min(...all.map((r) => r.y))
        const W = Math.max(...all.map((r) => r.x + r.w)) - X0, H = Math.max(...all.map((r) => r.y + r.h)) - Y0
        const sx = w / W, sy = h / H
        for (const r of all) { g.fillStyle = trailColor(B, 0.6, 0.08); g.fillRect((r.x - X0) * sx, (r.y - Y0) * sy, r.w * sx, r.h * sy) }
        for (const o of onField) {
          const st = o.status
          g.fillStyle = st === 'in_progress' ? trailColor(B, 0.8, 0.9) : st === 'review' || o.kind === 'diff' ? '#f2c14e' : 'rgba(200,210,235,.55)'
          g.fillRect((o.layout.x - X0) * sx, (o.layout.y - Y0) * sy, Math.max(3, o.layout.w * sx), Math.max(2, Math.min(o.layout.h, 200) * sy))
        }
        g.fillStyle = trailColor(B, 0.9, 1)
        g.beginPath(); g.arc((xur.current.p[0] - X0) * sx, (xur.current.p[1] - Y0) * sy, 2.5, 0, 6.283); g.fill()
        const v = visibleWorld(c, size.current.w, size.current.h)
        g.strokeStyle = 'rgba(230,233,242,.6)'
        g.strokeRect((v.x - X0) * sx, (v.y - Y0) * sy, v.w * sx, v.h * sy)
      }
    }
    raf = requestAnimationFrame(loop)
    return () => cancelAnimationFrame(raf)
  }, [applyCam, recomputeVisible, regions, onField, byId, effective, hotRegion])

  const selectedRef = useRef(selected)
  selectedRef.current = selected
  const byIdRef = useRef(byId)
  byIdRef.current = byId
  const guidesRef = useRef(guides)
  useEffect(() => { guidesRef.current = guides }, [guides])

  // ── feedback: toast, narration, the Xur ───────────────────────────────────
  const showToast = useCallback((msg: string, undo?: () => void) => {
    setToast({ msg, undo })
    clearTimeout(toastT.current)
    toastT.current = setTimeout(() => setToast(null), 4200)
  }, [])
  const narrate = useCallback((t: string) => {
    setNarr(t)
    clearTimeout(narrT.current)
    narrT.current = setTimeout(() => setNarr(null), 3200)
  }, [])
  const flyTo = useCallback((id: string) => {
    const o = byId[id]
    if (!o) return
    const X = xur.current
    X.from = [...X.p] as [number, number]
    X.to = [o.layout.x + o.layout.w - 30, o.layout.y - 8]
    X.t0 = performance.now()
    X.dur = RM ? 1 : 1400
  }, [byId])

  const [mediaJobs, setMediaJobs] = useState<Record<string, string>>({})
  useEffect(() => {
    setMediaJobs({})
    if (props.stage) return
    const waiting = new Map<string, ReturnType<typeof setTimeout>>()
    const forget = (id: string) => {
      clearTimeout(waiting.get(id))
      waiting.delete(id)
      setMediaJobs(prev => {
        if (!(id in prev)) return prev
        const next = { ...prev }
        delete next[id]
        return next
      })
    }
    const onMedia = (e: Event) => {
      const job = (e as CustomEvent).detail
      if (job?.project_id !== projectId || job.module !== 'iris.video' || !job.job_id) return
      const id = String(job.job_id)
      if (job.type === 'module:job_progress') {
        // Keep short encodes and individual extracted frames out of the UI.
        if (waiting.has(id)) return
        // A reconnect may have missed a completion. The runner has four slots.
        if (waiting.size >= 4) forget(waiting.keys().next().value!)
        waiting.set(id, setTimeout(() => {
          setMediaJobs(prev => ({ ...prev, [id]: String(job.label) }))
          waiting.set(id, setTimeout(() => forget(id), 31 * 60_000))
        }, 1200))
      } else if (waiting.has(id)) {
        forget(id)
      }
    }
    window.addEventListener('iris:board_event', onMedia)
    return () => {
      window.removeEventListener('iris:board_event', onMedia)
      waiting.forEach(timer => clearTimeout(timer))
    }
  }, [projectId, props.stage])

  // IRIS's own board actions: visible but quiet - ONE line and ONE undo per turn (REQ-17 AC6, CT-20)
  useEffect(() => {
    const groups = new Map<string, { n: number; timer: ReturnType<typeof setTimeout> }>()
    const onEvent = (e: Event) => {
      const ev = (e as CustomEvent<Record<string, unknown>>).detail
      if (!ev || ev.project_id !== projectId) return
      const agentObj = (ev.object as BoardObject | undefined)
      const byAgent = ev.by === 'agent' || agentObj?.source?.by === 'agent'
      if (!byAgent) return
      const target = agentObj?.id ?? (ev.objects as BoardObject[] | undefined)?.[0]?.id
      if (target) agentQ.current.push({ kind: 'other', run: () => flyTo(target) })
      const key = String(ev.group ?? ev.type)
      const g = groups.get(key)
      if (g) clearTimeout(g.timer)
      const n = (g?.n ?? 0) + Math.max(1, (ev.objects as unknown[] | undefined)?.length ?? 1)
      groups.set(key, {
        n,
        timer: setTimeout(() => {
          groups.delete(key)
          const what = ev.type === 'board:layout' ? `arranged ${n} plate${n > 1 ? 's' : ''}` : `added ${n === 1 && agentObj ? agentObj.title : `${n} objects`}`
          narrate(`IRIS ${what}`)
          showToast(`IRIS ${what}`, () => { void boardApi.undo(projectId).catch((err: Error) => cb.current.onError(err.message)) })
        }, 600),
      })
    }
    window.addEventListener('iris:board_event', onEvent as EventListener)
    return () => { window.removeEventListener('iris:board_event', onEvent as EventListener); groups.forEach((g) => clearTimeout(g.timer)) }
  }, [projectId, flyTo, narrate, showToast])

  // ── selection helpers ────────────────────────────────────────────────────
  const markSeen = useCallback((ids: Iterable<string>) => {
    setSeen((prev) => {
      const next = { ...prev }
      let changed = false
      for (const id of ids) { const o = byId[id]; if (o && (next[id] ?? 0) < o.head_version) { next[id] = o.head_version; changed = true } }
      if (!changed) return prev
      try { localStorage.setItem(seenKey(projectId), JSON.stringify(next)) } catch { /* quota */ }
      return next
    })
  }, [byId, projectId])
  const select = useCallback((ids: string[], add = false) => {
    setSelected((prev) => {
      const next = new Set(add ? prev : [])
      for (const id of ids) { if (add && next.has(id)) next.delete(id); else next.add(id) }
      return next
    })
    markSeen(ids)
  }, [markSeen])

  const stepInside = useCallback((id: string) => {
    setInsideId(id)
    setInputState('INSIDE')
    select([id])
    frameObject(id, true)
  }, [frameObject, select])
  const stepOut = useCallback(() => {
    if (inputState === 'FILL') {
      const back = nextState('FILL', 'step-out', fillFrom.current)
      setFillId(null)
      setInputState(back)
      if (back === 'BOARD') setInsideId(null)
      return
    }
    setInsideId(null)
    setInputState('BOARD')
    fieldRef.current?.focus()
  }, [inputState])
  const fill = useCallback((id: string) => {
    const o = byId[id]
    if (o?.layout.window) { props.onOwnWindow(o); return }                    // edge: focus its window instead
    fillFrom.current = inputState === 'FILL' ? fillFrom.current : inputState
    setFillId(id)
    setInsideId(id)
    setInputState('FILL')
  }, [byId, inputState, props])

  useEffect(() => {
    agentQ.current.setHeld(!!drag.current?.started || inputState !== 'BOARD')
  }, [inputState, dragIds])

  // REQ-22 AC3: what the user sees now, to the board service (debounced, memory only)
  const [cursorPart, setCursorPart] = useState<string>()
  useEffect(() => setCursorPart(undefined), [projectId, insideId, fillId])
  const lastReport = useRef('')
  useEffect(() => {
    const t = setTimeout(() => {
      const v = visibleWorld(cam.current, size.current.w, size.current.h)
      const r = (n: number) => Math.round(n)
      const report = {
        selected: [...selected], inside: insideId, fill: fillId, cursor_part: cursorPart,
        filter: { kinds: [...filter.kinds], by: filter.by, status: filter.status },
        live_ports: props.livePorts,
        visible_rect: { x: r(v.x), y: r(v.y), w: r(v.w), h: r(v.h) },
        camera: { x: r(cam.current.x), y: r(cam.current.y), s: Math.round(cam.current.s * 100) / 100 },
        windows: objects.filter((o) => o.layout.window).map((o) => o.id),
      }
      const key = JSON.stringify([projectId, report])
      if (key === lastReport.current) return                                     // nothing new to say
      lastReport.current = key
      void boardApi.viewReport(projectId, report).catch(() => { lastReport.current = '' /* retried next change */ })
    }, 500)
    return () => clearTimeout(t)
  }, [projectId, selected, insideId, fillId, visible, objects, cursorPart, filter, props.livePorts])

  // ── layout operations (all through the board service) ─────────────────────
  const commitLayout = useCallback(async (changes: Record<string, Partial<BoardObject['layout']>>, label: string) => {
    try {
      await boardApi.layout(projectId, changes)
      showToast(label, () => { void boardApi.undo(projectId) })
    } catch (err) {
      props.onError((err as Error).message)
    } finally {
      setPreview((p) => { const n = { ...p }; for (const id of Object.keys(changes)) delete n[id]; return n })
    }
  }, [projectId, props, showToast])

  const doAction = useCallback((id: string, a: PlateAction | 'remove' | 'step-in' | 'comment', e?: { clientX: number; clientY: number }) => {
    const o = byId[id]
    if (!o) return
    switch (a) {
      case 'fold': void commitLayout({ [id]: { folded: !o.layout.folded } }, `${o.layout.folded ? 'unfolded' : 'folded'} ${o.title}`); break
      case 'fill': fill(id); break
      case 'window': props.onOwnWindow(o); break
      case 'dock': props.onDock(o); break
      case 'park': props.onPark([id]); break
      case 'more': {
        const fr = fieldRef.current!.getBoundingClientRect()
        const x = (e?.clientX ?? fr.left + 100) - fr.left, y = (e?.clientY ?? fr.top + 100) - fr.top
        const [wx, wy] = screenToWorld(cam.current, x, y)
        select([id])
        setMenu({ x, y, wx, wy })
        break
      }
      case 'remove': {
        const ids = selected.has(id) ? [...selected] : [id]
        boardApi.remove(projectId, ids)
          .then(() => showToast(`removed ${ids.length > 1 ? `${ids.length} plates` : o.title}`, () => { void boardApi.undo(projectId) }))
          .catch((err: Error) => props.onError(err.message))
        setSelected(new Set())
        break
      }
      case 'step-in': stepInside(id); break
      case 'comment': setLens({ newFor: id }); break
    }
  }, [byId, commitLayout, fill, projectId, props, select, selected, showToast, stepInside])

  // ── pointer: one owner per gesture (REQ-19 AC2) ───────────────────────────
  const hitAt = (target: EventTarget | null): Hit => {
    const el = target as HTMLElement | null
    const h = el?.closest?.('[data-hit]') as HTMLElement | null
    const plate = el?.closest?.('[data-plate]') as HTMLElement | null
    const kind = (h?.dataset.hit as HitKind) || (plate ? 'plate-body' : 'field')
    return { kind, plateId: plate?.dataset.plate, insideId }
  }

  const onPointerDown = (e: React.PointerEvent) => {
    if (e.button !== 0) return
    setMenu(null)
    cancelCamera()
    const hit = hitAt(e.target)
    const owner = ownerAt(hit, inputState, space.current)
    if (owner === 'control' || owner === 'module' || owner === 'none' || owner === 'keel') return
    // Selected header text otherwise starts a native HTML drag and cancels the plate gesture.
    if (owner === 'plate-move' || owner === 'plate-resize') e.preventDefault()
    drag.current = { owner, pointerId: e.pointerId, x0: e.clientX, y0: e.clientY, t0: performance.now(),
      plateId: hit.plateId, started: false, cam0: { ...cam.current }, hit, marquee: owner === 'field' && e.shiftKey && !hit.plateId }
    // No pointer capture yet: a capture would retarget the click and double-click to
    // the field, so a click could not select and a double-click could not step inside.
  }

  const onPointerMove = (e: React.PointerEvent) => {
    const fr = fieldRef.current!.getBoundingClientRect()
    lastPt.current = { x: e.clientX - fr.left, y: e.clientY - fr.top }
    const d = drag.current
    if (!d || d.pointerId !== e.pointerId) return
    const dx = e.clientX - d.x0, dy = e.clientY - d.y0
    if (!d.started) {
      if (!becameDrag(dx, dy, performance.now() - d.t0)) return
      if (Math.hypot(dx, dy) < 4) return                                        // a long press without moving is not a drag yet
      d.started = true
      try { fieldRef.current?.setPointerCapture(e.pointerId) } catch { /* the pointer already left */ }
      if (d.owner === 'plate-move' || d.owner === 'plate-resize') {
        const ids = d.owner === 'plate-move' && d.plateId && selected.has(d.plateId) ? [...selected] : [d.plateId!]
        d.starts = {}
        for (const id of ids) { const o = byId[id]; if (o) d.starts[id] = { x: o.layout.x, y: o.layout.y, w: o.layout.w, h: o.layout.h } }
        setDragIds(new Set(ids))
        for (const id of ids) void boardApi.hold(projectId, id).catch(() => { /* the backend still refuses agent moves by rev */ })
        agentQ.current.setHeld(true)
      }
    }
    const s = cam.current.s
    if (d.owner === 'field') {
      if (d.marquee) {
        const [ax, ay] = screenToWorld(cam.current, d.x0 - fr.left, d.y0 - fr.top)
        const [bx, by] = screenToWorld(cam.current, e.clientX - fr.left, e.clientY - fr.top)
        setMarquee({ x: Math.min(ax, bx), y: Math.min(ay, by), w: Math.abs(bx - ax), h: Math.abs(by - ay) })
        return
      }
      goal.current = { ...d.cam0!, x: d.cam0!.x + dx, y: d.cam0!.y + dy }
      fieldRef.current?.classList.add('panning')
      return
    }
    if (!d.starts) return
    if (d.owner === 'plate-resize') {
      const id = d.plateId!, st = d.starts[id]
      setPreview({ [id]: { x: st.x, y: st.y, w: Math.max(MIN_W, st.w + dx / s), h: Math.max(MIN_H, st.h + dy / s) } })
      return
    }
    const lead = d.plateId!, st = d.starts[lead]
    const others = onField.filter((o) => !d.starts![o.id]).map(rectOf)
    const sn = snap({ x: st.x + dx / s, y: st.y + dy / s, w: st.w, h: st.h }, others, s)
    const ox = sn.x - st.x, oy = sn.y - st.y
    const next: Record<string, { x: number; y: number; w: number; h: number }> = {}
    for (const [id, p] of Object.entries(d.starts)) next[id] = { x: Math.round(p.x + ox), y: Math.round(p.y + oy), w: p.w, h: p.h }
    setPreview(next)
    setGuides({ v: sn.v, h: sn.h })
    const cx = sn.x + st.w / 2, cy = sn.y + 20
    const hot = (Object.entries(regions) as [RegionId, Rect][]).find(([, r]) => cx > r.x && cx < r.x + r.w && cy > r.y && cy < r.y + r.h)
    setHotRegion(hot ? hot[0] : null)
  }

  const endDrag = (e: React.PointerEvent, cancelled: boolean) => {
    const d = drag.current
    if (!d || d.pointerId !== e.pointerId) return
    drag.current = null
    fieldRef.current?.classList.remove('panning')
    const ms = performance.now() - d.t0
    const click = !d.started && isClick(e.clientX - d.x0, e.clientY - d.y0, ms)
    if (d.starts) for (const id of Object.keys(d.starts)) void boardApi.hold(projectId, id, true).catch(() => {})
    setDragIds(new Set()); setGuides({ v: [], h: [] }); setHotRegion(null)
    agentQ.current.setHeld(inputState !== 'BOARD')
    if (marquee) {
      const hits = onField.filter((o) => intersects(marquee, rectOf(o))).map((o) => o.id)
      select(hits, e.shiftKey)
      setMarquee(null)
      return
    }
    if (cancelled) { setPreview({}); return }
    if (d.started && d.starts && d.owner === 'plate-move') {
      const under = document.elementFromPoint(e.clientX, e.clientY) as HTMLElement | null
      if (under?.closest('[data-dock]')) {                                       // dropped on the Keel's Dock: park
        setPreview({})
        cb.current.onPark(Object.keys(d.starts))
        return
      }
    }
    if (d.started && d.starts && (d.owner === 'plate-move' || d.owner === 'plate-resize')) {
      const changes: Record<string, Partial<BoardObject['layout']>> = {}
      for (const id of Object.keys(d.starts)) { const p = preview[id]; if (p) changes[id] = p }
      if (Object.keys(changes).length) {
        const n = Object.keys(changes).length
        void commitLayout(changes, d.owner === 'plate-resize' ? `resized ${byId[d.plateId!]?.title}` : `moved ${n > 1 ? `${n} plates` : byId[d.plateId!]?.title}`)
      }
      return
    }
    if (!click) return
    // a click NEVER moves the camera (REQ-19 AC4)
    if (d.plateId) {
      select([d.plateId], e.shiftKey)
    } else {
      setSelected(new Set())
      if (inputState === 'INSIDE') stepOut()
    }
  }

  const onDoubleClick = (e: React.MouseEvent) => {
    const hit = hitAt(e.target)
    if (hit.kind === 'plate-control') return
    if (hit.kind === 'plate-header' && hit.plateId) { doAction(hit.plateId, 'fold'); return }
    if (hit.kind === 'plate-body' && hit.plateId && hit.plateId !== insideId) { stepInside(hit.plateId); return }
    if (!hit.plateId && inputState === 'INSIDE') stepOut()
  }

  const onWheel = useCallback((e: WheelEvent) => {
    const hit = hitAt(e.target)
    const act = routeWheel(hit, inputState, { ctrlKey: e.ctrlKey, shiftKey: e.shiftKey, scrollPans: scrollPans.current })
    if (act === 'module' || act === 'module-zoom' || act === 'none') return     // the module (or nobody) owns it
    e.preventDefault()
    const fr = fieldRef.current!.getBoundingClientRect()
    const base = goal.current
    if (act === 'zoom') goal.current = zoomAt(base, e.clientX - fr.left, e.clientY - fr.top, wheelFactor(e.deltaY, e.deltaMode))
    else if (act === 'pan-x') goal.current = { ...base, x: base.x - (e.deltaY || e.deltaX) }
    else goal.current = { ...base, x: base.x - e.deltaX, y: base.y - e.deltaY }
  }, [inputState, insideId])
  useEffect(() => {
    const el = fieldRef.current
    if (!el) return
    el.addEventListener('wheel', onWheel, { passive: false })
    return () => el.removeEventListener('wheel', onWheel)
  }, [onWheel])

  // ── keys: one owner per key (REQ-19 AC9/AC11) ─────────────────────────────
  const order = useMemo(() => [...onField].sort((a, b) =>
    regionOfKind(a.kind).localeCompare(regionOfKind(b.kind)) || a.layout.y - b.layout.y || a.layout.x - b.layout.x), [onField])
  // REQ-17 AC1: G grabs the selected plates; arrows move (Shift = 40), Enter drops, Esc cancels.
  const grab = useRef<{ ids: string[]; dx: number; dy: number } | null>(null)
  const onKeyDown = (e: React.KeyboardEvent) => {
    const typing = !!(e.target as HTMLElement).closest('input,textarea,select,[contenteditable=true]')
    if (grab.current && !typing) {
      const g = grab.current
      const step = e.shiftKey ? 40 : 10
      const k = e.key
      if (k.startsWith('Arrow')) {
        e.preventDefault()
        g.dx += k === 'ArrowLeft' ? -step : k === 'ArrowRight' ? step : 0
        g.dy += k === 'ArrowUp' ? -step : k === 'ArrowDown' ? step : 0
        const next: Record<string, { x: number; y: number; w: number; h: number }> = {}
        for (const id of g.ids) { const o = byId[id]; if (o) next[id] = { x: o.layout.x + g.dx, y: o.layout.y + g.dy, w: o.layout.w, h: o.layout.h } }
        setPreview(next)
        return
      }
      if (k === 'Enter' || k === 'g' || k === 'G') {
        e.preventDefault()
        const changes: Record<string, Partial<BoardObject['layout']>> = {}
        for (const id of g.ids) { const o = byId[id]; if (o) changes[id] = { x: o.layout.x + g.dx, y: o.layout.y + g.dy } }
        grab.current = null
        setDragIds(new Set())
        for (const id of g.ids) void boardApi.hold(projectId, id, true).catch(() => {})
        if (g.dx || g.dy) void commitLayout(changes, `moved ${g.ids.length > 1 ? `${g.ids.length} plates` : byId[g.ids[0]]?.title}`)
        else setPreview({})
        return
      }
      if (k === 'Escape') {
        e.preventDefault()
        grab.current = null
        setDragIds(new Set())
        setPreview({})
        for (const id of g.ids) void boardApi.hold(projectId, id, true).catch(() => {})
        showToast('move cancelled')
        return
      }
    }
    if (e.key === ' ' && !typing) space.current = true
    const sel = [...selected]
    const act = routeKey(inputState, {
      key: e.key, ctrl: e.ctrlKey || e.metaKey, shift: e.shiftKey, typing,
      moduleBusy: false, moduleHandles: inputState !== 'BOARD' && !!(e.target as HTMLElement).closest('.ifr-pb,.ifr-fill'),
      hasSelection: sel.length > 0,
    })
    if (act === 'none' || act === 'module') return
    e.preventDefault()
    const first = sel[0]
    switch (act) {
      case 'undo': props.onUndo(); break
      case 'redo': props.onRedo(); break
      case 'find': setFind(''); break
      case 'step-out': if (lens) setLens(null); else if (find !== null) setFind(null); else stepOut(); break
      case 'step-in': if (first) stepInside(first); break
      case 'remove': if (first) doAction(first, 'remove'); break
      case 'select-all': select(onField.filter((o) => visible.has(o.id)).map((o) => o.id)); break
      case 'copy': clipboard.current = sel; showToast(`copied ${sel.length} plate${sel.length > 1 ? 's' : ''}`); break
      case 'paste': break                                                         // the paste event does it
      case 'zoom-in': case 'zoom-out': {
        const f = act === 'zoom-in' ? 1.15 : 1 / 1.15
        const [ax, ay] = zoomAnchor()
        goal.current = zoomAt(goal.current, ax, ay, f)
        break
      }
      case 'pan': {
        const st = 60
        const k = e.key
        goal.current = { ...goal.current, x: goal.current.x + (k === 'ArrowLeft' ? st : k === 'ArrowRight' ? -st : 0),
          y: goal.current.y + (k === 'ArrowUp' ? st : k === 'ArrowDown' ? -st : 0) }
        break
      }
      case 'next-plate': {
        if (!order.length) break
        const i = first ? order.findIndex((o) => o.id === first) : -1
        const back = e.shiftKey || e.key === 'ArrowLeft' || e.key === 'ArrowUp'
        const n = order[(i + (back ? -1 : 1) + order.length) % order.length]
        select([n.id])
        frameObject(n.id, true)
        ;(fieldRef.current?.querySelector(`[data-plate="${CSS.escape(n.id)}"]`) as HTMLElement | null)?.focus()
        break
      }
      case 'fold': if (first) doAction(first, 'fold'); break
      case 'fill': if (first) fill(first); break
      case 'park': if (sel.length) props.onPark(sel); break
      case 'window': if (first) doAction(first, 'window'); break
      case 'grab': {
        grab.current = { ids: sel, dx: 0, dy: 0 }
        setDragIds(new Set(sel))
        for (const id of sel) void boardApi.hold(projectId, id).catch(() => {})
        showToast('grabbed - arrows move, Enter drops, Esc cancels')
        break
      }
      case 'menu': {
        const p = lastPt.current
        const [wx, wy] = screenToWorld(cam.current, p.x, p.y)
        setMenu({ x: p.x || 120, y: p.y || 120, wx, wy })
        break
      }
      case 'keel': (document.querySelector('[data-keel]') as HTMLElement | null)?.focus(); break
    }
  }
  const onKeyUp = (e: React.KeyboardEvent) => { if (e.key === ' ') space.current = false }

  // ── paste and drop (REQ-2 AC6, REQ-3 AC4) ─────────────────────────────────
  const clipboard = useRef<string[]>([])
  const addAt = useCallback(async (kind: BoardKind, title: string, body: string, at?: { x: number; y: number },
                                    meta?: Record<string, unknown>) => {
    const sz = defaultSize(kind)
    const pos = at ? { x: at.x, y: at.y, ...sz } : placeNew(objects, kind, sz)
    try {
      await boardApi.upsert(projectId, { kind, title, body, meta, layout: pos, by: 'user' })
    } catch (err) {
      props.onError((err as Error).message)
    }
  }, [objects, projectId, props])

  const uploadFile = useCallback(async (f: File, at?: { x: number; y: number }) => {
    const mime = f.type || 'application/octet-stream'
    const kind: BoardKind = mime.startsWith('image/') ? 'image' : mime.startsWith('video/') ? 'video'
      : mime.startsWith('audio/') ? 'audio' : mime === 'application/pdf' ? 'pdf'
      : /\.(ts|tsx|js|py|rs|go|java|c|cpp|cs|json|css|html)$/i.test(f.name) ? 'code'
      : mime.startsWith('text/') ? 'document' : 'file'
    try {
      if (kind === 'code' || kind === 'document') {
        await addAt(kind, f.name, await f.text(), at, { filename: f.name })
        return
      }
      const res = await fetch(`/api/board/${encodeURIComponent(projectId)}/blobs`, {
        method: 'POST', headers: { 'Content-Type': mime }, body: f,
      })
      const blob = await res.json()
      if (!res.ok) throw new Error(blob.error || `upload failed (${res.status})`)
      const sz = defaultSize(kind)
      await boardApi.upsert(projectId, { kind, title: f.name, layout: at ? { ...at, ...sz } : placeNew(objects, kind, sz),
        meta: { filename: f.name, blob }, body: undefined, by: 'user' })
    } catch (err) {
      props.onError(`${f.name}: ${(err as Error).message}`)
    }
  }, [addAt, objects, projectId, props])

  const onPaste = (e: React.ClipboardEvent) => {
    if ((e.target as HTMLElement).closest('input,textarea,[contenteditable=true]')) return
    const p = lastPt.current
    const [wx, wy] = screenToWorld(cam.current, p.x || size.current.w / 2, p.y || size.current.h / 2)
    const files = Array.from(e.clipboardData?.files ?? [])
    if (files.length) { e.preventDefault(); files.forEach((f, i) => void uploadFile(f, { x: wx + i * 30, y: wy + i * 30 })); return }
    const text = e.clipboardData?.getData('text/plain') ?? ''
    if (text) {
      e.preventDefault()
      const isUrl = /^https?:\/\/\S+$/.test(text.trim())
      void addAt('note', isUrl ? text.trim() : text.split('\n')[0].slice(0, 60) || 'note', text, { x: wx, y: wy }, isUrl ? { url: text.trim() } : undefined)
      return
    }
    if (clipboard.current.length) {
      e.preventDefault()
      clipboard.current.forEach((id, i) => {
        const o = byId[id]
        if (!o) return
        boardApi.versions(projectId, id).then(({ versions }) => {
          const v = versions[versions.length - 1]
          return boardApi.upsert(projectId, { kind: o.kind, title: `${o.title} copy`, body: v?.body, meta: v?.meta,
            layout: { x: wx + i * 30, y: wy + i * 30, w: o.layout.w, h: o.layout.h }, by: 'user' })
        }).catch((err: Error) => props.onError(err.message))
      })
    }
  }

  const [dropOver, setDropOver] = useState(false)
  const onDragOver = (e: React.DragEvent) => {
    if (hasLensDrag(e.dataTransfer) || Array.from(e.dataTransfer?.types ?? []).includes('Files')) { e.preventDefault(); setDropOver(true) }
  }
  const onDrop = (e: React.DragEvent) => {
    setDropOver(false)
    const fr = fieldRef.current!.getBoundingClientRect()
    const [wx, wy] = screenToWorld(cam.current, e.clientX - fr.left, e.clientY - fr.top)
    const lensItem = readLensDrop(e.dataTransfer)
    if (lensItem) {
      e.preventDefault()
      const up = lensToUpsert(lensItem)
      void boardApi.upsert(projectId, { ...up, layout: { x: wx, y: wy, ...defaultSize(up.kind) } })
        .catch((err: Error) => cb.current.onError(err.message))
      return
    }
    const files = Array.from(e.dataTransfer?.files ?? [])
    if (files.length) { e.preventDefault(); files.forEach((f, i) => void uploadFile(f, { x: wx + i * 30, y: wy + i * 30 })) }
  }

  // ── public handle (Keel, chat links) ──────────────────────────────────────
  /** A plate id as the stage was given it: the id itself, or the id behind an `obj:` address. */
  const sid = useCallback((t: string) => (byId[t] ? t : byId[`obj:${t}`] ? `obj:${t}` : String(t).replace(/^obj:(?=[^:]+:)/, '')), [byId])
  useEffect(() => {
    cb.current.onReady?.({
      reveal: (id: string) => { select([id]); frameObject(id, false) },
      fit: fitAll,
      stage: {
        reveal: (id) => { const k = sid(id); select([k]); frameObject(k, false) },
        region: (id) => { const r = regions[id]; if (r) goal.current = frameRect(r, size.current.w, size.current.h, 0, 40, 1.3) },
        frame: (ids) => {
          const rs = (Array.isArray(ids) ? ids : [ids]).map((i) => byId[sid(String(i))]).filter(Boolean).map(rectOf)
          if (!rs.length) return
          const x = Math.min(...rs.map((r) => r.x)), y = Math.min(...rs.map((r) => r.y))
          const x2 = Math.max(...rs.map((r) => r.x + r.w)), y2 = Math.max(...rs.map((r) => r.y + r.h))
          goal.current = frameRect({ x, y, w: x2 - x, h: y2 - y }, size.current.w, size.current.h, 0, 70, 1.4)
        },
        pan: (d) => {
          const [dx, dy] = Array.isArray(d) ? d.map(Number) : [Number(d) || 0, 0]
          goal.current = { ...goal.current, x: goal.current.x - dx * size.current.w, y: goal.current.y - dy * size.current.h }
        },
        zoom: (z) => { goal.current = zoomAt(cam.current, size.current.w / 2, size.current.h / 2, clampScale(z) / cam.current.s) },
        inside: (id) => stepInside(sid(id)),
        fill: (id) => fill(sid(id)),
        out: () => { setLens(null); stepOut() },
        select: (ids) => select((Array.isArray(ids) ? ids : [ids]).map(sid)),
        thread: (tid) => setLens({ threadId: tid }),
        xur: (id) => flyTo(sid(id)),
        narrate: (t) => narrate(t),
        clear: () => { setLens(null); select([]); setFind(null); setMenu(null) },
        pace: (k) => { followK.current = Math.min(0.5, Math.max(0.015, Number(k) || 0.16)) },
        pointer: (t) => {
          let x: number, y: number
          let psize = 1
          let target: string | [number, number] = ''
          if (t && typeof t === 'object' && !Array.isArray(t)) {
            // B22 (2026-12-09): the 26 px stage cursor read as a speck on a 1080p film; the
            // references use 60-90 px. {at: [x, y] | target: id, size: 2.5}
            psize = Math.min(4, Math.max(0.5, Number(t.size) || 1))
            target = t.at ?? (t.target ?? '')
          } else {
            target = t as string | [number, number]
          }
          if (Array.isArray(target)) { [x, y] = screenToWorld(cam.current, Number(target[0]) * size.current.w, Number(target[1]) * size.current.h) }
          else { const o = byId[sid(target)]; if (!o) return; x = o.layout.x + Math.min(o.layout.w * 0.5, 140); y = o.layout.y + 22 }
          setPointer((p) => ({ x, y, click: p?.click ?? 0, size: psize }))
        },
        click: () => setPointer((p) => (p ? { ...p, click: p.click + 1 } : p)),
        hidePointer: () => setPointer(null),
        uiPx: () => {
          // the plate type the camera shows, in screen px: CSS font size x camera scale
          const s = cam.current.s
          let min = Infinity
          document.querySelectorAll<HTMLElement>('.ifr-plate:not(.folded) .ifr-code, .ifr-plate .ifr-text, .ifr-plate .ifr-ph .ti')
            .forEach((el) => {
              const r = el.getBoundingClientRect()
              if (r.width < 4 || r.height < 4) return
              const fs = parseFloat(getComputedStyle(el).fontSize)
              if (fs > 0) min = Math.min(min, fs * s)
            })
          return Number.isFinite(min) ? Math.round(min * 10) / 10 : null
        },
        targets: (priority = [], includeMedia = false) => {
          // B25 (2026-12-10): post-render callouts were positioned by eye and cut across plates.
          // Give the agent the REAL screen boxes, so an SVG trace can follow the same transform.
          const root = fieldRef.current?.getBoundingClientRect()
          if (!root) return []
          // The field clips plates, but the screencast includes the surrounding chrome.
          const viewport = { left: 0, top: 0, right: window.innerWidth, bottom: window.innerHeight }
          const out: { id: string; box: [number, number, number, number]; mediaBox?: [number, number, number, number] }[] = []
          document.querySelectorAll<HTMLElement>('.ifr-plate[data-plate]').forEach((el) => {
            if (!priority.length && out.length >= 16) return
            const r = el.getBoundingClientRect()
            if (!screenBoxVisible(r, root)) return
            const id = el.dataset.plate
            if (!id) return
            const plate = { id, box: normalizeScreenBox(r, viewport) }
            // Still captures can align artwork to the inner element without covering the title bar.
            let media: DOMRect | undefined
            if (includeMedia) {
              for (const child of Array.from(el.querySelectorAll('img,video,canvas'))) {
                const rect = child.getBoundingClientRect()
                if (screenBoxVisible(rect, root) && (!media || rect.width * rect.height > media.width * media.height)) {
                  media = rect
                }
              }
            }
            out.push(media ? { ...plate, mediaBox: normalizeScreenBox(media, viewport) } : plate)
          })
          if (out.length > 16 && priority.length) {
            const wanted = new Set(priority)
            out.sort((a, b) => Number(wanted.has(b.id)) - Number(wanted.has(a.id)))
          }
          return out.slice(0, 16)
        },
      },
    })
  }, [select, frameObject, fitAll, regions, byId, stepInside, fill, stepOut, flyTo, narrate, sid])

  // ── render ────────────────────────────────────────────────────────────────
  const fillObj = fillId ? byId[fillId] : null
  const lensThread = lens?.threadId ? comments.find((t) => t.id === lens.threadId) : null
  const findHits = useMemo(() => {
    if (find === null) return []
    const q = find.trim().toLowerCase()
    return objects.filter((o) => !q || o.title.toLowerCase().includes(q) || o.kind.includes(q)).slice(0, 12)
  }, [find, objects])
  const [findIdx, setFindIdx] = useState(0)

  // The INSIDE line always shows (it states the input state, REQ-19 AC1); the general tips
  // show only for a while at first, so they never sit on top of the work.
  const hint = inputState === 'INSIDE' && insideId && byId[insideId]
    ? <span className="ifr-hint-state"><b>inside</b> {byId[insideId].title} · <b>Esc</b> to leave</span>
    : showTips ? <><span><b>drag</b> a plate by its top</span><span><b>double-click</b> steps inside</span><span><b>wheel</b> zooms</span><span><b>Ctrl+F</b> find</span></> : null

  return (
    <div className="ifr-stage" onClickCapture={e => {
      const row = (e.target as Element).closest<HTMLElement>('[data-line]')
      const plate = row?.closest<HTMLElement>('[data-plate]')
      setCursorPart(insideId && plate?.dataset.plate === insideId && row
        ? 'line:' + (Number(row.dataset.line) + 1) : undefined)
    }} onKeyDown={onKeyDown} onKeyUp={onKeyUp}>
      <div ref={fieldRef} className={`ifr-field z-${level}${selected.size === 1 && inputState === 'INSIDE' ? ' spot' : ''}${filtering ? ' filtered' : ''}${dropOver ? ' ifr-dock-drop' : ''}`}
        tabIndex={0} role="application"
        aria-label="Project board. Arrows pan, plus and minus zoom, Tab moves between plates, Enter steps inside, Escape steps out, Space opens the menu."
        onPointerDown={onPointerDown} onPointerMove={onPointerMove}
        onPointerUp={(e) => endDrag(e, false)} onPointerCancel={(e) => endDrag(e, true)}
        onDoubleClick={onDoubleClick}
        onContextMenu={(e) => { e.preventDefault(); const fr = fieldRef.current!.getBoundingClientRect(); const x = e.clientX - fr.left, y = e.clientY - fr.top; const [wx, wy] = screenToWorld(cam.current, x, y); const h = hitAt(e.target); if (h.plateId) select([h.plateId]); setMenu({ x, y, wx, wy }) }}
        onPaste={onPaste} onDragOver={onDragOver} onDragLeave={() => setDropOver(false)} onDrop={onDrop}>
        <canvas ref={bgRef} className="layer" aria-hidden />
        <div ref={worldRef} className="ifr-world">
          {pointer && (
            // the stage pointer (D27): a person's cursor for demo films; world coordinates, screen size
            <div className="ifr-pointer" style={{ left: pointer.x, top: pointer.y, transform: `scale(calc(var(--inv, 1) * ${pointer.size}))` }} aria-hidden>
              <svg width="26" height="26" viewBox="0 0 26 26"><path d="M3 2l18 9.5-8 1.8L9.6 21z" fill="#f4f6ff" stroke="#0a0c18" strokeWidth="1.4" strokeLinejoin="round" /></svg>
              {pointer.click > 0 && <i key={pointer.click} />}
            </div>
          )}
          {REGIONS.map((r) => (
            <div key={r.id} className={`ifr-region${hotRegion === r.id ? ' hot' : ''}`}
              style={{ left: regions[r.id].x, top: regions[r.id].y, width: regions[r.id].w, height: regions[r.id].h }}>
              <div className="rt" style={{ transform: `translate(${r.base.x-regions[r.id].x}px,${labelY[r.id]-regions[r.id].y}px)` }}>{r.title}<span className="note">{r.note}</span><span>{onField.filter((o) => regionOfKind(o.kind) === r.id).length}</span></div>
            </div>
          ))}
          {onField.filter((o) => visible.has(o.id) || dragIds.has(o.id)).map((o) => (
            <Plate onViewer={viewers.sample} key={o.id} projectId={projectId} o={effective(o)} level={level}
              selected={selected.has(o.id)} inside={insideId === o.id} dragging={dragIds.has(o.id)} held={false}
              dim={filtering && dimmed(o)} unseen={o.source?.by === 'agent' && (seen[o.id] ?? 0) < o.head_version}
              working={!RM && o.status === 'in_progress'} threads={threadsBy[o.id] ?? []} glide={glideIds.has(o.id)} livePages={props.stage}
              onAction={(id, a, e) => doAction(id, a, e)} onOpenThread={(tid) => setLens({ threadId: tid })} />
          ))}
          {marquee && <div className="ifr-marquee" style={{ left: marquee.x, top: marquee.y, width: marquee.w, height: marquee.h }} />}
        </div>
        <canvas ref={fxRef} className="layer" aria-hidden />
      </div>

      <div className="ifr-hint" aria-live="polite">{hint}</div>
      <div className="ifr-zoom" role="group" aria-label="Zoom level">
        {(['far', 'mid', 'near'] as ZoomLevel[]).map((z) => (
          <button key={z} className={level === z ? 'on' : ''} onClick={() => {
            const t = { far: 0.3, mid: DEFAULT_SCALE, near: 1.12 }[z]
            const [ax, ay] = zoomAnchor()
            goal.current = zoomAt(goal.current, ax, ay, t / goal.current.s)
          }}>{z}</button>
        ))}
        <button onClick={fitAll} title="Whole project">fit</button>
      </div>
      <div className="ifr-map" role="button" aria-label="Board map. Click to move there." tabIndex={0}
        onClick={(e) => {
          const r = (e.currentTarget as HTMLElement).getBoundingClientRect()
          const all = Object.values(regions)
          const X0 = Math.min(...all.map((q) => q.x)), Y0 = Math.min(...all.map((q) => q.y))
          const W = Math.max(...all.map((q) => q.x + q.w)) - X0, H = Math.max(...all.map((q) => q.y + q.h)) - Y0
          const wx = X0 + ((e.clientX - r.left) / r.width) * W, wy = Y0 + ((e.clientY - r.top) / r.height) * H
          goal.current = { ...goal.current, x: size.current.w / 2 - wx * goal.current.s, y: size.current.h / 2 - wy * goal.current.s }
        }}>
        <canvas ref={mapRef} /><span>map</span>
      </div>

      {narr && (() => {
        const [sx, sy] = worldToScreen(cam.current, xur.current.p[0], xur.current.p[1])
        return <div className="ifr-narr" style={{ left: sx + 14, top: sy - 12 }}>{narr}</div>
      })()}
      <div className={`ifr-toast${toast || Object.keys(mediaJobs).length ? ' show' : ''}`} role="status" aria-live="polite">
        {!toast && Object.entries(mediaJobs).map(([id, label]) => (
          <button key={id} data-hit="plate-control" onClick={() => {
            void boardApi.cancelMedia(projectId, id).catch((e: Error) => cb.current.onError(e.message))
          }}>Cancel {label}</button>
        ))}
        <span>{toast?.msg}</span>
        {toast?.undo && <button onClick={() => { toast.undo?.(); setToast(null) }}>undo</button>}
      </div>

      {menu && (
        <div style={{ position: 'absolute', left: menu.x, top: menu.y, zIndex: 70 }} role="menu" aria-label="Board menu">
          <div style={{ display: 'flex', flexDirection: 'column', gap: 4, background: 'var(--ink-2)', border: '1px solid var(--hair-2)', borderRadius: 12, padding: 6 }}>
            {[
              ['cad', 'Forge part', () => void addAt('cad', 'Forge part', JSON.stringify({
                forge: 1, units: 'mm', parts: { base: { op: 'box', size: [40, 40, 40], center: true } }
              }, null, 2), { x: menu.wx, y: menu.wy })],
              ['note', '✎ note here', () => void addAt('note', 'note', '', { x: menu.wx, y: menu.wy })],
              ...(selected.size ? [
                ['comment', '◌ comment', () => doAction([...selected][0], 'comment')],
                ['versions', '⟲ versions', () => setVersionsFor([...selected][0])],
                ['park', '⇲ park in the Dock', () => props.onPark([...selected])],
                ['fill', '⤢ fill the hub', () => fill([...selected][0])],
                ['remove', '✕ remove', () => doAction([...selected][0], 'remove')],
              ] : []),
              ['snapshot', '◷ snapshot', () => void boardApi.snapshot(projectId).then(() => showToast('snapshot saved')).catch((err: Error) => props.onError(err.message))],
            ].map(([k, label, fn]) => (
              <button key={k as string} role="menuitem" className="ifr-hicon" style={{ textAlign: 'left' }}
                onClick={() => { setMenu(null); (fn as () => void)() }}>{label as string}</button>
            ))}
          </div>
        </div>
      )}

      {find !== null && (
        <div className="ifr-find" role="dialog" aria-label="Find a plate">
          <input autoFocus value={find} placeholder="Find a plate by title or kind…" aria-label="Find"
            onChange={(e) => { setFind(e.target.value); setFindIdx(0) }}
            onKeyDown={(e) => {
              if (e.key === 'Escape') { setFind(null); fieldRef.current?.focus() }
              else if (e.key === 'ArrowDown') { e.preventDefault(); setFindIdx((i) => Math.min(findHits.length - 1, i + 1)) }
              else if (e.key === 'ArrowUp') { e.preventDefault(); setFindIdx((i) => Math.max(0, i - 1)) }
              else if (e.key === 'Enter' && findHits[findIdx]) {
                const o = findHits[findIdx]
                setFind(null)
                if (o.layout.parked) props.onPark([])
                select([o.id]); frameObject(o.id, false); fieldRef.current?.focus()
              }
            }} />
          {findHits.map((o, i) => (
            <button key={o.id} aria-selected={i === findIdx} onClick={() => { setFind(null); select([o.id]); frameObject(o.id, false) }}>
              <span style={{ color: 'var(--b1)', fontFamily: 'var(--mono)' }}>{GLYPH[o.kind] ?? '▢'}</span>
              <span>{o.title}</span><small>{o.kind}{o.layout.parked ? ' · in the Dock' : ''}</small>
            </button>
          ))}
          {!findHits.length && <div style={{ padding: '10px 14px', color: 'var(--muted)', fontSize: 13 }}>No plate matches.</div>}
        </div>
      )}

      {fillObj && (
        <div className="ifr-fill" role="dialog" aria-label={`${fillObj.title}, filling the hub`}>
          <div className="ifr-ph" style={{ cursor: 'default' }}>
            <span className="g">{GLYPH[fillObj.kind] ?? '▢'}</span><span className="kd">{fillObj.kind}</span>
            <span className="ti">{fillObj.title}</span>
            <span className="ifr-ctl" style={{ opacity: 1 }}>
              <button aria-label="Back to the field (Esc)" title="Back to the field (Esc)" onClick={stepOut}>⤡</button>
            </span>
          </div>
          <div style={{ flex: 1, minHeight: 0, position: 'relative' }}>
            <Plate onViewer={viewers.sample} projectId={projectId} o={{ ...fillObj, layout: { ...fillObj.layout, x: 0, y: 0, w: size.current.w, h: size.current.h - 44, folded: false, window: null } }}
              level="near" selected inside dragging={false} held={false} dim={false} unseen={false} working={false}
              threads={threadsBy[fillObj.id] ?? []} glide={false} controls={['window']} onAction={(id, a, e) => (a === 'fill' ? stepOut() : doAction(id, a, e))}
              onOpenThread={(tid) => setLens({ threadId: tid })} />
          </div>
        </div>
      )}

      {versionsFor && byId[versionsFor] && (
        <VersionsPanel projectId={projectId} o={byId[versionsFor]} onClose={() => setVersionsFor(null)}
          onError={(m) => cb.current.onError(m)} onRestored={(n) => showToast(`restored v${n}`, () => { void boardApi.undo(projectId) })} />
      )}

      {(lensThread || lens?.newFor) && (
        <CommentLens projectId={projectId} thread={lensThread ?? null} objectTitle={byId[lensThread?.object_id ?? lens?.newFor ?? '']?.title ?? ''}
          newFor={lens?.newFor} onClose={() => setLens(null)} onError={props.onError}
          onCreated={(t) => setLens({ threadId: t.id })} />
      )}

      {!guideSeen && objects.length === 0 && (
        <div className="ifr-guide">
          <div role="dialog" aria-label="How the board works">
            <h3>This is the project&apos;s board</h3>
            <p>What IRIS makes for this project lands here on its own. You can also bring things in.</p>
            <ul>
              <li><b>Wheel</b> zooms, <b>drag</b> the field to move around.</li>
              <li><b>Double-click</b> a plate to step inside it; <b>Esc</b> steps out.</li>
              <li><b>Drop</b> a file or <b>paste</b> text here to make a plate.</li>
              <li>Or ask IRIS in the chat: &ldquo;put a summary on the board&rdquo;.</li>
            </ul>
            <button className="ifr-hicon" onClick={() => { setGuideSeen(true); try { localStorage.setItem('iris.board.guide', 'done') } catch { /* quota */ } }}>Got it</button>
          </div>
        </div>
      )}
    </div>
  )
}

/** Version history of one object (REQ-2 AC4): every version, who made it, restore any. */
function VersionsPanel({ projectId, o, onClose, onError, onRestored }: {
  projectId: string; o: BoardObject; onClose: () => void; onError: (m: string) => void; onRestored: (n: number) => void
}) {
  const [versions, setVersions] = useState<Awaited<ReturnType<typeof boardApi.versions>>['versions'] | null>(null)
  useEffect(() => {
    let live = true
    boardApi.versions(projectId, o.id).then((r) => live && setVersions(r.versions)).catch((e: Error) => onError(e.message))
    return () => { live = false }
  }, [projectId, o.id, o.head_version, onError])
  return (
    <aside className="ifr-lens" aria-label={`Versions of ${o.title}`}>
      <header>
        <div style={{ flex: 1 }}>
          <div style={{ font: '600 10px var(--mono)', letterSpacing: '.14em', textTransform: 'uppercase', color: 'var(--faint)', marginBottom: 6 }}>versions · {o.title}</div>
          <b style={{ fontWeight: 500 }}>v{o.head_version} is current</b>
        </div>
        <button className="ifr-hicon" aria-label="Close versions" onClick={onClose}>✕</button>
      </header>
      <div className="thread">
        {!versions && <div className="ifr-progress" style={{ position: 'relative' }}><i /></div>}
        {versions?.slice().reverse().map((v) => (
          <div key={v.n} className={`ifr-msg${v.by === 'agent' ? ' agent' : ''}`}>
            <div className="who">v{v.n} · {v.by === 'agent' ? 'IRIS' : 'you'} · {new Date(v.created_at * 1000).toLocaleString([], { dateStyle: 'short', timeStyle: 'short' })}{v.branch_of ? ` · branch of v${v.branch_of}` : ''}</div>
            <div className="ifr-text" style={{ maxHeight: 90, overflow: 'hidden', opacity: 0.85 }}>{(v.body ?? (v.blob ? `${v.blob.mime} · ${v.blob.bytes} bytes` : '')).slice(0, 400)}</div>
            {v.n !== o.head_version && (
              <div className="row" style={{ display: 'flex', justifyContent: 'flex-end', marginTop: 6 }}>
                <button className="ifr-hicon" onClick={() => boardApi.restoreVersion(projectId, o.id, v.n).then(() => onRestored(v.n)).catch((e: Error) => onError(e.message))}>restore v{v.n}</button>
              </div>
            )}
          </div>
        ))}
      </div>
    </aside>
  )
}

/** The Lens beside a plate: one comment thread (REQ-5, REQ-16 AC6). */
function CommentLens({ projectId, thread, objectTitle, newFor, onClose, onError, onCreated }: {
  projectId: string; thread: CommentThread | null; objectTitle: string; newFor?: string
  onClose: () => void; onError: (m: string) => void; onCreated: (t: CommentThread) => void
}) {
  const [text, setText] = useState('')
  const [busy, setBusy] = useState(false)
  const send = async (now = false) => {
    const t = text.trim()
    if (!t) return
    setBusy(true)
    try {
      const saved = thread ? await boardApi.reply(projectId, thread.id, t, now)
        : newFor ? await boardApi.comment(projectId, newFor, t, undefined, now) : null
      if (saved && !thread) onCreated(saved)
      setText('')
      if (saved && now) sendCommentNow(projectId, saved)
    } catch (err) {
      onError((err as Error).message)
    } finally {
      setBusy(false)
    }
  }
  return (
    <aside className="ifr-lens" aria-label="Comment thread">
      <header>
        <div style={{ flex: 1 }}>
          <div style={{ font: '600 10px var(--mono)', letterSpacing: '.14em', textTransform: 'uppercase', color: 'var(--faint)', marginBottom: 6 }}>
            thread · {objectTitle}{thread && thread.anchor.type !== 'object' ? ` · ${thread.anchor.type} ${String(thread.anchor.value)}` : ''}
          </div>
          <b style={{ fontWeight: 500 }}>{thread ? (thread.state === 'answered' ? 'IRIS answered' : thread.state === 'resolved' ? 'Resolved' : 'Waits for IRIS') : 'New comment'}</b>
        </div>
        <button className="ifr-hicon" aria-label="Close thread" onClick={onClose}>✕</button>
      </header>
      <div className="thread">
        {thread?.messages.map((m, i) => (
          <div key={i} className={`ifr-msg${m.by === 'agent' ? ' agent' : ''}`}>
            <div className="who">{m.by === 'agent' ? 'IRIS' : 'you'} · {new Date(m.at * 1000).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })}</div>
            <div className="body">{m.text}</div>
          </div>
        ))}
        {!thread && <div className="ifr-kempty">Your comment waits for IRIS&apos;s next turn in this project.</div>}
      </div>
      <footer>
        <textarea value={text} onChange={(e) => setText(e.target.value)} placeholder={thread ? 'Reply…' : 'Comment on this plate…'}
          aria-label="Comment" onKeyDown={(e) => { if (e.key === 'Enter' && (e.ctrlKey || e.metaKey)) void send() }} />
        <div className="row">
          {thread && thread.state !== 'resolved' && (
            <button onClick={() => boardApi.resolve(projectId, thread.id).catch((err: Error) => onError(err.message))}>resolve</button>
          )}
          <button disabled={busy || !text.trim()} onClick={() => void send()} title="Waits for the next IRIS turn in this project">{thread ? 'reply' : 'comment'}</button>
          <button className="primary" disabled={busy || !text.trim()} onClick={() => void send(true)} title="IRIS answers now, in this project's chat">send now</button>
        </div>
      </footer>
    </aside>
  )
}
