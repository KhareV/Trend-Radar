"use client";
import { useEffect, useRef, useState } from "react";
import { call, parseAlert, parseAlerts, type AlertView } from "@/lib/monitor/api";
import { Badge, Live, Section, Status, accessText, btn, failureText, field, useRemote, words, type Access } from "./ui";

const STATUS_TEXT: Record<string, string> = { ACTIVE: "New", ACKNOWLEDGED: "Acknowledged", DISMISSED: "Dismissed", RETRACTED: "Retracted — the evidence no longer supports it", SUPERSEDED: "Superseded by a later revision" };
const CLASS_TEXT: Record<string, string> = { TECHNICAL_OBSERVATION: "Technical observation", VERIFIED_EVENT: "Verified event (official source)", CATALYST: "Dated catalyst" };

export default function Alerts({ keyValue, online, access, refreshToken }: { keyValue: string; online: boolean; access: Access; refreshToken: number }) {
  const [remote, run, clear] = useRemote<AlertView[]>();
  const detailSeq = useRef(0);
  const [filter, setFilter] = useState(""), [open, setOpen] = useState<string | null>(null), [detail, setDetail] = useState<AlertView | null>(null), [problem, setProblem] = useState(""), [announce, setAnnounce] = useState("");
  const focusDetails = (id: string) => setTimeout(() => (document.querySelector<HTMLElement>(`[data-details-for="${id}"]`) ?? document.getElementById("alerts-h"))?.focus(), 0);          // the row may have left a filtered list: the heading is the fallback
  const query = `/alerts?limit=200${filter ? `&status=${filter}` : ""}`, scope = `${keyValue}|${filter}`;
  useEffect(() => { if (online && access === "READY") void run(() => call(query, parseAlerts, { key: keyValue }), scope); else { clear(); setOpen(null); setDetail(null); setProblem(""); detailSeq.current++; } }, [online, access, query, scope, keyValue, refreshToken, run, clear]);
  async function show(id: string) {
    if (open === id) { setOpen(null); setDetail(null); return; }
    const mine = ++detailSeq.current;
    setOpen(id); setDetail(null); setProblem("");
    try { const next = await call(`/alerts/${id}`, parseAlert, { key: keyValue }); if (mine === detailSeq.current) { setDetail(next); setAnnounce("Details loaded."); } }
    catch (error) { if (mine === detailSeq.current) { setOpen(null); setProblem(failureText(error)); } }
  }
  async function act(id: string, action: "ACKNOWLEDGE" | "DISMISS") {
    setProblem("");
    try { const next = await call(`/alerts/${id}/action`, parseAlert, { key: keyValue, method: "POST", body: { action } }); if (open === id) setDetail(next); setAnnounce(prev => (action === "ACKNOWLEDGE" ? "Alert acknowledged." : "Alert dismissed.") + (prev.endsWith("\u200b") ? "" : "\u200b")); if (access === "READY" && online) await run(() => call(query, parseAlerts, { key: keyValue }), scope); focusDetails(id); }
    catch (error) { setProblem(failureText(error)); }
  }
  return <Section id="alerts" title="Alerts" hint="Each alert states what changed, the source and method, when the evidence became available, and why it concerns your list. It is a description of published data, never advice.">
    <label className="flex max-w-xs flex-col gap-1 text-sm">Show<select className={field} value={filter} onChange={e => setFilter(e.target.value)}><option value="">All alerts</option>{Object.keys(STATUS_TEXT).map(s => <option key={s} value={s}>{STATUS_TEXT[s].split(" —")[0]}</option>)}</select></label>
    {!online ? <Status>Offline. Alerts are not stored in this browser (their evidence is rights-checked at read time), so none can be shown until you reconnect.</Status>
      : access !== "READY" ? <Status>{accessText(access)} No alerts can be shown.</Status>
      : remote.phase === "loading" || remote.phase === "idle" ? <Status>Loading alerts…</Status>
      : remote.phase === "error" ? <Status alert>{remote.error}</Status>
      : remote.data && remote.data.length === 0 ? <p className="text-sm">No alerts{filter ? " with that status" : " yet"}. Rules fire only on a genuine, comparable change; an unchanged result, a repeat scan or a duplicate article never makes one.</p>
      : <ul className="space-y-3">{(remote.data ?? []).map(a => <li key={a.alert_id} className="min-w-0 space-y-2 rounded border border-border p-3 text-sm">
        <div className="flex flex-wrap items-center gap-2"><Badge>{CLASS_TEXT[a.evidence_class]}</Badge><Badge>{STATUS_TEXT[a.status].split(" —")[0]}</Badge><span className="font-mono text-xs">{a.subject}</span>{a.session_date && <span className="text-xs text-muted">session {a.session_date}</span>}</div>
        <p className="break-words font-medium">{a.display === "WITHHELD" ? `Details withheld (${words(a.summary.reason ?? "rights")}). The alert still exists; its source may no longer be shown.` : a.summary.headline}</p>
        {a.status_reason && a.status !== "ACTIVE" && <p className="break-words text-warn">{STATUS_TEXT[a.status]}: {words(a.status_reason)}.{a.superseded_by ? " A later alert replaces it." : ""}</p>}
        <div className="flex flex-wrap gap-2"><button type="button" className={btn} data-details-for={a.alert_id} aria-expanded={open === a.alert_id} onClick={() => void show(a.alert_id)}>{open === a.alert_id ? "Hide details" : "Why, source and history"}</button>
          <button type="button" className={btn} disabled={a.status !== "ACTIVE"} onClick={() => void act(a.alert_id, "ACKNOWLEDGE")}>Acknowledge</button>
          <button type="button" className={btn} disabled={!["ACTIVE", "ACKNOWLEDGED"].includes(a.status)} onClick={() => void act(a.alert_id, "DISMISS")}>Dismiss</button></div>
        {open === a.alert_id && (detail && detail.alert_id === a.alert_id ? <div className="space-y-2 rounded bg-surface-2 p-3">
          {detail.display === "WITHHELD" ? <p>The explanation is withheld because the right to show its source is no longer in force.</p> : <dl className="grid gap-1 sm:grid-cols-[10rem_1fr]">
            <dt className="font-semibold">Why it fired</dt><dd className="break-words">{detail.summary.reason}</dd>
            <dt className="font-semibold">What changed</dt><dd className="break-words">{Object.entries(detail.summary.what_changed).map(([k, v]) => `${words(k)}: ${v === null ? "not stated" : String(v)}`).join(" · ") || "—"}</dd>
            <dt className="font-semibold">Method</dt><dd className="break-all">{Object.entries(detail.summary.method).map(([k, v]) => `${words(k)}: ${String(v).slice(0, 24)}`).join(" · ")}</dd>
            <dt className="font-semibold">Source</dt><dd className="break-all">{Object.entries(detail.summary.source).filter(([, v]) => v !== null && typeof v !== "object").map(([k, v]) => `${words(k)}: ${String(v).slice(0, 40)}`).join(" · ")}</dd>
            <dt className="font-semibold">Available at</dt><dd>{detail.summary.availability ?? "—"}</dd>
            <dt className="font-semibold">Why it concerns you</dt><dd className="break-words">{detail.summary.relevance}</dd></dl>}
          <h3 className="font-semibold">History</h3>
          <ol className="list-decimal space-y-1 pl-5">{(detail.audit ?? []).map((e, i) => <li key={i} className="break-words">{e.at} — {words(e.action)}{typeof e.detail.reason === "string" ? ` (${words(e.detail.reason)})` : ""}</li>)}</ol>
          <p className="text-xs text-muted">{detail.summary.disclosure}</p></div> : <Status>Loading details…</Status>)}
      </li>)}</ul>}
    <Live>{remote.refreshing ? "Refreshing alerts…" : ""}</Live>
    <Live>{announce}</Live>
    {problem && <Status alert>{problem}</Status>}
  </Section>;
}
