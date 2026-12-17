'use client'

import {useEffect,useRef,useState} from 'react'
import * as T from 'three'
import {GLTFLoader} from 'three/examples/jsm/loaders/GLTFLoader.js'
import {OrbitControls} from 'three/examples/jsm/controls/OrbitControls.js'
import {RoomEnvironment} from 'three/examples/jsm/environments/RoomEnvironment.js'
import {sample,type Program,type Rule} from './SceneLens'
import s from './SceneLens.module.css'
import {sculpt} from '../../../lib/workspace/motion/sculpt'

export type Hit={id:string;mesh?:string;triangle?:number;material?:number;point?:number[];local?:number[];normal?:number[]}
export type View={
  frame:(id?:string,tour?:boolean)=>void
  camera:()=>{position:number[];target:number[];fov:number}
  reset:()=>void
}
type Props={url:string;version:number;program:Program;selected:string;pick:(hit:Hit)=>void
  brushError:(error:string)=>void
  time:number;wire:boolean;test:boolean;shot:boolean;view:React.MutableRefObject<View|null>;ready:(ok:boolean)=>void}

const rad=Math.PI/180
const smooth=(t:number)=>t*t*(3-2*t)

export default function SceneViewport(props:Props){
  const canvas=useRef<HTMLCanvasElement>(null)
  const latest=useRef(props)
  const redraw=useRef<(()=>void)|undefined>(undefined)
  const [status,message]=useState('Preparing scene geometry…')
  const {url,version,view,ready}=props
  useEffect(()=>{latest.current=props;redraw.current?.()})
  useEffect(()=>{
    const el=canvas.current!
    const request=new AbortController()
    const scene=new T.Scene(),camera=new T.PerspectiveCamera(38,1,.01,5000)
    const roots=new Map<string,T.Object3D>(), joints:T.Object3D[][]=[]
    const cursor=new T.Vector2(), ray=new T.Raycaster()
    let renderer:T.WebGLRenderer,controls:OrbitControls,env:T.WebGLRenderTarget|undefined
    let raf=0,disposed=false,wire:boolean|undefined
    let flight:{at:number;start:T.Vector3;target:T.Vector3;focus:T.Sphere;tour:boolean}|undefined
    const box=new T.Box3Helper(new T.Box3(),0x66d9ff)
    const face=new T.Mesh(new T.BufferGeometry(),new T.MeshBasicMaterial({color:0x66efff,side:T.DoubleSide,transparent:true,opacity:.7,polygonOffset:true,polygonOffsetFactor:-2,polygonOffsetUnits:-2}))
    face.geometry.setAttribute('position',new T.BufferAttribute(new Float32Array(9),3))
    face.frustumCulled=false
    const vertex=new T.Vector3()
    let facet:{mesh:T.Mesh;indices:number[];id:string}|undefined
    let home=new T.Sphere(new T.Vector3(),1)
    let composition=home
    const fired=new Map<Rule,number>()
    let testing=false,shot=false,aspect=1,outline=false
    function dispose(root:T.Object3D){
      const resources=new Set<{dispose:()=>void}>()
      root.traverse(node=>{
        if(node instanceof T.DirectionalLight)resources.add(node.shadow)
        if(node instanceof T.SkinnedMesh)resources.add(node.skeleton)
        if(!(node instanceof T.Mesh || node instanceof T.Line))return
        resources.add(node.geometry)
        for(const m of [node.material].flat()){
          resources.add(m)
          for(const v of Object.values(m))if(v instanceof T.Texture)resources.add(v)
        }
      })
      resources.forEach(r=>r.dispose())
    }
    function invalidate(){if(!raf&&!disposed)raf=requestAnimationFrame(draw)}
    function frame(id?:string,tour=false,initial=home){
      const obj=id&&roots.get(id)
      const focus=obj?new T.Box3().setFromObject(obj).getBoundingSphere(new T.Sphere()):initial
      if(focus.radius<=0)return
      flight={at:performance.now(),start:camera.position.clone(),target:controls.target.clone(),focus,tour}
      invalidate()
    }
    let previous:Program|undefined
    const bases=new WeakMap<T.Mesh,T.BufferAttribute>()
    const errors=new Map<string,string>()
    function draw(now:number){
      raf=0
      const p=latest.current, {program,time:t}=p
      if(testing!==p.test){testing=p.test;fired.clear()}
      if(wire!==p.wire){
        wire=p.wire
        roots.forEach(root=>root.traverse(node=>{
          if(node instanceof T.Mesh)for(const m of [node.material].flat())m.wireframe=p.wire
        }))
      }
      for(const o of program.objects){
        const n=roots.get(o.id)
        if(!n)continue
        if(previous!==program && n instanceof T.Mesh && (o.strokes?.length||bases.has(n)) &&
           previous?.objects.find(item=>item.id===o.id)?.strokes!==o.strokes){
          const g=n.geometry
          if(!bases.has(n))bases.set(n,g.attributes.position.clone())
          g.attributes.position.copy(bases.get(n)!)
          g.attributes.position.needsUpdate=true
          g.computeVertexNormals();g.computeBoundingBox();g.computeBoundingSphere()
          errors.delete(o.id)
          try{sculpt(T,g,o.strokes??[])}
          catch(e){errors.set(o.id,o.id+' · '+(e as Error).message)}
          p.brushError([...errors.values()].join(' '))
        }
        if(previous!==program&&n instanceof T.Mesh&&n.material instanceof T.MeshStandardMaterial&&!o.image){
          const m=n.material
          m.color.set(o.material?.color??'#6ee7b7')
          m.metalness=o.material?.metalness??.2
          m.roughness=o.material?.roughness??.45
        }
        const rot=sample(o.keys?.rotation,t,o.rotation??[0,0,0],o.ease)
        n.position.fromArray(sample(o.keys?.position,t,o.position??[0,0,0],o.ease))
        n.scale.fromArray(sample(o.keys?.scale,t,o.scale??[1,1,1],o.ease))
        n.rotation.set(rot[0]*rad,rot[1]*rad,rot[2]*rad)
        if(o.spin)n.rotation[o.spin.axis||'y']+=2*Math.PI*(o.spin.turns||1)*t/program.seconds
        if(o.float)n.position.y+=(o.float.amp||.1)*Math.sin(2*Math.PI*t/(o.float.period||2))
      }
      previous=program
      program.rigs?.forEach((rig,i)=>{
        if(!rig.angles?.length||rig.ik)return
        const angles=sample(rig.angles,t,[],'inout')
        joints[i]?.forEach((j,k)=>j.rotation.z=(angles[k]||0)*rad)
      })
      if(testing)for(const r of program.interactions??[]){
        const a=roots.get(r.source),b=roots.get(r.target)
        if(!a||!b)continue
        if(!fired.has(r)&&(r.when==='start'||(r.when==='near'&&a.position.distanceTo(b.position)<=(r.distance??1))))fired.set(r,now)
        const at=fired.get(r)
        if(at===undefined)continue
        const progress=T.MathUtils.clamp(((now-at)/1000-r.delay)/r.seconds,0,1)
        b[r.property][r.axis]+=r.amount*smooth(progress)*(r.property==='rotation'?rad:1)
        if(progress<1)invalidate()
      }
      if(shot!==p.shot){
        shot=p.shot
        controls.enabled=!shot
        flight=undefined
        if(!shot){camera.fov=38;frame(undefined,false,composition)}
      }
      camera.aspect=shot?program.w/program.h:aspect
      if(shot){
        const c=program.camera??{}
        const pos=sample(c.keys?.position,t,c.position??[0,1.6,6],'inout')
        camera.position.fromArray(pos)
        if(c.orbit){
          const a=(c.orbit.start_deg||0)*rad+2*Math.PI*(c.orbit.turns??1)*t/program.seconds
          const radius=c.orbit.radius||6
          camera.position.set(Math.sin(a)*radius,c.orbit.height??1.6,Math.cos(a)*radius)
        }
        controls.target.fromArray(sample(c.keys?.target,t,c.target??[0,0,0],'inout'))
        camera.fov=sample(c.keys?.fov?.map(([t,v])=>[t,[v]]),t,[c.fov??40],'inout')[0]
        camera.lookAt(controls.target)
      }else if(flight){
        const {at,start,target,focus,tour}=flight
        const u=T.MathUtils.clamp((now-at)/(tour?7200:680),0,1)
        const enter=smooth(Math.min(1,u*(tour?3:1)))
        const leave=tour?smooth(Math.max(0,(u-.68)/.32)):0
        const angle=.26+(tour?u*2*Math.PI:0)
        const d=T.MathUtils.lerp(focus.radius*(tour?2.35:3.55),composition.radius*3.55,leave)/Math.min(1,camera.aspect)
        const dest=focus.center.clone().lerp(composition.center,leave)
        controls.target.copy(target).lerp(dest,enter)
        camera.position.copy(start).lerp(dest.add(new T.Vector3(Math.sin(angle),.31+.13*Math.sin(angle),Math.cos(angle)).multiplyScalar(d)),enter)
        if(u<1)invalidate()
        else flight=undefined
      }
      camera.updateProjectionMatrix()
      if(!shot)controls.update()
      const obj=roots.get(p.selected)
      box.visible=outline&&!!obj&&!flight&&!testing&&!shot&&!facet
      if(box.visible)box.box.setFromObject(obj!)
      if(facet&&facet.id!==p.selected)facet=undefined
      face.visible=!!facet&&!shot&&!flight&&!testing
      if(facet&&face.visible){
        const {mesh,indices}=facet
        mesh.updateWorldMatrix(true,false)
        const pos=face.geometry.attributes.position
        indices.forEach((v,i)=>{
          mesh.getVertexPosition(v,vertex).applyMatrix4(mesh.matrixWorld)
          pos.setXYZ(i,vertex.x,vertex.y,vertex.z)
        })
        pos.needsUpdate=true
      }
      if(shot){
        const w=el.clientWidth,h=el.clientHeight
        const width=Math.min(w,h*camera.aspect),height=width/camera.aspect
        renderer.setViewport((w-width)/2,(h-height)/2,width,height)
      }else renderer.setViewport(0,0,el.clientWidth,el.clientHeight)
      renderer.render(scene,camera)
    }
    const down=new T.Vector2()
    function start(e:PointerEvent){flight=undefined;down.set(e.clientX,e.clientY)}
    function pick(e:PointerEvent){
      if(shot||e.button!==0||Math.hypot(e.clientX-down.x,e.clientY-down.y)>4)return
      const rect=el.getBoundingClientRect()
      cursor.set(2*(e.clientX-rect.left)/rect.width-1,1-2*(e.clientY-rect.top)/rect.height)
      ray.setFromCamera(cursor,camera)
      const hit=ray.intersectObjects([...roots.values()],true)[0]
      if(!hit||!hit.face||!(hit.object instanceof T.Mesh))return
      let n:T.Object3D=hit.object
      const path:number[]=[]
      while(!n.userData.irisPart&&n.parent){path.unshift(n.parent.children.indexOf(n));n=n.parent}
      const id=n.userData.irisPart
      if(!roots.has(id))return
      if(testing){
        for(const r of latest.current.program.interactions??[])if(r.when==='click'&&r.source===id)fired.set(r,performance.now())
      }else{
        facet={id,mesh:hit.object,indices:[hit.face.a,hit.face.b,hit.face.c]}
        latest.current.pick({id,mesh:path.join('.')||'root',triangle:hit.faceIndex??undefined,material:hit.face.materialIndex,
          point:hit.point.toArray(),local:hit.object.worldToLocal(hit.point.clone()).toArray(),normal:hit.face.normal.toArray()})
      }
      invalidate()
    }
    function resize(){
      const {clientWidth:w,clientHeight:h}=el
      if(!w||!h||!renderer)return
      renderer.setSize(w,h,false)
      aspect=camera.aspect=w/h
      invalidate()
    }
    const observer=new ResizeObserver(resize)
    async function load(){
      await Promise.resolve()
      if(disposed)return
      renderer=new T.WebGLRenderer({canvas:el,antialias:true,alpha:true})
      renderer.setPixelRatio(Math.min(devicePixelRatio,2))
      renderer.toneMapping=T.ACESFilmicToneMapping
      controls=new OrbitControls(camera,el)
      controls.enableDamping=true
      controls.addEventListener('change',invalidate)
      controls.addEventListener('start',()=>{flight=undefined})
      camera.position.set(3,2,6)
      const response=await fetch(url,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({version}),signal:request.signal})
      if(disposed)return
      if(!response.ok)throw Error('Scene unavailable. Open render review to inspect this revision.')
      const bytes=await response.arrayBuffer()
      if(disposed)return
      const result=await new GLTFLoader().parseAsync(bytes,'')
      if(disposed){dispose(result.scene);return}
      result.scene.traverse(n=>{
        if(n.userData.irisPart)roots.set(n.userData.irisPart,n)
        if(n.userData.irisJoint){
          const [i,j]=n.userData.irisJoint
          ;(joints[i]??=[])[j]=n
        }
        if(n instanceof T.Light)n.visible=false
        if(n instanceof T.Mesh){
          n.castShadow=n.receiveShadow=true
          for(const m of [n.material].flat())if(m instanceof T.MeshStandardMaterial)m.envMapIntensity=.42
        }
      })
      scene.add(result.scene,box,face)
      const pmrem=new T.PMREMGenerator(renderer),room=new RoomEnvironment()
      try{env=pmrem.fromScene(room);scene.environment=env.texture}finally{pmrem.dispose();room.dispose()}
      const rim=new T.DirectionalLight(0x82caff,1.1),warm=new T.DirectionalLight(0xfff3e2,2.25)
      rim.position.set(3,1,-4)
      scene.add(rim,warm)
      const bounds=new T.Box3()
      roots.forEach(n=>bounds.expandByObject(n))
      for(const chain of joints)if(chain?.[0])bounds.expandByObject(chain[0])
      if(!bounds.isEmpty())home=bounds.getBoundingSphere(new T.Sphere())
      home.radius=Math.max(home.radius,.1)
      // Only actual scene surfaces receive the studio shadow.
      renderer.shadowMap.enabled=true
      renderer.shadowMap.type=T.PCFSoftShadowMap
      warm.castShadow=true
      const radius=home.radius
      warm.target.position.copy(home.center)
      warm.position.set(-1.65,2,.35).multiplyScalar(radius).add(home.center)
      scene.add(warm.target)
      const shadow=warm.shadow
      shadow.mapSize.set(1024,1024)
      shadow.normalBias=.0007*radius
      shadow.bias=-.0001
      Object.assign(shadow.camera,{left:-radius,right:radius,top:radius,bottom:-radius,near:radius,far:5*radius})
      shadow.camera.updateProjectionMatrix()
      camera.near=Math.min(.01,home.radius/500)
      camera.far=Math.max(1000,home.radius*150)
      resize()
      controls.target.copy(home.center)
      camera.position.copy(home.center).add(new T.Vector3(0,.7,4.8).multiplyScalar(home.radius/Math.min(1,camera.aspect)))
      observer.observe(el)
      el.addEventListener('pointerdown',start)
      el.addEventListener('pointerup',pick)
      view.current={frame,camera:()=>({position:camera.position.toArray(),target:controls.target.toArray(),fov:camera.fov}),reset:()=>{fired.clear();facet=undefined;outline=true;invalidate()}}
      redraw.current=invalidate
      // Frame the subjects when a broad, thin support dominates the bounds.
      // All always fits the entire scene, including that support.
      const subjects=new T.Box3()
      for(const root of roots.values()){
        const b=new T.Box3().setFromObject(root)
        const size=b.getSize(new T.Vector3())
        const support=b.min.y<=bounds.min.y+.01*radius && size.y<.05*radius && Math.min(size.x,size.z)>radius
        if(!support)subjects.union(b)
      }
      composition=!joints.length&&!subjects.isEmpty()?subjects.getBoundingSphere(new T.Sphere()):home
      frame(undefined,false,composition)
      ready(true)
      message('')
    }
    load().catch(e=>{if(!disposed)message(e.message||'Could not load scene')})
    return ()=>{
      disposed=true
      request.abort()
      cancelAnimationFrame(raf)
      observer.disconnect()
      el.removeEventListener('pointerdown',start)
      el.removeEventListener('pointerup',pick)
      redraw.current=undefined
      view.current=null
      controls?.dispose()
      dispose(scene)
      env?.dispose()
      renderer?.dispose()
    }
  },[url,version,view,ready])
  return <div className={s.viewport}>
    <canvas aria-label="Live scene" ref={canvas}/>
    {status&&<div className={s.status} role="status">{status}</div>}
  </div>
}
