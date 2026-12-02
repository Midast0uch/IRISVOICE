"use client"

import React, { useCallback, useEffect, useState } from "react"

/**
 * TelegramBotSection - Automate > Integrations, under the services list (owner, 2026-12-02: "the integration is where
 * you give access, notifications only manage the alerts from that connection").
 *
 * The bot TOKEN is entered on the Telegram card above (the integration's sign-in form; backend ws_handlers checks it
 * with Telegram and keeps it in the OS keyring). This section does the rest of the connection: pick the chat the bot
 * talks to (the chats that wrote to the bot - backend/channels/telegram_notifier.recent_chats), and the two channel
 * switches (answer my messages, also send spoken replies). Which alerts go to the bot is set in Notifications.
 */

type TgState = { configured: boolean; token_set: boolean; chat_id_set: boolean; source: string | null
  bot?: string | null; chat_id_hint?: string; error?: string }
type Settings = Record<string, unknown> & { replies_to_telegram?: boolean; telegram_two_way?: boolean }

export function TelegramBotSection({ glow }: { glow: string }) {
  const [st, setSt] = useState<TgState | null>(null)
  const [settings, setSettings] = useState<Settings | null>(null)
  const [chatId, setChatId] = useState("")
  const [chats, setChats] = useState<{ id: string; name: string; type?: string }[] | null>(null)
  const [msg, setMsg] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)

  const read = useCallback(async () => {
    try {
      const [t, s] = await Promise.all([fetch("/api/notifications/telegram"), fetch("/api/notifications/settings")])
      setSt(t.ok ? await t.json() : null)
      if (s.ok) setSettings((await s.json()).settings)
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
  const findChats = async () => {
    const d = await call("/api/notifications/telegram/chats", "GET")
    if (d) { setChats(d.chats || []); if (!d.ok) setMsg(d.error); else if (!(d.chats || []).length) setMsg("no chat yet: send /start to your bot in Telegram, then try again") }
  }
  const pick = async (id: string) => {
    const d = await call("/api/notifications/telegram/chat", "POST", { chat_id: id })
    if (d) { setSt(d); setChats(null); setChatId(""); setMsg("chat saved. Critical alerts now go to the bot (change that in Customize › Notifications).") }
  }
  const setFlag = async (patch: Partial<Settings>) => {
    if (!settings) return
    const d = await call("/api/notifications/settings", "PUT", { ...settings, ...patch })
    if (d) setSettings(d.settings)
  }

  const btn = "text-[9px] px-1.5 py-0.5 rounded border border-white/10 text-white/60 hover:text-white disabled:opacity-40"
  const input = "text-[10px] rounded px-1.5 py-0.5 bg-black/40 border border-white/10 text-white/80 flex-1 min-w-0"
  const toggle = (on: boolean, onClick: () => void, label: string) => (
    <button type="button" disabled={busy || !settings} onClick={onClick} aria-pressed={on} aria-label={label}
      className="relative w-8 h-4 rounded-full transition-colors disabled:opacity-50 shrink-0"
      style={{ backgroundColor: on ? glow : "rgba(255,255,255,0.1)" }}>
      <span className="absolute top-0.5 w-3 h-3 rounded-full bg-white shadow-sm transition-all" style={{ left: on ? "18px" : "2px" }} />
    </button>
  )

  return (
    <div className="flex flex-col gap-1 px-1">
      <span className="text-[10px] text-white/50 leading-snug">
        {st?.configured
          ? <>Connected: <b style={{ color: glow }}>{st.bot || "bot"}</b> talks to chat {st.chat_id_hint}{st.source === "env" ? " (from the environment)" : ""}.</>
          : st?.token_set
            ? <>Token saved for <b style={{ color: glow }}>{st.bot || "the bot"}</b>. Last step: pick the chat it talks to.</>
            : <>Turn on Telegram in the list above and paste your bot token (in Telegram: @BotFather › /newbot).</>}
      </span>
      {st?.error && <span className="text-[10px]" style={{ color: "rgba(239,68,68,0.9)" }}>{st.error}</span>}
      {st?.token_set && !st.configured && (
        <>
          <div className="flex gap-1 items-center flex-wrap">
            {st.bot && (
              <a href={`https://t.me/${st.bot.replace(/^@/, "")}?start=iris`} target="_blank" rel="noreferrer"
                className={btn} style={{ color: glow }}>1. open {st.bot} and press Start</a>
            )}
            <button type="button" disabled={busy} onClick={findChats} className={btn}>2. find my chat</button>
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
      {st?.token_set && (
        <>
          <div className="flex items-center justify-between py-0.5 gap-2">
            <span className="text-[11px] text-white/70">Answer my messages to the bot
              <small className="block text-[9px] text-white/35">only your chat is answered; a stranger raises a security alert</small></span>
            {toggle(settings?.telegram_two_way !== false, () => setFlag({ telegram_two_way: settings?.telegram_two_way === false }), "Answer my messages to the bot")}
          </div>
          <div className="flex items-center justify-between py-0.5 gap-2">
            <span className="text-[11px] text-white/70">Also send IRIS&rsquo;s spoken replies to Telegram</span>
            {toggle(settings?.replies_to_telegram === true, () => setFlag({ replies_to_telegram: !(settings?.replies_to_telegram === true) }), "Send spoken replies to Telegram")}
          </div>
        </>
      )}
      {msg && <span className="text-[10px] text-white/60">{msg}</span>}
    </div>
  )
}

export default TelegramBotSection
