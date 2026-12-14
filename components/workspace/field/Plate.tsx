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
import { Clapperboard, Mic, ChevronLeft, ChevronRight, Repeat, AudioLines, RotateCcw, Smartphone, Monitor, Tablet, Code2, Play, Pause, Volume2, VolumeX } from 'lucide-react'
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
  const needsSource = (o.kind === 'image' || o.kind === 'page' || o.kind === 'code' || o.kind === 'model3d') &&
    head?.blob?.mime === 'text/plain; charset=utf-8' && head.body === undefined
  useEffect(() => {
    if (!needsSource || !head?.blob) return
    const ctrl = new AbortController()
    fetch(boardApi.blobUrl(projectId, head.blob.sha256), { signal:ctrl.signal })
      .then(r => {
        if (!r.ok) throw Error('Plate source could not be loaded')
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
  }, [head,o.id,needsSource,projectId,tick])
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
  return { head: needsSource ? undefined : head, error, retry: () => setTick((t) => t + 1) }
}

function Lines({ text, numbered, max = 60, inspect=false }: { text: string; numbered: boolean; max?: number; inspect?:boolean }) {
  const [query,setQuery] = useState('')
  const [match,setMatch] = useState(0)
  const [wrap,setWrap] = useState(false)
  const active = React.useRef<HTMLDivElement>(null)
  const lines = React.useMemo(() => text.split('\n',max+1),[text,max])
  const hits = React.useMemo(() => {
    const term = query.toLowerCase()
    return term ? lines.slice(0,max).flatMap((l,i) => l.toLowerCase().includes(term) ? [i] : []) : []
  },[lines,query,max])
  const index = hits.length ? match % hits.length : 0
  const selected = hits[index]
  useEffect(() => {
    if (inspect && selected!==undefined) active.current?.scrollIntoView({block:'center',inline:'nearest'})
  },[inspect,selected])
  const content = (
    <pre className="ifr-code" style={wrap ? {whiteSpace:'pre-wrap',overflowWrap:'anywhere'} : undefined}>
      {lines.slice(0,max).map((l, i) => {
        const cls = l.startsWith('+') ? 'a' : l.startsWith('-') ? 'd' : undefined
        return <div key={i} className={cls} ref={selected===i ? active : undefined} data-match={selected===i || undefined}>{numbered && <span className="ln">{i + 1}</span>}{l || ' '}</div>
      })}
    </pre>
  )
  if (!inspect) return content
  return <div className={ui.studio} data-hit="plate-control">
    <div className={ui.tools}>
      <input type="search" aria-label="Find in displayed lines" placeholder="Find in source" value={query}
        onChange={e => { setQuery(e.target.value); setMatch(0) }}
        onKeyDown={e => {
          if (e.key==='Enter' && hits.length) setMatch((index + (e.shiftKey ? -1 : 1) + hits.length)%hits.length)
        }}/>
      <output aria-live="polite">{hits.length ? index+1 : 0} / {hits.length}</output>
      <button title="Previous matching line" disabled={!hits.length} onClick={() => setMatch((index+hits.length-1)%hits.length)}><ChevronLeft/></button>
      <button title="Next matching line" disabled={!hits.length} onClick={() => setMatch((index+1)%hits.length)}><ChevronRight/></button>
      <button aria-pressed={wrap} onClick={() => setWrap(!wrap)}>Wrap</button>
      <div className={ui.readout}>{selected===undefined ? 'Source' : 'Line '+(selected+1)}</div>
    </div>
    <div className={ui.source}>{content}</div>
    <div className={ui.bar}>{lines.length>max ? 'Showing first '+max+' lines' : lines.length+' lines'}　/　Read only</div>
  </div>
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
function PageFrame({ html, live, inside }: { html: string; live: boolean; inside:boolean }) {
  const [width, setWidth] = useState(0)
  const [source, setSource] = useState(false)
  const [revision, restart] = useState(0)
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
      style={{ width: '100%', height: '100%', minHeight: 160, border: 0, borderRadius: 5, pointerEvents: 'none', background:'#fff' }} />
  }
  const csp = `<meta http-equiv="Content-Security-Policy" content="default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; img-src data: blob:">`
  const frame = (
    <iframe key={revision} title="page" sandbox="allow-scripts" srcDoc={csp + html}
      style={{ width: '100%', height: '100%', minHeight: 160, border: 0, borderRadius: 9, background: '#fff' }} />
  )
  if (!inside) return frame
  return <div className={ui.studio} data-hit="plate-control">
    <div className={ui.tools}>
      <button aria-pressed={!width && !source} onClick={() => { setWidth(0); setSource(false) }}>Fit</button>
      {([[390,Smartphone],[820,Tablet],[1440,Monitor]] as const).map(([w,Icon]) =>
        <button key={w} title={w+' px'} aria-pressed={width===w && !source}
          onClick={() => { setWidth(w); setSource(false) }}><Icon/>{w}</button>)}
      <div className={ui.readout}>{source?'HTML source':width ? width+' px preview':'Live preview'}</div>
      <button className={ui.push} title="View HTML" aria-pressed={source} onClick={() => setSource(!source)}><Code2/></button>
      <button title="Restart preview" disabled={source} onClick={() => restart(revision+1)}><RotateCcw/></button>
    </div>
    <div className={ui.web} hidden={source}>
      <div style={{width:width || '100%',height:'100%',margin:'auto'}}>{frame}</div>
    </div>
    {source && <div className={ui.web}><Lines text={html} numbered max={2000} inspect/></div>}
  </div>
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
function ReelProgram({ body, projectId, o, inside }: { body: string; projectId: string; o:BoardObject; inside:boolean }) {
  const findRender = (suffix:string) => o.links?.find(l => l.kind==='produced' && l.to===o.id+suffix)?.to
  const finalId = inside && findRender('-export') || ''
  const draftId = inside && findRender('-draft') || ''
  const final = useBoardStore(s => s.boards[projectId]?.objects[finalId])
  const draft = useBoardStore(s => s.boards[projectId]?.objects[draftId])
  const {head: exported} = useHead(projectId,final && !final.removed_at ? final : {id:'',head_version:0} as BoardObject)
  const {head: preview} = useHead(projectId,draft && !draft.removed_at ? draft : {id:'',head_version:0} as BoardObject)
  const film = [exported,preview].find(v => v?.blob && v.meta?.from_version === o.head_version)
  const player = React.useRef<HTMLVideoElement>(null)
  const [index, setIndex] = useState(0)
  const [filter, setFilter] = useState('')
  let prog: { reel?: number; items?: ReelItem[]; overlays?: ReelItem[]; transition?: { kind?: string }; music?: { src?: string; gain_db?:number } | null; mix?:{loudness?:number}; audio?:unknown[] } | null = null
  try { prog = JSON.parse(body) } catch { prog = null }
  if (!prog || prog.reel !== 1) return <div className="ifr-text">{body || 'No video file yet.'}</div>
  const items = Array.isArray(prog.items) ? prog.items : []
  if (!items.length) return <div className="ifr-text">No clips yet. Add a video or animation to start this cut.</div>
  const labels = items.map((it,i) => it.caption?.headline || (it.graphic_source ? 'Graphic ' : 'Clip ') + (i+1))
  const lens = items.map(it => Math.max(0, it.out - (it.in ?? 0)))
  const total = lens.reduce((a,b) => a+b,0)
  const current = Math.min(index,items.length-1)
  const item = items[current]
  const select = (i:number) => {
    setIndex(i)
    const starts = film?.meta?.shot_starts
    if (player.current && Array.isArray(starts) && Number.isFinite(starts[i])) player.current.currentTime = starts[i]
  }
  const query = filter.trim().toLowerCase()
  return <div className={ui.studio} data-hit="plate-control">
    <div className={ui.tools}><Clapperboard/><strong>{items.length} shots</strong><i/>
      <span>{total.toFixed(2)} s of source</span>
      <div className={ui.readout}>{film ? String(film.meta.preset || 'Export') : 'Edit list'}　/　Shot {current+1}</div>
      <span className={ui.push}>{prog.transition?.kind || 'Cuts'}</span>
    </div>
    <div className={ui.strip} aria-label="Clips in sequence">
      {items.map((it,i) => <button key={i} aria-pressed={i===current} title={labels[i]}
        style={{flex:Math.max(.1,lens[i])}} onClick={() => select(i)}>{String(i+1).padStart(2,'0')}</button>)}
    </div>
    <div className={ui.work}>
      <div className={ui.main}>
        {film?.blob && <video className={ui.film} ref={player} src={boardApi.blobUrl(projectId,film.blob.sha256)}
          aria-label="Current cut" preload="metadata" playsInline controls/>}
        <div className={ui.bar}>
          <input type="search" placeholder="Find a shot or caption" aria-label="Find a shot or caption"
            value={filter} onChange={e => setFilter(e.target.value)} />
        </div>
        <div className={ui.list}>
          {items.map((it,i) => !query || (labels[i]+' '+(i+1)).toLowerCase().includes(query)
            ? <div key={i} className={ui.row} data-active={i===current}>
                <button aria-pressed={i===current} onClick={() => select(i)}>
                  <span>{String(i+1).padStart(2,'0')}</span><span className={ui.name}>{labels[i]}</span>
                  {it.voice && <Mic/>}<output>{lens[i].toFixed(2)} s</output>
                </button>
              </div> : null)}
          <div className={ui.empty}>No matching shots</div>
        </div>
      </div>
      <aside className={ui.inspector}>
        <div className={ui.bar}><strong>Shot {current+1}</strong>
          <button className={ui.push} title="Previous shot" disabled={!current} onClick={() => select(current-1)}><ChevronLeft/></button>
          <button title="Next shot" disabled={current===items.length-1} onClick={() => select(current+1)}><ChevronRight/></button>
        </div>
        <div className={ui.details}>
          <strong>{labels[current]}</strong>
          <p>Source in / out</p>{(item.in ?? 0).toFixed(2)} – {item.out.toFixed(2)} s
          <p>Source</p>
          {item.graphic_source?.code_plate ? <SourceRevision projectId={projectId} binding={item.graphic_source} /> : item.clip}
          <p>Sound</p>{item.voice?'Voice over':'No voice over'}
          <p>Mix target</p>{prog.mix?.loudness ?? -14} LUFS
          {film && <><p>{film.meta.preset==='draft'?'Draft':'Export'} · v{o.head_version}</p>
            {typeof film.meta.loudness_lufs==='number' ? film.meta.loudness_lufs+' LUFS' : 'Level unavailable'}</>}
          <p>Music</p>{prog.music?.src ? (prog.music.gain_db ?? -20)+' dB' : 'No music bed'}
          <p>Audio cues</p>{prog.audio?.length ?? 0}
          {Array.isArray(prog.overlays) && prog.overlays.map((it,i) => it.graphic_source?.code_plate &&
            <div key={i}><p>Overlay {i+1}</p><SourceRevision projectId={projectId} binding={it.graphic_source}/></div>)}
        </div>
      </aside>
    </div>
  </div>
}

function MediaReview({ src, video, bytes }: { src:string; video:boolean; bytes?:number }) {
  const player = React.useRef<HTMLMediaElement | null>(null)
  const [duration, setDuration] = useState(0)
  const [at, setAt] = useState(0)
  const [start, setStart] = useState(0)
  const [end, setEnd] = useState<number | null>(null)
  const [loop, setLoop] = useState(false)
  const [error, setError] = useState(false)
  const [wave, setWave] = useState('')
  const [playing, setPlaying] = useState(false)
  const [volume, setVolume] = useState(1)
  const [muted, setMuted] = useState(false)
  useEffect(() => {
    if (video || !bytes || bytes > 16*1024*1024 || !duration || duration>180) return
    const ctrl = new AbortController()
    async function draw() {
      const response = await fetch(src,{signal:ctrl.signal})
      if (!response.ok) return
      const data = await response.arrayBuffer()
      if (ctrl.signal.aborted) return
      const audio = await new OfflineAudioContext(1,1,12000).decodeAudioData(data)
      if (ctrl.signal.aborted) return
      const peaks = new Float32Array(720)
      for (let c=0;c<audio.numberOfChannels;c++) {
        const samples = audio.getChannelData(c)
        for (let x=0;x<peaks.length;x++) {
          const limit = Math.floor((x+1)*samples.length/peaks.length)
          for (let j=Math.floor(x*samples.length/peaks.length);j<limit;j++) peaks[x]=Math.max(peaks[x],Math.abs(samples[j]))
        }
      }
      const top = Math.max(.001,...peaks)
      setWave(Array.from(peaks,(v,x) => {
        const h = Math.round(v/top*95)
        return 'M'+x+' '+(100-h)+'v'+Math.max(1,2*h)
      }).join(''))
    }
    void draw().catch(() => { if (!ctrl.signal.aborted) setWave('') })
    return () => ctrl.abort()
  }, [bytes, duration, src, video])
  const stop = end ?? duration
  const seek = (t:number) => {
    const el = player.current
    if (el) el.currentTime = Math.max(0, Math.min(t, duration))
  }
  const props = {
    src, controls:video, preload:'metadata', onError:() => setError(true),
    onLoadedMetadata:(e:React.SyntheticEvent<HTMLMediaElement>) => {
      if (Number.isFinite(e.currentTarget.duration)) setDuration(e.currentTarget.duration)
    },
    onTimeUpdate:(e:React.SyntheticEvent<HTMLMediaElement>) => {
      const el=e.currentTarget
      if (loop && !el.paused && (el.currentTime>=stop || el.currentTime<start)) seek(start)
      setAt(el.currentTime)
    },
    onPlay:() => { setPlaying(true); if (loop && (at>=stop || at<start)) seek(start) },
    onPause:() => setPlaying(false),
    onEnded:() => {
      if (loop && player.current) {
        seek(start)
        void player.current.play().catch(() => setLoop(false))
      }
    },
  }
  return <div className={ui.studio} data-hit="plate-control">
    <div className={ui.tools}>{video?<Clapperboard/>:<AudioLines/>}<strong>{video?'Video':'Audio'} review</strong>
      <div className={ui.readout}>{loop?'Loop':'Range'}　/　{(stop-start).toFixed(2)} s</div>
      <output className={ui.push}>{at.toFixed(2)} / {duration.toFixed(2)} s</output>
    </div>
    <div className={ui.preview}>
      {video ? <video {...props} ref={el => { player.current=el }} playsInline /> :
        <div className={ui.sound}>
          {wave && <div className={ui.wave}>
            <div className={ui.ruler} aria-hidden="true">
              {[0,.25,.5,.75,1].map(f => <span key={f}>{(duration*f).toFixed(2)} s</span>)}
            </div>
            <svg viewBox="0 0 720 200" preserveAspectRatio="none" role="img" aria-label="Relative audio peaks">
              <rect x={start/duration*720} width={(stop-start)/duration*720} height="200" fill="var(--tint)"/>
              <path d={wave} stroke="var(--accent)" strokeWidth=".72"/>
              <path d={'M'+(at/duration*720)+' 0v200'} stroke="var(--fg)" strokeWidth="1.5"/>
            </svg>
            <input aria-label="Seek waveform" type="range" min={0} max={duration} step={.01} value={at}
              onChange={e => seek(+e.target.value)}/>
          </div>}
          <audio {...props} ref={el => { player.current=el }} muted={muted} />
          <div className={ui.transport}>
            <button title={playing?'Pause audio':'Play audio'} disabled={error} onClick={() => {
              if (playing) player.current?.pause()
              else void player.current?.play().catch(() => setError(true))
            }}>{playing?<Pause/>:<Play/>}</button>
            <output>{at.toFixed(2)} s</output>
            <input type="range" aria-label="Seek audio" disabled={!duration} min={0} max={duration} step={.01} value={at}
              onChange={e => seek(+e.target.value)}/>
            <output>{duration.toFixed(2)} s</output>
            <button title={muted?'Unmute audio':'Mute audio'} aria-pressed={muted} onClick={() => setMuted(!muted)}>
              {muted || !volume ? <VolumeX/> : <Volume2/>}
            </button>
            <input type="range" aria-label="Audio volume" min={0} max={1} step={.01} value={volume}
              onChange={e => {
                const level = +e.target.value
                if (player.current) player.current.volume = level
                setMuted(false)
                setVolume(level)
              }}/>
          </div>
        </div>}
    </div>
    {error && <div role="alert">Playback unavailable. Check the source file or codec.</div>}
    <div className={ui.strip}>
      <button disabled={!duration} onClick={() => seek(at-.1)} title="Back 0.1 seconds"><ChevronLeft/></button>
      <button disabled={!duration} onClick={() => seek(at+.1)} title="Forward 0.1 seconds"><ChevronRight/></button>
      <button disabled={stop-at<.1} onClick={() => setStart(at)}>In {start.toFixed(2)}</button>
      <button disabled={at-start<.1} onClick={() => setEnd(at)}>Out {stop.toFixed(2)}</button>
      <button aria-pressed={loop} disabled={!duration} onClick={() => { if (!loop) seek(start); setLoop(!loop) }}><Repeat/>Loop</button>
      <button onClick={() => { setStart(0); setEnd(null); setLoop(false) }}>Reset</button>
    </div>
  </div>
}

type DesignLayer = { id?: string; type?: string; text?: string; name?: string; blend?: string; hidden?: boolean; opacity?: number; output_sha?: string; effects?:Record<string,number> }
// Match imagecomp._filter_css order. Spatial filters need the final-size renderer.
const colorFilters = ['brightness','contrast','saturate','hue','grayscale','sepia','invert']
function colorPreview(effects:DesignLayer['effects']) {
  return colorFilters.filter(k=>effects?.[k]!=null).map(k=>k==='hue'
    ? `hue-rotate(${Number(effects?.hue)}deg)` : `${k}(${Number(effects?.[k])})`).join(' ')
}
const layerBlends = ['normal','multiply','screen','overlay','lighten','darken','add','difference','color-dodge','soft-light','hard-light']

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
function DesignProgram({ body, projectId, o, inside }: { body: string; projectId: string; o: BoardObject; inside:boolean }) {
  const [solo, setSolo] = useState('')
  const [compare,setCompare] = useState('')
  const [split,setSplit] = useState(50)
  const [backdrop,setBackdrop] = useState('')
  const [draft,setDraft] = useState<DesignLayer|null>(null)
  const [saving,setSaving] = useState(false)
  const [message,setMessage] = useState('')
  let prog: (CodeBinding & { w?: number; h?: number; layers?: DesignLayer[]; time?:number; bg?:unknown }) | null = null
  try { prog = JSON.parse(body) } catch { prog = null }
  if (!prog) return <div className="ifr-text">{body}</div>
  const layers = [...(prog.layers ?? [])].reverse()
  const outputs = layers.filter(l => /^[a-f0-9]{64}$/.test(l.output_sha || ''))
  const selected = outputs.find(l => l.id === solo)
  const reference = selected && outputs.find(l => l.id === compare && l.id !== solo)
  const renderId = (o.links ?? []).find((l) => l.kind === 'produced' && l.to.endsWith('-render'))?.to
  // Limit live CSS compositing to aligned full-canvas code outputs.
  // Transformed and masked designs retain the renderer's preview.
  const aligned = inside && outputs.length===layers.length && outputs.length>0 && prog.bg==='transparent' &&
    layers.every(l=>Object.entries(l).every(([key,v])=>
      ['name','type','id','src','output','output_sha','opacity','blend','hidden'].includes(key) ||
      (key==='effects' && Object.keys(v??{}).every(k=>colorFilters.includes(k))) ||
      (['w','h','scale'].includes(key)&&v===1) || (['x','y'].includes(key)&&v===.5) || (key==='rotation'&&v===0)))
  const save = async () => {
    if (!draft || !prog || saving) return
    setSaving(true)
    setMessage('')
    try {
      const next={...prog,layers:prog.layers?.map(l=>l.id===draft.id?draft:l)}
      const result=await boardApi.upsert(projectId,{object_id:o.id,kind:o.kind,title:o.title,
        base_version:o.head_version,expected_head:o.head_version,body:JSON.stringify(next),by:'user'})
      if (!result.object || !result.version) setMessage('Save unconfirmed. Your changes are still in preview.')
      else if (result.branched) setMessage('Saved as a branch. Compare versions before continuing.')
      else {
        const store=useBoardStore.getState()
        if (store.boards[projectId]?.objects[o.id]?.head_version===o.head_version) {
          store.applyEvent({type:'board:object_upserted',project_id:projectId,object:result.object,rev:result.rev})
        }
        setDraft(null);setSolo('');setMessage('Saved v'+result.version)
      }
    } catch (err) {setMessage((err as Error).message)}
    finally {setSaving(false)}
  }
  const live = aligned && (draft || !selected)
  return <div className={ui.studio} data-hit="plate-control">
    <div className={ui.tools}>
      <strong>{prog.w} × {prog.h}</strong>
      {outputs.length > 0 && <>
        <i/><SourceRevision projectId={projectId} binding={prog} />
        {selected && !draft && outputs.length>1 && <select aria-label="Compare source layers" value={reference?.id??''}
          onChange={e=>setCompare(e.target.value)}>
          <option value="">Isolate</option>
          {outputs.filter(l=>l.id!==solo).map(l=><option key={l.id} value={l.id}>Compare with {l.name || l.id}</option>)}
        </select>}
        {(selected || live) && <select aria-label="Transparency backdrop" value={backdrop} onChange={e=>setBackdrop(e.target.value)}>
          <option value="">Grid</option><option value="#fff">White</option><option value="#000">Black</option>
        </select>}
        <div className={ui.readout}>{draft ? 'Layer preview' : reference ? 'Split view' : selected ? 'Isolated layer' : 'Composite'}</div>
        {prog.time != null && <output className={ui.push}>{prog.time} s</output>}
      </>}
    </div>
    <div className={ui.work}>
      <div className={ui.main}>
        <div className={ui.preview}>
          {live ? <div className={ui.proof} style={{...(backdrop?{background:backdrop}:{})}}>
            <div style={{position:'absolute',inset:0,isolation:'isolate'}}>
              {prog.layers?.map(orig=>{
                const l=orig.id===draft?.id && draft ? draft : orig
                return l.hidden ? null : <img key={l.id} src={boardApi.blobUrl(projectId,l.output_sha!)} alt={l.name}
                  style={{opacity:l.opacity??1,filter:colorPreview(l.effects),mixBlendMode:(l.blend==='add'?'plus-lighter':l.blend??'normal') as React.CSSProperties['mixBlendMode']}}/>
              })}
            </div>
          </div> : selected?.output_sha ? <div className={ui.proof} style={backdrop?{background:backdrop}:undefined}>
            <img src={boardApi.blobUrl(projectId,selected.output_sha)} alt={selected.name}
              style={reference ? {clipPath:`inset(0 ${100-split}% 0 0)`}:undefined}/>
            {reference?.output_sha && <>
              <img src={boardApi.blobUrl(projectId,reference.output_sha)} alt={reference.name}
                style={{clipPath:`inset(0 0 0 ${split}%)`}}/>
              <i style={{left:split+'%'}}/>
            </>}
          </div>
            : renderId ? <RenderPicture projectId={projectId} renderId={renderId} title={o.title} version={o.head_version} />
            : <span>Export this design to preview the composite.</span>}
        </div>
        {live ? <div className={ui.bar}>{draft?'Unsaved layer preview':'Live composite · v'+o.head_version}</div> : reference ? <div className={ui.timeline}>
          <span className={ui.name}>{selected?.name}</span>
          <input type="range" aria-label="Source comparison divider" value={split} onChange={e=>setSplit(Number(e.target.value))}/>
          <span className={ui.name}>{reference.name}</span>
        </div> : <div className={ui.bar}>{selected ? 'Source layer · '+selected.name+' · before edits' : 'Composite · v'+o.head_version}</div>}
      </div>
      <aside className={ui.inspector}>
        <div className={ui.bar}><strong>Layers</strong>{layers.length}
          {outputs.length>0 && <button disabled={!!draft} className={ui.push} aria-pressed={!selected} onClick={() => {setSolo('');setCompare('')}}>Composite</button>}
        </div>
        <div className={ui.list}>
          {layers.map((l,i) => {
            const source = l.id && /^[a-f0-9]{64}$/.test(l.output_sha || '')
            const label = l.name || l.text || l.id || l.type
            const detail = [l.type,l.hidden && 'hidden',l.opacity!=null && Math.round(l.opacity*100)+'%',l.blend,l.effects && Object.keys(l.effects).join(', ')].filter(Boolean).join(' · ')
            return <div key={l.id || i} className={ui.row} data-active={selected===l}>
              {source ? <button disabled={!!draft} aria-pressed={selected===l} title={'Isolate '+label} onClick={() => setSolo(selected===l?'':l.id!)}>
                <img loading="lazy" src={boardApi.blobUrl(projectId,l.output_sha!)} alt=""/>
                <span>{label}<small>{detail}</small></span>
              </button> : <span title={l.id}>{label}<small>{detail}</small></span>}
            </div>
          })}
        </div>
        {aligned && selected && !draft && <button onClick={()=>{setDraft({...selected});setMessage('')}}>Adjust layer</button>}
        {draft && <fieldset className={ui.adjust} disabled={saving}>
          <legend>{draft.name}</legend>
          <label><input type="checkbox" checked={!draft.hidden} onChange={e=>setDraft({...draft,hidden:!e.target.checked})}/> Visible</label>
          <label>Opacity · {Math.round((draft.opacity??1)*100)}%
            <input aria-label="Layer opacity" type="range" min="0" max="100" value={Math.round((draft.opacity??1)*100)}
              onChange={e=>setDraft({...draft,opacity:Number(e.target.value)/100})}/>
          </label>
          <select aria-label="Blend mode" value={draft.blend??'normal'} onChange={e=>setDraft({...draft,blend:e.target.value})}>
            {layerBlends.map(b=><option key={b}>{b}</option>)}
          </select>
          {Object.entries({hue:'Hue',saturate:'Saturation',brightness:'Brightness',contrast:'Contrast'}).map(([key,label])=>{
            const hue=key==='hue'
            const value=hue?Number(draft.effects?.hue??0):Math.round((draft.effects?.[key]??1)*100)
            return <label key={key}>{label} · {value}{hue?'°':'%'}
              <input aria-label={label} type="range" min={Math.min(hue?-180:0,value)} max={Math.max(hue?180:200,value)}
                value={value} onChange={e=>{
                  const n=Number(e.target.value)
                  const effects={...draft.effects,[key]:hue?n:n/100}
                  if (n===(hue?0:100)) delete effects[key]
                  setDraft({...draft,effects:Object.keys(effects).length?effects:undefined})
                }}/>
            </label>
          })}
          <div className={ui.bar}><button onClick={()=>setDraft(null)}>Cancel</button>
            <button className={ui.push} onClick={save}>{saving?'Saving…':'Apply'}</button></div>
        </fieldset>}
        {message && <div role="status">{message}</div>}
      </aside>
    </div>
  </div>
}

type TextureSource = {plate:string; version:number; design?:string; design_version?:number; layer?:string}

function TextureRevision({projectId,binding,label}:{projectId:string; binding:TextureSource; label:string}) {
  const render = useBoardStore(s => s.boards[projectId]?.objects[binding.plate])
  const design = useBoardStore(s => s.boards[projectId]?.objects[binding.design ?? ''])
  const missing = !render || render.removed_at || (binding.design && (!design || design.removed_at))
  const status = missing ? 'Source unavailable' :
    design && design.head_version !== binding.design_version ? 'Design changed · v'+design.head_version :
    render.head_version !== binding.version ? 'New export · v'+render.head_version : ''
  return <small data-texture="" style={{color:status?'#ffce88':undefined}}>
    {label} · {String(binding.layer || design?.title || render?.title || 'Image')} · export v{Number(binding.version)}
    {status && <> · {status}</>}
  </small>
}

type Surface = {roughness?:number; clearcoat?:number}
const surfaceChoices: [string,Surface][] = [
  ['Matte',{roughness:.85,clearcoat:0}], ['Polish',{roughness:.16,clearcoat:0}], ['Clear coat',{clearcoat:1}],
]

function SceneProgram({projectId,o,body,inside}:{projectId:string; o:BoardObject; body:string; inside:boolean}) {
  const [source,setSource] = useState(false)
  const [selection,select] = useState('')
  const [proof,setProof] = useState<'before'|'after'|''>('')
  const [trial,setTrial] = useState<string|null>(null)
  const [finish,setFinish] = useState<Surface & {part:string}>()
  const [contact,setContact] = useState<boolean>()
  const [imported,setImported] = useState<{ref:string;name:string}|null>(null)
  const [uploading,setUploading] = useState(false)
  const [frame,setFrame] = useState('')
  const [saving,setSaving] = useState(false)
  const [notice,setNotice] = useState('')
  useEffect(()=>{
    if (!trial || !inside) return
    const controller = new AbortController()
    let url = ''
    boardApi.lightingPreview(projectId,o.id,o.head_version,trial,controller.signal,finish,contact).then(blob=>{
      if (!controller.signal.aborted) {
        url = URL.createObjectURL(blob)
        setFrame(url)
      }
    }).catch(err=>{
      if (!controller.signal.aborted) {setNotice(err.message);setTrial(null);setFinish(undefined);setContact(undefined)}
    })
    return ()=>{controller.abort();if (url) URL.revokeObjectURL(url)}
  },[trial,finish,contact,inside,projectId,o.id,o.head_version])
  type Part = {id:string; shape?:string; type?:string; material?:{roughness?:number; clearcoat?:number}; position?:number[]; rotation?:number[]; height_map?:string; image?:string; relief?:number; segments?:number; image_source?:TextureSource; height_map_source?:TextureSource; normal_map_source?:TextureSource; roughness_map_source?:TextureSource}
  let p: {scene:number; w:number; h:number; fps:number; objects:Part[]; lights:Part[]; camera?:{fov?:number}; environment?:string; contact_shading?:boolean}
  try {
    p=JSON.parse(body)
    if (p.scene!==1 || !Array.isArray(p.objects) || !Array.isArray(p.lights)) throw Error()
  } catch { return <Lines text={body || 'No scene source available'} numbered max={inside?2000:40} inspect={inside}/> }
  const parts=[...p.objects,...p.lights].filter(item=>typeof item?.id==='string')
  const current=typeof p.environment==='string' ? p.environment : 'none'
  const label=(mode:string)=>mode==='none'?'Scene lights':mode==='studio'?'Studio':
    mode===imported?.ref ? imported.name : 'Saved panorama'
  const lightingModes=['none','studio']
  if (current.startsWith('media:')) lightingModes.push(current)
  if (imported && imported.ref!==current) lightingModes.push(imported.ref)
  const tryLight=(mode:string, change?:typeof finish)=>{
    if (mode===trial && change===finish) return
    setNotice('');setFrame('');setFinish(change);setTrial(mode)
  }
  const importLight=async(file:File)=>{
    setNotice('');setUploading(true)
    try {
      const ref=await boardApi.importPanorama(projectId,file)
      setImported({ref,name:file.name})
      tryLight(ref,finish)
    } catch (err) {setNotice((err as Error).message)}
    finally {setUploading(false)}
  }
  const busy=saving || uploading || (!!trial && !frame)
  const shaded=contact ?? !!p.contact_shading
  const changed=trial!==current || !!finish || shaded!==!!p.contact_shading
  const saveLighting=async()=>{
    if (!trial || !frame || saving || !changed) return
    setSaving(true)
    try {
      const next={...p}
      if (trial!==current) next.environment=trial
      if (shaded!==!!p.contact_shading) next.contact_shading=shaded
      if (finish) {
        const {part,...values}=finish
        next.objects=p.objects.map(item=>item.id===part ? {...item,material:{...item.material,...values}} : item)
      }
      const result=await boardApi.upsert(projectId,{object_id:o.id,kind:o.kind,title:o.title,by:'user',
        base_version:o.head_version,expected_head:o.head_version,body:JSON.stringify(next)})
      const store=useBoardStore.getState()
      if (store.boards[projectId]?.objects[o.id]?.head_version===o.head_version)
        store.applyEvent({type:'board:object_upserted',project_id:projectId,object:result.object,rev:result.rev})
    } catch (err) {setNotice((err as Error).message)}
    finally {setSaving(false)}
  }
  const part=parts.find(v=>v.id===selection) ?? parts[0]
  const editable=part?.shape && !['text','image','model','character','creature'].includes(part.shape)
  const closePreview=()=>{setTrial(null);setFinish(undefined);setContact(undefined);setFrame('');setNotice('')}
  const preview=o.view_state?.scene_preview as {version:number; sha:string; still_at?:number; seconds?:number;
    inspection?: {before_sha?:string; after_sha?:string; frames_checked?:number; time?:number; unavailable?:string; comparison_error?:string;
      stage?:string; size?:[number,number]; depth_size?:[number,number]; depth_rejected?:number; alpha_changed_pixels?:number;
      mean_absolute_rgb_error_255?:number[]; motion_frames?:[number,number]; motion_luma_error_255?:number;
      peak?:{object_id:string; field?:string; pixels_per_texel:number; xy:[number,number]; source:[number,number]}}}|undefined
  const url=preview && /^[a-f0-9]{64}$/.test(preview.sha) && preview.version===o.head_version
    ? boardApi.blobUrl(projectId,preview.sha) : ''
  const count=`${p.objects.length} object${p.objects.length===1?'':'s'} · ${p.lights.length} light${p.lights.length===1?'':'s'}`
  const review=inside && url ? preview?.inspection : undefined
  const peak=review?.peak
  const sha=proof==='before'?review?.before_sha:review?.after_sha
  const inspectUrl=proof && sha && /^[a-f0-9]{64}$/.test(sha) ? boardApi.blobUrl(projectId,sha) : ''
  const [width,height]=review?.size ?? [Number(p.w),Number(p.h)]
  const [x,y]=peak?.xy ?? [width/2,height/2]
  const offset=(size:number,at:number)=>`clamp(min(0px, 100% - ${size}px), 50% - ${at}px, max(0px, 100% - ${size}px))`
  return <div className={ui.studio} data-hit="plate-control">
    <div className={ui.tools}>
      <strong>Scene · v{o.head_version}</strong>
      <output>{Number(p.w)} × {Number(p.h)} · {Number(p.fps)} fps</output>
      <button className={ui.push} aria-pressed={source} onClick={()=>setSource(!source)}>{source?'View scene':'Source'}</button>
    </div>
    {source ? <Lines text={body} numbered max={2000} inspect/> :
    <div className={ui.work}>
      <div className={ui.main}>
        <div className={ui.preview}>
          {trial ? frame ? <img src={frame} alt={`First frame with ${label(trial)}`}/> :
            <span role="status">Lighting the first frame…</span> :
          inspectUrl ? <div className={ui.examine} role="img" aria-label={`Native size detail at ${x}, ${y}`}>
            <div style={{position:'absolute',width,height,backgroundImage:`url("${inspectUrl}")`,
              left:offset(width,x),top:offset(height,y)}}>
              {peak && <i style={{left:Number(x),top:Number(y)}}/>}
            </div>
          </div> :
            url ? preview?.seconds ? <video key={url} src={url} controls playsInline preload="metadata"/> :
            <img src={url} alt={o.title}/> : <span>{preview?'Scene changed. ':''}{inside?'Choose lighting to preview the first frame.':'Open the scene to preview it.'}</span>}
        </div>
        {trial && <div className={ui.bar} role="status">First frame · {changed?'Unsaved preview':'Saved settings'}
          <button className={ui.push} disabled={saving} onClick={closePreview}>Close preview</button>
        </div>}
        {!trial && review?.before_sha && review.after_sha && <div className={ui.bar}>
          <button aria-pressed={!proof} onClick={()=>setProof('')}>Playback</button>
          <button aria-pressed={proof==='before'} onClick={()=>setProof('before')}>Render 1:1</button>
          <button aria-pressed={proof==='after'} onClick={()=>setProof('after')}>Encoded 1:1</button>
          <output>{Number(review.time).toFixed(2)} s</output>
        </div>}
        <div className={ui.bar}>{count} · {Number(p.camera?.fov??40)}° FOV
          {!trial && url && <output className={ui.push}>{preview?.seconds?'Clip':'Frame'} · {Number(preview?.seconds??preview?.still_at)} s</output>}
        </div>
      </div>
      <aside className={ui.inspector}>
        <div className={ui.bar}><strong>Scene contents</strong></div>
        {inside && <section className={ui.lighting} aria-label="Lighting preview">
          <strong>Lighting · {label(trial ?? current)}</strong>
          <span>Studio adds soft reflections. A panorama lights the scene from all sides. Both keep your background.</span>
          <div>{lightingModes.map(mode=>
            <button key={mode} disabled={busy} aria-pressed={trial===mode} onClick={()=>tryLight(mode,finish)}>
              {label(mode)}
            </button>)}</div>
          <details>
            <summary>Import a panorama</summary>
            <p>Choose a 2:1 .hdr file up to 4096 × 2048 and 32 MiB. A copy stays in this project.</p>
            <input type="file" accept=".hdr" aria-label="Import HDR panorama" disabled={busy}
              onChange={e=>{const file=e.target.files?.[0];e.target.value='';if(file) void importLight(file)}}/>
            {uploading && <span role="status">Copying panorama…</span>}
          </details>
          <label className={ui.contact}>
            <input type="checkbox" checked={shaded} disabled={busy} onChange={e=>{
              setNotice('');setFrame('');setContact(e.target.checked);setTrial(trial??current)
            }}/>
            <span>Contact shading<small>Darken edges where surfaces meet.</small></span>
          </label>
          {editable && <>
            <strong>Surface · {part.id}</strong>
            <span>Matte softens reflections. Polish sharpens them. Clear coat adds a glossy layer.</span>
            <div>
              {surfaceChoices.map(([name,values])=>{
                const active=finish?.part===part.id && finish.clearcoat===values.clearcoat && finish.roughness===values.roughness
                const saved=(part.material?.clearcoat??0)===values.clearcoat &&
                  (values.roughness===undefined || part.material?.roughness===values.roughness)
                return <button key={name} disabled={busy} aria-pressed={finish ? active : saved}
                  onClick={()=>{if (!active) tryLight(trial??current,saved?undefined:{part:part.id,...values})}}>{name}</button>
              })}
            </div>
            {finish && <button disabled={busy} onClick={()=>tryLight(trial??current)}>Compare saved surface</button>}
          </>}
          {trial && changed && frame && <button disabled={busy} onClick={saveLighting}>
            {saving?'Saving…':finish?'Save as new version':'Save lighting as new version'}
          </button>}
          {notice && <span role="alert">{notice}</span>}
        </section>}
        {!trial && review && <div className={ui.telemetry}>
          <strong>Detail review · {review.frames_checked ?? 0} {review.frames_checked===1?'frame':'frames'}</strong>
          {review.stage && <div>{review.stage} · {width} × {height} · visual review required</div>}
          {peak ? <>
            <div>{String(peak.object_id)} · {peak.field} · {peak.source.join(' × ')}</div>
            <div style={{color:peak.pixels_per_texel>1?'#ffce88':undefined}}>{Number(peak.pixels_per_texel).toFixed(2)} px per texture pixel</div>
            <div>Check ({x}, {y}) · {review.depth_size?'depth checked':'visibility unverified'}</div>
          </> : <div>No visible texture sample</div>}
          {review.depth_size && <div>Depth {review.depth_size.join(' × ')} · {review.depth_rejected} samples excluded</div>}
          {review.mean_absolute_rgb_error_255 && <div>Mean RGB error (0–255) · {review.mean_absolute_rgb_error_255.join(' / ')}</div>}
          {review.alpha_changed_pixels != null && <div>Alpha changed · {review.alpha_changed_pixels} pixels</div>}
          {review.motion_frames && <div>Frames {review.motion_frames.join('–')} · motion brightness error {review.motion_luma_error_255} / 255</div>}
          {(review.unavailable || review.comparison_error) && <div>Incomplete inspection</div>}
        </div>}
        <div className={ui.list}>{parts.map(item=><div key={item.id} className={ui.row} data-active={part===item}>
          <button disabled={saving} onClick={()=>{if (finish && finish.part!==item.id) closePreview();select(item.id)}} aria-pressed={part===item}>
            <span>{item.id}<small>{String(item.shape??item.type)}{item.image?' · mapped':''}{item.height_map?' · relief':''}</small>
              {item.image_source?.plate && <TextureRevision projectId={projectId} binding={item.image_source} label="Color"/>}
              {item.height_map_source?.plate && <TextureRevision projectId={projectId} binding={item.height_map_source} label="Height"/>}
              {item.normal_map_source?.plate && <TextureRevision projectId={projectId} binding={item.normal_map_source} label="Normal"/>}
              {item.roughness_map_source?.plate && <TextureRevision projectId={projectId} binding={item.roughness_map_source} label="Roughness"/>}
            </span>
          </button>
        </div>)}</div>
        {part && <div className={ui.telemetry}>
          <strong>{part.id}</strong>
          {Array.isArray(part.position) && <div>XYZ　{part.position.map(Number).join(' / ')}</div>}
          {Array.isArray(part.rotation) && <div>Rotation　{part.rotation.map(Number).join('° / ')}°</div>}
          {part.height_map && <div>Depth　{Number(part.relief??.2)} · {(Number(part.segments??128)+1)**2} vertices</div>}
        </div>}
      </aside>
    </div>}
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
      return <Lines text={body} numbered={o.kind === 'code'} max={inside ? 2000 : 40} inspect={inside}/>
    case 'diff':
      return head ? <Lines text={diffText(head)} numbered={false} max={inside ? 2000 : 24} inspect={inside} /> : null
    case 'note':
      return <div className="ifr-voice">{body}</div>
    case 'document':
    case 'pdf':
      return <div className="ifr-text">{inside ? body : body.slice(0, 1200)}</div>
    case 'image':
    case 'diagram':
      if (isDesignProgram(body)) return <DesignProgram key={o.head_version} body={body} projectId={projectId} o={o} inside={inside} />
      if (body.trimStart().startsWith('<svg') && body.includes('data-layer=')) return <Drawing projectId={projectId} o={o} body={body} />
      if (head?.blob) return <img alt={o.title} src={boardApi.blobUrl(projectId, head.blob.sha256)} style={{ maxWidth: '100%', borderRadius: 8 }} />
      if (body.startsWith('data:image/')) return <img alt={o.title} src={body} style={{ maxWidth: '100%', borderRadius: 8 }} />
      // an SVG body draws as a picture (an <img> runs no script: safe without the sandbox frame)
      if (body.trimStart().startsWith('<svg')) return <img alt={o.title} src={`data:image/svg+xml;charset=utf-8,${encodeURIComponent(body)}`} style={{ maxWidth: '100%', borderRadius: 8 }} />
      return <Lines text={body} numbered={false} max={inside ? 2000 : 40} />
    case 'video':
      if (inside && head?.blob) return <MediaReview key={head.blob.sha256} video src={boardApi.blobUrl(projectId,head.blob.sha256)}/>
      // T5.1 first slice: the player (seek works: the blob route answers Range requests)
      if (head?.blob) return (
        <video data-hit="plate-control" controls preload="metadata" playsInline src={boardApi.blobUrl(projectId, head.blob.sha256)}
          style={{ width: '100%', maxHeight: '100%', borderRadius: 8, background: '#000' }} />
      )
      return <ReelProgram body={body} projectId={projectId} o={o} inside={inside} />
    case 'audio':
      if (head?.blob) return <MediaReview key={head.blob.sha256} video={false}
        bytes={inside || (head.blob.mime==='audio/wav' && head.blob.bytes<=2*1024*1024) ? head.blob.bytes : undefined}
        src={boardApi.blobUrl(projectId,head.blob.sha256)}/>
      return <div className="ifr-text">{body || 'No audio file yet.'}</div>
    case 'model3d':
      return <SceneProgram key={`${projectId}:${o.id}:${o.head_version}:${inside}`} projectId={projectId} o={o} body={body} inside={inside && head?.n===o.head_version}/>
    case 'page':
      // On the stage (a film) a page also runs when the camera is close to it or it is selected:
      // B22 filmed "Open it - and it runs" over an empty page plate. Bounded: never at the far level.
      return <PageFrame html={body} live={pageLive} inside={inside} />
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
    <article className={cls} style={style} data-plate={o.id} data-kind={o.kind} data-st={st} tabIndex={0}
      aria-label={`${o.kind}: ${title}${p.unseen ? ', changed since you looked' : ''}`}
      aria-selected={p.selected}>
      {!folded && !ghost && <svg className="ifr-trace" aria-hidden="true" focusable="false">
        <rect width="100%" height="100%" rx="14" pathLength="100" />
      </svg>}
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
