"use client";

import Link from "next/link";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { createResolver } from "@/lib/v2/resolver";
import { RIGHTS_KEY, type CompleteGeneration, type ResolverResult, type ServingItem } from "@/lib/v2/contracts";
import { noticeSuffix, qualityNotices, type EvidenceResult } from "@/lib/v2/evidence";
import { clip } from "@/lib/v2/reasons";
import { useReportProvenance } from "@/components/ProvenanceRibbon";
import EvidenceView from "@/components/v2/EvidenceView";
import PersonalStockView from "@/components/v2/PersonalStockView";
import ResearchWorkspace from "@/components/research/ResearchWorkspace";

const LABELS = {
  LIVE: "Live API · synthetic fixtures", STALE_CACHE: "Offline · verified cached generation", STATIC_SNAPSHOT: "Offline · verified static snapshot",
  PARTIAL: "Partial generation · data withheld", NO_DATA: "Data unavailable", RIGHTS_BLOCKED: "Data rights blocked",
};
// Locale-free fold: only A-Z, so no Unicode character (e.g. the Kelvin sign) can alias an ASCII ticker.
const fold = (value: string) => value.replace(/[A-Z]/g, letter => String.fromCharCode(letter.charCodeAt(0) + 32));
/** Exact listing ID first, then an ASCII-case-insensitive ticker. Any other listing sharing the text makes it ambiguous. */
export function matchAlias(items: ServingItem[], alias: string): ServingItem[] {
  const byId = items.filter(item => item.listing_id === alias);
  const target = fold(alias);
  const byTicker = items.filter(item => fold(item.ticker) === target);
  const merged = new Map([...byId, ...byTicker].map(item => [item.listing_id, item]));
  return [...merged.values()];
}

interface Shown { alias: string; result: ResolverResult; pin: string; listing: string | null; evidence: EvidenceResult | null }
const EVIDENCE_LABEL = { LIVE: "Live API · synthetic fixture", STALE_CACHE: "Offline · verified cached evidence (not current)", NO_DATA: "Evidence unavailable", RIGHTS_BLOCKED: "Data rights blocked" };
const RESEARCH_ENABLED = process.env.NEXT_PUBLIC_TR_V2_RESEARCH === "1";

export default function V2StockClient({ alias, snapshotGeneration = null }: { alias: string; snapshotGeneration?: CompleteGeneration | null }) {
  const resolver = useMemo(() => createResolver({ snapshotGeneration }), [snapshotGeneration]);
  const [shown, setShown] = useState<Shown | null>(null);
  const [busy, setBusy] = useState(false);
  const request = useRef(0), timer = useRef<number | undefined>(undefined);
  const [announcement, setAnnouncement] = useState("");
  const [researchStatus, setResearchStatus] = useState("Checking current issuer evidence and rights…");
  const researchStatusChanged = useCallback((status: string) => setResearchStatus(status), []);
  const report = useReportProvenance();
  // One persistent polite status region; clearing first makes a repeated identical message announce again.
  const say = useCallback((text: string) => { window.clearTimeout(timer.current); setAnnouncement(""); timer.current = window.setTimeout(() => setAnnouncement(text), 40); }, []);

  const blocked = useCallback((reason: string) => {
    request.current++;
    setBusy(false);
    setResearchStatus("Context blocked with the generation.");
    setShown({ alias, result: { mode: "RIGHTS_BLOCKED", generation: null, as_of: null, source_fetched_at: null, manifest_verified: false, quality_reasons: [reason], scan_run_id: null }, pin: "", listing: null, evidence: null });
  }, [alias]);
  const load = useCallback(async () => {
    const mine = ++request.current;
    setBusy(true);
    setResearchStatus("Checking current issuer evidence and rights…");
    // The previous view stays on screen (and keeps focus) until the whole new view is ready, then both are swapped at once,
    // so evidence from one generation is never shown under another generation's banner.
    try {
      const next = await resolver.resolveLeaderboard();
      if (request.current !== mine) return;
      const generation = next.generation;
      const matches = generation ? matchAlias(generation.envelope.data.items, alias) : [];
      let evidence: EvidenceResult | null = null;
      if (generation && matches.length === 1 && generation.envelope.rights_mode !== "OWNER_PERSONAL_LOCAL") {      // the owner's saved scan has no evidence source: it is shown from its own generation
        evidence = await resolver.resolveEvidence(generation, matches[0].listing_id);
        if (request.current !== mine) return;
        if (evidence.mode === "RIGHTS_BLOCKED") { blocked("Generation rights were revoked. Retry requires successful live validation."); return; }
      }
      setShown({ alias, result: next, pin: generation ? `${generation.envelope.scan_run_id}|${generation.envelope.manifest_sha256}` : "", listing: matches.length === 1 ? matches[0].listing_id : null, evidence });
    } catch (error) {
      if (request.current !== mine) return;
      setShown({ alias, result: { mode: "NO_DATA", generation: null, as_of: null, source_fetched_at: null, manifest_verified: false, quality_reasons: [error instanceof Error ? error.message : "Unexpected failure while loading"], scan_run_id: null }, pin: "", listing: null, evidence: null });
    } finally { if (request.current === mine) setBusy(false); }
  }, [alias, blocked, resolver]);
  useEffect(() => { void load(); }, [load]);
  useEffect(() => () => window.clearTimeout(timer.current), []);
  useEffect(() => {
    // The ribbon states the generation source and the evidence state separately, so a failed evidence request
    // can never be read as live evidence beneath a live leaderboard.
    if (!shown) { report(null, { label: "Evidence", text: "Checking…" }); return; }
    const g = shown.result.generation, found = g ? matchAlias(g.envelope.data.items, shown.alias) : [];
    const e = shown.evidence;
    const text = !g ? (shown.result.mode === "RIGHTS_BLOCKED" ? "Blocked — data rights" : "Not requested — no verified generation")
      : found.length !== 1 ? "Not requested — listing not resolved"
      : g.envelope.rights_mode === "OWNER_PERSONAL_LOCAL" ? "Not available for your saved scan (needs rights-cleared sources)"
      : !e ? "Unavailable"
      : e.mode === "LIVE" ? `Live · synthetic fixture${e.evidence ? noticeSuffix(qualityNotices(e.evidence.data)) : ""}`
      : e.mode === "STALE_CACHE" ? `Offline cached copy — not current${e.evidence ? noticeSuffix(qualityNotices(e.evidence.data)) : ""}`
      : `Unavailable${e.reason ? ` — ${clip(e.reason)}` : ""}`;
    report(shown.result, { label: "Evidence", text: `${busy ? `${text} · refreshing…` : text}${RESEARCH_ENABLED ? ` · Company context: ${researchStatus}` : ""}` });
  }, [report, shown, busy, researchStatus]);
  useEffect(() => {
    // A denial recorded by another tab stops this tab's cached use too. Only a real new marker counts.
    const onStorage = (event: StorageEvent) => {
      if (event.key !== RIGHTS_KEY || event.newValue == null) return;
      resolver.acknowledgeRevocation();
      blocked("Data rights were revoked in another tab; a successful live validation is required.");
    };
    window.addEventListener("storage", onStorage);
    return () => window.removeEventListener("storage", onStorage);
  }, [blocked, resolver]);

  const result = shown?.result ?? null, generation = result?.generation ?? null;
  const shownAlias = shown?.alias ?? alias;            // everything on screen belongs to the alias it was loaded for
  const matches = generation ? matchAlias(generation.envelope.data.items, shownAlias) : [];
  useEffect(() => {
    if (!shown) return;
    const r = shown.result, g = r.generation, found = g ? matchAlias(g.envelope.data.items, shown.alias) : [];
    if (!g) say(`${LABELS[r.mode]}. ${r.quality_reasons.join(" · ")}`);
    else if (found.length === 0) say(`No listing matches ${shown.alias} in this generation.`);
    else if (found.length > 1) say(`${shown.alias} matches ${found.length} listings. Choose one.`);
    else if (shown.evidence) say(`${EVIDENCE_LABEL[shown.evidence.mode]}. Evidence for ${found[0].ticker}.`);
  }, [say, shown]);
  const retry = () => { if (busy) { say("Already checking the live source."); return; } void load(); };
  const heading = <h1 className="sr-only">Stock evidence for {shownAlias}</h1>;
  return <div className="space-y-5">
    <p role="status" aria-live="polite" className="sr-only">{announcement}</p>
    <nav aria-label="Breadcrumb" className="text-sm text-muted"><Link className="inline-flex min-h-11 items-center underline" href="/">Leaderboard</Link> / <span className="font-mono">{shownAlias}</span></nav>
    {!shown ? <>{heading}<p>Checking generation…</p></> : null}
    {shown && !generation ? <>{heading}<div className="break-words rounded border border-border bg-surface p-4 text-sm">
      <p className="font-semibold">{result ? LABELS[result.mode] : ""}</p><p>{result?.quality_reasons.join(" · ")}</p>
      <button type="button" aria-disabled={busy} onClick={retry} className="mt-2 min-h-11 rounded border border-control px-4 py-2">{busy ? "Checking…" : "Retry live source"}</button>
    </div></> : null}
    {generation && matches.length === 0 ? <>{heading}<div className="rounded border border-border bg-surface p-4"><p className="font-semibold">No listing matches “{shownAlias}” in generation {result?.scan_run_id}.</p><p className="text-sm text-muted">Nothing is substituted. <Link className="inline-flex min-h-11 items-center underline" href="/">Return to the leaderboard</Link>.</p></div></> : null}
    {generation && matches.length > 1 ? <>{heading}<div className="rounded border border-border bg-surface p-4"><p className="font-semibold">“{shownAlias}” matches {matches.length} listings. Choose one:</p>
      <ul className="mt-2 space-y-1">{matches.map(item => <li key={item.listing_id}><Link className="inline-flex min-h-11 items-center text-accent underline" href={`/stock/${encodeURIComponent(item.listing_id)}`}>{item.ticker} · {item.listing_id}</Link></li>)}</ul></div></> : null}
    {generation && matches.length === 1 && generation.envelope.rights_mode === "OWNER_PERSONAL_LOCAL" ? <PersonalStockView row={matches[0]} /> : null}
    {generation && matches.length === 1 && shown?.evidence && shown.listing === matches[0].listing_id
      ? RESEARCH_ENABLED
        ? <ResearchWorkspace row={matches[0]} envelope={shown.evidence.evidence} mode={shown.evidence.mode} reason={shown.evidence.reason} generation={generation.envelope} busy={busy} onRetry={retry} onStatus={researchStatusChanged} />
        : <EvidenceView row={matches[0]} envelope={shown.evidence.evidence} mode={shown.evidence.mode} reason={shown.evidence.reason} generation={generation.envelope} busy={busy} onRetry={retry} />
      : null}
  </div>;
}
