"use client";
import { useEffect, useState } from "react";
import RelationshipPanel from "@/components/v2/RelationshipPanel";
import type { RelationshipRequest } from "@/lib/v2/relationships";
import { utc } from "@/lib/v2/validation";
export default function RelationshipExplorer() {
  const [entity, setEntity] = useState("macro:crude"), [time, setTime] = useState("");
  const [hops, setHops] = useState(2), [error, setError] = useState(""), [current, setCurrent] = useState(true);
  const [pin, setPin] = useState<{ scan_run_id: string; manifest_sha256: string } | null>(null);
  const [selection, setSelection] = useState<RelationshipRequest | null>(null);
  useEffect(() => {
    const params = new URLSearchParams(window.location.search), root = params.get("entity_id") ?? "macro:crude", given = params.get("as_known_at"), cutoff = given ?? new Date().toISOString();
    try {
      utc(cutoff); if (!/^(macro|sector|issuer):[A-Za-z0-9_.:-]{1,120}$/.test(root)) throw new Error("Invalid entity");
      const scan = params.get("scan_run_id"), manifest = params.get("manifest_sha256");
      if (params.getAll("entity_id").length > 1 || params.getAll("as_known_at").length > 1 || params.getAll("scan_run_id").length > 1 || params.getAll("manifest_sha256").length > 1 || Boolean(scan) !== Boolean(manifest) || scan && (!/^[A-Za-z0-9_.:-]{1,128}$/.test(scan) || !/^[a-f0-9]{64}$/.test(manifest!))) throw new Error("Invalid generation pin");
      const generationPin = scan && manifest ? { scan_run_id: scan, manifest_sha256: manifest } : null;
      setPin(generationPin); setEntity(root); setTime(cutoff.slice(0, 19)); setCurrent(given === null); setSelection({ entity_id: root, ...(given === null ? {} : { as_known_at: cutoff }), max_hops: 2, max_nodes: 30, ...generationPin });
    } catch { setError("Invalid relationship link. Enter a canonical entity and valid UTC time."); setTime(new Date().toISOString().slice(0, 16)); }
  }, []);
  function apply(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    try {
      if (!/^(macro|sector|issuer):[A-Za-z0-9_.:-]{1,120}$/.test(entity)) throw new Error("Choose a canonical macro, sector or issuer ID; names and aliases are not guessed.");
      const cutoff = current ? undefined : utc(time.length === 16 ? `${time}:00Z` : `${time}Z`); setSelection({ entity_id: entity, ...(cutoff ? { as_known_at: cutoff } : {}), max_hops: hops, max_nodes: 30, ...pin }); setError("");
    } catch (cause) { setSelection(null); setError(cause instanceof Error ? cause.message : "Invalid relationship selection."); }
  }
  return <div className="min-w-0 space-y-5">
    <header className="space-y-2"><h1 className="text-2xl font-semibold">Macro and sector relationships</h1><p className="text-sm text-muted">Private synthetic fixture research. Sourced issuer exposures and general sector hypotheses have different evidence grades. Correlation does not establish a customer or supplier relationship. No forecast, revenue sensitivity or investment recommendation is inferred.</p></header>
    <form onSubmit={apply} className="flex min-w-0 flex-wrap items-end gap-3 rounded border border-border bg-surface p-4">
      <label className="flex min-w-0 flex-1 flex-col gap-1 text-sm">Canonical entity ID<input value={entity} onChange={event => setEntity(event.target.value)} maxLength={128} aria-invalid={Boolean(error)} aria-describedby={error ? "relationship-error" : undefined} className="min-h-11 min-w-0 rounded border border-border bg-surface-2 px-3" list="relationship-roots" /><datalist id="relationship-roots"><option value="macro:crude" /><option value="macro:usd_inr" /><option value="sector:AIRLINES" /><option value="sector:TECH" /></datalist></label>
      <label className="flex flex-col gap-1 text-sm">View<select value={current ? "current" : "asof"} onChange={event => setCurrent(event.target.value === "current")} className="min-h-11 rounded border border-border bg-surface-2 px-3"><option value="current">Current knowledge</option><option value="asof">As known at a past time</option></select></label>
      <label className="flex min-w-0 max-w-full flex-col gap-1 text-sm">Known as of (UTC)<input type="datetime-local" step={1} required={!current} disabled={current} value={time} onChange={event => setTime(event.target.value)} className="min-h-11 min-w-0 max-w-full rounded border border-border bg-surface-2 px-3" /></label>
      <label className="flex flex-col gap-1 text-sm">Hops<select value={hops} onChange={event => setHops(Number(event.target.value))} className="min-h-11 rounded border border-border bg-surface-2 px-3"><option value={1}>First hop</option><option value={2}>First and second hop</option></select></label>
      <button type="submit" className="min-h-11 rounded border border-border px-3 text-sm">Explore relationships</button><p className="w-full text-sm text-muted">Queries stop at 30 vertices and two hops. Unsupported expansion is withheld. Use an exact sector ID; overlapping aliases do not establish identity.</p>
    </form>
    {error && <p id="relationship-error" role="alert" className="break-words text-sm text-warn">{error}</p>}
    {selection && <RelationshipPanel request={selection} />}
  </div>;
}
