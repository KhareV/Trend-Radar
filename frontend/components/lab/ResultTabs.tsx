"use client";
import { useMemo, useRef, useState } from "react";
import type { Experiment, Report } from "@/lib/lab/api";
import CompareTab from "./CompareTab";
import ExportTab from "./ExportTab";
import { Manifests } from "./Manifests";
import { Overview, SyntheticBanner } from "./Overview";
import { Factor, FailedNote, Performance } from "./Performance";
import { Trades } from "./Trades";
import { WalkForward } from "./WalkForward";
import { Note, SelectField } from "./ui";

interface Win { key: string; label: string; report: Report }
export function windows(e: Experiment): Win[] {
  if (e.results_withheld) return [];
  return [...(e.test ? [{ key: "TEST", label: "Held-out test (single use)", report: e.test }] : []), ...Object.entries(e.selection?.fold_details ?? {}).map(([k, r]) => ({ key: k, label: `Validation fold ${k} (search window)`, report: r }))];
}

export default function ResultTabs({ exp, online, refreshKey }: { exp: Experiment; online: boolean; refreshKey: number }) {
  const sim = exp.spec.mode === "PAPER_SIMULATION";
  const tabs = useMemo(() => [{ id: "overview", label: "Overview" }, { id: "manifests", label: "Manifests" }, sim ? { id: "performance", label: "Performance" } : { id: "factor", label: "Factor outcomes" },
    ...(sim ? [{ id: "trades", label: "Trades" }] : []), { id: "walkforward", label: "Walk-forward" }, { id: "compare", label: "Compare" }, { id: "export", label: "Export" }], [sim]);
  const [active, setActive] = useState("overview"), [win, setWin] = useState("TEST"), refs = useRef<Record<string, HTMLButtonElement | null>>({});
  const wins = windows(exp), cur = wins.find(w => w.key === win) ?? wins[0];
  const current = tabs.some(t => t.id === active) ? active : "overview";
  function key(e: React.KeyboardEvent) {
    const i = tabs.findIndex(t => t.id === current); let n = -1;
    if (e.key === "ArrowRight") n = (i + 1) % tabs.length; else if (e.key === "ArrowLeft") n = (i - 1 + tabs.length) % tabs.length; else if (e.key === "Home") n = 0; else if (e.key === "End") n = tabs.length - 1;
    if (n >= 0) { e.preventDefault(); setActive(tabs[n].id); refs.current[tabs[n].id]?.focus(); }
  }
  const needsWin = ["performance", "factor", "trades"].includes(current);
  const picker = needsWin && wins.length > 0 && <SelectField id="lab-window" label="Window shown" value={cur?.key ?? ""} onChange={setWin} options={wins.map(w => ({ value: w.key, label: w.label }))} hint={cur?.key === "TEST" ? "The single-use held-out window." : "A validation window used during the search; not an unbiased estimate."} className="max-w-md" />;
  return <div className="min-w-0 space-y-4">
    <SyntheticBanner labels={exp.labels} />
    <div role="tablist" aria-label="Experiment views" onKeyDown={key} className="flex max-w-full gap-1 overflow-x-auto border-b border-border">
      {tabs.map(t => <button key={t.id} ref={el => { refs.current[t.id] = el; }} type="button" role="tab" id={`tab-${t.id}`} aria-selected={current === t.id} aria-controls={`panel-${t.id}`} tabIndex={current === t.id ? 0 : -1} onClick={() => setActive(t.id)}
        className={`inline-flex min-h-11 shrink-0 items-center rounded-t px-3 text-sm focus-visible:outline focus-visible:outline-2 focus-visible:outline-accent ${current === t.id ? "border-b-2 border-accent text-text" : "text-text-dim hover:text-text"}`}>{t.label}</button>)}
    </div>
    {tabs.map(t => <div key={t.id} role="tabpanel" id={`panel-${t.id}`} aria-labelledby={`tab-${t.id}`} hidden={current !== t.id} className="min-w-0 space-y-4">
      {current === t.id && (t.id === "overview" ? <Overview exp={exp} /> : t.id === "manifests" ? <Manifests exp={exp} online={online} /> : t.id === "walkforward" ? <WalkForward key={`${exp.experiment_id}:${exp.trials_recorded}:${exp.validity?.status}`} exp={exp} online={online} /> : t.id === "compare" ? <CompareTab current={exp} online={online} refreshKey={refreshKey} /> : t.id === "export" ? <ExportTab exp={exp} online={online} /> : <>
        {exp.results_withheld ? <Note>Results withheld: the rights on the underlying data do not currently allow showing them.</Note> : !cur ? <Note>No result exists yet. The held-out test has not been evaluated and the search has not produced validation windows. Run the workflow steps above.</Note> : <>
          {picker}{!exp.test && <Note>The held-out test has not been evaluated; only validation windows from the search are shown.</Note>}
          {cur.report.status === "FAILED" ? <FailedNote report={cur.report} /> : t.id === "trades" ? <Trades report={cur.report} /> : cur.report.mode === "FACTOR_RESEARCH" ? <Factor report={cur.report} spec={exp.spec} /> : <Performance report={cur.report} spec={exp.spec} />}</>}</>)}
    </div>)}
  </div>;
}
