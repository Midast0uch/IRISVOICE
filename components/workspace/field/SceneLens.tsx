'use client'

import dynamic from 'next/dynamic'
import {useState,useEffect,useRef,useMemo} from 'react'
import {Box,Focus,Orbit,Play,Pause,Scan,Diamond,Layers3} from 'lucide-react'
import {boardApi,type BoardObject} from '@/lib/workspace/boardApi'
import {useBoardStore} from '@/stores/boardStore'
import {Studio,Navigator} from './Studio'
import type {Hit,View} from './SceneViewport'
import ui from './Studio.module.css'
import s from './SceneLens.module.css'
import {sculptable} from '../../../lib/workspace/motion/sculpt'

const Viewport=dynamic(()=>import('./SceneViewport'),{ssr:false})
const fields=['position','rotation','scale'] as const
const axes=['x','y','z'] as const
type Property=typeof fields[number]
type Keys=[number,number[]][]
type Stroke={at:number[];normal:number[];mode:string;radius:number;strength:number;mirror:boolean}
type Part={id:string;shape?:string;image?:string;ease?:string;keys?:Partial<Record<Property,Keys>>
  strokes?:Stroke[];copies?:unknown[];cloth?:unknown
  spin?:{axis:typeof axes[number];turns:number};float?:{amp:number;period:number}
  material?:{color?:string;roughness?:number;metalness?:number}} & Partial<Record<Property,number[]>>
export type Rule={source:string;target:string;when:'click'|'near'|'start';distance?:number
  property:Property;axis:typeof axes[number];amount:number;delay:number;seconds:number}
export type Program={objects:Part[];seconds:number;fps:number;w:number;h:number
  camera?:{position?:number[];target?:number[];fov?:number;keys?:{position?:Keys;target?:Keys;fov?:[number,number][]}
    orbit?:{radius:number;turns:number;height:number;start_deg:number}}
  rigs?:{id:string;bones:number[];ik?:unknown;angles?:Keys}[]
  interactions?:Rule[]}

export function sample(keys:Keys|undefined,t:number,fallback:number[],ease?:string){
  if(!keys?.length)return fallback
  const i=keys.findIndex(([time])=>time>=t)
  if(i<=0)return keys[i===0?0:keys.length-1][1]
  const [a,start]=keys[i-1],[b,end]=keys[i]
  const u=(t-a)/Math.max(.000001,b-a)
  return start.map((v,j)=>v+(end[j]-v)*(ease==='linear'?u:u*u*(3-2*u)))
}

function valid(rules:Rule[],objects:Part[]){
  const ids=new Set(objects.map(o=>o.id))
  return Array.isArray(rules)&&rules.length<=128&&rules.every(r=>r&&ids.has(r.source)&&ids.has(r.target)
    &&['click','near','start'].includes(r.when)&&fields.includes(r.property)&&axes.includes(r.axis)
    &&[r.amount,r.seconds,r.delay,r.distance??1].every(v=>Number.isFinite(v)&&Math.abs(v)<=10000)
    &&r.seconds>0&&r.delay>=0&&(r.distance??1)>=0)
}
function keyed(keys:Keys=[],time:number,values?:number[]){
  const next=keys.filter(([t])=>Math.abs(t-time)>.00001)
  if(values)next.push([time,values])
  return next.sort(([a],[b])=>a-b)
}
function NumberField({name,value,change,min=-10000,max=10000}:{name:string;value:number;change:(v:number)=>void;min?:number;max?:number}){
  const rounded=Number(value.toFixed(4))
  return <input key={rounded} type="number" aria-label={name} defaultValue={rounded} min={min} max={max} step="any"
    onKeyDown={e=>{if(e.key==='Enter')e.currentTarget.blur()}}
    onBlur={e=>{
      const n=e.currentTarget.valueAsNumber
      if(!e.currentTarget.validity.valid||!Number.isFinite(n))e.currentTarget.value=String(rounded)
      else if(n!==rounded)change(n)
    }}/>
}

export function SceneLens({o,projectId,original,review}:{o:BoardObject;projectId:string;original:Program;review:()=>void}){
  const [base]=useState(original)
  const [p,set]=useState(base)
  const [tab,mode]=useState('Design')
  const [hit,pick]=useState<Hit>({id:p.objects[0]?.id??''})
  const [time,seek]=useState(0)
  const [playing,play]=useState(false)
  const [wire,toggle]=useState(false)
  const [test,run]=useState(false)
  const [shot,lock]=useState(false)
  const [ready,loaded]=useState(false)
  const [saving,busy]=useState(false)
  const [notice,say]=useState('')
  const [brush,setBrush]=useState({mode:'pull',radius:.25,strength:.3,mirror:false})
  const [brushError,reportBrush]=useState('')
  const [json,edit]=useState<string>()
  const view=useRef<View|null>(null)
  const part=p.objects.find(item=>item.id===hit.id)
  const rules=p.interactions??[]
  const ok=useMemo(()=>valid(p.interactions??[],p.objects),[p.interactions,p.objects])
  const dirty=p!==base||json!==undefined
  const title=hit.id+(hit.triangle!=null?' / triangle '+hit.triangle:'')
  const duration=p.seconds||1
  const change=(patch:Partial<Part>)=>set({...p,objects:p.objects.map(v=>v===part?{...v,...patch}:v)})
  useEffect(()=>{
    if(!playing)return
    let id=0,last=performance.now()
    function tick(now:number){
      if(now-last<1000/Math.min(p.fps||30,60)){id=requestAnimationFrame(tick);return}
      const delta=(now-last)/1000
      last=now
      seek(t=>(t+delta)%duration)
      id=requestAnimationFrame(tick)
    }
    id=requestAnimationFrame(tick)
    return ()=>cancelAnimationFrame(id)
  },[playing,duration,p.fps])
  async function save(){
    busy(true);say('')
    try{
      const result=await boardApi.upsert(projectId,{object_id:o.id,kind:o.kind,title:o.title,by:'user',
        base_version:o.head_version,expected_head:o.head_version,body:JSON.stringify(p)})
      const store=useBoardStore.getState()
      if(store.boards[projectId]?.objects[o.id]?.head_version===o.head_version)
        store.applyEvent({type:'board:object_upserted',project_id:projectId,object:result.object,rev:result.rev})
    }catch(e){say((e as Error).message)}
    finally{busy(false)}
  }
  const choose=(id:string)=>{pick({id});view.current?.reset()}
  const update=(interactions:Rule[])=>{run(false);set({...p,interactions})}
  const design=tab==='Design',motion=tab==='Motion'
  const inspector=<fieldset disabled={saving} className={s.panel+' '+ui.section}>
    {part&&(motion||design)&&<>
      <strong>{part.id}</strong>
      {design&&sculptable.includes(part.shape??'')&&!part.copies&&!part.cloth&&<details>
        <summary>Sculpt · {part.strokes?.length??0} strokes</summary>
        <small>Pick a surface in the scene, then apply a stroke.</small>
        <label>Brush<select value={brush.mode} onChange={e=>setBrush({...brush,mode:e.target.value})}>
          {['push','pull','smooth','flatten','pinch'].map(name=><option key={name}>{name}</option>)}
        </select></label>
        <label>Radius<NumberField name="Brush radius" min={.001} max={1000} value={brush.radius}
          change={radius=>setBrush({...brush,radius})}/></label>
        <label>Strength {Math.round(brush.strength*100)}%
          <input type="range" min={.01} max={1} step={.01} value={brush.strength}
            onChange={e=>setBrush({...brush,strength:+e.target.value})}/></label>
        <label><input type="checkbox" checked={brush.mirror}
          onChange={e=>setBrush({...brush,mirror:e.target.checked})}/>Mirror X</label>
        <div className={s.line}>
          <button disabled={!hit.local||!hit.normal||playing||!!brushError||(part.strokes?.length??0)>=128}
            onClick={()=>change({strokes:[...(part.strokes??[]),{...brush,at:hit.local!,normal:hit.normal!}]})}>Apply stroke</button>
          <button disabled={!part.strokes?.length} onClick={()=>change({strokes:part.strokes?.slice(0,-1)})}>Undo stroke</button>
        </div>
      </details>}
      {hit.triangle!=null&&<section>
        <small>Mesh {hit.mesh} · material {hit.material} · triangle {hit.triangle}</small>
        <small>{hit.point?.map(v=>v.toFixed(3)).join('  /  ')}</small>
        <button onClick={()=>choose(part.id)}>Select whole object</button>
      </section>}
      <small>{motion?'Edit a value to set a key at '+time.toFixed(2)+' s.':'Transforms and finish apply to the whole object.'}</small>
      {fields.map(field=>{
        const keys=part.keys?.[field]
        const values=sample(keys,time,part[field]??Array(3).fill(field==='scale'?1:0),part.ease)
        const exists=keys?.some(([t])=>Math.abs(t-time)<.00001)
        function write(v?:number[]){
          const next={...part!.keys,[field]:keyed(keys,time,v)}
          if(!next[field]?.length)delete next[field]
          change({keys:next})
        }
        return <section key={field}>
          <div className={s.line}>{field}{field==='rotation'?' °':''}
            {motion&&<button disabled={playing} aria-label={(exists?'Remove ':'Set ')+field+' key'} aria-pressed={!!exists} onClick={()=>write(exists?undefined:values)}><Diamond/>{exists?'Remove':'Key'}</button>}
          </div>
          <fieldset className={s.xyz} disabled={playing||(!motion&&!!keys?.length)}>
            {axes.map((axis,i)=><label key={axis}>{axis}
              <NumberField name={field+' '+axis} value={values[i]} change={v=>{
                const next=values.map((a,j)=>j===i?v:a)
                if(motion)write(next)
                else change({[field]:next})
              }}/>
            </label>)}
          </fieldset>
          {!!keys?.length&&<div>{keys.map(([at])=><button key={at} onClick={()=>{play(false);seek(at);mode('Motion')}}>{at.toFixed(2)}s</button>)}</div>}
        </section>
      })}
      {design&&!part.image&&!['text','character','creature','model','image'].includes(part.shape??'')&&<section>
        <div className={s.line}>Material<input type="color" aria-label="Material color" value={part.material?.color??'#6ee7b7'} onChange={e=>change({material:{...part.material,color:e.target.value}})}/></div>
        {(['roughness','metalness'] as const).map(k=><label key={k}>{k}
          <input type="range" min={0} max={1} step={.01} value={part.material?.[k]??(k==='roughness'?.45:.2)} onChange={e=>change({material:{...part.material,[k]:+e.target.value}})}/>
        </label>)}
      </section>}
    </>}
    {motion&&p.rigs?.map((rig,i)=>{
      const pose=sample(rig.angles,time,rig.bones.map(()=>0))
      return <section key={i}><strong>{rig.id} · joints</strong>
        {rig.ik?<small>Driven by inverse kinematics</small>:pose.map((v,j)=><label key={j}>Joint {j+1} · {Math.round(v)}°
          <input type="range" disabled={playing} min={-180} max={180} value={v} onChange={e=>set({...p,rigs:p.rigs?.map(r=>r===rig?
            {...rig,angles:keyed(rig.angles,time,pose.map((a,k)=>k===j?+e.target.value:a))}:r)})}/>
        </label>)}
      </section>
    })}
    {tab==='Scene'&&<>
      <strong>{o.title}</strong>
      <small>{p.w} × {p.h} · {p.fps} fps · {p.objects.length} objects</small>
      <section>Inspection studio
        <small>Orbit with drag, pan with right drag, scroll to zoom. Select a surface for a precise comment.</small>
        <small>The halo and studio lights stay in this viewport. Review scene lighting, textures and rendered frames separately.</small>
        <button disabled={dirty} onClick={review}>Render review</button>
      </section>
    </>}
    {tab==='Camera'&&<>
      <strong>Shot camera</strong>
      <button disabled={!ready} aria-pressed={shot} onClick={()=>lock(!shot)}>{shot?'Return to orbit':'Look through camera'}</button>
      <small>Shot mode uses the scene aspect ratio. Check final lighting in render review.</small>
      {p.camera?.orbit||p.camera?.keys?<small>Animated camera · scrub the timeline to follow the shot.</small>:<>
        <button disabled={!ready||shot} onClick={()=>set({...p,camera:{...p.camera,...view.current?.camera()}})}>Use current view</button>
        <label>Field of view · {p.camera?.fov??40}°
          <input type="range" value={p.camera?.fov??40} min={10} max={100} onChange={e=>{lock(true);set({...p,camera:{...p.camera,fov:+e.target.value}})}}/>
        </label>
      </>}
    </>}
    {tab==='Interact'&&<>
      <small>Connect scene objects. Behaviors run in this plate only. Rotation uses degrees, timing uses seconds.</small>
      {json===undefined&&ok&&<>
        <div className={s.line}>
          <button disabled={!part||rules.length>=128} onClick={()=>update([...rules,{source:hit.id,target:hit.id,when:'click',property:'rotation',axis:'y',amount:90,seconds:1,delay:0}])}>+ Connect</button>
          <button disabled={!ready||!rules.length} aria-pressed={test} onClick={()=>run(!test)}>{test?'Stop test':'Test'}</button>
        </div>
        {rules.map((r,i)=>{
          const patch=(delta:Partial<Rule>)=>update(rules.map((v,j)=>j===i?{...v,...delta}:v))
          function menu(k:keyof Rule,options:readonly string[]){
            return <select aria-label={k+' '+(i+1)} value={r[k]} onChange={e=>patch({[k]:e.target.value})}>{options.map(v=><option key={v}>{v}</option>)}</select>
          }
          const ids=p.objects.map(o=>o.id)
          return <section key={i}>
            <div className={s.line}>Link {i+1}<button onClick={()=>update(rules.filter((_,j)=>j!==i))}>Remove</button></div>
            {menu('when',['click','near','start'])}{menu('source',ids)}
            <div className={s.link}/>
            {menu('target',ids)}
            <div className={s.line}>{menu('property',fields)}{menu('axis',axes)}</div>
            {(['amount','delay','seconds','distance'] as const).map(k=>k==='distance'&&r.when!=='near'?null:<label key={k}>{k}
              <NumberField name={k} min={k==='amount'?-10000:k==='seconds'?.001:0} value={r[k]??1} change={n=>patch({[k]:n})}/>
            </label>)}
          </section>
        })}
      </>}
      {!ok&&<small>Check the source, target and values in the JSON.</small>}
      {json===undefined?<button onClick={()=>{run(false);edit(JSON.stringify(rules,null,2))}}>Edit connections as JSON</button>:<>
        <textarea aria-label="Connection JSON" rows={15} value={json} onChange={e=>edit(e.target.value)}/>
        <button onClick={()=>{
          try{
            const data=JSON.parse(json)
            if(!valid(data,p.objects))throw Error('Use up to 128 connections with existing object IDs and valid timing.')
            update(data);edit(undefined);say('')
          }catch(e){say((e as Error).message)}
        }}>Apply JSON</button>
        <button onClick={()=>{edit(undefined);say('')}}>Cancel</button>
      </>}
    </>}
    {dirty&&<small>Save or discard changes before commenting or opening render review.</small>}
  </fieldset>
  return <Studio label="Scene" icon={<Box/>} projectId={projectId} o={o} dirty={dirty}
    target={title} anchor={part?{type:'part',value:{...hit,name:title,...(!playing&&{time})}}:undefined}
    leftTitle="Scene layers" left={<Navigator active={hit.id} onSelect={choose} items={p.objects.map(part=>({id:part.id,name:part.id,detail:part.shape,icon:<Layers3/>}))}/>}
    rightTitle={tab+' inspector'} right={inspector}
    tools={['Design','Scene','Motion','Interact','Camera'].map(v=><button key={v} data-inspect aria-pressed={tab===v}
      onClick={()=>{mode(v);run(false);lock(false)}}>{v}</button>)}
    actions={dirty?<><button disabled={saving} onClick={()=>{set(base);edit(undefined);run(false);say('')}}>Discard</button>
      <button className={ui.primary} disabled={saving||json!==undefined||!ok||!!brushError} onClick={save}>Save</button></>:<button onClick={review}>Render review</button>}
    timeline={<div className={s.transport}>
      <button aria-label={playing?'Pause':'Play'} onClick={()=>play(!playing)}>{playing?<Pause/>:<Play/>}</button>
      <span>{time.toFixed(2)} s</span>
      <input aria-label="Scene time" type="range" min={0} max={duration} step="any" value={time} onChange={e=>{play(false);seek(+e.target.value)}}/>
      <span>{duration} s</span>
    </div>}>
    <Viewport url={'/api/board/'+encodeURIComponent(projectId)+'/objects/'+encodeURIComponent(o.id)+'/scene_mesh'}
      version={o.head_version} program={p} selected={hit.id} pick={pick} time={time} wire={wire} test={test&&ok}
      shot={shot} view={view} ready={loaded} brushError={reportBrush}/>
    {brushError&&<div className={s.status} role="alert">{brushError}</div>}
    {shot&&<div className={s.matte}><div style={{aspectRatio:p.w/p.h,width:'min(100cqw, '+(100*p.w/p.h)+'cqh)'}}/></div>}
    <div className={s.readout}>{test?'TEST · '+rules.length+' LINKS':shot?'SHOT CAMERA':'ORBIT  /  STUDIO'}</div>
    {notice&&<div className={s.status} role="alert">{notice}</div>}
    <fieldset className={s.dock} hidden={shot} disabled={!ready||shot}>
      <button onClick={()=>view.current?.frame()}><Scan/>All</button>
      <button disabled={!part} onClick={()=>view.current?.frame(hit.id)}><Focus/>Focus</button>
      <button onClick={()=>view.current?.frame(hit.id,true)}><Orbit/>Tour</button>
      <button aria-pressed={wire} onClick={()=>toggle(!wire)}>Wire</button>
    </fieldset>
  </Studio>
}
