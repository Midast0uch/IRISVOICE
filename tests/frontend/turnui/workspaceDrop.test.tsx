/**
 * DONE line (lens): an artifact or a ± diff dragged out of the chat lands in the dashboard
 * workspace (the Workspace Hub, DeveloperWorkspace) as a card in the Views lane that keeps its content
 * (owner-approved requirement change, rev 4: a view, never a tab).
 * The payload travels in the drag itself, so a dashboard in another window needs no copy of
 * the chat's store.
 */
import React from "react"
import { render, screen, fireEvent, act } from "@testing-library/react"
import "@testing-library/jest-dom"
import { LENS_MIME, MAX_DRAG_BODY, setLensDrag, readLensDrop } from "@/lib/lens/dragPayload"
import { useWorkspaceStore } from "@/stores/workspaceStore"
import { addLensToWorkspace } from "@/lib/workspace/addLensItem"
import { useBoardStore } from "@/stores/boardStore"
import { oneHunkDiff } from "./harness"

jest.mock("@/contexts/BrandColorContext", () => ({
  useBrandColor: () => ({ getThemeConfig: () => ({ glow: { color: "#22d3ee" }, shimmer: { primary: "#22d3ee" } }) }),
}))
const upserts: any[] = []
jest.mock("@/lib/workspace/boardApi", () => {
  const actual = jest.requireActual("@/lib/workspace/boardApi")
  const ok = (x: unknown = {}) => Promise.resolve(x)
  return {
    ...actual,
    boardApi: new Proxy({}, {
      get: (_t, name: string) => {
        if (name === "upsert") return (p: string, o: any) => { upserts.push({ project: p, ...o }); return ok({ object: { id: o.object_id ?? "obj:1" }, version: 1 }) }
        if (name === "projects") return () => ok({ projects: [{ id: "personal", name: "Personal", path: null, online: true, offline_reason: null }], default: "personal" })
        if (name === "read") return (p: string) => ok({ project_id: p, rev: 1, objects: [], heads: {}, comments: [], snapshots: [], views: [], can_undo: false, can_redo: false, blob_bytes: 0,
          save_state: { project_id: p, rev: 1, saved_rev: 1, state: "saved", error: null, load_error: null, read_only: false } })
        if (name === "blobUrl") return () => ""
        return () => ok({})
      },
    }),
  }
})
jest.mock("@/components/workspace/AgentCommandsPanel", () => ({ AgentCommandsPanel: () => null }))
jest.mock("@/components/terminal/HelpPanel", () => ({ HelpPanel: () => <div /> }))

const dnd = () => {
  const store: Record<string, string> = {}
  return {
    store,
    types: [] as string[],
    setData(k: string, v: string) { store[k] = v; this.types = Object.keys(store) },
    getData: (k: string) => store[k] ?? "",
    effectAllowed: "",
  }
}

beforeEach(() => {
  upserts.length = 0
  useWorkspaceStore.setState({ tabs: [], activeTabId: null })
  useBoardStore.setState({ activeProjectId: "personal", projects: [], boards: {} })
})

describe("the drag payload", () => {
  it("round-trips an artifact and a diff; a foreign drag reads as nothing", () => {
    const a = dnd()
    setLensDrag(a, { v: 1, kind: "artifact", id: "doc-1", title: "Plan", format: "markdown", content: "hello" })
    expect(readLensDrop(a)).toMatchObject({ kind: "artifact", id: "doc-1", content: "hello" })
    const d = dnd()
    setLensDrag(d, { v: 1, kind: "diff", title: "± router.py", diffs: [oneHunkDiff()] })
    expect(readLensDrop(d)).toMatchObject({ kind: "diff" })
    expect(readLensDrop(dnd())).toBeNull()
  })

  it("a body over the cap is cut and says so (bounded)", () => {
    const a = dnd()
    setLensDrag(a, { v: 1, kind: "artifact", id: "x", title: "big", format: "text", content: "x".repeat(MAX_DRAG_BODY + 10) })
    const p = readLensDrop(a) as any
    expect(p.content).toHaveLength(MAX_DRAG_BODY)
    expect(p.truncated).toBe(true)
  })
})

describe("the Workspace Hub takes a drop (a board object, REQ-3 AC4)", () => {
  const mountHub = async () => {
    const { WorkspaceHub } = require("@/components/workspace/WorkspaceHub")
    const r = render(<WorkspaceHub />)
    await act(async () => { await Promise.resolve() })
    return r
  }
  const fieldOf = (c: HTMLElement) => c.querySelector(".ifr-field") as HTMLElement

  it("an artifact dropped on the hub becomes an art:<id> document on the active board, not a tab", async () => {
    const { container } = await mountHub()
    const dt = dnd()
    setLensDrag(dt, { v: 1, kind: "artifact", id: "doc-1", title: "Router budget plan", format: "markdown", content: "# Plan\n\nreserve stays at 256" })
    fireEvent.dragOver(fieldOf(container), { dataTransfer: { ...dt, types: [LENS_MIME] } })
    await act(async () => { fireEvent.drop(fieldOf(container), { dataTransfer: dt, clientX: 300, clientY: 200 }) })
    expect(upserts).toHaveLength(1)
    expect(upserts[0]).toMatchObject({ project: "personal", kind: "document", object_id: "art:doc-1", by: "drag",
      title: "Router budget plan", body: "# Plan\n\nreserve stays at 256" })
    expect(useWorkspaceStore.getState().tabs).toHaveLength(0)
  })

  it("a ± diff dropped on the hub becomes a diff object carrying the edits", async () => {
    const { container } = await mountHub()
    const dt = dnd()
    setLensDrag(dt, { v: 1, kind: "diff", title: "± router.py", diffs: [oneHunkDiff()] })
    await act(async () => { fireEvent.drop(fieldOf(container), { dataTransfer: dt }) })
    expect(upserts.map((u) => u.kind + ":" + u.title)).toEqual(["diff:± router.py"])
    expect(upserts[0]).toMatchObject({ kind: "diff", by: "drag" })
    expect(JSON.parse(upserts[0].body)).toHaveLength(1)
  })

  it("a second drop adds a second object; a drag that is not ours is ignored", async () => {
    const { container } = await mountHub()
    for (const id of ["a", "b"]) {
      const dt = dnd()
      setLensDrag(dt, { v: 1, kind: "artifact", id, title: id, format: "text", content: id })
      await act(async () => { fireEvent.drop(fieldOf(container), { dataTransfer: dt }) })
    }
    expect(upserts.map((u) => u.object_id)).toEqual(["art:a", "art:b"])
    await act(async () => { fireEvent.drop(fieldOf(container), { dataTransfer: dnd() }) })
    expect(upserts).toHaveLength(2)
  })

  it("'To dashboard' from the lens uses the same shape (no drag needed)", async () => {
    await act(async () => {
      await addLensToWorkspace({ v: 1, kind: "artifact", id: "doc-2", title: "Notes", format: "html", content: "<b>n</b>" })
    })
    expect(upserts[0]).toMatchObject({ kind: "page", object_id: "art:doc-2", by: "drag", title: "Notes" })
    expect(upserts[0].layout).toMatchObject({ w: expect.any(Number), h: expect.any(Number) })
    expect(useWorkspaceStore.getState().tabs).toHaveLength(0)
  })
})
