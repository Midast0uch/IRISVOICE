'use client'

/**
 * A plate: one board object on the field (concept v2 "Every plate is a small
 * wing", REQ-17). The plate only SHOWS the object; its state lives in the board
 * service (design.md "Plates": a TV showing a channel).
 *
 * Every part carries data-hit so the gesture router (input.ts) can decide who
 * owns a pointer-down: header = move, corner = resize, body = field or module,
 * controls = the control itself.
 */
import React, { memo, useEffect, useState } from 'react'
import type { BoardObject, BoardVersion, CommentThread } from '@/lib/workspace/boardApi'
import { boardApi } from '@/lib/workspace/boardApi'
import ui from './Drawing.module.css'
import { Drawing } from './Drawing'
import { useBoardStore } from '@/stores/boardStore'
import type { ZoomLevel } from './camera'

export const GLYPH: Record<string, string> = {
  code: '‹/›', diff: '±', file: '▤', document: '¶', data: '▦', note: '✎', task: '●', pdf: '▣',
  frame: '▢', cad: '◇', model3d: '◈', animation: '∿', diagram: '⌘', image: '▨', video: '▶',
  audio: '♪', page: '◱', terminal: '›_',
}

export type PlateAction = 'fold' | 'fill' | 'window' | 'more' | 'dock' | 'park' | 'retry'
const DEFAULT_CONTROLS: PlateAction[] = ['fold', 'fill', 'window', 'more']

export function statusOf(o: BoardObject): '' | 'work' | 'review' | 'done' | 'fail' {
  switch (o.status) {
    case 'in_progress': return 'work'
    case 'review': return 'review'
    case 'learned': return 'done'
    case 'missing': return 'fail'
    default: return o.kind === 'diff' ? 'review' : ''
  }
}

export const taskStatus = {
  backlog: 'Queued', in_progress: 'In progress', review: 'Needs review',
  learned: 'Completed', missing: 'Failed check', superseded: 'Replaced',
}

// Keep the original brief in the version. Only condense its presentation.
function taskSummary(text: string): string {
  const raw = text.trim()
  if (raw.startsWith("{") || raw.startsWith("[")) {
    try {
      const value = JSON.parse(raw)
      const label = [value?.goal, value?.title, value?.description, value?.summary, value?.message]
        .find((v) => typeof v === 'string' && v.trim())
      return label ? taskSummary(label.slice(0, 256)) : 'Task details'
    } catch {
      if (raw.startsWith('{') || raw.startsWith('[{')) return 'Task details'
    }
  }
  const line = raw.split(/\n|(?<=[.!?])\s+/, 1)[0].trim()
  return line.length > 110 ? line.slice(0, 109).replace(/\s+\S*$/, '') + '…' : line
}

export function plateTitle(o: BoardObject): string {
  return o.kind === 'task' ? taskSummary(o.title) || 'Task' : o.title
}

/** The head version body, read lazily and cached in the mirror (REQ-2 AC5: light at rest). */
export function useHead(projectId: string, o: BoardObject): { head: BoardVersion | null | undefined; error: string | null; retry: () => void } {
  const head = useBoardStore((s) => s.boards[projectId]?.heads[o.id])
  const [error, setError] = useState<string | null>(null)
  const [tick, setTick] = useState(0)
  useEffect(() => {
    if (o.kind !== 'image' || !head?.blob || head.body !== undefined ||
        head.blob.mime !== 'text/plain; charset=utf-8') return
    const ctrl = new AbortController()
    fetch(boardApi.blobUrl(projectId, head.blob.sha256), { signal:ctrl.signal })
      .then(r => {
        if (!r.ok) throw Error('Drawing could not be loaded')
        return r.text()
      })
      .then(body => {
        const store = useBoardStore.getState()
        if (!ctrl.signal.aborted && store.boards[projectId]?.heads[o.id]?.n === head.n) {
          store.setHead(projectId,{...head,body})
          setError(null)
        }
      })
      .catch(e => { if (!ctrl.signal.aborted) setError(e.message) })
    return () => ctrl.abort()
  }, [head,o.id,o.kind,projectId,tick])
  useEffect(() => {
    if (head !== undefined || o.head_version < 1) return
    let live = true
    boardApi.versions(projectId, o.id)
      .then(({ versions }) => {
        if (!live) return
        const v = versions.find((x) => x.n === o.head_version) ?? versions[versions.length - 1]
        if (v) useBoardStore.getState().setHead(projectId, v)
        setError(null)
      })
      .catch((e: Error) => live && setError(e.message || 'could not read this object'))
    return () => { live = false }
  }, [projectId, o.id, o.head_version, head, tick])
  return { head, error, retry: () => setTick((t) => t + 1) }
}

function Lines({ text, numbered, max = 60 }: { text: string; numbered: boolean; max?: number }) {
  const lines = text.split('\n').slice(0, max)
  return (
    <pre className="ifr-code">
      {lines.map((l, i) => {
        const cls = l.startsWith('+') ? 'a' : l.startsWith('-') ? 'd' : undefined
        return <div key={i} className={cls}>{numbered && <span className="ln">{i + 1}</span>}{l || ' '}</div>
      })}
    </pre>
  )
}

function diffText(head: BoardVersion): string {
  if (head.body && head.body.trim().startsWith('[')) {
    try {
      const edits = JSON.parse(head.body) as { path?: string; old?: string; new?: string; diff?: string }[]
      return edits.map((e) => e.diff ?? [`# ${e.path ?? ''}`, ...(e.old ?? '').split('\n').map((l) => `- ${l}`),
        ...(e.new ?? '').split('\n').map((l) => `+ ${l}`)].join('\n')).join('\n')
    } catch { /* plain text below */ }
  }
  return head.body ?? ''
}

/** A sandboxed page (REQ-3 AC5, C6): no same-origin, no network, scripts only. */
function PageFrame({ html, live }: { html: string; live: boolean }) {
  // Inactive plates can show their authored layout without executing the page.
  // Parse in an inert template so refresh directives never enter the preview.
  const preview = React.useMemo(() => {
    if (live || !html || typeof document === 'undefined') return ''
    const template = document.createElement('template')
    template.innerHTML = html
    template.content.querySelectorAll('script,meta,base,link,iframe,object,embed,title').forEach(el => el.remove())
    // A script-only canvas has no static drawing. Keep the run affordance.
    const markup = template.innerHTML
    template.content.querySelectorAll('style').forEach(el => el.remove())
    return template.content.textContent?.trim() || template.content.querySelector('img,svg') ? markup : ''
  }, [html, live])
  if (!live) {
    if (!preview) return <div className="ifr-text">Interactive page · Step inside to run it</div>
    return <iframe key="preview" title="Page preview" sandbox="" loading="lazy" tabIndex={-1}
      srcDoc={`<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; img-src data:"><style>*{animation:none!important;transition:none!important}</style>${preview}`}
      style={{ width: '100%', height: '100%', minHeight: 160, border: 0, borderRadius: 9, pointerEvents: 'none' }} />
  }
  const csp = `<meta http-equiv="Content-Security-Policy" content="default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; img-src data: blob:">`
  return (
    <iframe title="page" sandbox="allow-scripts" srcDoc={csp + html}
      style={{ width: '100%', height: '100%', minHeight: 160, border: 0, borderRadius: 9, background: '#fff' }} />
  )
}

type CodeBinding = { code_plate?: string; code_version?: number }

function SourceRevision({ projectId, binding }: { projectId: string; binding: CodeBinding }) {
  const source = useBoardStore(s => s.boards[projectId]?.objects[binding.code_plate ?? ''])
  if (!binding.code_plate) return null
  const available = source?.kind === 'code' && !source.removed_at
  const current = available && source.head_version === binding.code_version
  return <span style={{ color: current ? 'inherit' : '#ffce88' }}>
    {available ? source.title : 'Source unavailable'} · used v{binding.code_version ?? '?'}
    {available && !current && <> · current v{source.head_version}</>}
  </span>
}

type ReelItem = { clip: string; in?: number; out: number; caption?: { headline?: string }; voice?: string; graphic_source?: CodeBinding }

/** A video plate's edit program (IRIS Reel, D14) as a timeline: one bar per item. */
function ReelProgram({ body, projectId }: { body: string; projectId: string }) {
  let prog: { reel?: number; items?: ReelItem[]; overlays?: ReelItem[]; transition?: { kind?: string }; music?: { src?: string } | null } | null = null
  try { prog = JSON.parse(body) } catch { prog = null }
  if (!prog || prog.reel !== 1) return <div className="ifr-text">{body || 'No video file yet.'}</div>
  const items = prog.items ?? []
  const lens = items.map((it) => Math.max(0.1, it.out - (it.in ?? 0)))
  const total = lens.reduce((a, b) => a + b, 0)
  if (!items.length) return <div className="ifr-text" style={{ opacity: 0.7 }}>An empty edit program. IRIS adds clips to it.</div>
  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
      <div className="ifr-kv"><span>items</span><b>{items.length}</b><span>length</span><b>{total.toFixed(1)} s</b>
        <span>cut</span><b>{prog.transition?.kind || 'cuts'}</b><span>music</span><b>{prog.music?.src ? 'yes' : 'no'}</b></div>
      <div style={{ display: 'flex', gap: 2, height: 30 }}>
        {items.map((it, i) => (
          <div key={i} title={it.caption?.headline || it.clip} style={{ flex: lens[i], minWidth: 4, borderRadius: 4,
            background: it.voice ? 'color-mix(in oklab, var(--b1) 55%, var(--ink-3))' : 'var(--ink-4)', border: '1px solid var(--hair-2)' }} />
        ))}
      </div>
      <div className="ifr-text" style={{ fontSize: 11.5, opacity: 0.8 }}>
        {items.slice(0, 12).map((it, i) => <div key={i}>{i + 1}. {it.caption?.headline}
          {it.graphic_source?.code_plate
            ? <>{it.caption?.headline && ' · '}<SourceRevision projectId={projectId} binding={it.graphic_source} /></>
            : !it.caption?.headline && it.clip.slice(0, 18)}
          {' · '}{lens[i].toFixed(1)} s{it.voice ? ' · voice' : ''}</div>)}
        {Array.isArray(prog.overlays) && prog.overlays.slice(0, 12).map((it, i) => it.graphic_source?.code_plate &&
          <div key={i}>Overlay {i + 1} · <SourceRevision projectId={projectId} binding={it.graphic_source} /></div>)}
      </div>
    </div>
  )
}

type DesignLayer = { id?: string; type?: string; text?: string; name?: string; blend?: string; hidden?: boolean; opacity?: number; output_sha?: string }

/** True for an image plate's design program. B22 (2026-12-09): the test was a string prefix
 *  ('{"image"'); the program is written pretty-printed, so it fell through to the code view
 *  and the film showed JSON where the picture should be. The shape is read, not the spacing. */
export function isDesignProgram(body: string): boolean {
  if (!body.trimStart().startsWith('{')) return false
  try {
    const p = JSON.parse(body)
    return !!p && typeof p === 'object' && !Array.isArray(p) && Array.isArray(p.layers) && 'w' in p
  } catch { return false }
}

/** The picture an image plate made: its linked "(render)" plate (image_export), when that
 *  plate is on the board. A plate shows the thing; the layer list is its caption. */
function RenderPicture({ projectId, renderId, title, version }: { projectId: string; renderId: string; title: string; version: number }) {
  const ro = useBoardStore((s) => s.boards[projectId]?.objects[renderId])
  const { head } = useHead(projectId, ro ?? { id: renderId, head_version: 0 } as BoardObject)
  if (!ro || !head?.blob) return null
  if (head.meta?.from_version && head.meta.from_version !== version) return <div>Preview out of date · export this revision</div>
  return <img alt={title} src={boardApi.blobUrl(projectId, head.blob.sha256)}
    style={{ display: 'block', width: '100%', maxHeight: '100%', objectFit: 'contain', borderRadius: 8 }} />
}

/** An image plate's design program (T8.2): its picture and the layer stack, top layer first. */
function DesignProgram({ body, projectId, o }: { body: string; projectId: string; o: BoardObject }) {
  const [solo, setSolo] = useState('')
  let prog: (CodeBinding & { w?: number; h?: number; layers?: DesignLayer[]; time?:number }) | null = null
  try { prog = JSON.parse(body) } catch { prog = null }
  if (!prog) return <div className="ifr-text">{body}</div>
  const layers = [...(prog.layers ?? [])].reverse()
  const outputs = layers.filter(l => /^[a-f0-9]{64}$/.test(l.output_sha || ''))
  const selected = outputs.find(l => l.id === solo)
  const renderId = (o.links ?? []).find((l) => l.kind === 'produced' && l.to.endsWith('-render'))?.to
  return <div className={ui.studio} data-hit="plate-control">
    <div className={ui.tools}>
      <strong>{prog.w} × {prog.h}</strong>
      {outputs.length > 0 && <>
        <i/><SourceRevision projectId={projectId} binding={prog} />
        {prog.time != null && <output className={ui.push}>{prog.time} s</output>}
      </>}
    </div>
    <div className={ui.work}>
      <div className={ui.main}>
        <div className={ui.preview}>
          {selected?.output_sha ? <img src={boardApi.blobUrl(projectId,selected.output_sha)} alt={selected.name} />
            : renderId ? <RenderPicture projectId={projectId} renderId={renderId} title={o.title} version={o.head_version} />
            : <span>Export this design to preview the composite.</span>}
        </div>
        <div className={ui.bar}>{selected ? 'Source layer · '+selected.name+' · before edits' : 'Composite · v'+o.head_version}</div>
      </div>
      <aside className={ui.inspector}>
        <div className={ui.bar}><strong>Layers</strong>{layers.length}
          {outputs.length>0 && <button className={ui.push} aria-pressed={!selected} onClick={() => setSolo('')}>Composite</button>}
        </div>
        <div className={ui.list}>
          {layers.map((l,i) => {
            const source = l.id && /^[a-f0-9]{64}$/.test(l.output_sha || '')
            const label = l.name || l.text || l.id || l.type
            const detail = [l.type,l.hidden && 'hidden',l.opacity!=null && Math.round(l.opacity*100)+'%',l.blend].filter(Boolean).join(' · ')
            return <div key={l.id || i} className={ui.row} data-active={selected===l}>
              {source ? <button aria-pressed={selected===l} title={'Isolate '+label} onClick={() => setSolo(selected===l?'':l.id!)}>
                <img loading="lazy" src={boardApi.blobUrl(projectId,l.output_sha!)} alt=""/>
                <span>{label}<small>{detail}</small></span>
              </button> : <span title={l.id}>{label}<small>{detail}</small></span>}
            </div>
          })}
        </div>
      </aside>
    </div>
  </div>
}

function Body({ projectId, o, inside, pageLive }: { projectId: string; o: BoardObject; inside: boolean; pageLive: boolean }) {
  const { head, error, retry } = useHead(projectId, o)
  if (error) {
    return <div className="ifr-err">Could not read this object: {error}<button data-hit="plate-control" onClick={retry}>Retry</button></div>
  }
  if (head === undefined && o.head_version > 0) {
    return <div className="ifr-progress" aria-label="loading"><i /></div>      // REQ-21 AC3: progress on the plate
  }
  const body = head?.body ?? ''
  switch (o.kind) {
    case 'code':
    case 'file':
    case 'data':
    case 'terminal':
      return <Lines text={body} numbered={o.kind === 'code'} max={inside ? 2000 : 40} />
    case 'diff':
      return head ? <Lines text={diffText(head)} numbered={false} max={inside ? 2000 : 24} /> : null
    case 'note':
      return <div className="ifr-voice">{body}</div>
    case 'document':
    case 'pdf':
      return <div className="ifr-text">{inside ? body : body.slice(0, 1200)}</div>
    case 'image':
    case 'diagram':
      if (isDesignProgram(body)) return <DesignProgram body={body} projectId={projectId} o={o} />
      if (body.trimStart().startsWith('<svg') && body.includes('data-layer=')) return <Drawing projectId={projectId} o={o} body={body} />
      if (head?.blob) return <img alt={o.title} src={boardApi.blobUrl(projectId, head.blob.sha256)} style={{ maxWidth: '100%', borderRadius: 8 }} />
      if (body.startsWith('data:image/')) return <img alt={o.title} src={body} style={{ maxWidth: '100%', borderRadius: 8 }} />
      // an SVG body draws as a picture (an <img> runs no script: safe without the sandbox frame)
      if (body.trimStart().startsWith('<svg')) return <img alt={o.title} src={`data:image/svg+xml;charset=utf-8,${encodeURIComponent(body)}`} style={{ maxWidth: '100%', borderRadius: 8 }} />
      return <Lines text={body} numbered={false} max={inside ? 2000 : 40} />
    case 'video':
      // T5.1 first slice: the player (seek works: the blob route answers Range requests)
      if (head?.blob) return (
        <video data-hit="plate-control" controls preload="metadata" playsInline src={boardApi.blobUrl(projectId, head.blob.sha256)}
          style={{ width: '100%', maxHeight: '100%', borderRadius: 8, background: '#000' }} />
      )
      return <ReelProgram body={body} projectId={projectId} />
    case 'audio':
      if (head?.blob) return <audio data-hit="plate-control" controls preload="metadata" src={boardApi.blobUrl(projectId, head.blob.sha256)} style={{ width: '100%' }} />
      return <div className="ifr-text">{body || 'No audio file yet.'}</div>
    case 'page':
      // On the stage (a film) a page also runs when the camera is close to it or it is selected:
      // B22 filmed "Open it - and it runs" over an empty page plate. Bounded: never at the far level.
      return <PageFrame html={body} live={pageLive} />
    case 'task': {
      const brief = body || o.title
      const goal = taskSummary(brief) || plateTitle(o)
      const reason = o.status === 'review' || o.status === 'missing' ? head?.meta?.reason : null
      const issue = typeof reason === 'string' ? reason.trim() : ''
      return <div className="ifr-text" style={{ overflowWrap: 'anywhere' }}>
        <strong>{goal === 'Task details' ? plateTitle(o) : goal}</strong>
        {issue && <div>{taskSummary(issue)}</div>}
        {(brief !== goal || issue) && <details data-hit="plate-control" style={{ marginTop: 6 }}>
          <summary style={{ cursor: 'pointer' }}>Task details</summary>
          <div style={{ whiteSpace: 'pre-wrap' }}>{brief}</div>
          {issue && issue !== taskSummary(issue) && <div>{issue}</div>}
        </details>}
      </div>
    }
    default:
      // REQ-2 edge case: a kind whose module is not installed shows its raw data.
      return (
        <div>
          <div className="ifr-kv"><span>kind</span><b>{o.kind}</b><span>version</span><b>v{o.head_version}</b></div>
          <div className="ifr-text" style={{ marginTop: 8, opacity: 0.75 }}>The {o.kind} editor is not installed yet; this shows the raw data.</div>
          {body && <div className="ifr-text" style={{ marginTop: 6 }}>{body.slice(0, 600)}</div>}
        </div>
      )
  }
}

export interface PlateProps {
  projectId: string
  o: BoardObject
  level: ZoomLevel
  selected: boolean
  inside: boolean
  dragging: boolean
  held: boolean
  dim: boolean
  unseen: boolean
  working: boolean
  threads: CommentThread[]
  glide: boolean
  onAction: (id: string, a: PlateAction, e: React.MouseEvent) => void
  onOpenThread: (threadId: string) => void
  /** Which header controls to show; an own window shows only "bring back". */
  controls?: PlateAction[]
  /** The stage: a page plate runs when the camera is close to it (see Body, case 'page'). */
  livePages?: boolean
}

export const Plate = memo(function Plate(p: PlateProps) {
  const { o } = p
  const title = plateTitle(o)
  const ctl = p.controls ?? DEFAULT_CONTROLS
  const st = statusOf(o)
  const folded = o.layout.folded
  const ghost = !!o.layout.window
  const by = o.source?.by === 'agent' ? `IRIS · v${o.head_version}` : o.source?.by === 'drag' ? 'from chat' : 'you'
  const openThreads = p.threads.filter((t) => t.state !== 'resolved')
  const count = openThreads.length ? `${openThreads.length} thread${openThreads.length > 1 ? 's' : ''}` : `v${o.head_version}`
  const cls = ['ifr-plate', p.selected && 'sel', p.inside && 'inside', p.dragging && 'dragging', p.held && 'held',
    folded && 'folded', ghost && 'ghost', p.dim && 'dim', p.working && 'working', p.glide && 'glide',
    o.source?.by === 'agent' && 'agent-edge'].filter(Boolean).join(' ')
  const style: React.CSSProperties = { left: o.layout.x, top: o.layout.y, width: folded ? undefined : o.layout.w,
    height: folded ? undefined : o.layout.h }
  const btn = (a: PlateAction, label: string, title: string) => (
    <button data-hit="plate-control" aria-label={title} title={title}
      onClick={(e) => { e.stopPropagation(); p.onAction(o.id, a, e) }}>{label}</button>
  )
  return (
    <article className={cls} style={style} data-plate={o.id} data-st={st} tabIndex={0}
      aria-label={`${o.kind}: ${title}${p.unseen ? ', changed since you looked' : ''}`}
      aria-selected={p.selected}>
      <div className="ifr-pedge" aria-hidden><i /><b /><i /></div>
      <div className="ifr-ph" data-hit="plate-header">
        <span className="g" aria-hidden>{GLYPH[o.kind] ?? '▢'}</span>
        <span className="kd">{o.kind}</span>
        <span className="ti" title={title}>{o.kind === 'task' && !folded ? taskStatus[o.status ?? 'backlog'] : title}</span>
        {p.unseen && <span className="ifr-amb" title="Changed since you looked" />}
        {folded && <span className="ifr-cnt">{count}</span>}
        <span className="by">{by}</span>
        <span className="ifr-ctl">
          {ctl.includes('fold') && btn('fold', folded ? '▸' : '▾', folded ? 'Unfold (F)' : 'Fold (F)')}
          {ctl.includes('fill') && !folded && btn('fill', '⤢', 'Fill the hub (M)')}
          {ctl.includes('window') && btn('window', '↗', 'Own window (W)')}
          {ctl.includes('dock') && btn('dock', '⇲', 'Bring back to the board')}
          {ctl.includes('more') && btn('more', '◉', 'More (Space)')}
        </span>
      </div>
      {!folded && (
        <div className="ifr-pb" data-hit="plate-body">
          {p.level !== 'far' && <Body projectId={p.projectId} o={o} inside={p.inside}
            pageLive={p.inside || (!!p.livePages && (p.selected || p.level === 'near'))} />}
          {openThreads.map((t, i) => (
            <span key={t.id} className="ifr-ap" data-hit="plate-control" data-state={t.state} role="button" tabIndex={0}
              aria-label={`Comment thread: ${t.messages[0]?.text.slice(0, 40) ?? ''}`}
              style={t.anchor.type === 'line' && typeof t.anchor.value === 'number'
                ? { left: 4, top: Math.max(0, (t.anchor.value - 1) * 19.5 - 2) }
                : { right: 8, top: 4 + i * 20 }}
              onClick={(e) => { e.stopPropagation(); p.onOpenThread(t.id) }}
              onKeyDown={(e) => { if (e.key === 'Enter') p.onOpenThread(t.id) }} />
          ))}
        </div>
      )}
      {!folded && <span className="ifr-rz" data-hit="plate-resize" aria-hidden />}
      <div className="ifr-farlab" aria-hidden>{title}<small>{o.kind === 'task' ? taskStatus[o.status ?? 'backlog'] : o.kind} · v{o.head_version}</small></div>
      {ghost && (
        <div className="ifr-ghostmsg">in its own window
          <button data-hit="plate-control" onClick={(e) => { e.stopPropagation(); p.onAction(o.id, 'dock', e) }}>bring back</button>
        </div>
      )}
    </article>
  )
})
