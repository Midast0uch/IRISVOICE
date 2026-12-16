/**
 * Typed reads of the Memory surface API (backend/api/memory.py). Same style as lib/strands/api.ts: a relative
 * `/api/...` path (the app routes it to the backend), an AbortSignal timeout, JSON in and out. No React, no UI.
 * All of it is read-only: the backend opens data/memory.db read-only and never counts a read as a recall.
 */

/** The memory model the scene draws (the exporter's shape: meta, sessions, events, landmarks, …). */
export type MemoryModel = Record<string, unknown> & { meta?: { source?: string } }

export class MemoryResting extends Error {
  constructor(public readonly status: number, message: string) {
    super(message)
    this.name = "MemoryResting"
  }
}

/** A cold store on the hard disk can take many seconds on the first read; the surface waits for it. */
const SNAPSHOT_TIMEOUT_MS = 180_000
const SNAPSHOT_RETRY_MS = 5_000

export async function fetchMemorySnapshot(opts: { includeEval?: boolean; signal?: AbortSignal } = {}): Promise<MemoryModel> {
  const q = opts.includeEval ? "?include_eval=true" : ""
  const signal = opts.signal
    ? AbortSignal.any([opts.signal, AbortSignal.timeout(SNAPSHOT_TIMEOUT_MS)])
    : AbortSignal.timeout(SNAPSHOT_TIMEOUT_MS)
  // The app's proxy gives up on a request long before a cold first read ends (2026-10-24: "socket hang up" after
  // ~30 s, 500 to the page, while the backend went on and cached the snapshot - the next call took 0.03 s). So a 5xx
  // or a lost connection is asked again until the budget ends; the backend answers from its cache once it is done.
  const deadline = Date.now() + SNAPSHOT_TIMEOUT_MS
  let res: Response | null = null
  for (;;) {
    try {
      res = await fetch(`/api/memory/snapshot${q}`, { signal })
      if (res.ok || res.status < 500) break
    } catch (e) {
      if ((e as Error)?.name === "AbortError" || (e as Error)?.name === "TimeoutError") {
        if (opts.signal?.aborted) throw e
        throw new MemoryResting(0, "IRIS's backend is not answering")
      }
      res = null
    }
    if (Date.now() + SNAPSHOT_RETRY_MS >= deadline) break
    await new Promise<void>((ok, no) => {
      const t = setTimeout(ok, SNAPSHOT_RETRY_MS)
      signal.addEventListener("abort", () => { clearTimeout(t); no(signal.reason) }, { once: true })
    })
  }
  if (!res) throw new MemoryResting(0, "IRIS's backend is not answering")
  if (!res.ok) {
    // Plain words on the surface; the status stays in the console line of MemorySurface.
    const why = res.status === 404 ? "this backend has no memory reader yet - restart it after an update"
      : res.status === 503 ? "the memory store is not open yet"
      : "IRIS's backend is not answering"
    throw new MemoryResting(res.status, why)
  }
  return res.json()
}

/** The Oracle view's record (GET /api/memory/oracle): per consumer its job, state, the bar as a ladder of clauses, its
 * history and calibration curve. Read-only: the view never switches anything. */
export async function fetchOracleView(signal?: AbortSignal): Promise<any[]> {
  const s = signal ? AbortSignal.any([signal, AbortSignal.timeout(20_000)]) : AbortSignal.timeout(20_000)
  const res = await fetch("/api/memory/oracle", { signal: s })
  if (!res.ok) throw new MemoryResting(res.status, "the Oracle's record could not be read")
  const d = await res.json()
  return Array.isArray(d?.consumers) ? d.consumers : []
}

/** The memory-native search (GET /api/memory/search): ranked by the memory's own law; a search is never a recall. */
export async function searchMemory(q: string, signal?: AbortSignal): Promise<any> {
  const s = signal ? AbortSignal.any([signal, AbortSignal.timeout(10_000)]) : AbortSignal.timeout(10_000)
  const res = await fetch(`/api/memory/search?q=${encodeURIComponent(q)}`, { signal: s })
  if (!res.ok) {
    let why = res.status === 404 ? "this backend has no memory search yet - restart it after an update" : "the memory did not answer"
    if (res.status === 400) why = (await res.json().catch(() => null))?.detail || "the memory did not understand that search"
    throw new MemoryResting(res.status, why)
  }
  return res.json()
}

/**
 * A deep link into the memory ("claim:<id>", "strand:<id>", "turn:<conv>:<turn>", "lens:<name>"). The card action
 * `open_memory` carries it as `detail.focus`; the dashboard may not be mounted yet, so the link waits here until the
 * surface's scene is ready, and a surface already on screen hears it at once (the "iris:memory_focus" event).
 */
let pendingFocus: string | null = null
export function requestMemoryFocus(ref: unknown): void {
  if (typeof ref !== "string" || !ref) return
  pendingFocus = ref
  if (typeof window !== "undefined") window.dispatchEvent(new CustomEvent("iris:memory_focus", { detail: ref }))
}
/** The waiting deep link, once: the surface takes it when its scene is ready. */
export function takeMemoryFocus(): string | null {
  const r = pendingFocus
  pendingFocus = null
  return r
}

/**
 * Memory -> chat (MEMORY-UX-PLAN 4.6): open a conversation, at a turn when one is named. The memory surface sends
 * `iris:open_conversation {conversationId, turnId?}`; the page opens the chat wing and leaves the request here, and
 * the chat view takes it once it is mounted (the chat wing may have been closed), or hears "iris:chat_request".
 */
/** A board comment sent now: the chat opens its strand and sends it as a message (workspace-hub REQ-20). */
export type ChatSend = { text: string; projectId: string; commentId: string }
export type ChatRequest = { conversationId?: string; turnId?: string; ref?: { address: string; label: string }; send?: ChatSend }
let pendingChat: ChatRequest | null = null
export function requestChatTurn(r: unknown): void {
  const d = r as Partial<ChatRequest> | null
  // a reference for the composer ("ask IRIS about it": #claim:<id>) needs no conversation: it lands in the open one
  const ref = d?.ref && typeof d.ref.address === "string" && d.ref.address ? { address: d.ref.address, label: String(d.ref.label || d.ref.address) } : undefined
  if (!d || ((typeof d.conversationId !== "string" || !d.conversationId) && !ref)) return
  pendingChat = { conversationId: typeof d.conversationId === "string" && d.conversationId ? d.conversationId : undefined,
    turnId: typeof d.turnId === "string" && d.turnId ? d.turnId : undefined, ...(ref ? { ref } : {}), ...(d.send?.text ? { send: d.send } : {}) }
  if (typeof window !== "undefined") window.dispatchEvent(new CustomEvent("iris:chat_request"))
}
export function takeChatTurn(): ChatRequest | null {
  const r = pendingChat
  pendingChat = null
  return r
}

/**
 * Corrections v1 (SURFACE-BUILD section 5): the backend writes each one as USER evidence and answers with the
 * claim's state before and after; the surface shows only what the backend answered (never optimistic). Undo within
 * 10 minutes. Claims only for now.
 */
export type CorrectionAction = "confirm" | "wrong" | "forget"
export type ClaimState = { tier: string; contradictions: number; absorbed: boolean; evidence_count: number }
export type Correction = { correction_id: string; action: CorrectionAction; target: string; landmark_id: string; before: ClaimState; after: ClaimState; undo_until: number }

async function postJson(path: string, body: unknown): Promise<any> {
  const res = await fetch(path, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body), signal: AbortSignal.timeout(15_000) })
  const data = await res.json().catch(() => null)
  if (!res.ok) throw new MemoryResting(res.status, (data && (data.detail || data.error)) || "the memory did not take the correction")
  return data
}

export function correctMemory(action: CorrectionAction, target: string, reason?: string): Promise<Correction> {
  return postJson("/api/memory/correct", { action, target, ...(reason ? { reason } : {}) })
}

export function undoCorrection(correctionId: string): Promise<{ undone: boolean; landmark_id: string; after: ClaimState }> {
  return postJson("/api/memory/correct/undo", { correction_id: correctionId })
}

/** The Oracle tab (docs/plans/2026-11-30-oracle-tab-design.md): one hour of one job's decisions (epoch seconds). */
export async function fetchOracleDecisions(consumer: string, frm: number, to: number): Promise<any> {
  const q = `consumer=${encodeURIComponent(consumer)}&frm=${frm}&to=${to}`
  const res = await fetch(`/api/memory/oracle/decisions?${q}`, { signal: AbortSignal.timeout(15_000) })
  if (!res.ok) throw new MemoryResting(res.status, "that hour's decisions could not be read")
  return res.json()
}

/** The user's verdict on one Oracle decision: its own cohort, never pooled with eval labels. Undo within 10 minutes. */
export function labelOracleDecision(eventId: string, verdict: "right" | "wrong"): Promise<any> {
  return postJson("/api/memory/oracle/label", { event_id: eventId, verdict })
}
export function undoOracleLabel(eventId: string): Promise<any> {
  return postJson("/api/memory/oracle/label/undo", { event_id: eventId })
}

/** The owner's switch for one job (the server re-checks that it is ready); returns the job's new row. */
export function switchOracleJob(consumer: string, on: boolean): Promise<any> {
  return postJson("/api/memory/oracle/switch", { consumer, on })
}

/** Every turn a claim was given to IRIS (GET /api/memory/claims/<id>/uses): {uses: [{ts, thread, turn, episode, outcome}], total}. */
export async function claimUses(landmarkId: string): Promise<{ uses: Array<{ ts: number; thread: string; turn?: string; episode?: string; outcome?: string | null }>; total: number }> {
  const res = await fetch(`/api/memory/claims/${encodeURIComponent(landmarkId)}/uses?limit=50`, { signal: AbortSignal.timeout(15_000) })
  if (!res.ok) throw new MemoryResting(res.status, "the claim's uses could not be read")
  return res.json()
}

/** A correction on a pin or a strand (same endpoint): pin / unpin / hold / release, forget_learned, purge (confirm = the strand id). */
export function correctTarget(action: string, target: string, extra: Record<string, unknown> = {}): Promise<any> {
  return postJson("/api/memory/correct", { action, target, ...extra })
}

export async function listCorrections(limit = 20): Promise<{ corrections: Array<{ correction_id: string; ts: number; action: CorrectionAction; target: string; landmark_id: string; claim: string; undone: boolean; undo_until: number }> }> {
  const res = await fetch(`/api/memory/corrections?limit=${limit}`, { signal: AbortSignal.timeout(10_000) })
  if (!res.ok) throw new MemoryResting(res.status, "your corrections could not be read")
  return res.json()
}

/** W1: the exact output of one strand step, on click only (GET /api/memory/tool-result). The chat record keeps it
 *  as plain text on this machine; `gone` > 0 means IRIS evicted this conversation's outputs (the card says so). */
export async function fetchToolResult(conversation: string, tool: string, target: string): Promise<{
  rows: Array<{ tool: string; target: string | null; turn: string | null; step: string | null; chars: number; cut: boolean; text: string; more: boolean; ts: number | null }>
  gone: number
  plaintext: boolean
}> {
  const q = new URLSearchParams({ conversation })
  if (tool) q.set("tool", tool)
  if (target) q.set("target", target)
  const res = await fetch(`/api/memory/tool-result?${q.toString()}`, { signal: AbortSignal.timeout(15_000) })
  if (!res.ok) throw new MemoryResting(res.status, "the step's output could not be read")
  return res.json()
}

/** W4: a conversation's full messages for the corridor's transcript (the chat's own read: GET /api/conversations/<id>). */
export async function fetchTranscript(id: string): Promise<{ messages?: Array<{ role: string; text?: string; content?: string; timestamp?: string | number; turn_id?: string }> }> {
  const res = await fetch(`/api/conversations/${encodeURIComponent(id)}`, { signal: AbortSignal.timeout(15_000) })
  if (!res.ok) throw new MemoryResting(res.status, "the conversation could not be read")
  return res.json()
}

/** W4: where a claim was learned and what that turn found (GET /api/memory/claims/<id>/source): the conversation, the
 *  user's question, IRIS's answer and the turn's tool results. status "not_stored" when the source is not kept here. */
export async function fetchClaimSource(id: string): Promise<{
  status: "found" | "not_stored" | "no_turn"; conversation: { id: string; title: string } | null; turn: string | null
  question: string | null; answer: string | null
  steps: Array<{ id: number; tool: string; target: string | null; chars: number; cut: boolean; excerpt: string | null }>
}> {
  const res = await fetch(`/api/memory/claims/${encodeURIComponent(id)}/source`, { signal: AbortSignal.timeout(15_000) })
  if (!res.ok) throw new MemoryResting(res.status, "the claim's source could not be read")
  return res.json()
}

/** W3: one strand's detail (GET /api/memory/strand/<id>) - the corridor reads its `context` series (the context band). */
/** W4: what a claim found, how, how often it held, and every conversation it is connected to. */
export async function fetchClaimStory(id: string): Promise<any> {
  const res = await fetch(`/api/memory/claims/${encodeURIComponent(id)}/story`, { signal: AbortSignal.timeout(20_000) })
  if (!res.ok) throw new Error(`story ${res.status}`)
  return res.json()
}

/** W4: one conversation in the snapshot's shapes, so any conversation a claim names can be opened. */
export async function fetchThreadModel(id: string): Promise<any> {
  const res = await fetch(`/api/memory/thread-model/${encodeURIComponent(id)}`, { signal: AbortSignal.timeout(20_000) })
  if (!res.ok) throw new Error(`thread-model ${res.status}`)
  return res.json()
}

export async function fetchStrand(id: string): Promise<any> {
  const res = await fetch(`/api/memory/strand/${encodeURIComponent(id)}`, { signal: AbortSignal.timeout(20_000) })
  if (!res.ok) throw new MemoryResting(res.status, "the strand could not be read")
  return res.json()
}
