/**
 * Board mirror (workspace hub, T2.5). The backend board service owns the board
 * (design.md Key Decision 1); this store mirrors the projects a window has
 * loaded and applies `board:*` events. It never decides anything itself: every
 * change is an operation sent through boardApi, and the event that follows
 * updates the mirror (so the user's view, other windows and the agent agree).
 */
import { create } from 'zustand'
import type {
  BoardObject, BoardProject, BoardVersion, CommentThread, SaveState, BoardSnapshot,
} from '@/lib/workspace/boardApi'

export interface BoardMirror {
  projectId: string
  rev: number
  objects: Record<string, BoardObject>
  /** Head version bodies we have read; dropped when the object's head moves. */
  heads: Record<string, BoardVersion | null>
  comments: Record<string, CommentThread>
  snapshots: BoardSnapshot['snapshots']
  views: unknown[]
  canUndo: boolean
  canRedo: boolean
  saveState: SaveState | null
}

export type BoardEventType =
  | 'board:object_upserted' | 'board:object_removed' | 'board:layout'
  | 'board:comment_added' | 'board:comment_answered' | 'board:snapshot_saved'
  | 'board:saved' | 'board:project_changed'

export interface BoardEvent {
  type: BoardEventType | string
  project_id?: string
  rev?: number
  object?: BoardObject
  objects?: BoardObject[]
  object_id?: string
  thread?: CommentThread
  snapshot?: BoardSnapshot['snapshots'][number]
  [k: string]: unknown
}

interface BoardStoreState {
  revealPlate?: string
  liveBoardTurn?: {
    projectId: string
    turnId: string
    objectId?: string
    stop: () => void
    prompts: React.ReactNode[]
  }
  activeProjectId: string | null
  projects: BoardProject[]
  boards: Record<string, BoardMirror>
  setProjects: (projects: BoardProject[], defaultId?: string) => void
  setActiveProject: (projectId: string) => void
  loadSnapshot: (snap: BoardSnapshot) => void
  applyEvent: (ev: BoardEvent) => boolean
  setMeta: (projectId: string, meta: Partial<Pick<BoardMirror, 'saveState' | 'canUndo' | 'canRedo'>>) => void
  setHead: (projectId: string, version: BoardVersion) => void
}

function mirrorFrom(snap: BoardSnapshot): BoardMirror {
  const objects: Record<string, BoardObject> = {}
  for (const o of snap.objects) objects[o.id] = o
  const comments: Record<string, CommentThread> = {}
  for (const c of snap.comments) comments[c.id] = c
  return {
    projectId: snap.project_id,
    rev: snap.rev,
    objects,
    heads: { ...snap.heads },
    comments,
    snapshots: snap.snapshots,
    views: snap.views,
    canUndo: snap.can_undo,
    canRedo: snap.can_redo,
    saveState: snap.save_state,
  }
}

function upsertObject(b: BoardMirror, o: BoardObject): BoardMirror {
  const prev = b.objects[o.id]
  let heads = b.heads
  if (prev && prev.head_version !== o.head_version && o.id in heads) {
    heads = { ...heads }
    delete heads[o.id] // the head moved: its body is read again when a plate needs it
  }
  if (o.removed_at) {
    const objects = { ...b.objects }
    delete objects[o.id]
    return { ...b, objects, heads }
  }
  return { ...b, objects: { ...b.objects, [o.id]: o }, heads }
}

export const useBoardStore = create<BoardStoreState>()((set, get) => ({
  activeProjectId: null,
  projects: [],
  boards: {},

  setProjects: (projects, defaultId) =>
    set((s) => ({ projects, activeProjectId: s.activeProjectId ?? defaultId ?? null })),

  setActiveProject: (projectId) => set({ activeProjectId: projectId }),

  loadSnapshot: (snap) => set((s) => ({ boards: { ...s.boards, [snap.project_id]: mirrorFrom(snap) } })),

  /** Apply one backend event. Returns false when the project is not loaded here. */
  applyEvent: (ev) => {
    const pid = ev.project_id
    if (!pid) return false
    const board = get().boards[pid]
    if (!board) return false
    let next: BoardMirror = board
    switch (ev.type) {
      case 'board:object_upserted':
        if (ev.object) next = upsertObject(board, ev.object)
        break
      case 'board:layout':
        for (const o of ev.objects ?? []) next = upsertObject(next, o)
        break
      case 'board:object_removed':
        if (ev.object_id && board.objects[ev.object_id]) {
          const objects = { ...board.objects }
          delete objects[ev.object_id]
          next = { ...board, objects }
        }
        break
      case 'board:comment_added':
      case 'board:comment_answered':
        if (ev.thread) next = { ...board, comments: { ...board.comments, [ev.thread.id]: ev.thread } }
        break
      case 'board:snapshot_saved':
        if (ev.snapshot) next = { ...board, snapshots: [...board.snapshots, ev.snapshot] }
        break
      case 'board:saved': {
        const ss = board.saveState
        if (ss && typeof ev.rev === 'number') {
          const savedRev = Math.max(ss.saved_rev, ev.rev)
          // "saved" only when the lane wrote the newest revision (REQ-21 AC2)
          next = { ...board, saveState: { ...ss, saved_rev: savedRev,
            state: savedRev >= board.rev && !ss.error ? 'saved' : ss.state } }
        }
        break
      }
      default:
        return true
    }
    if (typeof ev.rev === 'number' && ev.type !== 'board:saved') next = { ...next, rev: Math.max(next.rev, ev.rev) }
    set((s) => ({ boards: { ...s.boards, [pid]: next } }))
    return true
  },

  setMeta: (projectId, meta) =>
    set((s) => {
      const b = s.boards[projectId]
      return b ? { boards: { ...s.boards, [projectId]: { ...b, ...meta } } } : s
    }),

  setHead: (projectId, version) =>
    set((s) => {
      const b = s.boards[projectId]
      return b ? { boards: { ...s.boards, [projectId]: { ...b, heads: { ...b.heads, [version.object_id]: version } } } } : s
    }),
}))
