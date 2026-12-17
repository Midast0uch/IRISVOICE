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
import { AudioScope, AudioContours, useAudioMix } from './AudioScope'
import audioStyles from './AudioScope.module.css'
import { SceneLens, type Program } from './SceneLens'
import type { BoardObject, BoardVersion, CommentThread } from '@/lib/workspace/boardApi'
import { boardApi } from '@/lib/workspace/boardApi'
import { viewerFor } from '@/lib/workspace/modules'
import { Table2, FileText, ImageIcon, Box, Lightbulb, Clapperboard, Mic, ChevronLeft, ChevronRight, Repeat, AudioLines, RotateCcw, Smartphone, Monitor, Tablet, Code2, Play, Pause, Volume2, VolumeX } from 'lucide-react'
import ui from './Drawing.module.css'
import {Deck,DepthButton,Jog,SceneMap} from './DepthView'
import {LayerSpace} from './LayerSpace'
import { Studio, Navigator } from './Studio'
import { Composite, ImageStudio } from './ImageStudio'
import s from './Studio.module.css'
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
  const needsSource = (o.kind === 'image' || o.kind === 'page' || o.kind === 'code' || o.kind === 'model3d' || o.kind === 'cad') &&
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

function DataTable({text,o,projectId}:{text:string;o:BoardObject;projectId:string}){
  const [spatial,setSpatial]=useState(false)
  const rows=React.useMemo(()=>{
    if(text.length>2_000_000)return []
    try{
      const data=JSON.parse(text)
      if(!Array.isArray(data)||!data.every(item=>item&&typeof item==='object'&&!Array.isArray(item)&&Object.keys(item).length))return []
      return data as Record<string,unknown>[]
    }catch{return []}
  },[text])
  const [index,select]=useState(0)
  const [source,setSource]=useState(false)
  const table=React.useRef<HTMLTableElement>(null)
  const [field,setField]=useState('')
  const first=Math.floor(index/50)*50
  const page=rows.slice(first,first+50)
  const columns=[...new Set(page.flatMap(row=>Object.keys(row)))]
  const keys=columns.slice(0,40)
  useEffect(()=>{table.current?.querySelector('[aria-pressed=true]')?.scrollIntoView({block:'nearest',inline:'nearest'})},[index,source,field,spatial])
  if(!keys.length||source)return <Lines context={{o,projectId}} inspect max={2000} numbered text={text}
    extra={keys.length?<button onClick={()=>setSource(false)}>Table</button>:undefined}/>
  const key=keys.includes(field)?field:keys[0]
  const show=(row:Record<string,unknown>,k:string)=>Object.hasOwn(row,k)?JSON.stringify(row[k]):'Missing'
  const value=show(rows[index],key)
  return <Studio projectId={projectId} o={o} label="Data" icon={<Table2/>} target={key+' / Row '+(index+1)}
    anchor={{type:'part',value:{name:key,row:index+1}}}
    leftTitle="Columns" left={<Navigator active={key} onSelect={setField} placeholder="Find a column"
      items={keys.map(k=>({id:k,name:k||'(empty name)',detail:show(rows[index],k).slice(0,80)}))}/>}
    tools={<>
      <DepthButton active={spatial} label="Records" onClick={()=>setSpatial(!spatial)}/>
      <button aria-label="Previous row" disabled={!index} onClick={()=>select(index-1)}><ChevronLeft/></button>
      <output>Row {index+1} of {rows.length}</output>
      <button aria-label="Next row" disabled={index+1===rows.length} onClick={()=>select(index+1)}><ChevronRight/></button>
      <button onClick={()=>setSource(true)}><Code2/>JSON</button>
    </>}
    rightTitle="Cell" right={<section className={s.section}>
      <strong>{key}</strong><small>Row {index+1}</small>
      <pre>{value}</pre>
      <label>Jump to row<input type="number" min={1} max={rows.length} key={index} defaultValue={index+1}
        onBlur={e=>{const n=e.currentTarget.valueAsNumber;e.currentTarget.value=String(index+1);if(Number.isInteger(n)&&n>0&&n<=rows.length)select(n-1)}}
        onKeyDown={e=>{if(e.key==='Enter')e.currentTarget.blur()}}/></label>
    </section>}
    footer={<span>Rows {first+1} to {first+page.length} / {columns.length>40?'First 40 of '+columns.length+' columns. See JSON for all.':columns.length+' columns'}</span>}>
    {spatial?<Deck unit="Record" count={rows.length} index={index} select={select} close={()=>setSpatial(false)}
      read={i=>({title:show(rows[i],key).slice(0,100),caption:key,content:Object.keys(rows[i]).slice(0,16).map(k=>k+' / '+show(rows[i],k).slice(0,100)).join('\n')})}/>:<div className={s.table}>
      <table ref={table}><thead><tr><th>#</th>{keys.map(k=><th key={k}>{k}</th>)}</tr></thead>
        <tbody>{page.map((row,i)=><tr key={first+i}><th>{first+i+1}</th>
          {keys.map(k=><td key={k}><button aria-pressed={index===first+i&&k===key} onClick={()=>{select(first+i);setField(k)}}>
            {show(row,k).slice(0,150)}</button></td>)}</tr>)}</tbody>
      </table>
    </div>}
  </Studio>
}

// Board text is untrusted. Keep inline labels, never navigate or fetch media.
const ForgeStudio = React.lazy(() => import('./ForgeStudio'))
const Markdown = React.lazy(async () => {
  const [{default: Render}, {default: gfm}] = await Promise.all([import('react-markdown'), import('remark-gfm')])
  return {default: memo(function BoardMarkdown({text}: {text:string}){
    return <div className="ifr-markdown"><Render remarkPlugins={[gfm]} skipHtml
      components={{a:({children})=><span>{children}</span>, img:({alt})=><span>{alt}</span>}}
    >{text}</Render></div>
  })}
})
function proseView(text:string){
  return <React.Suspense fallback={<div className="ifr-text">{text}</div>}><Markdown text={text}/></React.Suspense>
}

function Lines({ text, numbered, max = 60, inspect=false, context, extra }: { extra?:React.ReactNode; context?:{projectId:string;o:BoardObject;issue?:string}; text: string; numbered: boolean; max?: number; inspect?:boolean }) {
  const [spatial,setSpatial]=useState(false)
  const [query,setQuery] = useState('')
  const [match,setMatch] = useState(0)
  const prose=!!context && ['document','note','pdf','task'].includes(context.o.kind)
  const [wrap,setWrap] = useState(prose)
  const [source,setSource]=useState(false)
  const markdown=(context?.o.kind==='document'||context?.o.kind==='note') && text.length<=120000
  const [line,setLine] = useState<number>()
  const active = React.useRef<HTMLDivElement>(null)
  const [syntax,setSyntax]=useState<typeof import('prism-react-renderer')>()
  const highlight=context?.o.kind==='code' && text.length<=120000 && /\.(js|jsx|mjs|ts|tsx|css|py|html?)$/i.test(context.o.title)
  useEffect(()=>{
    if(!highlight)return
    let current=true
    void import('prism-react-renderer').then(module=>{if(current)setSyntax(module)}).catch(()=>{})
    return ()=>{current=false}
  },[highlight])
  const lines = React.useMemo(() => text.split('\n',max+1),[text,max])
  const hits = React.useMemo(() => {
    const term = query.toLowerCase()
    return term ? lines.slice(0,max).flatMap((l,i) => l.toLowerCase().includes(term) ? [i] : []) : []
  },[lines,query,max])
  const index = hits.length ? match % hits.length : 0
  const selected = query?hits[index]:line
  const showOutline=!!context
  const outline=React.useMemo(()=>{
    if(!showOutline)return []
    const rows=[]
    for(let i=0;i<Math.min(max,lines.length) && rows.length<200;i++){
      const rawLine=lines[i].trim()
      const name=markdown?rawLine.slice(0,320).replace(/^(?:#+|[-*+>])\s+/,'').replace(/!?\[([^\]]*)\]\([^)]*\)/g,'$1').replace(/\*\*|__|~~|\x60/g,''):rawLine
      if(name && (!rows.length || /^(?:#+\s|@@|diff --git|(?:export\s+)?(?:async\s+)?(?:def|function|class|interface|type|const)\s|[A-Z][^:]{1,50}:$)/.test(rawLine) || i%40===0 || (prose && !lines[i-1]?.trim())))
        rows.push({id:String(i),name:name.slice(0,100),detail:'Line '+(i+1)})
    }
    return rows
  },[showOutline,lines,max,prose,markdown])
  useEffect(() => {
    if (inspect && selected!==undefined) active.current?.scrollIntoView({block:'center',inline:'nearest'})
  },[inspect,selected,spatial])
  const renderLines = (colored?:React.ReactNode[]) => (
    <pre className={prose?s.prose:"ifr-code"} onClick={context?e=>{
      const row=(e.target as Element).closest('[data-line]')
      if(row && !window.getSelection()?.toString()){setQuery('');setLine(Number(row.getAttribute('data-line')))}
    }:undefined} style={wrap ? {width:'100%',whiteSpace:'pre-wrap',overflowWrap:'anywhere'} : undefined}>
      {lines.slice(0,max).map((l, i) => {
        const cls = l.startsWith('+') ? 'a' : l.startsWith('-') ? 'd' : undefined
        const heading=prose && /^(#{1,3})\s+(.+)$/.exec(l)
        return <div key={i} data-heading={heading?heading[1].length:undefined} data-line={i} className={cls} ref={selected===i ? active : undefined} data-match={selected===i || undefined}>{numbered && <span className="ln">{i + 1}</span>}{colored?.[i]??(heading?heading[2]:l || ' ')}</div>
      })}
      {prose && lines.length>max && <div>{text.slice(lines.slice(0,max).join('\n').length+1)}</div>}
    </pre>
  )
  const ext=context?.o.title.split('.').pop()?.toLowerCase()??''
  const language=({js:'javascript',mjs:'javascript',ts:'typescript',py:'python',html:'markup',htm:'markup'} as Record<string,string>)[ext]??ext
  const reading=markdown && !source && !query && selected===undefined
  const content=reading?proseView(text):highlight&&syntax?<syntax.Highlight code={text} language={language} theme={syntax.themes.vsDark}>
    {({tokens,getTokenProps})=>renderLines(tokens.slice(0,max).map(row=>row.map((token,i)=>
      <span key={i} {...getTokenProps({token})}/>)))}
  </syntax.Highlight>:renderLines()
  if (!inspect) return content
  const controls=<>
      {extra}<input type="search" aria-label="Find in displayed lines" placeholder={prose?"Find in text":"Find in source"} value={query}
        onChange={e => { setQuery(e.target.value); setMatch(0) }}
        onKeyDown={e => {
          if (e.key==='Enter' && hits.length) setMatch((index + (e.shiftKey ? -1 : 1) + hits.length)%hits.length)
        }}/>
      <output aria-live="polite">{hits.length ? index+1 : 0} / {hits.length}</output>
      <button title="Previous matching line" disabled={!hits.length} onClick={() => setMatch((index+hits.length-1)%hits.length)}><ChevronLeft/></button>
      <button title="Next matching line" disabled={!hits.length} onClick={() => setMatch((index+1)%hits.length)}><ChevronRight/></button>
      {markdown && <button onClick={()=>{setLine(undefined);setQuery('');setSource(reading)}}>{reading?'Source':'Read'}</button>}
      {!reading && <button aria-pressed={wrap} onClick={() => setWrap(!wrap)}>Wrap</button>}
  </>
  const section=Math.max(0,outline.reduce((hit,item,i)=>Number(item.id)<=(selected??0)?i:hit,0))
  const readout=(lines.length>max ? (prose?'Search covers first ':'Showing first ')+max+' lines' : lines.length+' lines')+' / Read only'
  if(!context)return <div className={ui.studio} style={{width:'100%'}} data-hit="plate-control">
    <div className={ui.tools}>{controls}</div>
    <div className={ui.source}>{content}</div>
    <div className={ui.bar}>{readout}</div>
  </div>
  const {o,projectId}=context
  const raw=['cad','frame','animation'].includes(o.kind)
  const label=o.kind==='pdf'?'PDF text':o.kind[0].toUpperCase()+o.kind.slice(1)
  return <Studio projectId={projectId} o={o} label={label} icon={prose?<FileText/>:<Code2/>}
    target={selected===undefined?o.title:'Line '+(selected+1)}
    anchor={selected===undefined?undefined:{type:'line',value:selected+1}}
    tools={<>{!!outline.length&&<DepthButton active={spatial} label="Sections" onClick={()=>setSpatial(!spatial)}/>}{controls}</>} leftTitle="Outline"
    left={<Navigator items={outline} placeholder="Find a section" active={String(selected)}
      onSelect={id=>{setQuery('');setLine(Number(id))}}/>}
    rightTitle="Selection" right={<section className={s.section}>
      <strong>{selected===undefined?o.title:'Line '+(selected+1)}</strong>
      <p>{selected===undefined?'Choose a section, find text or click a line to attach a request.':lines[selected]?.slice(0,600)}</p>
      {raw && <p>Raw data only. The {o.kind} editor is unavailable.</p>}
      {o.status && <small>{o.status}</small>}{context.issue && <p>{context.issue}</p>}
    </section>}
    footer={<span>{readout}</span>}>
    {spatial&&outline.length?<Deck index={section} count={outline.length} unit={prose?'Section':'Source'}
      select={i=>{setQuery('');setLine(Number(outline[i].id))}} close={()=>setSpatial(false)} read={i=>{
        const start=Number(outline[i].id)
        return {title:outline[i].name,caption:outline[i].detail,content:lines.slice(start+1,Math.min(start+14,Number(outline[i+1]?.id??max))).join('\n').slice(0,900)}
      }}/>:<div className={ui.source} style={reading?{padding:'16px 22px 56px'}:undefined}>{content}</div>}
  </Studio>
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
function ProjectPreview({projectId,port}:{projectId:string;port:number}){
  const [url,setUrl]=useState<string>()
  useEffect(()=>{
    let active=true
    boardApi.preview(projectId,port).then(p=>{if(active)setUrl(p.url)}).catch(()=>{if(active)setUrl('')})
    return ()=>{active=false}
  },[projectId,port])
  if(!url)return <div className="ifr-text">{url===undefined?'Checking project port...':'This project port is offline.'}</div>
  if(!('credentialless' in HTMLIFrameElement.prototype))return <div className="ifr-text">Private preview unavailable. Use a preview screenshot.</div>
  return <iframe sandbox="allow-scripts" referrerPolicy="no-referrer" {...{credentialless:''}}
    title={`Project preview on port ${port}`} style={{width:'100%',height:'100%',border:0}} src={url}/>
}

function PageFrame({ html, live, inside,projectId,o }: {projectId:string;o:BoardObject; html: string; live: boolean; inside:boolean }) {
  const [spatial,setSpatial]=useState(false)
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
  const device=source?'HTML source':width?width+' px preview':'Live preview'
  return <Studio label="Page" icon={<Monitor/>} projectId={projectId} o={o}
    target={device} anchor={{type:'part',value:{view:device}}}
    tools={<>
      <DepthButton active={spatial&&!source} label="Perspective" onClick={()=>{setSpatial(!spatial||source);setSource(false)}}/>
      <button aria-pressed={!width && !source} onClick={() => { setWidth(0); setSource(false) }}>Fit</button>
      {([[390,Smartphone],[820,Tablet],[1440,Monitor]] as const).map(([w,Icon]) =>
        <button key={w} title={w+' px'} aria-pressed={width===w && !source}
          onClick={() => { setWidth(w); setSource(false) }}><Icon/>{w}</button>)}
      <button className={ui.push} title="View HTML" aria-pressed={source} onClick={() => setSource(!source)}><Code2/></button>
      <button title="Restart preview" disabled={source} onClick={() => restart(revision+1)}><RotateCcw/></button>
    </>} footer={<span>{device}</span>}>
    <div className={ui.web} data-perspective={spatial} hidden={source}>
      <div style={{width:width || '100%',height:'100%',margin:'auto'}}>{frame}</div>
    </div>
    {source && <div className={ui.web}><Lines text={html} numbered max={2000} inspect/></div>}
  </Studio>
}

type CodeBinding = { code_plate?: string; code_version?: number }

function SourceRevision({ projectId, binding }: { projectId: string; binding: CodeBinding }) {
  const source = useBoardStore(s => s.boards[projectId]?.objects[binding.code_plate ?? ''])
  if (!binding.code_plate) return null
  const available = source?.kind === 'code' && !source.removed_at
  const current = available && source.head_version === binding.code_version
  return <span style={{ color: current ? 'inherit' : '#ffce88' }}>
    {available ? <a target="_blank" rel="noopener" href={'/workspace/plate?'+new URLSearchParams({project:projectId,object:source.id})}>{source.title}</a> : 'Source unavailable'} · used v{binding.code_version ?? '?'}
    {available && !current && <> · current v{source.head_version}</>}
  </span>
}

type ReelItem = { clip: string; reverse?:boolean; color?:{grade?:string}; in?: number; out: number; caption?: { headline?: string }; voice?: string; graphic_source?: CodeBinding }

/** A video plate's edit program (IRIS Reel, D14) as a timeline: one bar per item. */
function ReelProgram({ body, projectId, o, inside }: { body: string; projectId: string; o:BoardObject; inside:boolean }) {
  const [spatial,setSpatial]=useState(false)
  const [draftItems,edit]=useState<ReelItem[]>()
  const [saving,busy]=useState(false)
  const [notice,say]=useState('')
  const findRender = (suffix:string) => o.links?.find(l => l.kind==='produced' && l.to===o.id+suffix)?.to
  const finalId = inside && findRender('-export') || ''
  const draftId = inside && findRender('-draft') || ''
  const final = useBoardStore(s => s.boards[projectId]?.objects[finalId])
  const draft = useBoardStore(s => s.boards[projectId]?.objects[draftId])
  const {head: exported} = useHead(projectId,final && !final.removed_at ? final : {id:'',head_version:0} as BoardObject)
  const {head: preview} = useHead(projectId,draft && !draft.removed_at ? draft : {id:'',head_version:0} as BoardObject)
  const film = draftItems ? undefined : [exported,preview].find(v => v?.blob && v.meta?.from_version === o.head_version)
  const player = React.useRef<HTMLVideoElement>(null)
  const [index, setIndex] = useState(0)
  let prog: { reel?: number; items?: ReelItem[]; overlays?: ReelItem[]; transition?: { kind?: string }; music?: { src?: string; gain_db?:number } | null; mix?:{loudness?:number}; audio?:unknown[] } | null = null
  try { prog = JSON.parse(body) } catch { prog = null }
  if (!prog || prog.reel !== 1) return <div className="ifr-text">{body || 'No video file yet.'}</div>
  const items = draftItems ?? (Array.isArray(prog.items) ? prog.items : [])
  if (!items.length) return <div className="ifr-text">No clips yet. Add a video or animation to start this cut.</div>
  const labels = items.map((it,i) => it.caption?.headline || (it.graphic_source ? 'Graphic ' : 'Clip ') + (i+1))
  const lens = items.map(it => Math.max(0, it.out - (it.in ?? 0)))
  const total = lens.reduce((a,b) => a+b,0)
  const current = Math.min(index,items.length-1)
  const item = items[current]
  const change=(patch:Partial<ReelItem>)=>{
    player.current?.pause()
    edit(items.map((v,i)=>i===current?{...v,...patch}:v))
  }
  const save=async()=>{
    if(!draftItems||saving)return
    busy(true);say('')
    try {
      const result=await boardApi.upsert(projectId,{object_id:o.id,kind:o.kind,title:o.title,by:'user',
        base_version:o.head_version,expected_head:o.head_version,body:JSON.stringify({...prog,items:draftItems})})
      const store=useBoardStore.getState()
      if(store.boards[projectId]?.objects[o.id]?.head_version===o.head_version)
        store.applyEvent({type:'board:object_upserted',project_id:projectId,object:result.object,rev:result.rev})
    } catch(err){say((err as Error).message)}
    finally{busy(false)}
  }
  const select = (i:number) => {
    setIndex(i)
    const starts = film?.meta?.shot_starts
    if (player.current && Array.isArray(starts) && Number.isFinite(starts[i])) player.current.currentTime = starts[i]
  }
  if(!inside)return <div className="ifr-text"><strong>{items.length} shots / {total.toFixed(2)} s of source</strong>
    {labels.slice(0,10).map((label,i)=><div key={i}>{i+1}. {label}</div>)}</div>
  return <Studio projectId={projectId} o={o} label="Reel" icon={<Clapperboard/>}
    dirty={!!draftItems}
    actions={draftItems&&<>
      <button disabled={saving} onClick={()=>{edit(undefined);say('')}}>Discard</button>
      <button disabled={saving} className={s.primary} onClick={save}>Save cut</button>
    </>}
    target={labels[current]} anchor={{type:'part',value:{shot:current+1,name:labels[current]}}}
    leftTitle="Shots" left={<Navigator placeholder="Find a shot or caption" active={String(current)} onSelect={id=>select(Number(id))}
      items={items.map((it,i)=>({id:String(i),name:(i+1)+'. '+labels[i],detail:lens[i].toFixed(2)+' s',icon:it.voice?<Mic/>:<Clapperboard/>}))}/>}
    tools={<>
      <DepthButton label="Storyboard" active={spatial} onClick={()=>{player.current?.pause();setSpatial(!spatial)}}/>
          <button title="Previous shot" disabled={!current} onClick={() => select(current-1)}><ChevronLeft/></button>
          <button title="Next shot" disabled={current===items.length-1} onClick={() => select(current+1)}><ChevronRight/></button>
      <span>Shot {current+1} of {items.length}</span>
    </>}
    rightTitle="Shot details" right={
        <div className={s.section}>
          <strong>{labels[current]}</strong>
          <label>Color grade
            <select disabled={saving} value={item.color?.grade??'none'}
              onChange={e=>change({color:{...item.color,grade:e.target.value}})}>
              {['none','teal_orange','warm','cool','mono','vintage','punch','film','neon','soft'].map(grade=>
                <option key={grade} value={grade}>{grade.replace('_',' ')}</option>)}
            </select>
          </label>
          <button disabled={saving} aria-pressed={!!item.reverse} onClick={()=>change({reverse:!item.reverse})}>Reverse shot</button>
          {draftItems&&<small>Save the cut and render a new preview to see edits.</small>}
          {notice&&<p role="alert">{notice}</p>}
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
    }
    footer={<span>{film ? String(film.meta.preset || 'Export') : 'Edit list'} / {prog.transition?.kind||'Cuts'}</span>}
    timeline={<div className={s.sequence}>
      <div className={s.line}><strong>Source sequence</strong><output>{total.toFixed(2)} s</output></div>
    <div className={ui.strip} aria-label="Clips in sequence">
      {items.map((it,i) => <button key={i} aria-pressed={i===current} title={labels[i]}
        style={{flex:Math.max(.1,lens[i])}} onClick={() => select(i)}>{String(i+1).padStart(2,'0')}<span>{labels[i]}</span></button>)}
    </div>
    </div>}>
    {spatial&&<Deck count={items.length} index={current} select={select} close={()=>setSpatial(false)} unit="Shot"
      read={i=>({title:labels[i],content:[items[i].voice,items[i].clip].filter(Boolean).join('\n'),caption:lens[i].toFixed(2)+' s / '+(prog.transition?.kind||'Cut')})}/>}
    {film?.blob ? <video hidden={spatial} className={s.film} ref={player} src={boardApi.blobUrl(projectId,film.blob.sha256)}
      onTimeUpdate={e=>{
        const starts=film.meta.shot_starts
        if(!Array.isArray(starts))return
        const pos=starts.findIndex(start=>start>e.currentTarget.currentTime)
        setIndex(Math.max(0,(pos<0?starts.length:pos)-1))
      }}
      aria-label="Current cut" preload="metadata" playsInline controls/> :
      <div hidden={spatial} className={s.slate}><small>Shot {current+1} / {lens[current].toFixed(2)} s</small>
        <strong>{labels[current]}</strong><p>{draftItems?'Unsaved cut. Preview after rendering.':'Storyboard only. No current render.'}</p></div>}
  </Studio>
}

function MediaReview({ src, video, bytes,projectId,o,inside,meta }: {meta?:Record<string,unknown>;projectId:string;o:BoardObject;inside:boolean; src:string; video:boolean; bytes?:number }) {
  const [spatial,setSpatial]=useState(false)
  const player = React.useRef<HTMLMediaElement | null>(null)
  const mix=useAudioMix(projectId,o,player,meta)
  const [effects,inspect]=useState(true)
  const source=mix.src||src
  const [duration, setDuration] = useState(0)
  const [rate,setRate]=useState(1)
  const [captureError,captureNotice]=useState('')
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
    if(!video){setAt(0);setDuration(0);setWave('');setError(false);setPlaying(false)}
  },[source,video])
  useEffect(() => {
    if (video || !bytes || bytes > 16*1024*1024 || !duration || duration>180) return
    const ctrl = new AbortController()
    async function draw() {
      const response = await fetch(source,{signal:ctrl.signal})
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
      // Use one measured envelope for all contour lines so every crest stays on its timestamp.
      setWave('M'+Array.from(peaks,(v,x)=>x+' '+(-54*v/top).toFixed(1)).join('L')+'H720')
    }
    void draw().catch(() => { if (!ctrl.signal.aborted) setWave('') })
    return () => ctrl.abort()
  }, [bytes, duration, source, video])
  const stop = end ?? duration
  const seek = (t:number) => {
    const el = player.current
    if (el) el.currentTime = Math.max(0, Math.min(t, duration))
  }
  const props = {
    src:source, controls:video, preload:'metadata', onError:() => setError(true),
    onLoadedMetadata:(e:React.SyntheticEvent<HTMLMediaElement>) => {
      const length=e.currentTarget.duration
      if(Number.isFinite(length)){
        setDuration(length)
        if(start>=length-.1){setStart(0);setEnd(null)}
        else if(stop>length)setEnd(null)
      }
      e.currentTarget.playbackRate=rate
    },
    onRateChange:(e:React.SyntheticEvent<HTMLMediaElement>)=>setRate(e.currentTarget.playbackRate),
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
  const media=<div className={ui.studio} style={{width:'100%',minHeight:0}}>
    <div className={ui.preview} style={!video&&inside?{padding:0,background:"transparent"}:undefined}>
      {video ? <video {...props} ref={el => { player.current=el }} playsInline /> :
        <div className={ui.sound+(inside?' '+audioStyles.stage:'')}>
          {inside&&<AudioScope player={player} playing={playing}/>}
          {mix.notice&&<div role="alert">{mix.notice}</div>}
          {wave&&duration>0&&<AudioContours path={wave} duration={duration} start={start} stop={stop} at={at} seek={seek}/>}
          <audio {...props} ref={el => { player.current=el }} muted={muted} />
          <div className={ui.transport+' '+audioStyles.transport}>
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
  </div>
  const controls=(
    <div className={ui.strip}>
      <button disabled={!duration} onClick={() => seek(at-.1)} title="Back 0.1 seconds"><ChevronLeft/></button>
      <button disabled={!duration} onClick={() => seek(at+.1)} title="Forward 0.1 seconds"><ChevronRight/></button>
      <button disabled={stop-at<.1} onClick={() => setStart(at)}>In {start.toFixed(2)}</button>
      <button disabled={at-start<.1} onClick={() => setEnd(at)}>Out {stop.toFixed(2)}</button>
      <button aria-pressed={loop} disabled={!duration} onClick={() => { if (!loop) seek(start); setLoop(!loop) }}><Repeat/>Loop</button>
      <button onClick={() => { setStart(0); setEnd(null); setLoop(false) }}>Reset</button>
    </div>
  )
  const capture=()=>{
    const el=player.current
    if(!(el instanceof HTMLVideoElement))return
    el.pause()
    captureNotice('')
    if(el.readyState<2||el.seeking){captureNotice('Wait for the frame to load.');return}
    const canvas=document.createElement('canvas')
    canvas.width=el.videoWidth
    canvas.height=el.videoHeight
    const name=o.title+'-'+el.currentTime.toFixed(3)+'.png'
    try{
      const ctx=canvas.getContext('2d')
      if(!ctx)throw Error()
      ctx.drawImage(el,0,0)
      canvas.toBlob(blob=>{
        if(!blob){captureNotice('Frame unavailable.');return}
        const link=document.createElement('a')
        link.download=name
        link.href=URL.createObjectURL(blob)
        try{link.click()}finally{setTimeout(()=>URL.revokeObjectURL(link.href),1000)}
      },'image/png')
    }catch{captureNotice('Frame unavailable.')}
  }
  const range=<div className={s.section}>
    <strong>Selection / {(stop-start).toFixed(3)} s</strong>
    {(['In','Out'] as const).map(k=>{
      const value=k==='In'?start:stop
      return <label key={k}>{k} (seconds)
        <input key={value} type="number" step="any" disabled={duration<.1} min={k==='In'?0:start+.1}
          max={k==='In'?stop-.1:duration} defaultValue={value}
          onKeyDown={e=>{if(e.key==='Enter')e.currentTarget.blur()}}
          onBlur={e=>{
            const input=e.currentTarget,v=input.valueAsNumber
            if(!Number.isFinite(v)||!input.validity.valid){input.value=String(value);return}
            if(k==='In')setStart(v)
            else setEnd(v)
            seek(v)
          }}/>
      </label>
    })}
    <button disabled={!duration} onClick={()=>{seek(start);setLoop(true);void player.current?.play().catch(()=>setLoop(false))}}>Play selection on loop</button>
    <label>Playback speed
      <select value={rate} onChange={e=>{if(player.current)player.current.playbackRate=+e.target.value}}>
        {[.25,.5,.75,1,1.25,1.5,2].map(v=><option key={v} value={v}>{v}x</option>)}
      </select>
    </label>
    {video&&<button disabled={!duration} onClick={capture}>Save current frame as PNG</button>}
    {captureError&&<small role="alert">{captureError}</small>}
    <small>These controls affect playback only.</small>
  </div>
  if(!inside)return <div data-hit="plate-control" className={ui.studio}>{media}{controls}</div>
  return <Studio projectId={projectId} o={o} label={video?'Video':'Audio'} icon={video?<Clapperboard/>:<AudioLines/>}
    dirty={mix.dirty} actions={!video&&mix.actions}
    right={!video&&effects?mix.inspector:range} rightTitle={!video&&effects?'Mix inspector':'Review range'}
    anchor={{type:'timecode',value:start}} target={'Range '+start.toFixed(2)+' to '+stop.toFixed(2)+' s'}
    tools={<>{!video&&<>
      <button data-inspect aria-pressed={effects} onClick={()=>inspect(true)}>Effects</button>
      <button data-inspect aria-pressed={!effects} onClick={()=>inspect(false)}>Range</button>
      <small>{mix.label}</small>
    </>}{duration>0&&<DepthButton active={spatial} label="Jog" onClick={()=>setSpatial(!spatial)}/>}<output>{at.toFixed(2)} / {duration.toFixed(2)} s</output></>}
    footer={<span>{loop?'Loop':'Range'} / {(stop-start).toFixed(2)} s</span>}
    timeline={<div className={s.transport}>
      <div className={s.track}>
        <div style={{left:(duration?start/duration*100:0)+'%',width:(duration?(stop-start)/duration*100:0)+'%'}}/>
        <input type="range" aria-label="Playback position" min={0} max={duration} step={.01} disabled={!duration}
          value={at} onChange={e=>seek(+e.target.value)}/>
      </div>
      {controls}
    </div>}>{media}
    {spatial&&duration>0&&<Jog duration={duration} start={start} end={stop} at={at} seek={seek}/>}</Studio>
}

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
  const prog=React.useMemo(()=>JSON.parse(body),[body])
  if (inside) return <ImageStudio projectId={projectId} o={o} program={prog} revision={<SourceRevision projectId={projectId} binding={prog}/>}/>
  const renderId=o.links?.find(l=>l.kind==='produced' && l.to.endsWith('-render'))?.to
  return <div className={ui.studio}>
    <div className={ui.preview}><Composite program={prog} projectId={projectId}>{renderId ? <RenderPicture projectId={projectId} renderId={renderId} title={o.title} version={o.head_version}/> : 'Open to preview design'}</Composite></div>
    <div className={ui.bar}>{prog.w} × {prog.h} · {prog.layers.length} layers</div>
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
    {!missing && <a target="_blank" rel="noopener" href={'/workspace/plate?'+new URLSearchParams({project:projectId,object:binding.design||binding.plate})}> Open source</a>}
    {status && <> · {status}</>}
  </small>
}

type Surface = {roughness?:number; clearcoat?:number}
const surfaceChoices: [string,Surface][] = [
  ['Matte',{roughness:.85,clearcoat:0}], ['Polish',{roughness:.16,clearcoat:0}], ['Clear coat',{clearcoat:1}],
]

function SceneProgram({projectId,o,body,inside}:{projectId:string; o:BoardObject; body:string; inside:boolean}) {
  const [live,setLive]=useState(true)
  const [spatial,setSpatial]=useState(false)
  const [source,setSource] = useState(false)
  const [selection,select] = useState('')
  const [panel,setPanel]=useState<'Lighting'|'Object'|'Review'>('Lighting')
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
    setSpatial(false);setSource(false);setNotice('');setFrame('');setFinish(change);setTrial(mode)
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
  const viewport=(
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
  )
  if (!inside) return viewport
  if (live) return <SceneLens key={o.head_version} projectId={projectId} o={o} original={p as unknown as Program} review={()=>setLive(false)}/>
  const choose=(id:string)=>{if(saving)return;if(finish && finish.part!==id)closePreview();select(id);setPanel('Object')}
  return <Studio projectId={projectId} o={o} label="Scene" icon={<Box/>} dirty={!!trial && changed}
    target={part?.id} anchor={part?{type:'part',value:{id:part.id}}:undefined}
    leftTitle="Scene contents" left={<>
      <Navigator active={part?.id} placeholder="Find an object or light"
        items={parts.map(item=>({id:item.id,name:item.id,icon:p.lights.includes(item)?<Lightbulb/>:<Box/>,
          detail:(item.shape??item.type??'Object')+(item.image?' / mapped':'')+(item.height_map?' / relief':'')}))}
        onSelect={choose}/>
      <section className={s.section}><strong>Camera</strong><p>{Number(p.camera?.fov??40)} degrees FOV</p>
        <p>{Number(p.w)} x {Number(p.h)} px / {Number(p.fps)} fps</p><small>{count}</small></section>
    </>}
    tools={<>
      <button disabled={busy||!!trial} onClick={()=>setLive(true)}>Live studio</button>
      <button aria-pressed={!source&&!spatial} onClick={()=>{setSource(false);setSpatial(false)}}>Scene</button>
      <DepthButton active={spatial&&!source} label="Orbit" onClick={()=>{setSource(false);setSpatial(!spatial||source)}}/>
      <button aria-pressed={source} onClick={()=>setSource(true)}><Code2/>Source</button>
      <button data-inspect onClick={()=>{setPanel('Lighting');setSource(false);setSpatial(false)}}><Lightbulb/>Lighting</button>
    </>}
    right={<>
      <div className={s.tabs}>{(['Object','Lighting','Review'] as const).map(v=>
        <button key={v} aria-pressed={panel===v} onClick={()=>setPanel(v)}>{v}</button>)}</div>
      {panel==='Object'?<>
        {part && <div className={ui.telemetry}>
          <strong>{part.id}</strong>
          {Array.isArray(part.position) && <div>XYZ　{part.position.map(Number).join(' / ')}</div>}
          {Array.isArray(part.rotation) && <div>Rotation　{part.rotation.map(Number).join('° / ')}°</div>}
          {part.height_map && <div>Depth　{Number(part.relief??.2)} · {(Number(part.segments??128)+1)**2} vertices</div>}
        </div>}
        {part && <div className={ui.lighting}>
              {part.image_source?.plate && <TextureRevision projectId={projectId} binding={part.image_source} label="Color"/>}
              {part.height_map_source?.plate && <TextureRevision projectId={projectId} binding={part.height_map_source} label="Height"/>}
              {part.normal_map_source?.plate && <TextureRevision projectId={projectId} binding={part.normal_map_source} label="Normal"/>}
              {part.roughness_map_source?.plate && <TextureRevision projectId={projectId} binding={part.roughness_map_source} label="Roughness"/>}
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
          {!editable && <span>{part.type || part.shape} / Select a solid surface to adjust its finish.</span>}
        </div>}
      </>:panel==='Lighting'?<section className={ui.lighting} aria-label="Lighting preview">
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
              setNotice('');setSpatial(false);setSource(false);setFrame('');setContact(e.target.checked);setTrial(trial??current)
            }}/>
            <span>Contact shading<small>Darken edges where surfaces meet.</small></span>
          </label>
      </section>:<>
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
        {(trial||!review)&&<section className={s.section}><p>{trial?'Close the trial to inspect the saved render.':'No detail inspection for this version.'}</p></section>}
      </>}
    </>}
    footer={<span>{trial?label(trial):url?preview?.seconds?'Clip':'Frame':'No current render'}</span>}
    timeline={!source && !trial && review?.before_sha && review.after_sha?<div>
        {!trial && review?.before_sha && review.after_sha && <div className={ui.bar}>
          <button aria-pressed={!proof} onClick={()=>setProof('')}>Playback</button>
          <button aria-pressed={proof==='before'} onClick={()=>setProof('before')}>Render 1:1</button>
          <button aria-pressed={proof==='after'} onClick={()=>setProof('after')}>Encoded 1:1</button>
          <output>{Number(review.time).toFixed(2)} s</output>
        </div>}
    </div>:undefined}>
    {source?<Lines text={body} numbered max={2000} inspect/>:spatial?<SceneMap parts={parts} active={part?.id} pick={choose}/>:viewport}
    {trial && !spatial && !source && <div className={s.dock}>
      <span className={s.mono}>{changed?'Unsaved trial':'Saved lighting'}</span>
      <button disabled={saving} onClick={closePreview}>Close preview</button>
          {trial && changed && frame && <button className={s.primary} disabled={busy} onClick={saveLighting}>
            {saving?'Saving…':finish?'Save as new version':'Save lighting as new version'}
          </button>}
    </div>}
    {notice && <span className={s.toast} role="alert">{notice}</span>}
  </Studio>
}

function Picture({o,projectId,src}:{o:BoardObject;projectId:string;src:string}){
  const [spatial,setSpatial]=useState(false)
  const [channel,setChannel]=useState('Red')
  const [scale,setScale]=useState(0)
  const [size,setSize]=useState<number[]>()
  const [error,setError]=useState(false)
  return <Studio label={o.kind==='diagram'?'Diagram':'Image'} icon={<ImageIcon/>} o={o} projectId={projectId}
    tools={<>{size&&<DepthButton active={spatial} label="Channels" onClick={()=>setSpatial(!spatial)}/>}{[0,1,2,4].map(value=><button key={value} aria-pressed={scale===value}
      onClick={()=>{setSpatial(false);setScale(value)}}>{value?value*100+'%':'Fit'}</button>)}</>}
    footer={size?<span>{size.join(' x ')} px</span>:null}>
    {size&&<LayerSpace open={spatial} ratio={size[0]/size[1]} active={channel} onPick={setChannel} onClose={()=>setSpatial(false)}
      layers={['Red','Green','Blue'].map((name,i)=>({id:name,name,art:<div className={s.channel} style={{background:['#f00','#0f0','#00f'][i]}}>
        <img src={src} alt={name}/></div>}))}/>}
    <div className={s.picture} inert={spatial} tabIndex={0}>
      {error?<span role="alert">This image could not be displayed.</span>:<img src={src} alt={o.title}
        style={scale && size?{width:size[0]*scale,maxWidth:'none',maxHeight:'none'}:undefined}
        onLoad={e=>setSize([e.currentTarget.naturalWidth,e.currentTarget.naturalHeight])} onError={()=>setError(true)}/>}
    </div>
  </Studio>
}

// Keep viewer failures local to the body. The header and comments remain usable.
class PlateBoundary extends React.Component<{ o: BoardObject; onViewer?: PlateProps['onViewer']; children: React.ReactNode }> {
  state = { failed: false }
  componentDidCatch() { this.props.onViewer?.(null) }
  static getDerivedStateFromError() { return { failed: true } }
  componentDidUpdate(previous: Readonly<{ o: BoardObject }>) {
    if (this.state.failed && previous.o.head_version !== this.props.o.head_version) {
      this.setState({ failed: false })
    }
  }
  render() {
    if (!this.state.failed) return this.props.children
    const { o } = this.props
    return (
      <div className="ifr-err" role="alert">
        <span>Could not display {o.kind} v{o.head_version}. Your work is still on the board.</span>
        <button type="button" data-hit="plate-control" onClick={() => this.setState({ failed: false })}>Retry viewer</button>
      </div>
    )
  }
}

function Body({ projectId, o, inside, pageLive, onViewer }: { onViewer?: PlateProps['onViewer']; projectId: string; o: BoardObject; inside: boolean; pageLive: boolean }) {
  const { head, error, retry } = useHead(projectId, o)
  const started = React.useRef<number | undefined>(undefined)
  if (started.current === undefined) started.current = performance.now()
  const ready = head !== undefined || o.head_version < 1
  useEffect(() => {
    if ((!ready && !error) || started.current === undefined || started.current < 0) return
    onViewer?.(error ? null : performance.now() - started.current)
    started.current = -1
  }, [ready, error, onViewer])
  if (error) {
    return <div className="ifr-err">Could not read this object: {error}<button data-hit="plate-control" onClick={retry}>Retry</button></div>
  }
  if (head === undefined && o.head_version > 0) {
    return <div className="ifr-progress" aria-label="loading"><i /></div>      // REQ-21 AC3: progress on the plate
  }
  const body = head?.body ?? ''
  const reader=(text:string,issue?:string)=><Lines key={o.id+':'+o.head_version} text={text} numbered={o.kind==='code'}
    max={2000}
    inspect context={{o,projectId,issue}}/>
  switch (viewerFor(o)) {
    case 'code':
    case 'file':
    case 'terminal':
      if(inside)return reader(body)
      return <Lines text={body} numbered={o.kind === 'code'} max={inside ? 2000 : 40} inspect={inside}/>
    case 'data':
      return inside?<DataTable key={o.id+o.head_version} text={body} o={o} projectId={projectId}/>:<Lines text={body} numbered={false} max={40}/>
    case 'diff':
      if(inside && head)return reader(diffText(head))
      return head ? <Lines text={diffText(head)} numbered={false} max={inside ? 2000 : 24} inspect={inside} /> : null
    case 'note':
      if(inside)return reader(body)
      return <div className="ifr-voice">{proseView(body.slice(0,1200))}</div>
    case 'document':
      if(!inside)return proseView(body.slice(0,1200))
      if(body)return reader(body)
      return <div className="ifr-text">No readable text for this revision.</div>
    case 'pdf':
      if(inside && body)return reader(body)
      if(inside)return <div className="ifr-text">No readable text for this revision.</div>
      return <div className="ifr-text">{inside ? body : body.slice(0, 1200)}</div>
    case 'image':
    case 'diagram':
      if (isDesignProgram(body)) return <DesignProgram key={projectId+o.id+o.head_version} body={body} projectId={projectId} o={o} inside={inside && head?.n===o.head_version} />
      if (inside && head?.n===o.head_version && body.trimStart().startsWith('<svg') && body.includes('data-layer=')) return <Drawing projectId={projectId} o={o} body={body} />
      // SVG stays in an image element so embedded scripts cannot run.
      {
        const src=head?.blob?boardApi.blobUrl(projectId,head.blob.sha256):body.startsWith('data:image/')?body:
          body.trimStart().startsWith('<svg')?'data:image/svg+xml;charset=utf-8,'+encodeURIComponent(body):''
        if(!src)return inside?reader(body):<Lines text={body} numbered={false} max={40}/>
        if(!inside)return <img alt={o.title} src={src} style={{maxWidth:'100%',borderRadius:8}}/>
        return <Picture key={o.id+o.head_version} o={o} projectId={projectId} src={src}/>
      }
    case 'video':
      if (inside && head?.blob) return <MediaReview projectId={projectId} o={o} inside={inside} key={head.blob.sha256} video src={boardApi.blobUrl(projectId,head.blob.sha256)}/>
      // T5.1 first slice: the player (seek works: the blob route answers Range requests)
      if (head?.blob) return (
        <video data-hit="plate-control" controls preload="metadata" playsInline src={boardApi.blobUrl(projectId, head.blob.sha256)}
          style={{ width: '100%', maxHeight: '100%', borderRadius: 8, background: '#000' }} />
      )
      return <ReelProgram key={JSON.stringify([projectId,o.id,o.head_version])} body={body} projectId={projectId} o={o} inside={inside} />
    case 'audio':
      if (head?.blob) return <MediaReview projectId={projectId} o={o} inside={inside} key={JSON.stringify([projectId,o.id,o.head_version,inside])} video={false} meta={head.meta}
        bytes={inside || (head.blob.mime==='audio/wav' && head.blob.bytes<=2*1024*1024) ? head.blob.bytes : undefined}
        src={boardApi.blobUrl(projectId,head.blob.sha256)}/>
      return <div className="ifr-text">{body || 'No audio file yet.'}</div>
    case 'cad':
      if (!inside) return <div className="ifr-text"><strong>{o.title}</strong><p>Forge / mm</p>
        <p>Step inside to orbit, measure or edit the solid.</p></div>
      return <React.Suspense fallback={<div>Opening Forge...</div>}>
        <ForgeStudio key={o.id + ':' + o.head_version} projectId={projectId} o={o} body={body} meta={head?.meta ?? {}}/>
      </React.Suspense>
    case 'model3d':
      return <SceneProgram key={`${projectId}:${o.id}:${o.head_version}:${inside}`} projectId={projectId} o={o} body={body} inside={inside && head?.n===o.head_version}/>
    case 'page':
      if(typeof head?.meta?.preview_port==='number')return pageLive
        ? <ProjectPreview key={projectId+':'+head.meta.preview_port} projectId={projectId} port={head.meta.preview_port}/>
        : <div className="ifr-text">Project preview on port {head.meta.preview_port} - Step inside to run it</div>
      // On the stage (a film) a page also runs when the camera is close to it or it is selected:
      // B22 filmed "Open it - and it runs" over an empty page plate. Bounded: never at the far level.
      return <PageFrame projectId={projectId} o={o} html={body} live={pageLive} inside={inside} />
    case 'task': {
      const brief = body || o.title
      const goal = taskSummary(brief) || plateTitle(o)
      const reason = o.status === 'review' || o.status === 'missing' ? head?.meta?.reason : null
      const issue = typeof reason === 'string' ? reason.trim() : ''
      if(inside)return reader(brief,issue)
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
      if(inside && body)return reader(body)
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
  onViewer?: (elapsed: number | null) => void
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
  const prompts=useBoardStore(s=>{
    const turn=s.liveBoardTurn
    return turn?.projectId===p.projectId && (turn.objectId ? turn.objectId===o.id : o.source.turn_id===turn.turnId) ? turn.prompts : undefined
  })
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
          {!!prompts?.length && <div data-hit="plate-control">{prompts}</div>}
          {p.level !== 'far' && (
            <PlateBoundary o={o} onViewer={p.onViewer}>
              <Body onViewer={p.onViewer} projectId={p.projectId} o={o} inside={p.inside}
                pageLive={p.inside || (!!p.livePages && (p.selected || p.level === 'near'))} />
            </PlateBoundary>
          )}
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
