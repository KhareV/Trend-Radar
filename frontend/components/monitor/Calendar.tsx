"use client";
import Link from "next/link";
import { useEffect, useState } from "react";
import { call, parseCatalysts, parseDigest, type Digest } from "@/lib/monitor/api";
import { Badge, Live, Section, Status, accessText, applied, btn, capLists, useLocal, useRemote, words, type Access } from "./ui";

const relationships = process.env.NEXT_PUBLIC_TR_V2_RELATIONSHIPS === "1" && process.env.NEXT_PUBLIC_TR_V2_ENABLED === "1";

export function CatalystCalendar({ listingIds, online, access, refreshToken }: { listingIds: string[]; online: boolean; access: Access; refreshToken: number }) {
  const [remote, run, clear] = useRemote<ReturnType<typeof parseCatalysts>>();
  const distinct = [...new Set(listingIds)], ids = distinct.slice(0, 50).join(",");
  useEffect(() => { if (online && access === "READY" && ids) void run(() => call(`/catalysts?listing_ids=${encodeURIComponent(ids)}`, parseCatalysts), ids); else clear(); }, [online, access, ids, refreshToken, run, clear]);
  return <Section id="catalysts" title="Catalyst calendar" hint="Dated statements from sources, not predictions. A date is shown only when a source published it before the event; nothing is inferred or invented. Sources state no time of day or timezone, so none is shown.">
    <Live>{remote.refreshing ? "Refreshing the calendar…" : ""}</Live>
    {!ids ? <p className="text-sm text-muted">Resolve at least one stock to a listing to see its dated catalysts.</p>
      : !online ? <Status>Offline: the calendar is not stored in this browser, so it cannot be shown.</Status>
      : access !== "READY" ? <Status>{accessText(access)}</Status>
      : remote.phase === "loading" ? <Status>Loading the calendar…</Status>
      : remote.phase === "error" ? <Status alert>{remote.error}</Status>
      : remote.data && <>
        {distinct.length > 50 && <Status>Showing catalysts for the first 50 of {distinct.length} listings. The rest are not looked up here.</Status>}
        {remote.data.withheld > 0 && <Status>{remote.data.withheld} dated item{remote.data.withheld === 1 ? " is" : "s are"} withheld by current rights. Their absence is not evidence that nothing is scheduled.</Status>}
        {remote.data.unresolved.length > 0 && <Status>Not looked up: {remote.data.unresolved.map(u => `${u.listing_id} (${words(u.reason)})`).join("; ")}.</Status>}
        {remote.data.catalysts.length === 0 ? <p className="text-sm">No dated catalysts are published for these stocks. That means none is known — not that none exists.</p> :
          <div role="region" aria-label="Catalyst calendar table" tabIndex={0} className="max-w-full overflow-x-auto rounded border border-border"><table className="w-full min-w-[640px] text-left text-sm"><caption className="p-3 text-left">Exchange-local dates. “Time and timezone: not stated” is the source’s silence, not a gap in this app.</caption>
            <thead><tr><th scope="col" className="p-3">Date</th><th scope="col" className="p-3">Event</th><th scope="col" className="p-3">State and confidence</th><th scope="col" className="p-3">Source</th></tr></thead>
            <tbody>{remote.data.catalysts.map(c => <tr key={c.catalyst_id} className="border-t border-border">
              <th scope="row" className="p-3 font-normal"><time dateTime={c.scheduled_date}>{c.scheduled_date}</time><span className="block text-xs text-muted">{c.lifecycle === "UPCOMING" ? `in ${c.days_until} day${c.days_until === 1 ? "" : "s"}` : "date has passed"} · time and timezone: not stated</span></th>
              <td className="p-3">{words(c.event_type)}<span className="block text-xs text-muted">{c.issuer_ids.join(", ")}{relationships && c.issuer_ids[0] ? <> · <Link className="text-accent underline" href={`/relationships?entity_id=${encodeURIComponent(`issuer:${c.issuer_ids[0]}`)}`}>relationships</Link></> : null}</span></td>
              <td className="p-3"><Badge>{words(c.state)}</Badge> <Badge>{c.date_confidence === "NOT_APPLICABLE" ? "no date" : `date ${words(c.date_confidence)}`}</Badge>{c.previous_date && <span className="block text-xs">moved from {c.previous_date}</span>}<span className="block text-xs text-muted">{words(c.state_reason)}</span></td>
              <td className="break-all p-3 text-xs">{c.source.source_id}{c.corroborating_reports > 0 ? ` · ${c.corroborating_reports} corroborating report${c.corroborating_reports === 1 ? "" : "s"}` : ""}<span className="block">available {c.available_at}</span></td></tr>)}</tbody></table></div>}</>}
  </Section>;
}

const GROUPS: [string, string[], string][] = [
  ["Verified facts from official sources", ["VERIFIED_FACT"], "Sourced, point-in-time evidence."], ["Unverified reports", ["UNVERIFIED_REPORT"], "Not confirmed by an official source."], ["Estimates and tentative dates", ["ESTIMATE"], "Labelled as estimates by their source."],
  ["Hypotheses and contested relationships", ["HYPOTHESIS", "CONTESTED"], "General scenarios or conflicting evidence — not company exposures."], ["Technical observations", ["TECHNICAL_OBSERVATION"], "Changes between two comparable published generations."],
  ["Data health", ["DATA_HEALTH"], "An input changed status; this is not a price signal."], ["Corrections and withdrawals", ["RETRACTION", "REVISION"], "Earlier evidence that was revised or withdrawn."]];

export function DigestPanel({ watchlists, online, access, refreshToken }: { watchlists: { watchlist_id: string; listing_ids: string[] }[]; online: boolean; access: Access; refreshToken: number }) {
  const { store, state, readOnly } = useLocal();
  const [remote, run, clear] = useRemote<Digest>();
  const [fallback] = useState(() => new Date(Date.now() - 7 * 86400_000).toISOString());                   // the default window, fixed for the life of the page
  const since = state.settings.last_visit ?? fallback;
  const capped = capLists(watchlists.filter(w => w.listing_ids.length > 0)), usable = capped.lists, [seen, setSeen] = useState("");
  useEffect(() => { if (online && access === "READY" && usable.length) void run(() => call("/digest", parseDigest, { method: "POST", body: { watchlists: usable, since: since.replace(/\.\d+Z$/, "Z"), include_context: true } }), `${since}|${JSON.stringify(usable)}`); else clear(); },
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [online, access, JSON.stringify(usable), since, refreshToken, run, clear]);
  const digest = remote.data;
  return <Section id="digest" title="What changed since your last visit" hint={`Showing changes available after ${state.settings.last_visit ? since : "7 days ago (you have not marked a visit yet)"}. Descriptive only: nothing here is a recommendation, forecast or probability.`}>
    {usable.length === 0 ? <p className="text-sm text-muted">No resolved stocks yet, so there is nothing to compare.</p>
      : !online ? <Status>Offline: the digest is built on the server from rights-checked evidence and is not stored in this browser.</Status>
      : access !== "READY" ? <Status>{accessText(access)}</Status>
      : remote.phase === "loading" ? <Status>Building the digest…</Status>
      : remote.phase === "error" ? <Status alert>{remote.error}</Status>
      : digest && <>
        {digest.state === "NO_CHANGES" ? <p className="text-sm">{digest.blocked.length > 0 || Object.values(digest.sections).some(s => s.state === "UNAVAILABLE") ? "Nothing could be reported — but some comparisons or sources were unavailable (see coverage below), so this is NOT a confirmation that nothing changed." : "No new, comparable changes since then. Unchanged results and repeated reports are not repeated here."}</p> :
          GROUPS.map(([title, classes, note]) => { const rows = digest.items.filter(i => classes.includes(i.evidence_class)); return rows.length === 0 ? null : <div key={title} className="space-y-2"><h3 className="font-semibold">{title} <span className="text-xs font-normal text-muted">— {note}</span></h3>
            <ul className="space-y-2">{rows.map(i => <li key={i.dedupe_key} className="min-w-0 rounded border border-border p-3 text-sm"><p className="break-words font-medium">{i.headline}{i.contested ? " — contradicting claims exist" : ""}</p>
              <p className="break-words text-xs text-muted">{i.subject} · available {i.available_at} · {Object.entries(i.source).filter(([, v]) => typeof v !== "object").map(([k, v]) => `${words(k)} ${String(v).slice(0, 28)}`).join(" · ")}</p><p className="break-words text-xs">Why it concerns you: {i.relevance}</p></li>)}</ul></div>; })}
        {capped.omitted > 0 && <Status>{capped.omitted} listing{capped.omitted === 1 ? " was" : "s were"} left out: a digest covers at most 20 watchlists and 200 distinct listings.</Status>}
        <h3 className="font-semibold">Coverage of this digest</h3>
        <ul className="grid gap-1 text-sm sm:grid-cols-2">{Object.entries(digest.sections).map(([name, s]) => <li key={name}><strong>{words(name)}:</strong> {words(s.state)}{s.reason ? ` (${words(s.reason)})` : ""}{s.withheld ? `, ${s.withheld} withheld by rights` : ""}</li>)}</ul>
        {digest.blocked.length > 0 && <details className="rounded border border-border p-3 text-sm"><summary className="min-h-11 cursor-pointer py-2">{digest.blocked.length} comparison{digest.blocked.length === 1 ? "" : "s"} could not be made</summary><ul className="space-y-1">{digest.blocked.map((b, i) => <li key={i} className="break-words">{b.subject}: {words(b.reason)} ({b.scope})</li>)}</ul><p className="mt-2 text-muted">A missing, stale, incomparable or blocked input is reported here — never presented as “no change” or as a trigger.</p></details>}
        <p className="text-xs text-muted">{digest.disclosure}</p>
        <button type="button" className={btn} disabled={readOnly} onClick={() => { const saved = applied(store.mutate(store.edit.settings({ last_visit: digest.generated_at }))); setSeen(prev => (saved.saved ? `Marked as seen up to ${digest.generated_at} (the time this digest was built).` : saved.applied ? "Marked as seen for this page only: browser storage is unavailable or full, so it is NOT saved." : "Could not mark as seen.") + (prev.endsWith("\u200b") ? "" : "\u200b")); setTimeout(() => document.getElementById("digest-h")?.focus(), 0); }}>Mark everything as seen</button>
        </>}
    <Live>{remote.refreshing ? "Refreshing the digest…" : ""}</Live><Live>{seen}</Live>
  </Section>;
}
