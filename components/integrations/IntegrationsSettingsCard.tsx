"use client"

import React, { useCallback, useEffect, useState } from "react"
import { ChevronDown, ChevronRight, Loader, Plug, RefreshCw, Search, Trash2 } from "lucide-react"
import { useBrandColor } from "@/contexts/BrandColorContext"
import { IntegrationListPanel } from "@/components/integrations/IntegrationListPanel"
import { TelegramBotSection } from "@/components/integrations/TelegramBotSection"

/**
 * IntegrationsSettingsCard - Settings > Automate > Integrations (owner, 2026-12-01: "removing marketplace as a surface
 * and put it into integrations as mcp servers, make sure custom ones can be built as well and the agent access to
 * create those").
 *
 *   - Services: the integrations (Gmail, Telegram, Discord, ...) - IntegrationListPanel, the same list as the wheel view
 *   - MCP servers: the custom servers (/api/mcp/servers; backend/mcp/custom_servers) - connected or the last error,
 *     their tools, reconnect, remove - and IRIS's own built-in servers
 *   - Add a custom server, like Claude Code: paste the {"mcpServers": {...}} block from a server's README (the
 *     .mcp.json format; /api/mcp/import) or fill in a command / an address; plain settings, and secrets that go to
 *     the OS keyring (never shown again). The agent can add one too (tool mcp_add_server): it always asks first.
 *   - The list reads like Claude Code's /mcp: a status mark per server, Reconnect, Enable/Disable, its tools.
 *
 * 2026-12-02 (owner: "separate the sign-in integrations from the actual MCP servers"): ONE card, two parts, two
 * Automate items. part="connections" = the accounts IRIS signs in to (the services list, the Telegram bot, the Discord
 * bot). part="mcp" = tools: the connected servers, the LIBRARY (the official MCP registry, /api/mcp/library - pick
 * one, fill in its keys, add) and your own server.
 */

type Tool = { name: string; description?: string }
type Server = { name: string; type: string; command?: string; args?: string[]; url?: string; env?: Record<string, string>;
  secret_env?: string[]; enabled?: boolean; added_by?: string; connected: boolean; tools: Tool[]; error?: string | null }
type Payload = { custom: Server[]; integrations?: { name: string; connected: boolean; tools: Tool[] }[]; builtin: { name: string; tools: number | null }[] }
type DiscordUser = { name: string; allowed: boolean; first_seen?: number }
type Need = { name: string; required?: boolean; what?: string | null }
type LibraryItem = { name: string; title?: string | null; what: string; website?: string | null; source?: string | null
  how: "package" | "remote"; available: boolean
  add_with: { name: string; type: string; command?: string; args?: string[]; url?: string; env?: Record<string, string> }
  settings: Need[]; secrets: Need[] }
const LIBRARY_TOPICS = ["github", "notion", "slack", "calendar", "files", "database", "search", "weather"]

const parsePairs = (text: string): Record<string, string> => {
  const out: Record<string, string> = {}
  for (const line of text.split("\n")) {
    const i = line.indexOf("=")
    if (i > 0) out[line.slice(0, i).trim()] = line.slice(i + 1).trim()
  }
  return out
}
// "a b 'c d'" -> ["a", "b", "c d"]: arguments with spaces stay together inside quotes
const splitArgs = (text: string): string[] =>
  (text.match(/"[^"]*"|'[^']*'|\S+/g) || []).map((a) => a.replace(/^["']|["']$/g, ""))

export function IntegrationsSettingsCard({ part = "connections" }: { part?: "connections" | "mcp" }) {
  const { getThemeConfig } = useBrandColor()
  const glow = getThemeConfig().glow.color || "#00d4ff"
  const [data, setData] = useState<Payload | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState<string | null>(null)
  const [open, setOpen] = useState<Record<string, boolean>>({})
  const [form, setForm] = useState({ name: "", type: "stdio", command: "", args: "", url: "", env: "", secrets: "" })
  const [formMsg, setFormMsg] = useState<string | null>(null)
  const [mode, setMode] = useState<"json" | "manual">("json")
  // Discord (2026-12-01): the invite link and who may talk to IRIS through the bot
  const [discordUsers, setDiscordUsers] = useState<Record<string, DiscordUser>>({})
  const [invite, setInvite] = useState<{ invite_url: string | null; why?: string } | null>(null)
  const loadDiscord = useCallback(async () => {
    try {
      const [u, i] = await Promise.all([fetch("/api/channels/discord/users"), fetch("/api/channels/discord/invite")])
      if (u.ok) setDiscordUsers((await u.json()).users || {})
      if (i.ok) setInvite(await i.json())
    } catch { /* the rest of the card still works */ }
  }, [])
  useEffect(() => { loadDiscord() }, [loadDiscord])
  const allowDiscord = async (id: string, allowed: boolean) => {
    const r = await fetch(`/api/channels/discord/users/${id}`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ allowed }) })
    if (r.ok) setDiscordUsers((await r.json()).users || {})
  }
  const [json, setJson] = useState("")
  // the library (part="mcp"): the official MCP registry, searched
  const [libQuery, setLibQuery] = useState("")
  const [lib, setLib] = useState<{ busy: boolean; items: LibraryItem[] | null; error?: string }>({ busy: false, items: null })
  const searchLibrary = async (q: string) => {
    setLibQuery(q)
    if (!q.trim()) return
    setLib({ busy: true, items: null })
    try {
      const r = await fetch(`/api/mcp/library?q=${encodeURIComponent(q.trim())}`)
      const d = await r.json()
      setLib(d.success ? { busy: false, items: d.servers || [] } : { busy: false, items: [], error: d.error || "the library did not answer" })
    } catch (e) {
      setLib({ busy: false, items: [], error: e instanceof Error ? e.message : "the library did not answer" })
    }
  }
  // "set up": the add form, filled in - the user only types the keys (they go to the keyring)
  const setUp = (it: LibraryItem) => {
    const a = it.add_with
    setMode("manual")
    setForm({
      name: a.name, type: a.type === "http" ? "http" : "stdio", command: a.command || "",
      args: (a.args || []).map((x) => (/\s/.test(x) ? `"${x}"` : x)).join(" "), url: a.url || "",
      env: it.settings.map((e) => `${e.name}=${a.env?.[e.name] ?? ""}`).join("\n"),
      secrets: it.secrets.map((e) => `${e.name}=`).join("\n"),
    })
    const what = it.secrets.map((e) => e.what).filter(Boolean).join("; ")
    setFormMsg(it.secrets.length
      ? `fill in ${it.secrets.map((e) => e.name).join(", ")}${what ? ` (${what})` : ""}, then add and connect`
      : "check the settings, then add and connect")
  }

  const load = useCallback(async () => {
    try {
      const r = await fetch("/api/mcp/servers")
      if (!r.ok) throw new Error(`the server list did not load (${r.status})`)
      setData(await r.json())
      setError(null)
    } catch (e) {
      setError(e instanceof Error ? e.message : "the server list did not load")
    }
  }, [])
  useEffect(() => { load() }, [load])

  const act = async (key: string, path: string, method: string, body?: object) => {
    setBusy(key)
    try {
      const r = await fetch(path, { method, headers: { "Content-Type": "application/json" }, body: body ? JSON.stringify(body) : undefined })
      const d = await r.json().catch(() => ({}))
      if (!r.ok) throw new Error(d.detail || `failed (${r.status})`)
      await load()
      return d
    } catch (e) {
      const m = e instanceof Error ? e.message : "failed"
      if (key === "add") setFormMsg(m)
      else setError(m)
      return null
    } finally {
      setBusy(null)
    }
  }

  const add = async () => {
    setFormMsg(null)
    const body = {
      name: form.name.trim(), type: form.type,
      ...(form.type === "stdio" ? { command: form.command.trim(), args: splitArgs(form.args) } : { url: form.url.trim() }),
      env: parsePairs(form.env), secrets: parsePairs(form.secrets),
    }
    const d = await act("add", "/api/mcp/servers", "POST", body)
    if (d) {
      setFormMsg(d.connected ? `${d.name} is connected: ${d.tools?.length ?? 0} tools` : `${d.name} is saved but did not connect: ${d.error || "no answer"}`)
      if (d.connected) setForm({ name: "", type: "stdio", command: "", args: "", url: "", env: "", secrets: "" })
    }
  }

  const importJson = async () => {
    setFormMsg(null)
    const d = await act("add", "/api/mcp/import", "POST", { json })
    if (d) {
      const parts = (d.added || []).map((a: { name: string; connected: boolean; secrets: string[] }) =>
        `${a.name} ${a.connected ? "✔" : "✘"}${a.secrets.length ? ` (keyring: ${a.secrets.join(", ")})` : ""}`)
      setFormMsg(`added: ${parts.join(" · ")}`)
      if ((d.added || []).every((a: { connected: boolean }) => a.connected)) setJson("")
    }
  }
  const mark = (s: Server) => s.enabled === false
    ? { ch: "○", color: "rgba(255,255,255,0.35)", word: "disabled" }
    : s.connected
      ? { ch: "✔", color: "#22c55e", word: `connected · ${s.tools.length} tool${s.tools.length === 1 ? "" : "s"}` }
      : { ch: "✘", color: "rgba(239,68,68,0.9)", word: "failed" }

  const head = (t: string) => <span className="text-[10px] uppercase tracking-wide px-1 pt-2 pb-0.5 text-white/35">{t}</span>
  const btn = "text-[9px] px-1.5 py-0.5 rounded border border-white/10 text-white/60 hover:text-white disabled:opacity-40"
  const input = "text-[10px] rounded px-1.5 py-0.5 bg-black/40 border border-white/10 text-white/80 w-full"

  return (
    <div className="flex flex-col">
      {part === "connections" && <>
      <span className="text-[10px] text-white/40 px-1 leading-snug">
        Accounts IRIS can use for you. Turn one on and give it your token or sign in. Which alerts go where is set in
        Customize &rsaquo; Notifications.
      </span>
      {head("Services")}
      <div className="max-h-[320px] overflow-y-auto">
        <IntegrationListPanel />
      </div>
      </>}

      {part === "mcp" && <>
      <span className="text-[10px] text-white/40 px-1 leading-snug">
        Tools IRIS can use. Pick one from the library, fill in its keys, and add it - or add your own server.
      </span>
      {head("Your MCP servers")}
      {!data && !error && <div className="flex items-center gap-2 px-1 text-[11px] text-white/50"><Loader size={12} className="animate-spin" /> Loading…</div>}
      {error && (
        <div className="flex items-center gap-2 px-1">
          <span className="text-[10px]" style={{ color: "rgba(239,68,68,0.9)" }}>{error}</span>
          <button type="button" onClick={load} className="flex items-center gap-1 text-[10px]" style={{ color: glow }}><RefreshCw size={10} /> retry</button>
        </div>
      )}
      {data && data.custom.length === 0 && (
        <span className="text-[10px] px-1 text-white/40">No custom server yet. Add one below, or ask IRIS to build one (it asks you first).</span>
      )}
      {data?.custom.map((s) => (
        <div key={s.name} className="flex flex-col gap-0.5 py-1.5 px-1 border-t border-white/5">
          <div className="flex items-center gap-2">
            <button type="button" onClick={() => setOpen((o) => ({ ...o, [s.name]: !o[s.name] }))} className="text-white/40" aria-label={`Show the tools of ${s.name}`}>
              {open[s.name] ? <ChevronDown size={11} /> : <ChevronRight size={11} />}
            </button>
            <span className="text-[11px] w-3 text-center" style={{ color: mark(s).color }}>{mark(s).ch}</span>
            <span className="text-[11px] text-white/85 font-mono">{s.name}</span>
            <span className="text-[9px] truncate flex-1" style={{ color: mark(s).color }}>
              {mark(s).word}{s.added_by === "agent" ? <span className="text-white/35"> · added by IRIS</span> : null}
            </span>
            {s.enabled !== false && (
              <button type="button" disabled={!!busy} onClick={() => act(s.name, `/api/mcp/servers/${s.name}/connect`, "POST")} className={`${btn} flex items-center gap-1`} title="Stop and start the server again">
                {busy === s.name ? <Loader size={9} className="animate-spin" /> : <RefreshCw size={9} />} reconnect
              </button>
            )}
            <button type="button" disabled={!!busy} onClick={() => act(s.name, `/api/mcp/servers/${s.name}/enabled`, "POST", { enabled: s.enabled === false })} className={btn}>
              {s.enabled === false ? "enable" : "disable"}
            </button>
            <button type="button" disabled={!!busy} aria-label={`Remove ${s.name}`}
              onClick={() => { if (window.confirm(`Remove the MCP server ${s.name} and its secrets?`)) act(s.name, `/api/mcp/servers/${s.name}`, "DELETE") }}
              className={`${btn} hover:text-red-400`}><Trash2 size={9} /></button>
          </div>
          <span className="text-[9px] font-mono text-white/35 truncate pl-5">
            {s.type === "stdio" ? [s.command, ...(s.args || [])].join(" ") : s.url}
            {s.secret_env?.length ? ` · secrets: ${s.secret_env.join(", ")}` : ""}
          </span>
          {s.enabled !== false && !s.connected && s.error && <span className="text-[9px] pl-5" style={{ color: "rgba(239,68,68,0.85)" }}>{s.error}</span>}
          {open[s.name] && (
            <div className="pl-5 flex flex-col gap-0.5">
              {s.tools.length === 0 && <span className="text-[9px] text-white/35">no tools listed</span>}
              {s.tools.map((t) => (
                <span key={t.name} className="text-[9px] text-white/55"><b className="font-mono text-white/75">{t.name}</b>{t.description ? ` - ${t.description}` : ""}</span>
              ))}
            </div>
          )}
        </div>
      ))}
      {data && data.builtin.length > 0 && (
        <span className="text-[9px] px-1 pt-1 text-white/35">
          Built into IRIS (always on): {data.builtin.map((b) => `${b.name}${b.tools != null ? ` (${b.tools})` : ""}`).join(", ")}
        </span>
      )}

      </>}

      {part === "connections" && <>
      {head("Telegram bot")}
      <TelegramBotSection glow={glow} />

      {head("Discord bot")}
      <div className="flex flex-col gap-1 px-1">
        {invite?.invite_url ? (
          <a href={invite.invite_url} target="_blank" rel="noreferrer" className="text-[10px] underline" style={{ color: glow }}>
            Add the bot to a Discord server (opens Discord)
          </a>
        ) : (
          <span className="text-[10px] text-white/40">{invite?.why || "Turn on Discord above and enter the bot token."}</span>
        )}
        <span className="text-[9px] text-white/35 leading-snug">
          Mention the bot in a channel, or send it a direct message: IRIS answers there. Only the people allowed below get an answer.
        </span>
        {Object.keys(discordUsers).length === 0 ? (
          <span className="text-[10px] text-white/40">Nobody has written to the bot yet. A person who does shows here, not allowed until you switch them on.</span>
        ) : Object.entries(discordUsers).map(([id, u]) => (
          <div key={id} className="flex items-center justify-between gap-2 py-0.5">
            <span className="text-[11px] text-white/70 truncate">{u.name} <small className="text-white/30 font-mono">{id}</small></span>
            <button type="button" onClick={() => allowDiscord(id, !u.allowed)} aria-pressed={u.allowed} aria-label={`Allow ${u.name} to talk to IRIS`}
              className="relative w-8 h-4 rounded-full transition-colors shrink-0" style={{ backgroundColor: u.allowed ? glow : "rgba(255,255,255,0.1)" }}>
              <span className="absolute top-0.5 w-3 h-3 rounded-full bg-white shadow-sm transition-all" style={{ left: u.allowed ? "18px" : "2px" }} />
            </button>
          </div>
        ))}
      </div>

      </>}

      {part === "mcp" && <>
      {head("Library")}
      <div className="flex flex-col gap-1 px-1">
        <form className="flex gap-1" onSubmit={(e) => { e.preventDefault(); searchLibrary(libQuery) }}>
          <input value={libQuery} onChange={(e) => setLibQuery(e.target.value)} placeholder="search: an app or a service (github, notion ...)"
            aria-label="Search the MCP server library" className={input} />
          <button type="submit" disabled={lib.busy || !libQuery.trim()} className={`${btn} flex items-center gap-1 shrink-0`}>
            {lib.busy ? <Loader size={9} className="animate-spin" /> : <Search size={9} />} search
          </button>
        </form>
        <div className="flex flex-wrap gap-1">
          {LIBRARY_TOPICS.map((t) => (
            <button key={t} type="button" disabled={lib.busy} onClick={() => searchLibrary(t)} className={btn}>{t}</button>
          ))}
        </div>
        {lib.error && <span className="text-[9px]" style={{ color: "rgba(239,68,68,0.85)" }}>{lib.error}</span>}
        {lib.items && lib.items.length === 0 && !lib.error && (
          <span className="text-[9px] text-white/40">nothing found - try another word, or ask IRIS to build one</span>
        )}
        {lib.items?.map((it) => (
          <div key={it.name} className="flex flex-col gap-0.5 py-1 border-t border-white/5">
            <div className="flex items-center gap-2">
              <span className="text-[11px] text-white/85 truncate flex-1">{it.title || it.name}
                <small className="text-white/30 font-mono"> {it.name}</small></span>
              <button type="button" onClick={() => setUp(it)} className={btn} style={{ color: glow }}>set up</button>
            </div>
            <span className="text-[9px] text-white/50 leading-snug">{it.what}</span>
            <span className="text-[9px] text-white/35">
              {it.how === "remote" ? "online server" : `runs with ${it.add_with.command}${it.available ? "" : " (not installed on this computer)"}`}
              {it.secrets.length ? ` · needs: ${it.secrets.map((e) => e.name).join(", ")}` : " · no key needed"}
              {it.source ? <> · <a href={it.source} target="_blank" rel="noreferrer" className="underline">source</a></> : null}
            </span>
          </div>
        ))}
        <span className="text-[9px] text-white/30 leading-snug">From the official MCP registry. Check the publisher before you add one.</span>
      </div>

      {head("Add your own MCP server")}
      <div className="flex gap-1 px-1 pb-1">
        {(["json", "manual"] as const).map((m) => (
          <button key={m} type="button" onClick={() => setMode(m)} className={btn}
            style={mode === m ? { color: glow, borderColor: `${glow}55` } : undefined}>
            {m === "json" ? "paste JSON" : "fill in"}
          </button>
        ))}
      </div>
      {mode === "json" && (
        <div className="flex flex-col gap-1 px-1">
          <textarea value={json} onChange={(e) => setJson(e.target.value)} rows={6} spellCheck={false} aria-label="MCP servers JSON"
            placeholder={'{\n  "mcpServers": {\n    "filesystem": {\n      "command": "npx",\n      "args": ["-y", "@modelcontextprotocol/server-filesystem", "C:/Users/me/Documents"]\n    }\n  }\n}'}
            className={`${input} font-mono`} />
          <div className="flex items-center gap-2">
            <button type="button" disabled={!!busy || !json.trim()} onClick={importJson} className={`${btn} flex items-center gap-1`} style={{ color: glow }}>
              {busy === "add" ? <Loader size={9} className="animate-spin" /> : <Plug size={9} />} add and connect
            </button>
            {formMsg && <span className="text-[9px] text-white/60">{formMsg}</span>}
          </div>
          <span className="text-[9px] text-white/35 leading-snug">
            The same block a server&rsquo;s README gives for Claude Code or Claude Desktop. Values named like a key, token,
            secret or password go to this computer&rsquo;s keyring.
          </span>
        </div>
      )}
      {mode === "manual" && <div className="flex flex-col gap-1 px-1">
        <div className="flex gap-1">
          <input value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} placeholder="name (e.g. weather)" aria-label="Server name" className={input} />
          <select value={form.type} onChange={(e) => setForm({ ...form, type: e.target.value })} aria-label="Connection type"
            className="text-[10px] rounded px-1 py-0.5 bg-black/40 border border-white/10 text-white/80">
            <option value="stdio">a program (stdio)</option>
            <option value="http">an address (http)</option>
            <option value="websocket">an address (websocket)</option>
          </select>
        </div>
        {form.type === "stdio" ? (
          <>
            <input value={form.command} onChange={(e) => setForm({ ...form, command: e.target.value })} placeholder="command: npx, node, python, or a full path" aria-label="Command" className={input} />
            <input value={form.args} onChange={(e) => setForm({ ...form, args: e.target.value })} placeholder='arguments, e.g. -y @modelcontextprotocol/server-filesystem "C:\Users\me\Documents"' aria-label="Arguments" className={input} />
          </>
        ) : (
          <input value={form.url} onChange={(e) => setForm({ ...form, url: e.target.value })} placeholder={form.type === "http" ? "https://..." : "wss://..."} aria-label="Address" className={input} />
        )}
        <textarea value={form.env} onChange={(e) => setForm({ ...form, env: e.target.value })} rows={2} placeholder={"settings, one per line: KEY=value"} aria-label="Settings" className={input} />
        <textarea value={form.secrets} onChange={(e) => setForm({ ...form, secrets: e.target.value })} rows={2} placeholder={"secrets, one per line: API_KEY=... (kept in this computer's keyring)"} aria-label="Secrets" className={input} />
        <div className="flex items-center gap-2">
          <button type="button" disabled={!!busy || !form.name.trim() || (form.type === "stdio" ? !form.command.trim() : !form.url.trim())}
            onClick={add} className={`${btn} flex items-center gap-1`} style={{ color: glow }}>
            {busy === "add" ? <Loader size={9} className="animate-spin" /> : <Plug size={9} />} add and connect
          </button>
          {formMsg && <span className="text-[9px] text-white/60">{formMsg}</span>}
        </div>
        <span className="text-[9px] text-white/35 leading-snug">
          A server starts with only the basic system settings and the values above - never IRIS&rsquo;s own keys.
          IRIS can also build and add a server for you: it always asks you first and shows the command.
        </span>
      </div>}
      </>}
    </div>
  )
}

export default IntegrationsSettingsCard
