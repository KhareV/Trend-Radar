"use client";
import { useMemo, useRef, useState } from "react";
import { validateSignal, OPS, type Capabilities, type SignalVerdict } from "@/lib/lab/api";
import { arity, countNodes, depthOf, node, paramsOf, signalProblem, toAst, withOp, MAX_DEPTH, MAX_NODES, type Op, type SigNode } from "@/lib/lab/spec";
import { CODE_TEXT } from "@/lib/lab/spec";
import { btn, failure, Live, SelectField, TextField, Code } from "./ui";

const OP_TEXT: Record<Op, string> = { factor: "Factor value", rank_pct: "Factor percentile rank", saved: "Saved scan field", const: "Constant", param: "Grid parameter", neg: "Negate", add: "Add (2 to 4 terms)", mul: "Multiply (2 terms)", zscore: "Standardise across names (z-score)" };
const replaceAt = (n: SigNode, path: number[], f: (x: SigNode) => SigNode | null): SigNode => {
  if (!path.length) return f(n) ?? n;
  const [i, ...rest] = path;
  return { ...n, args: n.args.flatMap((a, j) => (j !== i ? [a] : rest.length ? [replaceAt(a, rest, f)] : (f(a) ? [f(a) as SigNode] : []))) };
};

function Node({ n, path, caps, onChange, canRemove }: { n: SigNode; path: number[]; caps: Capabilities | null; onChange: (path: number[], f: (x: SigNode) => SigNode | null) => void; canRemove: boolean }) {
  const id = `lab-sig-${path.join("-") || "root"}`, [lo, hi] = arity(n.op), name = path.length ? `part ${path.map(p => p + 1).join(".")}` : "expression";
  const ops = (caps?.vocabulary.signal_ops.length ? OPS.filter(o => caps.vocabulary.signal_ops.includes(o)) : OPS);
  return <div className={path.length ? "ml-3 min-w-0 space-y-2 border-l border-border pl-3" : "min-w-0 space-y-2"}>
    <div className="grid min-w-0 gap-2 sm:grid-cols-2">
      <SelectField id={`${id}-op`} label={`Operator of ${name}`} value={n.op} options={ops.map(o => ({ value: o, label: OP_TEXT[o] }))} onChange={v => onChange(path, x => withOp(x, v as Op, caps))} />
      {(n.op === "factor" || n.op === "rank_pct") && <SelectField id={`${id}-name`} label={`Factor of ${name}`} value={n.name} options={(caps?.vocabulary.factors ?? []).map(f => ({ value: f, label: f }))} onChange={v => onChange(path, x => ({ ...x, name: v }))} />}
      {n.op === "saved" && <SelectField id={`${id}-field`} label={`Saved field of ${name}`} value={n.field} options={(caps?.vocabulary.saved_fields ?? []).map(f => ({ value: f, label: f }))} onChange={v => onChange(path, x => ({ ...x, field: v }))} />}
      {n.op === "const" && <TextField id={`${id}-value`} label={`Number for ${name}`} value={n.value} inputMode="decimal" onChange={v => onChange(path, x => ({ ...x, value: v }))} hint="Between -1000 and 1000." />}
      {n.op === "param" && <TextField id={`${id}-pname`} label={`Parameter name of ${name}`} value={n.name} maxLength={31} onChange={v => onChange(path, x => ({ ...x, name: v }))} hint="Its values are listed in the parameter grid below." />}
    </div>
    {hi > 0 && <div className="space-y-2">{n.args.map((a, i) => <Node key={i} n={a} path={[...path, i]} caps={caps} onChange={onChange} canRemove={n.args.length > lo} />)}</div>}
    <div className="flex flex-wrap gap-2">
      {n.op === "add" && n.args.length < hi && <button type="button" className={btn} onClick={() => onChange(path, x => ({ ...x, args: [...x.args, node("factor", { name: caps?.vocabulary.factors[0] ?? "momentum_12_1" })] }))}>{`Add a term to ${name}`}</button>}
      {path.length > 0 && canRemove && <button type="button" className={btn} onClick={() => onChange(path.slice(0, -1), x => ({ ...x, args: x.args.filter((_, j) => j !== path[path.length - 1]) }))}>{`Remove ${name}`}</button>}
    </div>
  </div>;
}

export default function SignalBuilder({ value, onChange, caps, online, problem }: { value: SigNode; onChange: (n: SigNode) => void; caps: Capabilities | null; online: boolean; problem?: string }) {
  const ast = useMemo(() => { try { return JSON.stringify(toAst(value), null, 1); } catch { return "(incomplete)"; } }, [value]);
  const [verdict, setVerdict] = useState<{ ast: string; v: SignalVerdict } | { ast: string; error: string } | null>(null), [busy, setBusy] = useState(false);
  const seq = useRef(0), ctl = useRef<AbortController | null>(null);
  const local = signalProblem(value, caps);
  async function check() {
    ctl.current?.abort(); const mine = ++seq.current, c = new AbortController(); ctl.current = c; setBusy(true);
    try { const v = await validateSignal(toAst(value), paramsOf(value), c.signal); if (mine === seq.current) setVerdict({ ast, v }); }
    catch (e) { if (mine === seq.current && !c.signal.aborted) setVerdict({ ast, error: failure(e).text }); }
    finally { if (mine === seq.current) setBusy(false); }
  }
  const change = (path: number[], f: (x: SigNode) => SigNode | null) => onChange(replaceAt(value, path, f));
  const stale = verdict && verdict.ast !== ast;
  const text = !verdict ? "" : "error" in verdict ? verdict.error : verdict.v.valid ? `The server accepts this signal: ${verdict.v.source === "PIT_FACTORS" ? "point-in-time factors" : "saved scan fields"}, ${verdict.v.node_count} parts, hash ${verdict.v.ast_hash.slice(0, 12)}…${stale ? " (the expression changed after this check)" : ""}`
    : `The server rejects this signal: ${CODE_TEXT[verdict.v.code] ?? verdict.v.code}${verdict.v.detail ? ` — ${verdict.v.detail}` : ""}${stale ? " (the expression changed after this check)" : ""}`;
  return <fieldset className="min-w-0 space-y-3 rounded border border-border p-3" aria-describedby="lab-signal-help">
    <legend className="px-1 text-sm font-medium">Signal expression</legend>
    <p id="lab-signal-help" className="break-words text-sm text-muted">Built only from the allowed parts. It orders names on each decision date; it is not code and cannot do anything else. Depth at most {MAX_DEPTH}, at most {MAX_NODES} parts (now {depthOf(value)} deep, {countNodes(value)} parts).</p>
    <Node n={value} path={[]} caps={caps} onChange={change} canRemove={false} />
    {(problem || local) && <p id="lab-signal-err" className="break-words text-sm text-warn">{problem ?? local}</p>}
    <details open><summary className="min-h-11 cursor-pointer py-2 text-sm">JSON preview (what will be sent)</summary><pre aria-label="Signal JSON preview" className="max-h-60 overflow-auto rounded border border-border bg-surface-2 p-2 text-xs" tabIndex={0}><Code>{ast}</Code></pre></details>
    <div className="flex flex-wrap items-center gap-2"><button type="button" className={btn} disabled={!online || busy || !!local} onClick={() => void check()}>{busy ? "Checking…" : "Check signal with the server"}</button></div>
    <Live>{text}</Live>
  </fieldset>;
}
