'use client'

/**
 * The Keel (D17, REQ-18): the board's fixed backbone, outside the camera.
 * Sections, in this order: Waits for you, Plan, Dock, Live, Views, Filter.
 * Plain picture: a ship's keel - the field moves and zooms; the Keel does not.
 * It answers: what waits for me, what is IRIS doing, where are my things, how do
 * I get back to a view.
 */
import React, { useEffect, useMemo, useState } from 'react'
import { useBoardStore } from '@/stores/boardStore'
import { boardApi, type BoardObject, type BoardProject, type CommentThread, type PortsReport } from '@/lib/workspace/boardApi'
import type { FieldFilter } from './field/Field'
import { GLYPH, plateTitle, taskStatus } from './field/Plate'

type SectionId = 'waits' | 'plan' | 'dock' | 'live' | 'views' | 'filter'
const ORDER: { id: SectionId; label: string; icon: string }[] = [
  { id: 'waits', label: 'Waits for you', icon: '◐' },
  { id: 'plan', label: 'Plan', icon: '⋮' },
  { id: 'dock', label: 'Dock', icon: '⇲' },
  { id: 'live', label: 'Live', icon: '◎' },
  { id: 'views', label: 'Views', icon: '◷' },
  { id: 'filter', label: 'Filter', icon: '⌕' },
]

export interface WaitEntry { id: string; objectId: string; text: string; why: string; at: number }

/** REQ-18 AC3: everything that needs the user, newest first (derived; no new store). */
export function waitsFor(objects: BoardObject[], comments: CommentThread[]): WaitEntry[] {
  const out: WaitEntry[] = []
  for (const o of objects) {
    if (o.layout.parked && o.status !== 'review') continue
    if (o.kind === 'diff' && o.status !== 'learned') out.push({ id: `d:${o.id}`, objectId: o.id, text: plateTitle(o), why: 'diff to keep or undo', at: o.updated_at })
    else if (o.status === 'review') out.push({ id: `r:${o.id}`, objectId: o.id, text: plateTitle(o), why: 'review', at: o.updated_at })
    else if (o.status === 'missing') out.push({ id: `f:${o.id}`, objectId: o.id, text: plateTitle(o), why: 'failed check', at: o.updated_at })
  }
  for (const t of comments) {
    if (t.state === 'answered') {
      const last = t.messages[t.messages.length - 1]
      out.push({ id: `c:${t.id}`, objectId: t.object_id, text: last?.text.slice(0, 60) ?? 'reply', why: 'IRIS replied', at: last?.at ?? 0 })
    }
  }
  return out.sort((a, b) => b.at - a.at)
}

interface Props {
  projects: BoardProject[]
  projectId: string
  onProject: (id: string) => void
  onConnect: () => void
  objects: BoardObject[]
  comments: CommentThread[]
  snapshots: { id: string; name: string; at: number }[]
  filter: FieldFilter
  onLivePorts?: (v?: {project: string; ports: number[]}) => void
  onFilter: (f: FieldFilter) => void
  onReveal: (objectId: string) => void
  onUnpark: (o: BoardObject) => void
  onFocusWindow: (o: BoardObject) => void
  onFit: () => void
  onError: (m: string) => void
  strip: boolean
  onStrip: (v: boolean) => void
}

export function Keel(p: Props) {
  const [open, setOpen] = useState<Record<SectionId, boolean>>({ waits: true, plan: true, dock: true, live: false, views: false, filter: false })
  const project = p.projects.find((x) => x.id === p.projectId)
  const turn=useBoardStore(s=>s.liveBoardTurn?.projectId===p.projectId?s.liveBoardTurn:undefined)
  const pending=turn?.prompts.length??0
  const working=turn && p.objects.find(o=>o.id===turn.objectId || (!turn.objectId && o.source.turn_id===turn.turnId))
  const waits = useMemo(() => waitsFor(p.objects, p.comments), [p.objects, p.comments])
  const tasks = useMemo(() => p.objects.filter((o) => o.kind === 'task' && o.status !== 'superseded')
    .sort((a, b) => a.created_at - b.created_at), [p.objects])
  const parked = p.objects.filter((o) => o.layout.parked || o.layout.window)
  const [ports, setPorts] = useState<PortsReport | null>(null)
  const [portsErr, setPortsErr] = useState<string | null>(null)

  // Live: read while the section is open, every 10 s (bounded; never on the answer path)
  useEffect(() => {
    setPorts(null)
    setPortsErr(null)
    p.onLivePorts?.()
    if (!open.live || !project?.path) return
    let live = true
    const load = () => boardApi.ports(p.projectId).then((r) => { if (live) {
      setPorts(r)
      setPortsErr(null)
      p.onLivePorts?.({project: p.projectId, ports: r.map.ports.filter(x => x.listening).slice(0, 16).map(x => x.port)})
    } })
      .catch((e: Error) => { if (live) { setPorts(null); p.onLivePorts?.(); setPortsErr(e.message) } })
    void load()
    const t = setInterval(load, 10000)
    return () => { live = false; clearInterval(t) }
  }, [open.live, p.projectId, project?.path])

  const counts: Record<SectionId, number | string> = {
    waits: waits.length+pending, plan: tasks.length ? `${tasks.filter((t) => t.status === 'learned').length}/${tasks.length}` : '',
    dock: parked.length, live: ports ? ports.map.ports.filter((x) => x.listening).length : '',
    views: p.snapshots.length, filter: '',
  }
  const filtered = p.filter.kinds.size > 0 || p.filter.by !== 'all' || p.filter.status !== 'all'

  if (p.strip) {
    return (
      <nav className="ifr-keel strip" aria-label="Keel" data-keel tabIndex={-1}>
        <button className="ifr-hicon" aria-label="Open the Keel" onClick={() => p.onStrip(false)} style={{ margin: '8px auto' }}>»</button>
        {ORDER.map((s) => (
          <button key={s.id} className="ifr-hicon" title={`${s.label}${counts[s.id] !== '' ? ` · ${counts[s.id]}` : ''}`}
            aria-label={s.label} onClick={() => { p.onStrip(false); setOpen((o) => ({ ...o, [s.id]: true })) }}
            style={{ display: 'flex', flexDirection: 'column', alignItems: 'center', gap: 2, padding: '8px 0' }} {...(s.id === 'dock' ? { 'data-dock': true } : {})}>
            <span>{s.icon}</span><small style={{ fontSize: 9 }}>{counts[s.id]}</small>
          </button>
        ))}
      </nav>
    )
  }

  const section = (id: SectionId, body: React.ReactNode, extra?: Record<string, unknown>) => {
    const meta = ORDER.find((s) => s.id === id)!
    if (id === 'waits' && waits.length+pending === 0) return null                     // hidden when empty (AC3)
    return (
      <div className="ifr-ksec" key={id} {...extra}>
        <button aria-expanded={open[id]} onClick={() => setOpen((o) => ({ ...o, [id]: !o[id] }))}>
          <span aria-hidden>{open[id] ? '▾' : '▸'}</span>{meta.label}<span className="n">{counts[id]}</span>
        </button>
        {open[id] && body}
      </div>
    )
  }

  return (
    <nav className="ifr-keel" aria-label="Keel" data-keel tabIndex={-1}>
      <div style={{ display: 'flex', alignItems: 'center', gap: 6, padding: '10px 12px', borderBottom: '1px solid var(--hair)' }}>
        <select aria-label="Project" value={p.projectId} onChange={(e) => (e.target.value === '__connect' ? p.onConnect() : p.onProject(e.target.value))}
          style={{ flex: 1, minWidth: 0, background: 'var(--ink-2)', color: 'var(--fg)', border: '1px solid var(--hair-2)', borderRadius: 8, padding: '4px 6px', font: '500 12.5px var(--sans)' }}>
          {p.projects.map((x) => <option key={x.id} value={x.id} disabled={!x.online}>{x.name}{x.online ? '' : ` (offline: ${x.offline_reason})`}</option>)}
          <option value="__connect">+ connect a folder…</option>
        </select>
        <button className="ifr-hicon" aria-label="Fold the Keel to icons" title="Fold the Keel" onClick={() => p.onStrip(true)}>«</button>
      </div>
      {turn && <div className="ifr-kempty" role="status">
        {pending?'Waiting for you':working?'Working on '+plateTitle(working):'Thinking'}
        <button type="button" className="ifr-hbtn" onClick={turn.stop}>Stop IRIS</button>
      </div>}
      {section('waits', (
        <>{turn?.prompts}<ul>{waits.map((w) => (
          <li key={w.id}><button className="ifr-kitem" onClick={() => p.onReveal(w.objectId)}>
            <span className="ifr-bead" data-s="review" aria-hidden /><span><b style={{ fontWeight: 500 }}>{w.text}</b><small>{w.why}</small></span>
          </button></li>
        ))}</ul></>
      ))}
      {section('plan', tasks.length ? (
        <>
          <div className="ifr-kempty" style={{ fontStyle: 'normal' }}>
            {(tasks[0] && String((tasks[0].source as Record<string, unknown>)?.plan_title ?? '')) || 'Plan'} ·{' '}
            {tasks.filter((t) => t.status === 'learned').length} of {tasks.length} · {tasks.filter((t) => t.status === 'in_progress').length} running
          </div>
          <ul>{tasks.map((t) => (
            <li key={t.id}><button className="ifr-kitem" onClick={() => p.onReveal(t.id)}>
              <span className="ifr-bead" data-s={t.status ?? 'backlog'} aria-hidden />
              <span><b style={{ fontWeight: 500 }}>{plateTitle(t)}</b><small>{taskStatus[t.status ?? 'backlog']}</small></span>
            </button></li>
          ))}</ul>
        </>
      ) : <div className="ifr-kempty">No plan yet — ask IRIS in the chat.</div>)}
      {section('dock', parked.length ? (
        <ul>{parked.map((o) => (
          <li key={o.id}><button className="ifr-kitem" onClick={() => (o.layout.window ? p.onFocusWindow(o) : p.onUnpark(o))}
            title={pending>0 && working?.id===o.id ? 'Waiting for you' : o.layout.window ? 'In its own window: focus it' : 'Put it back on the field'}>
            <span style={{ color: 'var(--b1)', fontFamily: 'var(--mono)' }}>{GLYPH[o.kind] ?? '▢'}</span>
            <span><b style={{ fontWeight: 500 }}>{o.title}</b><small>{pending>0 && working?.id===o.id ? 'Waiting for you' : o.layout.window ? '↗ own window' : 'parked'}</small></span>
          </button></li>
        ))}</ul>
      ) : <div className="ifr-kempty">Drag a plate here, or press P, to park it.</div>, { 'data-dock': true })}
      {section('live', !project?.path ? <div className="ifr-kempty">This board has no project folder.</div>
        : portsErr ? <div className="ifr-err" style={{ padding: '4px 12px' }}>{portsErr}</div>
        : !ports ? <div className="ifr-progress" style={{ position: 'relative', margin: '6px 12px' }}><i /></div>
        : (
          <ul>
            {ports.map.ports.map((x) => (
              <li key={x.port} className="ifr-kitem" style={{ cursor: 'default' }}>
                <span className="ifr-bead" data-s={x.answering ? 'in_progress' : x.listening ? 'review' : 'backlog'} aria-hidden />
                <span><b style={{ fontWeight: 500 }}>{x.role} :{x.port}</b><small>{x.answering ? 'answering' : x.listening ? 'listening' : x.held_by ? `in use by ${x.held_by}` : 'stopped'}</small></span>
              </li>
            ))}
            {ports.run_commands.map((c) => {
              const job = ports.jobs.find((j) => j.name === c.name && j.running)
              return (
                <li key={c.name}><button className="ifr-kitem" onClick={() => (job ? boardApi.stopJob(p.projectId, job.id) : boardApi.run(p.projectId, c.name))
                  .then(() => boardApi.ports(p.projectId).then(setPorts)).catch((e: Error) => p.onError(e.message))}>
                  <span aria-hidden>{job ? '■' : '▶'}</span><span><b style={{ fontWeight: 500 }}>{job ? 'stop' : 'run'} {c.name}</b><small>{c.cmd}</small></span>
                </button></li>
              )
            })}
          </ul>
        ))}
      {section('views', (
        <ul>
          <li><button className="ifr-kitem" onClick={p.onFit}><span aria-hidden>▣</span><span><b style={{ fontWeight: 500 }}>Whole project</b></span></button></li>
          <li><button className="ifr-kitem" onClick={() => boardApi.snapshot(p.projectId).catch((e: Error) => p.onError(e.message))}>
            <span aria-hidden>◷</span><span><b style={{ fontWeight: 500 }}>Save a snapshot</b></span></button></li>
          {[...p.snapshots].reverse().map((s) => (
            <li key={s.id}><button className="ifr-kitem" onClick={() => boardApi.restoreSnapshot(p.projectId, s.id).catch((e: Error) => p.onError(e.message))}
              title="Restore this snapshot (undo brings the board back)">
              <span aria-hidden>↺</span><span><b style={{ fontWeight: 500 }}>{s.name}</b><small>restore</small></span>
            </button></li>
          ))}
        </ul>
      ))}
      {section('filter', (
        <div style={{ padding: '0 12px 10px', display: 'flex', flexDirection: 'column', gap: 8 }}>
          <div className="ifr-chips">
            {Array.from(new Set(p.objects.map((o) => o.kind))).map((k) => {
              const on = p.filter.kinds.has(k)
              return <button key={k} className="ifr-chip" aria-pressed={on} style={on ? { color: 'var(--ink)', background: 'var(--b1)', borderColor: 'var(--b1)' } : undefined}
                onClick={() => { const ks = new Set(p.filter.kinds); if (on) ks.delete(k); else ks.add(k); p.onFilter({ ...p.filter, kinds: ks }) }}>{k}</button>
            })}
          </div>
          <div className="ifr-chips">
            {(['all', 'agent', 'user'] as const).map((b) => (
              <button key={b} className="ifr-chip" aria-pressed={p.filter.by === b} style={p.filter.by === b ? { color: 'var(--fg)', borderColor: 'var(--hair-3)' } : undefined}
                onClick={() => p.onFilter({ ...p.filter, by: b })}>{b === 'agent' ? 'by IRIS' : b === 'user' ? 'by me' : 'everyone'}</button>
            ))}
          </div>
          <div className="ifr-chips">
            {(['all', 'open', 'review', 'done'] as const).map((s) => (
              <button key={s} className="ifr-chip" aria-pressed={p.filter.status === s} style={p.filter.status === s ? { color: 'var(--fg)', borderColor: 'var(--hair-3)' } : undefined}
                onClick={() => p.onFilter({ ...p.filter, status: s })}>{s}</button>
            ))}
          </div>
          {filtered && <button className="ifr-hicon" onClick={() => p.onFilter({ kinds: new Set(), by: 'all', status: 'all' })}>clear filter</button>}
        </div>
      ))}
    </nav>
  )
}
