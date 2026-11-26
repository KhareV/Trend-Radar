"use client";
import { useEffect, useId, useRef, useState } from "react";
import { LIMITS } from "@/lib/monitor/types";
import { Badge, Live, Section, Status, applied, btn, field, useLocal, useMessage } from "./ui";

export interface Row { listing_id: string; ticker: string }
/** Local-first watchlists: create, rename, duplicate, tag, delete, resolve identities, back up and restore. */
export default function Lists({ rows, identities, selected, onSelect, online }: { rows: Row[]; identities: "LOADING" | "READY" | "UNAVAILABLE"; selected: string; onSelect: (id: string) => void; online: boolean }) {
  const { store, state, status, unsaved, error, backups, readOnly } = useLocal();
  const [name, setName] = useState(""), [message, setMessage] = useMessage(), [ticker, setTicker] = useState(""), [tags, setTags] = useState(""), [confirm, setConfirm] = useState(false), [importText, setImportText] = useState(""), [renaming, setRenaming] = useState<string | null>(null);
  const listId = useId();
  const list = state.lists[selected] ?? state.lists[state.default_list];
  const keepRef = useRef<HTMLButtonElement>(null), renameRef = useRef<HTMLInputElement>(null), renameButton = useRef<HTMLButtonElement>(null), deleteButton = useRef<HTMLButtonElement>(null);
  useEffect(() => { setConfirm(false); setRenaming(null); }, [list.id]);                                  // a pending confirmation never carries over to another list
  useEffect(() => { if (confirm) keepRef.current?.focus(); }, [confirm]);
  useEffect(() => { if (renaming !== null) renameRef.current?.focus(); }, [renaming]);
  const edit = (op: Parameters<typeof store.mutate>[0], ok: string) => {
    const result = store.mutate(op), a = applied(result);
    setMessage(result.ok ? ok : a.applied ? "Browser storage is unavailable or full: this change is kept on this page only and is NOT saved. Download a backup below." : result.error === "READ_ONLY_INCOMPATIBLE" ? "These lists were written by a newer version and are read-only here." : `Not changed (${result.detail ?? result.error}).`);
    return a.applied;
  };
  const unresolved = list.entries.filter(e => e.identity === "UNRESOLVED").length;
  return <Section id="lists" title="Watchlists" hint="Saved in this browser only. No account, no cloud sync. Names, tags, notes and theses are never sent anywhere.">
    {status === "MIGRATED" && <Status>Your earlier watchlist was migrated. Tickers are not identities, so {unresolved} entr{unresolved === 1 ? "y is" : "ies are"} marked unresolved until matched to a published generation. A verbatim backup was kept.</Status>}
    {status === "RECOVERED_FROM_CORRUPTION" && <Status alert>Saved data could not be read and was moved aside, not deleted. {backups.length ? "Restore a backup below." : "No backup could be written."}</Status>}
    {status === "INCOMPATIBLE_NEWER_VERSION" && <Status alert>These lists were written by a newer version of the app. They are shown read-only and will not be overwritten.</Status>}
    {unsaved && <Status alert>Not saved: {error === "QUOTA_EXCEEDED" ? "browser storage is full" : "browser storage is unavailable"}. Your latest changes exist on this page only. Export a backup now.</Status>}
    {!online && <Status>Offline: lists work locally; server evaluation is unavailable.</Status>}
    <div className="flex flex-wrap items-end gap-3">
      <label className="flex min-w-0 flex-col gap-1 text-sm" htmlFor={listId}>Watchlist
        <select id={listId} className={field} value={list.id} onChange={e => onSelect(e.target.value)}>{state.order.map(id => <option key={id} value={id}>{state.lists[id].name} ({state.lists[id].entries.length})</option>)}</select>
      </label>
      <form className="flex flex-wrap items-end gap-2" onSubmit={e => { e.preventDefault(); if (edit(store.edit.createList(name), `Created “${name.trim()}”.`)) { setName(""); onSelect(store.getSnapshot().state.order.at(-1)!); } }}>
        <label className="flex flex-col gap-1 text-sm">New watchlist name<input className={field} value={name} maxLength={LIMITS.nameChars} onChange={e => setName(e.target.value)} required /></label>
        <button type="submit" className={btn} disabled={readOnly}>Create watchlist</button>
      </form>
    </div>
    <div className="flex flex-wrap gap-2" role="group" aria-label={`Manage ${list.name}`}>
      <button type="button" className={btn} disabled={readOnly} ref={renameButton} onClick={() => setRenaming(list.name)}>Rename</button>
      <button type="button" className={btn} disabled={readOnly} onClick={() => { if (edit(store.edit.duplicateList(list.id, `${list.name} copy`.slice(0, LIMITS.nameChars)), "Duplicated; you are now viewing the copy.")) onSelect(store.getSnapshot().state.order.at(-1)!); }}>Duplicate</button>
      <button type="button" className={btn} disabled={readOnly} onClick={() => edit(store.edit.setDefault(list.id), "This is now the list the star buttons use.")} aria-pressed={state.default_list === list.id}>{state.default_list === list.id ? "Star-button list" : "Use for star buttons"}</button>
      {!confirm ? <button type="button" ref={deleteButton} className={btn} disabled={readOnly || state.order.length === 1} onClick={() => setConfirm(true)}>Delete…</button>
        : <><button type="button" className={`${btn} border-warn text-warn`} onClick={() => { edit(store.edit.deleteList(list.id), "Deleted with its theses and rules. The previous state was kept as an automatic backup: see “Backup and recovery” below to restore it."); setConfirm(false); onSelect(state.default_list); setTimeout(() => document.getElementById(listId)?.focus(), 0); }}>Confirm delete “{list.name}” and its theses and rules</button><button type="button" ref={keepRef} className={btn} onClick={() => { setConfirm(false); setTimeout(() => deleteButton.current?.focus(), 0); }}>Keep it</button></>}
    </div>
    {renaming !== null && <form className="flex flex-wrap items-end gap-2" onSubmit={e => { e.preventDefault(); if (edit(store.edit.renameList(list.id, renaming), "Renamed.")) { setRenaming(null); setTimeout(() => renameButton.current?.focus(), 0); } }}>
      <label className="flex min-w-0 flex-col gap-1 text-sm">New name for this watchlist<input ref={renameRef} className={field} value={renaming} maxLength={LIMITS.nameChars} onChange={e => setRenaming(e.target.value)} required /></label>
      <button type="submit" className={btn}>Save name</button><button type="button" className={btn} onClick={() => { setRenaming(null); setTimeout(() => renameButton.current?.focus(), 0); }}>Cancel</button></form>}
    <form className="flex flex-wrap items-end gap-2" onSubmit={e => { e.preventDefault(); edit(store.edit.setTags(list.id, tags.split(",").filter(t => t.trim())), "Tags saved."); }}>
      <label className="flex min-w-0 flex-col gap-1 text-sm">Tags (comma separated)<input className={field} value={tags} placeholder={list.tags.join(", ") || "e.g. banks, long-term"} onChange={e => setTags(e.target.value)} /></label>
      <button type="submit" className={btn} disabled={readOnly}>Save tags</button>
      {list.tags.length > 0 && <span className="flex flex-wrap gap-1" aria-label="Current tags">{list.tags.map(t => <Badge key={t}>{t}</Badge>)}</span>}
    </form>
    <form className="flex flex-wrap items-end gap-2" onSubmit={e => { e.preventDefault(); const row = rows.find(r => r.ticker.toLowerCase() === ticker.trim().toLowerCase() || r.listing_id === ticker.trim()); if (edit(store.edit.addEntry(list.id, { ticker: row?.ticker ?? ticker.trim(), listing_id: row?.listing_id ?? null }), row ? `Added ${row.listing_id}.` : "Added by ticker only: identity unresolved.")) setTicker(""); }}>
      <label className="flex min-w-0 flex-col gap-1 text-sm">Add a stock (ticker or listing ID)<input className={field} list="monitor-rows" value={ticker} onChange={e => setTicker(e.target.value)} maxLength={64} required /></label>
      <datalist id="monitor-rows">{rows.slice(0, 500).map(r => <option key={r.listing_id} value={r.ticker}>{r.listing_id}</option>)}</datalist>
      <button type="submit" className={btn} disabled={readOnly || identities === "LOADING"}>{identities === "LOADING" ? "Loading identities…" : "Add"}</button>
      <button type="button" className={btn} disabled={readOnly || !unresolved || !rows.length} onClick={() => edit(store.edit.resolveEntries(list.id, rows), "Matched what could be matched exactly; ambiguous or unknown tickers stay unresolved.")}>Match {unresolved} unresolved to the current generation</button>
    </form>
    <Live>{message}</Live>
    {list.entries.length === 0 ? <p className="text-sm text-muted">This watchlist is empty. Star a stock anywhere in the app, or add one above.</p> :
      <div role="region" aria-label={`Entries of ${list.name}`} tabIndex={0} className="max-w-full overflow-x-auto rounded border border-border"><table className="w-full min-w-[480px] text-left text-sm"><caption className="p-3 text-left">{list.entries.length} of {LIMITS.entries} entries. “Unresolved” means only a ticker is known; it cannot be monitored until it matches exactly one listing.</caption>
        <thead><tr><th scope="col" className="p-3">Ticker</th><th scope="col" className="p-3">Identity</th><th scope="col" className="p-3">Actions</th></tr></thead>
        <tbody>{list.entries.map(e => <tr key={`${e.ticker}:${e.listing_id}`} className="border-t border-border"><th scope="row" className="break-all p-3 font-normal">{e.ticker}</th>
          <td className="break-all p-3">{e.identity === "RESOLVED" ? <>Resolved to <span className="font-mono">{e.listing_id}</span></> : <Badge>Unresolved — ticker only</Badge>}</td>
          <td className="p-3"><button type="button" className={btn} disabled={readOnly} aria-label={`Remove ${e.ticker}`} onClick={() => { edit(store.edit.removeEntry(list.id, e.ticker, e.listing_id), `Removed ${e.ticker}.`); setTimeout(() => document.getElementById("lists-h")?.focus(), 0); }}>Remove</button></td></tr>)}</tbody></table></div>}
    <details className="rounded border border-border p-3"><summary className="min-h-11 cursor-pointer py-2">Backup and recovery</summary>
      <div className="space-y-3 pt-2 text-sm"><p className="text-muted">Backup files omit the server workspace key; restoring keeps this browser’s key and never switches server consent on.</p>
        <button type="button" className={btn} onClick={() => { const url = URL.createObjectURL(new Blob([store.exportJson()], { type: "application/json" })); const a = document.createElement("a"); a.href = url; a.download = "trendradar-monitor-backup.json"; a.click(); URL.revokeObjectURL(url); }}>Download a backup file</button>
        <label className="flex flex-col gap-1">Restore from a backup file (replaces these lists)<textarea className={`${field} min-h-24 font-mono`} value={importText} onChange={e => setImportText(e.target.value)} placeholder="Paste the contents of a backup file" /></label>
        <button type="button" className={btn} disabled={readOnly || !importText} onClick={() => { if (!window.confirm("Replace ALL watchlists, theses and rules in this browser with this file? A copy of the current state is kept first. Server consent is switched off and must be given again.")) return; const r = store.importJson(importText); setMessage(r.ok ? "Backup restored; server consent was switched off. The previous state was kept as an automatic backup." : `Backup refused (${r.error === "INVALID" ? r.detail ?? "invalid" : r.error}).`); if (r.ok) { setImportText(""); setTimeout(() => document.getElementById("lists-h")?.focus(), 0); } }}>Restore</button>
        {backups.length > 0 && <div><p>Automatic backups kept in this browser:</p><ul className="space-y-1">{backups.map(k => <li key={k} className="flex flex-wrap items-center gap-2"><span className="break-all font-mono text-xs">{k.replace("trendradar.monitor.v2.backup.", "")}</span><button type="button" className={btn} onClick={() => { if (!window.confirm("Replace ALL watchlists, theses and rules in this browser with this backup? A copy of the current state is kept first. Server consent is switched off.")) return; const r = store.restoreBackup(k); setMessage(r.ok ? "Backup restored; server consent was switched off." : "That backup could not be read."); if (r.ok) setTimeout(() => document.getElementById("lists-h")?.focus(), 0); }}>Restore</button></li>)}</ul></div>}
      </div></details>
  </Section>;
}
