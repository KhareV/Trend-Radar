"use client";
import type { Capabilities } from "@/lib/lab/api";
import { COST_NUMBERS } from "@/lib/lab/api";
import { metricsFor, targetFor, type Built, type CostKey, type Form } from "@/lib/lab/spec";
import { CONVENTIONS } from "@/lib/lab/api";
import { words } from "@/lib/lab/format";
import SignalBuilder from "./SignalBuilder";
import { Note, Section, SelectField, TextField, primary, Live } from "./ui";

const COST_LABEL: Record<CostKey, string> = { brokerage_bps: "Brokerage (basis points of value)", brokerage_min_per_order: "Brokerage minimum per order", brokerage_flat_per_order: "Brokerage flat per order", exchange_txn_bps: "Exchange transaction charge (basis points)",
  stt_buy_bps: "Securities transaction tax on buys (basis points)", stt_sell_bps: "Securities transaction tax on sells (basis points)", stamp_buy_bps: "Stamp duty on buys (basis points)", gst_pct_on_fees: "GST on fees (percent)", slippage_bps: "Slippage (basis points)",
  impact_bps_at_full_participation: "Market impact at full participation (basis points)", capital_gains_tax_pct: "Capital gains tax (percent)", dividend_tax_pct: "Dividend tax (percent)" };

export default function HypothesisForm({ form, setForm, caps, built, showErrors, onSubmit, busy, online, ready, serverError }: { form: Form; setForm: (f: Form) => void; caps: Capabilities | null; built: Built; showErrors: boolean; onSubmit: () => void; busy: boolean; online: boolean; ready: boolean; serverError: string }) {
  const set = <K extends keyof Form>(k: K, v: Form[K]) => setForm({ ...form, [k]: v });
  const err = (id: string) => (showErrors ? built.problems.find(p => p.id === id)?.message : undefined);
  const T = (id: string, label: string, key: keyof Form & string, extra: { hint?: string; type?: string; multiline?: boolean; inputMode?: "numeric" | "decimal"; className?: string; maxLength?: number } = {}) =>
    <TextField id={id} label={label} value={form[key] as string} onChange={v => set(key, v as never)} error={err(id)} {...extra} />;
  const universes = caps?.coverage.universes ?? [], sess = caps?.coverage.sessions;
  const grid = built.paramNames.map(p => <TextField key={p} id={`lab-grid-${p}`} label={`Values for parameter ${p} (comma separated, at most 50)`} value={form.grid[p] ?? ""} inputMode="decimal" onChange={v => set("grid", { ...form.grid, [p]: v })} error={err(`lab-grid-${p}`)} />);
  const verified = built.costStatus === "USER_ASSERTED_VERIFIED";
  return <form onSubmit={e => { e.preventDefault(); onSubmit(); }} noValidate className="min-w-0 space-y-5" aria-label="Hypothesis builder">
    <Section id="lab-hyp" title="1. State the hypothesis" hint="Everything that can move a number is written down here, hashed and locked before any result exists. A registered specification cannot be edited; a change is a new experiment.">
      <div className="grid min-w-0 gap-4 sm:grid-cols-2">
        {T("lab-title", "Title", "title", { maxLength: 120, className: "sm:col-span-2" })}
        {T("lab-hypothesis", "Hypothesis", "hypothesis", { multiline: true, maxLength: 2000, className: "sm:col-span-2" })}
        {T("lab-null", "Null hypothesis", "nullHypothesis", { multiline: true, maxLength: 2000, className: "sm:col-span-2" })}
        {T("lab-family", "Research family", "family", { maxLength: 64, hint: "Experiments in one family are counted together: more tries in a family raise the chance that one looks good by luck." })}
        <fieldset className="flex min-w-0 flex-col gap-1 text-sm"><legend className="mb-1">Mode</legend>
          {(["FACTOR_RESEARCH", "PAPER_SIMULATION"] as const).map(m => <label key={m} className="flex min-h-11 items-center gap-2"><input type="radio" name="lab-mode" checked={form.mode === m} onChange={() => setForm({ ...form, mode: m, metric: metricsFor(m)[m === "FACTOR_RESEARCH" ? 0 : 1] })} />{m === "FACTOR_RESEARCH" ? "Factor research (rank correlation with later returns)" : "Paper simulation (a costed portfolio, not real trading)"}</label>)}</fieldset>
        <SelectField id="lab-metric" label="Primary metric" value={form.metric} options={metricsFor(form.mode).map(m => ({ value: m, label: words(m) }))} onChange={v => set("metric", v)} error={err("lab-metric")} />
        <SelectField id="lab-hit" label="Hit rate counts a period as a hit when" value={form.hitTarget} options={[{ value: "POSITIVE_RETURN", label: "the return is positive" }, { value: "BEATS_BENCHMARK", label: "the return is above the benchmark's" }]} onChange={v => set("hitTarget", v as Form["hitTarget"])} />
        <p className="break-words text-sm text-muted sm:col-span-2" id="lab-target">Target measured: <strong>{words(targetFor(form.mode))}</strong> (set by the mode).</p>
        {universes.length ? <SelectField id="lab-universe" label="Universe" value={form.universe} options={universes.map(u => ({ value: u, label: u }))} onChange={v => set("universe", v)} error={err("lab-universe")} /> : T("lab-universe", "Universe id", "universe", { maxLength: 64 })}
        {T("lab-benchmark", "Benchmark id", "benchmark", { maxLength: 64, hint: "Must be a benchmark series held in the archive; otherwise the study is blocked." })}
        {T("lab-asof", "Archive as-of instant (UTC or with an offset)", "asOf", { hint: `Only data stored in the archive by this instant is used. Example: 2026-03-01T00:00:00Z or 2026-03-01T05:30:00+05:30.${built.asOfUtc ? ` Read as ${built.asOfUtc} (UTC).` : ""}`, className: "sm:col-span-2" })}
      </div>
    </Section>

    <Section id="lab-sig" title="2. Signal and parameter grid" hint={sess ? `Archive sessions ${sess.first} to ${sess.last} (${sess.count}), calendar ${words(sess.calendar_basis)}.` : "No session calendar is archived."}>
      <SignalBuilder value={form.signal} onChange={n => set("signal", n)} caps={caps} online={online} problem={err("lab-signal")} />
      <div className="grid min-w-0 gap-4 sm:grid-cols-2">
        {T("lab-topn", "Portfolio size top_n: values to try (comma separated, at most 50)", "topN", { inputMode: "numeric", hint: "How many highest-ranked names the portfolio holds (or the top bucket in factor research)." })}
        {grid}
      </div>
      <p className="break-words text-sm" role="status" aria-live="polite">Configurations to try: <strong>{built.configs}</strong> ({["top_n", ...built.paramNames].join(" × ")}). Limit {caps?.vocabulary.max_configurations ?? 200}.</p>
      {built.gridWarning && <Note>{built.gridWarning}</Note>}
    </Section>

    <Section id="lab-exec" title="3. Execution and costs" hint="Used by the paper simulation. Fill prices are assumptions (a bar's open or close plus slippage), not observed trades.">
      <div className="grid min-w-0 gap-4 sm:grid-cols-2">
        <SelectField id="lab-convention" label="Execution convention" value={form.convention} options={CONVENTIONS.map(c => ({ value: c, label: words(c) }))} onChange={v => set("convention", v as Form["convention"])} />
        {T("lab-cutoff", "Signal cutoff, minutes after the close", "cutoff", { inputMode: "numeric", hint: "The signal may use data known this long after the session closed." })}
        {T("lab-participation", "Participation cap (share of a bar's volume)", "participation", { inputMode: "decimal" })}
        {T("lab-delisting", "Delisting recovery fraction", "delisting", { inputMode: "decimal", hint: "Share of the last price recovered when a held name is delisted." })}
        {T("lab-capital", "Initial capital", "capital", { inputMode: "decimal" })}
        {T("lab-riskfree", "Risk-free rate per year", "riskFree", { inputMode: "decimal" })}
      </div>
      <Note id="lab-cost-warning"><strong>Placeholder assumptions.</strong> These cost numbers are {verified ? "asserted by you as verified, with the source and date below; the laboratory does not check them" : "UNVERIFIED and are not an official Indian fee schedule"}. Verify against current exchange, SEBI and broker schedules before relying on any cost. Status: <strong>{built.costStatus}</strong>.</Note>
      <div className="grid min-w-0 gap-4 sm:grid-cols-2">
        {T("lab-label", "Cost schedule label", "label", { maxLength: 80 })}
        {T("lab-source", "Verified source (leave empty if unverified)", "source", { maxLength: 300 })}
        {T("lab-verifiedon", "Verified as of (YYYY-MM-DD)", "verifiedOn", { hint: "Both the source and the date, or neither." })}
        {COST_NUMBERS.map(k => <TextField key={k} id={`lab-cost-${k}`} label={COST_LABEL[k]} value={form.cost[k]} inputMode="decimal" onChange={v => set("cost", { ...form.cost, [k]: v })} error={err(`lab-cost-${k}`)} />)}
      </div>
    </Section>

    <Section id="lab-reb" title="4. Rebalancing and the split plan">
      <div className="grid min-w-0 gap-4 sm:grid-cols-2">
        {T("lab-start", "First rebalance date (YYYY-MM-DD)", "start")}{T("lab-end", "Last rebalance date (YYYY-MM-DD)", "end")}
        {T("lab-every", "Rebalance every n sessions", "everyN", { inputMode: "numeric" })}{T("lab-horizon", "Holding horizon, sessions", "horizon", { inputMode: "numeric" })}
      </div>
      <p className="break-words text-sm" role="status" aria-live="polite">Overlap factor ceil(horizon / n) = <strong>{built.overlap ?? "—"}</strong>.</p>
      {built.overlap !== null && built.overlap > 1 && <Note>Labels overlap: each outcome window is {built.overlap} times longer than the step between decisions, so neighbouring observations share returns and are not independent. Mean inference uses gap-separated batches and requires at least eight batches under a stationary short-memory assumption; mechanical non-overlap alone does not establish independence.</Note>}
      <div className="grid min-w-0 gap-4 sm:grid-cols-2">
        <SelectField id="lab-splitmode" label="Fold type" value={form.splitMode} options={(caps?.vocabulary.split_modes ?? ["ROLLING", "EXPANDING"]).map(m => ({ value: m, label: words(m) }))} onChange={v => set("splitMode", v as Form["splitMode"])} />
        {T("lab-train", "Train sessions", "train", { inputMode: "numeric" })}{T("lab-validation", "Validation sessions", "validation", { inputMode: "numeric" })}{T("lab-step", "Step between folds, sessions", "step", { inputMode: "numeric" })}
        {T("lab-embargo", "Embargo sessions", "embargo", { inputMode: "numeric" })}{T("lab-test", "Held-out test sessions", "test", { inputMode: "numeric", hint: "Evaluated once, after the search, and cannot be re-tuned." })}
      </div>
    </Section>

    <Section id="lab-unc" title="5. Uncertainty and the negative control">
      <div className="grid min-w-0 gap-4 sm:grid-cols-2">
        <p className="break-words text-sm text-muted sm:col-span-2">Inferential domain is UNVERIFIED: p-values and confidence intervals are withheld. A backend preregistration for a controlled synthetic experiment may explicitly assert approximately independent Gaussian batch means; finite variance or symmetry alone does not justify inference. At least eight separated batches are then required. Bootstrap draws remain exploratory; nonlinear confidence intervals are withheld as uncalibrated.</p>
        <SelectField id="lab-domain" label="Inferential assumption (preregistered)" value={form.domain} onChange={v => set("domain", v as Form["domain"])} options={[{ value: "UNVERIFIED", label: "Unverified: withhold p-values and intervals" }, { value: "SYNTHETIC_APPROX_GAUSSIAN_INDEPENDENT_BATCH_MEANS", label: "Controlled synthetic example: assert independent approximately Gaussian batch means" }]} />
        {T("lab-level", "Interval level", "level", { inputMode: "decimal" })}{T("lab-resamples", "Bootstrap resamples", "resamples", { inputMode: "numeric" })}{T("lab-seed", "Bootstrap seed", "seed", { inputMode: "numeric" })}
        {T("lab-draws", "Negative-control random draws", "draws", { inputMode: "numeric", hint: "Seeded random selections with the same names, dates and costs, to show what chance alone does." })}{T("lab-ncseed", "Negative-control seed", "ncSeed", { inputMode: "numeric" })}
      </div>
    </Section>

    <div className="flex flex-wrap items-center gap-3">
      <button type="submit" className={primary} disabled={!online || busy || !ready}>{busy ? "Registering…" : "Register experiment"}</button>
      {showErrors && built.problems.length > 0 && <p className="break-words text-sm text-warn" role="alert">{built.problems.length} value{built.problems.length === 1 ? " needs" : "s need"} attention: {built.problems[0].message}</p>}
    </div>
    <div role="alert" aria-live="assertive" className={serverError ? "break-words rounded border border-warn p-3 text-sm text-warn" : "sr-only"}>{serverError}</div>
    <Live>{!ready ? "The laboratory is not ready; registering is unavailable." : ""}</Live>
  </form>;
}
