"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import type { ResolverResult } from "@/lib/v2/contracts";
import { DEFAULT_SCREEN, SCREEN_FIELDS, SCREEN_LIMITS, ScreenRightsError, evaluateScreen, fetchScreen, validateScreen, type ScreenAST, type ScreenData, type ScreenNode } from "@/lib/v2/screenAst";
import { SAVED_KEY, decodeShare, deleteScreen, duplicateScreen, encodeShare, exportScreens, hasLegacyBackup, importScreens, mergeImported, persistScreens, readScreens, renameScreen, restoreLegacyScreens, saveScreen, type ScreenLibrary } from "@/lib/v2/savedScreens";
import { draftScreenFromText } from "@/lib/v2/screenNl";
import RelationshipBridge from "@/components/v2/RelationshipBridge";
import MonitorBridge from "@/components/monitor/MonitorBridge";

const fields = Object.entries(SCREEN_FIELDS);
const fieldLabel = (field: string) => field.replaceAll("_", " ");
const defaultPredicate = (): ScreenNode => ({ kind: "predicate", field: "composite_score", op: "gte", value: 50 });
const defaultGroup = (): ScreenNode => ({ kind: "group", op: "and", children: [defaultPredicate()] });
function ruleChips(node: ScreenNode, trail = ""): string[] {
  if (node.kind === "predicate") return [`${trail}${fieldLabel(node.field)} ${node.op.replaceAll("_", " ")}${node.value === undefined ? "" : ` ${Array.isArray(node.value) ? node.value.join(" to ") : String(node.value)}`} (${SCREEN_FIELDS[node.field]?.unit ?? "unknown unit"})`];
  return node.children.flatMap(child => ruleChips(child, `${trail}${node.op.toUpperCase()} / `));
}
function valueFor(field: string, op: string): string | number | boolean | Array<string | number | boolean> | undefined {
  if (op === "is_missing" || op === "is_valid") return undefined;
  const type = SCREEN_FIELDS[field].type;
  const single = type === "boolean" ? true : type === "number" ? 0 : "";
  return op === "in" ? [single] : op === "between" ? [0, 0] : single;
}
function changeNode(root: ScreenNode, path: number[], replacement: ScreenNode | null): ScreenNode {
  if (!path.length) return replacement ?? root;
  if (root.kind !== "group") return root;
  const [first, ...tail] = path;
  const children = [...root.children];
  if (!tail.length && replacement === null) children.splice(first, 1);
  else children[first] = changeNode(children[first], tail, replacement);
  return { ...root, children };
}
function RuleEditor({ node, path, onChange, onRemove, depth, canRemove }: { node: ScreenNode; path: number[]; onChange: (path: number[], node: ScreenNode) => void; onRemove: (path: number[]) => void; depth: number; canRemove: boolean }) {
  if (node.kind === "group") return <fieldset className="min-w-0 space-y-3 rounded border border-border bg-surface-2/40 p-3"><legend className="px-1 text-sm font-semibold">{depth === 1 ? "Rule group" : "Nested group"}</legend>
    <div className="flex flex-wrap items-center gap-2"><label className="text-sm">Match<select aria-label={`Group operator level ${depth}`} value={node.op} onChange={event => onChange(path, { ...node, op: event.target.value as "and" | "or" | "not", children: event.target.value === "not" ? node.children.slice(0, 1) : node.children })} className="ml-2 min-h-11 rounded border border-border bg-surface px-2"><option value="and">All (AND)</option><option value="or">Any (OR)</option><option value="not">Not (NOT)</option></select></label>{canRemove && <button type="button" className="min-h-11 rounded border border-border px-3 text-sm" onClick={() => onRemove(path)}>Remove group</button>}</div>
    {node.children.map((child, i) => <RuleEditor key={`${path.join("-")}-${i}`} node={child} path={[...path, i]} onChange={onChange} onRemove={onRemove} depth={depth + 1} canRemove={node.children.length > 1} />)}
    {node.op !== "not" && <div className="flex flex-wrap gap-2"><button type="button" className="min-h-11 rounded border border-border px-3 text-sm" disabled={node.children.length >= SCREEN_LIMITS.children} onClick={() => onChange(path, { ...node, children: [...node.children, defaultPredicate()] })}>Add condition</button><button type="button" className="min-h-11 rounded border border-border px-3 text-sm" disabled={depth >= SCREEN_LIMITS.depth - 1 || node.children.length >= SCREEN_LIMITS.children} onClick={() => onChange(path, { ...node, children: [...node.children, defaultGroup()] })}>Add nested group</button></div>}
  </fieldset>;
  const spec = SCREEN_FIELDS[node.field] ?? SCREEN_FIELDS.composite_score;
  const op = node.op;
  const raw = node.value;
  const set = (changes: Partial<Extract<ScreenNode, { kind: "predicate" }>>) => onChange(path, { ...node, ...changes });
  const input = (op === "is_missing" || op === "is_valid") ? null : spec.type === "boolean" && op === "eq" ? <select aria-label={`${fieldLabel(node.field)} value`} value={String(raw)} onChange={event => set({ value: event.target.value === "true" })} className="min-h-11 rounded border border-border bg-surface px-2"><option value="true">True</option><option value="false">False</option></select> : <input aria-label={`${fieldLabel(node.field)} value`} type={spec.type === "number" && op !== "in" && op !== "between" ? "number" : "text"} step="any" value={Array.isArray(raw) ? raw.join(", ") : typeof raw === "number" && !Number.isFinite(raw) ? "" : String(raw ?? "")} onChange={event => { const text = event.target.value; if (op === "in" || op === "between") { const parts = text.split(",").map(x => x.trim()); set({ value: parts.map(x => spec.type === "number" ? x === "" ? NaN : Number(x) : spec.type === "boolean" ? x === "true" ? true : x === "false" ? false : x : x) }); } else set({ value: spec.type === "number" ? text === "" ? NaN : Number(text) : text }); }} placeholder={op === "between" ? "low, high" : op === "in" ? "value, value" : undefined} className="min-h-11 min-w-0 flex-1 rounded border border-border bg-surface px-2" />;
  return <div className="flex min-w-0 flex-wrap items-end gap-2 rounded border border-border bg-surface p-3 text-sm"><label className="flex min-w-0 max-w-full flex-col gap-1">Field<select value={node.field} onChange={event => { const field = event.target.value; onChange(path, { kind: "predicate", field, op: "is_valid" }); }} className="min-h-11 max-w-full rounded border border-border bg-surface px-2">{fields.map(([field, value]) => <option key={field} value={field}>{fieldLabel(field)} · {value.unit}</option>)}</select></label><label className="flex flex-col gap-1">Operator<select value={op} onChange={event => { const next = event.target.value; onChange(path, { kind: "predicate", field: node.field, op: next as typeof op, ...(valueFor(node.field, next) === undefined ? {} : { value: valueFor(node.field, next) }) }); }} className="min-h-11 rounded border border-border bg-surface px-2">{spec.operators.map(choice => <option key={choice} value={choice}>{choice.replaceAll("_", " ")}</option>)}</select></label>{input && <label className="flex min-w-[140px] flex-1 flex-col gap-1">Value ({spec.unit}){input}</label>}{canRemove && <button type="button" className="min-h-11 rounded border border-border px-3" onClick={() => onRemove(path)}>Remove</button>}</div>;
}

function display(value: string | number | boolean | null): string { if (value == null) return "—"; if (typeof value === "boolean") return value ? "True" : "False"; return typeof value === "number" ? value.toLocaleString("en-IN", { maximumFractionDigits: 4 }) : value; }
export default function AdvancedScreener({ result, onRightsBlocked, onInspect }: { result: ResolverResult | null; onRightsBlocked: () => void; onInspect: (listingId: string) => void }) {
  const generation = result?.generation ?? null;
  const pin = generation ? `${generation.envelope.scan_run_id}:${generation.envelope.manifest_sha256}` : null;
  const [screen, setScreen] = useState<ScreenAST>(DEFAULT_SCREEN);
  const [preview, setPreview] = useState<ScreenData | null>(null);
  const [output, setOutput] = useState<{ pin: string; data: ScreenData; source: string } | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [library, setLibrary] = useState<ScreenLibrary>({ records: [], warnings: [], persisted: false });
  const [selectedId, setSelectedId] = useState("");
  const [name, setName] = useState("");
  const [exchange, setExchange] = useState("");
  const [share, setShare] = useState("");
  const [natural, setNatural] = useState("");
  const [draftMessage, setDraftMessage] = useState("");
  const requestEpoch = useRef(0);
  const storage = useMemo(() => { try { return typeof window === "undefined" ? null : window.localStorage; } catch { return null; } }, []);
  useEffect(() => {
    setLibrary(readScreens(storage));
    const params = new URLSearchParams(window.location.search);
    const incoming = params.getAll("screen");
    if (incoming.length) { try { if (incoming.length !== 1) throw new Error("Duplicate screen share parameter"); setScreen(decodeShare(incoming[0])); setDraftMessage("Shared rules loaded for review. Apply explicitly after checking them."); } catch (cause) { setError(cause instanceof Error ? cause.message : "Invalid share link"); } }
  }, [storage]);
  useEffect(() => { requestEpoch.current++; setOutput(null); setBusy(false); }, [pin, result?.mode]);
  useEffect(() => {
    let active = true;
    if (!generation || !pin || result?.mode === "RIGHTS_BLOCKED") { setPreview(null); return; }
    const timer = setTimeout(() => { evaluateScreen(generation, screen).then(value => { if (active) setPreview(value); }).catch(cause => { if (active) { setPreview(null); setError(cause instanceof Error ? cause.message : "Invalid screen"); } }); }, 150);
    return () => { active = false; clearTimeout(timer); };
  }, [generation, pin, screen, result?.mode]);
  const shown = output?.pin === pin ? output : null;
  function invalidate() { requestEpoch.current++; setOutput(null); setBusy(false); setError(null); }
  function edit(path: number[], replacement: ScreenNode) { invalidate(); setScreen(previous => ({ ...previous, root: changeNode(previous.root, path, replacement) })); }
  function remove(path: number[]) { invalidate(); setScreen(previous => ({ ...previous, root: changeNode(previous.root, path, null) })); }
  function update(changes: Partial<ScreenAST>) { invalidate(); setScreen(previous => ({ ...previous, ...changes })); }
  function persist(next: ScreenLibrary) { setLibrary(persistScreens(storage, next.records, next.warnings)); }
  function manage(action: "save" | "load" | "rename" | "duplicate" | "delete") {
    try {
      if (action === "load") { const item = library.records.find(value => value.id === selectedId); if (!item) throw new Error("Select a saved screen"); invalidate(); setScreen(validateScreen(item.screen)); setName(item.name); return; }
      if (action === "save") { const next = saveScreen(library, name, screen); persist(next); setSelectedId(next.records.at(-1)!.id); return; }
      if (!selectedId) throw new Error("Select a saved screen");
      if (action === "rename") persist(renameScreen(library, selectedId, name));
      if (action === "duplicate") persist(duplicateScreen(library, selectedId));
      if (action === "delete") { persist(deleteScreen(library, selectedId)); setSelectedId(""); }
    } catch (cause) { setError(cause instanceof Error ? cause.message : "Saved screen action failed"); }
  }
  async function apply() {
    if (!generation || !pin) return;
    const epoch = ++requestEpoch.current;
    setBusy(true); setError(null); setOutput(null);
    try {
      const checked = validateScreen(screen);
      const local = await evaluateScreen(generation, checked);
      if (epoch !== requestEpoch.current) return;
      if (result?.mode === "LIVE") {
        const remote = await fetchScreen(generation, checked, AbortSignal.timeout(5000));
        if (epoch === requestEpoch.current) setOutput({ pin, data: remote.data, source: "Pinned live API · parity checked against local evaluator" });
      } else if (result?.mode === "STALE_CACHE" || result?.mode === "STATIC_SNAPSHOT") setOutput({ pin, data: local, source: "Verified offline generation · local evaluator" });
      else throw new Error("A complete verified generation is required");
    } catch (cause) {
      if (cause instanceof ScreenRightsError) { onRightsBlocked(); setOutput(null); }
      else if (epoch === requestEpoch.current) setError(cause instanceof Error ? cause.message : "Screen evaluation failed");
    } finally { if (epoch === requestEpoch.current) setBusy(false); }
  }
  function importRules() { try { const incoming = importScreens(exchange); persist({ ...mergeImported(library, incoming.records), warnings: [...library.warnings, ...incoming.warnings] }); setDraftMessage(`Merged ${incoming.records.length} imported definitions; existing saved screens were not changed.`); } catch (cause) { setError(cause instanceof Error ? cause.message : "Import rejected"); } }
  function createShare() { try { const encoded = encodeShare(screen); setShare(`${window.location.origin}/?screen=${encoded}#advanced-screener`); setError(null); } catch (cause) { setError(cause instanceof Error ? cause.message : "Share link unavailable"); } }
  return <section id="advanced-screener" aria-label="Advanced screener" className="space-y-5 rounded-lg border border-border bg-surface p-4 sm:p-5">
    <div><h2 className="text-xl font-semibold">Advanced screener</h2><p className="text-sm text-muted">Versioned rules over one complete synthetic generation. Local saved screens stay on this device. Unknown inputs never pass a comparison.</p></div>
    <RelationshipBridge asKnown={generation?.envelope.published_at} scanRunId={generation?.envelope.scan_run_id} manifest={generation?.envelope.manifest_sha256} />
    {error && <p role="alert" className="rounded border border-bear/40 p-3 text-sm">{error}</p>}
    <p className="text-sm text-muted" aria-live="polite">{!generation || result?.mode === "PARTIAL" || result?.mode === "NO_DATA" || result?.mode === "RIGHTS_BLOCKED" ? result?.mode === "RIGHTS_BLOCKED" ? "Data rights blocked; screening withheld." : result?.mode === "PARTIAL" ? "Partial generation; screening withheld." : "A complete verified generation is unavailable." : "Rules apply only to this complete verified generation."}</p>
      <div className="space-y-3"><RuleEditor node={screen.root} path={[]} onChange={edit} onRemove={remove} depth={1} canRemove={false} />
        <div role="group" aria-label="Rule summary" className="flex flex-wrap gap-2">{ruleChips(screen.root).map((chip, index) => <span key={`${index}-${chip}`} className="rounded-full border border-border bg-surface-2 px-3 py-1 text-xs">{chip}</span>)}</div>
        <div className="flex flex-wrap gap-3 text-sm"><label>Rank within<select value={screen.rank_scope} onChange={event => update({ rank_scope: event.target.value as ScreenAST["rank_scope"] })} className="ml-2 min-h-11 rounded border border-border bg-surface px-2"><option value="UNIVERSE">Complete pinned universe</option><option value="SECTOR">Raw P05 sector label (unverified)</option></select></label><label>Sort by<select value={screen.sort[0].field} onChange={event => update({ sort: [{ field: event.target.value, direction: screen.sort[0].direction }] })} className="ml-2 min-h-11 rounded border border-border bg-surface px-2">{fields.map(([field]) => <option key={field}>{field}</option>)}</select></label><label>Direction<select value={screen.sort[0].direction} onChange={event => update({ sort: [{ ...screen.sort[0], direction: event.target.value as "asc" | "desc" }] })} className="ml-2 min-h-11 rounded border border-border bg-surface px-2"><option value="desc">Descending</option><option value="asc">Ascending</option></select></label><label>Maximum results<input type="number" min="1" max={SCREEN_LIMITS.limit} value={screen.limit} onChange={event => update({ limit: Number(event.target.value) })} className="ml-2 min-h-11 w-24 rounded border border-border bg-surface px-2" /></label></div>
        <fieldset className="rounded border border-border p-3"><legend className="text-sm font-semibold">Custom columns</legend><div className="grid gap-2 sm:grid-cols-2 lg:grid-cols-3">{fields.map(([field, spec]) => <label key={field} className="flex min-h-11 items-center gap-2 text-sm"><input type="checkbox" checked={screen.columns.includes(field)} onChange={event => update({ columns: event.target.checked ? [...screen.columns, field] : screen.columns.filter(item => item !== field) })} />{fieldLabel(field)} <span className="text-muted">({spec.unit})</span></label>)}</div></fieldset>
        {preview && generation && <p className="text-sm text-muted" aria-live="polite">Preview: {preview.total} match · {preview.eligible} eligible payload listings · {preview.excluded} false · {preview.unknown} unknown · {generation.envelope.quality.expected_count - preview.eligible} excluded expected listings. {result?.mode === "STALE_CACHE" || result?.mode === "STATIC_SNAPSHOT" ? "Offline generation; original session retained." : "Live pinned fixture generation."}</p>}
        <button type="button" disabled={busy || !preview} onClick={() => void apply()} className="min-h-11 rounded bg-accent px-4 font-semibold text-bg disabled:bg-surface-3 disabled:text-muted">{busy ? "Evaluating…" : "Apply screen"}</button>
      </div>
      {shown && generation && <div className="space-y-2"><p className="break-words text-sm text-muted">{shown.source} · run {generation.envelope.scan_run_id} · session {generation.envelope.as_of_session_date} · universe {generation.envelope.universe_revision_id} · method {generation.envelope.method_version} · rule SHA256 {shown.data.rule_hash} · {shown.data.rank_basis}</p><p className="text-sm">{shown.data.total} matches ({shown.data.items.length} displayed); {shown.data.eligible} eligible; {shown.data.excluded} false; {shown.data.unknown} unknown. Values and ranks use the displayed generation only.</p><MonitorBridge label="Add displayed matches to a watchlist" entries={shown.data.items.map(r => ({ ticker: r.item.ticker, listing_id: r.item.listing_id }))} /><p className="text-xs text-muted">Turnover and one-observation return use chart bars exactly as supplied. The synthetic contract does not assert split adjustment or the volume unit, so they are descriptive screening values, not traded-value or adjusted-return statements.</p>{shown.data.items.length ? <div role="region" aria-label="Screen results, scroll for columns" tabIndex={0} className="overflow-x-auto"><table className="min-w-[650px] w-full text-sm"><caption className="sr-only">Pinned screen results with explicit units and missing values</caption><thead><tr>{shown.data.columns.map(field => <th key={field} scope="col" className="p-2 text-left">{fieldLabel(field)} ({SCREEN_FIELDS[field].unit})</th>)}<th scope="col" className="p-2">Stock</th></tr></thead><tbody>{shown.data.items.map(row => <tr key={row.item.listing_id} className="border-t border-border">{shown.data.columns.map(field => <td key={field} className="break-words p-2">{display(row.values[field])}</td>)}<td className="p-2"><button type="button" className="min-h-11 text-accent underline" onClick={() => onInspect(row.item.listing_id)}>Inspect {row.item.ticker}</button></td></tr>)}</tbody></table></div> : <p>No listings match. Missing inputs and false rules are counted above.</p>}</div>}
    <div className="space-y-3 border-t border-border pt-4"><h3 className="font-semibold">Saved screens on this device</h3><p className="text-xs text-muted">Definitions only; no market rows are exported or synchronized.</p><div className="flex flex-wrap gap-2 text-sm"><label>Screen name<input value={name} onChange={event => setName(event.target.value)} maxLength={80} className="ml-2 min-h-11 rounded border border-border bg-surface px-2" /></label><label>Saved<select value={selectedId} onChange={event => { setSelectedId(event.target.value); const found = library.records.find(item => item.id === event.target.value); if (found) setName(found.name); }} className="ml-2 min-h-11 max-w-48 rounded border border-border bg-surface px-2"><option value="">Select a screen</option>{library.records.map(item => <option key={item.id} value={item.id}>{item.name}</option>)}</select></label></div><div className="flex flex-wrap gap-2">{(["save", "load", "rename", "duplicate", "delete"] as const).map(action => <button key={action} type="button" onClick={() => manage(action)} className="min-h-11 rounded border border-border px-3 text-sm">{action[0].toUpperCase() + action.slice(1)}</button>)}</div>{hasLegacyBackup(storage) && <button type="button" className="min-h-11 rounded border border-border px-3 text-sm" onClick={() => { try { setLibrary(restoreLegacyScreens(storage)); setSelectedId(""); } catch (cause) { setError(cause instanceof Error ? cause.message : "Rollback failed"); } }}>Restore legacy definitions</button>}{library.warnings.map((warning, i) => <p key={i} role="alert" className="text-sm text-warn">{warning}</p>)}<p className="text-xs text-muted">{library.records.length} local screens · {library.persisted ? "saved to this browser" : "in-memory recovery mode"} · key {SAVED_KEY}</p>
      <details className="text-sm"><summary className="min-h-11 cursor-pointer py-2">Import, export and share rules</summary><div className="space-y-2"><label className="block">JSON definitions<textarea value={exchange} onChange={event => setExchange(event.target.value)} rows={4} className="mt-1 w-full rounded border border-border bg-surface p-2" /></label><div className="flex flex-wrap gap-2"><button type="button" onClick={importRules} className="min-h-11 rounded border border-border px-3">Import definitions</button><button type="button" onClick={() => { try { setExchange(exportScreens(library)); } catch (cause) { setError(cause instanceof Error ? cause.message : "Export unavailable"); } }} className="min-h-11 rounded border border-border px-3">Show export JSON</button><button type="button" onClick={createShare} className="min-h-11 rounded border border-border px-3">Create share link</button></div>{share && <label className="block">Reviewable rule link<input readOnly value={share} onFocus={event => event.target.select()} className="mt-1 w-full rounded border border-border bg-surface p-2" /></label>}</div></details>
      <details className="text-sm"><summary className="min-h-11 cursor-pointer py-2">Optional local language draft</summary><p className="text-muted">Supported example: “price &gt;= 100 INR and composite score &gt;= 60 points”. No external AI is called.</p><label className="block">Request<input value={natural} onChange={event => setNatural(event.target.value)} maxLength={256} className="mt-1 w-full rounded border border-border bg-surface p-2" /></label><button type="button" onClick={() => { const draft = draftScreenFromText(natural); setDraftMessage(draft.explanation); if (draft.state === "REVIEW_REQUIRED") { invalidate(); setScreen(draft.screen); } }} className="mt-2 min-h-11 rounded border border-border px-3">Draft rules for review</button></details>{draftMessage && <p aria-live="polite" className="text-sm text-muted">{draftMessage}</p>}
    </div>
  </section>;
}
