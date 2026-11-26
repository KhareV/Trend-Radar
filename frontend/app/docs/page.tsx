import type { Metadata } from "next";
import Link from "next/link";
import {
  BarChart3, TrendingUp, Target, Filter,
  ArrowUpRight, CheckCircle2, AlertTriangle, BookOpen,
  ChevronRight, Activity, Layers, WifiOff,
} from "lucide-react";

export const metadata: Metadata = {
  title: "Docs — TrendRadar",
  description: "How to use TrendRadar: indicators, scores, filters, and charts explained simply.",
};

const NAV = [
  { id: "overview",    label: "Overview" },
  { id: "leaderboard", label: "The Leaderboard" },
  { id: "score",       label: "Composite Score" },
  { id: "rs-rank",     label: "RS Rank" },
  { id: "trend",       label: "Trend Template" },
  { id: "vcp",         label: "VCP Setup" },
  { id: "chart",       label: "Stock Chart" },
  { id: "filters",     label: "Filters & Search" },
  { id: "watchlist",   label: "Watchlist" },
  { id: "compare",     label: "Compare" },
  ...(process.env.NEXT_PUBLIC_TR_UNIFIED === "1" ? [{ id: "ai", label: "AI assistant" }] : []),
  { id: "offline",     label: "Offline mode" },
  { id: "selfhost",    label: "Self-hosting" },
  { id: "disclaimer",  label: "Disclaimer" },
];

function Section({
  id, title, icon: Icon, children,
}: {
  id: string;
  title: string;
  icon: React.ComponentType<{ className?: string }>;
  children: React.ReactNode;
}) {
  return (
    <section id={id} className="scroll-mt-20">
      <div className="mb-4 flex items-center gap-2.5">
        <span className="flex h-8 w-8 items-center justify-center rounded-lg bg-accent/10">
          <Icon className="h-4 w-4 text-accent" />
        </span>
        <h2 className="text-xl font-semibold text-text">{title}</h2>
      </div>
      <div className="flex flex-col gap-4 text-sm leading-relaxed text-text-dim">
        {children}
      </div>
    </section>
  );
}

function Card({ children, tint = "border-border" }: { children: React.ReactNode; tint?: string }) {
  return (
    <div className={`rounded-lg border bg-surface p-4 ${tint}`}>
      {children}
    </div>
  );
}

function Term({ name, children }: { name: string; children: React.ReactNode }) {
  return (
    <div className="flex flex-col gap-1 rounded-lg border border-border bg-surface p-4">
      <span className="font-mono text-[13px] font-semibold text-text">{name}</span>
      <span className="text-sm text-text-dim leading-relaxed">{children}</span>
    </div>
  );
}

function Rule({ n, children }: { n: number; children: React.ReactNode }) {
  return (
    <div className="flex gap-3">
      <span className="flex h-6 w-6 flex-shrink-0 items-center justify-center rounded-full bg-accent/10 font-mono text-xs font-semibold text-accent">
        {n}
      </span>
      <span className="text-sm text-text-dim leading-relaxed pt-0.5">{children}</span>
    </div>
  );
}

function Pill({ color, children }: { color: string; children: React.ReactNode }) {
  return (
    <span className={`inline-flex items-center rounded-full px-2 py-0.5 text-xs font-semibold ${color}`}>
      {children}
    </span>
  );
}

const U = process.env.NEXT_PUBLIC_TR_UNIFIED === "1";

export default function DocsPage() {
  return (
    <div className="mx-auto flex max-w-screen-xl gap-8 py-2">
      {/* Sidebar */}
      <aside className="hidden w-52 flex-shrink-0 lg:block">
        <div className="sticky top-20">
          <p className="mb-3 text-[11px] font-semibold uppercase tracking-wider text-muted">
            On this page
          </p>
          <nav className="flex flex-col gap-0.5">
            {NAV.map(item => (
              <a
                key={item.id}
                href={`#${item.id}`}
                className="flex items-center gap-1.5 rounded-md px-2.5 py-1.5 text-sm text-text-dim transition-colors hover:bg-surface-2 hover:text-text"
              >
                <ChevronRight className="h-3 w-3 text-muted" />
                {item.label}
              </a>
            ))}
          </nav>

          <div className="mt-6 rounded-lg border border-border bg-surface p-3 text-xs text-muted leading-relaxed">
            <p className="font-medium text-text-dim">Need help?</p>
            <p className="mt-1">Use <kbd className="rounded border border-border bg-bg px-1 py-px font-mono text-[10px]">⌘K</kbd> anywhere to search stocks instantly.</p>
          </div>
        </div>
      </aside>

      {/* Content */}
      <div className="min-w-0 flex-1">
        {/* Page header */}
        <div className="mb-10">
          <div className="flex items-center gap-2 text-xs text-muted mb-3">
            <BookOpen className="h-3.5 w-3.5" />
            <span>Documentation</span>
          </div>
          <h1 className="text-3xl font-semibold tracking-tight text-text">
            How TrendRadar works
          </h1>
          <p className="mt-2 text-base text-text-dim max-w-2xl">
            A plain-English guide to every number, signal, and button on the dashboard — no finance degree needed.
          </p>
        </div>

        <div className="flex flex-col gap-14">

          {/* ── OVERVIEW ───────────────────────────────────── */}
          <Section id="overview" title="Overview" icon={Layers}>
            <p>
              {U ? "TrendRadar is a rule-based momentum screener for NSE stocks, running on your own saved scan. The scan is a personal copy kept for private viewing: the data source's terms are undocumented, so it must not be shared or published. New data is fetched only when you run the refresh command yourself."
                 : "TrendRadar is a rule-based momentum screener for a configured legacy universe. Current official membership, source rights and scan completeness have not been verified. New scans require operator authorization and an approved data source."}
            </p>
            <p>
              It doesn&apos;t predict the future. {U ? "The score" : "The legacy method"} combines documented
              momentum, trend and volume rules. A high score is a description of those
              rules, not evidence of future returns.
            </p>
            <Card tint="border-warn/30">
              <div className="flex gap-2.5">
                <AlertTriangle className="h-4 w-4 flex-shrink-0 text-warn mt-0.5" />
                <p className="text-warn/90">
                  This is an educational tool, not investment advice. Never buy or sell a
                  stock based solely on what you see here. Always do your own research.
                </p>
              </div>
            </Card>
          </Section>

          {/* ── LEADERBOARD ────────────────────────────────── */}
          <Section id="leaderboard" title="The Leaderboard" icon={BarChart3}>
            <p>
              The main table ranks {U ? "your saved stocks" : "returned legacy rows"} by their{" "}
              <strong className="text-text">Composite Score</strong> (highest = strongest
              momentum). Here&apos;s what each column means:
            </p>
            <div className="grid gap-3 sm:grid-cols-2">
              <Term name="# (Rank)">
                Position in the displayed rows. Rank 1 has the highest composite score in
                that returned cohort; it does not prove rank across the full index.
              </Term>
              <Term name="Ticker / Name">
                The NSE stock symbol (e.g. <span className="font-mono text-accent">RELIANCE.NS</span>)
                and the company name. Open the ticker link to view stock detail.
              </Term>
              <Term name="Sector">
                The industry the company belongs to. Click a sector chip to instantly filter
                the table to that sector only.
              </Term>
              <Term name="Price">
                The last daily closing price in Indian Rupees (₹), as of the most recent scan. Prices are provider-adjusted (dividends and splits), so they can differ from the quoted exchange price; 52-week highs and lows use adjusted closes, not intraday extremes.
              </Term>
              <Term name="1D %">
                How much the stock moved yesterday.{" "}
                <Pill color="bg-bull/10 text-bull">+2.4%</Pill> means it went up,{" "}
                <Pill color="bg-bear/10 text-bear">−1.1%</Pill> means it fell.
              </Term>
              <Term name="Score">
                The composite momentum score (0–100). The bar is visually scaled to the
                current filtered list so differences between stocks are easy to spot.
                Hover for the exact number.
              </Term>
              <Term name="RS">
                Relative Strength rank (0–100). How the stock has performed compared to
                other available stocks in the method&apos;s comparison cohort. Higher is better by this formula.
              </Term>
              <Term name="Trend">
                A <CheckCircle2 className="inline h-3.5 w-3.5 text-bull" /> means the stock
                passes the Minervini Trend Template — all 8 price/MA rules are satisfied.
              </Term>
              <Term name="VCP">
                A <Pill color="bg-accent-2/10 text-[#b3a9ff]">VCP</Pill> badge means a
                Volatility Contraction Pattern was detected — the stock is forming a tight
                base after a strong run.
              </Term>
              <Term name="30D">
                A mini sparkline showing the last 30 days of price movement at a glance.
              </Term>
            </div>
          </Section>

          {/* ── COMPOSITE SCORE ────────────────────────────── */}
          <Section id="score" title="Composite Score" icon={Activity}>
            <p>
              The composite score is a weighted sum of <strong className="text-text">10 rule-based
              signals</strong> — every sub-score is normalised to 0–100, multiplied by its weight,
              and added up:
            </p>
            <div className="grid gap-3 sm:grid-cols-2">
              <Card><p className="font-medium text-text mb-1">RS Rank <span className="ml-1 text-[10px] font-normal text-muted">25%</span></p>
                <p>IBD-style percentile against the available comparison cohort.</p></Card>
              <Card><p className="font-medium text-text mb-1">12-1 Momentum <span className="ml-1 text-[10px] font-normal text-muted">15%</span></p>
                <p>12-month return skipping the last month; ranked across the universe.</p></Card>
              <Card><p className="font-medium text-text mb-1">Trend Template <span className="ml-1 text-[10px] font-normal text-muted">20%</span></p>
                <p>How many of the 8 Minervini trend rules the stock passes.</p></Card>
              <Card><p className="font-medium text-text mb-1">VCP Setup <span className="ml-1 text-[10px] font-normal text-muted">10%</span></p>
                <p>Volatility contraction + volume dry-up; rewards tight bases.</p></Card>
              <Card><p className="font-medium text-text mb-1">Mansfield Stage <span className="ml-1 text-[10px] font-normal text-muted">5%</span></p>
                <p>Stage 2 uptrend vs the Nifty 50 benchmark (Weinstein analysis).</p></Card>
              <Card><p className="font-medium text-text mb-1">52-wk High Proximity <span className="ml-1 text-[10px] font-normal text-muted">5%</span></p>
                <p>How close to the yearly high — near-high stocks tend to keep trending.</p></Card>
              <Card><p className="font-medium text-text mb-1">Frog-in-Pan <span className="ml-1 text-[10px] font-normal text-muted">5%</span></p>
                <p>Many small gains beat a few large jumps (Bhattacharya &amp; Galpin).</p></Card>
              <Card><p className="font-medium text-text mb-1">Risk-Adjusted Momentum <span className="ml-1 text-[10px] font-normal text-muted">8%</span></p>
                <p>Sharpe-like: return ÷ volatility. Smooth trends rank higher.</p></Card>
              <Card><p className="font-medium text-text mb-1">Volume Surge <span className="ml-1 text-[10px] font-normal text-muted">4%</span></p>
                <p>Pocket pivots and ≥1.5× average volume days signal accumulation.</p></Card>
              <Card><p className="font-medium text-text mb-1">ADX Trend Strength <span className="ml-1 text-[10px] font-normal text-muted">3%</span></p>
                <p>Trend conviction filter; choppy names are suppressed.</p></Card>
            </div>
            <p className="text-xs text-muted">
              Weights are configurable in <code className="font-mono text-accent">backend/app/config.py</code>.
              The leaderboard bar is min-max normalised per view; the raw number is the true 0–100 score.
            </p>
          </Section>

          {/* ── RS RANK ────────────────────────────────────── */}
          <Section id="rs-rank" title="RS Rank (Relative Strength)" icon={TrendingUp}>
            <p>
              Relative Strength compares how a stock has performed against all other stocks
              in the universe over the past year. It has nothing to do with the RSI indicator
              — this is purely about price performance.
            </p>
            <div className="grid gap-3 sm:grid-cols-3">
              <Card tint="border-bull/20">
                <p className="font-semibold text-bull">RS 80–100</p>
                <p className="mt-1">Top 20% performer. This stock has been outpacing 80%+ of peers. Most strong breakouts come from high-RS stocks.</p>
              </Card>
              <Card tint="border-accent/20">
                <p className="font-semibold text-accent">RS 50–79</p>
                <p className="mt-1">Average to above-average performance. Worth watching, but not yet showing clear leadership.</p>
              </Card>
              <Card tint="border-border">
                <p className="font-semibold text-muted">RS 0–49</p>
                <p className="mt-1">Underperforming the majority. Momentum investors typically avoid these unless there&apos;s a specific catalyst.</p>
              </Card>
            </div>
            <p>
              The concept comes from William O&apos;Neil&apos;s CAN SLIM method, popularised
              by Investors Business Daily. Stocks that go on to have big moves almost always
              show strong RS <em>before</em> the breakout.
            </p>
          </Section>

          {/* ── TREND TEMPLATE ─────────────────────────────── */}
          <Section id="trend" title="Trend Template (Minervini)" icon={CheckCircle2}>
            <p>
              The Trend Template is a checklist of 8 rules invented by Mark Minervini, a US
              trader who won the US Investing Championship. A stock must pass <em>all 8</em>{" "}
              to get the <CheckCircle2 className="inline h-3.5 w-3.5 text-bull" /> tick on
              the leaderboard.
            </p>
            <p>Here are the 8 rules in plain English:</p>
            <div className="flex flex-col gap-3">
              <Rule n={1}>
                The stock&apos;s current price is <strong className="text-text">above</strong> its
                150-day moving average (MA150) — it&apos;s in an uptrend on a medium-term basis.
              </Rule>
              <Rule n={2}>
                The stock&apos;s current price is <strong className="text-text">above</strong> its
                200-day moving average (MA200) — it&apos;s in an uptrend on a long-term basis.
              </Rule>
              <Rule n={3}>
                The 150-day MA is <strong className="text-text">above</strong> the 200-day MA —
                the medium-term trend is stronger than the long-term trend (healthy sign).
              </Rule>
              <Rule n={4}>
                The 200-day MA has been <strong className="text-text">rising</strong> for at least
                a month — the long-term trend is accelerating, not rolling over.
              </Rule>
              <Rule n={5}>
                The 50-day MA is <strong className="text-text">above</strong> both the 150-day
                and 200-day MAs — short-term strength is the highest of the three.
              </Rule>
              <Rule n={6}>
                The current price is <strong className="text-text">above</strong> its 50-day MA
                — the stock is trading above its recent average, not dragging below it.
              </Rule>
              <Rule n={7}>
                The stock is trading <strong className="text-text">at least 25% above</strong>{" "}
                its 52-week low — it has made a significant recovery and has real upward momentum.
              </Rule>
              <Rule n={8}>
                The stock is trading <strong className="text-text">within 25% of its 52-week
                high</strong> — it&apos;s near the top of its yearly range, not fading.
              </Rule>
            </div>
            <Card tint="border-accent/20">
              <p>
                <strong className="text-text">Why does this matter?</strong> Minervini studied
                hundreds of the biggest stock market winners throughout history and found they all
                shared these properties before their biggest moves. Passing all 8 doesn&apos;t
                guarantee a move — but it means the stock&apos;s structure matches the pattern.
              </p>
            </Card>
          </Section>

          {/* ── VCP ────────────────────────────────────────── */}
          <Section id="vcp" title="VCP Setup (Volatility Contraction Pattern)" icon={Target}>
            <p>
              A VCP is a specific chart pattern — also from Minervini — that appears when a
              stock is &quot;coiling&quot; before a potential breakout. Think of it like
              compressing a spring.
            </p>
            <div className="rounded-lg border border-border bg-surface p-5">
              <p className="font-medium text-text mb-3">How a VCP forms:</p>
              <div className="flex flex-col gap-2.5 text-sm text-text-dim">
                <div className="flex gap-2.5">
                  <span className="text-accent font-mono text-xs pt-0.5 flex-shrink-0">①</span>
                  <p>After a strong upward run, the stock pulls back — this is the first &quot;contraction&quot;.</p>
                </div>
                <div className="flex gap-2.5">
                  <span className="text-accent font-mono text-xs pt-0.5 flex-shrink-0">②</span>
                  <p>It then recovers partially and pulls back again — but this second dip is <em>smaller</em> than the first.</p>
                </div>
                <div className="flex gap-2.5">
                  <span className="text-accent font-mono text-xs pt-0.5 flex-shrink-0">③</span>
                  <p>This continues 2–4 times. Each pullback is shallower. Volume also dries up during the quiet phases.</p>
                </div>
                <div className="flex gap-2.5">
                  <span className="text-accent font-mono text-xs pt-0.5 flex-shrink-0">④</span>
                  <p>A breakout above the &quot;pivot point&quot; (the last swing high) on rising volume is the entry signal.</p>
                </div>
              </div>
            </div>
            <p>
              On the stock detail page, TrendRadar shows the detected pivot price. If the
              current price has already broken above that pivot, it shows{" "}
              <Pill color="bg-warn/10 text-warn">Extended</Pill> — meaning the ideal entry
              has already passed and chasing it carries more risk.
            </p>
          </Section>

          {/* ── CHART ──────────────────────────────────────── */}
          <Section id="chart" title="Stock Chart" icon={BarChart3}>
            <p>
              The chart on each stock&apos;s detail page shows candlestick price data with
              overlaid technical indicators. You can view 3 months, 6 months, or 1 year of
              history using the buttons in the top-left.
            </p>
            <div className="grid gap-3 sm:grid-cols-2">
              <Term name="Candlesticks">
                Each candle = one trading day.{" "}
                <span className="text-bull font-semibold">Green</span> = the stock closed
                higher than it opened.{" "}
                <span className="text-bear font-semibold">Red</span> = it closed lower.
                The thin lines (wicks) show the intraday high and low.
              </Term>
              <Term name="MA50 (amber line)">
                The 50-day moving average — the average closing price over the last 50 trading
                days. It tracks short-term momentum. Price above MA50 is generally bullish.
              </Term>
              <Term name="MA150 (blue line)">
                The 150-day moving average. Minervini rules 1 and 3 both reference this line.
                It smooths out short-term noise and shows the medium-term direction.
              </Term>
              <Term name="MA200 (purple line)">
                The 200-day moving average — the most watched long-term indicator in the
                market. Fund managers often use it to decide whether to hold or reduce positions.
              </Term>
              <Term name="Bollinger Bands (purple dotted)">
                Two bands drawn 2 standard deviations above and below the 20-day MA. When
                the bands get very narrow (a &quot;squeeze&quot;), volatility is low — often
                before a big move in either direction.
              </Term>
              <Term name="Volume (bars at bottom)">
                How many shares traded each day. Green volume = up day, red = down day.
                A breakout on high volume is more reliable than one on low volume.
              </Term>
            </div>
            <Card tint="border-accent/20">
              <p>
                <strong className="text-text">Tip:</strong> Click the legend labels
                (MA50, MA150, MA200, BBands) in the top-right of the chart to toggle each
                line on or off. This helps you focus on what matters.
              </p>
            </Card>
          </Section>

          {/* ── FILTERS ────────────────────────────────────── */}
          <Section id="filters" title="Filters &amp; Search" icon={Filter}>
            <p>
              {U ? "The filter bar narrows the list to the stocks that match. Filters and sorting apply to every saved stock, not only the ones loaded so far. The count updates as filters change."
                 : "The filter bar narrows the rows returned by the legacy source. It does not recover listings absent from a limited response. The displayed count updates as filters change."}
            </p>
            <div className="grid gap-3 sm:grid-cols-2">
              <Term name="Search bar  [ / ]">
                Type a ticker (e.g. <span className="font-mono text-accent">INFY</span>) or
                company name. Press <kbd className="rounded border border-border bg-bg px-1.5 py-px font-mono text-[10px]">/</kbd> anywhere
                on the leaderboard page to jump to the search box instantly.
              </Term>
              <Term name="⌘K  Command Palette">
                Press <kbd className="rounded border border-border bg-bg px-1.5 py-px font-mono text-[10px]">⌘K</kbd> (or{" "}
                <kbd className="rounded border border-border bg-bg px-1.5 py-px font-mono text-[10px]">Ctrl+K</kbd> on Windows)
                anywhere on any page to search {U ? "your saved stocks" : "the returned legacy rows"} with price,
                RS rank, and 1D% shown inline.
              </Term>
              <Term name="Sector dropdown">
                Filter to one sector (e.g. &quot;Information Technology&quot;). You can also
                click any sector chip directly in the table to do the same thing.
              </Term>
              <Term name="RS ≥ preset">
                Quickly show only stocks with an RS Rank above a threshold. &quot;RS ≥ 80&quot;
                gives you the top 20% of momentum performers.
              </Term>
              <Term name="Price ≥ preset">
                Filter by minimum stock price in rupees. Useful if you want to avoid very
                low-priced stocks or focus on mid/large caps.
              </Term>
              <Term name="Trend Template toggle">
                Show only stocks passing all 8 Minervini rules. The count shown next to the
                label tells you how many stocks qualify with your current other filters.
              </Term>
              <Term name="VCP Setup toggle">
                Show only stocks where a Volatility Contraction Pattern was detected. These
                are potential setup candidates — not buy signals.
              </Term>
            </div>
            <Card>
              <p>
                <strong className="text-text">Active filters</strong> appear as chips below
                the filter bar so you can always see what&apos;s applied. Click the{" "}
                <span className="font-mono text-xs text-accent">×</span> on any chip to remove
                that filter, or use &quot;Clear all&quot; to reset everything.
              </p>
            </Card>
            <p>
              Filtered views are <strong className="text-text">shareable</strong> — the URL
              updates automatically as you filter, so you can copy and send a link and the
              recipient will see the same filtered table.
            </p>
          </Section>

          {/* ── WATCHLIST ────────────────────────────────────── */}
          <Section id="watchlist" title="Watchlist" icon={Target}>
            <p>
              Star any stock on the leaderboard or a stock detail page and it lands on your{" "}
              <a href="/watchlist" className="text-accent underline underline-offset-2">Watchlist</a>.
              The list lives in your browser&apos;s localStorage — no account, no sync, private to you.
              Click the star again (or clear the list) to remove an entry.
            </p>
          </Section>

          {/* ── COMPARE ─────────────────────────────────────── */}
          <Section id="compare" title="Compare" icon={ArrowUpRight}>
            <p>
              The <a href="/compare" className="text-accent underline underline-offset-2">Compare</a>{" "}
              page puts two stocks side-by-side: price action rebased to 100 so relative strength is
              obvious, plus winner-highlighted rows for composite, RS rank, trend template, ADX,
              valuation, and risk metrics.
            </p>
          </Section>

          {/* ── OFFLINE MODE ─────────────────────────────────── */}
          {U && (
            <Section id="ai" title="The AI assistant (Ask)" icon={BookOpen}>
              <p>
                Ask is optional and off until you set it up. It uses Groq (a third-party AI service). When you ask a question, TrendRadar sends Groq your question, the extra context you typed, and short
                summaries from your saved scan that the question needs (for example a stock&apos;s scores, price and sector counts). It never sends your key, files or full price history, and
                the key is stored only on this Mac.
              </p>
              <p>
                The model can only use a small fixed set of read-only lookups over your scan. It cannot trade, change a score, open links or read other files. A finding is only a citation of a saved value:
                TrendRadar itself writes the sentence from that value, so the AI cannot put words in a finding. The AI&apos;s own summary and reasoning are shown separately, marked unverified, with
                links, advice-like wording and figures it cannot back removed on a best-effort basis. There is no news source connected yet, so it reports no news rather than inventing any. It does
                not make forecasts: the technical score is a historical ranking.
              </p>
              <p>You decide whether anything is sent: remove the permission any time with <code>./trendradar ai revoke</code>. Groq&apos;s free plan has small limits, so heavy use shows &quot;quota used up for now&quot;.</p>
            </Section>
          )}
          <Section id="offline" title="Offline mode &amp; refresh" icon={WifiOff}>
            <p>
              {U ? "TrendRadar shows the scan you saved on this Mac; it does not fetch live prices. To update it, stop the app and run the refresh command from the terminal (see the personal use guide). The header always shows which trading day the data is from."
                 : "TrendRadar can show previously saved data when the backend is offline. New scans and exports require operator authorization and data-use approval."}
            </p>
            <div className="grid gap-3 sm:grid-cols-2">
              <Term name="Three data tiers">
                {U ? "Pages read only a complete, checksum-verified saved scan. If it cannot be verified (for example, a file was changed or removed), the page shows an error instead of guessing; nothing falls back to older or partial data."
                   : "Legacy routes can fall back to browser data or an older static snapshot when a live request fails. Those sources may be incomplete or lack verified redistribution rights; if no usable source exists, the page shows an error. The synthetic v2 preview accepts only a complete, checksum-verified generation."}
              </Term>
              <Term name="Nav-bar status pill">
                The read-only status pill in the top bar shows data state:
                {U ? "the trading day of the data and, when the scan is old, its age." : "the text identifies a legacy scan, stale or offline fallback, missing data, or an unreachable backend."} The provenance ribbon marks unknown session,
                generation and coverage explicitly. Color is only a secondary cue.
                The status pill does not trigger scans.
              </Term>
            </div>
            <Card>
              <p>
                <strong className="text-text">Existing snapshots:</strong> older static files
                may be present in <code className="font-mono text-accent">frontend/public/data/</code>.
                Their source rights have not been verified. Do not create or publish new
                snapshots without an approved data source and publication rights.
              </p>
            </Card>
          </Section>

          {/* ── SELF-HOSTING ─────────────────────────────────── */}
          <Section id="selfhost" title="Self-hosting the backend" icon={BookOpen}>
            <p>
              A local FastAPI backend can serve previously stored results. Starting it
              does not start a scan; deployment and external access require separate approval.
            </p>
            <Card>
              <pre tabIndex={0} aria-label="Formula, scroll for more" className="overflow-x-auto font-mono text-xs leading-relaxed text-text-dim">
{`# Start the backend in read-only mode
cd backend
AUTO_SCAN_ON_STARTUP=false DISABLE_SCHEDULER=1 uvicorn app.main:app --port 8000

# GET /api/scan/status reports existing scan state.
# New scans and public exports require operator and data-rights approval.`}
              </pre>
            </Card>
            <p className="text-xs text-muted">
              Startup scans and the scheduler are disabled by default. {U ? "Nothing in the app can start a scan; only the refresh command you run yourself can." : "The legacy scan trigger also requires operator authorization and remains unsuitable for public use."}
            </p>
          </Section>

          {/* ── DISCLAIMER ─────────────────────────────────── */}
          <Section id="disclaimer" title="Disclaimer" icon={AlertTriangle}>
            <Card tint="border-warn/30">
              <div className="flex gap-3">
                <AlertTriangle className="h-5 w-5 flex-shrink-0 text-warn mt-0.5" />
                <div className="flex flex-col gap-2 text-text-dim">
                  <p>
                    TrendRadar is an <strong className="text-text">educational tool</strong>.
                    All signals are rule-based and mechanical. They are based on past price
                    data, which does not predict future returns.
                  </p>
                  <p>
                    This tool does <strong className="text-text">not</strong> recommend buying
                    or selling any security. Passing the Trend Template or having a VCP setup
                    does not mean a stock will go up.
                  </p>
                  <p>
                    In India, providing buy/sell recommendations publicly may require SEBI
                    Research Analyst (RA) or Investment Adviser (IA) registration under the
                    SEBI (Research Analysts) Regulations, 2014.
                  </p>
                  <p>
                    Always consult a SEBI-registered adviser before making investment decisions.
                    Never invest money you cannot afford to lose.
                  </p>
                </div>
              </div>
            </Card>
          </Section>

          {/* Bottom CTA */}
          <div className="rounded-xl border border-border bg-surface p-6 flex flex-col sm:flex-row items-start sm:items-center justify-between gap-4">
            <div>
              <p className="font-semibold text-text">Ready to explore?</p>
              <p className="text-sm text-muted mt-0.5">Head back to the leaderboard and try the filters.</p>
            </div>
            <Link
              href="/"
              className="inline-flex items-center gap-1.5 rounded-lg bg-accent px-4 py-2 text-sm font-medium text-bg transition-colors hover:bg-accent/80 flex-shrink-0"
            >
              Open Leaderboard
              <ArrowUpRight className="h-3.5 w-3.5" />
            </Link>
          </div>

        </div>
      </div>
    </div>
  );
}
