/**
 * The gesture router (design.md "Input model", D18, REQ-19). Pure decisions; the
 * field component asks these functions and does what they say, so there is ONE
 * place that decides who owns a gesture, a wheel turn or a key.
 *
 * Plain picture: one steering wheel, one driver. At pointer-down the router
 * decides who drives this gesture and nobody else touches it until pointer-up.
 */

export type InputState = 'BOARD' | 'INSIDE' | 'FILL'

/** What the pointer is over, read from the DOM (data-hit attributes) at pointer-down. */
export type HitKind = 'field' | 'plate-header' | 'plate-resize' | 'plate-body' | 'plate-control' | 'keel' | 'chrome'

export interface Hit {
  kind: HitKind
  plateId?: string
  /** The plate the user is INSIDE (only one at a time). */
  insideId?: string | null
}

export type Owner = 'field' | 'plate-move' | 'plate-resize' | 'module' | 'keel' | 'control' | 'none'

/** REQ-19 AC2 + the router table in design.md. */
export function ownerAt(hit: Hit, state: InputState, spaceHeld: boolean): Owner {
  if (hit.kind === 'keel') return 'keel'
  if (hit.kind === 'chrome') return 'none'
  if (hit.kind === 'plate-control') return 'control'
  if (spaceHeld && hit.kind !== 'plate-resize') return 'field'                // Space+drag pans from anywhere
  if (hit.kind === 'plate-header') return 'plate-move'
  if (hit.kind === 'plate-resize') return 'plate-resize'
  if (hit.kind === 'plate-body') {
    const entered = state !== 'BOARD' && hit.insideId != null && hit.insideId === hit.plateId
    return entered ? 'module' : 'field'
  }
  return 'field'
}

export const CLICK_PX = 4
export const CLICK_MS = 400

/** REQ-19 AC3: less than 4 screen px AND less than 400 ms is a click; anything else a drag. */
export function isClick(dx: number, dy: number, ms: number): boolean {
  return Math.hypot(dx, dy) < CLICK_PX && ms < CLICK_MS
}

/** Has a press become a drag (decided live, so a drag never fires a click). */
export function becameDrag(dx: number, dy: number, ms: number): boolean {
  return Math.hypot(dx, dy) >= CLICK_PX || ms >= CLICK_MS
}

export interface WheelIn {
  ctrlKey: boolean
  shiftKey: boolean
  /** The user setting "touchpad: scroll pans" (design.md: a wheel cannot be told from a touchpad). */
  scrollPans: boolean
}
export type WheelAction = 'zoom' | 'pan' | 'pan-x' | 'module' | 'module-zoom' | 'none'

/** REQ-19 AC4/AC5 + edge cases (pinch arrives as Ctrl+wheel). */
export function routeWheel(hit: Hit, state: InputState, w: WheelIn): WheelAction {
  if (hit.kind === 'keel' || hit.kind === 'chrome') return 'none'
  const inEntered = state !== 'BOARD' && hit.kind === 'plate-body' && hit.insideId === hit.plateId
  if (inEntered) return w.ctrlKey ? 'module-zoom' : 'module'
  if (state === 'FILL') return 'none'                                          // the field is hidden
  if (w.ctrlKey) return 'zoom'                                                 // pinch / Ctrl+wheel
  if (w.shiftKey) return 'pan-x'
  return w.scrollPans ? 'pan' : 'zoom'
}

export interface KeyIn {
  key: string
  ctrl: boolean
  shift: boolean
  /** The module has an action in progress (a line being drawn, a trim dragged). */
  moduleBusy: boolean
  /** The module handles this key (asked first in INSIDE / FILL). */
  moduleHandles: boolean
  hasSelection: boolean
  typing: boolean
}
export type KeyAction =
  | 'module' | 'step-out' | 'step-in' | 'undo' | 'redo' | 'remove' | 'copy' | 'paste' | 'select-all'
  | 'find' | 'zoom-in' | 'zoom-out' | 'pan' | 'next-plate' | 'fold' | 'fill' | 'park' | 'window'
  | 'grab' | 'menu' | 'keel' | 'none'

/** REQ-19 AC9/AC11, REQ-17 AC1: one owner per key. */
export function routeKey(state: InputState, k: KeyIn): KeyAction {
  if (k.typing) return 'none'                                                  // an input field owns its keys
  const key = k.key.length === 1 ? k.key.toLowerCase() : k.key
  if (state !== 'BOARD') {
    if (key === 'Escape') return k.moduleBusy ? 'module' : 'step-out'
    if (k.moduleHandles) return 'module'
    if (state === 'FILL' && (key === 'm' || key === 'M')) return 'step-out'
  }
  if (k.ctrl && key === 'z') return k.shift ? 'redo' : 'undo'
  if (k.ctrl && key === 'y') return 'redo'
  if (k.ctrl && key === 'f') return 'find'
  if (k.ctrl && key === 'c') return k.hasSelection ? 'copy' : 'none'
  if (k.ctrl && key === 'v') return 'paste'
  if (k.ctrl && key === 'a') return 'select-all'
  if (state !== 'BOARD') return 'none'
  if (key === 'Escape') return 'step-out'
  if (key === 'Delete' || key === 'Backspace') return k.hasSelection ? 'remove' : 'none'
  if (key === 'Enter') return k.hasSelection ? 'step-in' : 'none'
  if (key === '+' || key === '=') return 'zoom-in'
  if (key === '-') return 'zoom-out'
  if (key === 'Tab') return 'next-plate'
  if (key.startsWith('Arrow')) return k.hasSelection ? 'next-plate' : 'pan'
  if (key === 'k') return 'keel'
  if (!k.hasSelection) return key === ' ' ? 'menu' : 'none'
  switch (key) {
    case 'f': return 'fold'
    case 'm': return 'fill'
    case 'p': return 'park'
    case 'w': return 'window'
    case 'g': return 'grab'
    case ' ': return 'menu'
    default: return 'none'
  }
}

/** State machine (design.md stateDiagram). */
export function nextState(state: InputState, action: 'step-in' | 'step-out' | 'fill',
                          cameFrom: InputState = 'BOARD'): InputState {
  if (action === 'step-in') return state === 'BOARD' ? 'INSIDE' : state
  if (action === 'fill') return state === 'FILL' ? cameFrom : 'FILL'
  if (state === 'FILL') return cameFrom === 'INSIDE' ? 'INSIDE' : 'BOARD'
  return 'BOARD'
}

/**
 * REQ-19 AC10: agent actions wait while the user holds a gesture or is INSIDE.
 * A queued camera move is DROPPED (it would move the view under the user); a
 * layout change is kept and applied when the user lets go.
 */
export interface AgentAction { kind: 'camera' | 'layout' | 'other'; run: () => void }

export class AgentQueue {
  private q: AgentAction[] = []
  private held = false
  constructor(private readonly max = 64) {}
  setHeld(held: boolean): void {
    this.held = held
    if (!held) this.flush()
  }
  push(a: AgentAction): 'ran' | 'queued' | 'dropped' {
    if (!this.held) { a.run(); return 'ran' }
    if (a.kind === 'camera') return 'dropped'
    if (this.q.length >= this.max) this.q.shift()                              // bounded
    this.q.push(a)
    return 'queued'
  }
  get size(): number { return this.q.length }
  private flush(): void {
    const items = this.q
    this.q = []
    for (const a of items) {
      try { a.run() } catch (err) { console.warn('[field] queued agent action failed', err) }
    }
  }
}
