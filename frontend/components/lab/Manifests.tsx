"use client";
import type { Experiment } from "@/lib/lab/api";
import { asStr, at, words } from "@/lib/lab/format";
import { ExposureWarning } from "./Overview";
import ReproduceButton from "./Reproduce";
import { Code, Dl, Note, Region, Section, Th, cell } from "./ui";

export function Manifests({ exp, online }: { exp: Experiment; online: boolean }) {
  const m = exp.manifest, d = exp.dataset_manifest;
  if (exp.results_withheld) return <Section id="mf" title="Manifests"><Note>Withheld: the manifests describe data whose use is not currently permitted.</Note></Section>;
  return <div className="min-w-0 space-y-5">
    <Section id="mf-spec" title="Specification and signal" hint="Hashes are over the canonical content. Any change to any assumption is a different specification and therefore a different experiment.">
      <Dl items={[["Specification hash", <Code key="a">{exp.spec_hash}</Code>], ["Signal AST hash", <Code key="b">{exp.signal_ast_hash}</Code>], ["Registered at", exp.created_at], ["Feasibility", `${exp.feasibility.status}${exp.feasibility.reasons.length ? ` — ${exp.feasibility.reasons.join(", ")}` : ""} (checked ${exp.feasibility.checked_at})`]]} />
      <pre aria-label="Signal expression" tabIndex={0} className="max-h-48 overflow-auto rounded border border-border bg-surface-2 p-2 text-xs"><Code>{JSON.stringify(exp.spec.signal, null, 1)}</Code></pre>
    </Section>
    <Section id="mf-lock" title="Lock manifest">
      {!m ? <p className="text-sm">Not locked yet. Locking freezes the code, the data, the schedule and the split plan before any result exists.</p> : <>
        <Dl items={[["Manifest hash", <Code key="h">{m.manifest_hash}</Code>], ["Code hash", <Code key="c">{m.code_hash}</Code>], ["Engine version", `${m.engine_version} (statistics ${m.stats_version})`], ["Locked at", m.locked_at], ["Runtime versions", JSON.stringify(m.runtime)],
          ["Schedule", `${m.schedule.first} to ${m.schedule.last}, ${m.schedule.sessions} decision sessions, calendar ${words(m.schedule.calendar_basis)}`], ["Folds", `${m.plan.folds.length}, embargo ${m.plan.embargo_sessions} sessions, largest purge ${m.plan.purge_max}`],
          ["Held-out window", `${m.test_window.first} to ${m.test_window.last} (schedule positions ${m.plan.test.join(" to ")})`], ["Configurations", `${m.trial_count} to try, ${m.rejected_at_lock.length} rejected at lock`], ["Search pool", `schedule positions ${m.plan.final_pool.join(" to ")}`]]} />
        {m.rejected_at_lock.length > 0 && <p className="break-words text-sm">Rejected at lock: {m.rejected_at_lock.map(r => `${asStr(r.trial_id)} (${words(asStr(r.reason))})`).join("; ")}.</p>}</>}
    </Section>
    <Section id="mf-data" title="Datasets">
      {!d ? <p className="text-sm">The dataset manifest is recorded when the experiment is locked.</p> :
        <Region label="Dataset manifest" min={900}><thead><tr><Th>Dataset</Th><Th>Kind</Th><Th>Manifest hash</Th><Th>Rights mode</Th><Th>Provider</Th><Th>Vintage</Th></tr></thead>
          <tbody>{d.map(x => <tr key={x.dataset_id} className="border-t border-border"><Th scope="row"><Code>{x.dataset_id}</Code></Th><td className={cell}>{words(x.kind)}</td><td className={`${cell} break-all`}><Code>{x.manifest_hash}</Code></td><td className={cell}>{x.rights_mode === "SYNTHETIC_ONLY" ? "synthetic only" : "licensed"}</td><td className={cell}>{x.provider}</td><td className={cell}>{x.vintage}</td></tr>)}</tbody></Region>}
    </Section>
    <Section id="mf-result" title="Held-out test and reproduction">
      <ExposureWarning exp={exp} />
      <Dl items={[["Test window status", <strong key="s" data-testid="test-status">{exp.test_status}</strong>], ["Result hash", exp.test?.result_hash ? <Code key="r">{exp.test.result_hash}</Code> : "no result yet"],
        ["Selected configuration", exp.selection?.selected ? <Code key="t">{exp.selection.selected.trial_id}</Code> : "none selected yet"]]} />
      <div className="flex flex-wrap gap-3">
        {exp.test_status === "EVALUATED" ? <ReproduceButton id={exp.experiment_id} target="TEST" label="Reproduce the held-out test" online={online} /> : <p className="text-sm text-muted">The held-out test can be reproduced only after it has been evaluated; reproduction is never a first look at that window.</p>}
        {exp.selection?.selected && <ReproduceButton id={exp.experiment_id} target={exp.selection.selected.trial_id} label="Reproduce the selected configuration's search" online={online} />}
      </div>
      <p className="text-sm text-muted">Reproduction recomputes the result from the locked inputs on the server and compares hashes. {at(exp.validity ?? {}, "status") === "INVALIDATED" ? "This experiment is invalidated, so reproduction will report why it cannot match." : ""}</p>
    </Section>
  </div>;
}
