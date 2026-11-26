"use client";
import { useCallback, useEffect, useRef, useState } from "react";
import { readHealth } from "@/lib/ops/api";
import { COMPONENTS, type HealthResponse } from "@/lib/ops/contract";

type Phase = "CHECKING" | "READY" | "DENIED" | "OFFLINE" | "UNAVAILABLE" | "INVALID";
const LABELS: Record<string, string> = { api: "API", configuration: "Configuration", publication: "Publication", snapshot: "Snapshot", source_rights: "Source rights", providers: "Providers", jobs: "Jobs", backup: "Backup", monitor: "Monitor", research: "Research", assistant: "Assistant" };
const statusText = (v: string) => v.toLowerCase().replaceAll("_", " ");
const clock = (v: string | null) => v === null ? "Unmeasured" : new Date(v).toLocaleString(undefined, { timeZone: "UTC", timeZoneName: "short", year: "numeric", month: "short", day: "numeric", hour: "2-digit", minute: "2-digit", second: "2-digit" });
const age = (v: string) => { const seconds = Math.floor((Date.now() - Date.parse(v)) / 1000); return seconds < -30 ? "server clock is ahead; freshness unknown" : seconds < 60 ? "under one minute old at display" : `${Math.floor(seconds / 60)} minutes old at display`; };
const coverage = (v: Record<string, number | string | null>) => Object.entries(v).sort(([a], [b]) => a.localeCompare(b)).map(([key, value]) => `${key.replaceAll("_", " ")}: ${value === null ? "unmeasured" : String(value)}`).join(" · ") || "Not measured";

export default function OpsClient() {
  const [phase, setPhase] = useState<Phase>("CHECKING"), [data, setData] = useState<HealthResponse | null>(null);
  const [online, setOnline] = useState(true), [busy, setBusy] = useState(false);
  const request = useRef<{ number: number; controller: AbortController | null }>({ number: 0, controller: null });
  const refresh = useCallback(async () => {
    request.current.controller?.abort();
    const number = ++request.current.number;
    const controller = new AbortController(); request.current.controller = controller;
    setData(null); setPhase("CHECKING"); setBusy(true);
    if (!navigator.onLine) { setPhase("OFFLINE"); setBusy(false); return; }
    const timeout = window.setTimeout(() => controller.abort(), 12_000);
    try {
      const result = await readHealth(controller.signal);
      if (number !== request.current.number) return;
      setData(result); setPhase("READY");
    } catch (error) {
      if (number !== request.current.number) return;
      const code = error instanceof Error ? error.message : "UNAVAILABLE";
      setPhase(!navigator.onLine ? "OFFLINE" : code === "DENIED" ? "DENIED" : code === "INVALID_OPS_HEALTH" ? "INVALID" : "UNAVAILABLE");
    } finally {
      window.clearTimeout(timeout);
      if (number === request.current.number) { setBusy(false); request.current.controller = null; }
    }
  }, []);
  useEffect(() => {
    const offline = () => { request.current.controller?.abort(); ++request.current.number; setData(null); setPhase("OFFLINE"); setBusy(false); setOnline(false); };
    const back = () => { setOnline(true); void refresh(); };
    const visibility = () => { if (document.visibilityState === "hidden") { request.current.controller?.abort(); ++request.current.number; setData(null); setPhase("CHECKING"); setBusy(false); } else void refresh(); };
    setOnline(navigator.onLine); void refresh();
    window.addEventListener("offline", offline); window.addEventListener("online", back);
    document.addEventListener("visibilitychange", visibility);
    const requestRef = request;
    return () => { window.removeEventListener("offline", offline); window.removeEventListener("online", back); document.removeEventListener("visibilitychange", visibility); requestRef.current.controller?.abort(); ++requestRef.current.number; };
  }, [refresh]);
  const message = phase === "CHECKING" ? "Checking current local health. Earlier results are withdrawn." : phase === "READY" ? "Current local fixture health received." : phase === "DENIED" ? "Access denied. Current health is unknown." : phase === "OFFLINE" ? "Offline. Current health is unknown." : phase === "INVALID" ? "Health response was invalid. Current health is unknown." : "Health service unavailable. Current health is unknown.";
  return <div className="mx-auto max-w-6xl min-w-0 space-y-6 px-1 pb-12">
    <header className="space-y-3">
      <h1 className="text-2xl font-semibold">Local operations</h1>
      <p className="max-w-3xl text-sm text-muted">Read-only status of a disposable synthetic fixture. This is local infrastructure health, not evidence of predictive validity, a production authorization, or a public identity service.</p>
      <p className="text-sm font-medium">Production authorization: blocked. Authentication: fixture capability only; no production identity. No real providers, scans, notifications or restore actions are available here.</p>
      <button type="button" disabled={busy || !online} onClick={() => void refresh()} className="min-h-11 rounded border border-border bg-surface px-4 py-2 text-sm font-semibold focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent disabled:opacity-50">Refresh health</button>
      <p role="status" aria-live="polite" aria-atomic="true" data-testid="ops-live" className="text-sm font-medium">{message}</p>
    </header>
    {data && <section aria-labelledby="ops-snapshot-heading" className="space-y-4">
      <div className="rounded border border-border bg-surface p-4"><h2 id="ops-snapshot-heading" className="text-lg font-semibold">Current fixture check</h2>
        <p className="text-sm">Measured: <time dateTime={data.measured_at}>{clock(data.measured_at)}</time> ({age(data.measured_at)}). Results describe only this check; there is no automatic polling or stored copy.</p>
      </div>
      <ul className="grid gap-3 md:grid-cols-2 xl:grid-cols-3" aria-label="Operational components">{COMPONENTS.map(name => {
        const item = data.components.find(c => c.component === name);
        return <li key={name} data-testid={`ops-${name}`} className="min-w-0 space-y-2 rounded border border-border bg-surface p-4">
          <h3 className="text-base font-semibold">{LABELS[name]}</h3>
          {!item ? <p className="text-sm font-semibold">Unknown — not reported</p> : <>
            <p className="text-sm font-semibold">{statusText(item.status)} · {statusText(item.alert_level)} alert</p>
            <dl className="space-y-1 break-words text-sm"><div><dt className="inline font-medium">Reason: </dt><dd className="inline">{statusText(item.reason)}</dd></div>
              <div><dt className="inline font-medium">Last success: </dt><dd className="inline">{clock(item.last_success)}</dd></div>
              <div><dt className="inline font-medium">Observed latency: </dt><dd className="inline">{item.latency === null ? "Unmeasured" : `${item.latency} ms`}</dd></div>
              <div><dt className="inline font-medium">Coverage: </dt><dd className="inline">{coverage(item.coverage)}</dd></div>
              <div><dt className="inline font-medium">Rights: </dt><dd className="inline">{statusText(item.rights_mode)}</dd></div></dl>
          </>}
        </li>;
      })}</ul>
      <section aria-labelledby="ops-limits-heading" className="rounded border border-border bg-surface p-4"><h2 id="ops-limits-heading" className="text-lg font-semibold">Local controls and optional modules</h2>
        <p className="text-sm">Limits are fixture controls, not production budgets. Optional modules can be off while the core serves.</p>
        <ul className="mt-2 list-inside list-disc break-words text-sm">{Object.entries(data.limits).sort(([a], [b]) => a.localeCompare(b)).map(([k, v]) => <li key={k}>{k.replaceAll("_", " ")}: {v}</li>)}
          {Object.entries(data.optional_components).sort(([a], [b]) => a.localeCompare(b)).map(([k, v]) => <li key={k}>{k.replaceAll("_", " ")}: {statusText(v)}</li>)}</ul>
      </section>
    </section>}
  </div>;
}
