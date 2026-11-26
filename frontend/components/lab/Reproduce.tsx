"use client";
import { reproduce, type Reproduction } from "@/lib/lab/api";
import { Alert, btn, Live, useLatest } from "./ui";

/** Recomputes a stored result from the locked inputs on the server and reports whether the hashes match. It never reveals a window that has not been evaluated. */
export default function ReproduceButton({ id, target, label, online }: { id: string; target: string; label: string; online: boolean }) {
  const [r, run] = useLatest<Reproduction>();
  const x = r.data;
  const text = r.phase === "loading" ? "Recomputing on the server…" : x ? (!x.reproducible ? `Cannot be reproduced now: ${x.reasons.map(s => s.replaceAll("_", " ").toLowerCase()).join(", ") || "inputs changed"}.` : x.match ? `Match: the recomputed result hash equals the stored one (${x.stored_hash?.slice(0, 16)}…).` : `MISMATCH: stored ${x.stored_hash?.slice(0, 16)}… but recomputed ${x.recomputed_hash?.slice(0, 16)}….`) : "";
  return <span className="inline-flex min-w-0 flex-col gap-1">
    <button type="button" className={btn} disabled={!online || r.phase === "loading"} onClick={() => void run(s => reproduce(id, target, s))}>{label}</button>
    <Live>{text}</Live><Alert>{r.phase === "error" ? r.error?.text : ""}</Alert>
  </span>;
}
