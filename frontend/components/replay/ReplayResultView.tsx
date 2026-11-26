"use client";
import { Badge, Section, Status, card, words } from "@/components/monitor/ui";
import { FACTORS, type FactorValue, type Json, type ReplayResult, type Validity } from "@/lib/replay/api";

export const VALIDITY_TEXT: Record<Validity, string> = {
  VALID_PIT_REPLAY: "A point-in-time reconstruction from licensed inputs. The calendar basis and the inactive-listing coverage are declared by the data supplier and not verified here. It is not a validation of any method and not a forecast.",
  SYNTHETIC_FIXTURE_ONLY: "Synthetic or approximate inputs. This shows how the replay works; it says nothing about any real market and cannot support an empirical claim.",
  PARTIAL: "Something could not be fully reconstructed (see the gaps and the states). What is shown is shown as known; a missing value is never replaced by a neutral one. Inputs may also be synthetic: see the datasets under provenance.",
  UNREPRODUCIBLE: "A required historical vintage is missing, so nothing is shown. The replay does not approximate it from today’s data.",
  RIGHTS_BLOCKED: "The right to use this historical data is not in force, so nothing is shown.",
  ARCHIVE_CORRUPT: "An archive dataset failed its integrity check, so nothing is shown.",
};
const FACTOR_LABEL: Record<string, string> = { rs_raw: "Relative strength", momentum_12_1: "Momentum 12−1", high_proximity: "Closeness to 252-session high", excess_return_63: "63-session excess return vs benchmark" };
const fmt = (v: number | null | undefined, digits = 4) => (v === null || v === undefined ? "—" : Number.isInteger(v) ? String(v) : Number(v.toFixed(digits)).toString());
const asText = (v: Json | undefined): string => (v === null || v === undefined ? "—" : typeof v === "object" ? JSON.stringify(v) : String(v));
const tableWrap = "max-w-full overflow-x-auto rounded border border-border";

function FactorCell({ f }: { f: FactorValue | undefined }) {
  if (!f) return <span>—</span>;
  return f.state === "VALID" ? <span className="font-mono">{fmt(f.value)}</span> : <span><Badge>{words(f.state)}</Badge>{f.reason && <span className="block break-words text-xs text-muted">{f.reason}</span>}</span>;
}

export default function ReplayResultView({ result, headingRef }: { result: ReplayResult; headingRef: React.RefObject<HTMLHeadingElement | null> }) {
  const r = result, blocked = r.validity === "UNREPRODUCIBLE" || r.validity === "RIGHTS_BLOCKED" || r.validity === "ARCHIVE_CORRUPT";
  const survivor = r.survivorship as { warnings?: string[]; members_later_delisted?: { label: string; count: number; listing_ids: string[]; note: string } } | null;
  const saved = r.saved as Record<string, Json> | null, outcome = r.outcome as Record<string, Json> | null, fin = r.financials as Record<string, Json> | null;
  const savedItems = (saved?.items ?? []) as { [k: string]: Json }[];
  const outcomeItems = (outcome?.items ?? []) as { [k: string]: Json }[];
  const clocks = r.clocks ?? {}, prov = r.provenance as { datasets?: { dataset_id: string; kind: string; vintage: string; content_hash: string; rights_mode: string }[]; manifest_hash?: string; result_hash?: string };
  return <div className="space-y-5">
    <section aria-labelledby="result-h" className={card}>
      <h2 id="result-h" ref={headingRef} tabIndex={-1} className="text-xl font-semibold">Replay result</h2>
      <p className="flex flex-wrap items-center gap-2" data-testid="validity"><Badge>{words(r.validity)}</Badge><span className="font-medium">{r.empirical_use.startsWith("BLOCKED") ? "Empirical use: blocked" : "Empirical use: permitted by rights, not validated"}</span></p>
      <p className="break-words text-sm">{VALIDITY_TEXT[r.validity]}</p>
      <p className="break-words text-sm text-muted">No survivorship-bias-free, empirically validated or forecasting claim is made by this replay.</p>
      <p className="break-words text-sm" data-testid="asked">Asked for: cutoff <span className="font-mono">{r.as_of_utc}</span> · archive as it stood <span className="font-mono">{r.archive_as_of}</span> · universe {r.universe_id} · {r.method_id === "legacy_v1" ? "saved generation (legacy_v1)" : "recomputed factors"}</p>
      {r.gaps.length > 0 && <div role="group" aria-label="Gaps"><h3 className="font-semibold">{blocked ? "Why nothing could be reconstructed" : "Gaps in this reconstruction"}</h3><ul className="list-disc space-y-1 pl-5 text-sm">{r.gaps.map((g, i) => <li key={i}>{words(g.kind)}: {words(g.reason)}</li>)}</ul></div>}
    </section>

    {!blocked && <Section id="clocks" title="Five clocks" hint="Valid time, publication, first-known, archive and research cutoff are kept apart. Only information available by the cutoff feeds an input.">
      <div className={tableWrap} role="region" aria-label="Clocks" tabIndex={0}><table className="w-full min-w-[420px] text-left text-sm"><caption className="p-3 text-left">The instants this replay used.</caption><thead><tr><th scope="col" className="p-3">Clock</th><th scope="col" className="p-3">Value</th></tr></thead>
        <tbody>
          <tr className="border-t border-border"><th scope="row" className="p-3 font-normal">Research cutoff (UTC)</th><td className="break-all p-3 font-mono">{r.as_of_utc}</td></tr>
          <tr className="border-t border-border"><th scope="row" className="p-3 font-normal">Decision session (exchange-local date)</th><td className="p-3 font-mono">{r.decision_session ?? "—"}</td></tr>
          <tr className="border-t border-border"><th scope="row" className="p-3 font-normal">That session closed (UTC)</th><td className="break-all p-3 font-mono">{asText(clocks.decision_session_close_utc)}</td></tr>
          <tr className="border-t border-border"><th scope="row" className="p-3 font-normal">Archive as it stood on (UTC)</th><td className="break-all p-3 font-mono">{r.archive_as_of}</td></tr>
          <tr className="border-t border-border"><th scope="row" className="p-3 font-normal">Calendar basis</th><td className="p-3">{asText(clocks.calendar_basis)}{clocks.calendar_basis !== "REAL_EXCHANGE_CALENDAR" ? " — holidays are not verified" : ""}</td></tr>
        </tbody></table></div>
    </Section>}

    {r.universe && <Section id="universe" title="Universe at that time" hint="Members known by the cutoff and effective on the decision session — not today’s survivors and not today’s tickers.">
      <div className={tableWrap} role="region" aria-label="Universe members" tabIndex={0}><table className="w-full min-w-[560px] text-left text-sm"><caption className="p-3 text-left">{r.universe.listings.length} listing{r.universe.listings.length === 1 ? "" : "s"} · {r.universe.excluded.length} excluded · state {words(r.universe.state)}</caption>
        <thead><tr><th scope="col" className="p-3">Listing</th><th scope="col" className="p-3">Symbol then</th><th scope="col" className="p-3">Identity</th><th scope="col" className="p-3">Member since</th><th scope="col" className="p-3">Known at (UTC)</th></tr></thead>
        <tbody>{r.universe.listings.map(m => <tr key={m.listing_id} className="border-t border-border"><th scope="row" className="break-all p-3 font-normal font-mono">{m.listing_id}</th><td className="p-3">{m.symbol_at_session ?? <Badge>{words(m.symbol_state)}</Badge>}</td>
          <td className="p-3">{words(m.identity_state)}</td><td className="p-3 font-mono">{m.member_since}</td><td className="break-all p-3 font-mono text-xs">{m.known_at}</td></tr>)}</tbody></table></div>
      {r.universe.listings.length === 0 && <Status>No listing was a known member on that session{r.universe.state === "UNIVERSE_NOT_KNOWN_AT_AS_OF" ? " — the universe itself was not yet known." : "."}</Status>}
      {r.universe.excluded.length > 0 && <details className="rounded border border-border p-3 text-sm"><summary className="min-h-11 cursor-pointer py-2">{r.universe.excluded.length} listing{r.universe.excluded.length === 1 ? "" : "s"} not members at that time, and why</summary><ul className="space-y-1">{r.universe.excluded.map((e, i) => <li key={i} className="break-all"><span className="font-mono">{e.listing_id}</span>: {words(e.reason)}</li>)}</ul></details>}
    </Section>}

    {r.records.length > 0 && <Section id="factors" title="Factor inputs and ranks" hint={`Recomputed (${r.factor_set ?? "pit_core_v1"}) from RAW bars known by the cutoff, adjusted only for splits and bonuses known by then. A factor that cannot be computed shows its state, never a neutral number.`}>
      <div className={tableWrap} role="region" aria-label="Factor table" tabIndex={0}><table className="w-full min-w-[820px] text-left text-sm"><caption className="p-3 text-left">Ranked among members with a complete history (a selection effect: recent listings and short histories are left out). Cohort sizes, of {r.records.length} members: {Object.entries(r.cohorts).map(([k, c]) => `${FACTOR_LABEL[k] ?? k} ${c.cohort_size} (${words(c.state)})`).join(" · ")}</caption>
        <thead><tr><th scope="col" className="p-3">Listing</th>{FACTORS.map(f => <th key={f} scope="col" className="p-3">{FACTOR_LABEL[f]}</th>)}<th scope="col" className="p-3">Rank by relative strength</th></tr></thead>
        <tbody>{r.records.map(rec => <tr key={rec.listing_id} className="border-t border-border"><th scope="row" className="break-all p-3 font-normal"><span className="font-mono">{rec.listing_id}</span><span className="block text-xs text-muted">{rec.symbol_at_session ?? "no symbol"} · {rec.sessions_since_listing} sessions listed</span></th>
          {FACTORS.map(f => <td key={f} className="p-3"><FactorCell f={rec.factors[f]} /></td>)}
          <td className="p-3">{rec.ranks.rs_raw ? <>#{fmt(rec.ranks.rs_raw.rank, 2)} of {r.cohorts.rs_raw?.cohort_size}{rec.ranks.rs_raw.percentile !== null ? <span className="block text-xs text-muted">percentile {fmt(rec.ranks.rs_raw.percentile, 1)} of 100</span> : <span className="block text-xs text-muted">no percentile: cohort too small</span>}</> : <span className="text-muted">not ranked</span>}</td></tr>)}</tbody></table></div>
      {r.benchmark && <p className="break-words text-sm">Benchmark {asText(r.benchmark.benchmark_id)}: {words(String(r.benchmark.state))}{Array.isArray(r.benchmark.missing_sessions) && r.benchmark.missing_sessions.length > 0 ? ` · ${r.benchmark.missing_sessions.length} session(s) missing in the window` : ""}.</p>}
    </Section>}

    {saved && <Section id="saved" title="Saved scan generation" hint="Replayed exactly as it was stored, with the method and price basis it carried. It is not recomputed, because its price vintage cannot be reconstructed as known.">
      {saved.state === "NO_SAVED_GENERATION_AT_AS_OF" ? <Status>No generation of that method had been published by the cutoff.</Status> : <>
        <p className="break-words text-sm">Run <span className="font-mono">{asText(saved.scan_run_id).slice(0, 12)}…</span> · session {asText(saved.session_date)} · published {asText(saved.published_at)} · price basis {asText(saved.price_basis)} · {words(String(saved.state))}</p>
        <div className={tableWrap} role="region" aria-label="Saved observations" tabIndex={0}><table className="w-full min-w-[520px] text-left text-sm"><caption className="p-3 text-left">{savedItems.length} stored observation{savedItems.length === 1 ? "" : "s"}</caption>
          <thead><tr><th scope="col" className="p-3">Listing</th><th scope="col" className="p-3">Composite</th><th scope="col" className="p-3">RS rank</th><th scope="col" className="p-3">Last price</th></tr></thead>
          <tbody>{savedItems.map(i => <tr key={asText(i.listing_id)} className="border-t border-border"><th scope="row" className="break-all p-3 font-normal font-mono">{asText(i.listing_id)}</th><td className="p-3">{asText(i.composite_score)}</td><td className="p-3">{asText(i.rs_rank)}</td><td className="p-3">{asText(i.last_price)}</td></tr>)}</tbody></table></div></>}
    </Section>}

    {fin && <Section id="financials" title="Financial vintages as known" hint="The latest revision of each period with an availability instant at or before the cutoff. A later restatement is not visible.">
      {fin.state === "UNAVAILABLE" ? <Status>No financial vintage dataset exists in the archive ({words(String(fin.reason))}). This is not the same as “no facts”.</Status>
        : fin.state === "NO_FACTS_KNOWN_AT_AS_OF" ? <Status>No fact had been published by then.</Status>
        : fin.state === "AMBIGUOUS_FACTS" ? <Status>Conflicting statements were available at the same instant for the same period, so no value is shown for it.</Status>
        : <ul className="space-y-2 text-sm">{((fin.issuers ?? []) as { [k: string]: Json }[]).map(i => <li key={asText(i.issuer_id)} className="rounded border border-border p-3"><span className="font-mono">{asText(i.issuer_id)}</span>{((i.facts ?? []) as { [k: string]: Json }[]).map((f, n) => <p key={n} className="break-words">{asText(f.concept)} {asText(f.period_end)}: {asText(f.value)} {asText(f.unit)} · revision {asText(f.revision_no)} · available {asText(f.available_at)}</p>)}</li>)}</ul>}
    </Section>}

    {outcome && <Section id="outcome" title="Realized after the decision" hint="A label measured later with information that did not exist at the cutoff. It is never an input, not a forecast and not a strategy result.">
      {outcome.state !== "AVAILABLE" ? <Status>{outcome.state === "HORIZON_NOT_REACHED_IN_ARCHIVE" ? `The archive does not reach ${asText(outcome.horizon_sessions)} closed sessions past the decision, so no outcome is shown.` : `No outcome is shown (${words(String(outcome.state))}).`}</Status> : <>
        <p className="break-words text-sm">{asText(outcome.horizon_sessions)} sessions: {asText(outcome.decision_session)} → {asText(outcome.end_session)} · {words(String(outcome.method))}</p>
        <div className={tableWrap} role="region" aria-label="Realized outcomes" tabIndex={0}><table className="w-full min-w-[480px] text-left text-sm"><caption className="p-3 text-left">Price change over the horizon. A listing that stopped trading has no value, not a zero.</caption>
          <thead><tr><th scope="col" className="p-3">Listing</th><th scope="col" className="p-3">State</th><th scope="col" className="p-3">Price change</th></tr></thead>
          <tbody>{outcomeItems.map(i => <tr key={asText(i.listing_id)} className="border-t border-border"><th scope="row" className="break-all p-3 font-normal font-mono">{asText(i.listing_id)}</th><td className="p-3">{words(String(i.state))}</td><td className="p-3 font-mono">{typeof i.price_change === "number" ? `${(i.price_change * 100).toFixed(2)}%` : "—"}</td></tr>)}</tbody></table></div></>}
    </Section>}

    <Section id="provenance" title="Survivorship, limits and provenance">
      <ul className="list-disc space-y-1 pl-5 text-sm">{(survivor?.warnings ?? []).map(w => <li key={w}>{words(w)}</li>)}</ul>
      {survivor?.members_later_delisted && survivor.members_later_delisted.count > 0 && <p className="break-words text-sm"><strong>{survivor.members_later_delisted.count}</strong> member{survivor.members_later_delisted.count === 1 ? " was" : "s were"} delisted after this date ({survivor.members_later_delisted.label.toLowerCase().replaceAll("_", " ")}): kept in the universe, never an input.</p>}
      <ul className="list-disc space-y-1 pl-5 text-sm text-muted">{r.limitations.map((l, i) => <li key={i} className="break-words">{l}</li>)}</ul>
      <details className="rounded border border-border p-3 text-sm"><summary className="min-h-11 cursor-pointer py-2">Datasets and hashes behind this replay</summary>
        {r.validity === "RIGHTS_BLOCKED" ? <p>Dataset identifiers, vintages and hashes are not shown while the right to use them is not in force.</p> : <>
          <p className="break-all">Reproducibility manifest <span className="font-mono">{prov.manifest_hash}</span></p>
          <ul className="space-y-1">{(prov.datasets ?? []).map(d => <li key={d.dataset_id} className="break-all"><span className="font-mono">{d.dataset_id}</span> · {words(d.kind)} · {d.rights_mode === "SYNTHETIC_ONLY" ? "synthetic only" : "licensed"} · {d.vintage} · <span className="font-mono text-xs">{d.content_hash.slice(0, 16)}…</span></li>)}</ul></>}</details>
    </Section>
  </div>;
}
