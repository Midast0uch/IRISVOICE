"use client"

/**
 * LocalModelSection - Agent > Local model (2026-12-06, owner: "it doesn't compliment the model surface page").
 *
 * The old section was a generic form: a GGUF dropdown, a context slider and a GPU-offload slider the loader
 * overrides (derive_config always runs chat/tool models fully on the GPU), plus Load/Unload buttons whose
 * card action only logged a warning. This pane shows the same facts and row style as the Models surface
 * (ModelBrowserPanel): the active model, the models on this PC with params/quant/size/MoE/fit, the profile
 * the next load uses, and Load/Unload that really send `load_local_model` / `unload_local_model`.
 * Downloads and the models folder stay on the Models surface ("Manage models").
 */

import { useCallback, useEffect, useState } from 'react'
import { HardDrive, Loader2 } from 'lucide-react'

interface LoadPlan { n_ctx: number; vram_gb: number; fits: boolean; reason: string }
interface LocalModel {
  path: string
  filename: string
  display_name: string
  size_gb: number
  params_b: number
  quantization: string
  native_ctx: number
  loaded: boolean
  plan?: LoadPlan
  has_vision?: boolean
  is_moe?: boolean
  active_params_b?: number | null
}

// The load profiles the backend knows (backend/agent/local_model_manager.py PROFILES). "custom" sends the
// user's own values as custom_params: the loader then uses them as given and skips its own sizing.
// These are llama.cpp (llama-server) settings; another inference engine would bring its own set.
const PROFILES: [string, string][] = [
  ['eco', 'eco'], ['balanced', 'balanced'], ['performance', 'performance'], ['voice_first', 'voice first'], ['research', 'research'], ['custom', 'custom'],
]

interface CustomParams { n_ctx: number; n_gpu_layers: number; kv: 'f16' | 'q8_0' | 'q4_0'; n_batch: number; flash_attn: boolean; cpu_moe: boolean }
const DEFAULT_CUSTOM: CustomParams = { n_ctx: 32768, n_gpu_layers: -1, kv: 'q8_0', n_batch: 2048, flash_attn: true, cpu_moe: false }
const CUSTOM_KEY = 'iris.localModel.custom.v1'
const CTX_CHOICES = [4096, 8192, 16384, 32768, 65536, 131072]

function readCustom(): CustomParams {
  try {
    const raw = typeof window !== 'undefined' ? window.localStorage.getItem(CUSTOM_KEY) : null
    return raw ? { ...DEFAULT_CUSTOM, ...JSON.parse(raw) } : DEFAULT_CUSTOM
  } catch { return DEFAULT_CUSTOM }
}

/** The custom profile as the loader's params (get_profile_params merges them over "balanced"). */
function toParams(c: CustomParams): Record<string, unknown> {
  return {
    n_ctx: c.n_ctx, n_gpu_layers: c.n_gpu_layers, cache_type_k: c.kv, cache_type_v: c.kv,
    n_batch: c.n_batch, flash_attn: c.flash_attn, ...(c.cpu_moe ? { cpu_moe: true } : {}),
  }
}
const ROWS_SHOWN = 6

function fmtParams(b?: number | null): string {
  if (!b) return ''
  return b >= 10 ? `${Math.round(b)}B` : `${b.toFixed(1).replace(/\.0$/, '')}B`
}
function fmtCtx(n?: number): string {
  if (!n) return ''
  return n >= 1024 ? `${Math.round(n / 1024)}k` : String(n)
}

export function LocalModelSection({ glowColor, values, sendMessage, updateField, onOpenModels }: {
  glowColor: string
  values?: Record<string, any>
  sendMessage?: (type: string, payload?: any) => boolean
  updateField: (sectionId: string, fieldId: string, value: any) => void
  onOpenModels: () => void
}) {
  const [models, setModels] = useState<LocalModel[] | null>(null)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState<'' | 'loading' | 'unloading'>('')
  const [showAll, setShowAll] = useState(false)
  const [custom, setCustomState] = useState<CustomParams>(readCustom)
  // Saved with the section (Apply), so the Models surface's Load and a later session use the same values.
  const setCustom = (patch: Partial<CustomParams>) => {
    const nx = { ...custom, ...patch }
    setCustomState(nx)
    try { window.localStorage.setItem(CUSTOM_KEY, JSON.stringify(nx)) } catch { /* private window: not remembered */ }
    updateField('local_model', 'local_model_custom_params', toParams(nx))
  }

  const status: string = values?.local_model_status || 'unloaded'
  const profile: string = values?.local_model_profile || 'balanced'
  const loaded = models?.find((m) => m.loaded) || null
  const selectedPath: string = values?.local_model_path || loaded?.path || ''
  const selected = models?.find((m) => m.path === selectedPath) || null

  const fetchModels = useCallback(async () => {
    const ctl = new AbortController()
    const timer = setTimeout(() => ctl.abort(), 15000)
    try {
      const res = await fetch('/api/models', { signal: ctl.signal })
      if (!res.ok) throw new Error(`HTTP ${res.status}`)
      const data = await res.json()
      setModels(Array.isArray(data.models) ? data.models : [])
      setError('')
    } catch (e) {
      setError(e instanceof Error && e.name !== 'AbortError' ? e.message : 'the backend did not answer')
    } finally {
      clearTimeout(timer)
    }
  }, [])

  useEffect(() => { fetchModels() }, [fetchModels])
  // A load or unload anywhere (here, the Models surface, a restart) changes which model is resident.
  useEffect(() => {
    const onStatus = (e: Event) => {
      const s = (e as CustomEvent<{ status?: string }>).detail?.status
      if (s && s !== 'loading') { setBusy(''); fetchModels() }
    }
    window.addEventListener('iris:local_model_status', onStatus)
    return () => window.removeEventListener('iris:local_model_status', onStatus)
  }, [fetchModels])

  const doLoad = () => {
    if (!selected || !sendMessage) return
    // with_projector explicit: the WS default is text-only (docs/specs/vision-single-server)
    const payload: Record<string, unknown> = { model_path: selected.path, profile, with_projector: true }
    if (profile === 'custom') payload.custom_params = toParams(custom)
    if (sendMessage('load_local_model', payload)) setBusy('loading')
    else setError('not connected to the backend')
  }
  const doUnload = () => {
    if (!sendMessage) return
    if (sendMessage('unload_local_model', {})) setBusy('unloading')
    else setError('not connected to the backend')
  }

  const statusColor = status === 'loaded' ? '#4ade80' : status === 'loading' || busy ? '#fbbf24' : status === 'error' ? '#ef4444' : 'rgba(255,255,255,0.4)'
  const statusWord = busy === 'loading' || status === 'loading' ? 'loading…' : busy === 'unloading' ? 'unloading…' : status

  const badges = (m: LocalModel) => (
    <>
      {m.is_moe && (
        <span className="ml-1.5 px-1 rounded text-[8px] font-semibold align-middle" style={{ color: '#22d3ee', border: '1px solid rgba(34,211,238,0.35)' }}
          title="Mixture of experts: only the active experts run per token">
          MoE{m.active_params_b ? ` · ${fmtParams(m.active_params_b)} active` : ''}
        </span>
      )}
      {m.has_vision && (
        <span className="ml-1.5 px-1 rounded text-[8px] font-semibold align-middle" style={{ backgroundColor: glowColor + '20', color: glowColor }}>VISION</span>
      )}
    </>
  )
  const facts = (m: LocalModel) => [fmtParams(m.params_b), m.quantization !== 'unknown' ? m.quantization : '', m.size_gb ? `${m.size_gb.toFixed(1)} GB` : '', m.native_ctx ? `${fmtCtx(m.native_ctx)} native` : '']
    .filter(Boolean).join(' · ')
  const planLine = (m: LocalModel) => m.plan
    ? (m.plan.fits ? `→ ${fmtCtx(m.plan.n_ctx)} ctx · ${m.plan.vram_gb.toFixed(1)} GB VRAM` : `⚠ ${m.plan.reason}`)
    : ''

  const list = models || []
  const rows = showAll ? list : list.slice(0, ROWS_SHOWN)

  return (
    <div className="flex flex-col gap-3 text-[11px]">
      {/* The active model */}
      <div className="rounded-xl px-3 py-2.5" style={{ background: 'rgba(255,255,255,0.03)', border: `1px solid ${glowColor}20` }}>
        <div className="flex items-center gap-2 mb-1">
          <HardDrive size={12} style={{ color: glowColor }} />
          <span className="text-[9px] font-bold tracking-wider uppercase" style={{ color: `${glowColor}90` }}>Active local model</span>
          <span className="ml-auto flex items-center gap-1 text-[9px]" style={{ color: statusColor }}>
            {(busy || status === 'loading') ? <Loader2 size={10} className="animate-spin" /> : <span className="inline-block w-1.5 h-1.5 rounded-full" style={{ background: statusColor }} />}
            {statusWord}
          </span>
        </div>
        {loaded ? (
          <>
            <div className="font-medium text-green-400 truncate">{loaded.display_name || loaded.filename}{badges(loaded)}</div>
            <div className="text-[9px] text-white/50">{facts(loaded)}</div>
            <div className="text-[9px]" style={{ color: glowColor, opacity: 0.85 }}>{planLine(loaded)}</div>
          </>
        ) : (
          <div className="text-[10px] text-white/40">No local model is loaded. Pick one below and press Load.</div>
        )}
      </div>

      {/* The profile the next load uses */}
      <div className="flex flex-wrap items-center gap-1 text-[10px]">
        <span className="text-white/35 w-14 flex-shrink-0">Profile</span>
        {PROFILES.map(([id, word]) => {
          const on = profile === id
          return (
            <button key={id} type="button" role="radio" aria-checked={on} onClick={() => updateField('local_model', 'local_model_profile', id)}
              className="px-2 py-1 rounded-md transition-colors"
              style={on ? { background: `${glowColor}22`, color: glowColor, border: `1px solid ${glowColor}55` }
                : { color: 'rgba(255,255,255,0.5)', border: '1px solid rgba(255,255,255,0.08)' }}>
              {word}
            </button>
          )
        })}
      </div>

      {profile === 'custom' && (
        <div className="rounded-lg px-3 py-2 flex flex-col gap-1.5 text-[10px]" style={{ background: 'rgba(255,255,255,0.02)', border: `1px solid ${glowColor}20` }}>
          <div className="text-[9px] text-white/40">Your own llama.cpp settings for the next load. IRIS uses them as given and does not size them for you: a value too big for the GPU fails the load.</div>
          {([
            ['Context', CTX_CHOICES.map((n) => [n, fmtCtx(n)] as [number, string]), custom.n_ctx, (v: number) => setCustom({ n_ctx: v })],
            ['KV cache', [['f16', 'f16 (best)'], ['q8_0', 'q8_0'], ['q4_0', 'q4_0 (smallest)']] as [string, string][], custom.kv, (v: string) => setCustom({ kv: v as CustomParams['kv'] })],
            ['Batch', [[512, '512'], [1024, '1024'], [2048, '2048']] as [number, string][], custom.n_batch, (v: number) => setCustom({ n_batch: v })],
          ] as [string, [any, string][], any, (v: any) => void][]).map(([label, opts, cur, set]) => (
            <div key={label} className="flex flex-wrap items-center gap-1">
              <span className="text-white/35 w-16 flex-shrink-0">{label}</span>
              {opts.map(([v, word]) => {
                const on = cur === v
                return (
                  <button key={String(v)} type="button" role="radio" aria-checked={on} onClick={() => set(v)}
                    className="px-2 py-0.5 rounded-md"
                    style={on ? { background: `${glowColor}22`, color: glowColor, border: `1px solid ${glowColor}55` }
                      : { color: 'rgba(255,255,255,0.5)', border: '1px solid rgba(255,255,255,0.08)' }}>
                    {word}
                  </button>
                )
              })}
            </div>
          ))}
          <div className="flex flex-wrap items-center gap-1">
            <span className="text-white/35 w-16 flex-shrink-0">GPU layers</span>
            <button type="button" role="radio" aria-checked={custom.n_gpu_layers === -1} onClick={() => setCustom({ n_gpu_layers: -1 })}
              className="px-2 py-0.5 rounded-md"
              style={custom.n_gpu_layers === -1 ? { background: `${glowColor}22`, color: glowColor, border: `1px solid ${glowColor}55` }
                : { color: 'rgba(255,255,255,0.5)', border: '1px solid rgba(255,255,255,0.08)' }}>all</button>
            <input type="number" min={1} max={200} aria-label="GPU layers"
              value={custom.n_gpu_layers === -1 ? '' : custom.n_gpu_layers} placeholder="or a number"
              onChange={(e) => { const n = parseInt(e.target.value, 10); setCustom({ n_gpu_layers: Number.isFinite(n) && n > 0 ? Math.min(n, 200) : -1 }) }}
              className="w-24 h-6 rounded px-2 bg-white/5 border border-white/10 outline-none font-mono text-white placeholder:text-white/25" />
            <span className="text-[9px] text-white/35">fewer layers = less VRAM, slower</span>
          </div>
          <div className="flex flex-wrap items-center gap-1">
            <span className="text-white/35 w-16 flex-shrink-0">Options</span>
            {([['flash_attn', 'flash attention', 'Faster attention and less VRAM; leave on unless a model fails with it'],
               ['cpu_moe', 'MoE: experts in RAM', 'For a mixture-of-experts model bigger than the GPU: the experts stay in RAM, the shared layers on the GPU (llama-server --cpu-moe). A dense model ignores it.']] as [keyof CustomParams, string, string][]).map(([key, word, tip]) => {
              const on = !!custom[key]
              return (
                <button key={key} type="button" role="switch" aria-checked={on} title={tip} onClick={() => setCustom({ [key]: !on } as Partial<CustomParams>)}
                  className="px-2 py-0.5 rounded-md flex items-center gap-1"
                  style={on ? { background: `${glowColor}22`, color: glowColor, border: `1px solid ${glowColor}55` }
                    : { color: 'rgba(255,255,255,0.5)', border: '1px solid rgba(255,255,255,0.08)' }}>
                  <span className="inline-block w-2 h-2 rounded-full" style={{ background: on ? glowColor : 'rgba(255,255,255,0.2)' }} />
                  {word}
                </button>
              )
            })}
            {custom.cpu_moe && selected && !selected.is_moe && <span className="text-[9px] text-amber-400/80">the chosen model is not MoE: no effect</span>}
          </div>
          {selected?.native_ctx ? custom.n_ctx > selected.native_ctx && (
            <div className="text-[9px] text-amber-400/80">The chosen context is above this model's native {fmtCtx(selected.native_ctx)}.</div>
          ) : null}
        </div>
      )}

      {/* The models on this PC, same rows as the Models surface */}
      <div className="flex flex-col gap-1">
        <div className="flex items-baseline gap-2">
          <span className="text-[9px] font-bold tracking-wider uppercase" style={{ color: `${glowColor}90` }}>On this PC</span>
          <span className="text-[9px] text-white/35">{models ? `${list.length} model${list.length === 1 ? '' : 's'}` : 'scanning…'}</span>
          <button type="button" onClick={onOpenModels} className="ml-auto text-[9px] px-2 py-0.5 rounded-md"
            style={{ color: glowColor, border: `1px solid ${glowColor}35` }}>
            Manage models · download
          </button>
        </div>
        {error && <div className="text-[10px]" style={{ color: '#ef4444' }}>Model list: {error}</div>}
        {models && list.length === 0 && <div className="text-[10px] text-white/40">No models in the models folder. Download one on the Models surface.</div>}
        {rows.map((m) => {
          const on = m.path === selectedPath
          return (
            <button key={m.path} type="button" role="radio" aria-checked={on}
              onClick={() => updateField('local_model', 'local_model_path', m.path)}
              className="text-left rounded-lg px-2.5 py-1.5 transition-colors"
              style={{ background: on ? `${glowColor}12` : 'rgba(255,255,255,0.02)', border: `1px solid ${on ? `${glowColor}45` : 'rgba(255,255,255,0.05)'}` }}>
              <div className="flex items-center gap-2">
                <span className="inline-block w-2 h-2 rounded-full flex-shrink-0" style={{ background: on ? glowColor : 'rgba(255,255,255,0.15)' }} />
                <span className={`truncate font-medium ${m.loaded ? 'text-green-400' : 'text-white/85'}`}>{m.display_name || m.filename}{badges(m)}</span>
                {m.loaded && <span className="ml-auto text-[8px] text-green-400 flex-shrink-0">LOADED</span>}
              </div>
              <div className="pl-4 text-[9px] text-white/45">{facts(m)}</div>
              {m.plan && <div className="pl-4 text-[9px]" style={{ color: m.plan.fits ? glowColor : '#f59e0b', opacity: 0.85 }}>{planLine(m)}</div>}
            </button>
          )
        })}
        {list.length > ROWS_SHOWN && (
          <button type="button" onClick={() => setShowAll((v) => !v)} className="self-start text-[9px] text-white/45 hover:text-white/80 px-1">
            {showAll ? 'fewer' : `+${list.length - ROWS_SHOWN} more`}
          </button>
        )}
      </div>

      <div className="flex items-center gap-2">
        <button type="button" onClick={doLoad} disabled={!selected || !!busy || (selected.loaded && status === 'loaded')}
          className="px-3 py-1.5 rounded-md text-[10px] font-medium disabled:opacity-40"
          style={{ background: `${glowColor}22`, color: glowColor, border: `1px solid ${glowColor}55` }}>
          {selected?.loaded && status === 'loaded' ? 'Loaded' : `Load${selected ? ` ${selected.display_name || selected.filename}` : ''}`}
        </button>
        {loaded && (
          <button type="button" onClick={doUnload} disabled={busy === 'unloading'}
            className="px-3 py-1.5 rounded-md text-[10px] text-white/60 hover:text-white disabled:opacity-40 border border-white/10">
            Unload
          </button>
        )}
        <span className="text-[9px] text-white/35">Loads with the {profile.replace('_', ' ')} profile.</span>
      </div>
    </div>
  )
}
