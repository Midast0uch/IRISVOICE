"use client"

import React, { useCallback, useEffect, useState } from "react"
import { Loader, RefreshCw, Trash2, Send } from "lucide-react"
import { useBrandColor } from "@/contexts/BrandColorContext"
import { setPanelMin, type AlertLevel } from "@/lib/notifications/store"

/**
 * NotificationSettingsCard - Settings > Customize > Notifications (owner, 2026-12-01).
 *
 * Backed by /api/notifications/settings (backend/notification_delivery.py). Every alert has a LEVEL (critical /
 * important / info) from backend/agent/alert_triage: a rule by alert type today, the Oracle once the owner lets that
 * job decide. The card sets: alerts on/off, the lowest level the panel lists, where each level is sent (the Telegram
 * bot, or a connected MCP server's send tool), and which outside senders may raise alerts (POST
 * /api/notifications/incoming; a sender is refused until switched on here).
 */

type Dest = { id: string; label: string; via: "telegram_bot" | "mcp"; server: string; tool: string; to: string;
  min_level: AlertLevel; on: boolean; last_ok?: number | null; last_error?: string | null }
type Settings = { enabled: boolean; panel_min: AlertLevel; destinations: Dest[]; incoming: Record<string, boolean>; replies_to_telegram?: boolean; telegram_two_way?: boolean }
type Offer = { server: string; tool: string; to_field: string; shape: string }
type Payload = { settings: Settings; available: { telegram_bot: boolean; mcp: Offer[]; mcp_servers: string[] }; asked: string[] }

const LEVEL_WORDS: Record<AlertLevel, string> = { critical: "critical only", important: "important and critical", info: "everything" }
const TO_WORD: Record<string, string> = { to: "email address", chat_id: "chat id", channelId: "channel id" }

export function NotificationSettingsCard() {
  const { getThemeConfig } = useBrandColor()
  const glow = getThemeConfig().glow.color || "#00d4ff"
  const [data, setData] = useState<Payload | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const [tests, setTests] = useState<Record<string, string>>({})

  const load = useCallback(async () => {
    setError(null)
    try {
      const res = await fetch("/api/notifications/settings")
      if (!res.ok) throw new Error(`settings did not load (${res.status})`)
      setData(await res.json())
    } catch (e) {
      setError(e instanceof Error ? e.message : "settings did not load")
    }
  }, [])
  useEffect(() => { load() }, [load])

  const save = useCallback(async (next: Settings) => {
    setBusy(true)
    setError(null)
    setData((d) => (d ? { ...d, settings: next } : d))
    try {
      const res = await fetch("/api/notifications/settings", {
        method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify(next),
      })
      if (!res.ok) throw new Error(`not saved (${res.status})`)
      const body = await res.json()
      setData((d) => (d ? { ...d, settings: body.settings } : d))
      setPanelMin(body.settings.panel_min)
    } catch (e) {
      setError(e instanceof Error ? e.message : "not saved")
    } finally {
      setBusy(false)
    }
  }, [])

  const test = useCallback(async (id: string) => {
    setTests((t) => ({ ...t, [id]: "sending…" }))
    try {
      const res = await fetch("/api/notifications/test", {
        method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ id }),
      })
      const r = await res.json()
      setTests((t) => ({ ...t, [id]: r.ok ? "sent" : `failed: ${r.error || res.status}` }))
    } catch (e) {
      setTests((t) => ({ ...t, [id]: `failed: ${e instanceof Error ? e.message : "no answer"}` }))
    }
  }, [])

  if (!data) {
    return error ? (
      <div className="flex items-center gap-2 py-1.5 px-1">
        <span className="text-[11px]" style={{ color: "rgba(239,68,68,0.9)" }}>{error}</span>
        <button type="button" onClick={load} className="flex items-center gap-1 text-[10px] font-semibold" style={{ color: glow }}>
          <RefreshCw size={11} /> Retry
        </button>
      </div>
    ) : (
      <div className="flex items-center gap-2 py-1.5 px-1 text-[11px] text-white/50"><Loader size={12} className="animate-spin" /> Loading…</div>
    )
  }

  const s = data.settings
  const set = (patch: Partial<Settings>) => save({ ...s, ...patch })
  const setDest = (id: string, patch: Partial<Dest>) =>
    set({ destinations: s.destinations.map((d) => (d.id === id ? { ...d, ...patch } : d)) })
  const addDest = (d: Omit<Dest, "id">) => set({ destinations: [...s.destinations, { ...d, id: Math.random().toString(36).slice(2, 10) }] })
  const sources = Array.from(new Set([...Object.keys(s.incoming), ...data.asked])).sort()
  const toggle = (on: boolean, onClick: () => void, label: string) => (
    <button type="button" disabled={busy} onClick={onClick} aria-pressed={on} aria-label={label}
      className="relative w-8 h-4 rounded-full transition-colors disabled:opacity-50 shrink-0"
      style={{ backgroundColor: on ? glow : "rgba(255,255,255,0.1)" }}>
      <span className="absolute top-0.5 w-3 h-3 rounded-full bg-white shadow-sm transition-all" style={{ left: on ? "18px" : "2px" }} />
    </button>
  )
  const levelSelect = (value: AlertLevel, onChange: (v: AlertLevel) => void, label: string) => (
    <select aria-label={label} value={value} disabled={busy} onChange={(e) => onChange(e.target.value as AlertLevel)}
      className="text-[10px] rounded px-1 py-0.5 bg-black/40 border border-white/10 text-white/80">
      {(["critical", "important", "info"] as AlertLevel[]).map((l) => <option key={l} value={l}>{LEVEL_WORDS[l]}</option>)}
    </select>
  )
  const head = (t: string) => <span className="text-[10px] uppercase tracking-wide px-1 pt-2 pb-0.5 text-white/35">{t}</span>

  return (
    <div className="flex flex-col">
      <div className="flex items-center justify-between py-1.5 px-1 gap-2">
        <span className="text-[11px] text-white/80">Alerts</span>
        {toggle(s.enabled, () => set({ enabled: !s.enabled }), "Alerts on or off")}
      </div>
      <p className="text-[10px] text-white/40 px-1 leading-snug">
        Each alert gets a level: critical, important or info. A rule sets it by the alert type; the Oracle job
        &ldquo;sorting alerts by urgency&rdquo; sets it once you let that job decide (Memory &rsaquo; Oracle).
      </p>
      <div className="flex items-center justify-between py-1.5 px-1 gap-2">
        <span className="text-[11px] text-white/80">Show in the panel</span>
        {levelSelect(s.panel_min, (v) => set({ panel_min: v }), "Lowest level the panel shows")}
      </div>

      {head("Send alerts to")}
      {s.destinations.length === 0 && <span className="text-[10px] px-1 text-white/40">Only the panel. Add a place below.</span>}
      {s.destinations.map((d) => (
        <div key={d.id} className="flex flex-col gap-1 py-1.5 px-1 border-t border-white/5">
          <div className="flex items-center gap-2">
            <span className="text-[11px] text-white/80 flex-1 min-w-0 truncate">{d.label}</span>
            {levelSelect(d.min_level, (v) => setDest(d.id, { min_level: v }), `Levels sent to ${d.label}`)}
            {toggle(d.on, () => setDest(d.id, { on: !d.on }), `Send to ${d.label}`)}
          </div>
          {d.via === "mcp" && (
            <input defaultValue={d.to} disabled={busy} placeholder={TO_WORD[data.available.mcp.find((o) => o.tool === d.tool)?.to_field ?? "to"] ?? "address"}
              onBlur={(e) => { if (e.target.value !== d.to) setDest(d.id, { to: e.target.value.trim() }) }}
              className="text-[10px] rounded px-1.5 py-0.5 bg-black/40 border border-white/10 text-white/80" aria-label={`Address for ${d.label}`} />
          )}
          <div className="flex items-center gap-2 text-[9px] text-white/40">
            <button type="button" onClick={() => test(d.id)} className="flex items-center gap-1 hover:text-white/70"><Send size={9} /> test</button>
            <span className="flex-1 truncate" style={{ color: d.last_error && !d.last_ok ? "rgba(239,68,68,0.8)" : undefined }}>
              {tests[d.id] ?? (d.last_error ? `last: ${d.last_error}` : d.last_ok ? `last sent ${new Date(d.last_ok * 1000).toLocaleString()}` : "")}
            </span>
            <button type="button" aria-label={`Remove ${d.label}`} onClick={() => set({ destinations: s.destinations.filter((x) => x.id !== d.id) })}
              className="hover:text-red-400"><Trash2 size={10} /></button>
          </div>
        </div>
      ))}
      <div className="flex flex-wrap gap-1 px-1 pt-1">
        <button type="button" disabled={busy || !data.available.telegram_bot}
          title={data.available.telegram_bot ? "Send through IRIS's Telegram bot" : "Set up the Telegram bot below first"}
          onClick={() => addDest({ label: "Telegram bot", via: "telegram_bot", server: "", tool: "", to: "", min_level: "critical", on: true })}
          className="text-[9px] px-1.5 py-0.5 rounded border border-white/10 text-white/60 hover:text-white disabled:opacity-40">+ Telegram bot</button>
        {data.available.mcp.map((o) => (
          <button key={`${o.server}:${o.tool}`} type="button" disabled={busy}
            onClick={() => addDest({ label: `${o.server} (${o.tool})`, via: "mcp", server: o.server, tool: o.tool, to: "", min_level: "critical", on: true })}
            className="text-[9px] px-1.5 py-0.5 rounded border border-white/10 text-white/60 hover:text-white">+ {o.server}</button>
        ))}
      </div>
      {!data.available.telegram_bot && data.available.mcp.length === 0 && (
        <span className="text-[9px] px-1 pt-1 text-white/35">
          No place to send to yet: set up the Telegram bot below, or connect an email, Telegram or Discord server (Automate &rsaquo; Integrations).
        </span>
      )}

      {head("Telegram bot")}
      <TelegramSetup glow={glow} onChange={load} />
      <div className="flex items-center justify-between py-1 px-1 gap-2">
        <span className="text-[11px] text-white/70">Answer my messages to the bot
          <small className="block text-[9px] text-white/35">only your chat is answered; a stranger raises a security alert</small></span>
        {toggle(s.telegram_two_way !== false, () => set({ telegram_two_way: s.telegram_two_way === false }), "Answer my messages to the bot")}
      </div>
      <div className="flex items-center justify-between py-1 px-1 gap-2">
        <span className="text-[11px] text-white/70">Also send IRIS&rsquo;s spoken replies to Telegram</span>
        {toggle(s.replies_to_telegram === true, () => set({ replies_to_telegram: !(s.replies_to_telegram === true) }), "Send spoken replies to Telegram")}
      </div>

      {head("Who may send alerts in")}
      {sources.length === 0 ? (
        <span className="text-[10px] px-1 text-white/40">No outside sender has asked yet. A sender that asks shows here, switched off.</span>
      ) : sources.map((src) => (
        <div key={src} className="flex items-center justify-between py-1 px-1 gap-2">
          <span className="text-[11px] font-mono text-white/60 flex-1 min-w-0 truncate">{src}</span>
          {toggle(s.incoming[src] === true, () => set({ incoming: { ...s.incoming, [src]: !(s.incoming[src] === true) } }), `Allow alerts from ${src}`)}
        </div>
      ))}
      {error && <span className="text-[10px] px-1" style={{ color: "rgba(239,68,68,0.9)" }}>{error}</span>}
    </div>
  )
}

type TgState = { configured: boolean; token_set: boolean; chat_id_set: boolean; source: string | null;
  bot?: string | null; chat_id_hint?: string; error?: string }

/** The bot token and the chat id, entered here and kept in the OS keyring (backend/channels/telegram_notifier). The
 * token is sent once and never shown again; the chat id is found from the chats that wrote to the bot. */
function TelegramSetup({ glow, onChange }: { glow: string; onChange: () => void }) {
  const [st, setSt] = useState<TgState | null>(null)
  const [token, setToken] = useState("")
  const [chatId, setChatId] = useState("")
  const [chats, setChats] = useState<{ id: string; name: string; type?: string }[] | null>(null)
  const [msg, setMsg] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)

  const read = useCallback(async () => {
    try {
      const r = await fetch("/api/notifications/telegram")
      setSt(r.ok ? await r.json() : null)
    } catch { setSt(null) }
  }, [])
  useEffect(() => { read() }, [read])

  const call = async (path: string, method: string, body?: object) => {
    setBusy(true)
    setMsg(null)
    try {
      const r = await fetch(path, { method, headers: { "Content-Type": "application/json" }, body: body ? JSON.stringify(body) : undefined })
      const d = await r.json().catch(() => ({}))
      if (!r.ok) { setMsg(d.detail || `failed (${r.status})`); return null }
      return d
    } catch (e) {
      setMsg(e instanceof Error ? e.message : "no answer")
      return null
    } finally {
      setBusy(false)
    }
  }
  const saveToken = async () => {
    const d = await call("/api/notifications/telegram", "POST", { token })
    if (d) { setToken(""); setSt(d); setMsg(`token saved for ${d.bot}. Now send /start to your bot in Telegram, then press "find my chat".`); onChange() }
  }
  const findChats = async () => {
    const d = await call("/api/notifications/telegram/chats", "GET")
    if (d) { setChats(d.chats || []); if (!d.ok) setMsg(d.error); else if (!(d.chats || []).length) setMsg("no chat yet: send /start to your bot in Telegram, then try again") }
  }
  const pick = async (id: string) => {
    const d = await call("/api/notifications/telegram/chat", "POST", { chat_id: id })
    if (d) { setSt(d); setChats(null); setChatId(""); setMsg("chat saved. The bot now gets critical alerts (see \"Send alerts to\"); press test there to check it."); onChange() }
  }
  const forget = async () => {
    const d = await call("/api/notifications/telegram", "DELETE")
    if (d) { setSt(d); setMsg("the token and the chat id were removed from this computer"); onChange() }
  }
  const btn = "text-[9px] px-1.5 py-0.5 rounded border border-white/10 text-white/60 hover:text-white disabled:opacity-40"
  const input = "text-[10px] rounded px-1.5 py-0.5 bg-black/40 border border-white/10 text-white/80 flex-1 min-w-0"

  return (
    <div className="flex flex-col gap-1 px-1 py-1">
      <span className="text-[10px] text-white/50 leading-snug">
        {st?.configured
          ? <>Ready: <b style={{ color: glow }}>{st.bot || "bot"}</b> sends to chat {st.chat_id_hint}{st.source === "env" ? " (from the environment)" : ""}.</>
          : st?.token_set
            ? <>Token saved for <b style={{ color: glow }}>{st.bot || "the bot"}</b>. Now pick the chat it sends to.</>
            : <>Create a bot with @BotFather in Telegram, then paste its token here. It is kept in this computer&rsquo;s keyring.</>}
      </span>
      {st?.error && <span className="text-[10px]" style={{ color: "rgba(239,68,68,0.9)" }}>{st.error}</span>}
      {!st?.token_set && (
        <div className="flex gap-1">
          <input type="password" autoComplete="off" value={token} onChange={(e) => setToken(e.target.value)} placeholder="bot token (123456:ABC...)"
            aria-label="Telegram bot token" className={input} />
          <button type="button" disabled={busy || !token.trim()} onClick={saveToken} className={btn}>save</button>
        </div>
      )}
      {st?.token_set && !st.configured && (
        <>
          <div className="flex gap-1 items-center">
            <button type="button" disabled={busy} onClick={findChats} className={btn}>find my chat</button>
            <span className="text-[9px] text-white/35">send /start to your bot first</span>
          </div>
          {chats && chats.map((c) => (
            <button key={c.id} type="button" disabled={busy} onClick={() => pick(c.id)} className={`${btn} text-left`}>
              use {c.name} {c.type ? `(${c.type})` : ""}
            </button>
          ))}
          <div className="flex gap-1">
            <input value={chatId} onChange={(e) => setChatId(e.target.value)} placeholder="or type a chat id" aria-label="Telegram chat id" className={input} />
            <button type="button" disabled={busy || !chatId.trim()} onClick={() => pick(chatId.trim())} className={btn}>save</button>
          </div>
        </>
      )}
      {st?.source === "app" && (
        <button type="button" disabled={busy} onClick={forget} className={`${btn} self-start`}>remove the bot from this computer</button>
      )}
      {msg && <span className="text-[10px] text-white/60">{msg}</span>}
    </div>
  )
}

export default NotificationSettingsCard
