/**
 * Regions and placement (concept v2 "Place: regions"; REQ-22 board_place incumbent).
 *
 * Plain picture: the field has four lit areas - Build, Make, Media, Run - and a
 * new plate is filed into the area of its kind, at the first free spot, reading
 * left to right, top to bottom. Regions grow with what they hold.
 */
import type { BoardKind, BoardObject } from '@/lib/workspace/boardApi'
import type { Rect } from './camera'

export type RegionId = 'build' | 'make' | 'media' | 'run'

export interface RegionDef { id: RegionId; title: string; note: string; base: Rect; hue: number }

/** The concept's layout (world px). `hue` is a 0..1 place on the brand trail. */
export const REGIONS: RegionDef[] = [
  { id: 'build', title: 'Build', note: 'code · diffs · docs', base: { x: 40, y: 40, w: 760, h: 760 }, hue: 0.6 },
  { id: 'make', title: 'Make', note: 'CAD · animation · images', base: { x: 840, y: 40, w: 900, h: 560 }, hue: 0.6 },
  { id: 'media', title: 'Media', note: 'video · audio', base: { x: 840, y: 640, w: 900, h: 520 }, hue: 0.2 },
  { id: 'run', title: 'Run', note: 'ports · previews', base: { x: 1780, y: 40, w: 520, h: 1120 }, hue: 0.9 },
]

const REGION_OF: Record<BoardKind, RegionId> = {
  code: 'build', diff: 'build', file: 'build', document: 'build', data: 'build', note: 'build',
  task: 'build', pdf: 'build', frame: 'build',
  cad: 'make', model3d: 'make', animation: 'make', diagram: 'make', image: 'make',
  video: 'media', audio: 'media',
  page: 'run', terminal: 'run',
}

export const regionOfKind = (k: BoardKind): RegionId => REGION_OF[k] ?? 'build'

/** Default plate width per kind (the concept's proportions). */
export function defaultSize(k: BoardKind): { w: number; h: number } {
  switch (k) {
    case 'cad': case 'model3d': return { w: 620, h: 340 }
    case 'video': return { w: 820, h: 300 }
    case 'page': return { w: 420, h: 300 }
    case 'diff': case 'note': return { w: 290, h: 200 }
    case 'animation': return { w: 220, h: 200 }
    default: return { w: 360, h: 260 }
  }
}

export const rectOf = (o: BoardObject): Rect => ({ x: o.layout.x, y: o.layout.y, w: o.layout.w, h: o.layout.h })

export function regionRects(objects: BoardObject[]): Record<RegionId, Rect> {
  const out = {} as Record<RegionId, Rect>
  for (const r of REGIONS) {
    let { x, y, w, h } = r.base
    for (const o of objects) {
      if (o.layout.parked || regionOfKind(o.kind) !== r.id) continue
      const x2 = Math.max(x + w, o.layout.x + o.layout.w + 40)
      const y2 = Math.max(y + h, o.layout.y + o.layout.h + 40)
      x = Math.min(x, o.layout.x - 40)
      y = Math.min(y, o.layout.y - 60)
      w = x2 - x
      h = y2 - y
    }
    out[r.id] = { x, y, w, h }
  }
  return out
}

const overlaps = (a: Rect, b: Rect, gap: number) =>
  a.x < b.x + b.w + gap && a.x + a.w + gap > b.x && a.y < b.y + b.h + gap && a.y + a.h + gap > b.y

/** The first free slot for a new plate of `kind` (the incumbent of the Oracle's board_place). */
export function placeNew(objects: BoardObject[], kind: BoardKind, size = defaultSize(kind)): Rect {
  const region = REGIONS.find((r) => r.id === regionOfKind(kind))!
  const taken = objects.filter((o) => !o.layout.parked).map(rectOf)
  const x0 = region.base.x + 40
  const y0 = region.base.y + 70
  const stepX = 40
  const stepY = 40
  for (let row = 0; row < 200; row++) {
    for (let col = 0; col < 12; col++) {
      const cand = { x: x0 + col * (size.w + stepX) / 2, y: y0 + row * (size.h + stepY) / 2, ...size }
      if (cand.x + cand.w > region.base.x + Math.max(region.base.w, size.w + 80)) break
      if (!taken.some((t) => overlaps(cand, t, 24))) return cand
    }
  }
  return { x: x0, y: y0 + taken.length * 30, ...size }                       // never fails
}

/** Alignment guides (REQ-17 AC2): snap within 8 screen px to neighbour edges. */
export function snap(r: Rect, others: Rect[], scale: number): { x: number; y: number; v: number[]; h: number[] } {
  const T = 8 / scale
  let { x, y } = r
  const v: number[] = []
  const h: number[] = []
  for (const o of others) {
    for (const [a, b] of [[x, o.x], [x, o.x + o.w], [x + r.w, o.x + o.w], [x + r.w, o.x]]) {
      if (Math.abs(a - b) < T) { x += b - a; v.push(b); break }
    }
    for (const [a, b] of [[y, o.y], [y, o.y + o.h + 40], [y + r.h, o.y + o.h]]) {
      if (Math.abs(a - b) < T) { y += b - a; h.push(b); break }
    }
  }
  return { x, y, v, h }
}
