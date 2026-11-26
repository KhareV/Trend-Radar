import type { LeaderboardRow } from "@/lib/types";
import { TrendingUp, TrendingDown, Activity, LineChart } from "lucide-react";

/**
 * Compact "market breadth" stat strip — five at-a-glance gauges across the
 * displayed legacy cohort. This is descriptive of the returned rows only;
 * the v1 response does not prove complete universe membership.
 */

function pct(n: number, d: number): string {
  if (d === 0) return "—";
  return `${Math.round((n / d) * 100)}%`;
}

export default function MarketBreadth({ rows }: { rows: LeaderboardRow[] }) {
  const ttKnown = rows.filter(r => r.trend_template_pass != null);
  const proximityKnown = rows.filter(r => r.high_proximity != null);
  const changeKnown = rows.filter(r => r.pct_change_1d != null);
  const scored = rows.filter(r => r.composite_score != null);
  const aboveMa50          = ttKnown.filter(r => !!r.trend_template_pass).length;
  const within25Of52High   = proximityKnown.filter(r => r.high_proximity! >= 0.75).length;
  const advancers          = changeKnown.filter(r => r.pct_change_1d! > 0).length;
  const decliners          = changeKnown.filter(r => r.pct_change_1d! < 0).length;
  const vcpCount           = rows.filter((r) => !!r.vcp_detected).length;
  const avgScore           = scored.length ? scored.reduce((s, r) => s + r.composite_score!, 0) / scored.length : null;

  const stats = [
    {
      icon: LineChart,
      label: "Pass Trend Template",
      value: pct(aboveMa50, ttKnown.length),
      note: `${aboveMa50} of ${ttKnown.length} measured`,
      tint: "bg-bull/10 text-bull",
    },
    {
      icon: Activity,
      label: "Within 25% of 52w High",
      value: pct(within25Of52High, proximityKnown.length),
      note: `${within25Of52High} of ${proximityKnown.length} measured`,
      tint: "bg-accent/10 text-accent",
    },
    {
      icon: TrendingUp,
      label: "Advancers",
      value: pct(advancers, changeKnown.length),
      note: `${advancers} ↑ / ${decliners} ↓ · ${changeKnown.length} measured`,
      tint: advancers >= decliners ? "bg-bull/10 text-bull" : "bg-bear/10 text-bear",
    },
    {
      icon: TrendingDown,
      label: "VCP setups",
      value: String(vcpCount),
      note: "active patterns",
      tint: "bg-accent-2/10 text-accent-2",
    },
    {
      icon: Activity,
      label: "Avg composite",
      value: avgScore == null ? "—" : avgScore.toFixed(1),
      note: `${scored.length} scored rows · out of 100`,
      tint: "bg-gold/10 text-gold",
    },
  ];

  return (
    <section aria-label={process.env.NEXT_PUBLIC_TR_UNIFIED === "1" ? "Metrics for the stocks shown" : "Metrics for displayed legacy rows only"} className="fade-up fade-up-1 grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-5">
      {stats.map((s) => (
        <div
          key={s.label}
          className="flex min-w-0 flex-col gap-1 rounded-xl border border-border bg-surface px-4 py-3 shadow-card"
        >
          <div className="flex items-center gap-1.5 text-xs font-medium uppercase tracking-[0.08em] text-muted">
            <s.icon className="h-3 w-3" />
            <span className="truncate">{s.label}</span>
          </div>
          <span className={`text-xl font-semibold tabular-nums leading-tight ${s.tint.split(" ")[1]}`}>
            {s.value}
          </span>
          <span className="truncate text-xs text-muted">{s.note}</span>
        </div>
      ))}
    </section>
  );
}
