/**
 * useManualDragWindow
 *
 * Shared hook for dragging the native app window by tracking mouse position deltas
 * and calling Tauri's setPosition() API. Falls back gracefully in browser/dev mode.
 *
 * Supports optional double-click detection (500ms timer) for components that need
 * it (e.g. XurOrb: single-click navigates, double-click activates voice).
 * When `onDoubleClickAction` is not provided, single clicks fire immediately
 * (backward compatible with WheelView and other existing consumers).
 *
 * Used by: XurOrb, WheelView
 */
import { useRef, useCallback, useEffect } from "react"
import { getCurrentWindow, PhysicalPosition } from "@tauri-apps/api/window"

export function useManualDragWindow(
  elementRef: React.RefObject<HTMLElement | null>,
  onClickAction?: () => void,
  onDoubleClickAction?: () => void,
  onDoubleClickFlash?: (show: boolean) => void,
  onPressUpdate?: (pressed: boolean) => void
) {
  const isDragging = useRef(false)
  const dragStartPos = useRef({ x: 0, y: 0 })
  const windowStartPos = useRef({ x: 0, y: 0 })
  const hasDragged = useRef(false)
  const isDraggingThisElement = useRef(false)
  const mouseDownTarget = useRef<EventTarget | null>(null)
  // 2026-12-06 (orb freezes): setPosition was called once per mousemove, ~100-250
  // un-awaited IPC calls a second that queue behind each other and stall the
  // window. Now: the window's start position must be known first, one call is in
  // flight at a time, and only the newest target is sent (one per frame).
  const startKnown = useRef(false)
  const moveInFlight = useRef(false)
  const pendingTarget = useRef<{ x: number; y: number } | null>(null)
  const moveFrame = useRef<number | null>(null)

  // Double-click detection state (only used when onDoubleClickAction is provided)
  const clickCount = useRef<number>(0)
  const clickTimer = useRef<ReturnType<typeof setTimeout> | null>(null)

  const handleMouseDown = useCallback(async (e: React.MouseEvent) => {
    if (e.button !== 0) return

    const currentElement = elementRef.current
    const target = e.target as Node
    if (!(currentElement && currentElement.contains(target))) return

    if (onPressUpdate) onPressUpdate(true)

    isDragging.current = true
    isDraggingThisElement.current = true
    hasDragged.current = false
    mouseDownTarget.current = e.target
    dragStartPos.current = { x: e.screenX, y: e.screenY }
    startKnown.current = false
    pendingTarget.current = null

    try {
      const win = getCurrentWindow()
      const pos = await win.outerPosition()
      windowStartPos.current = { x: pos.x, y: pos.y }
      startKnown.current = true
    } catch {
      // Tauri not available in browser dev mode — drag still tracks position
    }

    document.body.style.cursor = "grabbing"
    document.body.style.userSelect = "none"
  }, [elementRef, onPressUpdate])

  // Send the newest target; when the call returns, send again only if the
  // pointer moved meanwhile. At most one setPosition in flight.
  const flushMove = useCallback(() => {
    moveFrame.current = null
    const target = pendingTarget.current
    if (!target || moveInFlight.current) return
    pendingTarget.current = null
    moveInFlight.current = true
    let call: Promise<void>
    try {
      call = getCurrentWindow().setPosition(new PhysicalPosition(target.x, target.y))
    } catch {
      call = Promise.resolve() // Browser dev mode — no-op
    }
    call.catch(() => { /* window gone or not Tauri: nothing to move */ }).finally(() => {
      moveInFlight.current = false
      if (pendingTarget.current && moveFrame.current === null) moveFrame.current = requestAnimationFrame(flushMove)
    })
  }, [])

  // The press ended where this window never saw the mouseup (released outside
  // the webview, or the OS took the pointer): drop the drag without a click, or
  // the window would follow the bare pointer and the orb would stay "pressed".
  const abortDrag = useCallback(() => {
    if (!isDragging.current) return
    isDragging.current = false
    isDraggingThisElement.current = false
    hasDragged.current = false
    mouseDownTarget.current = null
    pendingTarget.current = null
    document.body.style.cursor = "default"
    document.body.style.userSelect = ""
    if (onPressUpdate) onPressUpdate(false)
  }, [onPressUpdate])

  const handleMouseMove = useCallback((e: MouseEvent) => {
    if (!isDragging.current || !isDraggingThisElement.current) return
    if ((e.buttons & 1) === 0) { abortDrag(); return }

    const dx = e.screenX - dragStartPos.current.x
    const dy = e.screenY - dragStartPos.current.y

    if (Math.abs(dx) > 12 || Math.abs(dy) > 12) {
      hasDragged.current = true
    }
    if (!startKnown.current) return

    pendingTarget.current = { x: windowStartPos.current.x + dx, y: windowStartPos.current.y + dy }
    if (moveFrame.current === null && !moveInFlight.current) moveFrame.current = requestAnimationFrame(flushMove)
  }, [abortDrag, flushMove])

  const handleMouseUp = useCallback((e: MouseEvent) => {
    const currentElement = elementRef.current
    const draggingThis = isDraggingThisElement.current
    const didDrag = hasDragged.current
    const downTarget = mouseDownTarget.current

    isDragging.current = false
    document.body.style.cursor = "default"
    document.body.style.userSelect = ""

    // A drag that STARTED on an interactive child still ends with the browser
    // firing that child's click on release. Pressing the Close button and
    // dragging the window would therefore also close the panel. Swallow
    // exactly one click, in the capture phase, after a real drag.
    // Registered only when a drag actually happened (>12px), so ordinary
    // clicks are untouched; `once` means it cannot leak into a later click.
    if (didDrag && typeof document !== "undefined") {
      const swallow = (ev: MouseEvent) => {
        ev.stopPropagation()
        ev.preventDefault()
      }
      document.addEventListener("click", swallow, { capture: true, once: true })
      // Safety net: if no click follows (some browsers skip it when the
      // pointer moved far), drop the listener rather than leaving it armed
      // for the next unrelated click.
      setTimeout(() => {
        document.removeEventListener("click", swallow, { capture: true } as EventListenerOptions)
      }, 300)
    }

    // Treat a non-drag mousedown+up on the element as a click
    if (draggingThis && !didDrag && currentElement && onClickAction) {
      const upTarget = e.target as Node
      const downTargetNode = downTarget as Node
      if (
        currentElement.contains(upTarget) &&
        downTargetNode &&
        currentElement.contains(downTargetNode)
      ) {
        // ── Double-click path (when onDoubleClickAction is provided) ──
        // First click starts a 500ms timer. If a second click arrives
        // within that window, fire onDoubleClickAction instead. If the
        // timer expires, fire onClickAction (single click).
        if (onDoubleClickAction) {
          clickCount.current += 1

          if (clickCount.current === 1) {
            clickTimer.current = setTimeout(() => {
              if (clickCount.current === 1) {
                onClickAction()
              }
              clickCount.current = 0
            }, 500)
          } else if (clickCount.current === 2) {
            if (clickTimer.current) {
              clearTimeout(clickTimer.current)
              clickTimer.current = null
            }
            onDoubleClickAction()
            if (onDoubleClickFlash) {
              onDoubleClickFlash(true)
              setTimeout(() => onDoubleClickFlash(false), 500)
            }
            clickCount.current = 0
          }
        } else {
          // ── Single-click path (backward compatible) ──
          onClickAction()
        }
      }
    }

    if (onPressUpdate) onPressUpdate(false)
    isDraggingThisElement.current = false
    mouseDownTarget.current = null
    hasDragged.current = false
  }, [elementRef, onClickAction, onDoubleClickAction, onDoubleClickFlash, onPressUpdate])

  useEffect(() => {
    window.addEventListener("mousemove", handleMouseMove)
    window.addEventListener("mouseup", handleMouseUp)
    window.addEventListener("blur", abortDrag)
    return () => {
      window.removeEventListener("mousemove", handleMouseMove)
      window.removeEventListener("mouseup", handleMouseUp)
      window.removeEventListener("blur", abortDrag)
      if (clickTimer.current) clearTimeout(clickTimer.current)
      if (moveFrame.current !== null) cancelAnimationFrame(moveFrame.current)
    }
  }, [handleMouseMove, handleMouseUp, abortDrag])

  return { handleMouseDown }
}
