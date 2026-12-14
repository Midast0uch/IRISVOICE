'use client'

import React,{useLayoutEffect,useRef,useState} from 'react'
import c from './LayerSpace.module.css'

type Plane={id:string;name:string;hidden?:boolean;art:React.ReactNode}
type Props={open:boolean;layers:Plane[];active:string;ratio:number;onPick:(id:string)=>void;onClose:()=>void}
const digits=(n:number)=>String(n).padStart(2,'0')
const clamp=(v:number,min:number,max:number)=>Math.max(min,Math.min(max,v))

export function DepthMark(){
  return <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" aria-hidden>
    <path d="M2 7 13 2l9 4-11 5Z M2 12l9 4 11-5 M2 17l9 4 11-5"/>
    <path d="M11 11v10" strokeDasharray="1 2"/>
  </svg>
}

// Orthographic projection. The artwork and its callout share a projected corner.
export function LayerSpace({open,layers,active,ratio,onPick,onClose}:Props){
  const root=useRef<HTMLDivElement>(null)
  const [size,resize]=useState([0,0])
  const [phase,setPhase]=useState(0)
  const current=useRef(0)
  const [spread,separate]=useState(78)
  const [angle,turn]=useState(-24)
  const [pitch,tilt]=useState(39)
  const [hover,highlight]=useState('')
  const [solo,emphasize]=useState(false)
  const drag=useRef<{x:number;y:number;a:number;p:number;id?:string;moving:boolean}|null>(null)
  useLayoutEffect(()=>{
    const node=root.current
    if(!node)return
    const observer=new ResizeObserver(([entry])=>resize([entry.contentRect.width,entry.contentRect.height]))
    observer.observe(node)
    return ()=>observer.disconnect()
  },[])
  useLayoutEffect(()=>{
    const target=open?1:0
    const from=current.current
    if(from===target)return
    if(!open){highlight('');emphasize(false);drag.current=null}
    else root.current?.focus({preventScroll:true})
    const start=performance.now()
    const duration=window.matchMedia('(prefers-reduced-motion: reduce)').matches?0:open?710:510
    let frame=0
    function tick(now:number){
      const t=duration?clamp((now-start)/duration,0,1):1
      current.current=from+(target-from)*t*t*(3-2*t)
      setPhase(current.current)
      if(t<1)frame=requestAnimationFrame(tick)
    }
    tick(start)
    return ()=>cancelAnimationFrame(frame)
  },[open])
  const [w,h]=size
  const n=layers.length
  const compact=w<500
  const a=angle*phase*Math.PI/180, sin=Math.sin(a), cos=Math.cos(a)
  const flatten=1-(1-pitch/100)*phase
  const rail=compact?52:Math.min(174,w*.245)
  const cx=(w-rail*phase)/2
  const cy=h/2-12*phase
  const heightBudget=Math.max(100,h-110)
  const step=n<2?0:heightBudget*.69*spread/100/(n-1)*phase
  const span=step*(n-1)
  const width=Math.max(1,Math.min((w-rail*phase-48)/(cos+Math.abs(sin)/ratio),
      (h-54-phase*56-span)/flatten/(Math.abs(sin)+cos/ratio)))
  const height=width/ratio
  const right=cx+(width*cos+height*sin*clamp(sin*8,-1,1))/2
  const corner=(width*sin-height*cos*clamp(sin*8,-1,1))*flatten/2
  const activeIndex=Math.max(0,layers.findIndex(l=>l.id===active))
  const focus=hover||active
  const count=Math.max(1,Math.min(n,Math.floor(heightBudget/33)))
  const first=clamp(activeIndex-Math.floor(count/2),0,n-count)
  const gap=Math.min(64,heightBudget/count)
  const x=w-rail+6
  const move=(delta:number)=>{highlight('');emphasize(true);onPick(layers[clamp(activeIndex+delta,0,n-1)].id)}
  return <div ref={root} className={c.space} hidden={!open&&!phase} aria-label="Exploded layers" role="group" tabIndex={open?0:-1} inert={!open}
    onKeyDown={e=>{
      if(e.key==='Escape'){e.stopPropagation();onClose()}
      if((e.target as Element).closest('input'))return
      if(e.key==='ArrowLeft'||e.key==='ArrowRight'){
        e.preventDefault();e.stopPropagation()
        const delta=e.key==='ArrowLeft'?-5:5
        if(e.shiftKey)tilt(p=>clamp(p+delta,19,78))
        else turn(a=>clamp(a+delta,-50,50))
      }
      if(e.key==='ArrowUp'||e.key==='ArrowDown'){e.preventDefault();e.stopPropagation();move(e.key==='ArrowUp'?-1:1)}
    }}>
    {!!w && !!n && (open||!!phase) && <>
      <div className={c.sky} style={{opacity:phase}}/>
      <svg className={c.orbit} role="presentation" viewBox={'0 0 '+w+' '+h} style={{opacity:phase}}>
        <g transform={'translate('+cx+' '+(cy+span/2+heightBudget*.19)+') scale(1 .22)'} fill="none" stroke="currentColor">
          {[.7,.96,1].map(r=><circle key={r} r={Math.max(1,cx-19)*r} opacity={r===1?.48:.22} strokeDasharray={r===.96?'1 6':undefined}/>)}
          <path d={'M'+(-cx+6)+' 0H'+(cx-6)} opacity=".25"/>
        </g>
      </svg>
      <div className={c.planes} onPointerDown={e=>{
        if(!e.isPrimary||e.button!==0)return
        e.currentTarget.setPointerCapture(e.pointerId)
        drag.current={x:e.clientX,y:e.clientY,a:angle,p:pitch,id:(e.target as Element).closest<HTMLElement>('[data-plane]')?.dataset.plane,moving:false}
      }} onPointerMove={e=>{
        const d=drag.current
        if(!d)return
        const dx=e.clientX-d.x,dy=e.clientY-d.y
        if(!d.moving&&Math.abs(dx)+Math.abs(dy)<4)return
        d.moving=true
        turn(clamp(d.a+dx*.32,-50,50));tilt(clamp(d.p+dy*.36,19,78))
      }} onPointerUp={()=>{
        const d=drag.current
        if(d?.id&&!d.moving){onPick(d.id);emphasize(true)}
        drag.current=null
      }} onLostPointerCapture={()=>{drag.current=null}}>
        {layers.map((l,i)=>{
          const hot=l.id===focus
          const mute=(solo||hover)&&!hot
          const y=cy+(i-(n-1)/2)*step
          return <div data-plane={l.id} key={l.id} className={c.plane}
            data-hot={hot} data-hidden={!!l.hidden}
            style={{width,height,top:y-height/2,left:cx-width/2,zIndex:hot&&(solo||hover)?n+1:n-i,
              transform:'matrix('+[cos,sin*flatten,-sin,cos*flatten,0,0].join(',')+')',
              opacity:l.hidden?.26:mute?.14:1}}>
            {!l.hidden&&<div className={c.art} style={{opacity:hot?1:1-phase*.22}}>{l.art}</div>}
          </div>
        })}
      </div>
      <svg className={c.orbit} role="presentation" style={{opacity:phase}}>
        {layers.slice(first,first+count).map((l,j)=>{
          const y=cy+(first+j-(n-1)/2)*step+corner
          const end=cy+(j-(count-1)/2)*gap
          return <g key={l.id} opacity={l.id===focus?1:.36} stroke="currentColor">
            <path d={'M'+right+' '+y+' C'+(right+22)+' '+y+' '+(x-26)+' '+end+' '+x+' '+end} fill="none"/>
            <circle cx={right} cy={y} r={l.id===focus?3:1.6} fill="currentColor"/>
          </g>
        })}
      </svg>
      <div className={c.labels} style={{opacity:phase}} onPointerLeave={()=>highlight('')}>
        {layers.slice(first,first+count).map((l,j)=>
          <button key={l.id} title={l.name} aria-label={'Inspect '+l.name} aria-pressed={active===l.id}
            data-hot={l.id===focus} style={{top:cy+(j-(count-1)/2)*gap,left:x,width:rail-10}}
            onPointerEnter={e=>{if(e.pointerType==='mouse')highlight(l.id)}}
            onClick={()=>{onPick(l.id);emphasize(true)}}>
            <b>{digits(n-first-j)}</b>{!compact&&<span>{l.name}{l.hidden?' · hidden':''}</span>}
          </button>)}
      </div>
      <div className={c.readout}><DepthMark/> LAYER SPACE <span>/</span> {digits(n-activeIndex)} · {layers[activeIndex]?.name}</div>
      <div className={c.control}>
        <button title="Previous layer" aria-label="Previous layer" disabled={!activeIndex} onClick={()=>move(-1)}>↑</button>
        <button title="Next layer" aria-label="Next layer" disabled={activeIndex===n-1} onClick={()=>move(1)}>↓</button>
        <button aria-pressed={solo} onClick={()=>emphasize(!solo)}>Isolate</button>
        <label><span>Spacing</span><input aria-label="Layer spacing" type="range" min="10" max="100" value={spread} onChange={e=>separate(+e.target.value)}/></label>
        <button title="Restore view angle" onClick={()=>{turn(-24);tilt(39);separate(78)}}>Reset</button>
        <button className={c.close} onClick={onClose}>Flat</button>
      </div>
    </>}
  </div>
}
