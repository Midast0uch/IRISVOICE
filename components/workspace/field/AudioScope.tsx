'use client'

import React,{useEffect,useRef,useState} from 'react'
import {Download,RotateCcw,SlidersHorizontal} from 'lucide-react'
import {boardApi,type BoardObject} from '@/lib/workspace/boardApi'
import {useBoardStore} from '@/stores/boardStore'
import ui from './Studio.module.css'
import s from './AudioScope.module.css'

export function AudioScope({player,playing}:{player:React.RefObject<HTMLMediaElement|null>;playing:boolean}){
  const canvas=useRef<HTMLCanvasElement>(null)
  const meter=useRef<HTMLOutputElement>(null)
  const [available,report]=useState(true)
  useEffect(()=>{
    const el=player.current,screen=canvas.current
    const pen=screen?.getContext('2d')
    if(!el||!screen||!pen)return
    let ctx:AudioContext|undefined,analyser:AnalyserNode|undefined
    let raf=0,last=0,w=0,h=0
    const motion=matchMedia('(prefers-reduced-motion: reduce)')
    const levels=new Float32Array(241)
    const bins=new Uint8Array(1024),samples=new Float32Array(2048)
    const texture=Array.from({length:1100},(_,i)=>[
      (i*.61803399)%1,Math.sin(i*39.19),Math.cos(i*47.13),i%3
    ])
    function frame(now:number){
      raf=0
      if(!pen||!el||!w||!h)return
      const active=!el.paused&&!el.ended
      if(active)raf=requestAnimationFrame(frame)
      if(active&&now-last<(motion.matches?200:32))return
      last=now
      const t=active&&!motion.matches?el.currentTime:0
      let peak=0,sum=0
      if(active&&analyser){
        analyser.getByteFrequencyData(bins)
        analyser.getFloatTimeDomainData(samples)
        for(const v of samples){peak=Math.max(peak,Math.abs(v));sum+=v*v}
      }else bins.fill(0)
      const power=Math.min(1,Math.sqrt(sum/samples.length)*3)
      if(meter.current)meter.current.textContent=peak? (20*Math.log10(peak)).toFixed(1)+' dBFS':'−∞ dBFS'
      const mid=h*.51,amp=Math.min(h*.29,w*.18)
      pen.clearRect(0,0,w,h)
      pen.globalCompositeOperation='lighter'
      const grad=pen.createLinearGradient(0,0,w,0)
      for(const [x,c] of [[0,'#49eaff00'],[.17,'#42dadb'],[.44,'#67ffd0'],[.7,'#5cafff'],[.9,'#9688ff'],[1,'#6874ff00']] as const)grad.addColorStop(x,c)
      pen.strokeStyle=grad
      pen.fillStyle=grad
      // The horizontal axis runs from low to high frequency on a logarithmic scale.
      levels.fill(0)
      for(let i=0;i<240;i++){
        const end=Math.ceil(Math.pow(1024,(i+1)/240))
        for(let j=Math.floor(Math.pow(1024,i/240));j<end;j++)levels[i]=Math.max(levels[i],bins[j]/255)
        pen.globalAlpha=.23
        const bar=levels[i]*h*.13
        pen.fillRect(w*i/240,h-5-bar,Math.max(1,w/360),1+bar)
      }
      for(let line=0;line<34;line++){
        const phase=line%2*Math.PI+line*.033-t*1.7
        pen.beginPath()
        for(let i=0;i<=240;i++){
          const u=i/240,a=u*14+phase
          const radius=amp*Math.sin(Math.PI*u)*(.68+power*.28+levels[i]*.38)
          const y=mid+Math.sin(a)*radius+amp*.16*Math.sin(8*u-t*.7)+radius*.2*Math.sin(a*2+line*.09)
          pen.lineTo(u*w,y)
        }
        pen.lineWidth=line%8===0?1.45:.7
        pen.globalAlpha=line%8===0?.74:.16
        pen.stroke()
      }
      for(const [x,j,k,band] of texture){
        const u=(x+t*(.018+band*.006))%1
        const a=u*14+band*Math.PI+.5+j*.65-t*1.7
        const depth=.5+.5*Math.cos(a)
        const r=amp*Math.sin(Math.PI*u)*(.7+.5*k+power*.33+levels[Math.floor(u*240)]*.36)
        const y=mid+Math.sin(a)*r+amp*.16*Math.sin(8*u-t*.7)+j*amp*.16
        const size=.65+depth*(1.25+power)
        pen.globalAlpha=.16+depth*.55
        pen.fillRect(u*w,y,size,size)
      }
      pen.globalAlpha=1
      pen.globalCompositeOperation='source-over'
    }
    function redraw(){if(!raf)raf=requestAnimationFrame(frame)}
    function start(){
      if(!el)return
      try{
        if(!ctx){
          ctx=new AudioContext()
          analyser=ctx.createAnalyser()
          analyser.fftSize=samples.length
          analyser.connect(ctx.destination)
          ctx.createMediaElementSource(el).connect(analyser)
        }
        void ctx.resume().catch(()=>report(false))
      }catch{report(false)}
      redraw()
    }
    const observer=new ResizeObserver(()=>{
      w=screen.clientWidth;h=screen.clientHeight
      const ratio=Math.min(2,window.devicePixelRatio)
      screen.width=w*ratio;screen.height=h*ratio
      pen.setTransform(ratio,0,0,ratio,0,0)
      redraw()
    })
    observer.observe(screen)
    el.addEventListener('play',start)
    el.addEventListener('pause',redraw)
    if(!el.paused)start()
    return ()=>{
      el.removeEventListener('play',start)
      el.removeEventListener('pause',redraw)
      observer.disconnect()
      cancelAnimationFrame(raf)
      void ctx?.close().catch(()=>{})
    }
  },[player])
  return <div className={s.scope}>
    <div><span>{available?(playing?'LIVE SPECTRUM':'SIGNAL • STANDBY'):'ANALYSIS UNAVAILABLE'}</span>
      <output aria-live="off" ref={meter}/></div>
    <canvas ref={canvas} aria-label="Frequency spectrum and sound-reactive spirals"/>
    <div><span>BASS</span><span>MIDS</span><span>TREBLE</span></div>
  </div>
}

export function AudioContours({path,duration,start,stop,at,seek}:{
  path:string;duration:number;start:number;stop:number;at:number;seek:(t:number)=>void
}){
  const id=React.useId().replace(/:/g,'')
  const [hover,point]=useState<number>()
  const percent=(time:number)=>Math.max(0,Math.min(100,100*time/duration))+'%'
  const cursor=percent(at)
  return <div className={s.contours}>
    <div className={s.ticks} aria-hidden>
      {[0,.25,.5,.75,1].map(f=><span key={f}>{(duration*f).toFixed(2)} s</span>)}
    </div>
    <div className={s.relief}>
      <svg viewBox="0 0 720 88" preserveAspectRatio="none" role="img" aria-label="Relative audio peaks over time">
        <defs>
          <linearGradient id={id+'light'}>
            <stop stopColor="#42e3d1"/><stop offset=".42" stopColor="#90fff0"/>
            <stop offset=".68" stopColor="#60bdff"/><stop offset="1" stopColor="#ab92ff"/>
          </linearGradient>
          <path id={id+'ridge'} d={path} vectorEffect="non-scaling-stroke"/>
          <clipPath id={id+'range'}><rect x={720*start/duration} width={720*(stop-start)/duration} height="88"/></clipPath>
          <g id={id+'land'} fill="none" stroke={'url(#'+id+'light)'}>
            {Array.from({length:9},(_,i)=><use key={i} href={'#'+id+'ridge'}
              transform={'translate(0 '+(59+i*3)+') scale(1 '+(1-i*.088)+')'}
              opacity={i===0?1:.48-i*.042} strokeWidth={i===0?1.5:.85}/>)}
          </g>
        </defs>
        <use href={'#'+id+'land'} opacity=".2"/>
        <use href={'#'+id+'land'} clipPath={'url(#'+id+'range)'}/>
      </svg>
      <i className={s.interval} style={{left:percent(start),right:percent(duration-stop)}}/>
      <i className={s.cursor} style={{left:cursor}}/>
      {hover!==undefined&&<i className={s.hover} style={{left:percent(hover)}}><span>{hover.toFixed(2)}s</span></i>}
      <input aria-label="Seek waveform" aria-valuetext={at.toFixed(2)+' seconds'} type="range" min={0} max={duration} step="any" value={at}
        onPointerMove={e=>{const r=e.currentTarget.getBoundingClientRect();point(Math.max(0,Math.min(duration,(e.clientX-r.left)*duration/r.width)))}}
        onPointerLeave={()=>point(undefined)} onChange={e=>seek(+e.target.value)}/>
    </div>
  </div>
}

const knobs=[
  ['pitch','Pitch',-12,12,.5,0,' st'],
  ['low_db','Bass',-24,24,1,0,' dB'],
  ['mid_db','Midrange',-24,24,1,0,' dB'],
  ['high_db','Treble',-24,24,1,0,' dB'],
  ['highpass','Low cut',0,8000,20,0,' Hz'],
  ['lowpass','High cut',0,20000,200,0,' Hz'],
  ['compress','Compression',1,20,.5,1,':1'],
  ['width','Stereo width',0,3,.1,1,'×'],
  ['reverb','Reverb',0,1,.05,0,''],
  ['delay_ms','Echo',0,2000,20,0,' ms'],
  ['decay','Echo decay',0,.9,.05,.4,'']
] as const
type Settings=Record<string,number>
function recipe(settings:Settings){
  const {low_db=0,mid_db=0,high_db=0,delay_ms,decay=.4,telephone,chorus,reverse,...fx}=settings
  return {...fx,...(low_db||mid_db||high_db?{eq:{low_db,mid_db,high_db}}:{}),
    ...(delay_ms?{echo:{delay_ms,decay}}:{}),...(telephone&&{telephone:true}),
    ...(chorus&&{chorus:true}),...(reverse&&{reverse:true})}
}

function unpack(raw:unknown){
  if(!raw||typeof raw!=='object'||Array.isArray(raw))throw Error('Provide a Reel fx object.')
  const next:Settings={}
  for(const [key,v] of Object.entries(raw)){
    if(['telephone','chorus','reverse'].includes(key)){
      if(typeof v!=='boolean')throw Error(key+' needs true or false.')
      if(v)next[key]=1
      continue
    }
    const group=key==='eq'||key==='echo'
    if(group&&(!v||typeof v!=='object'||Array.isArray(v)))throw Error('Invalid '+key)
    if(key==='echo'&&(!('delay_ms' in v)||!('decay' in v)))throw Error('Echo needs delay_ms and decay.')
    for(const [k,n] of Object.entries(group?v:{[key]:v})){
      const knob=knobs.find(([id])=>id===k)
      const owner=k.endsWith('_db')?'eq':['delay_ms','decay'].includes(k)?'echo':k
      if(!knob||owner!==key)throw Error('Unknown effect '+k)
      const [,,min,max,step,normal]=knob
      const low=['highpass','lowpass','compress','delay_ms'].includes(k)?min+step:min
      if(typeof n!=='number'||!Number.isFinite(n)||n<low||n>max)throw Error(k+' must be between '+low+' and '+max)
      if(n!==normal)next[k]=n
    }
  }
  return next
}

export function useAudioMix(projectId:string,o:BoardObject,player:React.RefObject<HTMLMediaElement|null>,meta?:Record<string,unknown>){
  const original=typeof meta?.dry_sha==='string'&&/^[a-f0-9]{64}$/.test(meta.dry_sha)?boardApi.blobUrl(projectId,meta.dry_sha):''
  const [base]=useState<Settings>(()=>{
    try{return original?unpack(meta?.fx):{}}catch{return {}}
  })
  const [settings,set]=useState(base)
  const [json,edit]=useState<string>()
  const [preview,show]=useState('')
  const [dry,bypass]=useState(false)
  const [pending,wait]=useState('')
  const [notice,say]=useState('')
  const request=useRef<AbortController|null>(null)
  const fx=recipe(settings)
  const adjusted=JSON.stringify(fx)!==JSON.stringify(recipe(base))
  const dirty=adjusted||json!==undefined
  const reset=!!original&&adjusted&&!Object.keys(fx).length
  const canRender=adjusted&&json===undefined
  const endpoint='/api/board/'+encodeURIComponent(projectId)+'/objects/'+encodeURIComponent(o.id)+'/audio_fx'
  useEffect(()=>()=>{request.current?.abort()},[])
  useEffect(()=>()=>{if(preview)URL.revokeObjectURL(preview)},[preview])
  function update(next:Settings){
    if(preview)player.current?.pause()
    show('');bypass(false);say('');edit(undefined);set(next)
  }
  async function render(save:boolean){
    if(pending||!dirty)return
    const controller=new AbortController()
    request.current=controller
    wait(save?'Saving…':'Rendering…');say('')
    try{
      const response=await fetch(endpoint,{method:'POST',headers:{'Content-Type':'application/json'},
        body:JSON.stringify({fx,version:o.head_version,save}),signal:controller.signal})
      if(!response.ok)throw Error((await response.json()).error||'Could not process the audio.')
      player.current?.pause()
      if(save){
        const result=await response.json()
        const store=useBoardStore.getState()
        if(store.boards[projectId]?.objects[o.id]?.head_version===o.head_version)
          store.applyEvent({type:'board:object_upserted',project_id:projectId,object:result.object,rev:result.rev})
      }else{
        const blob=await response.blob()
        if(!controller.signal.aborted){show(URL.createObjectURL(blob));bypass(false)}
      }
    }catch(err){if(!controller.signal.aborted)say((err as Error).message)}
    finally{if(!controller.signal.aborted)wait('')}
  }
  const inspector=<fieldset disabled={!!pending} className={s.rack+' '+ui.section}>
    <div><strong><SlidersHorizontal/> Sound shaping</strong>
      <button title="Reset effects" aria-label="Reset effects" onClick={()=>update({})}><RotateCcw/></button></div>
    <small>Applies to the whole clip, up to 5 minutes. In and Out set the playback loop.</small>
    {original&&<small>Mixing from source v{String(meta?.source_version)}. Saved settings are already loaded.</small>}
    {dirty&&<button onClick={()=>update(base)}>Discard changes</button>}
    {knobs.map(([key,name,min,max,step,normal,unit],i)=>{
      const value=settings[key]??normal
      if(key==='decay'&&!settings.delay_ms)return null
      return <React.Fragment key={key}>
        {i===4&&<strong>Filters and dynamics</strong>}{i===7&&<strong>Space</strong>}
        <label><span>{name}<output>{value===normal&&['highpass','lowpass','compress','delay_ms'].includes(key)?'Off':value+unit}</output></span>
          <input aria-label={name} type="range" min={min} max={max} step={step} value={value} onChange={e=>{
            const next={...settings,[key]:+e.target.value}
            if(next[key]===normal)delete next[key]
            update(next)
          }}/>
        </label>
      </React.Fragment>
    })}
    <div>{['chorus','telephone','reverse'].map(k=><button key={k} aria-pressed={!!settings[k]}
      onClick={()=>update({...settings,[k]:settings[k]?0:1})}>{k}</button>)}</div>
    <details><summary>Reel effects JSON</summary>
      <textarea aria-label="Reel effects JSON" value={json??JSON.stringify(fx,null,2)} rows={8}
        onChange={e=>edit(e.target.value)} onFocus={e=>e.target.select()}/>
      {json!==undefined&&<>
        <button onClick={()=>{try{update(unpack(JSON.parse(json)))}catch(err){say((err as Error).message)}}}>Apply JSON</button>
        <button onClick={()=>{edit(undefined);say('')}}>Cancel</button>
      </>}
    </details>
  </fieldset>
  const actions=<>
    {(preview||original)&&<button aria-pressed={dry} disabled={!!pending||adjusted&&!preview} onClick={()=>{player.current?.pause();bypass(!dry)}}>{dry?'Use mix':'Use original'}</button>}
      {preview&&<a className={s.download} title="Download mix as WAV" aria-label="Download mix as WAV" href={preview} download={o.title+'-mix.wav'}><Download/></a>}
    <button className={ui.primary} disabled={!canRender||!!pending||dry} onClick={()=>render(reset||!!preview)}>
      {pending||(reset?'Save original':preview?'Save revision':'Preview mix')}</button>
  </>
  return {inspector,actions,dirty,notice,src:dry||(adjusted&&!preview)?original:preview,label:dry||(adjusted&&!preview)?'Original':preview?'Mix preview':original?'Saved mix':'Source'}
}
