"use client";

import { useEffect, useState } from "react";
import { fetchOperations, type OperationsReceipt } from "@/lib/v2legacy";

const STATE_WORDS: Record<string, string> = {
  PENDING: "not final yet", OPEN: "window open", ISSUED: "issued on time", ISSUED_PARTIAL: "issued, incomplete", ISSUED_LATE: "issued after the entry was known",
  ABSTAINED: "run, nothing issued", MISSED: "missed (never backfilled)",
};

/** Read-only operational receipt of the weekly return-range stream: scheduled weeks, attempts, issues, misses and issue-time support. No outcome is read. */
export default function OperationsPanel() {
  const [r, setR] = useState<OperationsReceipt | null>(null);
  const [err, setErr] = useState(false);
  useEffect(() => {
    let live = true;
    fetchOperations().then(x => live && setR(x)).catch(() => live && setErr(true));
    return () => { live = false; };
  }, []);
  if (err) return <p className="text-sm text-muted" data-testid="operations-error">The operations receipt could not be loaded.</p>;
  if (!r) return null;
  const weeks = r.weeks.slice(-8).reverse();
  return (
    <section aria-label="Weekly operations" className="space-y-2" data-testid="operations">
      <h2 className="text-lg font-semibold">Weekly return-range issues</h2>
      <p className="text-sm">Scheduled weekly opportunities since {r.first_origin}: {r.scheduled_opportunities}. Issued on time {r.tally.ISSUED}, incomplete {r.tally.ISSUED_PARTIAL}, late {r.tally.ISSUED_LATE}, run but not issued {r.tally.ABSTAINED}, missed {r.tally.MISSED}{r.confirmation_counts ? `; counted toward the confirmation ${r.confirmation_counts.counted_weeks ?? 0} of ${r.confirmation_counts.sample ?? 26} (decision not before ${r.confirmation_counts.earliest_decision ?? "2027-06-14"})` : ""}.</p>
      {weeks.length > 0 && (
        <div role="region" aria-label="Weekly issues, scroll for more columns" tabIndex={0} className="overflow-x-auto rounded border border-border">
          <table className="w-full min-w-[520px] text-left text-sm">
            <caption className="sr-only">Scheduled weekly origins and what happened, newest first</caption>
            <thead><tr className="border-b border-border"><th scope="col" className="p-2">Weekly origin</th><th scope="col" className="p-2">State</th><th scope="col" className="p-2">Attempts</th><th scope="col" className="p-2">Names, all four models</th></tr></thead>
            <tbody>{weeks.map(w => (
              <tr key={w.origin} className="border-b border-border" data-state={w.state}>
                <th scope="row" className="p-2 font-medium tabular-nums">{w.origin} <span className="font-normal text-muted">({w.weekday.slice(0, 3)})</span></th>
                <td className="p-2">{STATE_WORDS[w.state] ?? w.state}</td>
                <td className="p-2 tabular-nums">{w.attempts}</td>
                <td className="p-2 tabular-nums">{w.support ? `${w.support.four_leg_common} of ${w.support.eligible}${w.support.meets_registered_four_leg_floor_95pct ? "" : " (below 95%)"}` : "—"}</td>
              </tr>))}</tbody>
          </table>
        </div>
      )}
      {r.midweek_issues_not_counted.length > 0 && <p className="text-xs text-muted">Manual midweek issues (kept, never counted): {r.midweek_issues_not_counted.join(", ")}.</p>}
      <p className="text-xs text-muted">{r.sealed}.</p>
    </section>
  );
}
