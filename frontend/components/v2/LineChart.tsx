"use client";

import { useId } from "react";
import { fmtNum } from "@/lib/format";

export interface ChartSeries { id: string; label: string; values: Array<number | null> }
// Series differ by colour, dash pattern and end marker so colour is never the only cue.
const STYLE = [
  { color: "#4f8eff", dash: "", marker: "circle" }, { color: "#f5a623", dash: "7 4", marker: "square" },
  { color: "#2fd672", dash: "2 3", marker: "diamond" }, { color: "#c4b5fd", dash: "9 3 2 3", marker: "triangle" },
  { color: "#ff8a8a", dash: "1 5", marker: "cross" }, { color: "#e5e7eb", dash: "12 4", marker: "none" },
] as const;
const W = 640, H = 240, PAD = 8;

function Marker({ kind, x, y, color }: { kind: string; x: number; y: number; color: string }) {
  if (kind === "square") return <rect x={x - 4} y={y - 4} width={8} height={8} fill={color} />;
  if (kind === "diamond") return <polygon points={`${x},${y - 5} ${x + 5},${y} ${x},${y + 5} ${x - 5},${y}`} fill={color} />;
  if (kind === "triangle") return <polygon points={`${x},${y - 5} ${x + 5},${y + 4} ${x - 5},${y + 4}`} fill={color} />;
  if (kind === "cross") return <path d={`M${x - 4} ${y - 4}L${x + 4} ${y + 4}M${x + 4} ${y - 4}L${x - 4} ${y + 4}`} stroke={color} strokeWidth={2} />;
  if (kind === "none") return null;
  return <circle cx={x} cy={y} r={4} fill={color} />;
}

/** Accessible line chart: titled SVG, legend with non-colour cues, and the same values as a table. */
export default function LineChart({ title, description, dates, series, unit, caption }: { title: string; description: string; dates: string[]; series: ChartSeries[]; unit: string; caption: string }) {
  const id = useId();
  const all = series.flatMap(line => line.values.filter((v): v is number => v !== null && Number.isFinite(v)));
  const usable = dates.length >= 2 && all.length >= 2;
  const min = usable ? Math.min(...all) : 0, max = usable ? Math.max(...all) : 1, span = max - min || 1;
  const x = (i: number) => PAD + (i / Math.max(dates.length - 1, 1)) * (W - 2 * PAD);
  const y = (v: number) => H - PAD - ((v - min) / span) * (H - 2 * PAD);
  const paths = series.map(line => {
    let d = "", pen = false;
    line.values.forEach((v, i) => { if (v === null || !Number.isFinite(v)) { pen = false; return; } d += `${pen ? "L" : "M"}${x(i).toFixed(1)} ${y(v).toFixed(1)} `; pen = true; });
    return d.trim();
  });
  return <figure className="rounded-xl border border-border bg-surface p-4" aria-labelledby={`${id}-t`} aria-describedby={`${id}-d`}>
    <figcaption id={`${id}-t`} className="text-sm font-semibold">{title}</figcaption>
    <p id={`${id}-d`} className="mt-1 text-sm text-muted">{description}</p>
    {usable ? <svg role="img" aria-labelledby={`${id}-svg`} viewBox={`0 0 ${W} ${H}`} className="mt-3 h-auto w-full" preserveAspectRatio="xMidYMid meet">
      <title id={`${id}-svg`}>{title}. {series.map(line => { const last = [...line.values].reverse().find(v => v !== null); return `${line.label} ends at ${last == null ? "no value" : fmtNum(last, 2)} ${unit}`; }).join("; ")}. Full values follow in the table.</title>
      <line x1={PAD} x2={W - PAD} y1={y(min)} y2={y(min)} stroke="#374258" vectorEffect="non-scaling-stroke" />
      {series.map((line, index) => <path key={line.id} d={paths[index]} fill="none" stroke={STYLE[index % STYLE.length].color} strokeDasharray={STYLE[index % STYLE.length].dash} strokeWidth={2} vectorEffect="non-scaling-stroke" />)}
      {series.map((line, index) => { const last = line.values.length - 1; const v = line.values[last]; return v == null ? null : <Marker key={line.id} kind={STYLE[index % STYLE.length].marker} x={x(last)} y={y(v)} color={STYLE[index % STYLE.length].color} />; })}
    </svg> : <p className="mt-3 rounded border border-dashed border-border p-6 text-center text-sm text-muted">Not enough aligned observations to draw this chart.</p>}
    {usable ? <p className="mt-1 text-xs text-muted tabular-nums">From {dates[0]} to {dates[dates.length - 1]} · lowest plotted {fmtNum(min, 2)} · highest plotted {fmtNum(max, 2)} ({unit})</p> : null}
    <ul className="mt-2 flex flex-wrap gap-x-4 gap-y-1 text-sm" aria-label="Chart legend">
      {series.map((line, index) => <li key={line.id} className="flex items-center gap-2"><svg width="34" height="14" aria-hidden="true"><line x1="1" x2="25" y1="7" y2="7" stroke={STYLE[index % STYLE.length].color} strokeWidth="2" strokeDasharray={STYLE[index % STYLE.length].dash} /><Marker kind={STYLE[index % STYLE.length].marker} x={29} y={7} color={STYLE[index % STYLE.length].color} /></svg><span className="break-all">{line.label}</span></li>)}
    </ul>
    <p className="mt-2 text-xs text-muted">{caption}</p>
    <details className="mt-2">
      <summary className="min-h-11 cursor-pointer py-3 text-sm text-accent">View chart values as a table</summary>
      <div role="region" aria-label={`${title} values`} tabIndex={0} className="max-h-80 overflow-auto">
        <table className="w-full min-w-[420px] text-right text-sm tabular-nums">
          <caption className="p-2 text-left">{title} · {unit} · — means not observed</caption>
          <thead><tr><th scope="col" className="p-2 text-left">Session</th>{series.map(line => <th key={line.id} scope="col" className="p-2">{line.label}</th>)}</tr></thead>
          <tbody>{dates.map((date, i) => <tr key={date} className="border-t border-border"><th scope="row" className="p-2 text-left font-normal">{date}</th>{series.map(line => <td key={line.id} className="p-2">{line.values[i] == null ? "—" : fmtNum(line.values[i]!, 2)}</td>)}</tr>)}</tbody>
        </table>
      </div>
    </details>
  </figure>;
}
