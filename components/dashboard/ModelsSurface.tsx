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

import { useCallback, useEffect, useState } from 'react'
import { ModelBrowserPanel } from '@/components/dashboard/ModelBrowserPanel'
import { Download, Loader2, Search, X } from 'lucide-react'

interface HfGgufFile {
  filename: string
  size?: number | null
  /** bits per weight of the quant, and the ESTIMATED size (params x bits / 8): the Hub's list sends no sizes */
  bits?: number | null
  est_gb?: number | null
  /** one loadable file (not a split part, a vision projector or a file in a sub-folder) */
  single?: boolean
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
  params_b?: number | null
}

interface Discover {
  newest: HfResult[]
  popular: HfResult[]
  device: { gpu?: string | null; vram_gb?: number | null; ram_gb?: number | null }
}

// The filters (owner 2026-12-01: "make sure the fit this computer is a filter, add the things necessary to it")
type Fit = 'gpu' | 'ram' | 'any'
type Kind = 'chat' | 'vision' | 'any'
type Sort = 'downloads' | 'newest' | 'likes'
interface Filters { fit: Fit; kind: Kind; sort: Sort; hideGated: boolean }
const DEFAULT_FILTERS: Filters = { fit: 'gpu', kind: 'any', sort: 'downloads', hideGated: false }
const FILTER_KEY = 'iris.models.hfFilters.v1'
// Below this a quant answers badly however well it fits (IQ1/IQ2 of a big model): never offered as "the one that fits"
const MIN_BITS = 4.25
const CONTEXT_GB = 1.0      // room for the context (KV cache) beside the weights
const RAM_SHARE = 0.5       // "GPU + RAM": at most half the RAM for the layers that do not fit (slower)

interface DownloadRow {
  jobId: string
  filename: string
  pct: number
  speedMb: number
  status: 'downloading' | 'done' | 'cancelled' | 'failed'
  error?: string
}

const FILES_SHOWN = 8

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
      if (!jobId) return
      setDownloads((prev) => ({
        ...prev,
        [jobId]: {
          jobId,
          filename: String(d.filename || prev[jobId]?.filename || ''),
          pct: typeof d.pct === 'number' ? d.pct : prev[jobId]?.pct ?? 0,
          speedMb: typeof d.speed_mb === 'number' ? d.speed_mb : prev[jobId]?.speedMb ?? 0,
          status: d.cancelled ? 'cancelled' : d.error ? 'failed' : typeof d.pct === 'number' && d.pct >= 100 ? 'done' : 'downloading',
          error: typeof d.error === 'string' ? d.error : undefined,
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
  const budgetOf = (fit: Fit) => fit === 'gpu' ? vram - CONTEXT_GB : fit === 'ram' ? vram + ram * RAM_SHARE - CONTEXT_GB : Infinity
  /** The best quant that fits a budget: the most bits (quality) among single files at or above MIN_BITS. */
  const pickFor = (r: HfResult, budget: number): HfGgufFile | null => {
    let best: HfGgufFile | null = null
    for (const f of r.gguf_files) {
      if (!f.single || !f.bits || f.est_gb == null || f.bits < MIN_BITS || f.bits > 8.5 || f.est_gb > budget) continue
      if (!best || (f.bits ?? 0) > (best.bits ?? 0)) best = f
    }
    return best
  }
  const passes = (r: HfResult) => {
    if (filters.hideGated && r.gated) return false
    const tag = r.pipeline_tag ?? null
    if (filters.kind === 'chat' && !(tag === 'text-generation' || tag === null)) return false
    if (filters.kind === 'vision' && tag !== 'image-text-to-text') return false
    if (filters.fit !== 'any' && (!vram || !pickFor(r, budgetOf(filters.fit)))) return false
    return true
  }
  const sorted = (rows: HfResult[]) => [...rows].sort((a, b) =>
    filters.sort === 'newest' ? String(b.created_at || '').localeCompare(String(a.created_at || ''))
      : filters.sort === 'likes' ? b.likes - a.likes : b.downloads - a.downloads)

  const renderRow = (r: HfResult, extra?: string) => {
    // the quant that fits the chosen size filter goes first (on "any size", the one that fits the GPU, if any)
    const pickFile = vram ? pickFor(r, budgetOf(filters.fit === 'any' ? 'gpu' : filters.fit)) : null
    const pick = pickFile?.filename
    const onGpu = !!pickFile && (pickFile.est_gb ?? Infinity) <= budgetOf('gpu')
    const files = pick ? [...r.gguf_files.filter((f) => f.filename === pick), ...r.gguf_files.filter((f) => f.filename !== pick)] : r.gguf_files
    return (
      <div key={r.repo_id} className="rounded-lg px-2.5 py-2" style={{ background: 'rgba(255,255,255,0.02)', border: '1px solid rgba(255,255,255,0.05)' }}>
        <div className="flex items-center gap-2 mb-1">
          <span className="text-[11px] font-semibold text-white/85 truncate">{r.repo_id}</span>
          {r.gated && (
            <span className="text-[8px] px-1 rounded bg-yellow-500/10 text-yellow-400/80 border border-yellow-500/20">gated</span>
          )}
          {extra && <span className="text-[9px] text-white/40 flex-shrink-0">{extra}</span>}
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
            const picked = f.filename === pick
            if (fileOnDisk(f.filename)) {
              return (
                <span key={f.filename} title={`${f.filename} is already in the models folder`}
                  className="text-[9px] font-mono px-1.5 py-0.5 rounded flex items-center gap-1"
                  style={{ color: '#4ade80', background: 'rgba(74,222,128,0.08)', border: '1px solid rgba(74,222,128,0.3)' }}>
                  ✓ {quantLabel(f.filename)} · on disk
                </span>
              )
            }
            return (
              <button
                key={f.filename}
                onClick={() => startDownload(r.repo_id, f)}
                disabled={r.gated}
                title={r.gated ? 'Gated model: accept its license on huggingface.co and set an HF token first'
                  : picked ? `${onGpu ? 'Fits the GPU' : 'Runs on GPU + RAM (slower)'} - about ${pickFile?.est_gb} GB, an estimate - download ${f.filename}`
                  : `Download ${f.filename}${f.est_gb ? ` (about ${f.est_gb} GB, an estimate)` : ''}`}
                className="text-[9px] font-mono px-1.5 py-0.5 rounded flex items-center gap-1 disabled:opacity-40"
                style={picked && onGpu
                  ? { background: 'rgba(34,197,94,0.12)', color: '#4ade80', border: '1px solid rgba(34,197,94,0.35)' }
                  : picked
                  ? { background: 'rgba(251,191,36,0.10)', color: '#fbbf24', border: '1px solid rgba(251,191,36,0.35)' }
                  : { background: `${glowColor}10`, color: `${glowColor}b0`, border: `1px solid ${glowColor}20` }}
              >
                <Download size={8} />
                {quantLabel(f.filename)}{picked ? ` · ~${pickFile?.est_gb} GB · ${onGpu ? 'fits' : 'GPU + RAM'}` : f.size ? ` · ${formatBytes(f.size)}` : ''}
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
        body: JSON.stringify({ repo_id: repoId, filename: file.filename }),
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

  const cancelDownload = useCallback(async (jobId: string) => {
    try {
      await fetch('/api/models/hf/download/cancel', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ job_id: jobId }),
      })
    } catch {
      /* the worker's cancel flag is best-effort from here */
    }
  }, [])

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
        <span className="basis-full text-white/30 text-[9px]">IRIS finds models in this folder and its sub-folders; downloads from the Hub go here too.</span>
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
                    <span className="text-[9px] tabular-nums text-white/50 w-20 text-right">
                      {d.pct.toFixed(0)}% · {d.speedMb.toFixed(1)} MB/s
                    </span>
                    <button onClick={() => cancelDownload(d.jobId)} title="Cancel download" className="text-white/40 hover:text-red-400">
                      <X size={11} />
                    </button>
                  </>
                )}
                {d.status === 'done' && <span className="text-[9px]" style={{ color: '#34d399' }}>✓ done — rescanned</span>}
                {d.status === 'cancelled' && <span className="text-[9px] text-white/40">cancelled · partial removed</span>}
                {d.status === 'failed' && (
                  <span className="text-[9px] text-red-400 truncate max-w-[200px]" title={d.error}>
                    failed · partial removed{d.error ? ` — ${d.error}` : ''}
                  </span>
                )}
              </div>
            ))}
          </div>
        )}

        {/* The filters: apply to the lists and to search results */}
        <div className="flex flex-wrap items-center gap-1.5 mb-2 px-1 text-[9px]">
          {([
            ['fit', 'size', [['gpu', vram ? `fits the GPU (${vram} GB)` : 'fits the GPU'], ['ram', vram ? `GPU + RAM (${Math.round(vram + ram * RAM_SHARE)} GB, slower)` : 'GPU + RAM'], ['any', 'any size']]],
            ['kind', 'type', [['any', 'all'], ['chat', 'chat'], ['vision', 'with vision']]],
            ['sort', 'sort', [['downloads', 'most downloaded'], ['newest', 'newest'], ['likes', 'most liked']]],
          ] as [keyof Filters, string, [string, string][]][]).map(([key, label, opts]) => (
            <div key={key} className="flex items-center gap-0.5">
              <span className="text-white/35 mr-0.5">{label}</span>
              {opts.map(([v, word]) => (
                <button key={v} onClick={() => setFilters({ [key]: v } as Partial<Filters>)}
                  className="px-1.5 py-0.5 rounded"
                  style={filters[key] === v
                    ? { background: `${glowColor}18`, color: glowColor, border: `1px solid ${glowColor}35` }
                    : { color: 'rgba(255,255,255,0.45)', border: '1px solid rgba(255,255,255,0.06)' }}>
                  {word}
                </button>
              ))}
            </div>
          ))}
          <label className="flex items-center gap-1 text-white/45 cursor-pointer">
            <input type="checkbox" checked={filters.hideGated} onChange={(e) => setFilters({ hideGated: e.target.checked })} />
            hide gated
          </label>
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
                {sectionHead('Newest from the labs', 'Qwen, Google, Microsoft, Mistral and the GGUF publishers, newest first')}
                {discover.newest.filter(passes).length === 0 && <div className="text-[10px] text-white/30 italic px-1">none match the filters</div>}
                {discover.newest.filter(passes).slice(0, 12).map((r) => renderRow(r, ago(r.created_at)))}
                {sectionHead('Popular', `${discover.device.gpu || ''}${vram ? ` · ${vram} GB GPU · ${ram} GB RAM` : ''} · sizes are estimates`)}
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

/** "Qwen2.5-Coder-7B-Instruct-Q4_K_M.gguf" -> "Q4_K_M"; falls back to the
 *  full filename when no quant token is present. */
function quantLabel(filename: string): string {
  const m = filename.match(/(IQ?\d+_[A-Z]+_\d+|Q\d+_[A-Z]+(?:_\d+)?|Q\d+|[A-Z]\d+)\.gguf$/i)
  return m ? m[1].replace(/\.gguf$/i, '') : filename.replace(/\.gguf$/i, '')
}
