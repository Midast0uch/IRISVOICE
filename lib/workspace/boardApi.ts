/**
 * REST client of the workspace-hub board (backend/api/board.py, T2.5).
 *
 * The backend owns the board (design.md Key Decision 1); this module only sends
 * operations and reads state. Live changes arrive as `board:*` WebSocket events
 * (BoardSync), so no caller polls.
 */

export type BoardKind =
  | 'document' | 'code' | 'data' | 'diagram' | 'page' | 'image' | 'diff' | 'file' | 'video'
  | 'audio' | 'animation' | 'model3d' | 'cad' | 'pdf' | 'note' | 'task' | 'frame' | 'terminal'

export interface BoardLayout {
  x: number; y: number; w: number; h: number
  folded: boolean; parked: boolean
  window: null | { label: string; x: number; y: number; w: number; h: number; monitor?: string }
  parent_frame: string | null
}

export interface BoardObject {
  id: string
  project_id: string
  kind: BoardKind
  module: string | null
  title: string
  links: { to: string; kind: 'produced' | 'depends' | 'comment' | 'user' }[]
  source: { by: 'agent' | 'user' | 'drag'; strand_id?: string; task_id?: string; turn_id?: string }
  head_version: number
  status: 'backlog' | 'in_progress' | 'review' | 'learned' | 'superseded' | 'missing' | null
  layout: BoardLayout
  view_state: Record<string, unknown>
  created_at: number
  updated_at: number
  removed_at: number | null
}

export interface BoardVersion {
  object_id: string
  n: number
  parent: number | null
  by: 'agent' | 'user' | 'drag'
  body?: string
  blob?: { sha256: string; bytes: number; mime: string; path: string }
  meta: Record<string, unknown>
  branch_of: number | null
  created_at: number
}

export interface CommentThread {
  id: string
  object_id: string
  version: number
  anchor: { type: 'object' | 'region' | 'line' | 'timecode' | 'part' | 'frame'; value: unknown }
  state: 'open' | 'answered' | 'resolved'
  delivered: boolean
  send_now: boolean
  messages: { by: 'user' | 'agent'; text: string; at: number; turn_id: string | null }[]
}

export interface SaveState {
  project_id: string
  rev: number
  saved_rev: number
  state: 'saved' | 'saving' | 'not_saved'
  error: string | null
  load_error: string | null
  read_only: boolean
}

export interface BoardSnapshot {
  project_id: string
  rev: number
  objects: BoardObject[]
  heads: Record<string, BoardVersion | null>
  comments: CommentThread[]
  snapshots: { id: string; name: string; at: number; by: string }[]
  views: unknown[]
  can_undo: boolean
  can_redo: boolean
  blob_bytes: number
  save_state: SaveState
}

export interface BoardProject {
  id: string
  name: string
  path: string | null
  online: boolean
  offline_reason: string | null
  virtual?: boolean
}

export interface JobInfo {
  id: string; project_id: string; name: string; cmd: string; pid: number
  started_at: number; running: boolean; exit_code: number | null
}

export interface PortsReport {
  listeners: { port: number; pid: number; process: string; started_by_iris: boolean }[]
  run_commands: { name: string; cmd: string; port?: number | null; source?: string }[]
  map: {
    ports: { port: number; role: string; source: string; listening: boolean; answering: boolean; held_by?: string | null }[]
    links: { from_port: number; to_port: number; source: string }[]
  }
  jobs: JobInfo[]
}

export class BoardApiError extends Error {
  constructor(public status: number, message: string) {
    super(message)
  }
}

async function call<T>(method: string, url: string, body?: unknown): Promise<T> {
  const res = await fetch(url, {
    method,
    headers: body === undefined ? undefined : { 'Content-Type': 'application/json' },
    body: body === undefined ? undefined : JSON.stringify(body),
  })
  const data = await res.json().catch(() => ({}))
  if (!res.ok) throw new BoardApiError(res.status, (data as { error?: string }).error || `HTTP ${res.status}`)
  return data as T
}

const base = (projectId: string) => `/api/board/${encodeURIComponent(projectId)}`

export const boardApi = {
  projects: () => call<{ projects: BoardProject[]; default: string }>('GET', '/api/board/projects'),
  connectFolder: (path: string, name?: string) =>
    call<BoardProject>('POST', '/api/board/projects/connect', { path, name }),
  setDefaultProject: (id: string) => call<BoardProject>('POST', '/api/board/projects/default', { id }),

  read: (p: string) => call<BoardSnapshot>('GET', base(p)),
  saveState: (p: string) => call<SaveState & { can_undo?: boolean; can_redo?: boolean }>('GET', `${base(p)}/save_state`),
  versions: (p: string, id: string) =>
    call<{ versions: BoardVersion[] }>('GET', `${base(p)}/objects/${encodeURIComponent(id)}/versions`),
  removed: (p: string) => call<{ objects: BoardObject[] }>('GET', `${base(p)}/removed`),

  upsert: (p: string, o: {
    kind: BoardKind; title: string; object_id?: string; body?: string; meta?: Record<string, unknown>
    layout?: Partial<BoardLayout>; base_version?: number; status?: BoardObject['status']; by?: 'user' | 'drag'
  }) => call<{ object: BoardObject; version: number; created: boolean; branched: boolean; rev: number }>(
    'POST', `${base(p)}/objects`, o),
  restoreVersion: (p: string, id: string, n: number) =>
    call('POST', `${base(p)}/objects/${encodeURIComponent(id)}/restore_version`, { n }),
  setViewState: (p: string, id: string, viewState: Record<string, unknown>) =>
    call('POST', `${base(p)}/objects/${encodeURIComponent(id)}/view_state`, { view_state: viewState }),
  restoreRemoved: (p: string, id: string) => call('POST', `${base(p)}/objects/${encodeURIComponent(id)}/restore`),
  layout: (p: string, changes: Record<string, Partial<BoardLayout>>, group?: string) =>
    call('POST', `${base(p)}/layout`, { changes, group }),
  hold: (p: string, objectId: string, release = false) => call('POST', `${base(p)}/hold`, { object_id: objectId, release }),
  link: (p: string, from: string, to: string, kind = 'user', remove = false) =>
    call('POST', `${base(p)}/link`, { from, to, kind, remove }),
  remove: (p: string, ids: string[], group?: string) => call('POST', `${base(p)}/remove`, { ids, group }),
  undo: (p: string) => call<{ entries: number; rev: number }>('POST', `${base(p)}/undo`),
  redo: (p: string) => call<{ entries: number; rev: number }>('POST', `${base(p)}/redo`),

  comment: (p: string, objectId: string, text: string, anchor?: CommentThread['anchor'], sendNow = false) =>
    call<CommentThread>('POST', `${base(p)}/comments`, { object_id: objectId, text, anchor, send_now: sendNow }),
  reply: (p: string, threadId: string, text: string) =>
    call<CommentThread>('POST', `${base(p)}/comments/${encodeURIComponent(threadId)}/reply`, { text }),
  resolve: (p: string, threadId: string) =>
    call<CommentThread>('POST', `${base(p)}/comments/${encodeURIComponent(threadId)}/resolve`),

  snapshot: (p: string, name = '') => call('POST', `${base(p)}/snapshots`, { name }),
  restoreSnapshot: (p: string, id: string) => call('POST', `${base(p)}/snapshots/${encodeURIComponent(id)}/restore`),
  setViews: (p: string, views: unknown[]) => call('PUT', `${base(p)}/views`, { views }),
  viewReport: (p: string, report: Record<string, unknown>) => call('POST', `${base(p)}/view_report`, report),
  blobUrl: (p: string, sha256: string) => `${base(p)}/blobs/${sha256}`,

  ports: (p: string) => call<PortsReport>('GET', `${base(p)}/ports`),
  run: (p: string, name: string) => call<JobInfo>('POST', `${base(p)}/run`, { name }),
  stopJob: (p: string, jobId: string) => call<JobInfo>('POST', `${base(p)}/jobs/${encodeURIComponent(jobId)}/stop`),
  jobLogs: (p: string, jobId: string) => call<{ lines: string[] }>('GET', `${base(p)}/jobs/${encodeURIComponent(jobId)}/logs`),
  preview: (p: string, port: number) => call<{ url: string; port: number }>('GET', `${base(p)}/preview/${port}`),
}
