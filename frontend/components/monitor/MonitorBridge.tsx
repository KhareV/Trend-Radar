"use client";
import Link from "next/link";
import { useState } from "react";
import { useLocal, useMessage } from "./ui";

const enabled = process.env.NEXT_PUBLIC_TR_V2_ENABLED === "1" && process.env.NEXT_PUBLIC_TR_V2_MONITOR === "1";

/** Adds already identity-resolved listings to a local watchlist. It sends nothing anywhere and is absent unless the monitor flag is on. */
export default function MonitorBridge(props: { entries: { ticker: string; listing_id: string }[]; label?: string }) {
  return enabled && props.entries.length > 0 ? <Bridge {...props} /> : null;                       // flag off: no hook runs, so local storage is never touched
}

function Bridge({ entries, label = "Add to a watchlist" }: { entries: { ticker: string; listing_id: string }[]; label?: string }) {
  const { store, state, readOnly } = useLocal();
  const [target, setTarget] = useState(""), [message, setMessage] = useMessage();
  const list = state.lists[target] ? target : state.default_list;
  function add() {
    let failed = false;
    for (const entry of entries.slice(0, 200)) {
      const r = store.mutate(store.edit.addEntry(list, { ticker: entry.ticker, listing_id: entry.listing_id }));
      if (!r.ok) { failed = true; setMessage(r.error === "QUOTA_EXCEEDED" ? "Browser storage is full: not saved." : r.detail === "LIST_FULL" ? "That watchlist is full." : `Not added (${r.detail ?? r.error}).`); break; }
    }
    if (!failed) setMessage(`${Math.min(entries.length, 200)} listing${entries.length === 1 ? "" : "s"} added to “${state.lists[list].name}” (this browser only).`);
  }
  return <div className="flex flex-wrap items-end gap-2 text-sm" role="group" aria-label="Monitor these stocks">
    <label className="flex flex-col gap-1">Watchlist<select className="min-h-11 rounded border border-border bg-surface-2 px-3" value={list} onChange={e => setTarget(e.target.value)}>{state.order.map(id => <option key={id} value={id}>{state.lists[id].name}</option>)}</select></label>
    <button type="button" className="min-h-11 rounded border border-border bg-surface-2 px-3" disabled={readOnly} onClick={add}>{label}{entries.length > 1 ? ` (${Math.min(entries.length, 200)})` : ""}</button>
    <Link href="/monitor" className="inline-flex min-h-11 items-center text-accent underline">Open Monitor</Link>
    <span role="status" aria-live="polite" className="break-words text-muted">{message}</span>
  </div>;
}
