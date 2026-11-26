"use client";
import { Region, Th } from "./ui";

export interface Series { name: string; values: (number | null)[]; dash?: string; width?: number }
const W = 640, H = 220, PL = 56, PR = 12, PT = 12, PB = 28;
function scale(vals: number[], pad = 0.05) { let lo = Math.min(...vals), hi = Math.max(...vals); if (lo === hi) { lo -= 1; hi += 1; } const d = (hi - lo) * pad; return [lo - d, hi + d] as const; }
const tick = (v: number) => (Math.abs(v) >= 1000 ? v.toFixed(0) : Math.abs(v) >= 1 ? v.toFixed(2) : v.toPrecision(3));

/** Neutral line or bar chart (no good/bad colours): series differ by dash pattern and are named in the legend and the data table. */
export function Chart({ title, summary, labels, series, bars = false, fmt = tick, zero = false }: { title: string; summary: string; labels: string[]; series: Series[]; bars?: boolean; fmt?: (v: number) => string; zero?: boolean }) {
  const all = series.flatMap(s => s.values.filter((v): v is number => v !== null));
  if (!labels.length || !all.length) return <p className="text-sm text-muted">{title}: nothing to plot.</p>;
  const [lo, hi] = scale(zero ? [...all, 0] : all), n = labels.length;
  const x = (i: number) => PL + (n === 1 ? (W - PL - PR) / 2 : (i / (n - 1)) * (W - PL - PR)), y = (v: number) => PT + (1 - (v - lo) / (hi - lo)) * (H - PT - PB);
  const path = (s: Series) => { let d = "", pen = false; s.values.forEach((v, i) => { if (v === null) { pen = false; return; } d += `${pen ? "L" : "M"}${x(i).toFixed(1)} ${y(v).toFixed(1)}`; pen = true; }); return d; };
  const bw = Math.max(2, Math.min(24, (W - PL - PR) / Math.max(n, 1) * 0.6));
  const id = title.replace(/\W+/g, "-").toLowerCase();
  return <figure className="min-w-0 space-y-2" aria-labelledby={`${id}-cap`}>
    <figcaption id={`${id}-cap`} className="text-sm font-medium">{title}</figcaption>
    <svg viewBox={`0 0 ${W} ${H}`} role="img" aria-label={`${title}. ${summary}`} className="h-auto w-full max-w-full text-text">
      <rect x={0} y={0} width={W} height={H} fill="none" />
      {[lo, (lo + hi) / 2, hi].map((t, i) => <g key={i}><line x1={PL} x2={W - PR} y1={y(t)} y2={y(t)} stroke="currentColor" strokeOpacity={0.15} /><text x={PL - 4} y={y(t) + 4} textAnchor="end" fontSize={10} fill="currentColor">{fmt(t)}</text></g>)}
      {zero && lo < 0 && hi > 0 && <line x1={PL} x2={W - PR} y1={y(0)} y2={y(0)} stroke="currentColor" strokeOpacity={0.6} />}
      <text x={PL} y={H - 8} fontSize={10} fill="currentColor">{labels[0]}</text><text x={W - PR} y={H - 8} textAnchor="end" fontSize={10} fill="currentColor">{labels[n - 1]}</text>
      {bars ? series[0].values.map((v, i) => v === null ? null : <rect key={i} x={x(i) - bw / 2} width={bw} y={Math.min(y(v), y(0))} height={Math.max(1, Math.abs(y(v) - y(0)))} fill="currentColor" fillOpacity={0.7} />)
        : series.map((s, i) => <path key={s.name} d={path(s)} fill="none" stroke="currentColor" strokeWidth={s.width ?? 1.6} strokeDasharray={s.dash ?? (i ? "5 3" : undefined)} />)}
    </svg>
    <ul className="flex flex-wrap gap-x-4 text-xs text-muted" aria-label={`${title} legend`}>{series.map((s, i) => <li key={s.name} className="flex items-center gap-2"><svg width="28" height="8" aria-hidden="true"><line x1="0" x2="28" y1="4" y2="4" stroke="currentColor" strokeWidth="2" strokeDasharray={bars ? undefined : s.dash ?? (i ? "5 3" : undefined)} /></svg>{s.name}</li>)}</ul>
    <details><summary className="min-h-11 cursor-pointer py-2 text-sm">Data table for “{title}”</summary>
      <Region label={`Data for ${title}`} min={320}><thead><tr><Th>Session</Th>{series.map(s => <Th key={s.name}>{s.name}</Th>)}</tr></thead>
        <tbody>{labels.map((l, i) => <tr key={i} className="border-t border-border"><Th scope="row">{l}</Th>{series.map(s => <td key={s.name} className="p-2">{s.values[i] === null || s.values[i] === undefined ? "undefined" : fmt(s.values[i] as number)}</td>)}</tr>)}</tbody></Region></details>
  </figure>;
}

/** Where the strategy's value sits among the seeded random draws. */
export function Strip({ title, strategy, draws, fmt }: { title: string; strategy: number | null; draws: number[]; fmt: (v: number) => string }) {
  const vals = [...draws, ...(strategy === null ? [] : [strategy])]; if (!vals.length) return <p className="text-sm text-muted">{title}: no random draws were defined.</p>;
  const [lo, hi] = scale(vals, 0.08), x = (v: number) => PL + ((v - lo) / (hi - lo)) * (W - PL - PR), sorted = [...draws].sort((a, b) => a - b);
  return <figure className="min-w-0 space-y-2"><figcaption className="text-sm font-medium">{title}</figcaption>
    <svg viewBox={`0 0 ${W} 80`} role="img" aria-label={`${title}. ${draws.length} random draws from ${sorted.length ? fmt(sorted[0]) : "undefined (not reported)"} to ${sorted.length ? fmt(sorted[sorted.length - 1]) : "undefined (not reported)"}; the strategy is ${strategy === null ? "undefined" : fmt(strategy)}.`} className="h-auto w-full max-w-full text-text">
      <line x1={PL} x2={W - PR} y1={44} y2={44} stroke="currentColor" strokeOpacity={0.3} />
      {draws.map((v, i) => <circle key={i} cx={x(v)} cy={44} r={4} fill="none" stroke="currentColor" />)}
      {strategy !== null && <path d={`M${x(strategy)} 20 l7 10 l-7 10 l-7 -10 z`} fill="currentColor" />}
      <text x={PL} y={74} fontSize={10} fill="currentColor">{fmt(lo)}</text><text x={W - PR} y={74} textAnchor="end" fontSize={10} fill="currentColor">{fmt(hi)}</text></svg>
    <details><summary className="cursor-pointer text-sm">Show individual random draws</summary><Region label="Random draws"><thead><tr><Th>Draw</Th><Th>Value</Th></tr></thead><tbody>{draws.map((v, i) => <tr key={i}><Th scope="row">{i + 1}</Th><td className="p-2">{fmt(v)}</td></tr>)}</tbody></Region></details>
    <p className="text-xs text-muted">Circles: seeded random draws. Filled diamond: the strategy.</p></figure>;
}
