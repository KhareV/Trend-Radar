"use client";
import { useEffect, useMemo, useRef, useState } from "react";
import { FAILURE_TEXT, Live, Section, Status, btn, field, useMessage, useRemote } from "@/components/monitor/ui";
import { ReplayApiError, call, parseCapabilities, parseReplay, parseVerify, type Capabilities, type ReplayResult } from "@/lib/replay/api";
import ReplayResultView from "./ReplayResultView";

const FAILURE: Record<string, string> = {
  OFFLINE: "Offline or unreachable. The replay is computed on the server from the archive; nothing can be shown until you reconnect.",
  TIMEOUT: "The server did not answer in time. Nothing was reconstructed.",
  DISABLED: "Historical replay is not enabled on this server. Nothing was requested.",
  NOT_ACTIVE: "The research archive is not active on the server.",
  REJECTED: "The server rejected that request.",
  NOT_FOUND: "That item does not exist.",
  UNAVAILABLE: "The replay service is unavailable. Nothing is shown.",
  INVALID_RESPONSE: "The server’s answer did not match its contract and was discarded.",
};
const REJECT_TEXT: Record<string, string> = {
  NAIVE_INSTANT: "That date and time has no timezone.", AS_OF_AFTER_ARCHIVE_TIME: "That moment is after the archive time you chose.", PRICE_BASIS_NOT_POINT_IN_TIME: "Only as-known price bases can feed a historical factor.",
  INVALID_QUERY: "One of the values is not valid.", INVALID_HORIZON: "The outcome horizon must be 1 to 252 sessions.", INVALID_SCREEN: "The saved screen is not valid.",
};
const failure = (e: unknown) => e instanceof ReplayApiError ? (e.kind === "REJECTED" && e.code && REJECT_TEXT[e.code] ? REJECT_TEXT[e.code] : FAILURE[e.kind] ?? FAILURE_TEXT.UNAVAILABLE) : "Unexpected error. Nothing is shown.";
const IST = "+05:30";

/** A date and a time read as India Standard Time, shown beside the exact UTC instant that will be sent. */
function istToUtc(date: string, time: string): string | null {
  if (!/^\d{4}-\d{2}-\d{2}$/.test(date) || !/^\d{2}:\d{2}$/.test(time)) return null;
  const parsed = new Date(`${date}T${time}:00${IST}`);
  return Number.isFinite(parsed.getTime()) ? parsed.toISOString() : null;
}

export default function ReplayClient() {
  const [caps, loadCaps] = useRemote<Capabilities>(failure);
  const [result, runReplay] = useRemote<ReplayResult>(failure);
  const [date, setDate] = useState(""), [time, setTime] = useState("16:30"), [universe, setUniverse] = useState(""), [mode, setMode] = useState<"RECOMPUTE" | "SAVED">("RECOMPUTE");
  const [horizon, setHorizon] = useState(""), [financials, setFinancials] = useState(false), [earlier, setEarlier] = useState(false), [aDate, setADate] = useState(""), [aTime, setATime] = useState("23:59");
  const [online, setOnline] = useState(true), [verifyNote, setVerifyNote] = useMessage(), [formError, setFormError] = useState(""), [announce, setAnnounce] = useMessage(), [asked, setAsked] = useState("");
  const heading = useRef<HTMLHeadingElement>(null), submitted = useRef(false);
  useEffect(() => {
    const update = () => setOnline(navigator.onLine);
    update(); window.addEventListener("online", update); window.addEventListener("offline", update);
    return () => { window.removeEventListener("online", update); window.removeEventListener("offline", update); };
  }, []);
  useEffect(() => { if (online) void loadCaps(() => call("/capabilities", parseCapabilities)); }, [loadCaps, online]);                  // and again when the connection returns
  const data = caps.data, universes = useMemo(() => data?.coverage.universes ?? [], [data]);
  useEffect(() => { if (!universe && universes.length) setUniverse(universes[0]); }, [universes, universe]);
  const utc = useMemo(() => istToUtc(date, time), [date, time]), archiveUtc = useMemo(() => (earlier ? istToUtc(aDate, aTime) : null), [earlier, aDate, aTime]);
  useEffect(() => {
    if ((result.phase === "ready" || result.phase === "error") && submitted.current) {
      submitted.current = false;
      if (result.phase === "ready" && result.data) { setAnnounce(`Replay complete: ${result.data.validity.replaceAll("_", " ").toLowerCase()}.`); setTimeout(() => heading.current?.focus(), 0); }     // an error is announced by its own alert
    }
  }, [result.phase, result.at, result.data, result.error, setAnnounce]);                                                             // `at` changes on every completed replay, even of the same question

  async function submit(e: React.FormEvent) {
    e.preventDefault(); setFormError("");
    const invalid = (id: string, message: string) => { setFormError(message); setTimeout(() => document.getElementById(id)?.focus(), 0); };
    if (!utc) { invalid(date ? "replay-time" : "replay-date", "Enter a valid date and time."); return; }
    if (earlier && !archiveUtc) { invalid("replay-adate", "Enter a valid date and time for the earlier archive state."); return; }
    const h = horizon.trim() === "" ? null : Number(horizon);
    if (h !== null && (!Number.isInteger(h) || h < 1 || h > 252)) { invalid("replay-horizon", "The outcome horizon must be a whole number from 1 to 252."); return; }
    if (!universe) { invalid("replay-universe", "Choose a universe."); return; }
    submitted.current = true;
    setAsked(`${utc}|${universe}|${mode}|${archiveUtc ?? ""}|${h ?? ""}|${financials}`);
    await runReplay(() => call("/replay", parseReplay, { method: "POST", body: { as_of_utc: utc, universe_id: universe, method_id: mode === "RECOMPUTE" ? "pit_core_v1" : "legacy_v1", ...(archiveUtc ? { archive_as_of: archiveUtc } : {}),
      include_financials: financials, ...(h !== null ? { outcome_horizon: h } : {}) } }), `${utc}|${universe}|${mode}|${archiveUtc}|${h}|${financials}`);
  }
  const verifySeq = useRef(0);
  async function verify(id: string) {
    const mine = ++verifySeq.current;
    setVerifyNote("Verifying…");
    try { const v = await call(`/datasets/${id}/verify`, parseVerify); if (mine !== verifySeq.current) return; setVerifyNote(v.ok ? `${id}: every partition matches its recorded hash.` : `${id}: FAILED — ${v.problems.join("; ")}.`); }
    catch (error) { if (mine === verifySeq.current) setVerifyNote(failure(error)); }
  }
  const sessions = data?.coverage.sessions;
  return <div className="min-w-0 space-y-5">
    <header className="space-y-2"><h1 className="text-2xl font-semibold">Historical replay</h1>
      <p className="break-words text-sm text-muted">Reconstruct what could have been known at a past moment, from an immutable archive. It is read-only and descriptive: it is not a backtest, a forecast or a recommendation, and it uses membership and symbols as known at the cutoff, not today’s.</p></header>

    <Section id="archive" title="What the archive holds">
      {caps.phase === "loading" || caps.phase === "idle" ? <Status>Loading the archive status…</Status> : caps.phase === "error" ? <><Status alert>{caps.error ?? FAILURE.UNAVAILABLE}</Status><button type="button" className={btn} disabled={!online} onClick={() => void loadCaps(() => call("/capabilities", parseCapabilities))}>Try again</button></> : data && <>
        <p className="break-words text-sm">State <strong>{data.state}</strong> · mode <strong>{data.mode.replaceAll("_", " ").toLowerCase()}</strong> · empirical use <strong>{data.empirical_use.startsWith("BLOCKED") ? `blocked (${data.empirical_use === "BLOCKED_NO_LICENSED_HISTORICAL_SOURCE" ? "no licensed historical source" : data.empirical_use.replaceAll("_", " ").toLowerCase()})` : "per rights"}</strong>.
          {sessions ? ` Sessions ${sessions.first} to ${sessions.last} (${sessions.count}), calendar ${sessions.calendar_basis.replaceAll("_", " ").toLowerCase()}.` : " No session calendar is archived."}</p>
        {data.datasets.length === 0 ? <Status>The archive is empty. Nothing can be replayed.</Status> :
          <div className="max-w-full overflow-x-auto rounded border border-border" role="region" aria-label="Archive datasets" tabIndex={0}><table className="w-full min-w-[640px] text-left text-sm"><caption className="p-3 text-left">{data.datasets.length} immutable dataset{data.datasets.length === 1 ? "" : "s"}. Hashes are over the canonical uncompressed content.</caption>
            <thead><tr><th scope="col" className="p-3">Kind</th><th scope="col" className="p-3">Vintage</th><th scope="col" className="p-3">Rights</th><th scope="col" className="p-3">Records</th><th scope="col" className="p-3">Integrity</th></tr></thead>
            <tbody>{data.datasets.map(d => <tr key={d.dataset_id} className="border-t border-border"><th scope="row" className="p-3 font-normal">{d.kind.replaceAll("_", " ").toLowerCase()}</th><td className="break-all p-3">{d.blocked ? "—" : d.vintage}</td><td className="p-3">{d.blocked ? "use not permitted now" : d.rights_mode === "SYNTHETIC_ONLY" ? "synthetic only" : d.rights_mode === "LICENSED" ? "licensed" : "unknown"}</td><td className="p-3">{d.blocked ? "—" : d.record_count}</td>
              <td className="p-3"><button type="button" className={btn} disabled={!online || d.blocked} aria-label={`Verify ${d.kind.replaceAll("_", " ").toLowerCase()} ${d.vintage}`} onClick={() => void verify(d.dataset_id)}>Verify</button></td></tr>)}</tbody></table></div>}
        <Live>{verifyNote}</Live>
        <ul className="list-disc space-y-1 pl-5 text-sm text-muted">{data.limitations.map((l, i) => <li key={i} className="break-words">{l}</li>)}</ul></>}
    </Section>

    <Section id="ask" title="Choose a moment" hint="The date and time are read as India Standard Time (UTC+05:30) and sent as the exact UTC instant shown.">
      <form onSubmit={submit} className="grid min-w-0 gap-4 sm:grid-cols-2" noValidate>
        <label className="flex min-w-0 flex-col gap-1 text-sm">Decision date (India)<input id="replay-date" type="date" required className={field} value={date} min={sessions?.first} max={sessions?.last} onChange={e => { setDate(e.target.value); setFormError(""); }} aria-describedby="utc-out" aria-invalid={formError.includes("date and time") && !date ? true : undefined} /></label>
        <label className="flex min-w-0 flex-col gap-1 text-sm">Time (India Standard Time)<input id="replay-time" type="time" required className={field} value={time} onChange={e => { setTime(e.target.value); setFormError(""); }} aria-describedby="utc-out" aria-invalid={formError.includes("date and time") && !time ? true : undefined} /></label>
        <p id="utc-out" className="break-all text-sm sm:col-span-2">Research cutoff: <output className="font-mono" data-testid="utc-out" aria-live="off">{utc ?? "enter a valid date and time"}</output> (UTC). Exchange sessions close 15:30 IST; data becomes available after the close.</p>
        <label className="flex min-w-0 flex-col gap-1 text-sm">Universe{universes.length > 0 ? <select id="replay-universe" className={field} value={universe} onChange={e => { setUniverse(e.target.value); setFormError(""); }} aria-describedby={formError ? "form-err" : undefined} aria-invalid={formError.includes("universe") ? true : undefined}>{universes.map(u => <option key={u} value={u}>{u}</option>)}</select> : <input className={field} value={universe} onChange={e => setUniverse(e.target.value)} maxLength={64} required />}</label>
        <fieldset className="flex min-w-0 flex-col gap-2 text-sm"><legend className="mb-1">What to replay</legend>
          <label className="flex min-h-11 items-center gap-2"><input type="radio" name="mode" checked={mode === "RECOMPUTE"} onChange={() => setMode("RECOMPUTE")} />Recompute factors as known (pit_core_v1)</label>
          <label className="flex min-h-11 items-center gap-2"><input type="radio" name="mode" checked={mode === "SAVED"} onChange={() => setMode("SAVED")} />Show the saved scan generation (legacy_v1, as stored)</label></fieldset>
        <label className="flex min-w-0 flex-col gap-1 text-sm">Realized outcome horizon, sessions (optional)<input id="replay-horizon" type="number" inputMode="numeric" min={1} max={252} className={field} value={horizon} onChange={e => setHorizon(e.target.value)} aria-describedby="outcome-help" aria-invalid={formError.includes("horizon") ? true : undefined} /></label>
        <p id="outcome-help" className="break-words text-sm text-muted">Adds a separate “realized after the decision” block. It never changes the inputs above it.</p>
        <label className="flex min-h-11 items-center gap-2 text-sm sm:col-span-2"><input type="checkbox" checked={financials} onChange={e => setFinancials(e.target.checked)} />Include financial vintages known at that time (when the archive has them)</label>
        <label className="flex min-h-11 items-center gap-2 text-sm sm:col-span-2"><input type="checkbox" checked={earlier} onChange={e => setEarlier(e.target.checked)} />Use the archive as it stood on an earlier date (what had been stored by then)</label>
        {earlier && <><label className="flex min-w-0 flex-col gap-1 text-sm">Archive date (India)<input id="replay-adate" type="date" required className={field} value={aDate} onChange={e => { setADate(e.target.value); setFormError(""); }} aria-invalid={formError.includes("earlier archive") ? true : undefined} /></label>
          <label className="flex min-w-0 flex-col gap-1 text-sm">Archive time (IST)<input type="time" required className={field} value={aTime} onChange={e => setATime(e.target.value)} /></label></>}
        <div className="sm:col-span-2"><button type="submit" className={btn} disabled={!online || result.phase === "loading" || result.refreshing === true || caps.phase !== "ready" || data?.state !== "ACTIVE"}>{result.phase === "loading" || result.refreshing ? "Reconstructing…" : "Replay this moment"}</button></div>
        {formError && <p id="form-err" role="alert" className="break-words rounded border border-warn p-3 text-sm text-warn sm:col-span-2">{formError}</p>}
        {!online && <p className="text-sm sm:col-span-2" role="status">Offline: the replay needs the server.</p>}
        {online && (caps.phase === "error" || (data && data.state !== "ACTIVE")) && <p className="text-sm sm:col-span-2" role="status">The replay is unavailable until the archive status loads and the archive is active.</p>}
      </form>
    </Section>

    {result.phase === "loading" && <Status>Reconstructing the historical state…</Status>}
    {result.phase === "error" && <Status alert>{result.error}</Status>}
    {result.phase === "ready" && result.data && <>{asked !== "" && asked !== `${utc}|${universe}|${mode}|${archiveUtc ?? ""}|${horizon.trim() === "" ? "" : Number(horizon)}|${financials}` && <Status>The choices above have changed since this result was produced. It still shows the earlier question.</Status>}<ReplayResultView result={result.data} headingRef={heading} /></>}
    <Live>{announce}</Live>
    {result.phase === "idle" && <p className="text-sm text-muted">Nothing has been replayed yet. Choose a moment above.</p>}
  </div>;
}
export { failure };
