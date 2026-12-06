"use client"

import { useState, useEffect, useRef } from "react"

const OVERRIDE_KEY = "iris_mode_override"
const WIDGET_MODE_KEY = "iris-widget-mode"

interface LauncherMode {
  mode: string
  isDeveloper: boolean
}

export function useLauncherMode(): LauncherMode {
  const [mode, setMode] = useState<string>(() => {
    if (typeof window === "undefined") return "personal"

    const params = new URLSearchParams(window.location.search)

    // Priority 1: URL param (?mode=personal|developer). A remote page
    // (?remote=1) ignores it: the backend's mode is the truth there.
    const urlMode = params.get("mode")
    const remote = params.get("remote") === "1"
    if (!remote && (urlMode === "developer" || urlMode === "personal")) return urlMode
    // A remote page starts personal (the safe view) until the backend answers.
    if (remote) return "personal"

    // Priority 2: localStorage override (for testing/developer console)
    const override = localStorage.getItem(OVERRIDE_KEY)
    if (override) return override

    // Priority 3: widget mode key (set by launcher via URL on first load)
    const widgetMode = localStorage.getItem(WIDGET_MODE_KEY)
    if (widgetMode === "developer" || widgetMode === "personal") return widgetMode

    return "personal"
  })

  // Track whether the mode was explicitly set via URL param — if so,
  // don't allow the async backend fetch to override it.
  const urlModeRef = useRef<string | null>(null)

  useEffect(() => {
    const params = new URLSearchParams(window.location.search)
    const urlMode = params.get("mode")
    // A REMOTE page (?remote=1, the phone link) must never change the PC's
    // mode: it follows the backend. The phone link used to carry
    // ?mode=personal, and this POST then switched the whole backend to
    // personal whenever someone opened it (owner report 2026-12-06).
    if (params.get("remote") === "1") {
      urlModeRef.current = null
    } else if (urlMode === "developer" || urlMode === "personal") {
      // Explicit ?mode= param — backend should never override
      urlModeRef.current = urlMode
      // ...and the backend must agree: its tool gates read the persisted mode,
      // not the URL. A page opened as ?mode=developer while the config said
      // personal had every >cmd refused ("terminal not allowed in personal
      // mode", live 2026-10-06). Same endpoint the launcher posts to.
      fetch("/api/mode", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ mode: urlMode }),
        signal: AbortSignal.timeout(5000),
      }).catch((e) => console.warn("[useLauncherMode] mode sync failed:", e))
    } else {
      urlModeRef.current = null
    }
  }, [])

  useEffect(() => {
    // If mode was explicitly set via URL param, don't override with backend value
    if (urlModeRef.current) return

    // Fetch from the backend API as the authoritative source, and again every
    // 15 s: a mode switched in Home must reach an open chat page without a
    // reload. AbortSignal.timeout keeps live testing usable when the backend
    // REST loop is wedged (WS still connects while /api/* socket-hang-ups).
    const read = () =>
      fetch("/api/mode", { signal: AbortSignal.timeout(5000) })
        .then((res) => res.json())
        .then((data) => {
          if (data.mode === "developer" || data.mode === "personal") {
            setMode(data.mode)
          }
        })
        .catch(() => {
          // Backend unavailable — keep the current mode
        })
    read()
    const timer = setInterval(read, 15_000)
    return () => clearInterval(timer)
  }, [])

  return { mode, isDeveloper: mode === "developer" }
}

/** Call `setModeOverride("developer")` in browser console to force developer mode. */
export function setModeOverride(m: string) {
  localStorage.setItem(OVERRIDE_KEY, m)
}

/** Call `clearModeOverride()` to remove the override. */
export function clearModeOverride() {
  localStorage.removeItem(OVERRIDE_KEY)
}
