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
  /** The strand that answers this comment (set when it is sent now or taken by a turn). */
  conversation_id?: string | null
  /** Only on the answer to a post: the comment as a chat message. */
  turn_text?: string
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

// ── Offline queue (REQ-21 AC1) ──────────────────────────────────────────────
// A board change that cannot reach the backend waits here, in order, in
// localStorage (it survives a reload), and is sent when the backend answers.
// Short-lived calls (hold, view_report) are never queued: they only matter now.
const QUEUE_KEY = 'iris.board.queue'
const QUEUE_MAX = 200
const NOT_QUEUED = /\/(hold|view_report)$/
interface Queued { method: string; url: string; body?: unknown; at: number }

function readQueue(): Queued[] {
  try { return JSON.parse(localStorage.getItem(QUEUE_KEY) || '[]') as Queued[] } catch { return [] }
}
function writeQueue(q: Queued[]): void {
  try { localStorage.setItem(QUEUE_KEY, JSON.stringify(q.slice(-QUEUE_MAX))) } catch { /* quota: the oldest are lost, logged below */ }
  if (q.length > QUEUE_MAX) console.warn('[board] offline queue full: dropped %d oldest change(s)', q.length - QUEUE_MAX)
  if (typeof window !== 'undefined') window.dispatchEvent(new CustomEvent('iris:board_queue', { detail: { count: Math.min(q.length, QUEUE_MAX) } }))
}
export const queuedCount = (): number => (typeof window === 'undefined' ? 0 : readQueue().length)

let flushing = false
/** Send the waiting changes in order. Stops at the first network failure; a refused change (4xx) is dropped and logged. */
export async function flushBoardQueue(): Promise<number> {
  if (flushing || typeof window === 'undefined') return 0
  flushing = true
  let sent = 0
  try {
    let q = readQueue()
    while (q.length) {
      const item = q[0]
      let res: Response
      try {
        res = await fetch(item.url, { method: item.method, headers: item.body === undefined ? undefined : { 'Content-Type': 'application/json' },
          body: item.body === undefined ? undefined : JSON.stringify(item.body) })
      } catch {
        break                                                                    // still offline
      }
      if (res.status >= 500) break                                               // the backend is ill: try later
      if (!res.ok) console.warn('[board] a waiting change was refused (%d): %s %s', res.status, item.method, item.url)
      q = q.slice(1)
      writeQueue(q)
      sent++
    }
  } finally {
    flushing = false
  }
  return sent
}

async function call<T>(method: string, url: string, body?: unknown): Promise<T> {
  let res: Response
  try {
    res = await fetch(url, {
      method,
      headers: body === undefined ? undefined : { 'Content-Type': 'application/json' },
      body: body === undefined ? undefined : JSON.stringify(body),
    })
  } catch (err) {
    if (method !== 'GET' && !NOT_QUEUED.test(url) && typeof window !== 'undefined') {
      writeQueue([...readQueue(), { method, url, body, at: Date.now() }])
      throw new BoardApiError(0, 'offline - the change waits and is sent when IRIS answers')
    }
    throw err
  }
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
    layout?: Partial<BoardLayout>; base_version?: number; expected_head?: number; status?: BoardObject['status']; by?: 'user' | 'drag'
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

  comment: (p: string, objectId: string, text: string, anchor?: CommentThread['anchor'], sendNow = false, expectedHead?:number) =>
    call<CommentThread>('POST', `${base(p)}/comments`, { object_id: objectId, text, anchor, send_now: sendNow, expected_head: expectedHead }),
  reply: (p: string, threadId: string, text: string, sendNow = false) =>
    call<CommentThread>('POST', `${base(p)}/comments/${encodeURIComponent(threadId)}/reply`, { text, send_now: sendNow }),
  resolve: (p: string, threadId: string) =>
    call<CommentThread>('POST', `${base(p)}/comments/${encodeURIComponent(threadId)}/resolve`),

  snapshot: (p: string, name = '') => call('POST', `${base(p)}/snapshots`, { name }),
  restoreSnapshot: (p: string, id: string) => call('POST', `${base(p)}/snapshots/${encodeURIComponent(id)}/restore`),
  setViews: (p: string, views: unknown[]) => call('PUT', `${base(p)}/views`, { views }),
  viewerCounts: (p: string, counts: {loads: number; failures: number; load_ms: number}) =>
    fetch(`${base(p)}/viewer_counts`, {method: 'POST', headers: {'Content-Type': 'application/json'},
      body: JSON.stringify(counts), signal: AbortSignal.timeout(5000)}),
  cancelMedia: async (p: string, job: string) => {
    const response = await fetch(`${base(p)}/jobs/${encodeURIComponent(job)}/cancel`,
      {method: 'POST', signal: AbortSignal.timeout(5000)})
    if (!response.ok) throw new Error('Could not cancel this media job. It may already have finished.')
  },
  viewReport: (p: string, report: Record<string, unknown>) => call('POST', `${base(p)}/view_report`, report),
  cadExport: (p: string, id: string, version: number, part: string, format: string) =>
    call<{media:string}>('POST', base(p)+'/objects/'+encodeURIComponent(id)+'/cad_export',
      {base_version: version, part, format}),
  blobUrl: (p: string, sha256: string) => `${base(p)}/blobs/${sha256}`,
  designPreview: async (p:string,id:string,params:{version:number;edits:object;pair?:string[]},signal:AbortSignal)=>{
    const res=await fetch(`${base(p)}/objects/${encodeURIComponent(id)}/design_preview`,{
      method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(params),signal,
    })
    if (!res.ok) throw new Error((await res.json().catch(()=>null))?.error || 'Preview unavailable.')
    if (!res.headers.get('content-type')?.startsWith('image/png')) throw new Error('No preview image received.')
    return {image:await res.blob(),measure:JSON.parse(res.headers.get('X-IRIS-Overlap') || 'null')}
  },
  // A preview is transient. Never replay it through the offline edit queue.
  importPanorama: async (p: string, file: File) => {
    if (!file.name.toLowerCase().endsWith('.hdr') || file.size > 32*1024*1024)
      throw new Error('Choose a .hdr panorama up to 32 MiB.')
    const res = await fetch(`${base(p)}/blobs`, {method:'POST',headers:{'Content-Type':'image/vnd.radiance'},body:file})
    const blob = await res.json()
    if (!res.ok || !/^[a-f0-9]{64}$/.test(blob?.sha256)) throw new Error(blob?.error || 'Could not import this panorama.')
    return 'media:'+blob.sha256
  },
  lightingPreview: async (p: string, id: string, version: number, environment: string, signal: AbortSignal,
                          finish?: {part:string; roughness?:number; clearcoat?:number}, contact?: boolean) => {
    const query = new URLSearchParams({version:String(version),environment})
    if (contact!==undefined) query.set('contact_shading',String(contact))
    if (finish) for (const [field,value] of Object.entries(finish)) query.set(field,String(value))
    const res = await fetch(`${base(p)}/objects/${encodeURIComponent(id)}/lighting_preview?${query}`,
      {method:'POST', signal})
    if (!res.ok) throw new Error((await res.json().catch(()=>null))?.error || 'Lighting preview unavailable.')
    if (res.headers.get('content-type')?.split(';')[0] !== 'image/png') throw new Error('No preview image received.')
    return res.blob()
  },

  ports: (p: string) => call<PortsReport>('GET', `${base(p)}/ports`),
  run: (p: string, name: string) => call<JobInfo>('POST', `${base(p)}/run`, { name }),
  stopJob: (p: string, jobId: string) => call<JobInfo>('POST', `${base(p)}/jobs/${encodeURIComponent(jobId)}/stop`),
  jobLogs: (p: string, jobId: string) => call<{ lines: string[] }>('GET', `${base(p)}/jobs/${encodeURIComponent(jobId)}/logs`),
  preview: (p: string, port: number) => call<{ url: string; port: number }>('GET', `${base(p)}/preview/${port}`),
}

/** "Send now" (REQ-20 AC2): the comment becomes a message in its strand. The page opens the chat, the chat sends it. */
export function sendCommentNow(projectId: string, t: CommentThread): void {
  if (!t.conversation_id || !t.turn_text) throw new Error('The comment is saved. It waits for the next IRIS turn.')
  window.dispatchEvent(new CustomEvent('iris:open_conversation', { detail: {
    conversationId: t.conversation_id, send: { text: t.turn_text, projectId, commentId: t.id } } }))
}
