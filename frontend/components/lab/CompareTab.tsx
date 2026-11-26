"use client";
import { useEffect, useState } from "react";
import { compareExperiments, listExperiments, type CompareRow, type Experiment } from "@/lib/lab/api";
import { at, fixed, paramText, plain, words } from "@/lib/lab/format";
import { Badge, Alert, Live, Note, Region, Section, Th, btn, cell, useLatest } from "./ui";
import { METRIC_FMT, intervalText } from "./Performance";
import { CLAIM_SENTENCE } from "./Overview";

function interval(r: CompareRow): string {
  const u = r.test?.uncertainty; if (!r.test) return "no result yet";
  if (r.primary_metric === "SHARPE") return intervalText(at(u ?? {}, "sharpe_interval"), fixed(2));
  return "no interval available (the comparison carries the Sharpe interval only; open the experiment for the rest)";
}
export default function CompareTab({ current, online, refreshKey }: { current: Experiment | null; online: boolean; refreshKey: number }) {
  const [list, loadList] = useLatest<Awaited<ReturnType<typeof listExperiments>>>(), [cmp, runCmp, clearCmp] = useLatest<Awaited<ReturnType<typeof compareExperiments>>>();
  const [picked, setPicked] = useState<string[]>([]);
  useEffect(() => { if (online) void loadList(s => listExperiments(s)); }, [loadList, online, refreshKey]);
  useEffect(() => { if (current && picked.length === 0) setPicked([current.experiment_id]); }, [current, picked.length]);
  const toggle = (id: string) => { clearCmp(); setPicked(p => (p.includes(id) ? p.filter(x => x !== id) : p.length >= 5 ? p : [...p, id])); };
  const rows = cmp.data?.experiments ?? [];
  const line = (label: string, f: (r: CompareRow) => React.ReactNode) => <tr key={label} className="border-t border-border"><Th scope="row">{label}</Th>{rows.map(r => <td key={r.experiment_id} className={`${cell} break-words`}>{f(r)}</td>)}</tr>;
  return <div className="min-w-0 space-y-5">
    <Section id="cmp-pick" title="Compare experiments" hint="Choose two to five. They are shown side by side, not ranked: experiments that differ in mode, universe, benchmark, convention, horizon, metric or cost assumptions measure different things.">
      {list.phase === "loading" && !list.data && <p role="status" className="text-sm">Loading experiments…</p>}
      {(list.data?.unreadable ?? 0) > 0 && <p role="status">{list.data?.unreadable} items could not be read.</p>}
      <Alert>{list.phase === "error" ? list.error?.text : ""}</Alert>
      {list.data && list.data.length === 0 && <p className="text-sm">No experiments have been registered yet.</p>}
      {list.data && list.data.length > 0 && <fieldset className="space-y-1"><legend className="mb-1 text-sm">Experiments ({picked.length} chosen, at most 5)</legend>
        {list.data.map(e => <label key={e.experiment_id} className="flex min-h-11 items-center gap-2 text-sm"><input type="checkbox" checked={picked.includes(e.experiment_id)} disabled={!picked.includes(e.experiment_id) && picked.length >= 5} onChange={() => toggle(e.experiment_id)} /><span className="min-w-0 break-words">{e.title} <span className="text-muted">({e.experiment_id.slice(0, 12)}…, family {e.family})</span></span></label>)}</fieldset>}
      <button type="button" className={btn} disabled={!online || picked.length < 2 || picked.length > 5 || cmp.phase === "loading"} onClick={() => void runCmp(s => compareExperiments(picked, s))}>{cmp.phase === "loading" ? "Comparing…" : "Compare selected"}</button>
      {picked.length < 2 && <p className="text-sm text-muted">Choose at least two experiments.</p>}
      <Alert>{cmp.phase === "error" ? cmp.error?.text : ""}</Alert>
    </Section>
    {cmp.data && <Section id="cmp-out" title="Side by side">
      <Live>{`Compared ${rows.length} experiments.`}</Live>
      <Note>{cmp.data.comparable ? "These experiments share mode, universe, benchmark, convention, horizon, metric and cost schedule." : `They differ in: ${cmp.data.differences.map(words).join(", ")}.`} {cmp.data.note}</Note>
      <ul className="list-disc pl-5 text-sm" aria-label="Differences" data-testid="differences">{cmp.data.differences.map(d => <li key={d}>{words(d)}</li>)}</ul>
      <Region label="Experiment comparison" min={Math.max(640, 200 + rows.length * 220)}><thead><tr><Th>{" "}</Th>{rows.map(r => <Th key={r.experiment_id}>{r.title}</Th>)}</tr></thead>
        <tbody>{line("State", r => words(r.state))}{line("Validity", r => r.validity ?? "not assessed")}{line("Labels", r => r.labels.map(l => <Badge key={l}>{l}</Badge>))}{line("Mode", r => words(r.mode))}{line("Primary metric", r => words(r.primary_metric))}{line("Universe", r => r.universe_id)}{line("Benchmark", r => r.benchmark_id)}
          {line("Execution convention", r => words(r.convention))}{line("Cost schedule", r => r.cost_schedule)}{line("Horizon (sessions)", r => String(r.horizon))}{line("Configurations tried", r => (r.configurations_tried === null ? "not searched yet" : String(r.configurations_tried)))}
          {line("Selected", r => (r.selected ? paramText(r.selected.params) : "none"))}{line("Held-out value", r => (r.test ? (r.test.value === null ? "undefined" : (METRIC_FMT[r.primary_metric] ?? plain)(r.test.value)) : "not evaluated"))}{line("Uncertainty", interval)}
          {line("Random draws at least as good", r => (r.test?.negative_control_p == null ? "undefined" : `reported share ${r.test.negative_control_p.toFixed(3)}`))}{line("Holm-adjusted p of the selection", r => (r.selected_holm_p === null ? "undefined" : r.selected_holm_p.toFixed(4)))}
          {line("Reality Check p (selected candidate)", r => (r.reality_check_p_for_selected === null ? "undefined" : r.reality_check_p_for_selected.toFixed(4)))}
          {line("Archive as of", r => r.archive_as_of)}{line("Initial capital", r => String(r.initial_capital))}{line("Hit rate counts", r => words(r.hit_target))}{line("Held-out window", r => (r.test_window ? r.test_window.join(" to ") : "not locked"))}
          {line("Cost assumptions", r => `brokerage ${String(r.cost_model.brokerage_bps)} bps, slippage ${String(r.cost_model.slippage_bps)} bps${r.cost_model.verified_source ? ", asserted verified" : ", unverified"}`)}
          {line("Window already used elsewhere", r => (r.prior_test_exposure.length ? `YES, not untouched: ${r.prior_test_exposure.map(e => e.experiment_id.slice(0, 12)).join(", ")}…` : "no earlier use recorded"))}{line("Experiments in the family", r => String(r.family_experiments))}</tbody></Region>
      <p className="text-sm text-muted">{CLAIM_SENTENCE}</p>
    </Section>}
  </div>;
}
