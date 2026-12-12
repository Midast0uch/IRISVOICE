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

// Every value is a number the user sets (2026-12-06, owner: "something that can be set at different variables").
// AUTO (-1) means IRIS / llama-server decides. The keys match CUSTOM_PARAM_KEYS in local_model_manager.py.
const AUTO = -1
type Kv = 'f16' | 'bf16' | 'q8_0' | 'q5_1' | 'q5_0' | 'q4_1' | 'q4_0'
interface CustomParams {
  n_ctx: number; n_gpu_layers: number; kv: Kv; n_batch: number; n_ubatch: number; n_threads: number
  parallel: number; flash: 'auto' | 'on' | 'off'; cpu_moe: boolean; moe_gpu_layers: number
}
const DEFAULT_CUSTOM: CustomParams = {
  n_ctx: 32768, n_gpu_layers: AUTO, kv: 'q8_0', n_batch: 2048, n_ubatch: AUTO, n_threads: AUTO,
  parallel: 1, flash: 'on', cpu_moe: false, moe_gpu_layers: AUTO,
}
const CUSTOM_KEY = 'iris.localModel.custom.v2'
const KV_TYPES: [Kv, string][] = [['f16', 'f16 - best quality'], ['bf16', 'bf16'], ['q8_0', 'q8_0 - half the memory'], ['q5_1', 'q5_1'], ['q5_0', 'q5_0'], ['q4_1', 'q4_1'], ['q4_0', 'q4_0 - smallest']]

function readCustom(): CustomParams {
  try {
    const raw = typeof window !== 'undefined' ? window.localStorage.getItem(CUSTOM_KEY) : null
    if (raw) return { ...DEFAULT_CUSTOM, ...JSON.parse(raw) }
    // v1 kept flash_attn as a boolean and had no auto values
    const v1 = typeof window !== 'undefined' ? window.localStorage.getItem('iris.localModel.custom.v1') : null
    if (v1) {
      const o = JSON.parse(v1)
      return { ...DEFAULT_CUSTOM, n_ctx: o.n_ctx ?? DEFAULT_CUSTOM.n_ctx, n_gpu_layers: o.n_gpu_layers ?? AUTO, kv: o.kv ?? 'q8_0',
        n_batch: o.n_batch ?? 2048, flash: o.flash_attn === false ? 'off' : 'on', cpu_moe: !!o.cpu_moe }
    }
  } catch { /* unreadable: defaults */ }
  return DEFAULT_CUSTOM
}

/** The custom profile as the loader's params (get_profile_params merges them over "balanced"); AUTO is left out. */
function toParams(c: CustomParams): Record<string, unknown> {
  const out: Record<string, unknown> = {
    n_ctx: c.n_ctx, n_gpu_layers: c.n_gpu_layers, cache_type_k: c.kv, cache_type_v: c.kv,
    n_batch: c.n_batch, parallel: c.parallel, flash_attn: c.flash,
  }
  if (c.n_ubatch !== AUTO) out.n_ubatch = c.n_ubatch
  if (c.n_threads !== AUTO) out.n_threads = c.n_threads
  if (c.cpu_moe) {
    out.cpu_moe = true
    if (c.moe_gpu_layers !== AUTO) out.moe_gpu_layers = c.moe_gpu_layers
  }
  return out
}

/** One numeric setting: a slider for the range, a box for the exact value, and an optional "auto". */
function NumberSetting({ label, value, min, max, step = 1, log = false, autoWord, unit, hint, glowColor, onChange }: {
  label: string; value: number; min: number; max: number; step?: number; log?: boolean
  autoWord?: string; unit?: string; hint?: string; glowColor: string; onChange: (v: number) => void
}) {
  const isAuto = value === AUTO
  const shown = isAuto ? min : value
  // A log slider for ranges that span orders of magnitude (context 512..1M)
  const toSlider = (v: number) => log ? Math.log2(Math.max(v, 1)) : v
  const fromSlider = (x: number) => {
    if (!log) return Math.round(x / step) * step
    const v = Math.pow(2, x)
    return Math.max(min, Math.min(max, Math.round(v / step) * step))
  }
  const clamp = (v: number) => Math.max(min, Math.min(max, v))
  return (
    <div className="flex flex-col gap-0.5">
      <div className="flex items-center gap-2">
        <span className="text-white/45 w-24 flex-shrink-0">{label}</span>
        <input type="range" aria-label={label} disabled={isAuto}
          min={toSlider(min)} max={toSlider(max)} step={log ? 0.25 : step} value={toSlider(shown)}
          onChange={(e) => onChange(clamp(fromSlider(parseFloat(e.target.value))))}
          className="flex-1 min-w-0 disabled:opacity-30" style={{ accentColor: glowColor }} />
        <input type="number" aria-label={`${label} value`} min={min} max={max} step={step}
          value={isAuto ? '' : value} placeholder={isAuto ? (autoWord || 'auto') : ''}
          onChange={(e) => { const n = parseInt(e.target.value, 10); if (Number.isFinite(n)) onChange(clamp(n)) }}
          className="w-20 h-6 rounded px-1.5 bg-white/5 border border-white/10 outline-none font-mono text-white text-right placeholder:text-white/35" />
        {unit && <span className="text-[9px] text-white/35 w-7">{unit}</span>}
        {autoWord !== undefined && (
          <button type="button" role="switch" aria-checked={isAuto} onClick={() => onChange(isAuto ? clamp(shown) : AUTO)}
            className="px-1.5 py-0.5 rounded text-[9px]"
            style={isAuto ? { background: `${glowColor}22`, color: glowColor, border: `1px solid ${glowColor}55` }
              : { color: 'rgba(255,255,255,0.45)', border: '1px solid rgba(255,255,255,0.08)' }}>
            {autoWord}
          </button>
        )}
      </div>
      {hint && <div className="pl-[6.5rem] text-[9px] text-white/30">{hint}</div>}
    </div>
  )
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
  const [saved, setSaved] = useState<{ profile?: string; custom_params?: Record<string, any> }>({})
  const [fallback] = useState(readCustom)
  const params = values?.local_model_custom_params ?? saved.custom_params
  const custom: CustomParams = params && Object.keys(params).length ? {
    ...DEFAULT_CUSTOM,
    ...Object.fromEntries(Object.keys(DEFAULT_CUSTOM).filter(k => k in params).map(k => [k, params[k]])),
    kv: params.cache_type_k ?? DEFAULT_CUSTOM.kv,
    flash: params.flash_attn ?? DEFAULT_CUSTOM.flash,
  } : fallback
  // Saved with the section (Apply), so the Models surface's Load and a later session use the same values.
  const setCustom = (patch: Partial<CustomParams>) => {
    const nx = { ...custom, ...patch }
    try { window.localStorage.setItem(CUSTOM_KEY, JSON.stringify(nx)) } catch { /* private window: not remembered */ }
    updateField('local_model', 'local_model_custom_params', toParams(nx))
  }

  const status: string = values?.local_model_status || 'unloaded'
  const profile: string = values?.local_model_profile || saved.profile || 'balanced'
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
      setSaved({ profile: data.profile, custom_params: data.custom_params })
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
    if (profile === 'custom') payload.custom_params = params ?? toParams(custom)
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
        <div className="rounded-lg px-3 py-2 flex flex-col gap-2 text-[10px]" style={{ background: 'rgba(255,255,255,0.02)', border: `1px solid ${glowColor}20` }}>
          <div className="text-[9px] text-white/40">Your own llama.cpp settings for the next load. IRIS uses them as given; "auto" leaves a value to IRIS. A value too big for the GPU fails the load.</div>
          <NumberSetting label="Context" value={custom.n_ctx} min={512} max={selected?.native_ctx || 1048576} step={256} log unit="tok"
            hint={`How much text the model sees at once. More context = more VRAM for the KV cache.${selected?.native_ctx ? ` This model: up to ${fmtCtx(selected.native_ctx)}.` : ''}`}
            glowColor={glowColor} onChange={(v) => setCustom({ n_ctx: v })} />
          <NumberSetting label="GPU layers" value={custom.n_gpu_layers} min={0} max={200} autoWord="all"
            hint="Layers on the GPU. Fewer = less VRAM, slower. 0 runs on the CPU only."
            glowColor={glowColor} onChange={(v) => setCustom({ n_gpu_layers: v })} />
          <NumberSetting label="Batch" value={custom.n_batch} min={64} max={8192} step={64} log
            hint="Tokens sent per step when the prompt is read. Larger = faster prompt reading."
            glowColor={glowColor} onChange={(v) => setCustom({ n_batch: v })} />
          <NumberSetting label="Micro-batch" value={custom.n_ubatch} min={32} max={4096} step={32} log autoWord="auto"
            hint="Tokens per GPU pass. Smaller frees VRAM (big-vocabulary models), larger reads prompts faster."
            glowColor={glowColor} onChange={(v) => setCustom({ n_ubatch: v })} />
          <NumberSetting label="CPU threads" value={custom.n_threads} min={1} max={(typeof navigator !== 'undefined' && navigator.hardwareConcurrency) || 64} autoWord="auto"
            hint="Threads for work on the CPU. Auto = all cores, or the physical cores when experts run in RAM."
            glowColor={glowColor} onChange={(v) => setCustom({ n_threads: v })} />
          <NumberSetting label="Parallel slots" value={custom.parallel} min={1} max={8}
            hint="Requests the server answers at the same time. Each slot shares the context and the GPU."
            glowColor={glowColor} onChange={(v) => setCustom({ parallel: v })} />
          <div className="flex items-center gap-2">
            <span className="text-white/45 w-24 flex-shrink-0">KV cache</span>
            <select aria-label="KV cache type" value={custom.kv} onChange={(e) => setCustom({ kv: e.target.value as Kv })}
              className="h-6 rounded px-1.5 bg-white/5 border border-white/10 outline-none text-white">
              {KV_TYPES.map(([v, word]) => <option key={v} value={v} className="bg-black">{word}</option>)}
            </select>
            <span className="text-white/45 ml-3">Flash attention</span>
            <select aria-label="Flash attention" value={custom.flash} onChange={(e) => setCustom({ flash: e.target.value as CustomParams['flash'] })}
              className="h-6 rounded px-1.5 bg-white/5 border border-white/10 outline-none text-white">
              {(['on', 'auto', 'off'] as const).map((v) => <option key={v} value={v} className="bg-black">{v}</option>)}
            </select>
          </div>
          <div className="flex flex-col gap-1 rounded-md px-2 py-1.5" style={{ border: '1px solid rgba(255,255,255,0.06)' }}>
            <button type="button" role="switch" aria-checked={custom.cpu_moe} onClick={() => setCustom({ cpu_moe: !custom.cpu_moe })}
              className="self-start px-2 py-0.5 rounded-md flex items-center gap-1"
              title="For a mixture-of-experts model bigger than the GPU: experts live in RAM, and the most-used go back on the GPU."
              style={custom.cpu_moe ? { background: `${glowColor}22`, color: glowColor, border: `1px solid ${glowColor}55` }
                : { color: 'rgba(255,255,255,0.5)', border: '1px solid rgba(255,255,255,0.08)' }}>
              <span className="inline-block w-2 h-2 rounded-full" style={{ background: custom.cpu_moe ? glowColor : 'rgba(255,255,255,0.2)' }} />
              MoE: experts in RAM
            </button>
            {custom.cpu_moe && (
              <NumberSetting label="Expert layers on GPU" value={custom.moe_gpu_layers} min={0} max={128} autoWord="fit VRAM"
                hint="How many layers keep their experts on the GPU. Fit VRAM = as many as the free VRAM holds (looped layers first)."
                glowColor={glowColor} onChange={(v) => setCustom({ moe_gpu_layers: v })} />
            )}
            {custom.cpu_moe && selected && !selected.is_moe && <span className="text-[9px] text-amber-400/80">The chosen model is not MoE: this has no effect.</span>}
          </div>
          {selected?.native_ctx && custom.n_ctx > selected.native_ctx ? (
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
