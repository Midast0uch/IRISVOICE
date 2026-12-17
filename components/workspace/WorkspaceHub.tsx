'use client'

/**
 * The workspace hub (docs/specs/workspace-hub; concept v2, D16; D23 replaces the
 * old DeveloperWorkspace). One board per project (D1): the Keel on the left, the
 * field beside it. The backend owns the board; this component loads the mirror,
 * sends operations and shows state - it never decides what is true.
 */
import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { boardApi, queuedCount, type BoardObject } from '@/lib/workspace/boardApi'
import { useBoardStore } from '@/stores/boardStore'
import { useBrandColor } from '@/contexts/BrandColorContext'
import { Field, type FieldFilter, type FieldHandle } from './field/Field'
import { FIELD_CSS } from './field/fieldCss'
import { Keel } from './Keel'
import { AgentCommandsPanel } from './AgentCommandsPanel'
import { HelpPanel } from '@/components/terminal/HelpPanel'

type CliTool = { name: string; display_name: string; when_to_use: string; available: boolean; reason: string | null }

const EMPTY: BoardObject[] = []
const isTauri = () => typeof window !== 'undefined' && ('__TAURI_INTERNALS__' in window || '__TAURI__' in window)
const plateLabel = (id: string) => `plate-${id.replace(/[^A-Za-z0-9_-]/g, '_')}`.slice(0, 60)

/**
 * `stageProject` (D27): the hub as a stage for the video recorder and the board
 * view (app/workspace/stage). It shows that project's board and puts the field's
 * stage handle on `window.__irisStage`. Nothing else changes: it is the real hub.
 */
export function WorkspaceHub({ stageProject }: { stageProject?: string } = {}) {
  const { getThemeConfig } = useBrandColor()
  const glow = getThemeConfig().glow?.color
  const projects = useBoardStore((s) => s.projects)
  const projectId = useBoardStore((s) => s.activeProjectId) || 'personal'
  const board = useBoardStore((s) => s.boards[projectId])
  const [loadError, setLoadError] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [live, setLive] = useState<{project: string; ports: number[]}>()
  const [filter, setFilter] = useState<FieldFilter>({ kinds: new Set(), by: 'all', status: 'all' })
  const [strip, setStrip] = useState(false)
  const [waiting, setWaiting] = useState(0)
  useEffect(() => {
    setWaiting(queuedCount())
    const h = (e: Event) => setWaiting((e as CustomEvent<{ count: number }>).detail.count)
    window.addEventListener('iris:board_queue', h)
    return () => window.removeEventListener('iris:board_queue', h)
  }, [])
  const field = useRef<FieldHandle | null>(null)
  const requested = useBoardStore(s=>s.revealPlate)
  useEffect(()=>{
    if(stageProject || !requested || !board || !field.current)return
    const target=board.objects[requested]
    if(target?.layout.parked){
      void boardApi.layout(projectId,{[requested]:{parked:false}}).catch(()=>useBoardStore.setState({revealPlate:undefined}))
      return
    }
    if(target)field.current.reveal(requested)
    useBoardStore.setState({revealPlate:undefined})
  },[requested,board,projectId,stageProject])
  const errT = useRef<ReturnType<typeof setTimeout> | undefined>(undefined)
  const windows = useRef<Record<string, { close: () => void; focus: () => void }>>({})
  // chat's /help opens the command reference here (chat-view dispatches iris:toggle_help)
  const [help, setHelp] = useState<CliTool[] | null>(null)
  const toggleHelp = useCallback(async () => {
    if (help) { setHelp(null); return }
    try {
      const res = await fetch('/api/dev/cli-tools')
      const d = res.ok ? await res.json() : null
      setHelp(Array.isArray(d?.tools) ? d.tools : [])
    } catch {
      setHelp([])
    }
  }, [help])
  useEffect(() => {
    const h = () => { void toggleHelp() }
    window.addEventListener('iris:toggle_help', h)
    return () => window.removeEventListener('iris:toggle_help', h)
  }, [toggleHelp])

  const showError = useCallback((m: string) => {
    setError(m)
    clearTimeout(errT.current)
    errT.current = setTimeout(() => setError(null), 6000)
  }, [])

  const loadProjects = useCallback(async () => {
    try {
      const r = await boardApi.projects()
      useBoardStore.getState().setProjects(r.projects, r.default)
    } catch (e) {
      setLoadError(`Could not reach IRIS (${(e as Error).message}).`)
    }
  }, [])

  const loadBoard = useCallback(async (pid: string) => {
    try {
      const snap = await boardApi.read(pid)
      useBoardStore.getState().loadSnapshot(snap)
      setLoadError(snap.save_state.load_error ? `This board's saved file did not load: ${snap.save_state.load_error}` : null)
    } catch (e) {
      setLoadError(`Could not load the board (${(e as Error).message}). Showing the last board this window had.`)
    }
  }, [])

  useEffect(() => { if (stageProject) useBoardStore.getState().setActiveProject(stageProject) }, [stageProject])
  useEffect(() => { void loadProjects() }, [loadProjects])
  useEffect(() => { void loadBoard(projectId) }, [projectId, loadBoard])
  // narrow hub: the Keel starts as its strip under 900 px (REQ-18 edge case)
  useEffect(() => {
    const el = document.querySelector('.iris-field-root')
    if (el && (el as HTMLElement).clientWidth < 900) setStrip(true)
  }, [])

  const objects = useMemo(() => (board ? Object.values(board.objects) : EMPTY), [board])
  const comments = useMemo(() => (board ? Object.values(board.comments) : []), [board])
  const working = objects.filter((o) => o.status === 'in_progress')

  const layout = useCallback((changes: Record<string, Partial<BoardObject['layout']>>) =>
    boardApi.layout(projectId, changes).catch((e: Error) => showError(e.message)), [projectId, showError])

  const onPark = useCallback((ids: string[]) => {
    if (!ids.length) return
    const ch: Record<string, Partial<BoardObject['layout']>> = {}
    for (const id of ids) ch[id] = { folded: true, parked: true }            // an unfolded plate folds first (AC10)
    void layout(ch)
  }, [layout])

  const onDock = useCallback((o: BoardObject) => {
    windows.current[o.id]?.close()
    delete windows.current[o.id]
    void layout({ [o.id]: { window: null } })
  }, [layout])

  const onOwnWindow = useCallback(async (o: BoardObject) => {
    if (windows.current[o.id]) { windows.current[o.id].focus(); return }
    const url = `/workspace/plate?project=${encodeURIComponent(projectId)}&object=${encodeURIComponent(o.id)}`
    const label = plateLabel(o.id)
    const saved = o.layout.window
    const w = Math.round(saved?.w || Math.max(520, o.layout.w + 40)), h = Math.round(saved?.h || Math.max(360, o.layout.h + 80))
    try {
      if (isTauri()) {
        const { WebviewWindow } = await import('@tauri-apps/api/webviewWindow')
        const win = new WebviewWindow(label, { url, title: o.title, width: w, height: h,
          ...(saved ? { x: saved.x, y: saved.y } : {}), decorations: true, focus: true })
        windows.current[o.id] = { close: () => { void win.close() }, focus: () => { void win.setFocus() } }
        void win.once('tauri://destroyed', () => {
          delete windows.current[o.id]
          void boardApi.layout(projectId, { [o.id]: { window: null } })
        })
        void win.once('tauri://error', (e) => showError(`The window did not open: ${String((e as { payload?: unknown }).payload ?? '')}`))
      } else {
        const win = window.open(url, label, `popup,width=${w},height=${h}`)
        if (!win) { showError('The browser blocked the new window.'); return }
        windows.current[o.id] = { close: () => win.close(), focus: () => win.focus() }
        const t = setInterval(() => {
          if (win.closed) { clearInterval(t); delete windows.current[o.id]; void boardApi.layout(projectId, { [o.id]: { window: null } }) }
        }, 1000)
      }
      void layout({ [o.id]: { window: { label, x: saved?.x ?? 0, y: saved?.y ?? 0, w, h } } })
    } catch (e) {
      showError(`The window did not open: ${(e as Error).message}`)
    }
  }, [projectId, layout, showError])

  const onConnect = useCallback(async () => {
    let path: string | null = null
    try {
      if (isTauri()) {
        const { open } = await import('@tauri-apps/plugin-dialog')
        const r = await open({ directory: true, multiple: false, title: 'Connect a project folder' })
        path = typeof r === 'string' ? r : null
      } else {
        path = window.prompt('Folder path of the project to connect:')
      }
      if (!path) return
      const p = await boardApi.connectFolder(path)
      await loadProjects()
      useBoardStore.getState().setActiveProject(p.id)
    } catch (e) {
      showError((e as Error).message)
    }
  }, [loadProjects, showError])

  const undo = useCallback(() => { boardApi.undo(projectId).catch((e: Error) => showError(e.message)) }, [projectId, showError])
  const redo = useCallback(() => { boardApi.redo(projectId).catch((e: Error) => showError(e.message)) }, [projectId, showError])

  const save = board?.saveState
  const saveLabel = waiting ? `offline — ${waiting} change${waiting > 1 ? 's' : ''} wait` : loadError ? 'offline'
    : !save ? '…' : save.state === 'saved' ? 'saved' : save.state === 'saving' ? 'saving' : 'not saved'
  return (
    <div className="iris-field-root" onKeyDown={(e) => {
      // REQ-19 AC11: Ctrl+Z / Ctrl+Shift+Z undo the board from the Keel and the header too
      // (the field's own handler covers the stage; this covers what is outside it).
      if (!(e.ctrlKey || e.metaKey) || (e.target as HTMLElement).closest('.ifr-stage,input,textarea,select,[contenteditable=true]')) return
      const k = e.key.toLowerCase()
      if (k === 'z') { e.preventDefault(); if (e.shiftKey) redo(); else undo() }
      else if (k === 'y') { e.preventDefault(); redo() }
    }}>
      <style>{FIELD_CSS}</style>
      <header className="ifr-head">
        <span className="ifr-save" data-s={waiting || loadError ? 'offline' : save?.state ?? 'saving'} title={save?.error || loadError || ''}>
          <i aria-hidden />{saveLabel}
        </span>
        <span className="ifr-now" aria-live="polite">
          {working.length ? `IRIS · working on ${working.slice(0, 2).map((o) => o.title).join(', ')}` : objects.length ? `${objects.length} plates` : ''}
        </span>
        <span style={{ flex: 1 }} />
        {error && <span className="ifr-offline" role="alert">{error}</span>}
        <button className="ifr-hicon" onClick={undo} disabled={!board?.canUndo} title="Undo (Ctrl+Z)" aria-label="Undo">↶ undo</button>
        <button className="ifr-hicon" onClick={redo} disabled={!board?.canRedo} title="Redo (Ctrl+Shift+Z)" aria-label="Redo">↷ redo</button>
        <button className="ifr-hicon" onClick={() => {
          void boardApi.upsert(projectId, { kind:'image', title:'Drawing', by:'user', layout:{ w:850, h:590 },
            body:'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1200 800"><g data-layer="Paper"><rect width="1200" height="800" fill="#fff9ed"/></g><g data-layer="Ink"/></svg>'
          }).then(r => field.current?.reveal(r.object.id)).catch(e => showError(e.message))
        }}>+ Drawing</button>
        <button className="ifr-hicon" onClick={() => void toggleHelp()} title="Command reference (/help)" aria-label="Help">? help</button>
        {help && (
          <div style={{ position: 'absolute', top: '100%', right: 8, marginTop: 8, zIndex: 60, width: 380, maxHeight: '60vh', overflowY: 'auto' }}>
            <HelpPanel tools={help} onClose={() => setHelp(null)} />
          </div>
        )}
      </header>
      {/* The agent's commands, live: state, timer, output, Stop. Hidden until one runs. */}
      <AgentCommandsPanel />
      {loadError && (
        <div className="ifr-err" role="alert" style={{ padding: '6px 12px', borderBottom: '1px solid var(--hair)' }}>
          {loadError}<button onClick={() => { void loadProjects(); void loadBoard(projectId) }}>Retry</button>
        </div>
      )}
      <div className="ifr-body">
        <Keel onLivePorts={setLive} projects={projects} projectId={projectId} onProject={(id) => useBoardStore.getState().setActiveProject(id)}
          onConnect={() => void onConnect()} objects={objects} comments={comments} snapshots={board?.snapshots ?? []}
          filter={filter} onFilter={setFilter} onReveal={(id) => {
            const o = board?.objects[id]
            if (o?.layout.parked) void layout({ [id]: { parked: false } })
            field.current?.reveal(id)
          }}
          onUnpark={(o) => void layout({ [o.id]: { parked: false } })}
          onFocusWindow={(o) => (windows.current[o.id] ? windows.current[o.id].focus() : void onOwnWindow(o))}
          onFit={() => field.current?.fit()} onError={showError} strip={strip} onStrip={setStrip} />
        <Field livePorts={live?.project === projectId ? live?.ports : undefined} projectId={projectId} objects={objects} comments={comments} filter={filter} brandColor={glow} stage={!!stageProject}
          onReady={(h) => {
            field.current = h
            if (stageProject) {
              ;(window as unknown as { __irisStage?: unknown }).__irisStage = {
                ...h.stage, fit: h.fit,
                snapshot: () => boardApi.read(stageProject),
                rehearse: (snap: Awaited<ReturnType<typeof boardApi.read>>) => {
                  if (snap.project_id === stageProject) useBoardStore.getState().loadSnapshot(snap)
                },
                loaded: () => !!useBoardStore.getState().boards[stageProject],
                objects: () => Object.values(useBoardStore.getState().boards[stageProject]?.objects ?? {})
                  .map((o) => ({ id: o.id, kind: o.kind, title: o.title, status: o.status, parked: !!o.layout.parked })),
                threads: () => Object.values(useBoardStore.getState().boards[stageProject]?.comments ?? {}).map((t) => t.id),
                keel: (on: boolean) => setStrip(!on),
              }
            }
          }} onUndo={undo} onRedo={redo} onError={showError}
          onPark={onPark} onOwnWindow={(o) => void onOwnWindow(o)} onDock={onDock} />
      </div>
    </div>
  )
}

export default WorkspaceHub
