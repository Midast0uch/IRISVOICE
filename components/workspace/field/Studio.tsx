'use client'

import React, { useEffect, useRef, useState } from 'react'
import { ArrowUp, Maximize2, Minimize2, PanelLeft, PanelRight, Search, Sparkles, X } from 'lucide-react'
import { boardApi, type BoardObject, type CommentThread } from '@/lib/workspace/boardApi'
import s from './Studio.module.css'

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
  const send=async(e:React.FormEvent)=>{
    e.preventDefault()
    if (!text.trim() || busy || dirty) return
    setBusy(true)
    try {
      const thread=await boardApi.comment(projectId,o.id,text.trim(),anchor)
      setStatus('Comment saved on v'+thread.version+' for the next IRIS turn.')
      setText('')
    } catch(err) {setStatus((err as Error).message)}
    finally {setBusy(false)}
  }
  return <div className={s.ask} onKeyDown={e=>{if(e.key==='Escape'){e.stopPropagation();close()}}}>
    <button ref={trigger} aria-expanded={open} aria-label="Ask IRIS about selection" onClick={()=>setOpen(!open)} title="Ask IRIS about selection"><Sparkles/><span>Ask IRIS</span></button>
    {open && <form className={s.prompt} onSubmit={send}>
      <div><Sparkles/><strong>{target || o.title} · v{o.head_version}</strong><button type="button" aria-label="Close request" onClick={close}><X/></button></div>
      <textarea autoFocus aria-label="Request for IRIS" placeholder="What should change here?" value={text} onChange={e=>{setText(e.target.value);setStatus('')}} disabled={busy}/>
      <div><span role="status">{dirty?'Apply or discard your draft first.':status || 'Attach a comment for the next project turn.'}</span>
        <button className={s.primary} disabled={dirty||busy||!text.trim()} aria-label="Add comment"><ArrowUp/></button></div>
    </form>}
  </div>
}

export function Studio({label,icon,left,leftTitle='Layers',right,rightTitle='Inspector',tools,actions,footer,timeline,children,...context}:Props) {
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
    <header hidden={focus} className={s.header}>
      <div className={s.brand}>{icon}<strong>{label}</strong><small>v{context.o.head_version}</small></div>
      <div className={s.tools} onClick={e=>{if((e.target as Element).closest("[data-inspect]")){toggleRight(true);if(narrow)setDrawer("right")}}}>{tools}</div>
      <div className={s.actions}>{actions}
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
    {timeline && <div hidden={focus} className={s.timeline}>{timeline}</div>}
  </div>
}
