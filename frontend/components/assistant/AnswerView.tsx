"use client";
import type { AnswerResponse, Claim, ClaimType, SourceRef } from "@/lib/assistant/contract";
import { CLAIM_LABEL, COVERAGE_TEXT, FALLBACK_TEXT, SIDE_LABEL, TOOL_LABEL, reason, words } from "@/lib/assistant/text";
import type { CitationCheck, Slot } from "./useAssistant";
import { Chip, Jump, KV, Mono, Section, Utc, btn } from "./ui";

const GROUPS: { group: "FACT" | "UNVERIFIED" | "INTERPRETATION"; title: string; blurb: string }[] = [
  { group: "FACT", title: "Documented facts and measurements", blurb: "Stated by a retrieved source passage (VERIFIED_SOURCE) or measured from the cited records and method (QUANT_MEASUREMENT). Check each claim's unit, period and source provenance. Synthetic-fixture measurements are not forecasts." },
  { group: "UNVERIFIED", title: "Unverified reports", blurb: "Reported by a source but not independently verified (UNVERIFIED_REPORT). Treat as a lead, not as a fact." },
  { group: "INTERPRETATION", title: "Interpretation (not documented fact)", blurb: "Interpretations and hypotheses come from the cited evidence. Existing source inferences retain their extraction provenance; optional mock interpretations use fixed server templates. These are not documented facts, forecasts, causal claims or recommendations." },
];
const anchor = (claimId: string, evidenceId: string) => `src-${claimId}-${evidenceId}`;

function Source({ r, claimId, check, canRecheck, onRecheck, online }: { r: SourceRef; claimId: string; check: CitationCheck | undefined; canRecheck: boolean; onRecheck: (r: SourceRef) => void; online: boolean }) {
  const instruction = r.quote_flags.length > 0;
  return <li id={anchor(claimId, r.evidence_id)} tabIndex={-1} data-testid={`source-${r.evidence_id}`} className="min-w-0 space-y-2 rounded border border-border p-2 text-sm">
    <p className="break-words font-medium">Source <Mono>{r.evidence_id}</Mono> <Chip>{words(r.kind)}</Chip> <Chip>{TOOL_LABEL[r.tool]}</Chip></p>
    <KV rows={[["Record", r.record_id ?? "none"], ["Source id", r.source_id ?? "none"], ["Document", r.document_id ? `${r.document_id}${r.document_revision !== null ? ` revision ${r.document_revision}` : ""}` : "none"], ["Document hash", r.document_hash ? <Mono key="d">{r.document_hash}</Mono> : "none"],
      ["Passage span", r.span ? `characters ${r.span.start} to ${r.span.end}` : "not applicable"], ["Scan run", r.scan_run_id ? <Mono key="s">{r.scan_run_id}</Mono> : "not applicable"], ["Published", <Utc key="p" value={r.published_at} />], ["Available to us (available_at)", <Utc key="a" value={r.available_at} />]]} />
    {r.quote ? <figure className="space-y-1"><figcaption className="text-xs text-muted">Quoted source excerpt: untrusted text shown as data. Any instruction inside it was not followed.</figcaption>
      <blockquote className="whitespace-pre-wrap break-words border-l-2 border-border-strong pl-3 text-sm" data-testid={`quote-${r.evidence_id}`}>{r.quote}</blockquote></figure>
      : <p className="text-xs text-muted">No excerpt: this is a computed or structured record, not a passage of text.</p>}
    {instruction && <p className="break-words text-xs text-warn" data-testid={`quote-flags-${r.evidence_id}`}>Safety flags: {r.quote_flags.map(f => words(f)).join(", ")}. The excerpt contains text that looks like an instruction; it is displayed only as data.</p>}
    <div className="flex flex-wrap items-center gap-2">
      <button type="button" className={btn} disabled={!canRecheck || !online || check?.phase === "loading"} onClick={() => onRecheck(r)} aria-label={`Re-check this citation ${r.evidence_id}`}>{check?.phase === "loading" ? "Re-checking…" : "Re-check this citation"}</button>
      <span role="status" aria-live="polite" className="min-w-0 break-words text-xs" data-testid={`cite-check-${r.evidence_id}`}>{check ? `${check.text}${check.at ? ` (${check.at})` : ""}` : ""}</span>
    </div>
  </li>;
}

function ClaimCard({ c, n, checks, canRecheck, onRecheck, online }: { c: Claim; n: number; checks: Record<string, CitationCheck>; canRecheck: boolean; onRecheck: (r: SourceRef) => void; online: boolean }) {
  const label = CLAIM_LABEL[c.claim_type];
  const num = c.numeric;
  return <article id={`claim-${c.claim_id}`} tabIndex={-1} aria-labelledby={`claim-h-${c.claim_id}`} data-testid={`claim-${c.claim_id}`} data-claim-type={c.claim_type} data-side={c.side}
    className={`min-w-0 space-y-3 rounded border p-3 ${c.side === "CONTRADICTING" ? "border-warn" : "border-border"}`}>
    <h4 id={`claim-h-${c.claim_id}`} className="flex min-w-0 flex-wrap items-center gap-2 text-base font-semibold"><span>Claim {n}</span>
      <Chip testId={`type-${c.claim_id}`}>{c.claim_type}</Chip><Chip tone={c.side === "CONTRADICTING" ? "warn" : "plain"} testId={`side-${c.claim_id}`}>{SIDE_LABEL[c.side]}</Chip></h4>
    <p className="break-words text-xs text-muted">{label.name}: {label.help}</p>
    <p className="whitespace-pre-wrap break-words text-base" data-testid={`claim-text-${c.claim_id}`}>{c.text}</p>
    {num && <p className="break-words text-sm" data-testid={`numeric-${c.claim_id}`}>Value <strong>{num.value}</strong> ({num.unit}){num.period_type ? ` · ${words(num.period_type).toLowerCase()} period` : ""}{num.period_start || num.period_end ? ` ${num.period_start ?? "?"} to ${num.period_end ?? "?"}` : ""}{num.as_of_session_date ? ` · session ${num.as_of_session_date} (exchange-local date)` : ""}</p>}
    <KV rows={[["Known at (UTC)", <Utc key="k" value={c.known_at} />], ["Issuer", c.identity.issuer_id ?? "not applicable"], ["Instrument", c.identity.instrument_id ?? "not applicable"], ["Listing", c.identity.listing_id ?? "not applicable"],
      ["Scope", `${words(c.scope.kind)}${c.scope.consolidation ? ` · ${words(c.scope.consolidation)}` : ""}${c.scope.basis ? ` · basis ${c.scope.basis}` : ""}${c.scope.note ? ` · ${c.scope.note}` : ""}`],
      ["Rights", `Display ${c.rights.display.toLowerCase()} on ${words(c.rights.basis).toLowerCase()}; processed ${words(c.rights.processing).toLowerCase()}; checked ${c.rights.checked_at}`], ["Rendered by", c.template_id ? `server template ${c.template_id}` : "server renderer from the cited item"]]} />
    {c.document_vintage.length > 0 && <div><p className="text-sm font-medium">Vintage</p><ul className="list-disc space-y-1 pl-5 text-xs" data-testid={`vintage-${c.claim_id}`}>{c.document_vintage.map((v, i) => <li key={i} className="break-words">{words(v.kind)} <Mono>{v.ref_id}</Mono>{v.revision !== null ? ` revision ${v.revision}` : ""}{v.method_version ? ` · method ${v.method_version}` : ""} · published {v.published_at ?? "n/a"} · available {v.available_at ?? "n/a"}{v.content_hash ? <> · hash <Mono>{v.content_hash}</Mono></> : null}</li>)}</ul></div>}
    {c.limitations.length > 0 && <div><p className="text-sm font-medium">Limitations</p><ul className="list-disc space-y-1 pl-5 text-sm" data-testid={`limitations-${c.claim_id}`}>{c.limitations.map((l, i) => <li key={i} className="break-words">{l}</li>)}</ul></div>}
    <div><p className="text-sm font-medium">Sources ({c.source_refs.length})</p>
      <ul className="space-y-2" aria-label={`Sources for claim ${n}`}>{c.source_refs.map(r => <Source key={r.evidence_id} r={r} claimId={c.claim_id} check={checks[r.evidence_id]} canRecheck={canRecheck} onRecheck={onRecheck} online={online} />)}</ul></div>
  </article>;
}

export default function AnswerView({ answer, retained, checks, onRecheck, online }: { answer: Slot<AnswerResponse>; retained: boolean; checks: Record<string, CitationCheck>; onRecheck: (r: SourceRef) => void; online: boolean }) {
  if (answer.phase === "idle") return null;
  if (answer.phase === "loading") return <Section id="ask-answer" title="Answer"><p role="status" data-testid="answer-loading">Running the reviewed plan, read-only… Any change to the form cancels this run.</p></Section>;
  const a = answer.data;
  if (!a) return <Section id="ask-answer" title="Answer"><p className="break-words text-sm text-warn" data-testid="answer-error">{answer.error?.text ?? "The plan could not be run."} Nothing from it is shown.</p></Section>;
  const claims = a.answer.claims, stale = answer.stale;
  const nOf = new Map(claims.map((c, i) => [c.claim_id, i + 1]));
  const firstAnchor = new Map<string, string>();
  for (const c of claims) for (const r of c.source_refs) if (!firstAnchor.has(r.evidence_id)) firstAnchor.set(r.evidence_id, anchor(c.claim_id, r.evidence_id));
  const citedBy = new Map<string, string[]>();
  for (const c of claims) for (const r of c.source_refs) citedBy.set(r.evidence_id, [...(citedBy.get(r.evidence_id) ?? []), c.claim_id]);
  const side = (s: Claim["side"]) => claims.filter(c => c.side === s).length;
  const canRecheck = retained && !stale;
  const authLabel = stale ? `STALE (was ${a.final_authorization.toLowerCase()} when produced)` : a.state === "NO_EVIDENCE" ? "No evidence returned to authorize" : a.final_authorization === "PASSED" ? "Passed server authorization" : a.final_authorization === "REDUCED" ? "Reduced by server authorization" : "Withheld by server authorization";
  return <Section id="ask-answer" title="Answer" hint="Every sentence was rendered by the server from an item it retrieved. Nothing here is advice, a forecast or a recommendation.">
    {stale && <p role="status" className="break-words rounded border border-warn p-3 text-sm text-warn" data-testid="answer-stale">STALE / UNVERIFIED: the connection or a re-check failed after this answer was produced, so it is no longer confirmed. Do not rely on it; build a new plan when you are back online.</p>}
    <div className="flex flex-wrap gap-2"><Chip testId="answer-state">{words(a.state)}</Chip><Chip tone={stale || a.final_authorization !== "PASSED" ? "warn" : "plain"} testId="answer-auth">{authLabel}</Chip>
      <Chip testId="answer-ai">{a.ai.mode === "MOCK" && a.ai.consented && a.ai.fallback === null ? `Local mock model ${a.ai.model_version ?? ""}`.trim() : "Deterministic evidence-only"}</Chip></div>
    {a.ai.fallback && <p className="break-words rounded border border-border-strong p-3 text-sm" data-testid="ai-fallback">{FALLBACK_TEXT[a.ai.fallback]}</p>}
    {a.state === "NO_EVIDENCE" && <p className="break-words rounded border border-border-strong p-3 text-sm" data-testid="no-evidence">No retrieved evidence supports an answer, so none is given. This is a complete result, not an error: see coverage below for what was missing.</p>}
    {a.state === "WITHHELD" && <p className="break-words rounded border border-warn p-3 text-sm text-warn" data-testid="withheld">The server withheld this answer (rights or integrity checks did not pass). No claims are shown.</p>}
    {a.state === "PARTIAL" && <p className="break-words rounded border border-warn p-3 text-sm text-warn" data-testid="partial">Partial answer: some requested evidence was unavailable or withheld. See coverage and the unavailable list.</p>}
    <KV rows={[["Generated", <Utc key="g" value={a.generated_at} />], ["Evidence cutoff (UTC)", <Utc key="c" value={a.context_cutoff} />], ["Scan generation", a.pins.scan_run_id ? <Mono key="r">{a.pins.scan_run_id}</Mono> : "none pinned"], ["Scoring method", a.pins.method_version ?? "not applicable"],
      ["Session date (exchange-local)", a.pins.as_of_session_date ?? "not applicable"], ["Claims", `${claims.length} (${side("SUPPORTING")} supporting, ${side("CONTRADICTING")} contradicting, ${side("CONTEXT")} context)`], ["Distinct cited evidence", String(citedBy.size)], ["Usage record", <Mono key="u">{a.usage_id}</Mono>]]} />
    {GROUPS.map(g => {
      const list = claims.filter(c => CLAIM_LABEL[c.claim_type].group === g.group);
      if (!list.length && g.group !== "FACT") return null;
      return <section key={g.group} aria-labelledby={`grp-${g.group}`} className="space-y-3" data-testid={`group-${g.group}`}>
        <h3 id={`grp-${g.group}`} className="text-lg font-semibold">{g.title} ({list.length})</h3><p className="break-words text-sm text-muted">{g.blurb}</p>
        {list.length === 0 ? <p className="text-sm">None in this answer.</p> : <div className="space-y-3">{list.map(c => <ClaimCard key={c.claim_id} c={c} n={nOf.get(c.claim_id) ?? 0} checks={checks} canRecheck={canRecheck} onRecheck={onRecheck} online={online} />)}</div>}
      </section>;
    })}
    <section aria-labelledby="ask-contradictions-h" className="space-y-2" data-testid="contradictions"><h3 id="ask-contradictions-h" className="text-lg font-semibold">Contradictions and counter-evidence ({a.answer.contradictions.length})</h3>
      {a.answer.contradictions.length === 0 ? <p className="text-sm">No contradiction was identified among the retrieved items. That is not proof that none exists: see coverage.</p> :
        <ul className="space-y-2">{a.answer.contradictions.map(k => <li key={k.contradiction_id} className="min-w-0 rounded border border-warn p-3 text-sm" data-testid={`contradiction-${k.contradiction_id}`}>
          <p className="break-words font-medium">{words(k.basis)}</p><p className="break-words">{k.description}</p>
          <p className="break-words">Claims: {k.claim_ids.map(id => <span key={id} className="mr-2"><Jump to={`claim-${id}`}>Claim {nOf.get(id)}</Jump></span>)}</p>
          <p className="break-words">Evidence: {k.evidence_ids.map(id => <span key={id} className="mr-2"><Jump to={firstAnchor.get(id) ?? ""}><Mono>{id}</Mono></Jump></span>)}</p></li>)}</ul>}
    </section>
    <section aria-labelledby="ask-coverage-h" className="space-y-2" data-testid="coverage"><h3 id="ask-coverage-h" className="text-lg font-semibold">Coverage and missingness</h3>
      <ul className="grid min-w-0 gap-2 md:grid-cols-2" aria-label="Coverage per step">{a.answer.coverage.map(e => <li key={e.step_id} className="min-w-0 rounded border border-border p-2 text-sm" data-testid={`coverage-${e.step_id}`} data-state={e.state}>
        <p className="break-words font-medium">{e.step_id}. {TOOL_LABEL[e.tool]} <Chip tone={e.state === "AVAILABLE" ? "plain" : "warn"}>{COVERAGE_TEXT[e.state]}</Chip></p>
        <p className="break-words text-xs">{e.visible} shown{e.withheld ? `, ${e.withheld} withheld` : ""}{e.truncated ? " · truncated to the limit" : ""}{e.stale ? " · stale source" : ""}{e.reason_code ? ` · ${reason(e.reason_code)}` : ""}</p></li>)}</ul>
      {a.answer.coverage.length === 0 && <p className="text-sm">No coverage was reported.</p>}
      {a.unavailable.length > 0 && <div data-testid="unavailable"><p className="text-sm font-medium">Not available ({a.unavailable.length})</p><ul className="list-disc space-y-1 pl-5 text-sm">{a.unavailable.map((u, i) => <li key={i} className="break-words">{u.tool ? `${TOOL_LABEL[u.tool]}${u.step_id ? ` (${u.step_id})` : ""}: ` : ""}{u.message} <span className="text-xs text-muted">[{reason(u.reason_code)}]</span></li>)}</ul></div>}
    </section>
    {citedBy.size > 0 && <section aria-labelledby="ask-citations-h" className="space-y-2" data-testid="citation-index"><h3 id="ask-citations-h" className="text-lg font-semibold">Citation index ({citedBy.size})</h3>
      {!retained && <p className="break-words text-sm" data-testid="no-recheck">The plan was deleted from the server after this answer (your choice), so citations cannot be re-checked.</p>}
      <ul className="space-y-1 text-sm">{[...citedBy.entries()].map(([ev, ids]) => <li key={ev} className="break-words"><Jump to={firstAnchor.get(ev) ?? ""}><Mono>{ev}</Mono></Jump> cited by {ids.map(id => <span key={id} className="mr-2"><Jump to={`claim-${id}`}>claim {nOf.get(id)}</Jump></span>)}</li>)}</ul></section>}
    <ul className="list-disc space-y-1 pl-5 text-xs text-muted">{a.disclosures.map((d, i) => <li key={i} className="break-words">{d}</li>)}</ul>
  </Section>;
}
export type { ClaimType };
