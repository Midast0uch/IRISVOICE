/**
 * THE notification list of the app (2026-11-30). The chat view and the dashboard each kept their own `useState`
 * copy and nothing filled them but two client notices; the backend now produces rows (backend/notifications.py).
 *
 *   - loads GET /api/notifications once, on the first subscriber;
 *   - appends a pushed row: the WebSocket hook turns {"type": "notification:new"} into the window event
 *     "iris:notification" (and the older {"type": "notification", payload: {text}} into a LOCAL row);
 *   - addLocal(): a client-made notice ("Copied to clipboard") - shown, never stored;
 *   - markAllRead() / clearAll(): change the list at once, then tell the backend (a failed call is logged and
 *     the next load shows the server's truth);
 *   - remove(id): a row answered in place (a permission row).
 * One module-level list, read with useSyncExternalStore: every panel shows the same rows and the same count.
 */
import { useEffect, useSyncExternalStore } from "react"

export type NotificationKind = "alert" | "permission" | "error" | "task" | "completion"
/** How urgent an alert is (backend/agent/alert_triage): the rule's level, or the Oracle's once it decides. */
export type AlertLevel = "info" | "important" | "critical"
export const LEVEL_RANK: Record<AlertLevel, number> = { info: 0, important: 1, critical: 2 }

export interface AppNotification {
  id: string
  type: NotificationKind
  title: string
  message: string
  timestamp: Date
  read: boolean
  progress?: number
  /** a deep link the row opens on click ("memory:oracle:<consumer>", "memory:claim:<id>", ...) */
  link?: string
  /** made in this window, not stored by the backend */
  local?: boolean
  /** the alert's level; a local row has none (= info) */
  level?: AlertLevel
  /** who decided the level: "rule" or "oracle" */
  levelBy?: string
  /** who raised it: turn, crash, system, security, oracle, client, mcp:<server> */
  source?: string
}

const KINDS = new Set<NotificationKind>(["alert", "permission", "error", "task", "completion"])
const MAX_ROWS = 200
let rows: AppNotification[] = []
// The panel lists rows at this level and above (Settings > Customize > Notifications); the rows below stay stored.
let panelMin: AlertLevel = "info"
let visible: AppNotification[] = []
let loaded = false
const listeners = new Set<() => void>()

const levelOf = (r: AppNotification): AlertLevel => r.level ?? "info"

function emit(next: AppNotification[]) {
  rows = next.slice(0, MAX_ROWS)
  visible = rows.filter((r) => LEVEL_RANK[levelOf(r)] >= LEVEL_RANK[panelMin])
  listeners.forEach((l) => l())
}

/** The settings card changed the panel's lowest level. */
export function setPanelMin(level: AlertLevel) {
  if (!(level in LEVEL_RANK) || level === panelMin) return
  panelMin = level
  emit(rows)
}

/** A backend row (timestamp in epoch seconds) in the panel's shape; null when it is not a row. */
export function fromServer(r: any): AppNotification | null {
  if (!r || typeof r.id !== "string" || !KINDS.has(r.type) || typeof r.title !== "string") return null
  const ts = typeof r.timestamp === "number" ? new Date(r.timestamp * 1000) : new Date()
  return { id: r.id, type: r.type, title: r.title, message: String(r.message ?? ""), timestamp: ts,
           read: !!r.read, ...(typeof r.link === "string" ? { link: r.link } : {}),
           ...(r.level in LEVEL_RANK ? { level: r.level as AlertLevel } : {}),
           ...(typeof r.level_by === "string" ? { levelBy: r.level_by } : {}),
           ...(typeof r.source === "string" ? { source: r.source } : {}) }
}

function onPushed(e: Event) {
  const d = (e as CustomEvent).detail
  if (d && typeof d.text === "string") { addLocal({ type: "alert", title: d.text, message: "" }); return }   // the older text-only frame
  const n = fromServer(d)
  if (!n) return
  // "notification:update" (the triage set the level) replaces the row; the read mark stays the panel's
  if (rows.some((r) => r.id === n.id)) emit(rows.map((r) => (r.id === n.id ? { ...n, read: r.read || n.read } : r)))
  else emit([n, ...rows])
}

function ensureLoaded() {
  if (loaded || typeof window === "undefined") return
  loaded = true
  window.addEventListener("iris:notification", onPushed)
  fetch("/api/notifications?limit=100")
    .then((res) => (res.ok ? res.json() : null))
    .then((d) => {
      const server = (Array.isArray(d?.notifications) ? d.notifications : []).map(fromServer).filter(Boolean) as AppNotification[]
      const have = new Set(server.map((n) => n.id))
      // rows pushed or made locally while the list loaded stay; the server's copy wins for the rest
      emit([...rows.filter((r) => !have.has(r.id)), ...server].sort((a, b) => b.timestamp.getTime() - a.timestamp.getTime()))
    })
    .catch((err) => console.warn("[notifications] the list did not load:", err))
  fetch("/api/notifications/settings")
    .then((res) => (res.ok ? res.json() : null))
    .then((d) => { if (d?.settings?.panel_min) setPanelMin(d.settings.panel_min) })
    .catch((err) => console.warn("[notifications] the settings did not load:", err))
}

function post(path: string, body?: unknown) {
  fetch(path, { method: "POST", headers: { "Content-Type": "application/json" }, body: body === undefined ? undefined : JSON.stringify(body) })
    .then((res) => { if (!res.ok) console.warn(`[notifications] ${path} answered ${res.status}`) })
    .catch((err) => console.warn(`[notifications] ${path} failed:`, err))
}

export function addLocal(n: { type: NotificationKind; title: string; message: string; progress?: number }) {
  const id = `local-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 7)}`
  emit([{ ...n, id, timestamp: new Date(), read: false, local: true }, ...rows])
}

export function markAllRead() {
  if (!rows.some((r) => !r.read)) return
  emit(rows.map((r) => (r.read ? r : { ...r, read: true })))
  post("/api/notifications/read")
}

export function clearAll() {
  emit([])
  post("/api/notifications/clear")
}

export function remove(id: string) {
  emit(rows.filter((r) => r.id !== id))
}

function subscribe(l: () => void) {
  listeners.add(l)
  return () => { listeners.delete(l) }
}

const EMPTY: AppNotification[] = []

/** The list; the first caller loads it. */
export function useNotifications(): AppNotification[] {
  useEffect(ensureLoaded, [])
  return useSyncExternalStore(subscribe, () => visible, () => EMPTY)
}

/** Tests only: forget the list and the load. */
export function __resetForTests() {
  if (typeof window !== "undefined") window.removeEventListener("iris:notification", onPushed)
  rows = []
  visible = []
  panelMin = "info"
  loaded = false
  listeners.clear()
}
