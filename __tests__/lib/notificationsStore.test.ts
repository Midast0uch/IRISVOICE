/**
 * The app's one notification list (lib/notifications/store.ts, 2026-11-30): loads the backend's rows once,
 * appends a pushed row once, keeps local notices, marks read and clears - and tells the backend.
 */
import {
  __resetForTests, addLocal, clearAll, fromServer, markAllRead, remove, useNotifications,
} from "@/lib/notifications/store"
import { act, renderHook, waitFor } from "@testing-library/react"

const row = (id: string, extra: Record<string, unknown> = {}) =>
  ({ id, type: "alert", title: `t-${id}`, message: "m", timestamp: 1796000000, read: false, ...extra })

let calls: Array<{ url: string; method: string }>
beforeEach(() => {
  __resetForTests()
  calls = []
  ;(global as any).fetch = jest.fn((url: string, init?: { method?: string }) => {
    calls.push({ url, method: init?.method || "GET" })
    const body = url.startsWith("/api/notifications?") ? { notifications: [row("s2"), row("s1", { read: true, link: "memory:oracle:x" })] } : {}
    return Promise.resolve({ ok: true, status: 200, json: () => Promise.resolve(body) })
  })
})

test("a backend row becomes a panel row (epoch seconds -> Date); junk is refused", () => {
  const n = fromServer(row("a", { link: "memory:claim:1" }))!
  expect(n.timestamp).toEqual(new Date(1796000000 * 1000))
  expect(n.link).toBe("memory:claim:1")
  expect(fromServer({ id: "x", type: "permission-ish", title: "t" })).toBeNull()
  expect(fromServer(null)).toBeNull()
})

test("loads once, appends a pushed row once, keeps local notices", async () => {
  const { result } = renderHook(() => useNotifications())
  renderHook(() => useNotifications())                              // a second panel: no second load
  await waitFor(() => expect(result.current.map((n) => n.id)).toEqual(["s2", "s1"]))
  expect(calls.filter((c) => c.method === "GET")).toHaveLength(1)
  act(() => { window.dispatchEvent(new CustomEvent("iris:notification", { detail: row("p1", { timestamp: 1796000100 }) })) })
  act(() => { window.dispatchEvent(new CustomEvent("iris:notification", { detail: row("p1", { timestamp: 1796000100 }) })) })
  expect(result.current.map((n) => n.id)).toEqual(["p1", "s2", "s1"])
  act(() => { window.dispatchEvent(new CustomEvent("iris:notification", { detail: { text: "Mic level: 0.1" } })) })
  expect(result.current[0]).toMatchObject({ title: "Mic level: 0.1", local: true, type: "alert" })
  act(() => { addLocal({ type: "completion", title: "Copied to clipboard", message: "" }) })
  expect(result.current[0]).toMatchObject({ title: "Copied to clipboard", local: true })
})

test("mark all read and clear change the list at once and tell the backend", async () => {
  const { result } = renderHook(() => useNotifications())
  await waitFor(() => expect(result.current).toHaveLength(2))
  act(() => { markAllRead() })
  expect(result.current.every((n) => n.read)).toBe(true)
  expect(calls.some((c) => c.url === "/api/notifications/read" && c.method === "POST")).toBe(true)
  act(() => { remove("s2") })
  expect(result.current.map((n) => n.id)).toEqual(["s1"])
  act(() => { clearAll() })
  expect(result.current).toEqual([])
  expect(calls.some((c) => c.url === "/api/notifications/clear" && c.method === "POST")).toBe(true)
})
