"use client"

import React, { useCallback, useEffect, useMemo, useState } from "react"

/**
 * /oracle-labels - the owner sorts their own emails (2026-12-02, option A): the true labels the Oracle's mail_triage
 * job is measured against. Backend: /api/oracle/mail-sort (backend/api/mail_sort.py). Read-only on the mailbox; the
 * labels stay on this computer (data/oracle_bench/mail_labels.json). One click per email.
 */

type Mail = { id: string; from: string; subject: string; snippet: string; date: string; category: string; level: string }
type Level = "critical" | "important" | "info"

const LEVELS: { id: Level; word: string; color: string }[] = [
  { id: "critical", word: "needs action", color: "#f87171" },
  { id: "important", word: "worth a look", color: "#fbbf24" },
  { id: "info", word: "low", color: "#94a3b8" },
]

export default function OracleLabelsPage() {
  const [mails, setMails] = useState<Mail[] | null>(null)
  const [labelled, setLabelled] = useState(0)
  const [target, setTarget] = useState(120)
  const [error, setError] = useState<string | null>(null)
  const [onlyOpen, setOnlyOpen] = useState(true)

  const load = useCallback(async () => {
    setError(null)
    try {
      const r = await fetch("/api/oracle/mail-sort")
      const d = await r.json()
      if (!r.ok) throw new Error(d.detail || `the list did not load (${r.status})`)
      setMails(d.emails)
      setLabelled(d.labelled)
      setTarget(d.target)
    } catch (e) {
      setError(e instanceof Error ? e.message : "the list did not load")
    }
  }, [])
  useEffect(() => { load() }, [load])

  const pick = async (id: string, level: Level | "") => {
    setMails((ms) => ms && ms.map((m) => (m.id === id ? { ...m, level } : m)))
    try {
      const r = await fetch("/api/oracle/mail-sort", {
        method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ id, level }),
      })
      const d = await r.json()
      if (!r.ok) throw new Error(d.detail || `not saved (${r.status})`)
      setLabelled(d.labelled)
    } catch (e) {
      setError(e instanceof Error ? e.message : "not saved")
    }
  }

  const shown = useMemo(() => (mails || []).filter((m) => !onlyOpen || !m.level), [mails, onlyOpen])
  const counts = useMemo(() => {
    const c: Record<string, number> = { critical: 0, important: 0, info: 0 }
    for (const m of mails || []) if (m.level) c[m.level] = (c[m.level] || 0) + 1
    return c
  }, [mails])

  return (
    <main style={{ background: "#0b0d12", color: "#e5e7eb", minHeight: "100vh", padding: "20px 16px", fontFamily: "system-ui, sans-serif" }}>
      <div style={{ maxWidth: 860, margin: "0 auto" }}>
        <h1 style={{ fontSize: 20, margin: "0 0 4px" }}>Sort your email for the Oracle</h1>
        <p style={{ fontSize: 13, color: "#9ca3af", margin: "0 0 12px", lineHeight: 1.5 }}>
          For each email, pick how it matters to you. These are the true answers the Oracle&rsquo;s email job is measured
          against, so pick what <b>you</b> would want, not what the email looks like. Nothing is sent, moved or marked
          in Gmail; your choices stay on this computer.
        </p>
        <div style={{ display: "flex", gap: 12, alignItems: "center", flexWrap: "wrap", fontSize: 13, marginBottom: 12 }}>
          <b>{labelled} / {target} sorted</b>
          {LEVELS.map((l) => <span key={l.id} style={{ color: l.color }}>{l.word}: {counts[l.id]}</span>)}
          <label style={{ marginLeft: "auto", display: "flex", gap: 6, alignItems: "center" }}>
            <input type="checkbox" checked={onlyOpen} onChange={(e) => setOnlyOpen(e.target.checked)} /> only unsorted
          </label>
          <button type="button" onClick={load} style={btn}>reload</button>
        </div>
        {error && <p style={{ color: "#f87171", fontSize: 13 }}>{error}</p>}
        {!mails && !error && <p style={{ fontSize: 13, color: "#9ca3af" }}>Loading your recent email…</p>}
        {mails && shown.length === 0 && <p style={{ fontSize: 13, color: "#9ca3af" }}>All listed emails are sorted. Press reload for more.</p>}
        {shown.map((m) => (
          <div key={m.id} style={{ borderTop: "1px solid #1f2937", padding: "10px 0" }}>
            <div style={{ fontSize: 14, fontWeight: 600, overflowWrap: "anywhere" }}>{m.subject || "(no subject)"}</div>
            <div style={{ fontSize: 12, color: "#9ca3af", overflowWrap: "anywhere" }}>{m.from} · {m.date} · {m.category}</div>
            <div style={{ fontSize: 12, color: "#cbd5e1", margin: "4px 0 6px", overflowWrap: "anywhere" }}>{m.snippet}</div>
            <div style={{ display: "flex", gap: 6, flexWrap: "wrap" }}>
              {LEVELS.map((l) => (
                <button key={l.id} type="button" onClick={() => pick(m.id, m.level === l.id ? "" : l.id)}
                  aria-pressed={m.level === l.id}
                  style={{ ...btn, borderColor: l.color, color: m.level === l.id ? "#0b0d12" : l.color,
                           background: m.level === l.id ? l.color : "transparent" }}>
                  {l.word}
                </button>
              ))}
            </div>
          </div>
        ))}
      </div>
    </main>
  )
}

const btn: React.CSSProperties = {
  fontSize: 12, padding: "4px 10px", borderRadius: 6, border: "1px solid #374151", background: "transparent",
  color: "#e5e7eb", cursor: "pointer",
}
