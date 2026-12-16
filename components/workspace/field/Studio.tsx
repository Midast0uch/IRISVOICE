'use client'

import React, { useEffect, useRef, useState } from 'react'
import { useBoardStore } from '@/stores/boardStore'
import { History, ArrowUp, Maximize2, Minimize2, PanelLeft, PanelRight, Search, Sparkles, X } from 'lucide-react'
import { boardApi, sendCommentNow, type BoardObject, type CommentThread } from '@/lib/workspace/boardApi'
import s from './Studio.module.css'

// Stable star positions across plate changes, without an animation loop.
const sky=Array.from({length:3},(_,depth)=>{
  let seed=427+depth
  function draw(){seed=(seed*16807)%2147483647;return seed/2147483647}
  return Array.from({length:[500,190,44][depth]},()=>`M${Math.round(1200*draw())} ${Math.round(800*draw())}h.1`).join('')
})

const Firmament=React.memo(function Firmament(){
  return <svg className={s.sky} viewBox="0 0 1200 800" preserveAspectRatio="xMidYMid slice" role="presentation" aria-hidden>
    {sky.map((d,i)=><path key={i} d={d} stroke={i===1?'var(--accent)':'#e5f6ff'} strokeLinecap="round"
      strokeWidth={[.9,1.4,2][i]} opacity={[.36,.55,.8][i]}/>)}
  </svg>
})

type Context = { projectId:string; o:BoardObject; target?:string; anchor?:CommentThread['anchor'] }
type Props = Context & {
  label:string; icon:React.ReactNode; tools?:React.ReactNode; actions?:React.ReactNode
  left?:React.ReactNode; leftTitle?:string; right?:React.ReactNode; rightTitle?:string
  children:React.ReactNode; footer?:React.ReactNode; timeline?:React.ReactNode
  dirty?:boolean
}

export function Navigator({items,active,onSelect,placeholder='Find a layer'}:{
  items:{id:string;name:string;detail?:string;icon?:React.ReactNode;action?:React.ReactNode}[]
  active?:string;onSelect:(id:string)=>void;placeholder?:string
}) {
  const [query,setQuery]=useState('')
  const shown=items.filter(i=>i.name.toLowerCase().includes(query.trim().toLowerCase()))
  return <>
    <label className={s.search}><Search/><input type="search" placeholder={placeholder} aria-label={placeholder} value={query} onChange={e=>setQuery(e.target.value)}/></label>
    <div className={s.rows}>
      {shown.map(item=><div key={item.id} className={s.row} data-current={active===item.id}>
        <button type="button" onClick={()=>onSelect(item.id)} aria-pressed={active===item.id} title={item.name}>
          {item.icon}<span>{item.name}{item.detail && <small>{item.detail}</small>}</span>
        </button>
        {item.action}
      </div>)}
      {!shown.length && <p className={s.note}>{items.length?'No matches':'No items yet'}</p>}
    </div>
  </>
}

function Ask({projectId,o,target,anchor,dirty}:Context & {dirty?:boolean}) {
  const [text,setText]=useState('')
  const [status,setStatus]=useState('')
  const [busy,setBusy]=useState(false)
  const [open,setOpen]=useState(false)
  const trigger=useRef<HTMLButtonElement>(null)
  const close=()=>{setOpen(false);trigger.current?.focus()}
  const send=async(e:React.SyntheticEvent,now=false)=>{
    e.preventDefault()
    if (!text.trim() || busy || dirty) return
    setBusy(true)
    try {
      const thread=await boardApi.comment(projectId,o.id,text.trim(),anchor,now,o.head_version)
      const store=useBoardStore.getState()
      if(!store.boards[projectId]?.comments[thread.id])
        store.applyEvent({type:'board:comment_added',project_id:projectId,thread})
      setStatus(now?'Sent. IRIS answers in the chat and on this plate.':'Comment saved on v'+thread.version+' for the next IRIS turn.')
      setText('')
      if(now)sendCommentNow(projectId,thread)
    } catch(err) {setStatus((err as Error).message)}
    finally {setBusy(false)}
  }
  return <div className={s.ask} onKeyDown={e=>{if(e.key==='Escape'){e.stopPropagation();close()}}}>
    <button ref={trigger} aria-expanded={open} aria-label="Ask IRIS about selection" onClick={()=>setOpen(!open)} title="Ask IRIS about selection"><Sparkles/><span>Ask IRIS about {target || 'this plate'}…</span><ArrowUp/></button>
    {open && <form className={s.prompt} onSubmit={send}>
      <div><Sparkles/><strong>{target || o.title} · v{o.head_version}</strong><button type="button" aria-label="Close request" onClick={close}><X/></button></div>
      <textarea autoFocus aria-label="Request for IRIS" placeholder="What should change here?" value={text} onChange={e=>{setText(e.target.value);setStatus('')}} disabled={busy}/>
      <div><span role="status">{dirty?'Apply or discard your draft first.':status || 'Attach a comment for the next project turn.'}</span>
        <button type="button" disabled={dirty||busy||!text.trim()} onClick={e=>void send(e,true)} title="IRIS answers now, in this project's chat">Send now</button>
        <button className={s.primary} disabled={dirty||busy||!text.trim()} aria-label="Add comment" style={{marginLeft:0}} title="Waits for the next IRIS turn"><ArrowUp/></button></div>
    </form>}
  </div>
}

function Review({projectId,o,onClose}:Context & {onClose:()=>void}){
  const board=useBoardStore(state=>state.boards[projectId])
  const dialog=useRef<HTMLDialogElement>(null)
  useEffect(()=>{dialog.current?.showModal()},[])
  const threads=Object.values(board?.comments??{}).filter(t=>t.object_id===o.id)
  const outgoing=o.links??[]
  const incoming=Object.values(board?.objects??{}).filter(item=>!item.removed_at && item.id!==o.id &&
    item.links?.some(link=>link.to===o.id) && !outgoing.some(link=>link.to===item.id))
  return <dialog ref={dialog} className={s.review} aria-label="Plate review" onClose={onClose}
    onKeyDown={e=>e.stopPropagation()}>
    <div className={s.heading}><strong>{o.title} / v{o.head_version}</strong>
      <button aria-label="Close review" onClick={()=>dialog.current?.close()}><X/></button></div>
    <section className={s.section}>
      <strong>Related plates</strong>
      {!outgoing.length&&!incoming.length&&<p>No linked plates.</p>}
      {[...outgoing,...incoming.map(item=>({to:item.id,kind:'linked here'}))].map(({to,kind})=>{
        const item=board?.objects[to]
        if(!item||item.removed_at)return <small key={kind+to}>{kind} / unavailable</small>
        return <a key={kind+to} target="_blank" rel="noopener" href={'/workspace/plate?'+new URLSearchParams({project:projectId,object:to})}>
          {item.title} / v{item.head_version} <small>{item.kind} / {kind}</small></a>
      })}
    </section>
    <section className={s.section}>
      <strong>Requests and comments</strong>
      {!threads.length&&<p>Use Ask IRIS to attach a request to your selection.</p>}
      {threads.map(t=>{
        const value=t.anchor.value
        const part=value && typeof value==='object'?value as Record<string,unknown>:undefined
        const location=part?String(part.name??part.view??part.id??t.anchor.type):
          value==null?'Plate':t.anchor.type==='timecode'?Number(value).toFixed(2)+' s':t.anchor.type+' '+String(value)
        return <details open={t.version===o.head_version && t.state!=='resolved'} key={t.id}>
          <summary>{location}{typeof part?.row==='number'?' / Row '+part.row:typeof part?.shot==='number'?' / Shot '+part.shot:''} / v{t.version} / {t.state}</summary>
          {typeof part?.pixels==='number' && <small>{part.pixels.toLocaleString()} shared pixels</small>}
          {t.messages.map((message,i)=><p key={i}><strong>{message.by==='agent'?'IRIS':'You'}</strong> {message.text}</p>)}
        </details>
      })}
    </section>
  </dialog>
}

export function Studio({label,icon,left,leftTitle='Layers',right,rightTitle='Inspector',tools,actions,footer,timeline,children,...context}:Props) {
  const comments=useBoardStore(state=>state.boards[context.projectId]?.comments)
  const count=React.useMemo(()=>Object.values(comments??{}).filter(t=>t.object_id===context.o.id&&t.state!=='resolved').length,[comments,context.o.id])
  const [review,setReview]=useState(false)
  const [leftOpen,toggleLeft]=useState(true)
  const [rightOpen,toggleRight]=useState(true)
  const [drawer,setDrawer]=useState<'left'|'right'|null>(null)
  const [focus,setFocus]=useState(false)
  const [narrow,setNarrow]=useState(false)
  const root=useRef<HTMLDivElement>(null)
  const exit=useRef<HTMLButtonElement>(null)
  const clean=useRef<HTMLButtonElement>(null)
  const leftToggle=useRef<HTMLButtonElement>(null)
  const rightToggle=useRef<HTMLButtonElement>(null)
  useEffect(()=>{
    const observer=new ResizeObserver(([entry])=>setNarrow(entry.contentRect.width<870))
    observer.observe(root.current!)
    return ()=>observer.disconnect()
  },[])
  const showLeft=!focus && !!left && (narrow?drawer==='left':leftOpen)
  const showRight=!focus && !!right && (narrow?drawer==='right':rightOpen)
  const dismiss=()=>{(drawer==='left'?leftToggle:rightToggle).current?.focus();setDrawer(null)}
  const view=(on:boolean)=>{
    setFocus(on);setDrawer(null)
    requestAnimationFrame(()=> (on?exit:clean).current?.focus())
  }
  return <div className={s.studio} data-hit="plate-control" ref={root} data-focus={focus} data-narrow={narrow}
    onKeyDown={e=>{
      if(e.key==='Escape' && (focus || narrow && drawer)){e.stopPropagation();if(focus)view(false);else dismiss()}
    }}>
    <Firmament/>
    <header hidden={focus} className={s.header}>
      <div className={s.brand}><span className={s.signal}>{icon}</span><strong>{label}</strong><small>v{context.o.head_version}</small></div>
      <div className={s.tools} onClick={e=>{if((e.target as Element).closest("[data-inspect]")){toggleRight(true);if(narrow)setDrawer("right")}}}>{tools}</div>
      <div className={s.actions}>{actions}
        <button title="Related plates and comments" aria-label="Plate review" onClick={()=>setReview(true)}><History/>{count>0&&<span className={s.count}>{count}</span>}</button>
        {left && <button aria-label={leftTitle} title={leftTitle} ref={leftToggle} aria-expanded={showLeft} onClick={()=>narrow?setDrawer(showLeft?null:'left'):toggleLeft(!leftOpen)}><PanelLeft/></button>}
        {right && <button aria-label={rightTitle} title={rightTitle} ref={rightToggle} aria-expanded={showRight} onClick={()=>narrow?setDrawer(showRight?null:'right'):toggleRight(!rightOpen)}><PanelRight/></button>}
        <button title="Focus view" aria-label="Focus view" ref={clean} onClick={()=>view(true)}><Maximize2/></button>
      </div>
    </header>
    <div className={s.body}>
      {narrow && drawer && !focus && <button className={s.scrim} aria-label="Dismiss panel" onClick={dismiss}/>}
      {left && <aside hidden={!showLeft} className={s.left} aria-label={leftTitle}>
        <div className={s.heading}>{leftTitle}{narrow&&<button aria-label="Close panel" onClick={dismiss}><X/></button>}</div>
        <div className={s.scroll} onClick={e=>{if(narrow && (e.target as Element).closest('[data-current] > button:first-child')) dismiss()}}>{left}</div>
      </aside>}
      <div className={s.center}>
        <div className={s.stage}>{children}</div>
        {focus && <button className={s.exit} ref={exit} onClick={()=>view(false)}><Minimize2/>Exit focus</button>}
        <div className={s.footer} hidden={focus}><Ask key={JSON.stringify([context.o.id,context.o.head_version,context.anchor])} {...context}/><div>{footer}</div></div>
      </div>
      {right && <aside hidden={!showRight} className={s.right} aria-label={rightTitle}>
        <div className={s.heading}>{rightTitle}{narrow&&<button aria-label="Close panel" onClick={dismiss}><X/></button>}</div>
        <div className={s.scroll}>{right}</div>
      </aside>}
    </div>
    {review && <Review {...context} onClose={()=>setReview(false)}/>}
    {timeline && <div hidden={focus} className={s.timeline}>{timeline}</div>}
  </div>
}
