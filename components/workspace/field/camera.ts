/**
 * The field camera (design.md "Input model", REQ-19 AC4/AC6/AC7). Pure functions:
 * no DOM, so CT-14 checks them directly.
 *
 * Plain picture: the camera is a window over a big table. `goal` is where the
 * window should be; `cam` follows it smoothly. Any user input cancels a running
 * move by setting goal = cam (REQ-19 AC6).
 */

export interface Cam { x: number; y: number; s: number }
export interface Rect { x: number; y: number; w: number; h: number }
export type ZoomLevel = 'far' | 'mid' | 'near'

export const ZOOM_MIN = 0.22
export const ZOOM_MAX = 1.6
export const DEFAULT_SCALE = 0.82          // readable at rest (concept v2, BRAINSTORM "Readability")

/** REQ-19 AC7: enter near at 1.05, leave at 0.95; enter far at 0.42, leave at 0.48. */
export function levelFor(s: number, prev: ZoomLevel): ZoomLevel {
  if (prev === 'near') return s < 0.95 ? (s < 0.42 ? 'far' : 'mid') : 'near'
  if (prev === 'far') return s > 0.48 ? (s > 1.05 ? 'near' : 'mid') : 'far'
  if (s >= 1.05) return 'near'
  if (s <= 0.42) return 'far'
  return 'mid'
}

export const clampScale = (s: number) => Math.min(ZOOM_MAX, Math.max(ZOOM_MIN, s))

/** Zoom by `factor` around the screen point (mx, my): the point under it stays put. */
export function zoomAt(c: Cam, mx: number, my: number, factor: number): Cam {
  const s = clampScale(c.s * factor)
  const k = s / c.s
  return { x: mx - (mx - c.x) * k, y: my - (my - c.y) * k, s }
}

/** A wheel delta -> zoom factor (smooth on touchpads, steady on wheels). */
export const wheelFactor = (deltaY: number, deltaMode = 0) =>
  Math.exp(-(deltaMode === 1 ? deltaY * 16 : deltaY) * 0.0015)

export const worldToScreen = (c: Cam, x: number, y: number): [number, number] => [x * c.s + c.x, y * c.s + c.y]
export const screenToWorld = (c: Cam, x: number, y: number): [number, number] => [(x - c.x) / c.s, (y - c.y) / c.s]

/** The camera that frames `r` inside a view of (w, h) whose left `inset` px are covered. */
export function frameRect(r: Rect, w: number, h: number, inset = 0, pad = 60, maxS = 1.35): Cam {
  const aw = Math.max(50, w - inset - pad * 2)
  const ah = Math.max(50, h - pad * 2)
  const s = clampScale(Math.min(aw / Math.max(1, r.w), ah / Math.max(1, r.h), maxS))
  return { s, x: inset + (w - inset) / 2 - (r.x + r.w / 2) * s, y: h / 2 - (r.y + r.h / 2) * s }
}

/** The world rect visible in a (w, h) view. */
export function visibleWorld(c: Cam, w: number, h: number): Rect {
  const [x0, y0] = screenToWorld(c, 0, 0)
  return { x: x0, y: y0, w: w / c.s, h: h / c.s }
}

export const intersects = (a: Rect, b: Rect, margin = 0) =>
  a.x < b.x + b.w + margin && a.x + a.w + margin > b.x && a.y < b.y + b.h + margin && a.y + a.h + margin > b.y

export interface ScreenBox { left: number; top: number; right: number; bottom: number }

/** A plate's actual screen rect in the stage's 0..1 coordinate space (REQ-26 spatial tracking).
 * Values may pass 0 or 1 at an edge: the overlay must know that its subject is clipped. */
export function normalizeScreenBox(r: ScreenBox, root: ScreenBox): [number, number, number, number] {
  const w = Math.max(1, root.right - root.left), h = Math.max(1, root.bottom - root.top)
  const round = (v: number) => Math.round(v * 10000) / 10000
  return [round((r.left - root.left) / w), round((r.top - root.top) / h),
          round((r.right - root.left) / w), round((r.bottom - root.top) / h)]
}

export function screenBoxVisible(r: ScreenBox, root: ScreenBox, minPx = 8): boolean {
  return Math.min(r.right, root.right) - Math.max(r.left, root.left) >= minPx
    && Math.min(r.bottom, root.bottom) - Math.max(r.top, root.top) >= minPx
}

/** Fraction of `r` inside the view (REQ-19 AC4: step-inside frames only below 60 %). */
export function fractionInView(c: Cam, r: Rect, w: number, h: number): number {
  const v = visibleWorld(c, w, h)
  const ix = Math.max(0, Math.min(r.x + r.w, v.x + v.w) - Math.max(r.x, v.x))
  const iy = Math.max(0, Math.min(r.y + r.h, v.y + v.h) - Math.max(r.y, v.y))
  return (ix * iy) / Math.max(1, r.w * r.h)
}

/** One step of the follow: cam moves a fraction `k` toward goal (k = 1 jumps; reduced motion). */
export function follow(cam: Cam, goal: Cam, k: number): Cam {
  const n = { x: cam.x + (goal.x - cam.x) * k, y: cam.y + (goal.y - cam.y) * k, s: cam.s + (goal.s - cam.s) * k }
  if (Math.abs(n.x - goal.x) < 0.05 && Math.abs(n.y - goal.y) < 0.05 && Math.abs(n.s - goal.s) < 0.0005) return { ...goal }
  return n
}
