'use client'

import React, {useEffect, useRef, useState} from 'react'
import * as T from 'three'
import {useBoardStore} from '@/stores/boardStore'
import styles from './ForgeStudio.module.css'
import {GLTFLoader} from 'three/examples/jsm/loaders/GLTFLoader.js'
import {OrbitControls} from 'three/examples/jsm/controls/OrbitControls.js'
import {boardApi, type BoardObject} from '@/lib/workspace/boardApi'

type Check = {volume_mm3:number; components:number; genus:number; faces:string[]; bbox:number[]}
type Props = {projectId:string; o:BoardObject; body:string; meta:Record<string,unknown>}

export default function ForgeStudio({projectId,o,body,meta}:Props) {
  const [source,setSource]=useState(body)
  const [error,setError]=useState('')
  const [busy,setBusy]=useState(false)
  const [measurement,setMeasurement]=useState('')
  const [format,setFormat]=useState('stl')
  const host=useRef<HTMLDivElement>(null)
  const section=useRef<HTMLInputElement>(null)
  const measure=useRef<HTMLInputElement>(null)
  const snapshot=useRef<()=>void>(()=>{})
  const parts=(meta.parts??{}) as Record<string,Check>
  const [part,setPart]=useState(String(meta.part??''))
  const check=parts[part]
  const preview=(meta.preview as {sha256?:string})?.sha256

  useEffect(()=>{
    const div=host.current
    const slider=section.current
    if(!div || !slider || !preview) return
    let renderer:T.WebGLRenderer
    try {renderer=new T.WebGLRenderer({antialias:true})}
    catch {setError('WebGL unavailable. The program and checks remain available.');return}
    const scene=new T.Scene()
    scene.background=new T.Color(0x101720)
    const camera=new T.PerspectiveCamera(38,1,.00001,1000)
    const canvas=renderer.domElement
    renderer.setPixelRatio(Math.min(devicePixelRatio,2))
    div.appendChild(canvas)
    const controls=new OrbitControls(camera,canvas)
    const plane=new T.Plane(new T.Vector3(0,-1,0),1e6)
    renderer.clippingPlanes=[plane]
    const material=new T.MeshStandardMaterial({color:0x8edde3,flatShading:true,side:T.DoubleSide})
    const key=new T.DirectionalLight(0xfff4dc,2.5)
    key.position.set(3,5,4)
    scene.add(new T.HemisphereLight(0xe3faff,0x46596e,1.8),key)
    const draw=()=>renderer.render(scene,camera)
    const resize=new ResizeObserver(()=>{
      const {clientWidth:w,clientHeight:h}=div
      if(!w||!h)return
      renderer.setSize(w,h,false)
      camera.aspect=w/h
      camera.updateProjectionMatrix()
      draw()
    })
    resize.observe(div)
    controls.addEventListener('change',draw)
    const stop=new AbortController()
    let model:T.Group|undefined
    let point:T.Vector3|undefined
    let start=[0,0]
    canvas.onpointerdown=e=>{start=[e.clientX,e.clientY]}
    canvas.onpointerup=e=>{
      if(!measure.current?.checked || !model || Math.hypot(start[0]-e.clientX,start[1]-e.clientY)>4)return
      const rect=canvas.getBoundingClientRect()
      const ray=new T.Raycaster()
      ray.setFromCamera(new T.Vector2((e.clientX-rect.x)*2/rect.width-1,1-(e.clientY-rect.y)*2/rect.height),camera)
      const hit=ray.intersectObject(model,true).find(x=>plane.distanceToPoint(x.point)>=0)
      if(!hit)return
      if(point){setMeasurement((1000*point.distanceTo(hit.point)).toFixed(3)+' mm');point=undefined}
      else {point=hit.point;setMeasurement('Pick second point')}
    }
    snapshot.current=()=>{
      draw()
      const a=document.createElement('a')
      a.download='forge.png'
      a.href=canvas.toDataURL()
      a.click()
    }
    async function load(){
      const sha=part===meta.part ? preview : (await boardApi.cadExport(projectId,o.id,o.head_version,part,'glb')).media
      if(!sha||stop.signal.aborted)return
      const response=await fetch(boardApi.blobUrl(projectId,sha),{signal:stop.signal})
      if(!response.ok)throw Error('Preview unavailable')
      const glb=await new GLTFLoader().parseAsync(await response.arrayBuffer(),'')
      glb.scene.traverse(child=>{
        if(child instanceof T.Mesh){
          for(const m of [child.material].flat())m.dispose()
          child.material=material
          if(stop.signal.aborted)child.geometry.dispose()
        }
      })
      if(stop.signal.aborted)return
      model=glb.scene
      scene.add(model)
      const bounds=new T.Box3().setFromObject(model)
      const radius=bounds.getSize(new T.Vector3()).length()/2
      bounds.getCenter(controls.target)
      camera.near=radius/1000
      camera.far=radius*100
      camera.position.copy(controls.target).addScaledVector(new T.Vector3(1,.75,1).normalize(),radius*3.4)
      camera.updateProjectionMatrix()
      controls.update()
      slider.value='100'
      slider.oninput=()=>{
        plane.constant=T.MathUtils.lerp(bounds.min.y,bounds.max.y,+slider.value/100)+radius*1e-6
        draw()
      }
      plane.constant=bounds.max.y+radius
      draw()
    }
    void load().catch(e=>{if(!stop.signal.aborted)setError(String(e))})
    return ()=>{
      stop.abort()
      resize.disconnect()
      controls.dispose()
      slider.oninput=null
      snapshot.current=()=>{}
      model?.traverse(x=>{if(x instanceof T.Mesh)x.geometry.dispose()})
      material.dispose()
      renderer.dispose()
      canvas.remove()
    }
  },[projectId,o.id,o.head_version,part,preview,meta.part])

  async function apply(save:boolean){
    setBusy(true)
    setError('')
    try {
      if(save){
        JSON.parse(source)
        const result=await boardApi.upsert(projectId,{object_id:o.id,title:o.title,kind:'cad',body:source,
          base_version:o.head_version,expected_head:o.head_version})
        const store=useBoardStore.getState()
        if (store.boards[projectId]?.objects[o.id]?.head_version===o.head_version)
          store.applyEvent({type:'board:object_upserted',project_id:projectId,object:result.object,rev:result.rev})
      } else if(format==='png')snapshot.current()
      else {
        const {media}=await boardApi.cadExport(projectId,o.id,o.head_version,part,format)
        const reply=await fetch(boardApi.blobUrl(projectId,media))
        if(!reply.ok)throw Error('Could not read exported file')
        const link=document.createElement('a')
        link.download=part+'.'+format
        link.href=URL.createObjectURL(await reply.blob())
        link.click()
        setTimeout(()=>URL.revokeObjectURL(link.href),1000)
      }
    }catch(e){setError(String(e))}
    finally{setBusy(false)}
  }
  return <section className={styles.studio} data-hit="plate-control" aria-label="Forge">
    <div style={{display:'flex',gap:8,flexWrap:'wrap',alignItems:'center'}}>
      <strong>FORGE &nbsp; / &nbsp; MM</strong>
      <select aria-label="Part" value={part} onChange={e=>{setPart(e.target.value);setMeasurement('')}}>
        {Object.keys(parts).map(k=><option key={k}>{k}</option>)}
      </select>
      <label>Section <input type="range" ref={section} defaultValue={100} /></label>
      <label><input type="checkbox" ref={measure}/> Measure</label>
      <output>{measurement}</output>
    </div>
    <div className={styles.work}>
      <div ref={host} style={{overflow:'hidden',position:'relative',minHeight:180}}/>
      <textarea aria-label="Forge JSON" spellCheck={false} value={source} onChange={e=>setSource(e.target.value)}
        style={{font:'12px/1.5 monospace',padding:8,resize:'none',background:'#091119',color:'#dceff3'}}/>
    </div>
    {check&&<div>{check.volume_mm3.toFixed(2)} mm³ · {check.components} solid(s) · genus {check.genus} · watertight</div>}
    {error&&<div role="alert" style={{color:'#ffac99'}}>{error}</div>}
    <div style={{display:'flex',gap:10,alignItems:'center',flexWrap:'wrap'}}>
      <button disabled={busy||source===body} onClick={()=>void apply(true)}>{busy?"Working...":"Check & save"}</button>
      <button disabled={busy||source===body} onClick={()=>{setSource(body);setError('')}}>Revert</button>
      <select aria-label="Export format" value={format} onChange={e=>setFormat(e.target.value)}>
        {['stl','glb','obj','3mf','svg','png'].map(k=><option value={k} key={k}>{k.toUpperCase()}</option>)}
      </select>
      <button disabled={busy||!check||source!==body} onClick={()=>void apply(false)}>Export</button>
    </div>
    <details><summary>Feature tree · saved v{o.head_version}</summary>
      {Object.entries((meta.checks??{}) as Record<string,Check>).reverse().map(([k,v])=>
        <div key={k} style={{paddingLeft:10*(k.split('.of').length-1)}}>{k} · {v.volume_mm3.toFixed(2)} mm³</div>)}
      {check?.faces.join(' · ')}
    </details>
  </section>
}
