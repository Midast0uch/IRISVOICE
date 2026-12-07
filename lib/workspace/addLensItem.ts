/**
 * Put a dropped (or "To dashboard") artifact or diff on the active project's board
 * (workspace hub REQ-3 AC4, T3.4). The manual routes produce the SAME object shape
 * as the agent's own artifacts: an artifact is "art:<id>" so a later agent version
 * of the same artifact adds a version instead of a duplicate (REQ-3 AC3).
 *
 * It never becomes a tab or a project file: the composer's project bar does not see it.
 */
import type { LensDrag } from "@/lib/lens/dragPayload"
import { boardApi, type BoardKind, type BoardObject } from "@/lib/workspace/boardApi"
import { useBoardStore } from "@/stores/boardStore"
import { defaultSize, placeNew } from "@/components/workspace/field/layout"

export function lensKind(p: LensDrag): BoardKind {
  if (p.kind === "diff") return "diff"
  const fmt = (p.format || "").toLowerCase()
  if (fmt === "html") return "page"
  if (["json", "csv", "table"].includes(fmt)) return "data"
  if (fmt === "code") return "code"
  return "document"
}

/** The board object a lens item becomes (shape shared by drag, "To dashboard" and the agent). */
export function lensToUpsert(p: LensDrag) {
  const kind = lensKind(p)
  return {
    kind,
    title: p.title || (p.kind === "diff" ? "Changes" : "Document"),
    object_id: p.kind === "artifact" && p.id ? `art:${p.id}` : undefined,
    body: p.kind === "diff" ? JSON.stringify(p.diffs ?? []) : p.content,
    meta: p.kind === "artifact" ? { format: p.format || undefined, truncated: p.truncated || undefined } : {},
    by: "drag" as const,
  }
}

export async function addLensToWorkspace(p: LensDrag, at?: { x: number; y: number }): Promise<BoardObject | null> {
  const st = useBoardStore.getState()
  const projectId = st.activeProjectId || "personal"
  const objects = Object.values(st.boards[projectId]?.objects ?? {})
  const up = lensToUpsert(p)
  const size = defaultSize(up.kind)
  const layout = at ? { ...at, ...size } : placeNew(objects, up.kind, size)
  try {
    const r = await boardApi.upsert(projectId, { ...up, layout })
    return r.object
  } catch (err) {
    console.warn("[hub] could not put the item on the board project=%s", projectId, err)
    return null
  }
}
