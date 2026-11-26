/** The hypothesis form: form state, the structured signal tree, and a client-side mirror of the server's validation. The server stays authoritative; this only saves a round trip and names the first problem. */
import { COST_NUMBERS, CONVENTIONS, type Capabilities, type CostModel, type Spec } from "./api";
import type { Json } from "./parse";

export type Op = "factor" | "rank_pct" | "saved" | "const" | "param" | "neg" | "add" | "mul" | "zscore";
export interface SigNode { op: Op; name: string; field: string; value: string; args: SigNode[] }
export const node = (op: Op, over: Partial<SigNode> = {}): SigNode => ({ op, name: "", field: "", value: "0", args: [], ...over });
export const MAX_DEPTH = 5, MAX_NODES = 24;
/** The fixed arity of each operator: leaves 0, unary 1, mul 2, add 2 to 4. */
export const arity = (op: Op): [number, number] => op === "neg" || op === "zscore" ? [1, 1] : op === "mul" ? [2, 2] : op === "add" ? [2, 4] : [0, 0];
export function withOp(n: SigNode, op: Op, caps: Capabilities | null): SigNode {
  const [lo] = arity(op);
  const args = n.args.slice(0, arity(op)[1]); while (args.length < lo) args.push(node("factor", { name: caps?.vocabulary.factors[0] ?? "momentum_12_1" }));
  return { ...n, op, args, name: op === "factor" || op === "rank_pct" ? (n.name || caps?.vocabulary.factors[0] || "momentum_12_1") : op === "param" ? n.name || "w" : "", field: op === "saved" ? (n.field || caps?.vocabulary.saved_fields[0] || "composite_score") : "" };
}
/** The tree exactly as the server's allowlisted AST expects it; fields foreign to an operator are never emitted. */
export function toAst(n: SigNode): Json {
  switch (n.op) {
    case "factor": case "rank_pct": case "param": return { op: n.op, name: n.name };
    case "saved": return { op: "saved", field: n.field };
    case "const": return { op: "const", value: Number(n.value) };
    case "neg": case "zscore": return { op: n.op, arg: toAst(n.args[0]) };
    default: return { op: n.op, args: n.args.map(toAst) };
  }
}
export const countNodes = (n: SigNode): number => 1 + n.args.reduce((s, a) => s + countNodes(a), 0);
export const depthOf = (n: SigNode): number => 1 + Math.max(0, ...n.args.map(depthOf));
export function paramsOf(n: SigNode): string[] { return [...new Set(n.op === "param" ? [n.name] : n.args.flatMap(paramsOf))]; }
export function sourcesOf(n: SigNode): Set<string> { const s = new Set<string>(); if (n.op === "factor" || n.op === "rank_pct") s.add("PIT_FACTORS"); if (n.op === "saved") s.add("SAVED_GENERATION"); n.args.forEach(a => sourcesOf(a).forEach(x => s.add(x))); return s; }
export function signalProblem(n: SigNode, caps: Capabilities | null): string | null {
  if (depthOf(n) > MAX_DEPTH) return `The expression is deeper than ${MAX_DEPTH} levels.`;
  if (countNodes(n) > MAX_NODES) return `The expression has more than ${MAX_NODES} parts.`;
  const walk = (x: SigNode): string | null => {
    const [lo, hi] = arity(x.op); if (x.args.length < lo || x.args.length > hi) return `${x.op} takes ${lo === hi ? lo : `${lo} to ${hi}`} argument(s).`;
    if ((x.op === "factor" || x.op === "rank_pct") && !(caps?.vocabulary.factors ?? []).includes(x.name)) return "Choose a factor from the list.";
    if (x.op === "saved" && !(caps?.vocabulary.saved_fields ?? []).includes(x.field)) return "Choose a saved field from the list.";
    if (x.op === "const" && (x.value.trim() === "" || !Number.isFinite(Number(x.value)) || Math.abs(Number(x.value)) > 1000)) return "A constant is a number between -1000 and 1000.";
    if (x.op === "param" && !/^[a-z][a-z0-9_]{0,30}$/.test(x.name)) return "A parameter name starts with a lowercase letter and uses lowercase letters, digits and underscores (at most 31 characters).";
    if (x.op === "param" && ["top_n", "every_n_sessions", "holding_horizon_sessions"].includes(x.name)) return "That name is reserved for the portfolio settings.";
    for (const a of x.args) { const p = walk(a); if (p) return p; } return null;
  };
  const p = walk(n); if (p) return p;
  const src = sourcesOf(n); if (src.size === 0) return "The expression needs at least one factor or saved field."; if (src.size > 1) return "An expression may not mix point-in-time factors and saved scan fields.";
  return null;
}

export type CostKey = (typeof COST_NUMBERS)[number];
export interface Form {
  title: string; hypothesis: string; nullHypothesis: string; family: string; mode: "FACTOR_RESEARCH" | "PAPER_SIMULATION"; metric: string; hitTarget: "POSITIVE_RETURN" | "BEATS_BENCHMARK"; universe: string; benchmark: string; asOf: string;
  signal: SigNode; topN: string; grid: Record<string, string>;
  convention: (typeof CONVENTIONS)[number]; cutoff: string; participation: string; delisting: string; capital: string; riskFree: string;
  label: string; source: string; verifiedOn: string; cost: Record<CostKey, string>;
  start: string; end: string; everyN: string; horizon: string;
  splitMode: "ROLLING" | "EXPANDING"; train: string; validation: string; step: string; embargo: string; test: string;
  domain: Spec["uncertainty"]["domain"]; level: string; resamples: string; seed: string; draws: string; ncSeed: string;
}
export function defaultForm(caps: Capabilities | null): Form {
  const t = caps?.cost_template;
  const cost = Object.fromEntries(COST_NUMBERS.map(k => [k, "0"])) as Record<CostKey, string>; cost.brokerage_bps = String(t?.brokerage_bps ?? 3); cost.slippage_bps = String(t?.slippage_bps ?? 5);
  return { title: "", hypothesis: "", nullHypothesis: "", family: "", mode: "PAPER_SIMULATION", metric: "TOTAL_RETURN", hitTarget: "POSITIVE_RETURN", universe: caps?.coverage.universes[0] ?? "", benchmark: "", asOf: "",
    signal: node("factor", { name: caps?.vocabulary.factors[0] ?? "momentum_12_1" }), topN: "2, 3", grid: {}, convention: "NEXT_OPEN_TO_NEXT_OPEN", cutoff: "60", participation: "0.05", delisting: "0", capital: "1000000", riskFree: "0",
    label: t?.schedule_label ?? "PLACEHOLDER_NOT_A_FEE_SCHEDULE", source: t?.verified_source ?? "", verifiedOn: t?.verified_as_of ?? "", cost,
    start: "", end: "", everyN: "5", horizon: "5", splitMode: "ROLLING", train: "40", validation: "20", step: "20", embargo: "2", test: "30", domain: "UNVERIFIED", level: "0.95", resamples: "500", seed: "20261102", draws: "20", ncSeed: "1729" };
}
export const metricsFor = (mode: Form["mode"]) => mode === "FACTOR_RESEARCH" ? ["MEAN_IC"] : ["SHARPE", "TOTAL_RETURN", "EXCESS_TOTAL_RETURN"];
export const targetFor = (mode: Form["mode"]) => mode === "FACTOR_RESEARCH" ? "FORWARD_SPLIT_ADJUSTED_PRICE_RETURN" as const : "PORTFOLIO_NET_EQUITY" as const;

/** A comma/space separated list of finite, distinct numbers; null if any item is not one. */
export function parseValues(s: string): number[] | null {                       // finite and within +-1e6, as the server requires
  const parts = s.split(/[\s,;]+/).filter(Boolean); if (!parts.length) return null;
  const out = parts.map(Number); return out.every(v => Number.isFinite(v) && Math.abs(v) <= 1e6) && new Set(out).size === out.length ? out : null;
}
export const overlapFactor = (horizon: number, every: number): number => Math.ceil(horizon / every);
const WITH_OFFSET = /^\d{4}-\d\d-\d\dT\d\d:\d\d(:\d\d(\.\d+)?)?(Z|[+-]\d\d:\d\d)$/;
/** An explicit instant only: a date-time with Z or an offset. A naive date-time is refused, never guessed. */
export function toUtcInstant(s: string): string | null {
  const t = s.trim(); if (!WITH_OFFSET.test(t)) return null; const ms = Date.parse(t); return Number.isFinite(ms) ? new Date(ms).toISOString() : null;
}
export const isDay = (s: string) => /^\d{4}-\d\d-\d\d$/.test(s) && new Date(`${s}T00:00:00Z`).toISOString().slice(0, 10) === s;
export interface Problem { id: string; message: string }
export interface Built { spec: Spec | null; problems: Problem[]; configs: number; overlap: number | null; paramNames: string[]; gridWarning: string | null; asOfUtc: string | null; costStatus: "UNVERIFIED_ASSUMPTION" | "USER_ASSERTED_VERIFIED" }

export function build(f: Form, caps: Capabilities | null): Built {
  const problems: Problem[] = [], bad = (id: string, message: string) => { if (!problems.some(p => p.id === id)) problems.push({ id, message }); };
  const int = (s: string) => (s.trim() !== "" && Number.isInteger(Number(s)) ? Number(s) : NaN), flt = (s: string) => (s.trim() !== "" ? Number(s) : NaN);
  const inRange = (v: number, lo: number, hi: number, loOpen = false) => Number.isFinite(v) && (loOpen ? v > lo : v >= lo) && v <= hi;
  const text = (s: string, id: string, label: string, lo: number, hi: number) => { const normalized = s.normalize("NFC"); if (normalized.trim().length < lo || normalized.length > hi) bad(id, `${label} needs ${lo} to ${hi} characters.`); else if (/[\p{Cc}\p{Cf}\p{Cs}\p{Co}\p{Cn}]/u.test(normalized.replaceAll("\n", ""))) bad(id, `${label} may not contain control or direction-changing characters.`); };
  text(f.title, "lab-title", "The title", 3, 120); text(f.hypothesis, "lab-hypothesis", "The hypothesis", 10, 2000); text(f.nullHypothesis, "lab-null", "The null hypothesis", 10, 2000);
  const ID = /^[A-Za-z0-9_.:-]{1,64}$/;
  if (!ID.test(f.family)) bad("lab-family", "The research family is 1 to 64 letters, digits or _ . : -."); if (!ID.test(f.universe)) bad("lab-universe", "Choose a universe."); if (!ID.test(f.benchmark)) bad("lab-benchmark", "The benchmark id is 1 to 64 letters, digits or _ . : -.");
  const asOfUtc = toUtcInstant(f.asOf); if (!asOfUtc) bad("lab-asof", "Enter an explicit instant with Z or an offset, for example 2026-03-01T00:00:00Z. A time without a timezone is not accepted.");
  if (!metricsFor(f.mode).includes(f.metric)) bad("lab-metric", f.mode === "FACTOR_RESEARCH" ? "Factor research is measured by mean IC." : "A paper simulation uses Sharpe, total return or excess total return.");
  const sigProblem = signalProblem(f.signal, caps); if (sigProblem) bad("lab-signal", sigProblem);
  const paramNames = paramsOf(f.signal);
  // the grid: top_n plus one list per parameter the signal references (an unused parameter is refused by the server)
  const grid: Record<string, number[]> = {}; let configs = 1;
  if (paramNames.length + 1 > 6) bad("lab-topn", "At most 6 grid keys (top_n plus 5 parameters).");
  const top = parseValues(f.topN); if (!top || top.some(v => !Number.isInteger(v) || v < 1)) bad("lab-topn", "top_n is a list of distinct whole numbers of at least 1."); else if (top.length > 50) bad("lab-topn", "At most 50 values per list."); else { grid.top_n = top; configs *= top.length; }
  for (const p of paramNames) { const v = parseValues(f.grid[p] ?? ""); const id = `lab-grid-${p}`; if (!v) bad(id, `Give distinct numbers for parameter ${p}, separated by commas.`); else if (v.length > 50) bad(id, "At most 50 values per list."); else { grid[p] = v; configs *= v.length; } }
  const maxCfg = caps?.vocabulary.max_configurations ?? 200;
  const gridWarning = configs > maxCfg ? `${configs} configurations exceeds the server limit of ${maxCfg}; reduce the lists.` : configs > 50 ? `${configs} configurations: trying many raises the chance that the best one looks good by luck. All of them are counted and adjusted for.` : null;
  if (configs > maxCfg) bad("lab-topn", gridWarning!);
  const cutoff = int(f.cutoff), part = flt(f.participation), delist = flt(f.delisting), cap = flt(f.capital), rf = flt(f.riskFree);
  if (!inRange(cutoff, 0, 600)) bad("lab-cutoff", "0 to 600 minutes."); if (!inRange(part, 0, 1, true)) bad("lab-participation", "Above 0 and at most 1."); if (!inRange(delist, 0, 1)) bad("lab-delisting", "0 to 1."); if (!(Number.isFinite(cap) && cap > 0 && cap <= 1e12)) bad("lab-capital", "Above 0 and at most 1e12."); if (!inRange(rf, -0.05, 0.5)) bad("lab-riskfree", "-0.05 to 0.5 per year.");
  const LIMITS: Record<CostKey, number> = { brokerage_bps: 500, brokerage_min_per_order: 100000, brokerage_flat_per_order: 100000, exchange_txn_bps: 500, stt_buy_bps: 500, stt_sell_bps: 500, stamp_buy_bps: 500, gst_pct_on_fees: 100, slippage_bps: 2000, impact_bps_at_full_participation: 5000, capital_gains_tax_pct: 100, dividend_tax_pct: 100 };
  const cost = {} as Record<CostKey, number>; for (const k of COST_NUMBERS) { const v = flt(f.cost[k]); if (!inRange(v, 0, LIMITS[k])) bad(`lab-cost-${k}`, `0 to ${LIMITS[k]}.`); cost[k] = v; }
  if (f.label.trim().length < 1 || f.label.length > 80) bad("lab-label", "A schedule label of 1 to 80 characters.");
  const src = f.source.trim(), on = f.verifiedOn.trim();
  if ((src === "") !== (on === "")) bad(src === "" ? "lab-source" : "lab-verifiedon", "A verification claim needs both its source and its date."); else if (src !== "" && (!isDay(on) || src.length > 300)) bad("lab-verifiedon", "The verification date is YYYY-MM-DD and the source at most 300 characters.");
  const costStatus = src !== "" && on !== "" ? "USER_ASSERTED_VERIFIED" as const : "UNVERIFIED_ASSUMPTION" as const;
  const every = int(f.everyN), hor = int(f.horizon);
  if (!isDay(f.start)) bad("lab-start", "A date as YYYY-MM-DD."); if (!isDay(f.end)) bad("lab-end", "A date as YYYY-MM-DD."); else if (isDay(f.start) && f.end <= f.start) bad("lab-end", "The end date must follow the start date.");
  if (!inRange(every, 1, 252) || !Number.isInteger(every)) bad("lab-every", "1 to 252 sessions."); if (!inRange(hor, 1, 252) || !Number.isInteger(hor)) bad("lab-horizon", "1 to 252 sessions.");
  const tr = int(f.train), va = int(f.validation), st = int(f.step), em = int(f.embargo), te = int(f.test);
  if (!inRange(tr, 10, 2000)) bad("lab-train", "10 to 2000 sessions."); if (!inRange(va, 5, 1000)) bad("lab-validation", "5 to 1000 sessions."); if (!inRange(st, 1, 1000)) bad("lab-step", "1 to 1000 sessions."); if (!inRange(em, 0, 60)) bad("lab-embargo", "0 to 60 sessions."); if (!inRange(te, 10, 2000)) bad("lab-test", "10 to 2000 sessions.");
  if (Number.isFinite(hor) && Number.isFinite(te) && hor > te) bad("lab-horizon", "The holding horizon cannot be longer than the held-out window.");
  const lv = flt(f.level), rs = int(f.resamples), sd = int(f.seed), dr = int(f.draws), ns = int(f.ncSeed);
  if (!inRange(lv, 0.8, 0.99)) bad("lab-level", "0.80 to 0.99."); if (!inRange(rs, 100, 5000)) bad("lab-resamples", "100 to 5000."); if (!inRange(sd, 0, 2 ** 31 - 1)) bad("lab-seed", "A whole number from 0 to 2147483647."); if (!inRange(dr, 0, 200)) bad("lab-draws", "0 to 200."); if (!inRange(ns, 0, 2 ** 31 - 1)) bad("lab-ncseed", "A whole number from 0 to 2147483647.");
  const overlap = Number.isFinite(every) && Number.isFinite(hor) && every > 0 ? overlapFactor(hor, every) : null;
  let spec: Spec | null = null;
  if (!problems.length && asOfUtc) {
    spec = { title: f.title.trim(), hypothesis: f.hypothesis.trim(), null_hypothesis: f.nullHypothesis.trim(), research_family: f.family, mode: f.mode, primary_metric: f.metric as Spec["primary_metric"], target: targetFor(f.mode), hit_target: f.hitTarget, universe_id: f.universe, archive_as_of: asOfUtc, benchmark_id: f.benchmark,
      signal: toAst(f.signal), saved_method_id: null, eligibility: { min_avg_traded_value: null, liquidity_lookback_sessions: 20, exclude_listing_ids: [], include_listing_ids: null }, parameter_grid: grid,
      execution: { convention: f.convention, signal_cutoff_minutes_after_close: cutoff, max_participation: part, delisting_recovery_fraction: delist, initial_capital: cap, risk_free_annual: rf },
      cost_model: { schedule_label: f.label.trim(), verified_source: src || null, verified_as_of: on || null, ...cost } as CostModel,
      rebalance: { start_date: f.start, end_date: f.end, every_n_sessions: every, holding_horizon_sessions: hor }, split_plan: { mode: f.splitMode, train_sessions: tr, validation_sessions: va, step_sessions: st, embargo_sessions: em, test_sessions: te },
      uncertainty: { method: "GAP_BATCH_STUDENT_T", domain: f.domain, level: lv, resamples: rs, seed: sd }, negative_control: { draws: dr, seed: ns } };
  }
  return { spec, problems, configs, overlap, paramNames, gridWarning, asOfUtc, costStatus };
}
/** Server error codes in plain words. */
export const CODE_TEXT: Record<string, string> = {
  INVALID_SIGNAL: "The signal expression is not valid.", UNUSED_PARAMETER: "A parameter in the grid is not used by the signal.", TOO_MANY_CONFIGURATIONS: "There are more configurations than the server allows.",
  HORIZON_LONGER_THAN_TEST_WINDOW: "The holding horizon is longer than the held-out window.", ARCHIVE_AS_OF_IN_THE_FUTURE: "The archive instant is later than the archive clock.", SAVED_METHOD_WITH_PIT_SIGNAL: "A saved method id cannot go with a point-in-time signal.",
  STUDY_BLOCKED: "The study is blocked: the archive lacks something it needs.", ARCHIVE_CHANGED_SINCE_REGISTRATION: "The archive changed after this was registered, so it cannot be locked as registered.", NO_VALID_CONFIGURATION: "No configuration in the grid is valid.",
  SPLIT_PLAN_INFEASIBLE: "The split plan does not fit the rebalance dates.", TOO_FEW_REBALANCES_IN_SEGMENT: "A window has too few rebalance dates.", NO_DECISIONS: "There are no decision dates in range.", NO_SESSIONS_IN_RANGE: "There are no archived sessions in that range.",
  EXPERIMENT_NOT_LOCKED: "The manifest has not been locked yet.", EXPERIMENT_INVALIDATED: "The data, rights or code changed after locking; the experiment can no longer be run as recorded.", NO_SELECTION_RECORDED: "The search has not selected a candidate yet.",
  TEST_NOT_RUN_NO_SELECTION: "No candidate was selected, so there is nothing to test.", TEST_NOT_EVALUATED: "The held-out test has not been evaluated yet.", NOTHING_TO_EXPORT: "There is nothing to export until the held-out test has been evaluated.",
  EXPORT_NOT_LICENSED: "The rights on the underlying data do not allow this export now.", RIGHTS_BLOCKED: "The rights on the underlying data do not currently allow showing these results.", RIGHTS_REVOKED_DURING_SEARCH: "Rights were withdrawn during the search; nothing was selected.",
  RIGHTS_REVOKED_DURING_TEST: "Rights were withdrawn during the test; nothing was recorded.", JSON_REQUIRED: "The request was not sent as JSON and was refused.", EXPORT_REFUSED_INVALIDATED: "The export is refused because the experiment is INVALIDATED: the data, rights or code changed after locking.", INVALID_SPECIFICATION: "Check the hypothesis, signal, parameter grid, execution, costs and split-plan sections for invalid values.", INVALID_QUERY: "Check the selected experiment, action and configuration sections for invalid values.",
  RIGHTS_REVOKED_DURING_LOCK: "Rights were withdrawn while locking; nothing was recorded.", EXPERIMENT_NOT_FOUND: "That experiment does not exist.", TRIAL_NOT_FOUND: "That configuration does not exist or did not complete.", LAB_DISABLED: "The research laboratory is not enabled on this server.",
  LAB_BUSY: "The laboratory is busy with other runs. Nothing was started; try again shortly.", LAB_NOT_ACTIVE: "The laboratory store is not active.", LAB_STORE_TAMPERED: "The experiment store failed its integrity check.", RECORD_ALREADY_EXISTS: "That record already exists.",
  REGISTRY_ORDER_VIOLATION: "That step is not allowed in the experiment's current order.", INVALID_EXPERIMENT_IDS: "Choose two to five different experiments.", LAB_INTERNAL_ERROR: "The laboratory failed internally. Nothing was changed.",
};
