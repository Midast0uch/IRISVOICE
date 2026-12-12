'use client'

import React, { useEffect, useMemo, useRef, useState } from 'react'
import { boardApi, type BoardObject } from '@/lib/workspace/boardApi'
import { paint } from '@/lib/workspace/paint'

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
      if (count !== null) timer = setTimeout(() => setCount(count >= layers.length*5 ? null : count+1), 115)
    }
    void draw(target)
    return () => { cancelled = true; clearTimeout(timer) }
  }, [body, count, frame, images, layers, o.head_version, spread, svg])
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
        body: new XMLSerializer().serializeToString(copy), base_version: o.head_version, by: 'user' })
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
  return <div data-hit="plate-control" className="iris-drawing" style={{ color: '#e4e9f0', font: '13px system-ui' }}>
    <style>{'.iris-drawing button{padding:5px 8px;border-radius:5px;color:inherit;background:#263240;cursor:pointer}.iris-drawing button[aria-pressed=true]{background:#a7ebde;color:#092433}.iris-drawing button:disabled{opacity:.45}.iris-drawing button:focus-visible{outline:2px solid #fff}'}</style>
    <div style={{ display:'flex', gap:6, alignItems:'center', flexWrap:'wrap', marginBottom:9 }}>
      <button disabled={locked} aria-pressed={pen} onClick={() => { setSpread(false); setPen(!pen) }}>Pen</button>
      <button disabled={locked} aria-pressed={watercolor} onClick={() => void write(root => {
        if (watercolor) root.removeAttribute('data-paint')
        else root.setAttribute('data-paint','watercolor')
      })}>Watercolor</button>
      {watercolor && <select aria-label="Wetness" disabled={locked} style={{background:'#263240'}} value={svg.getAttribute('data-wet') ?? '0.55'}
        onChange={e => void write(root => root.setAttribute('data-wet', e.target.value))}>
        <option value="0.15">Damp</option><option value="0.55">Wet</option><option value="0.95">Flowing</option>
      </select>}
      {pen && <><select aria-label="Brush" style={{background:'#263240'}} value={brush} onChange={e => setBrush(e.target.value)}>
          <option value="ink">Ink</option><option value="wash">Wash</option><option value="dry">Dry brush</option>
        </select><input type="color" aria-label="Ink" value={ink} onChange={e => setInk(e.target.value)} />
        <input type="range" aria-label="Stroke width" min={1} max={40} value={width} onChange={e => setWidth(+e.target.value)} style={{width:74}} /></>}
      <button disabled={busy} onClick={() => { setPen(false); setSpread(false); setCount(count === null ? 1 : null) }}>{count === null ? 'Replay' : 'Stop'}</button>
      <button disabled={locked} aria-pressed={spread} onClick={() => { setPen(false); setSpread(!spread) }}>Separate layers</button>
      <button disabled={locked || layers.length >= 32} onClick={() => void write((root, gs) => {
        const g = document.createElementNS(ns,'g')
        g.setAttribute('data-layer','Ink ' + (gs.length + 1))
        root.append(g)
        select(-1)
      })}>+ Layer</button>
    </div>
    <div style={{ display:'grid', gridTemplateColumns:'minmax(0,1fr) 152px', gap:12 }}>
      <div style={{ position:'relative', aspectRatio:w/h, alignSelf:'center', background:spread?'#111e28':'transparent', overflow:'hidden' }}>
        <canvas ref={painted} width={Math.max(1,Math.round(w*scale))} height={Math.max(1,Math.round(h*scale))}
          style={{position:'absolute',inset:0,width:'100%',height:'100%',visibility:spread || fallback?'hidden':'visible'}} />
        {images.map((src,i) => <img key={i} src={src} alt="" draggable={false} style={{position:'absolute', inset:0, width:'100%',height:'100%',
          opacity:(!spread && !fallback) || i >= frame ? 0 : spread && active !== i ? .55 : 1,
          transform:spread ? 'translateY(' + (31 - 62*i/Math.max(1,images.length-1)) + '%) rotateX(65deg) rotateZ(-23deg) scale(.62)' : 'none',
          outline:spread ? '2px solid #95d4d6' : undefined,
          transition:window.matchMedia('(prefers-reduced-motion: reduce)').matches ? 'none' : 'transform .65s cubic-bezier(.2,.7,.2,1), opacity .3s'}} />)}
        <svg aria-label={o.title} role="img" viewBox={[x,y,w,h].join(' ')} style={{width:'100%',height:'100%',position:'absolute',inset:0,touchAction:pen?'none':'auto',cursor:pen?'crosshair':'default'}}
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
      <div style={{display:'flex',flexDirection:'column',gap:5}}>
        <b>Layers · {layers.length}</b>
        {layers.map((g,i) => <div key={i} style={{display:'flex',gap:4,order:layers.length-i,opacity:i>=frame ? .35 : 1}}>
          <button disabled={locked} aria-label={'Visibility '+g.getAttribute('data-layer')} aria-pressed={g.getAttribute('display')!=='none'}
            onClick={() => void write((_,gs) => g.getAttribute('display')==='none'?gs[i].removeAttribute('display'):gs[i].setAttribute('display','none'))}>{g.getAttribute('display')==='none'?'○':'●'}</button>
          <button style={{flex:1,overflow:'hidden',whiteSpace:'nowrap',textOverflow:'ellipsis',textAlign:'left'}} aria-pressed={active===i} onClick={() => select(i)}>{g.getAttribute('data-layer')}</button>
        </div>)}
        <div style={{order:40,display:'flex',gap:4}}>
          {[-1,1].map(d=><button key={d} disabled={locked || !layers[active+d]} onClick={() => void write((_,gs) => {
            if (d===1) gs[active+1].after(gs[active]); else gs[active-1].before(gs[active])
            select(active+d)
          })}>{d===1?'Raise':'Lower'}</button>)}
        </div>
      </div>
    </div>
    {error && <div role="alert">{error}</div>}
    {fallback && <div role="status">Paint preview unavailable. Showing the original vectors.</div>}
  </div>
}
