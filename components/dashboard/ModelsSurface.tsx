"use client"

/**
 * ModelsSurface - Surfaces > Models (2026-12-01; owner: the Marketplace surface is removed, "the local models & HF hub
 * can just stay in the models surface"). Moved from components/integrations/UnifiedMarketplaceModelsSurface.tsx.
 *
 *   - local models: scan / VRAM fit / 1-click load (ModelBrowserPanel)
 *   - Hugging Face Hub: search the WHOLE Hub for models IRIS can run (GGUF repos), most downloaded first, page by page
 *     (backend /api/models/hf/search, `filter=gguf` + the Hub's own next-page link); 1-click download with live
 *     %/speed/cancel (WS `model:download_progress` mirrored to `iris:model_download_progress`)
 *   - upstream failure -> surfaced error, never fabricated rows; no token needed to search, a token only for gated
 *     models (HF_TOKEN)
 */

import { useCallback, useEffect, useRef, useState } from 'react'
import { ModelBrowserPanel } from '@/components/dashboard/ModelBrowserPanel'
import { Download, Loader2, Search, X } from 'lucide-react'

interface HfGgufFile {
  filename: string
  size?: number | null
  /** bits per weight of the quant, and the ESTIMATED size (params x bits / 8): the Hub's list sends no sizes */
  bits?: number | null
  est_gb?: number | null
  /** loadable weights (false for a vision projector) */
  single?: boolean
  projector?: boolean
  /** a speculative-decoding draft head ("mtp-", "dspark-"): loads beside its model, never alone */
  draft?: boolean
  /** a split model: every part, downloaded as one */
  parts?: string[]
}

interface HfResult {
  repo_id: string
  author: string
  likes: number
  downloads: number
  gated: boolean
  gguf_files: HfGgufFile[]
  created_at?: string
  pipeline_tag?: string | null
  /** TOTAL parameters in billions (the Hub's GGUF header read, else the name) */
  params_b?: number | null
  architecture?: string | null
  context_length?: number | null
  /** mixture of experts: only `active_params_b` run per token; the experts can sit in system RAM */
  is_moe?: boolean
  active_params_b?: number | null
  /** from the GGUF header, read once per architecture */
  expert_count?: number | null
  expert_used_count?: number | null
  has_vision?: boolean
}

interface Discover {
  newest: HfResult[]
  popular: HfResult[]
  device: { gpu?: string | null; vram_gb?: number | null; ram_gb?: number | null }
}

// The filters (owner 2026-12-01: "make sure the fit this computer is a filter, add the things necessary to it";
// 2026-12-06: MoE-aware, real sizes, every option a clear on/off pill)
type Fit = 'gpu' | 'ram' | 'any'
type Kind = 'chat' | 'vision' | 'any'
type Sort = 'downloads' | 'newest' | 'likes'
interface Filters { fit: Fit; kind: Kind; sort: Sort; hideGated: boolean; moeOnly: boolean }
const DEFAULT_FILTERS: Filters = { fit: 'gpu', kind: 'any', sort: 'downloads', hideGated: false, moeOnly: false }
const FILTER_KEY = 'iris.models.hfFilters.v2'
// Below this a quant answers badly however well it fits (IQ1/IQ2 of a big model): never offered as "the one that fits"
const MIN_BITS = 4.25
const CONTEXT_GB = 1.0      // room for the context (KV cache) beside the weights
const RAM_SHARE = 0.5       // dense "GPU + RAM": at most half the RAM for the layers that do not fit (slow)
const MOE_RAM_SHARE = 0.6   // MoE: the experts sit in RAM (llama.cpp --cpu-moe); only the active ones are read per token
// How a quant runs here: whole on the GPU, MoE with experts in RAM (fast enough), dense split over GPU + RAM (slow)
type FitTier = 'gpu' | 'moe' | 'ram' | 'none'
const TIER_RANK: Record<FitTier, number> = { gpu: 3, moe: 2, ram: 1, none: 0 }
const TIER_STYLE: Record<Exclude<FitTier, 'none'>, { color: string; bg: string; border: string; word: string; tip: string }> = {
  gpu: { color: '#4ade80', bg: 'rgba(34,197,94,0.12)', border: 'rgba(34,197,94,0.35)', word: 'fits GPU', tip: 'Fits on the GPU with room for the context: full speed' },
  moe: { color: '#22d3ee', bg: 'rgba(34,211,238,0.10)', border: 'rgba(34,211,238,0.35)', word: 'MoE · experts in RAM', tip: 'Mixture of experts: the shared layers on the GPU, the experts in RAM; only the active experts run per token, so it stays usable' },
  ram: { color: '#fbbf24', bg: 'rgba(251,191,36,0.10)', border: 'rgba(251,191,36,0.35)', word: 'GPU + RAM · slow', tip: 'Too big for the GPU: part of it runs from RAM, several times slower' },
}
const GIB = 1024 ** 3

interface DownloadRow {
  jobId: string
  filename: string
  pct: number
  speedMb: number
  /** cancelling: the user pressed cancel, the worker has not confirmed yet */
  status: 'downloading' | 'cancelling' | 'done' | 'cancelled' | 'failed'
  error?: string
  /** a split model: part i of n (done only after the last part) */
  part?: number
  parts?: number
}

const FILES_SHOWN = 8

/** Size of a quant in GB: the real size when the Hub gave one, else the estimate (params x bits / 8). */
function sizeGb(f: HfGgufFile): number | null {
  if (f.size && f.size > 0) return f.size / GIB
  return f.est_gb ?? null
}

function sizeText(f: HfGgufFile): string {
  const g = sizeGb(f)
  if (g == null) return 'size ?'
  const t = g >= 10 ? g.toFixed(1) : g.toFixed(2)
  return f.size ? `${t} GB` : `~${t} GB`
}

function paramsText(b?: number | null): string {
  if (!b) return ''
  return b >= 10 ? `${Math.round(b)}B` : `${b.toFixed(1).replace(/\.0$/, '')}B`
}

function formatBytes(n?: number | null): string {
  if (!n || n <= 0) return '—'
  const gb = n / (1024 * 1024 * 1024)
  if (gb >= 1) return `${gb.toFixed(2)} GB`
  return `${(n / (1024 * 1024)).toFixed(0)} MB`
}

export function ModelsSurface({ glowColor, sendMessage }: { glowColor: string; fontColor?: string; sendMessage?: (type: string, payload?: any) => boolean }) {
  const [query, setQuery] = useState('')
  const [results, setResults] = useState<HfResult[] | null>(null)
  const [searching, setSearching] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [downloads, setDownloads] = useState<Record<string, DownloadRow>>({})
  // Rows the user closed: a late progress frame for one of them must not bring it back.
  const dismissedRef = useRef<Set<string>>(new Set())
  const dismissDownload = useCallback((jobId: string) => {
    dismissedRef.current.add(jobId)
    setDownloads((prev) => { const nx = { ...prev }; delete nx[jobId]; return nx })
  }, [])
  // the Hub's own next-page link (backend /api/models/hf/search returns it); "" = no more pages
  const [next, setNext] = useState('')
  // a repo can hold hundreds of .gguf files: show FILES_SHOWN, the rest on request
  const [expanded, setExpanded] = useState<Record<string, boolean>>({})
  // without a search: the newest models of the main labs + the ones that fit this computer (/api/models/hf/discover)
  const [discover, setDiscover] = useState<Discover | null>(null)
  const [discoverError, setDiscoverError] = useState<string | null>(null)
  // The models folder (owner 2026-12-01: change it here at any time, not only in Agent) and the .gguf files in it:
  // a Hub file already in the folder shows "on disk" instead of a download button.
  const [folder, setFolder] = useState<{ path: string; source: string; exists: boolean; default: string; files: string[] } | null>(null)
  const [folderEdit, setFolderEdit] = useState<string | null>(null)
  const [folderMsg, setFolderMsg] = useState<string | null>(null)
  const [scanKey, setScanKey] = useState(0)      // remounts the local list after a folder change
  const loadFolder = useCallback(async () => {
    try {
      const r = await fetch('/api/models/folder')
      if (r.ok) setFolder(await r.json())
    } catch { /* the lists still work; nothing is marked on disk */ }
  }, [])
  useEffect(() => { loadFolder() }, [loadFolder])
  const saveFolder = async (path: string) => {
    setFolderMsg(null)
    try {
      const r = await fetch('/api/models/folder', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ path }) })
      const d = await r.json().catch(() => ({}))
      if (!r.ok) { setFolderMsg(d.detail || `not changed (${r.status})`); return }
      setFolder(d); setFolderEdit(null); setScanKey((k) => k + 1)
      setFolderMsg(`${d.files.length} model file${d.files.length === 1 ? '' : 's'} found`)
    } catch (e) { setFolderMsg(e instanceof Error ? e.message : 'not changed') }
  }
  const onDisk = new Set(folder?.files || [])
  const fileOnDisk = (name: string) => onDisk.has(name.split('/').pop()!.toLowerCase())

  const [filters, setFiltersState] = useState<Filters>(() => {
    try {
      const raw = typeof window !== 'undefined' ? window.localStorage.getItem(FILTER_KEY) : null
      return raw ? { ...DEFAULT_FILTERS, ...JSON.parse(raw) } : DEFAULT_FILTERS
    } catch { return DEFAULT_FILTERS }
  })
  const setFilters = (patch: Partial<Filters>) => setFiltersState((f) => {
    const nx = { ...f, ...patch }
    try { window.localStorage.setItem(FILTER_KEY, JSON.stringify(nx)) } catch { /* a private window: not remembered */ }
    return nx
  })

  // Live progress via WS frames mirrored to window events by useIRISWebSocket.
  useEffect(() => {
    if (typeof window === 'undefined') return
    const handler = (e: Event) => {
      const d = (e as CustomEvent<Record<string, unknown>>).detail || {}
      const jobId = String(d.job_id || '')
      if (!jobId || dismissedRef.current.has(jobId)) return
      setDownloads((prev) => ({
        ...prev,
        [jobId]: {
          jobId,
          filename: String(d.filename || prev[jobId]?.filename || ''),
          pct: typeof d.pct === 'number' ? d.pct : prev[jobId]?.pct ?? 0,
          speedMb: typeof d.speed_mb === 'number' ? d.speed_mb : prev[jobId]?.speedMb ?? 0,
          status: d.cancelled ? 'cancelled' : d.error ? 'failed'
            : typeof d.pct === 'number' && d.pct >= 100 && (typeof d.parts !== 'number' || d.part === d.parts) ? 'done'
            // a frame already in flight when cancel was pressed must not flip the row back to downloading
            : prev[jobId]?.status === 'cancelling' ? 'cancelling' : 'downloading',
          error: typeof d.error === 'string' ? d.error : undefined,
          part: typeof d.part === 'number' ? d.part : prev[jobId]?.part,
          parts: typeof d.parts === 'number' ? d.parts : prev[jobId]?.parts,
        },
      }))
    }
    window.addEventListener('iris:model_download_progress', handler as EventListener)
    return () => window.removeEventListener('iris:model_download_progress', handler as EventListener)
  }, [])
  // a download that finished is a new file in the folder: refresh the "on disk" marks and the local list
  const doneCount = Object.values(downloads).filter((d) => d.status === 'done').length
  useEffect(() => { if (doneCount) { loadFolder(); setScanKey((k) => k + 1) } }, [doneCount, loadFolder])

  // more = true: append the next page of the same search (the Hub's own cursor link)
  const doSearch = useCallback(async (more = false) => {
    setSearching(true)
    setError(null)
    try {
      const url = more && next
        ? `/api/models/hf/search?next=${encodeURIComponent(next)}`
        : `/api/models/hf/search?q=${encodeURIComponent(query)}&limit=30&sort=${filters.sort}`
      const res = await fetch(url)
      const body = await res.json().catch(() => ({}))
      if (!res.ok) {
        // Surface the upstream failure — never fabricate results.
        setError(body?.error || `Search failed (${res.status})`)
        if (!more) setResults(null)
      } else {
        const rows: HfResult[] = Array.isArray(body?.results) ? body.results : []
        setResults((prev) => (more && prev ? [...prev, ...rows.filter((r) => !prev.some((p) => p.repo_id === r.repo_id))] : rows))
        setNext(typeof body?.next === 'string' ? body.next : '')
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Search failed')
      if (!more) setResults(null)
    } finally {
      setSearching(false)
    }
  }, [query, next, filters.sort])

  // The Hub pages a search in its own sort order: a new sort re-runs the search (client-side sorting alone would
  // only reorder the first page).
  const sortRef = useRef(filters.sort)
  useEffect(() => {
    if (sortRef.current === filters.sort) return
    sortRef.current = filters.sort
    if (results !== null) doSearch(false)
  }, [filters.sort, results, doSearch])

  // On open, no search needed: the newest models of the main labs, and the ones that fit this computer
  useEffect(() => {
    let off = false
    fetch('/api/models/hf/discover')
      .then(async (r) => {
        const d = await r.json().catch(() => ({}))
        if (off) return
        if (!r.ok) setDiscoverError(d?.error || `Hugging Face lists failed (${r.status})`)
        else setDiscover(d as Discover)
      })
      .catch((e) => { if (!off) setDiscoverError(e instanceof Error ? e.message : 'Hugging Face lists failed') })
    return () => { off = true }
  }, [])

  const ago = (iso?: string) => {
    if (!iso) return ''
    const days = Math.floor((Date.now() - new Date(iso).getTime()) / 86400000)
    return days <= 0 ? 'today' : days === 1 ? '1 day ago' : days < 60 ? `${days} days ago` : `${Math.floor(days / 30)} months ago`
  }

  const vram = discover?.device.vram_gb || 0
  const ram = discover?.device.ram_gb || 0
  /** How this quant runs on this computer. */
  const tierOf = (r: HfResult, f: HfGgufFile): FitTier => {
    const g = sizeGb(f)
    if (!vram || g == null || !f.single) return 'none'
    if (g + CONTEXT_GB <= vram) return 'gpu'
    if (r.is_moe) {
      // the GPU keeps the shared layers; the active share of the weights is an upper bound for them
      const share = r.active_params_b && r.params_b ? Math.min(1, r.active_params_b / r.params_b) : 0.2
      if (g * share + CONTEXT_GB <= vram && g <= vram + ram * MOE_RAM_SHARE) return 'moe'
    }
    if (g + CONTEXT_GB <= vram + ram * RAM_SHARE) return 'ram'
    return 'none'
  }
  const allowed = (t: FitTier) => filters.fit === 'any' || (filters.fit === 'gpu' ? t === 'gpu' : t !== 'none')
  /** The quant to suggest: the best way to run (GPU > MoE offload > GPU + RAM) within the size filter, then the
   *  most bits (quality) at or above MIN_BITS. */
  const pickOf = (r: HfResult): { file: HfGgufFile; tier: FitTier } | null => {
    let best: { file: HfGgufFile; tier: FitTier } | null = null
    for (const f of r.gguf_files) {
      if (!f.single || !f.bits || f.bits < MIN_BITS || f.bits > 8.5) continue
      const tier = tierOf(r, f)
      if (tier === 'none' || !allowed(tier)) continue
      if (!best || TIER_RANK[tier] > TIER_RANK[best.tier] || (tier === best.tier && f.bits > (best.file.bits ?? 0))) best = { file: f, tier }
    }
    return best
  }
  const passes = (r: HfResult) => {
    if (filters.hideGated && r.gated) return false
    if (filters.moeOnly && !r.is_moe) return false
    const tag = r.pipeline_tag ?? null
    if (filters.kind === 'chat' && !(tag === 'text-generation' || tag === null || tag === '')) return false
    if (filters.kind === 'vision' && !r.has_vision) return false
    if (filters.fit !== 'any' && (!vram || !pickOf(r))) return false
    return true
  }
  const filtersChanged = JSON.stringify(filters) !== JSON.stringify(DEFAULT_FILTERS)
  const sorted = (rows: HfResult[]) => [...rows].sort((a, b) =>
    filters.sort === 'newest' ? String(b.created_at || '').localeCompare(String(a.created_at || ''))
      : filters.sort === 'likes' ? b.likes - a.likes : b.downloads - a.downloads)

  const renderRow = (r: HfResult, extra?: string) => {
    // the suggested quant goes first; projectors last
    const picked = vram ? pickOf(r) : null
    const pick = picked?.file.filename
    const files = [
      ...r.gguf_files.filter((f) => f.filename === pick),
      ...r.gguf_files.filter((f) => f.filename !== pick && !f.projector),
      ...r.gguf_files.filter((f) => f.projector),
    ]
    return (
      <div key={r.repo_id} className="rounded-lg px-2.5 py-2" style={{ background: 'rgba(255,255,255,0.02)', border: '1px solid rgba(255,255,255,0.05)' }}>
        <div className="flex items-center gap-2 mb-1">
          <span className="text-[11px] font-semibold text-white/85 truncate">{r.repo_id}</span>
          {r.gated && (
            <span className="text-[8px] px-1 rounded bg-yellow-500/10 text-yellow-400/80 border border-yellow-500/20">gated</span>
          )}
          {extra && <span className="text-[9px] text-white/40 flex-shrink-0">{extra}</span>}
          {r.params_b ? <span className="text-[9px] text-white/55 flex-shrink-0 font-mono">{paramsText(r.params_b)}</span> : null}
          {r.is_moe && (
            <span title={`Mixture of experts${r.expert_count && r.expert_used_count ? `: ${r.expert_used_count} of ${r.expert_count} experts run per token` : ''}. Only the active parameters run per token.`} className="text-[8px] px-1 rounded flex-shrink-0"
              style={{ color: '#22d3ee', border: '1px solid rgba(34,211,238,0.35)' }}>
              MoE{r.active_params_b ? ` · ${paramsText(r.active_params_b)} active` : ''}
            </span>
          )}
          {r.has_vision && <span className="text-[8px] px-1 rounded flex-shrink-0 text-white/60 border border-white/15">vision</span>}
          {r.context_length ? <span className="text-[9px] text-white/35 flex-shrink-0">{Math.round(r.context_length / 1024)}K ctx</span> : null}
          {r.gguf_files.some((f) => fileOnDisk(f.filename)) && (
            <span className="text-[8px] px-1 rounded" style={{ color: '#4ade80', border: '1px solid rgba(74,222,128,0.35)' }}>downloaded</span>
          )}
          <span className="ml-auto text-[9px] text-white/35 flex-shrink-0">
            ♥ {r.likes.toLocaleString()} · ↓ {r.downloads.toLocaleString()}
          </span>
        </div>
        <div className="flex flex-wrap gap-1">
          {files.length === 0 && (
            <span className="text-[9px] text-white/25 italic">no .gguf files listed</span>
          )}
          {(expanded[r.repo_id] ? files : files.slice(0, FILES_SHOWN)).map((f) => {
            const isPick = f.filename === pick
            const tier = tierOf(r, f)
            const parts = f.parts?.length ?? 1
            if (fileOnDisk(f.filename)) {
              return (
                <span key={f.filename} title={`${f.filename} is already in the models folder`}
                  className="text-[9px] font-mono px-1.5 py-0.5 rounded flex items-center gap-1"
                  style={{ color: '#4ade80', background: 'rgba(74,222,128,0.08)', border: '1px solid rgba(74,222,128,0.3)' }}>
                  ✓ {f.projector ? 'vision projector' : quantLabel(f.filename)} · {sizeText(f)} · on disk
                </span>
              )
            }
            return (
              <button
                key={f.filename}
                onClick={() => startDownload(r.repo_id, f)}
                disabled={r.gated}
                title={r.gated ? 'Gated model: accept its license on huggingface.co and set an HF token first'
                  : `${f.projector ? 'Vision projector (needed for images)' : f.draft ? 'Draft head for faster generation: it loads beside its model, not on its own' : tier !== 'none' ? TIER_STYLE[tier].tip : vram ? 'Too big for this computer' : 'No GPU found by the device scan'}`
                    + ` - ${sizeText(f)}${f.size ? '' : ' (estimate)'}${parts > 1 ? ` in ${parts} parts` : ''}${isPick ? ' - the suggested quant' : ''} - download ${f.filename}`}
                className="text-[9px] font-mono px-1.5 py-0.5 rounded flex items-center gap-1 disabled:opacity-40"
                style={tier !== 'none' && !f.projector
                  ? { background: isPick ? TIER_STYLE[tier].bg : 'transparent', color: TIER_STYLE[tier].color, border: `1px solid ${TIER_STYLE[tier].border}` }
                  : { background: `${glowColor}08`, color: f.projector ? `${glowColor}b0` : 'rgba(255,255,255,0.4)', border: `1px solid ${f.projector ? `${glowColor}25` : 'rgba(255,255,255,0.08)'}` }}
              >
                <Download size={8} />
                {f.projector ? 'vision projector' : f.draft ? `draft head ${quantLabel(f.filename)}` : quantLabel(f.filename)} · {sizeText(f)}{parts > 1 ? ` · ${parts} parts` : ''}
                {isPick && tier !== 'none' && <span className="font-sans font-semibold"> · {TIER_STYLE[tier].word}</span>}
              </button>
            )
          })}
          {files.length > FILES_SHOWN && (
            <button
              onClick={() => setExpanded((e) => ({ ...e, [r.repo_id]: !e[r.repo_id] }))}
              className="text-[9px] px-1.5 py-0.5 rounded text-white/45 hover:text-white/80"
            >
              {expanded[r.repo_id] ? 'fewer' : `+${files.length - FILES_SHOWN} more`}
            </button>
          )}
        </div>
      </div>
    )
  }
  const sectionHead = (t: string, sub?: string) => (
    <div className="flex items-baseline gap-2 px-1 pt-1">
      <span className="text-[10px] font-bold tracking-wider uppercase" style={{ color: `${glowColor}90` }}>{t}</span>
      {sub && <span className="text-[9px] text-white/35">{sub}</span>}
    </div>
  )

  const startDownload = useCallback(async (repoId: string, file: HfGgufFile) => {
    try {
      const res = await fetch('/api/models/hf/download', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ repo_id: repoId, filename: file.filename, ...(file.parts ? { parts: file.parts } : {}) }),
      })
      const body = await res.json().catch(() => ({}))
      if (!res.ok) {
        setError(body?.detail || `Download rejected (${res.status})`)
        return
      }
      setDownloads((prev) => ({
        ...prev,
        [body.job_id]: { jobId: body.job_id, filename: file.filename, pct: 0, speedMb: 0, status: 'downloading' },
      }))
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Download failed to start')
    }
  }, [])

  const setRowStatus = useCallback((jobId: string, status: DownloadRow['status'], error?: string) => {
    setDownloads((prev) => prev[jobId] ? { ...prev, [jobId]: { ...prev[jobId], status, ...(error ? { error } : {}) } } : prev)
  }, [])
  // Cancel shows at once (cancelling), then the worker's "cancelled" frame settles the row. A job the backend no
  // longer knows (restart) is over; if no frame comes, the status endpoint settles it, so a row never hangs.
  const cancelDownload = useCallback(async (jobId: string) => {
    setRowStatus(jobId, 'cancelling')
    try {
      const res = await fetch('/api/models/hf/download/cancel', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ job_id: jobId }),
      })
      if (res.status === 404) { setRowStatus(jobId, 'cancelled'); return }
      if (!res.ok) { setRowStatus(jobId, 'downloading', `cancel refused (${res.status})`); return }
    } catch {
      setRowStatus(jobId, 'downloading', 'cancel did not reach the backend')
      return
    }
    window.setTimeout(async () => {
      try {
        const r = await fetch(`/api/models/hf/download/status?job_id=${encodeURIComponent(jobId)}`)
        const j = r.ok ? await r.json() : { status: 'cancelled' }
        setDownloads((prev) => {
          const row = prev[jobId]
          if (!row || row.status !== 'cancelling') return prev
          const st = j.status === 'done' ? 'done' : j.status === 'failed' ? 'failed' : j.status === 'downloading' ? 'cancelling' : 'cancelled'
          return { ...prev, [jobId]: { ...row, status: st, error: j.error || row.error } }
        })
      } catch { /* the frame may still come; the row keeps its close button */ }
    }, 3000)
  }, [setRowStatus])
  // An ended row clears itself after a short look; a failed one stays until closed, so its reason can be read.
  // One timer per row: progress frames of another download must not keep restarting it.
  const clearTimersRef = useRef<Map<string, number>>(new Map())
  useEffect(() => {
    for (const d of Object.values(downloads)) {
      if ((d.status === 'done' || d.status === 'cancelled') && !clearTimersRef.current.has(d.jobId)) {
        clearTimersRef.current.set(d.jobId, window.setTimeout(() => {
          clearTimersRef.current.delete(d.jobId)
          dismissDownload(d.jobId)
        }, 6000))
      }
    }
  }, [downloads, dismissDownload])
  useEffect(() => () => { clearTimersRef.current.forEach((t) => window.clearTimeout(t)) }, [])

  return (
    <div className="flex flex-col gap-3 p-3 min-h-0">
      {/* Local models — scan / VRAM fit / 1-click load (existing panel) */}
      <div className="flex flex-wrap items-center gap-2 px-1 text-[10px]">
        <span className="text-white/40 uppercase tracking-wider text-[9px]">Models folder</span>
        {folderEdit === null ? (
          <>
            <span className="font-mono text-white/75 truncate max-w-[60%]" title={folder?.path}>{folder?.path || '…'}</span>
            {folder && <span className="text-white/35">{folder.source === 'app' ? 'chosen' : folder.source === 'env' ? 'from IRIS_MODELS_DIR' : 'default'} · {folder.files.length} files</span>}
            <button onClick={() => setFolderEdit(folder?.path || '')} className="px-1.5 py-0.5 rounded border border-white/10 text-white/60 hover:text-white">change</button>
            {folder?.source === 'app' && (
              <button onClick={() => saveFolder('')} className="px-1.5 py-0.5 rounded border border-white/10 text-white/45 hover:text-white">use the default</button>
            )}
          </>
        ) : (
          <>
            <input value={folderEdit} onChange={(e) => setFolderEdit(e.target.value)} autoFocus
              onKeyDown={(e) => { if (e.key === 'Enter') saveFolder(folderEdit); if (e.key === 'Escape') setFolderEdit(null) }}
              placeholder={'C:\\path\\to\\models'} aria-label="Models folder"
              className="flex-1 min-w-[240px] h-6 rounded px-2 bg-white/5 border border-white/10 outline-none font-mono text-white" />
            <button onClick={() => saveFolder(folderEdit)} className="px-1.5 py-0.5 rounded" style={{ color: glowColor, border: `1px solid ${glowColor}35` }}>save</button>
            <button onClick={() => setFolderEdit(null)} className="px-1.5 py-0.5 rounded border border-white/10 text-white/45">cancel</button>
          </>
        )}
        {folderMsg && <span className="text-white/50">{folderMsg}</span>}
        <span className="basis-full text-white/30 text-[9px]">IRIS finds models in this folder and its sub-folders; downloads from the Hub go here too. Load uses the profile saved in Agent › Local model.</span>
      </div>
      <ModelBrowserPanel key={scanKey} glowColor={glowColor} fontColor="white" sendMessage={sendMessage} />

      {/* REQ-9 AC5-AC8: HF Hub index search + streamed 1-click downloads */}
      <div
        className="rounded-xl p-3"
        style={{ background: 'rgba(255,255,255,0.02)', border: `1px solid ${glowColor}15` }}
      >
        <div className="flex items-center gap-2 mb-2">
          <span className="text-[10px] font-bold tracking-wider uppercase" style={{ color: `${glowColor}90` }}>
            Hugging Face Hub
          </span>
          <div className="flex flex-1 items-center gap-1.5">
            <input
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              onKeyDown={(e) => e.key === 'Enter' && doSearch(false)}
              placeholder='search all local (GGUF) models, e.g. "qwen2.5 coder", "llama 3.2"'
              className="flex-1 h-7 rounded px-2 text-[11px] bg-white/5 border border-white/5 outline-none font-mono text-white placeholder:text-white/25"
            />
            <button
              onClick={() => doSearch(false)}
              disabled={searching}
              className="h-7 px-2.5 rounded text-[10px] font-medium flex items-center gap-1 disabled:opacity-40"
              style={{ background: `${glowColor}15`, color: glowColor, border: `1px solid ${glowColor}25` }}
            >
              {searching ? <Loader2 size={11} className="animate-spin" /> : <Search size={11} />}
              Search
            </button>
          </div>
        </div>

        {error && (
          <div className="text-[10px] px-2 py-1.5 rounded mb-2" style={{ background: 'rgba(239,68,68,0.08)', color: '#ef4444', border: '1px solid rgba(239,68,68,0.2)' }}>
            {error}
          </div>
        )}

        {/* In-flight downloads */}
        {Object.values(downloads).length > 0 && (
          <div className="flex flex-col gap-1 mb-2">
            {Object.values(downloads).map((d) => (
              <div key={d.jobId} className="flex items-center gap-2 px-2 py-1 rounded" style={{ background: 'rgba(255,255,255,0.03)' }}>
                <Download size={10} style={{ color: glowColor }} />
                <span className="text-[10px] font-mono text-white/70 truncate flex-1">{d.filename}</span>
                {d.status === 'downloading' && (
                  <>
                    <div className="w-24 h-1 rounded-full overflow-hidden bg-white/10">
                      <div className="h-full" style={{ width: `${Math.min(100, d.pct)}%`, background: glowColor }} />
                    </div>
                    <span className="text-[9px] tabular-nums text-white/50 min-w-[80px] text-right">
                      {d.parts && d.parts > 1 ? `part ${d.part ?? 1}/${d.parts} · ` : ''}{d.pct.toFixed(0)}% · {d.speedMb.toFixed(1)} MB/s
                    </span>
                    {d.error && <span className="text-[9px] text-red-400 truncate max-w-[140px]" title={d.error}>{d.error}</span>}
                    <button onClick={() => cancelDownload(d.jobId)} title="Cancel download" aria-label="Cancel download" className="text-white/40 hover:text-red-400">
                      <X size={11} />
                    </button>
                  </>
                )}
                {d.status === 'cancelling' && (
                  <span className="text-[9px] text-white/50 flex items-center gap-1"><Loader2 size={9} className="animate-spin" /> cancelling…</span>
                )}
                {d.status === 'done' && <span className="text-[9px]" style={{ color: '#34d399' }}>✓ done — rescanned</span>}
                {d.status === 'cancelled' && <span className="text-[9px] text-white/40">cancelled · partial removed</span>}
                {d.status === 'failed' && (
                  <span className="text-[9px] text-red-400 truncate max-w-[200px]" title={d.error}>
                    failed · partial removed{d.error ? ` — ${d.error}` : ''}
                  </span>
                )}
                {d.status !== 'downloading' && (
                  <button onClick={() => dismissDownload(d.jobId)} title="Remove from the list" aria-label="Remove from the list" className="text-white/40 hover:text-white/80">
                    <X size={11} />
                  </button>
                )}
              </div>
            ))}
          </div>
        )}

        {/* The filters: apply to the lists and to search results. Each option is a pill; the lit pill is on. */}
        <div className="flex flex-col gap-1.5 mb-2 px-1 text-[10px]">
          {([
            ['fit', 'Size', [['gpu', vram ? `fits my GPU (${vram} GB)` : 'fits my GPU'], ['ram', vram ? `GPU + RAM (${Math.round(vram + ram * MOE_RAM_SHARE)} GB)` : 'GPU + RAM'], ['any', 'any size']]],
            ['kind', 'Type', [['any', 'all'], ['chat', 'chat'], ['vision', 'with vision']]],
            ['sort', 'Sort', [['downloads', 'most downloaded'], ['newest', 'newest'], ['likes', 'most liked']]],
          ] as [keyof Filters, string, [string, string][]][]).map(([key, label, opts]) => (
            <div key={key} role="radiogroup" aria-label={label} className="flex flex-wrap items-center gap-1">
              <span className="text-white/35 w-9 flex-shrink-0">{label}</span>
              {opts.map(([v, word]) => {
                const on = filters[key] === v
                return (
                  <button key={v} role="radio" aria-checked={on} onClick={() => setFilters({ [key]: v } as Partial<Filters>)}
                    className="px-2 py-1 rounded-md transition-colors"
                    style={on
                      ? { background: `${glowColor}22`, color: glowColor, border: `1px solid ${glowColor}55` }
                      : { color: 'rgba(255,255,255,0.5)', border: '1px solid rgba(255,255,255,0.08)' }}>
                    {word}
                  </button>
                )
              })}
            </div>
          ))}
          <div className="flex flex-wrap items-center gap-1">
            <span className="text-white/35 w-9 flex-shrink-0">Show</span>
            {([['moeOnly', 'MoE only', 'Only mixture-of-experts models: big models that stay fast because few experts run per token'],
               ['hideGated', 'hide gated', 'Hide models that need a license accepted on huggingface.co and an HF token']] as [keyof Filters, string, string][]).map(([key, word, tip]) => {
              const on = !!filters[key]
              return (
                <button key={key} role="switch" aria-checked={on} title={tip} onClick={() => setFilters({ [key]: !on } as Partial<Filters>)}
                  className="px-2 py-1 rounded-md flex items-center gap-1 transition-colors"
                  style={on
                    ? { background: `${glowColor}22`, color: glowColor, border: `1px solid ${glowColor}55` }
                    : { color: 'rgba(255,255,255,0.5)', border: '1px solid rgba(255,255,255,0.08)' }}>
                  <span className="inline-block w-2 h-2 rounded-full" style={{ background: on ? glowColor : 'rgba(255,255,255,0.2)' }} />
                  {word}
                </button>
              )
            })}
            {filtersChanged && (
              <button onClick={() => setFilters(DEFAULT_FILTERS)} className="ml-auto px-2 py-1 rounded-md text-white/45 hover:text-white/80 border border-white/10">
                reset filters
              </button>
            )}
          </div>
          {vram > 0 && (
            <div className="flex flex-wrap items-center gap-2 text-[9px] text-white/40 pl-10">
              {(['gpu', 'moe', 'ram'] as const).map((t) => (
                <span key={t} title={TIER_STYLE[t].tip} className="flex items-center gap-1">
                  <span className="inline-block w-2 h-2 rounded-sm" style={{ background: TIER_STYLE[t].color }} />{TIER_STYLE[t].word}
                </span>
              ))}
              <span>· sizes with "~" are estimates</span>
            </div>
          )}
        </div>

        {/* No search yet: the lists */}
        {results === null && (
          <div className="flex flex-col gap-1.5 max-h-[520px] overflow-y-auto pr-1">
            {discoverError && <div className="text-[10px] px-1" style={{ color: '#ef4444' }}>{discoverError}</div>}
            {!discover && !discoverError && (
              <div className="flex items-center gap-2 px-1 text-[10px] text-white/40"><Loader2 size={11} className="animate-spin" /> loading the lists…</div>
            )}
            {discover && (
              <>
                {!vram && <div className="text-[10px] text-white/40 px-1">The device scan found no GPU: the size filter cannot check a fit.</div>}
                {sectionHead('Newest from the labs', `Qwen, Google, Microsoft, Mistral and the GGUF publishers · ${discover.newest.filter(passes).length} of ${discover.newest.length} match`)}
                {discover.newest.filter(passes).length === 0 && <div className="text-[10px] text-white/30 italic px-1">none match the filters</div>}
                {discover.newest.filter(passes).slice(0, 12).map((r) => renderRow(r, ago(r.created_at)))}
                {sectionHead('Popular', `${discover.device.gpu || ''}${vram ? ` · ${vram} GB GPU · ${ram} GB RAM` : ''} · ${discover.popular.filter(passes).length} of ${discover.popular.length} match`)}
                {sorted(discover.popular.filter(passes)).length === 0 && <div className="text-[10px] text-white/30 italic px-1">none match the filters</div>}
                {sorted(discover.popular.filter(passes)).slice(0, 20).map((r) => renderRow(r))}
              </>
            )}
          </div>
        )}

        {/* Search results */}
        {results && (
          <button onClick={() => { setResults(null); setNext(''); setQuery('') }}
            className="self-start mb-1 text-[9px] text-white/45 hover:text-white/80">‹ back to the lists</button>
        )}
        {results && results.length === 0 && (
          <div className="text-[10px] text-white/30 italic px-1">No matching repositories</div>
        )}
        {results && results.length > 0 && results.filter(passes).length < results.length && (
          <div className="text-[9px] text-white/35 px-1 mb-1">{results.length - results.filter(passes).length} of {results.length} hidden by the filters</div>
        )}
        <div className="flex flex-col gap-1.5 max-h-[520px] overflow-y-auto pr-1">
          {sorted((results || []).filter(passes)).map((r) => renderRow(r))}
          {next && (
            <button
              onClick={() => doSearch(true)}
              disabled={searching}
              className="self-center mt-1 h-6 px-3 rounded text-[10px] disabled:opacity-40"
              style={{ background: `${glowColor}10`, color: `${glowColor}c0`, border: `1px solid ${glowColor}25` }}
            >
              {searching ? 'loading…' : 'load more'}
            </button>
          )}
        </div>
      </div>
    </div>
  )
}

/** "Qwen2.5-Coder-7B-Instruct-Q4_K_M.gguf" -> "Q4_K_M"; "Q4_K_M/x-00001-of-00003.gguf" -> "Q4_K_M";
 *  "gemma-4-26B_q4_0-it.gguf" -> "q4_0". The LAST quant token in the name wins (a model name never ends in one);
 *  falls back to the bare file name when there is none. */
function quantLabel(filename: string): string {
  const base = filename.split('/').pop()!.replace(/-\d{5}-of-\d{5}(?=\.gguf$)/i, '').replace(/\.gguf$/i, '')
  const tokens = [...base.matchAll(/(?:UD-)?(?:IQ\d|TQ\d|Q\d|BF16|F16|F32|MXFP4)(?:_[A-Z0-9]+)*/gi)]
  if (tokens.length) return tokens[tokens.length - 1][0]
  const folder = filename.includes('/') ? filename.split('/')[0] : ''
  return folder || base
}
