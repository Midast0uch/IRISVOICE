'use client'

import React, { useEffect, useMemo, useRef, useState } from 'react'
import { boardApi, type BoardObject } from '@/lib/workspace/boardApi'
import { useBoardStore } from '@/stores/boardStore'
import { paint } from '@/lib/workspace/paint'

import { Studio, Navigator } from './Studio'
import {LayerSpace,DepthMark} from './LayerSpace'
import styles from './Studio.module.css'
import { Brush, ChevronDown, ChevronUp, Eye, EyeOff, Minus, Pause, PenTool, Play, Plus, Square, Droplets, Paintbrush, Maximize, Hand } from 'lucide-react'
import ui from './Drawing.module.css'

const ns = 'http://www.w3.org/2000/svg'
const groups = (svg: Element) => Array.from(svg.children).filter(e => e.localName === 'g' && e.hasAttribute('data-layer'))
const encode = (svg: Element) => 'data:image/svg+xml;charset=utf-8,' + encodeURIComponent(new XMLSerializer().serializeToString(svg))

/** One ordinary SVG revision per edit. Render untrusted artwork only through img. */
export function Drawing({ body, projectId, o }: { body: string; projectId: string; o: BoardObject }) {
  const svg = useMemo(() => new DOMParser().parseFromString(body, 'image/svg+xml').documentElement, [body])
  const watercolor = svg.getAttribute('data-paint') === 'watercolor'
  const [brush, setBrush] = useState(watercolor ? 'wash' : 'ink')
  const painted = useRef<HTMLCanvasElement>(null)
  const [fallback, setFallback] = useState(false)
  const layers = useMemo(() => groups(svg), [svg])
  const [selected, select] = useState(-1)
  const active = selected < 0 ? layers.length - 1 : Math.min(selected, layers.length - 1)
  const [spread, setSpread] = useState(false)
  const [count, setCount] = useState<number | null>(null)
  const [paused, pause] = useState(false)
  const [zoom, zoomTo] = useState(1)
  const viewport = useRef<HTMLDivElement>(null)
  const drag = useRef<{ id:number; x:number; y:number } | null>(null)
  const previousZoom = useRef(1)
  React.useLayoutEffect(() => {
    const v = viewport.current
    if (v) {
      const ratio = zoom / previousZoom.current
      v.scrollLeft = (v.scrollLeft + v.clientWidth / 2) * ratio - v.clientWidth / 2
      v.scrollTop = (v.scrollTop + v.clientHeight / 2) * ratio - v.clientHeight / 2
    }
    previousZoom.current = zoom
  }, [zoom])
  const palette = useMemo(() => {
    const colors = new Set<string>()
    for (const match of body.matchAll(/(?:fill|stroke|stop-color)=["'](#[a-f\d]{6})["']/gi)) {
      colors.add(match[1].toLowerCase())
      if (colors.size === 8) break
    }
    return Array.from(colors)
  }, [body])
  const [draft, setDraft] = useState<number | null>(null)
  const [pen, setPen] = useState(false)
  const [ink, setInk] = useState('#eb482c')
  const [width, setWidth] = useState(5)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const line = useRef<SVGPathElement>(null)
  const stroke = useRef<{ points: string; version: number; pointer: number } | null>(null)
  const [x, y, w, h] = (svg.getAttribute('viewBox') || '').trim().split(/[ ,]+/).map(Number)
  const images = useMemo(() => {
    if (layers.length > 32 || body.length > 400000) return []
    return layers.map((_, i) => {
      const copy = svg.cloneNode(true) as Element
      groups(copy).forEach((g, n) => { if (n !== i) g.remove() })
      return encode(copy)
    })
  }, [body, svg, layers])
  const frame = count === null ? layers.length : Math.ceil(count / 5)
  useEffect(() => {
    const target = painted.current
    if (!target || spread || !images.length) return
    let cancelled = false
    let timer: ReturnType<typeof setTimeout>
    async function draw(canvas: HTMLCanvasElement) {
      const tmp = document.createElement('canvas')
      tmp.width = canvas.width
      tmp.height = canvas.height
      let source = body
      if (count !== null) {
        const copy = svg.cloneNode(true) as Element
        groups(copy).forEach((g,i) => {
          if (i >= frame) g.remove()
          else if (i === frame - 1) {
            const n = Math.ceil(g.children.length * (count - i * 5) / 5)
            while (g.children.length > n) g.lastElementChild?.remove()
          }
        })
        source = new XMLSerializer().serializeToString(copy)
      }
      try {
        await paint(tmp,source)
        if (cancelled) return
        const ctx = canvas.getContext('2d')!
        ctx.clearRect(0,0,tmp.width,tmp.height)
        ctx.drawImage(tmp,0,0)
        canvas.dataset.ready = String(o.head_version)
        setFallback(false)
      } catch {
        if (cancelled) return
        setFallback(true)
      }
      if (!paused && count !== null) timer = setTimeout(() => setCount(count >= layers.length*5 ? null : count+1), 115)
    }
    void draw(target)
    return () => { cancelled = true; clearTimeout(timer) }
  }, [body, count, frame, images, layers, o.head_version, spread, svg, paused])
  if (!images.length || ![x, y, w, h].every(Number.isFinite) || w <= 0 || h <= 0) {
    return <img src={encode(svg)} alt={o.title} style={{ maxWidth: '100%' }} />
  }
  const write = async (edit: (copy: Element, gs: Element[]) => void) => {
    if (busy) return
    setError('')
    setBusy(true)
    try {
      const copy = svg.cloneNode(true) as Element
      edit(copy, groups(copy))
      const result = await boardApi.upsert(projectId, { object_id: o.id, kind: o.kind, title: o.title,
        body: new XMLSerializer().serializeToString(copy), base_version: o.head_version, expected_head:o.head_version, by: 'user' })
      const store=useBoardStore.getState()
      if(store.boards[projectId]?.objects[o.id]?.head_version===o.head_version)
        store.applyEvent({type:'board:object_upserted',project_id:projectId,object:result.object,rev:result.rev})
      if (result.branched) setError('Concurrent edit saved. Compare versions before continuing.')
    } catch (e) { setError((e as Error).message) }
    finally { setBusy(false) }
  }
  const coord = (e: React.PointerEvent<SVGSVGElement>) => {
    const r = e.currentTarget.getBoundingClientRect()
    return Math.round(x + w * (e.clientX - r.left) / r.width) + ' ' + Math.round(y + h * (e.clientY - r.top) / r.height)
  }
  const locked = busy || count !== null
  const current = layers[active]
  const scale = Math.min(1,2048 / Math.max(w,h))
  const wet = svg.getAttribute('data-wet') ?? '0.55'
  const ticks = layers.length * 5
  const seek = (n: number | null, hold = false) => {
    setPen(false)
    setSpread(false)
    pause(hold)
    setCount(n)
  }
  const opacity = draft ?? Math.round(100 * Number(current.getAttribute('opacity') ?? 1))
  const commitOpacity = () => {
    if (draft === null) return
    setDraft(null)
    void write((_,gs) => gs[active].setAttribute('opacity', String(draft / 100)))
  }
  const layerName=current.getAttribute('data-layer') || 'Layer '+(active+1)
  return <Studio projectId={projectId} o={o} label="Drawing" icon={<PenTool/>} target={layerName}
    anchor={{type:'part',value:{name:layerName,index:active}}} dirty={busy||draft!==null}
    tools={<>
      <button title="Pan when zoomed" aria-pressed={!pen} onClick={() => {setSpread(false);setPen(false)}}><Hand/></button>
      {([['ink',PenTool,'Ink'],['wash',Droplets,'Wash'],['dry',Paintbrush,'Dry brush']] as const).map(([id,Icon,label]) =>
        <button key={id} disabled={locked} title={label} aria-pressed={pen && brush===id}
          onClick={() => { setSpread(false); setPen(true); setBrush(id) }}><Icon/><span>{label}</span></button>)}
      <button className={ui.push} title="Separate layers" disabled={locked} aria-pressed={spread}
        onClick={() => { setPen(false); zoomTo(1); setSpread(!spread) }}><DepthMark/><span>Depth</span></button>
    </>}
    left={<>
        <div className={ui.bar}><small>{layers.length} of 32 layers</small>
          <button className={ui.push} title="Add layer" disabled={locked || layers.length>=32} onClick={() => void write((root,gs) => {
            const g = document.createElementNS(ns,'g')
            let n = gs.length + 1
            while (gs.some(layer => layer.getAttribute('data-layer')==='Ink '+n)) n++
            g.setAttribute('data-layer','Ink '+n)
            root.append(g)
            select(-1)
          })}><Plus/></button>
        </div>
      <Navigator active={String(active)} onSelect={id=>{setDraft(null);select(Number(id))}}
        items={layers.map((g,i)=>{
          const visible=g.getAttribute('display')!=='none'
          const name=g.getAttribute('data-layer')||'Layer '+(i+1)
          return {id:String(i),name,detail:i>=frame?'Pending replay':visible?'Visible':'Hidden',
            icon:<img src={images[i]} alt=""/>,action:<button disabled={locked} aria-label={'Visibility '+name} aria-pressed={visible}
              onClick={()=>void write((_,gs)=>visible?gs[i].setAttribute('display','none'):gs[i].removeAttribute('display'))}>
              {visible?<Eye/>:<EyeOff/>}</button>}
        }).reverse()}/>
    </>}
    right={<>
      <section className={styles.section}><strong>Brush</strong>
        <label className={styles.line}>Color <input type="color" aria-label="Stroke color" value={ink} onChange={e=>setInk(e.target.value)}/></label>
        <div className={styles.swatches}>{palette.map(color=><button key={color} title={'Use '+color} aria-pressed={ink===color}
          style={{backgroundColor:color}} onClick={()=>setInk(color)}/>)}</div>
        <label><span className={styles.line}>Width<output>{width} px</output></span>
          <input type="range" aria-label="Stroke width" min={1} max={80} value={width} onChange={e=>setWidth(+e.target.value)}/></label>
      </section>
      <section className={styles.section}>
        <div className={ui.bar}>
          <span className={ui.name}>{current.getAttribute('data-layer')}</span>
          {[1,-1].map(d => <button key={d} title={d===1?'Raise layer':'Lower layer'} disabled={locked || !layers[active+d]} onClick={() => void write((_,gs) => {
            if (d===1) gs[active+1].after(gs[active]); else gs[active-1].before(gs[active])
            select(active+d)
          })}>{d===1?<ChevronUp/>:<ChevronDown/>}</button>)}
        </div>
        <label><span className={styles.line}>Opacity<output>{opacity}%</output></span>
          <input type="range" aria-label="Layer opacity" disabled={locked} min={0} max={100} value={opacity}
            onChange={e => setDraft(+e.target.value)} onPointerUp={commitOpacity} onKeyUp={commitOpacity}
            onPointerCancel={() => setDraft(null)} onBlur={commitOpacity}/>
        </label>
        <div className={ui.bar}>
          <button disabled={locked} aria-pressed={watercolor} onClick={() => void write(root => {
            if (watercolor) root.removeAttribute('data-paint')
            else root.setAttribute('data-paint','watercolor')
          })}><Brush/>Watercolor</button>
          {watercolor && <select aria-label="Wetness" disabled={locked} value={wet}
            onChange={e => void write(root => root.setAttribute('data-wet', e.target.value))}>
            {!['0.15','0.55','0.95'].includes(wet) && <option value={wet}>{Math.round(+wet*100)}%</option>}
            <option value="0.15">Damp</option><option value="0.55">Wet</option><option value="0.95">Flowing</option>
          </select>}
        </div>
      </section>
    </>}
    footer={spread?<span>Drag to orbit / Flat to edit</span>:<>
          <button className={ui.push} title="Zoom out" disabled={zoom===1} onClick={() => zoomTo(zoom/2)}><Minus/></button>
          <button title="Fit artwork" onClick={() => zoomTo(1)}><Maximize/>{zoom===1?'Fit':zoom+'×'}</button>
          <button title="Zoom in" disabled={spread || zoom>=8} onClick={() => zoomTo(zoom*2)}><Plus/></button>
    </>}
    timeline={
        <div className={ui.timeline}>
          <button disabled={busy} onClick={() => count===null ? seek(1) : pause(!paused)}>
            {count!==null && !paused ? <Pause/> : <Play/>}{count===null?'Replay':paused?'Resume':'Pause'}
          </button>
          {count!==null && <button title="Stop replay" onClick={() => seek(null)}><Square/></button>}
          <input type="range" aria-label="Drawing progress" min={0} max={ticks} disabled={busy}
            value={count ?? ticks} onChange={e => seek(+e.target.value,true)} />
          <output>{count===null ? 'Timelapse' : layers[frame-1]?.getAttribute('data-layer') || 'Start'}</output>
        </div>
    }>
        <LayerSpace open={spread} active={String(active)} ratio={w/h} onClose={()=>setSpread(false)}
          onPick={id=>{setDraft(null);select(Number(id))}} layers={layers.map((g,i)=>({
            id:String(i),name:g.getAttribute('data-layer')||'Layer '+(i+1),hidden:g.getAttribute('display')==='none',
            art:<img src={images[i]} alt=""/>
          })).reverse()}/>
        <div className={ui.viewport} inert={spread} ref={viewport}
          onPointerDown={e => {
            if (pen || zoom===1 || !e.isPrimary || e.button!==0) return
            e.currentTarget.setPointerCapture(e.pointerId)
            drag.current = { id:e.pointerId, x:e.clientX+e.currentTarget.scrollLeft, y:e.clientY+e.currentTarget.scrollTop }
          }}
          onPointerMove={e => {
            const p = drag.current
            if (p?.id===e.pointerId) e.currentTarget.scrollTo(p.x-e.clientX,p.y-e.clientY)
          }}
          onLostPointerCapture={() => { drag.current=null }}>
          <div className={ui.sheet} style={{width:zoom*100+'%',height:zoom*100+'%'}}>
            <div className={ui.paper} style={{width:'min(100%, '+(100*w/h)+'cqh)', aspectRatio:w/h}}>
              <canvas ref={painted} width={Math.max(1,Math.round(w*scale))} height={Math.max(1,Math.round(h*scale))}
                style={{position:'absolute',inset:0,width:'100%',height:'100%',visibility:fallback?'hidden':'visible'}} />
              {images.map((src,i) => <img key={i} src={src} alt="" draggable={false} style={{position:'absolute', inset:0, width:'100%',height:'100%',
                opacity:!fallback || i>=frame?0:1}} />)}
              <svg aria-label={o.title} role="img" viewBox={[x,y,w,h].join(' ')} style={{width:'100%',height:'100%',position:'absolute',inset:0,touchAction:pen || zoom>1?'none':'auto',cursor:pen?'crosshair':zoom>1?'grab':'default'}}
                onPointerDown={e => {
                  if (!pen || locked || !e.isPrimary || e.button !== 0) return
                  if (current.getAttribute('display') === 'none') { setError('Show this layer before drawing.'); return }
                  e.currentTarget.setPointerCapture(e.pointerId)
                  stroke.current = {points:'M'+coord(e)+' l0 0', version:o.head_version, pointer:e.pointerId}
                }}
                onPointerMove={e => {
                  const s = stroke.current
                  if (!s || e.pointerId !== s.pointer || s.points.length > 50000) return
                  s.points += ' L'+coord(e)
                  line.current?.setAttribute('d', s.points)
                }}
                onPointerCancel={() => { stroke.current=null; line.current?.removeAttribute('d') }}
                onPointerUp={e => {
                  const s = stroke.current
                  if (!s || s.pointer !== e.pointerId) return
                  stroke.current=null
                  line.current?.removeAttribute('d')
                  if (s.version !== o.head_version) { setError('The drawing changed during this stroke. Draw it again.'); return }
                  void write((_,gs) => {
                    const p=document.createElementNS(ns,'path')
                    if (brush !== 'ink') p.setAttribute('data-brush',brush)
                    for (const [k,v] of Object.entries({d:s.points,fill:'none',stroke:ink,'stroke-width':String(width),'stroke-linecap':'round','stroke-linejoin':'round'})) p.setAttribute(k,v)
                    gs[active].append(p)
                  })
                }}>
                <path ref={line} fill="none" stroke={ink} strokeWidth={width} strokeLinecap="round" strokeLinejoin="round" />
              </svg>
            </div>
          </div>
        </div>
    {error && <div className={styles.toast} role="alert">{error}</div>}
    {fallback && <div className={styles.toast} role="status">Paint preview unavailable. Showing the original vectors.</div>}
    {busy && <div className={styles.toast} role="status">Saving</div>}
  </Studio>
}
