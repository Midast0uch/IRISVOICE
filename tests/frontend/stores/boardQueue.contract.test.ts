/**
 * CT-19 (workspace hub, REQ-21 AC1), client half: with IRIS unreachable, board
 * changes wait in an ordered queue that survives a reload, and are sent in order
 * when IRIS answers. Short-lived calls (hold, view_report) are never queued.
 * The server half (save truth) is pinned by backend/tests/unit/test_board_service.py.
 */
const calls: { method: string; url: string; body: unknown }[] = []
let online = false

beforeEach(() => {
  localStorage.clear()
  calls.length = 0
  online = false
  jest.resetModules()
  ;(global as any).fetch = jest.fn(async (url: string, init: any = {}) => {
    if (!online) throw new TypeError("Failed to fetch")
    calls.push({ method: init.method, url, body: init.body ? JSON.parse(init.body) : undefined })
    const refused = typeof init.body === "string" && init.body.includes('"refuse"')
    return { ok: !refused, status: refused ? 409 : 200, json: async () => (refused ? { error: "conflict" } : {}) }
  })
})

test("changes wait in order while offline, survive a reload, and go out in order", async () => {
  let api = require("@/lib/workspace/boardApi")
  await expect(api.boardApi.layout("p1", { a: { x: 1 } })).rejects.toThrow(/offline/)
  await expect(api.boardApi.remove("p1", ["b"])).rejects.toThrow(/offline/)
  await expect(api.boardApi.comment("p1", "a", "first")).rejects.toThrow(/offline/)
  await expect(api.boardApi.hold("p1", "a")).rejects.toThrow()                  // never queued
  await expect(api.boardApi.viewReport("p1", { selected: [] })).rejects.toThrow()
  expect(api.queuedCount()).toBe(3)

  jest.resetModules()                                                             // a reload
  api = require("@/lib/workspace/boardApi")
  expect(api.queuedCount()).toBe(3)
  online = true
  expect(await api.flushBoardQueue()).toBe(3)
  expect(calls.map((c) => c.url)).toEqual(["/api/board/p1/layout", "/api/board/p1/remove", "/api/board/p1/comments"])
  expect(api.queuedCount()).toBe(0)
})

test("a refused change is dropped (logged) and the rest still go", async () => {
  const api = require("@/lib/workspace/boardApi")
  const warn = jest.spyOn(console, "warn").mockImplementation(() => {})
  await expect(api.boardApi.comment("p1", "a", "refuse")).rejects.toThrow(/offline/)
  await expect(api.boardApi.comment("p1", "a", "ok")).rejects.toThrow(/offline/)
  online = true
  expect(await api.flushBoardQueue()).toBe(2)
  expect(warn).toHaveBeenCalled()
  expect(api.queuedCount()).toBe(0)
  warn.mockRestore()
})
