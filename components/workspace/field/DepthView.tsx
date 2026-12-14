'use client'

import React,{useRef,useState} from 'react'
import {DepthMark} from './LayerSpace'
import c from './DepthView.module.css'

export function DepthButton({active,onClick,label}:{active:boolean;onClick:()=>void;label:string}){
  return <button aria-pressed={active} onClick={onClick}><DepthMark/>{label}</button>
}

type Section={title:string;content:string;caption:string}
const pad=(n:number)=>String(n).padStart(2,'0')

// Only the visible neighborhood is mounted. Selection stays with the host plate.
export function Deck({count,index,read,select,close,unit}:{count:number;index:number;read:(i:number)=>Section;select:(i:number)=>void;close:()=>void;unit:string}){
  const start=useRef<number|null>(null)
  const jump=(i:number)=>select(Math.max(0,Math.min(count-1,i)))
  return <div className={c.deck} role="group" aria-label={unit+' overview'}
    onKeyDown={e=>{
      if(e.key==='Escape'){e.stopPropagation();close()}
      if(e.target instanceof HTMLInputElement)return
      if(['ArrowLeft','ArrowRight'].includes(e.key)){e.preventDefault();e.stopPropagation();jump(index+(e.key==='ArrowLeft'?-1:1))}
    }}>
    <div className={c.halo}/>
    <div className={c.fan} onPointerDown={e=>{start.current=e.clientX}}
      onPointerCancel={()=>{start.current=null}}
      onPointerUp={e=>{
        const dx=e.clientX-(start.current??e.clientX)
        if(Math.abs(dx)>34){start.current=null;jump(index+(dx<0?1:-1))}
      }}>
      {[-3,-2,-1,0,1,2,3].map(d=>{
        const i=index+d
        if(i<0||i>=count)return null
        const slide=read(i),distance=Math.abs(d)
        return <button key={i} aria-label={unit+' '+(i+1)} aria-pressed={!d} tabIndex={d?-1:0}
          onClick={e=>{if(e.detail&&start.current===null)return;d?jump(i):close()}}
          style={{transform:'translate(-50%,-50%) translateX('+d*75+'%) translateZ('+(-distance*33)+'cqw) rotateY('+(-Math.sign(d)*52)+'deg)',zIndex:5-distance,opacity:1-distance*.23}}>
          <small>{unit} / {pad(i+1)}</small><strong>{slide.title}</strong>
          <span>{slide.content}</span><small>{slide.caption}</small>
        </button>
      })}
    </div>
    <div className={c.rail}>
      <button aria-label={'Previous '+unit} disabled={!index} onClick={()=>jump(index-1)}>←</button>
      <input aria-label={unit+' position'} type="range" min={1} max={count} value={index+1} onChange={e=>jump(+e.target.value-1)}/>
      <output>{pad(index+1)} / {pad(count)}</output>
      <button aria-label={'Next '+unit} disabled={index===count-1} onClick={()=>jump(index+1)}>→</button>
      <button onClick={close}>Open</button>
    </div>
  </div>
}

type Point={id:string;position?:number[];type?:string;shape?:string}
export function SceneMap({parts,active,pick}:{parts:Point[];active?:string;pick:(id:string)=>void}){
  const [angle,rotate]=useState(-35)
  const rad=angle*Math.PI/180
  const shown=parts.filter(p=>Array.isArray(p.position)&&p.position.length===3&&p.position.every(Number.isFinite))
  const target=shown.find(p=>p.id===active)
  const radius=shown.reduce((r,p)=>Math.max(r,Math.hypot(...p.position!)),.001)
  return <div className={c.deck}>
    <div className={c.legend}>Relative positions / {shown.length} of {parts.length} / compressed scale</div>
    {target&&<div className={c.coordinates}><strong>{target.id}</strong>{target.position!.map((value,i)=><span key={i}>{'XYZ'[i]} {value}</span>)}</div>}
    <div className={c.map}>
      {shown.map(p=>{
        const [x,y,z]=p.position!
        // Compress distance from the origin so a distant light does not obscure nearby objects.
        const scale=1/Math.sqrt(radius*Math.max(.000001,Math.hypot(x,y,z)))
        const dx=(x*Math.cos(rad)-z*Math.sin(rad))*scale
        const dz=(x*Math.sin(rad)+z*Math.cos(rad))*scale
        const rise=y*scale*35
        const floor=54+dz*18
        return <React.Fragment key={p.id}>
          <i style={{left:50+dx*37+'%',top:floor-Math.max(0,rise)+'%',height:Math.abs(rise)+'%'}}/>
          <button data-light={!p.shape} style={{left:50+dx*37+'%',top:floor-rise+'%',zIndex:p.id===active?30:Math.round(11+10*dz)}}
            aria-pressed={p.id===active} title={p.id+' / '+p.position!.join(', ')} onClick={()=>pick(p.id)}>
            <svg role="presentation" viewBox="-14 -14 28 28" fill="none" stroke="currentColor">
              {!p.shape?<><circle r="5"/><path d="M0 -13V-7M0 7V13M7 0H13M-13 0H-7M-9 -9L-5 -5M9 9L5 5M9 -9L5 -5M-9 9L-5 5"/></>:
                p.shape==='sphere'?<><circle r="11"/><ellipse rx="11" ry="4"/><ellipse rx="5" ry="11"/></>:
                <path d="M0-12 10-6V6L0 12 -10 6V-6ZM-10-6 0 0 10-6M0 0V12"/>}
            </svg><span>{p.id}</span></button>
        </React.Fragment>
      })}
    </div>
    <label className={c.rail}>Orbit<input type="range" min={-180} max={180} value={angle} onChange={e=>rotate(+e.target.value)}/><output>{angle}°</output></label>
  </div>
}

// A circular scrubber surrounds the existing player. Its arc encodes the real in/out range.
export function Jog({duration,at,start,end,seek}:{duration:number;at:number;start:number;end:number;seek:(s:number)=>void}){
  const time=(e:React.PointerEvent<SVGSVGElement>)=>{
    const r=e.currentTarget.getBoundingClientRect()
    const angle=Math.atan2(e.clientX-r.left-r.width/2,r.top+r.height/2-e.clientY)
    seek((angle<0?angle+2*Math.PI:angle)*duration/(2*Math.PI))
  }
  return <div className={c.jog}>
    <svg role="slider" tabIndex={0} aria-label="Jog time" aria-valuemin={0} aria-valuemax={duration} aria-valuenow={at}
      viewBox="-100 -100 200 200" onPointerDown={e=>{e.currentTarget.setPointerCapture(e.pointerId);time(e)}}
      onPointerMove={e=>{if(e.currentTarget.hasPointerCapture(e.pointerId))time(e)}}
      onKeyDown={e=>{if(e.key==='ArrowRight'||e.key==='ArrowLeft'){e.preventDefault();e.stopPropagation();seek(at+(e.key==='ArrowLeft'?-.1:.1))}}}>
      <g fill="none" stroke="currentColor">
        <circle r="93" strokeWidth="7" pathLength="100" strokeDasharray=".22 .78" opacity=".55"/>
        <circle r="82" strokeWidth="3" pathLength="100" strokeDasharray={100*(end-start)/duration+' 100'} transform={'rotate('+(-90+360*start/duration)+')'}/>
        <circle r="68" opacity=".3"/>
        <path d="M-4 -98H4L0 -74Z" fill="currentColor" transform={'rotate('+360*at/duration+')'}/>
      </g>
    </svg>
    <output>{at.toFixed(2)} s</output>
  </div>
}
