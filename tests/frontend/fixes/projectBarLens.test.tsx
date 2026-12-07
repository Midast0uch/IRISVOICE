/**
 * Owner fix 4 (2026-10-06): the composer's project bar lists only real project folders and files.
 * (Owner-approved requirement change, rev 4: a dropped artifact or diff is never a tab. Workspace hub
 * D23, 2026-12-07: it is a board object on the active project's board, no longer a Views-lane view;
 * the second case was rewritten in the replacing commit.)
 */
import React from "react"
import { render, screen } from "@testing-library/react"
import "@testing-library/jest-dom"
import { ProjectBar } from "@/components/chat/composer/ProjectBar"
import { useWorkspaceStore } from "@/stores/workspaceStore"
import { addLensToWorkspace } from "@/lib/workspace/addLensItem"
import { oneHunkDiff } from "../turnui/harness"

const upserts: any[] = []
jest.mock("@/lib/workspace/boardApi", () => ({
  ...jest.requireActual("@/lib/workspace/boardApi"),
  boardApi: { upsert: (p: string, o: any) => { upserts.push({ project: p, ...o }); return Promise.resolve({ object: { id: o.object_id }, version: 1 }) } },
}))

beforeEach(() => {
  upserts.length = 0
  useWorkspaceStore.setState({ tabs: [], activeTabId: null })
})

describe("the project bar ignores lens tabs", () => {
  it("lists the project folder and files, not a dropped artifact or diff", () => {
    const st = useWorkspaceStore.getState()
    st.addTab({ id: "f1", type: "folder", path: "C:/dev/IRISVOICE", label: "IRISVOICE", icon: "folder" })
    st.addTab({ id: "f2", type: "file", path: "C:/dev/IRISVOICE/router.py", label: "router.py", icon: "file" })
    addLensToWorkspace({ v: 1, kind: "artifact", id: "doc-1", title: "Plan.md", format: "markdown", content: "hello" })
    addLensToWorkspace({ v: 1, kind: "diff", title: "± router.py", diffs: [oneHunkDiff()] })

    render(<ProjectBar />)

    expect(screen.getByTestId("project-folder")).toHaveTextContent("IRISVOICE")
    expect(screen.getByRole("tab", { name: "router.py" })).toBeInTheDocument()
    expect(screen.queryByRole("tab", { name: "Plan.md" })).toBeNull()
    expect(screen.queryByRole("tab", { name: "± router.py" })).toBeNull()
    expect(screen.getAllByRole("tab")).toHaveLength(1)
  })

  it("the Hub puts the dropped artifact on the board, never as a tab", async () => {
    await addLensToWorkspace({ v: 1, kind: "artifact", id: "doc-1", title: "Plan.md", format: "markdown", content: "hello" })
    render(<ProjectBar />)
    // Workspace hub D23 / REQ-3 AC4: a board object (art:<id>), no tab.
    expect(upserts).toHaveLength(1)
    expect(upserts[0]).toMatchObject({ kind: "document", object_id: "art:doc-1", title: "Plan.md" })
    expect(useWorkspaceStore.getState().tabs).toHaveLength(0)
    expect(screen.queryAllByRole("tab")).toHaveLength(0)
  })
})
