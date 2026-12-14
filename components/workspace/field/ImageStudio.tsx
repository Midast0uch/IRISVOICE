'use client'

import React,{useEffect,useRef,useState} from 'react'
import { Check,Columns2,Download,Eye,EyeOff,ImageIcon,Layers3,Maximize,Minus,Move,MousePointer2,Plus,Redo2,RotateCcw,ScanLine,Undo2,X } from 'lucide-react'
import {boardApi,type BoardObject} from '@/lib/workspace/boardApi'
import {useBoardStore} from '@/stores/boardStore'
import {Studio,Navigator} from './Studio'
import {LayerSpace,DepthMark} from './LayerSpace'
import s from './Studio.module.css'

type Appearance={x?:number;y?:number;scale?:number;rotation?:number;opacity?:number;hidden?:boolean;blend?:string;effects?:Record<string,number>}
type Layer=Appearance & {id:string;name?:string;type:string;text?:string;output_sha?:string;w?:number;h?:number}
type Edits=Record<string,Appearance>
type Design={w:number;h:number;layers:Layer[];bg?:string;time?:number}
type Measure={pixels:number;front:string;bounds_xyxy:number[]|null;layer_pixels:number[]}
const filters=['brightness','contrast','saturate','hue','grayscale','sepia','invert']
const blends=['normal','multiply','screen','overlay','lighten','darken','add','difference','color-dodge','soft-light','hard-light']
const nameOf=(l:Layer)=>l.name || l.text || l.id || l.type
const hasSource=(l:Layer)=>/^[a-f0-9]{64}$/.test(l.output_sha || '')
const round=(n:number)=>Number(n.toFixed(3))
const offset=(value:number|undefined,size:number)=>round(((value??.5)-.5)*size)
function canPaint(l:Layer) {
  return hasSource(l) && (l.w??1)===1 && (l.h??1)===1 && Object.keys(l).every(key=>
    ['name','type','id','src','output','output_sha','opacity','blend','hidden','w','h','x','y','scale','rotation'].includes(key) ||
    (key==='effects' && Object.keys(l.effects??{}).every(k=>filters.includes(k))))
}
function transform(l:Layer) {
  return 'translate('+((l.x??.5)-.5)*100+'% ,'+((l.y??.5)-.5)*100+'%) rotate('+(l.rotation??0)+'deg) scale('+(l.scale??1)+')'
}

function Passes({layers,projectId,imgs,loaded}:{layers:Layer[];projectId:string;imgs?:Map<string,HTMLImageElement>;loaded?:(id:string)=>void}){
  return <div className={s.passes}>{layers.map(l=><img key={l.id} src={boardApi.blobUrl(projectId,l.output_sha!)} alt={nameOf(l)}
              ref={img=>{if(img)imgs?.set(l.id,img);else imgs?.delete(l.id)}}
              onLoad={()=>loaded?.(l.id)}
              style={{visibility:l.hidden?'hidden':undefined,transform:transform(l),opacity:l.opacity??1,
                filter:filters.filter(k=>l.effects?.[k]!=null).map(k=>k==='hue'?'hue-rotate('+l.effects?.hue+'deg)':k+'('+l.effects?.[k]+')').join(' '),
                mixBlendMode:(l.blend==='add'?'plus-lighter':l.blend??'normal') as React.CSSProperties['mixBlendMode']}}/>)}</div>
}

const aligned=(p:Design)=>p.bg==='transparent' && p.layers.every(canPaint)

export function Composite({program,projectId,children}:{program:Design;projectId:string;children:React.ReactNode}){
  if(!aligned(program))return <>{children}</>
  const ratio=program.w/program.h
  return <div className={s.mini}><div className={s.art} style={{width:'min(100%, '+ratio*100+'cqh)',aspectRatio:ratio}}>
    <Passes layers={program.layers} projectId={projectId}/>
  </div></div>
}

export function ImageStudio({projectId,o,program,revision}:{projectId:string;o:BoardObject;program:Design;revision:React.ReactNode}) {
  const {w,h}=program
  const [active,select]=useState('')
  const [other,setOther]=useState('')
  const [tab,setTab]=useState<'Edit'|'Edges'|'Source'>('Edit')
  const [depth,setDepth]=useState(false)
  const [mode,setMode]=useState<'pick'|'move'>('pick')
  const [zoom,setZoom]=useState(0)
  const [fit,setFit]=useState(1)
  const [backdrop,setBackdrop]=useState('')
  const [split,setSplit]=useState(50)
  const [before,setBefore]=useState(false)
  const [history,setHistory]=useState<{steps:Edits[];at:number}>({steps:[{}],at:0})
  const [working,setWorking]=useState<Edits>()
  const [render,setRender]=useState<{url:string;measure?:Measure;key:string}>()
  const [busy,setBusy]=useState('')
  const [error,setError]=useState('')
  const [saving,setSaving]=useState(false)
  const abort=useRef<AbortController|null>(null)
  const viewport=useRef<HTMLDivElement>(null)
  const art=useRef<HTMLDivElement>(null)
  const drag=useRef<{id:string;x:number;y:number;fromX:number;fromY:number}|undefined>(undefined)
  const imgs=useRef(new Map<string,HTMLImageElement>())
  const [bounds,setBounds]=useState<number[]>()
  const [loaded,setLoaded]=useState(0)
  const edits=working??history.steps[history.at]
  const dirty=Object.keys(edits).length>0
  const layers=program.layers.map(l=>({...l,...edits[l.id]})).reverse()
  const selected=layers.find(l=>l.id===active)??layers[0]
  const id=selected?.id
  const peers=layers.filter(l=>l.id!==id && !l.hidden)
  const peer=peers.find(l=>l.id===other)??peers[0]
  const live=aligned(program)
  const url=(l:Layer)=>boardApi.blobUrl(projectId,l.output_sha!)
  const key=JSON.stringify(edits)
  const result=render?.key===key ? render : undefined
  const measure=tab==='Edges' && result?.measure
  const source=tab==='Source' && selected && hasSource(selected)
  const ref=source ? peers.find(l=>l.id===other && hasSource(l)) : null
  const pixels=zoom || fit
  function inspectOverlap(box:number[]){
    const port=viewport.current
    if(!port)return
    const [x,y,right,bottom]=box
    const scale=Math.max(1,Math.min(8,(port.clientWidth-60)/(right-x),(port.clientHeight-110)/(bottom-y)))
    setZoom(scale)
    requestAnimationFrame(()=>{
      if(!art.current)return
      port.scrollTo(art.current.offsetLeft+(x+right)*scale/2-port.clientWidth/2,
        art.current.offsetTop+(y+bottom)*scale/2-port.clientHeight/2+25)
    })
  }
  useEffect(()=>{
    const port=viewport.current
    if(!port)return
    const observer=new ResizeObserver(([entry])=>{
      const {width,height}=entry.contentRect
      setFit(Math.max(.01,Math.min((width-6)/w,(height-6)/h)))
    })
    observer.observe(port)
    return ()=>observer.disconnect()
  },[w,h])
  useEffect(()=>()=>abort.current?.abort(),[])
  useEffect(()=>()=>{if(render)URL.revokeObjectURL(render.url)},[render])
  useEffect(()=>{
    setBounds(undefined)
    const img=imgs.current.get(id)
    if(!live || !img?.naturalWidth || w*h>16777216)return
    // Only the selected source needs an extent. A small alpha scan locates
    // the handles. Exact overlap always comes from the full-size renderer.
    const canvas=document.createElement('canvas')
    const scale=Math.min(1,512/Math.max(w,h))
    const W=canvas.width=Math.max(1,Math.round(w*scale)), H=canvas.height=Math.max(1,Math.round(h*scale))
    const ctx=canvas.getContext('2d')
    if(!ctx)return
    ctx.drawImage(img,0,0,W,H)
    const data=ctx.getImageData(0,0,W,H).data
    let x0=W,y0=H,x1=0,y1=0
    for(let y=0;y<H;y++)for(let x=0;x<W;x++)if(data[(y*W+x)*4+3]>=32){
      x0=Math.min(x0,x);x1=Math.max(x1,x+1);y0=Math.min(y0,y);y1=Math.max(y1,y+1)
    }
    if(x1>x0)setBounds([x0/W,y0/H,(x1-x0)/W,(y1-y0)/H])
  },[id,loaded,live,w,h,selected?.hidden,tab])
  function resetView(){
    abort.current?.abort();setBusy('');setError('');setRender(prev=>live||prev?.measure?undefined:prev);setBefore(false)
  }
  function pick(value:string){select(value);setOther('');if(tab==='Source'&&!layers.some(l=>l.id===value&&hasSource(l)))setTab('Edit');resetView()}
  function push(next:Edits){
    setWorking(undefined)
    setHistory(old=>{
      const steps=[...old.steps.slice(0,old.at+1),next].slice(-50)
      return {steps,at:steps.length-1}
    })
  }
  function change(patch:Appearance,layer=id,transient=false){
    if(saving || !layer)return
    resetView()
    const next={...edits,[layer]:{...edits[layer],...patch}}
    if(transient)setWorking(next)
    else push(next)
  }
  function step(delta:number){
    resetView();setWorking(undefined)
    setHistory(old=>({...old,at:Math.max(0,Math.min(old.steps.length-1,old.at+delta))}))
  }
  const review=async(action:'check'|'render'|'export'|'save')=>{
    if (busy || saving)return
    const controller=new AbortController()
    abort.current=controller
    setBusy(action);setError('')
    try{
      const pair=action==='check'?[id,peer.id]:undefined
      const r=await boardApi.designPreview(projectId,o.id,{version:o.head_version,edits,pair},controller.signal)
      if(controller.signal.aborted)return
      const file=URL.createObjectURL(r.image)
      setBefore(false);setRender({key,url:file,measure:r.measure})
      if(action==='export'){
        const a=document.createElement('a')
        a.download=o.title+(dirty?' draft':' v'+o.head_version)+'.png';a.href=file;a.click()
      }
      if(action==='save'){
        setSaving(true)
        const body=JSON.stringify({...program,layers:program.layers.map(l=>({...l,...edits[l.id]}))})
        const saved=await boardApi.upsert(projectId,{object_id:o.id,kind:o.kind,title:o.title,body,base_version:o.head_version,expected_head:o.head_version,by:'user'})
        const store=useBoardStore.getState()
        if(store.boards[projectId]?.objects[o.id]?.head_version===o.head_version)
          store.applyEvent({type:'board:object_upserted',project_id:projectId,object:saved.object,rev:saved.rev})
      }
    }catch(err){if(!controller.signal.aborted)setError((err as Error).message)}
    finally{if(!controller.signal.aborted){setBusy('');setSaving(false)}}
  }
  useEffect(()=>{if(!live)void review('render')},[live])
  const hit=(x:number,y:number)=>{
    const ctx=document.createElement('canvas').getContext('2d',{willReadFrequently:true})
    if(!ctx)return
    for(const l of layers){
      const img=imgs.current.get(l.id)
      if(l.hidden || !img?.naturalWidth || l.scale===0)continue
      const a=-(l.rotation??0)*Math.PI/180,dx=x-(l.x??.5)*w,dy=y-(l.y??.5)*h
      const px=Math.floor((dx*Math.cos(a)-dy*Math.sin(a))/(l.scale??1)+w/2)
      const py=Math.floor((dx*Math.sin(a)+dy*Math.cos(a))/(l.scale??1)+h/2)
      if(px<0||py<0||px>=w||py>=h)continue
      ctx.clearRect(0,0,1,1);ctx.drawImage(img,px,py,1,1,0,0,1,1)
      if(ctx.getImageData(0,0,1,1).data[3]*(l.opacity??1)>15)return l
    }
  }
  function down(e:React.PointerEvent<HTMLDivElement>){
    if(!live || busy || saving || source || before || e.button!==0 || !selected)return
    const box=e.currentTarget.getBoundingClientRect()
    const l=mode==='move'?selected:hit((e.clientX-box.left)*w/box.width,(e.clientY-box.top)*h/box.height)
    if(!l || l.hidden)return
    e.currentTarget.focus({preventScroll:true})
    if(l.id!==id)pick(l.id)
    if(mode==='move'){
      e.currentTarget.setPointerCapture(e.pointerId)
      drag.current={id:l.id,x:e.clientX,y:e.clientY,fromX:l.x??.5,fromY:l.y??.5}
    }
  }
  function move(e:React.PointerEvent<HTMLDivElement>){
    const d=drag.current
    if(!d)return
    const box=e.currentTarget.getBoundingClientRect()
    change({x:d.fromX+Math.round((e.clientX-d.x)*w/box.width)/w,y:d.fromY+Math.round((e.clientY-d.y)*h/box.height)/h},d.id,true)
  }
  function nudge(e:React.KeyboardEvent){
    if(!selected || before || source || !['ArrowLeft','ArrowRight','ArrowDown','ArrowUp'].includes(e.key))return
    e.preventDefault();e.stopPropagation()
    const amount=e.shiftKey?10:1
    if(e.key==='ArrowLeft'||e.key==='ArrowRight')change({x:(selected.x??.5)+(e.key==='ArrowLeft'?-amount:amount)/w})
    else change({y:(selected.y??.5)+(e.key==='ArrowUp'?-amount:amount)/h})
  }
  if(!selected)return <div className="ifr-text">Add a layer to begin editing.</div>
  const reset=()=>{resetView();push({})}
  const visible=before ? program.layers : [...layers].reverse()
  const preview=!before && result && (!result.measure || measure) ? result.url : ''
  const fields=[
    ['X offset',offset(selected.x,w),'px'],['Y offset',offset(selected.y,h),'px'],
    ['Scale',round((selected.scale??1)*100),'%'],['Rotation',selected.rotation??0,'°'],
  ] as const
  const range=(label:string,value:number,min:number,max:number,unit:string,patch:(v:number)=>Appearance)=>
    <label key={label}><span className={s.line}>{label}<output>{value}{unit}</output></span>
      <input type="range" aria-label={label} min={Math.min(value,min)} max={Math.max(value,max)} value={value}
        onChange={e=>change(patch(+e.target.value),id,true)}
        onPointerCancel={()=>setWorking(undefined)} onPointerUp={()=>{if(working)push(working)}} onBlur={()=>{if(working)push(working)}} onKeyUp={()=>{if(working)push(working)}}/>
    </label>
  return <Studio projectId={projectId} o={o} dirty={dirty} target={nameOf(selected)} anchor={{type:'part',value:{id,name:nameOf(selected),version:o.head_version,...(measure?{against:peer.id,pixels:measure.pixels,bounds:measure.bounds_xyxy}:{})}}}
    icon={<Layers3/>} label="Image" leftTitle="Layers" rightTitle="Inspector"
    tools={<>
      {live&&layers.length>1&&<button disabled={saving} aria-label="Explode layers" title="Inspect the layer stack in depth" aria-pressed={depth}
        onClick={()=>{resetView();setTab('Edit');setDepth(!depth)}}><DepthMark/>Depth</button>}
      <button aria-label="Undo draft edit" title="Undo draft edit" disabled={saving||history.at===0} onClick={()=>step(-1)}><Undo2/></button>
      <button aria-label="Redo draft edit" title="Redo draft edit" disabled={saving||history.at===history.steps.length-1} onClick={()=>step(1)}><Redo2/></button>
      <i className={s.divider}/>
      <button aria-label="Select layer" title="Select a visible layer" disabled={!live} aria-pressed={!depth&&mode==='pick' && tab==='Edit'} onClick={()=>{setDepth(false);setMode('pick');setTab('Edit');resetView()}}><MousePointer2/>Select</button>
      <button aria-label="Move layer" disabled={!live} aria-pressed={!depth&&mode==='move' && tab==='Edit'} onClick={()=>{setDepth(false);setMode('move');setTab('Edit');resetView();art.current?.focus()}}><Move/>Move</button>
      <button data-inspect aria-label="Inspect edges" aria-pressed={tab==='Edges'} onClick={()=>{setDepth(false);setTab('Edges');resetView()}}><ScanLine/>Edges</button>
    </>}
    actions={<button className={s.primary} aria-label="Export PNG" title="Download this composite as PNG" disabled={!!busy} onClick={()=>void review('export')}><Download/>PNG</button>}
    left={<>
      <Navigator items={layers.map(l=>({id:l.id,name:nameOf(l),detail:l.hidden?'Hidden':Math.round((l.opacity??1)*100)+'% · '+(l.blend??'normal'),
        icon:hasSource(l)?<img src={url(l)} alt=""/>:<ImageIcon/>,
        action:<button aria-label={(l.hidden?'Show ':'Hide ')+nameOf(l)} title={l.hidden?'Show':'Hide'} disabled={saving} onClick={()=>change({hidden:!l.hidden},l.id)}>{l.hidden?<EyeOff/>:<Eye/>}</button>}))}
        active={id} onSelect={pick}/>
      <section className={s.section}><strong>Canvas</strong><p>{w} × {h} px · {layers.length} layers</p>{revision && <small>{revision}</small>}</section>
    </>}
    right={<>
      <div className={s.tabs}>{(['Edit','Edges','Source'] as const).map(t=>
        <button key={t} disabled={t==='Source'&&!hasSource(selected)} aria-pressed={tab===t} onClick={()=>{resetView();setDepth(false);setTab(t);setOther('')}}>{t}</button>)}</div>
      <div className={s.section}><div className={s.line}><strong>{nameOf(selected)}</strong>
        <button disabled={!edits[id]||saving} aria-label="Reset this layer" title="Reset this layer" onClick={()=>{const next={...edits};delete next[id];resetView();push(next)}}><RotateCcw/></button></div>
        {tab==='Edit'?<>
          <div className={s.fields}>{fields.map(([label,value,unit],i)=><label key={label}>{label}<span>
            <input type="number" aria-label={label} key={id+":"+value} defaultValue={value} step={1} min={i===2?1:undefined} max={i===2?1000:undefined}
              onKeyDown={e=>{if(e.key==="Enter")e.currentTarget.blur()}}
              onBlur={e=>{const n=e.target.valueAsNumber;e.target.value=String(value);if(!Number.isFinite(n)||n===value)return
                change(i===0?{x:.5+n/w}:i===1?{y:.5+n/h}:i===2?{scale:Math.max(1,Math.min(1000,n))/100}:{rotation:n})
              }}/><small>{unit}</small></span></label>)}</div>
          <p>{depth?'Drag the stack to rotate. Select a plane or use the arrows to isolate it.':live?'Move by dragging or use arrow keys on the canvas. Shift moves 10 px.':'Preview to see placement and masks at output size.'}</p>
        </>:<>
          <label>{source?'Compare source with':'Check against'}
            <select aria-label={source?'Compare source layers':'Boundary reference'} value={source ? ref?.id??'':peer?.id??''} onChange={e=>{setOther(e.target.value);resetView()}}>
              {source&&<option value="">Isolate</option>}
              {peers.filter(l=>!source||hasSource(l)).map(l=><option key={l.id} value={l.id}>{nameOf(l)}</option>)}
            </select></label>
          {source?<p>Original artwork before layer edits. Use the divider to compare two sources.</p>:<>
            <p>Amber marks pixels where both layers are at least 50% opaque. Other layers are excluded from the count.</p>
            <button className={s.primary} disabled={!peer||selected.hidden||!!busy} onClick={()=>void review('check')}><ScanLine/>Check overlap</button>
            {(!peer||selected.hidden)&&<p>Show two layers to compare them.</p>}
            {measure&&<div className={s.stats} role="status"><strong>{measure.pixels.toLocaleString()} shared pixels</strong>
              <p>In front · {nameOf(measure.front===id?selected:peer)}</p>
              {measure.bounds_xyxy?<p>Bounds · {measure.bounds_xyxy.join(', ')} px</p>:<p>No shared area at this opacity.</p>}
              {measure.bounds_xyxy&&<button onClick={()=>inspectOverlap(measure.bounds_xyxy!)}>Zoom to overlap</button>}
              <button onClick={()=>{resetView();setZoom(0)}}>Clear overlay</button></div>}
          </>}
        </>}
      </div>
      {tab==='Edit'&&<section className={s.section}>
        <strong>Appearance</strong>
        {range('Opacity',Math.round((selected.opacity??1)*100),0,100,'%',n=>({opacity:n/100}))}
        <label>Blend mode<select aria-label="Blend mode" value={selected.blend??'normal'} onChange={e=>change({blend:e.target.value})}>
          {blends.map(b=><option key={b}>{b}</option>)}</select></label>
        {Object.entries({brightness:'Brightness',contrast:'Contrast',saturate:'Saturation',hue:'Hue'}).map(([k,label])=>{
          const hue=k==='hue'
          return range(label,Math.round((selected.effects?.[k]??(hue?0:1))*(hue?1:100)),hue?-180:0,hue?180:200,hue?'°':'%',n=>({effects:{...selected.effects,[k]:hue?n:n/100}}))
        })}
      </section>}
    </>}
    footer={depth?<span>Drag to orbit / Flat to edit</span>:<>
      <button aria-label="Zoom out" onClick={()=>setZoom(Math.max(.04,pixels/1.3))}><Minus/></button>
      <button title="Actual size" onClick={()=>setZoom(1)}>{Math.round(pixels*100)}%</button>
      <button aria-label="Zoom in" onClick={()=>setZoom(Math.min(8,pixels*1.3))}><Plus/></button>
      <button aria-label="Fit image" title="Fit image" onClick={()=>setZoom(0)}><Maximize/></button>
      <select aria-label="Transparency backdrop" value={backdrop} onChange={e=>setBackdrop(e.target.value)}>
        <option value="">Grid</option><option value="#fff">White</option><option value="#000">Black</option>
      </select></>}
    timeline={ref?<div className={s.split}><Columns2/>{nameOf(selected)}<input aria-label="Source comparison divider" type="range" value={split} onChange={e=>setSplit(+e.target.value)}/>{nameOf(ref)}</div>:undefined}>
    {live&&<LayerSpace open={depth} active={id} ratio={w/h} onPick={pick} onClose={()=>setDepth(false)}
      layers={layers.map(l=>({id:l.id,name:nameOf(l),hidden:l.hidden,art:<Passes layers={[l]} projectId={projectId}/>}))}/>}
    <div className={s.canvas} inert={depth} ref={viewport}>
      <div className={s.art} ref={art} tabIndex={0} role="group" aria-label={'Image canvas · '+nameOf(selected)}
        style={{width:w*pixels,height:h*pixels,backgroundColor:backdrop||undefined,backgroundImage:backdrop?'none':undefined,cursor:mode==='move'?'move':'default',touchAction:mode==='move'?'none':'auto'}}
        onKeyDown={nudge} onPointerDown={down} onPointerMove={move}
        onPointerUp={()=>{if(drag.current && working)push(working);drag.current=undefined}}
        onPointerCancel={()=>{drag.current=undefined;setWorking(undefined)}}>
        {source?<><img alt={nameOf(selected)} src={url(selected)} style={{clipPath:ref?'inset(0 '+(100-split)+'% 0 0)':undefined}}/>
          {ref&&<><img src={url(ref)} alt={nameOf(ref)} style={{clipPath:'inset(0 0 0 '+split+'%)'}}/><i className={s.splitLine} style={{left:split+'%'}}/></>}</>:
          <>
            {live&&<Passes layers={visible} projectId={projectId} imgs={imgs.current} loaded={layer=>{if(layer===id)setLoaded(n=>n+1)}}/>}
            {preview?<img alt={measure?'Highlighted overlap':'Rendered composite'} src={preview}/>:!live&&<span className={s.placeholder}>Preview the design to see the full composite.</span>}
            {bounds && !before && !preview && !selected.hidden && tab==='Edit' && <div className={s.extent} style={{transform:transform(selected)}}>
              <i style={{left:bounds[0]*100+'%',top:bounds[1]*100+'%',width:bounds[2]*100+'%',height:bounds[3]*100+'%'}}/></div>}
          </>}
      </div>
    </div>
    {(busy||error)&&<div className={s.toast} role={error?'alert':'status'}>{error||({check:'Measuring overlap…',render:'Rendering…',save:'Checking revision…',export:'Preparing PNG…'} as Record<string,string>)[busy]}</div>}
    <div className={s.dock} hidden={depth}>
      {dirty?<><button disabled={!!busy} title="Discard edits" aria-label="Discard edits" onClick={reset}><X/></button>
        {live&&<button aria-pressed={before} title="Compare saved version" onClick={()=>{setBefore(!before);setTab('Edit')}}>Before</button>}
        <button disabled={!!busy} onClick={()=>{setTab('Edit');void review('render')}}>Preview</button>
        <button disabled={!!busy||before||!!source||(!live&&!preview)} className={s.primary} onClick={()=>void review('save')}><Check/>Apply</button></>:
      <><strong>{nameOf(selected)}</strong><span className={s.mono}>{source?'Source':measure?'Overlap':preview?'Rendered':live?'Composite':'Design'}</span>
        <button title="Render at output size" disabled={!!busy} onClick={()=>{setTab('Edit');void review('render')}}>Preview</button></>}
    </div>
  </Studio>
}
