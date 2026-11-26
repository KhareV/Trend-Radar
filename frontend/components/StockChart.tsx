"use client";

import { useEffect, useRef, useState } from "react";
import clsx from "clsx";
import { fmtNum, fmtPrice } from "@/lib/format";
import type { ChartData } from "@/lib/types";
import { fetchPriceHistory, type PriceBar } from "@/lib/v2legacy";

interface Props {
  chartData: ChartData;
  ticker: string;
}

type Period = "3M" | "6M" | "1Y" | "3Y" | "5Y" | "Max";
type SeriesKey = "ma50" | "ma150" | "ma200" | "bb";
type Candle = { time: string; open: number; high: number; low: number; close: number; volume: number };
type Point = { time: string; value: number | null };

const PERIOD_DAYS: Record<Period, number> = { "3M": 63, "6M": 126, "1Y": 252, "3Y": 756, "5Y": 1260, "Max": Number.MAX_SAFE_INTEGER };
const LONG: Period[] = ["3Y", "5Y", "Max"];
const isLong = (p: Period) => LONG.includes(p);

/** simple moving average of daily closes (the scan's MA definition), aligned to the daily bars */
function sma(closes: number[], n: number): (number | null)[] {
  const out: (number | null)[] = new Array(closes.length).fill(null);
  let sum = 0;
  for (let i = 0; i < closes.length; i++) {
    sum += closes[i];
    if (i >= n) sum -= closes[i - n];
    if (i >= n - 1) out[i] = sum / n;
  }
  return out;
}

/** weekly candles from daily bars (ISO weeks, Monday start): first open, highest high, lowest low, last close, summed volume; moving averages read at each week's last session */
function weekly(bars: PriceBar[], mas: Record<"ma50" | "ma150" | "ma200", (number | null)[]>) {
  const candles: Candle[] = [];
  const lines: Record<"ma50" | "ma150" | "ma200", Point[]> = { ma50: [], ma150: [], ma200: [] };
  let key = "";
  bars.forEach((b, i) => {
    const d = new Date(`${b.time}T00:00:00Z`);
    const monday = new Date(d.getTime() - ((d.getUTCDay() + 6) % 7) * 86_400_000).toISOString().slice(0, 10);
    const o = b.open ?? b.close, h = b.high ?? b.close, l = b.low ?? b.close;
    if (monday !== key) {
      key = monday;
      candles.push({ time: b.time, open: o, high: h, low: l, close: b.close, volume: b.volume ?? 0 });
      for (const k of ["ma50", "ma150", "ma200"] as const) lines[k].push({ time: b.time, value: mas[k][i] });
    } else {
      const c = candles[candles.length - 1];
      c.high = Math.max(c.high, h); c.low = Math.min(c.low, l); c.close = b.close; c.volume += b.volume ?? 0;
      for (const k of ["ma50", "ma150", "ma200"] as const) lines[k][lines[k].length - 1] = { time: c.time, value: mas[k][i] };
    }
  });
  return { candles, lines };
}

function filterLast(arr: { time: string; value: number | null }[], n: number) {
  return arr.slice(-n);
}

type ToggleSeries = ReturnType<ReturnType<typeof import("lightweight-charts")["createChart"]>["addLineSeries"]>;

export default function StockChart({ chartData, ticker }: Props) {
  const chartRef  = useRef<HTMLDivElement>(null);
  const seriesRef = useRef<Partial<Record<SeriesKey, ToggleSeries[]>>>({});
  const [period, setPeriod] = useState<Period>("1Y");
  const [error, setError]   = useState<string | null>(null);
  const [longBars, setLongBars] = useState<PriceBar[] | null>(null);
  const [longState, setLongState] = useState<"idle" | "loading" | "ready" | "unavailable">("idle");
  const [logScale, setLogScale] = useState(false);

  useEffect(() => {
    if (!isLong(period) || longState !== "idle") return;
    setLongState("loading");
    fetchPriceHistory(ticker)
      .then(h => { if (h.state === "AVAILABLE" && h.bars.length) { setLongBars(h.bars); setLongState("ready"); } else setLongState("unavailable"); })
      .catch(() => setLongState("unavailable"));
  }, [period, longState, ticker]);

  const long = isLong(period) && longState === "ready" && longBars != null;
  const longView = (() => {
    if (!long || !longBars) return null;
    const closes = longBars.map(b => b.close);
    const mas = { ma50: sma(closes, 50), ma150: sma(closes, 150), ma200: sma(closes, 200) };
    const n = PERIOD_DAYS[period];
    const from = Math.max(0, longBars.length - n);
    return weekly(longBars.slice(from), { ma50: mas.ma50.slice(from), ma150: mas.ma150.slice(from), ma200: mas.ma200.slice(from) });
  })();
  const [visible, setVisible] = useState<Record<SeriesKey, boolean>>({
    ma50: true, ma150: true, ma200: true, bb: true,
  });

  const days = isLong(period) ? PERIOD_DAYS["1Y"] : PERIOD_DAYS[period];
  const candles: Candle[] = longView ? longView.candles : chartData.candles.slice(-days);
  const overlays = ["ma50", "ma150", "ma200", "bb_upper", "bb_lower"] as const;
  const source: Record<string, Point[]> = longView ? { ...longView.lines, bb_upper: [], bb_lower: [] } : (chartData as unknown as Record<string, Point[]>);
  const overlayValues = Object.fromEntries(overlays.map(key => [key, new Map((source[key] ?? []).map(point => [point.time, point.value]))]));

  const visibleRef = useRef(visible);
  useEffect(() => { visibleRef.current = visible; }, [visible]);

  function toggle(key: SeriesKey) {
    const next = !visibleRef.current[key];
    // Mutating chart series inside a setState updater is an anti-pattern —
    // updaters must be pure (React may invoke them twice under StrictMode).
    // Do the mutation here, then update state separately.
    for (const s of seriesRef.current[key] ?? []) {
      try { s.applyOptions({ visible: next }); } catch {}
    }
    setVisible(v => ({ ...v, [key]: next }));
  }

  useEffect(() => {
    if (!chartRef.current || !chartData?.candles?.length) return;

    let chart: ReturnType<typeof import("lightweight-charts")["createChart"]> | null = null;
    let ro: ResizeObserver | null = null;
    let disposed = false;

    (async () => {
      try {
        const { createChart, CrosshairMode, PriceScaleMode } = await import("lightweight-charts");

        if (disposed) return;
        const el = chartRef.current!;
        chart = createChart(el, {
          width:  el.clientWidth,
          height: el.clientHeight || 420,
          layout: { background: { color: "#11141c" }, textColor: "#7e8899" },
          grid: {
            vertLines: { color: "#1a1f2b" },
            horzLines: { color: "#1a1f2b" },
          },
          crosshair:  { mode: CrosshairMode.Normal },
          rightPriceScale: { borderColor: "#232936", mode: logScale ? PriceScaleMode.Logarithmic : PriceScaleMode.Normal },
          timeScale: { borderColor: "#232936", timeVisible: false },
        });

        // Candlestick series
        const candleSeries = chart.addCandlestickSeries({
          upColor:        "#22c55e",
          downColor:      "#ef4444",
          borderUpColor:  "#22c55e",
          borderDownColor:"#ef4444",
          wickUpColor:    "#22c55e",
          wickDownColor:  "#ef4444",
        });
        candleSeries.setData(candles as Parameters<typeof candleSeries.setData>[0]);

        const vis = visibleRef.current;
        const refs: Partial<Record<SeriesKey, ToggleSeries[]>> = {};

        // MA lines
        const maColors: Record<SeriesKey, string> = {
          ma50: "#f59e0b", ma150: "#3b82f6", ma200: "#8b5cf6", bb: "",
        };
        for (const key of ["ma50", "ma150", "ma200"] as SeriesKey[]) {
          const lineSeries = chart.addLineSeries({ color: maColors[key], lineWidth: 1, priceLineVisible: false, visible: vis[key] });
          const data = longView ? longView.lines[key as "ma50" | "ma150" | "ma200"] : filterLast(source[key] ?? [], days);
          lineSeries.setData(data.filter(p => p.value != null) as Parameters<typeof lineSeries.setData>[0]);
          refs[key] = [lineSeries];
        }

        // Bollinger Bands
        const bbUpper = chart.addLineSeries({ color: "#6366f180", lineWidth: 1, lineStyle: 2, priceLineVisible: false, visible: vis.bb });
        const bbLower = chart.addLineSeries({ color: "#6366f180", lineWidth: 1, lineStyle: 2, priceLineVisible: false, visible: vis.bb });
        bbUpper.setData((longView ? [] : filterLast(chartData.bb_upper, days)).filter(p => p.value != null) as Parameters<typeof bbUpper.setData>[0]);
        bbLower.setData((longView ? [] : filterLast(chartData.bb_lower, days)).filter(p => p.value != null) as Parameters<typeof bbLower.setData>[0]);
        refs.bb = [bbUpper, bbLower];

        seriesRef.current = refs;

        // Volume histogram
        const volSeries = chart.addHistogramSeries({
          color: "#3b82f640",
          priceFormat: { type: "volume" },
          priceScaleId: "volume",
        });
        chart.priceScale("volume").applyOptions({ scaleMargins: { top: 0.8, bottom: 0 } });
        volSeries.setData(
          candles.map(c => ({
            time: c.time,
            value: c.volume,
            color: c.close >= c.open ? "#22c55e30" : "#ef444430",
          })) as Parameters<typeof volSeries.setData>[0]
        );

        chart.timeScale().fitContent();

        ro = new ResizeObserver(() => {
          if (!disposed && chart) chart.applyOptions({ width: el.clientWidth, height: el.clientHeight || 420 });
        });
        ro.observe(el);
      } catch (e) {
        setError("Chart failed to load.");
        console.error(e);
      }
    })();

    return () => {
      disposed = true;
      ro?.disconnect();
      seriesRef.current = {};
      chart?.remove();
      chart = null;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [chartData, period, longState, logScale]);

  return (
    <div className="flex flex-col gap-2">
      {/* Period selector */}
      <div className="flex flex-wrap items-center gap-3">
        <div className="inline-flex items-center rounded-md border border-border bg-surface-2 p-0.5">
          {(["3M", "6M", "1Y", "3Y", "5Y", "Max"] as Period[]).map(p => (
            <button
              key={p}
              type="button"
              aria-pressed={period === p}
              onClick={() => setPeriod(p)}
              className={`min-h-11 rounded-[5px] px-3 py-1 text-sm font-medium transition-colors ${
                period === p
                  ? "bg-accent text-bg"
                  : "text-muted hover:text-text"
              }`}
            >
              {p}
            </button>
          ))}
        </div>
        <button type="button" aria-pressed={logScale} onClick={() => setLogScale(v => !v)} className={clsx("min-h-11 rounded-md border border-border px-3 text-sm", logScale ? "bg-accent text-bg" : "text-muted hover:text-text")}>Log scale</button>
        <div className="ml-auto flex flex-wrap items-center gap-3 text-sm text-muted">
          {([
            { key: "ma50",  label: "MA50",   swatch: "bg-warn"        },
            { key: "ma150", label: "MA150",  swatch: "bg-accent"      },
            { key: "ma200", label: "MA200",  swatch: "bg-accent-2"    },
            { key: "bb",    label: "BBands", swatch: "bg-accent-2/50" },
          ] as { key: SeriesKey; label: string; swatch: string }[]).map(({ key, label, swatch }) => (
            <button
              key={key}
              type="button"
              onClick={() => toggle(key)}
              title={`Toggle ${label}`}
              aria-pressed={visible[key]}
              className={clsx(
                "inline-flex min-h-11 items-center transition-opacity hover:opacity-100",
                visible[key] ? "opacity-100" : "opacity-40",
              )}
            >
              <span className={clsx("inline-block h-0.5 w-4 rounded align-middle", swatch)} /> {label}
            </button>
          ))}
        </div>
      </div>

      {error && <p role="status" className="text-sm text-bear">{error} Values remain available in the table below.</p>}
      {isLong(period) && longState === "loading" && <p role="status" className="text-sm text-muted">Loading the long price history…</p>}
      {isLong(period) && longState === "unavailable" && <p role="status" className="text-sm text-warn">The long price history is not available on this machine; showing the last year.</p>}
      <p className="text-sm text-muted">{candles.length ? (longView
        ? `${ticker}: ${candles.length} weekly candles, ${candles[0].time} to ${candles[candles.length - 1].time} (local research history, provider-adjusted with exchange-verified corrections; averages are 50/150/200 sessions). Last close ${fmtPrice(candles[candles.length - 1].close)}.`
        : `${ticker}: ${candles.length} sessions, ${candles[0].time} to ${candles[candles.length - 1].time}. Last close ${fmtPrice(candles[candles.length - 1].close)}.`) : "Chart data unavailable."}</p>
      <div
        ref={chartRef}
        role="group"
        aria-label={`${ticker} price chart. Equivalent numeric values follow in the expandable table.`}
        className="h-[420px] w-full overflow-hidden rounded-lg border border-border bg-surface sm:h-[520px] xl:h-[600px]"
      />
      <details>
        <summary className="min-h-11 cursor-pointer py-3 text-sm text-accent">View chart values as a table</summary>
        <div role="region" aria-label={`${ticker} chart values`} tabIndex={0} className="max-h-96 overflow-auto rounded border border-border">
          <table className="w-full min-w-[1000px] text-right text-sm tabular-nums">
            <caption className="p-3 text-left">{ticker} · {period}{longView ? " · weekly candles" : ""} · Prices in INR; volume in shares. — means unavailable. Overlay values include hidden series.</caption>
            <thead><tr>{["Session", "Open", "High", "Low", "Close", "Volume", "MA50", "MA150", "MA200", "BB upper", "BB lower"].map(label => <th key={label} scope="col" className="px-3 py-2">{label}</th>)}</tr></thead>
            <tbody>{candles.map(candle => <tr key={candle.time} className="border-t border-border">
              <th scope="row" className="whitespace-nowrap px-3 py-2 font-normal">{candle.time}</th>
              {[candle.open, candle.high, candle.low, candle.close].map((value, index) => <td key={index} className="px-3 py-2">{fmtNum(value)}</td>)}
              <td className="px-3 py-2">{Number.isFinite(candle.volume) ? candle.volume.toLocaleString("en-IN") : "—"}</td>
              {overlays.map(key => <td key={key} className="px-3 py-2">{fmtNum(overlayValues[key].get(candle.time) ?? null)}</td>)}
            </tr>)}</tbody>
          </table>
        </div>
      </details>
    </div>
  );
}
