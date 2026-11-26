"use client";
import { useEffect, useMemo, useState } from "react";
import { call, parseCapabilities } from "@/lib/monitor/api";
import { createResolver } from "@/lib/v2/resolver";
import Alerts from "./Alerts";
import { CatalystCalendar, DigestPanel } from "./Calendar";
import Lists, { type Row } from "./Lists";
import Notifications from "./Notifications";
import Rules from "./Rules";
import Theses from "./Theses";
import { Live, Status, failureText, useLocal, useRemote, type Access } from "./ui";

const SECTIONS = [["lists", "Watchlists"], ["theses", "Theses"], ["rules", "Rules"], ["alerts", "Alerts"], ["catalysts", "Catalysts"], ["digest", "What changed"], ["notifications", "Notifications"]] as const;

export default function MonitorClient() {
  const { store, state, readOnly } = useLocal();
  const [selected, setSelected] = useState(""), [online, setOnline] = useState(true), [rows, setRows] = useState<Row[]>([]), [method, setMethod] = useState<{ method_id: string | null; scan_run_id: string | null }>({ method_id: null, scan_run_id: null });
  const [generation, setGeneration] = useState<"LOADING" | "READY" | "UNAVAILABLE">("LOADING"), [token, setToken] = useState(0), [consentNote, setConsentNote] = useState(""), [caps, loadCaps] = useRemote<ReturnType<typeof parseCapabilities>>();
  useEffect(() => {
    const update = () => setOnline(navigator.onLine);
    update(); window.addEventListener("online", update); window.addEventListener("offline", update);
    return () => { window.removeEventListener("online", update); window.removeEventListener("offline", update); };
  }, []);
  useEffect(() => {
    let active = true;
    createResolver().resolveLeaderboard().then(result => {
      if (!active) return;
      const generationData = result.generation;
      if (!generationData || result.mode === "RIGHTS_BLOCKED") { setGeneration("UNAVAILABLE"); setRows([]); return; }
      setRows(generationData.envelope.data.items.map(i => ({ listing_id: i.listing_id, ticker: i.ticker })));
      setMethod({ method_id: generationData.envelope.method_version, scan_run_id: generationData.envelope.scan_run_id });
      setGeneration("READY");
    }, () => { if (active) setGeneration("UNAVAILABLE"); });
    return () => { active = false; };
  }, []);
  useEffect(() => { if (online) void loadCaps(() => call("/capabilities", parseCapabilities)); }, [online, loadCaps]);
  const list = state.lists[selected] ? selected : state.default_list;
  const capsActive = caps.phase === "ready" && caps.data?.state === "ACTIVE";
  const consent = state.settings.evaluator_consent;
  const access: Access = caps.phase === "idle" || caps.phase === "loading" ? "CHECKING" : !capsActive ? "UNAVAILABLE" : !consent ? "NEEDS_CONSENT" : "READY";
  const resolvedListings = useMemo(() => Object.values(state.lists).flatMap(l => l.entries.filter(e => e.listing_id).map(e => e.listing_id!)), [state.lists]);
  const submitted = useMemo(() => Object.values(state.lists).map(l => ({ watchlist_id: l.id, listing_ids: l.entries.filter(e => e.listing_id).map(e => e.listing_id!) })), [state.lists]);
  return <div className="min-w-0 space-y-5">
    <header className="space-y-2"><h1 className="text-2xl font-semibold">Monitor</h1>
      <p className="break-words text-sm text-muted">Watch stocks, write down why, and be told when published evidence genuinely changes. Your lists and notes stay in this browser; there is no account. This is a descriptive research aid — not advice, a forecast or a recommendation. Synthetic fixture data only.</p>
      {generation === "UNAVAILABLE" && <Status>No published generation could be read, so tickers cannot be matched to listings now. Your lists are unaffected.</Status>}
      {caps.phase === "error" && <Status>{caps.error}</Status>}
      {caps.phase === "ready" && caps.data?.state !== "ACTIVE" && <Status>The monitoring service is {caps.data?.state === "DISABLED" ? "switched off" : "not initialised"} on this server. Local lists, theses and rules still work; they cannot be evaluated.</Status>}
    </header>
    <div className="space-y-2 rounded border border-border bg-surface p-4"><h2 className="text-base font-semibold">Server features</h2>
      <p className="break-words text-sm text-muted">Alerts, the catalyst calendar, the digest and notifications are computed on the server. Until you agree, <strong>nothing is sent</strong> except an anonymous status check. Once you agree, the server receives a random workspace key, your <strong>listing identifiers</strong> and <strong>rule parameters</strong> — never notes, thesis text, watchlist names or tags.</p>
      <label className="flex min-h-11 items-start gap-2 text-sm"><input type="checkbox" className="mt-1" checked={consent} disabled={readOnly} onChange={e => { store.mutate(store.edit.settings({ evaluator_consent: e.target.checked })); setConsentNote(e.target.checked ? "Server features are ON for this browser. You can switch them off at any time with this box." : "Server features are OFF: nothing more will be sent. The server may still hold your workspace key, rule parameters, alerts and delivery history until you use “Delete my monitoring data” or “Withdraw every notification consent” under Notifications; both work while server features are off."); }} />I agree to send listing identifiers and rule parameters to this server for evaluation.</label>
      <p className="break-words text-sm font-medium" data-testid="consent-state">Server features are {consent ? "ON" : "OFF"} in this browser.</p><Live>{consentNote}</Live></div>
    <nav aria-label="Monitor sections"><ul className="flex flex-wrap gap-2">{SECTIONS.map(([id, label]) => <li key={id}><a className="inline-flex min-h-11 items-center rounded border border-border px-3 text-sm underline" href={`#${id}`}>{label}</a></li>)}</ul></nav>
    <Lists rows={rows} identities={generation} selected={list} onSelect={setSelected} online={online} />
    <Theses selected={list} method={method} />
    <Rules selected={list} online={online} keyValue={state.workspace_key} access={access} onEvaluated={() => setToken(t => t + 1)} />
    <Alerts keyValue={state.workspace_key} online={online} access={access} refreshToken={token} />
    <CatalystCalendar listingIds={resolvedListings} online={online} access={access} refreshToken={token} />
    <DigestPanel watchlists={submitted} online={online} access={access} refreshToken={token} />
    <Notifications keyValue={state.workspace_key} online={online} access={access} refreshToken={token} />
  </div>;
}
export { failureText };
