import { chromium, expect, test, type BrowserContext, type Page } from "@playwright/test";
import { existsSync, readdirSync, readFileSync, statSync, writeFileSync } from "node:fs";
import path from "node:path";
import { browserExecutable } from "../../playwright.runtime";
import { Stack, cli, guard, noOverflowAndAxe, osListeners, procs, rawGet } from "./helpers";

// The product: the ORIGINAL TrendRadar pages running on verified v2 data. Every expectation below is read from the saved v1 records themselves (frontend/public/data), so parity is checked
// against the original output, not against what the page happens to show.
const DATA = path.resolve(__dirname, "../../public/data");
interface Row { ticker: string; name: string; sector?: string | null; composite_score: number | null; last_price: number; trend_template_pass?: number | boolean | null }
const BOARD: Row[] = JSON.parse(readFileSync(path.join(DATA, "leaderboard.json"), "utf8"));
const record = (t: string): { stock: Record<string, number>; chart: { candles: Array<{ close: number }> } } => JSON.parse(readFileSync(path.join(DATA, "stocks", `${t.replace(".", "_")}.json`), "utf8"));
const inr = (v: number) => new Intl.NumberFormat("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 }).format(v);
const byScore = [...BOARD].sort((a, b) => (b.composite_score ?? -1) - (a.composite_score ?? -1));
const SAMPLE = [byScore[0], byScore[1], byScore[Math.floor(byScore.length / 2)], byScore[byScore.length - 2], byScore[byScore.length - 1]].map(r => r.ticker as string);
const FAR = byScore[400];                                       // a stock far beyond the first page of 100

test.describe.serial("unified product", () => {
  const s = new Stack("unified");
  test.beforeAll(async () => { await s.start(); });
  test.afterAll(() => { s.stop(); });

  test("the launcher starts it: healthy, loopback-only, first run published a verified generation", async () => {
    const st = s.status();
    expect(st).toMatchObject({ running: true, healthy: true, all_loopback: true, ui: "unified" });
    expect(osListeners([s.be, s.fe]).sort()).toEqual([`127.0.0.1:${s.be}`, `127.0.0.1:${s.fe}`].sort());
    expect(await rawGet(s.fe, "/", "evil.example.com")).toBe(403);
    expect(await rawGet(s.fe, "/data/status.json")).toBe(404);              // the loose snapshot files are not served: the data comes from the verified generation
    const state = JSON.parse(readFileSync(path.join(s.home, "workspaces", "stocks", "world-state.json"), "utf8"));
    expect(state.scan_run_id).toMatch(/^[0-9a-f]{32}$/);
    expect(state.stocks).toBeGreaterThanOrEqual(499);
  });

  test("the dashboard states the data date and source, and every stock is reachable", async ({ page }) => {
    const g = guard(page, s);
    await page.goto(`${s.url}/`);
    await expect(page.getByRole("heading", { name: "Momentum Leaderboard" })).toBeVisible({ timeout: 90_000 });
    await expect(page.getByRole("status").filter({ hasText: /Data as of .* close/ })).toBeVisible();
    await expect(page.getByRole("complementary", { name: "Data provenance" })).toContainText("Real NSE data from your own scan");
    await expect(page.getByRole("status").filter({ hasText: /scan .* old/ }), "an old scan is labelled stale, with its age").toBeVisible();
    await expect(page.getByRole("status").filter({ hasText: new RegExp(`${BOARD.length} of ${BOARD.length} stocks`) })).toHaveCount(1, { timeout: 60_000 });      // the rows arrive after the heading
    const narrow = (page.viewportSize()?.width ?? 1440) < 768;
    if (narrow) await page.getByRole("button", { name: /Show all \d+/ }).first().click();                  // phones list cards and offer "Show all" instead of an endless scroll
    const stocks = (narrow ? page.locator("section[aria-label=Stocks] li") : page.locator("table tbody tr")).filter({ has: page.locator("a[href^='/stock/']") });
    for (let i = 0; i < 20 && (await stocks.count()) < BOARD.length; i++) { await stocks.last().scrollIntoViewIfNeeded(); await expect.poll(() => stocks.count(), { timeout: 1500 }).toBeGreaterThan(0).catch(() => {}); }       // the table loads 100 more as the end scrolls into view
    expect(await stocks.count(), "all records are reachable, not only the first page").toBe(BOARD.length);
    await expect(stocks.last()).toContainText(byScore[byScore.length - 1].ticker.replace(".NS", ""));
    g.expectClean();
    expect(g.posts, "nothing is ever sent or traded").toEqual([]);
  });

  test("search reaches stocks beyond page one; filters and sorting are global", async ({ page }) => {
    const g = guard(page, s);
    await page.goto(`${s.url}/`);
    await expect(page.getByRole("heading", { name: "Momentum Leaderboard" })).toBeVisible({ timeout: 90_000 });
    const narrow = (page.viewportSize()?.width ?? 1440) < 768;
    const list = narrow ? page.locator("section[aria-label=Stocks] li") : page.locator("table tbody tr");
    if (narrow) await page.getByRole("button", { name: /Search and filters/ }).click();
    const search = page.getByPlaceholder("Search ticker or name");
    await search.fill(FAR.name.split(" ")[0]);
    await expect(list.filter({ hasText: FAR.ticker.replace(".NS", "") }).first()).toBeVisible();
    await search.fill("");
    if (narrow) await page.getByLabel("Sort by").selectOption("last_price"); else await page.getByRole("button", { name: /^Price$/ }).first().click();
    const top = [...BOARD].sort((a, b) => b.last_price - a.last_price)[0];
    await expect(list.first()).toContainText(top.ticker.replace(".NS", ""));
    const trend = BOARD.filter(r => r.trend_template_pass).length;
    await expect(page.getByText(new RegExp(`Trend Template\\s*${trend}`))).toBeVisible();
    await page.getByRole("button", { name: /^Trend Template\s*\d+/ }).click();
    await expect(page.getByRole("status").filter({ hasText: new RegExp(`${trend} of ${BOARD.length} stocks`) })).toHaveCount(1);
    g.expectClean();
  });

  test("a stock page carries the original v1 information and every value equals the saved record", async ({ page }) => {
    const g = guard(page, s);
    for (const t of SAMPLE) {
      const rec = record(t), st = rec.stock;
      await page.goto(`${s.url}/stock/${encodeURIComponent(t)}`);
      await expect(page.getByRole("heading", { name: t, exact: true })).toBeVisible({ timeout: 60_000 });
      const main = page.locator("main");
      await expect(main).toContainText(/setup & signals/i);
      for (const section of ["MINERVINI TREND TEMPLATE", "TECHNICAL SCORECARD", "RISK METRICS", "FUNDAMENTALS", "ALL SIGNAL SCORES", "TOP 3 CONTRIBUTING FACTORS"]) await expect(main, `${t}: ${section}`).toContainText(new RegExp(section, "i"));
      await expect(main).toContainText(`₹${inr(st.last_price)}`);
      await expect(main).toContainText(`₹${inr(st.week52_low)}–₹${inr(st.week52_high)}`);
      await expect(main).toContainText(String(Math.round(st.composite_score * 10) / 10));
      await expect(main).toContainText(`${Math.round(st.rs_rank)}`);
      await expect(main).toContainText(`RSI (14)`);
      await expect(main).toContainText(`MACD`);
      await expect(main).toContainText(`ATR (14)`);
      await expect(main).toContainText("Stochastic");
      await expect(main).toContainText("Sharpe Ratio");
      await expect(page.locator("canvas").first()).toBeVisible({ timeout: 30_000 });
      const candles = rec.chart.candles;
      await expect(main).toContainText(`${candles.length === 0 ? "" : `Last close ₹${inr(candles[candles.length - 1].close)}`}`);
      await expect(main).toContainText(/no valid forecast/i);
      await expect(main, "the technical score is never presented as a forecast").toContainText("not a forecast");
    }
    await noOverflowAndAxe(page, "stock page");
    g.expectClean();
  });

  test("the stock page shows the Trend Template and Mansfield Stage 2 exactly as the scanner recorded them (0/1 flags, 200-day MA rising)", async ({ page }) => {
    // Regression (20 Nov 2026 scan, ATHERENERG.NS): a recorded mansfield_stage2 of 1 was labelled "Not present", and "200-day MA rising" was shown as
    // unavailable for every stock although the recorded score had counted it (a failing stock could show no failing criterion at all).
    const g = guard(page, s);
    const files = readdirSync(path.join(DATA, "stocks")).filter(f => f.endsWith("_NS.json"));
    const recs = files.map(f => JSON.parse(readFileSync(path.join(DATA, "stocks", f), "utf8")).stock as Record<string, unknown> & { ticker: string; trend_template_criteria: Record<string, boolean | null> });
    const shownOthers = (r: (typeof recs)[number]) => Object.entries(r.trend_template_criteria ?? {}).filter(([k]) => k !== "200-day MA rising").map(([, v]) => v);
    const passing = recs.find(r => r.mansfield_stage2 === 1 && r.trend_template_pass === 1)!;
    const hidden = recs.find(r => r.trend_template_pass === 0 && shownOthers(r).length === 7 && shownOthers(r).every(v => v === true))!;
    const notStage2 = recs.find(r => r.mansfield_stage2 === 0)!;
    expect(passing && hidden && notStage2, "the saved records contain each case").toBeTruthy();
    const open = async (t: string) => {
      await page.goto(`${s.url}/stock/${encodeURIComponent(t)}`);
      await expect(page.getByRole("heading", { name: t, exact: true })).toBeVisible({ timeout: 60_000 });
      await expect(page.locator("li", { hasText: "200-day MA rising" })).toBeVisible();
    };
    const rising = () => page.locator("li", { hasText: "200-day MA rising" }).locator(".sr-only");
    const mansfield = () => page.getByTestId("setup-mansfield-stage-2");

    await open(passing.ticker);
    await expect(mansfield()).toHaveAttribute("data-state", "present");
    await expect(mansfield()).toContainText("Present");
    await expect(mansfield()).not.toContainText("Not present");
    await expect(rising()).toHaveText("Pass");
    await expect(page.locator("main")).toContainText("All criteria met");
    await expect(page.locator("main")).toContainText(String(Math.round((passing.composite_score as number) * 10) / 10));

    await open(hidden.ticker);
    await expect(rising(), `${hidden.ticker}: the criterion that failed is visible`).toHaveText("Fail");
    await expect(page.locator("main")).toContainText("Some criteria not met");

    await open(notStage2.ticker);
    await expect(mansfield()).toHaveAttribute("data-state", "not-present");
    await expect(mansfield()).toContainText("Not present");
    g.expectClean();
  });

  test("compare uses real stocks from the same generation", async ({ page }) => {
    const g = guard(page, s);
    const [a, b] = [SAMPLE[0], SAMPLE[2]];
    await page.goto(`${s.url}/compare?a=${encodeURIComponent(a)}&b=${encodeURIComponent(b)}`);
    await expect(page.locator("main")).toContainText(`₹${inr(record(a).stock.last_price)}`, { timeout: 60_000 });
    await expect(page.locator("main")).toContainText(`₹${inr(record(b).stock.last_price)}`);
    await page.waitForLoadState("networkidle");                               // measure the settled layout, not the loading skeleton
    await noOverflowAndAxe(page, "compare");
    g.expectClean();
  });

  test("sectors group the real stocks by their recorded sector (no 'Unknown classification' for valid records)", async ({ page }) => {
    const g = guard(page, s);
    await page.goto(`${s.url}/sectors`);
    await expect(page.getByRole("heading", { name: "Sectors" })).toBeVisible({ timeout: 60_000 });
    await expect(page.locator("table tbody tr").first()).toBeVisible({ timeout: 60_000 });
    const sectors = new Set(BOARD.map(r => r.sector).filter(Boolean));
    expect(await page.locator("table tbody tr").count()).toBe(sectors.size);
    await expect(page.locator("main")).not.toContainText("Unknown classification");
    await noOverflowAndAxe(page, "sectors");
    g.expectClean();
  });

  test("every page is accessible, titled, free of developer wording, and the active tab is marked", async ({ page }) => {
    const g = guard(page, s, [{ status: 404, path: /^\/nonexistent-page$/, why: "the 404 page is requested on purpose" }]);                       // the 404 page is requested on purpose; no other failing response is tolerated
    const pages: Array<[string, RegExp]> = [["/", /^Market/], ["/docs", /Methodology|Docs|How/i], ["/watchlist", /^Watchlist/], ["/ask", /^Ask TrendRadar/], ["/sectors", /^Sectors/], [`/compare?a=${encodeURIComponent(SAMPLE[0])}&b=${encodeURIComponent(SAMPLE[2])}`, /^Compare/], ["/nonexistent-page", /^Page not found/]];
    for (const [route, title] of pages) {
      await page.goto(`${s.url}${route}`);
      await page.waitForLoadState("networkidle");
      await expect(page).toHaveTitle(title);
      const text = await page.locator("body").innerText();
      expect(text, `${route}: no developer wording`).not.toMatch(/legacy|--ui|--legacy-data|rows displayed/i);
      await noOverflowAndAxe(page, route);
    }
    await page.goto(`${s.url}/stock/${encodeURIComponent(SAMPLE[0])}`);
    await expect(page.getByRole("navigation", { name: "Primary" }).getByRole("link", { name: "Market" })).toHaveAttribute("aria-current", "page");
    g.expectClean();
  });

  test("the leaderboard says how it is sorted, and small screens show values beside every ticker", async ({ page }) => {
    const g = guard(page, s);
    await page.goto(`${s.url}/`);
    await expect(page.getByRole("heading", { name: "Momentum Leaderboard" })).toBeVisible({ timeout: 90_000 });
    await expect(page.getByRole("status").filter({ hasText: /\d+ of \d+ stocks, sorted by/ })).toHaveCount(1);
    const narrow = (page.viewportSize()?.width ?? 1440) < 768;
    if (narrow) {
      const first = page.locator("section[aria-label=Stocks] li").first();
      await expect(first).toBeVisible();
      await expect(first, "price, score and RS are visible without horizontal scrolling").toContainText(/₹[\d,]+\.\d\d/);
      await expect(first).toContainText("Score");
      await expect(first).toContainText("RS rank");
      await page.getByRole("button", { name: /Show all \d+/ }).first().click();
      await expect(page.locator("section[aria-label=Stocks] li")).toHaveCount(BOARD.length);
    }
    g.expectClean();
  });

  test("forecasts are never invented, and research states exactly what each tool needs", async ({ page }) => {
    const g = guard(page, s);
    await page.goto(`${s.url}/forecasts`);
    await expect(page.getByRole("heading", { name: "Forecasts", exact: true })).toBeVisible({ timeout: 60_000 });
    await expect(page.getByText("No valid forecast")).toHaveCount(3);
    await expect(page.getByText(/No research ranking is available on this machine yet/), "an empty workstation says so, without a failed request").toBeVisible();
    const text = await page.locator("main").innerText();
    expect(text).toContain("none is invented");
    expect(text).toContain("not evidence of skill");
    expect(text, "no confidence percentage, probability or target price is ever shown").not.toMatch(/\d+(\.\d+)?\s*%\s*(probability|confidence|chance|upside)|target price|expected return of/i);
    await noOverflowAndAxe(page, "forecasts");
    await page.goto(`${s.url}/research`);
    await expect(page.getByRole("heading", { name: "Research", exact: true })).toBeVisible();
    await expect(page.locator("main")).toContainText("Runs on invented fixture data only");
    await expect(page.locator("main")).not.toContainText("SYNTHETIC_EXAMPLE");
    await noOverflowAndAxe(page, "research");
    g.expectClean();
  });

  test("forecasts page presents the earnings candidate and the context studies as exploratory research, never as a forecast", async ({ page }) => {
    const g = guard(page, s);
    // the seeded workspace has no research files: patch the live status response with a payload of the new shape (the backend reader allow-lists the same fields)
    await page.route("**/api/v2/serving/forecast/status", async route => {
      const res = await route.fetch();
      const body = await res.json();
      body.research_ranking = { schema: "TR_FORECAST_CURRENT_V1", status: "RESEARCH_ONLY", evidence_grade: "PROSPECTIVE_SHADOW", origin_session: "2026-11-19", meaning: "cross-sectional rank", eligible_count: 480, rank_correlation_with_v1: 0.4,
        rows: [{ ticker: "AAA.NS", combo_pct: 99, risk_pct: 40, ensemble_pct: 98, v1_pct: 90, v1_score: 70, earn_pct: 97, models_agreeing_top_quintile: 3, earnings_context: { period_end: "30-Sep-2026", published: "2026-11-05", basis: "CONSOLIDATED", rev_yoy: 0.12, np_yoy: -0.3, margin: 0.08, loss: 1 } },
               { ticker: "BBB.NS", combo_pct: 95, risk_pct: 50, ensemble_pct: 92, v1_pct: 80, v1_score: 65, earn_pct: null, models_agreeing_top_quintile: 2, earnings_context: null }] };
      body.earnings_candidate = { candidate_version: "EARN_F38E_v1", status: "EXPERIMENTAL", predictions: 5, predictions_prospective: 0, origins: ["2026-11-19"], latest_origin: "2026-11-19", latest_matched_share: 0.61, parser_version: "e1-2026-11-20", matured_ensemble_origins: 0, matured_ensemble_mean_rank_ic: null };
      body.context_studies = { schema: "TR_CONTEXT_STUDIES_V1", generated_utc: "2026-11-20T10:00:00Z", separation_note: "Historical context studies are exploratory and do not influence the default ranking.",
        rows: [{ id: "earnings_v11", title: "As-filed quarterly earnings features", target: "20-session cross-sectional rank", verdict: "NOT_SUPPORTED", evidence_grade: "EXPLORATORY_HISTORICAL", prereg_sha256: "ab".repeat(32), headline: [{ label: "ALL: candidate minus baseline", value: "+0.002 over 300 origins" }], note: "no analyst consensus exists" }] };
      await route.fulfill({ response: res, json: body });
    });
    await page.goto(`${s.url}/forecasts`);
    await expect(page.getByRole("heading", { name: "Forecasts", exact: true })).toBeVisible({ timeout: 60_000 });
    const cand = page.getByRole("region", { name: "Experimental earnings candidate", exact: true });
    await expect(cand).toContainText("EARN_F38E_v1");
    await expect(cand).toContainText("not validated");
    await expect(cand).toContainText("not a surprise against analyst or market expectations");
    await expect(cand).toContainText("61%");
    const ctx = page.getByRole("region", { name: "Context studies", exact: true });
    await expect(ctx).toContainText("Not supported");
    await expect(ctx).toContainText("EXPLORATORY_HISTORICAL");
    await expect(ctx).toContainText("do not influence the default ranking");
    const rank = page.getByRole("region", { name: "Research ranking", exact: true });
    await expect(rank).toContainText("quarter ended 30-Sep-2026, filed 2026-11-05 (consolidated); revenue +12% on the year; profit -30% on the year; margin 8%; net loss");
    await expect(rank).toContainText("no filed quarter on record");
    const text = await page.locator("main").innerText();
    expect(text, "no confidence percentage, probability or target price is ever shown").not.toMatch(/\d+(\.\d+)?\s*%\s*(probability|confidence|chance|upside)|target price|expected return of|surprise score/i);
    await noOverflowAndAxe(page, "forecasts earnings");
    g.expectClean();
  });

  test("a named stock shows its research range, dates, forecast history and evidence; every other state is explicit", async ({ page }) => {
    const g = guard(page, s);
    // UI mechanics only: the API answers are stubbed (the seeded workspace has no research journal); the real-data path is verified separately against the live app
    const study = (id: string, title: string, verdict: string) => ({ id, title, verdict, evidence_grade: "EXPLORATORY_HISTORICAL", prereg_sha256: "cd".repeat(32), headline: [{ label: "ALL: risk-scaled range minus history", value: "+1.54% (p 0.002)" }], note: "development data only" });
    const rp = { relative: 0.00064, ci95_block_relative: [0.00011, 0.00114], stack: { p_max: 0.041 }, share_positive: 0.63, years_positive: 0.75, mde_relative_80pct_one_sided_05: 0.00065, futility_upper95_relative: 0.00107, rank_ic_diff: { mean: 0.0066, ci95_block: [0.0028, 0.011], share_positive: 0.6 } };
    const replayUni = { matched_origins: 407, first: "2019-01-07", last: "2026-10-19", counts: { distinct_origins: 407, distinct_matched_stocks: 472, distinct_filing_versions_published_in_window: 12715, distinct_issuers_with_filings: 494, mean_matched_per_origin: 368.6, mean_eligible_per_origin: 391.1 }, mean_rank_ic: { R_BASE: 0.056, R_EARN: 0.0626 },
      paired_primary: { "R_EARN vs R_BASE": rp, "R_EARN vs R_AVAIL": rp, "R_EARN vs R_SHUF": rp }, by_time_block: {}, top20: { R_BASE: { mean_m1: 0.0347 }, R_EARN: { mean_m1: 0.0357 } }, top20_paired_m1_earn_minus_base: { mean_diff: 0.001, ci95_block: [-0.0009, 0.003] },
      net_execution_kept_panel: { annualised_net: { R_BASE: 0.381, R_EARN: 0.394 }, first: "2019-02-01", last: "2026-10-19", paired_annualised_earn_minus_base: { mean: 0.0098, ci95_block: [-0.0124, 0.0322] } }, all_eligible_fallback: { origins: 407, mean_stocks: 391 } };
    const replayEx = { label: "HISTORICAL REPLAY, made on 2026-11-22: the origin lies in the past.", ticker: "AAA.NS", issuer: "AAA", origin_session: "2026-01-05", selection: { rule: "rule fixed before any prediction was viewed", origins_in_window: 82, candidates: 271, chosen_index: 135 },
      timeline: { decision_cutoff_ist: "2026-01-05 15:30 (market close of the origin session)", entry_session: "2026-01-06", exit_session: "2026-02-04", last_training_label_origin: "2025-11-24", last_training_label_exit_session: "2025-12-22", training_rule: "x", training_rows: 225790, model_sha256: { R_BASE: "32ac4d0e" }, generation_replay_utc: "2026-11-22T06:17:29+00:00", outcome_read_after_predictions_persisted: true, news_source: "NSE" },
      source_facts: { document_id: "I124749", basis: "consolidated", period: "01-Jul-2025 to 30-Sep-2025", published_ist: "2025-11-06 14:46:58", assigned_session: "2025-11-06", revenue_crore: 758.09, net_profit_crore: 101.92, year_ago_base: { revenue_crore: 558.13, net_profit_crore: 52.47, source: "the stored filing of the same quarter one year earlier" }, features_at_cutoff: { e_rev_yoy: 0.3583, e_np_yoy: 0.9424, e_margin: 0.1344 }, units: "rupee crore", feature_rules: "x" },
      excluded_release: { document_id: "I139153", period: "01-Oct-2025 to 31-Dec-2025", published_ist: "2026-01-30 16:37:17", assigned_session: "2026-02-02", revenue_crore: 731.38, net_profit_crore: 27.42, why_excluded: "It was published 2026-01-30 16:37:17 IST, after the cutoff of the origin.", feature_value_after_release_not_used: {} },
      predictions: [{ model: "R_BASE", description: "R_BASE: no earnings", predicted_log_return: 0.017937, predicted_simple_return_percent: 1.81, rank: 26, of: 466, percentile: 94.6 }, { model: "R_EARN", description: "R_EARN: with earnings", predicted_log_return: 0.022454, predicted_simple_return_percent: 2.271, rank: 28, of: 466, percentile: 94.2 }],
      constant_comparators: { training_mean_log_return: 0.0117, zero_log_return: 0 }, outcome: { realised_log_return: -0.19204, realised_simple_return_percent: -17.473, entry_session: "2026-01-06", entry_open_adjusted: 958.5665, exit_session: "2026-02-04", exit_close_adjusted: 791.0799, cross_sectional_rank: 447, of: 466, cross_sectional_percentile: 4.1, universe_median_simple_return_percent: -4.187, target: "Y_EXEC_LOG_v1" },
      paired_comparison: { abs_error_log_R_BASE: 0.209977, abs_error_log_R_EARN: 0.214494, earnings_model_closer: false, note: "One stock-date is an illustration, not evidence." }, price_only_range: { model: "DIST_RISK_v1 (D_RISK): PRICE-ONLY risk-scaled range", quantile_levels: ["5%", "25%", "50%", "75%", "95%"], simple_return_percent: [-15.51, -5.52, 1.1, 8.72, 22.48], realised_simple_return_percent: -17.473, realised_position: "below the 5% quantile", inside_90_interval: false }, not_run: "ensemble ranks not stored" };
    const accU = { dates: 407, first: "2019-01-07", last: "2026-10-19", meaningful_pp: 0.1, stocks_per_date: { eligible_mean: 391.1, scored_mean: 391.1, with_as_filed_earnings_mean: 368.6, coverage_of_eligible_with_outcome: 0.9999 },
      forecasts: { R_BASE: { label: "Model without earnings", mae_pp: 8.464, bias_pp: -0.859, rmse_pp: 11.985, mae_ci95_block: [7.8, 9.3] }, R_EARN: { label: "Model with earnings", mae_pp: 8.462, bias_pp: -0.859, rmse_pp: 11.983, mae_ci95_block: [7.8, 9.3] }, ZERO: { label: "Forecast of zero return", mae_pp: 8.483, bias_pp: -1.877, rmse_pp: 12.089, mae_ci95_block: [7.8, 9.4] }, HIST_MEAN: { label: "Historical average (outcomes known at the date)", mae_pp: 8.47, bias_pp: -0.89, rmse_pp: 12.0, mae_ci95_block: [7.8, 9.4] } },
      paired: { "R_EARN vs R_BASE": { mae_improvement_pp: 0.0022, ci95_block_pp: [0.0001, 0.0043], conservative_p: 0.064, share_of_dates_better: 0.57, rmse_improvement_pp: 0.0024, meaningful: false }, "R_EARN vs ZERO": { mae_improvement_pp: 0.0215, ci95_block_pp: [-0.0534, 0.1205], conservative_p: 0.4, share_of_dates_better: 0.55, rmse_improvement_pp: 0.1, meaningful: false } },
      common_move: { R_BASE: { share_of_squared_error_from_missing_the_shared_move: 0.274, mae_pp_if_shared_move_were_known: 7.242, rmse_of_shared_move_error_pp: 6.28 } } };
    const audit = { audited: "2026-11-22", corrections: [{ ticker: "GPIL.NS", date: "2024-01-01", ratio: 5 }, { ticker: "CGCL.NS", date: "2024-01-01", ratio: 4 }], verdict_before: "INCONCLUSIVE", verdict_after: "FUTILE", typical_miss_pp: { ALL: { R_EARN: [8.4616, 8.459] } }, gain_over_hist_mean_pp: { ALL: [0.00888, 0.00913] }, relative_error_reduction_pct: { ALL: [0.0639, 0.0553] },
      futility_bound_pct: { before: [0.105, 0.108], after: [0.0957, 0.0981], margin: 0.1, seeds_below_margin_after: 12, seeds: 12 }, eligible_per_date: { ALL: [391.15, 391.55] }, remaining_max_change_pp: { ALL: { unresolved_break_rows: 22, unresolved_vs_hist_mean: 0.00006, all_flagged_rows: 1694, all_flagged_vs_hist_mean: 0.00609 } },
      top20_vs_simple_momentum: { ALL: { after: { dates: 407, mean_return_pct: { R_EARN: 3.607, MOM: 3.283 }, earnings_minus_momentum_pp: { mean_diff_pp: 0.324, ci95_block_pp: [-0.447, 1.246] }, net_annualised_pct: { R_EARN: 39.9, MOM: 32.4 } } } }, unresolved: "breaks without an exchange bar stay uncorrected and visible" };
    const replayFor = (t: string) => ({ aggregate: { audit, accuracy: { units: "percentage points of the simple 20-session return", error_definition: "error = forecast - actual", universes: { ALL: accU, TOP250: accU } }, label: "HISTORICAL REPLAY (exploratory development evidence, not a forecast and not confirmation)", grade: "EXPLORATORY_HISTORICAL", question: "Do the eight as-filed earnings features improve a simple return model?", target: "Y_EXEC_LOG_v1", prereg_sha256: "ab".repeat(32), decision: { verdict: "INCONCLUSIVE" }, universes: { ALL: replayUni } }, example_ticker: "AAA.NS", example_origin: "2026-01-05", example: t === "AAA.NS" ? replayEx : null });
    const base = (t: string, state: string, over: Record<string, unknown> = {}) => ({
      schema: "TR_STOCK_FORECAST_V2", ticker: t, state, reasons: [],
      projection: { schema: "TR_PUBLIC_FORECAST_PROJECTION_V1", confirmation_receipt: "ABSENT", range_state: { state: "AVAILABLE", reason: null }, outcome_policy: "sealed" },
      heads: { ranking: { origin_session: "2026-11-20", horizon_sessions: 20, entry_session: "2026-11-23", exit_session: "2026-12-21", calendar_basis: "EXCHANGE_CALENDAR", holidays_in_window: ["2026-11-24"], lifecycle: "BEFORE_ENTRY", age_days: 1 },
               distribution: { origin_session: "2026-11-13", horizon_sessions: 20, entry_session: "2026-11-16", exit_session: "2026-12-14", calendar_basis: "EXCHANGE_CALENDAR", holidays_in_window: ["2026-11-24"], lifecycle: "IN_WINDOW", age_days: 8 } },
      feed_freshness: { updated_utc: "2026-11-21T15:00:00+00:00", fully_refreshed: false, stale_optional_inputs: ["announcements"] },
      as_of: { replay_status: { status: "SNAPSHOT_FAILED", detail: "FAILED: OSError", manifest_sha256: null }, timeline: { origin_close_ist: "2026-11-20T15:30+05:30", data_cutoff_utc: { prices_last_fetch_utc: "2026-11-21T14:52:55+00:00", filings_last_fetch_utc: "2026-11-21T21:06:35+00:00" }, candidate_frozen_utc: "2026-11-21T14:45:06+00:00", pipeline_amendments_utc: [], issued_ist: "2026-11-22T03:03+05:30", issued_hours_before_entry: 30.2, first_entry_open_ist: "2026-11-23T09:15+05:30", first_entry_open_basis: "exchange calendar", recorded_in_record: true, not_recorded: [] }, origin_session: "2026-11-20", forecast_created_utc: "2026-11-21T14:50:00+00:00", input_age_days: 1, horizon_sessions: 20, entry_not_before: "2026-11-23", exit_about: "2026-12-21", entry_rule: "open of the first session after the origin", exit_rule: "close of the 20th session after the origin (about)", method_version: "DIST_RISK_v1 / frozen ranking models", eligible_count: 487, distribution_forecasted_count: 487 },
      ranking: { status: "RESEARCH_ONLY", combo_pct: 71, ensemble_pct: 64, v1_pct: 80, risk_pct: 35, earnings_context: { period_end: "30-Sep-2026", published: "2026-10-30", basis: "CONSOLIDATED", rev_yoy: 0.2857, np_yoy: 0.3376, margin: 0.0888, loss: 0 }, earnings_context_age_days: 21, earnings_input: { status: "EARNINGS_USED", detail: null, aggregate: { eligible: 489, used: 470, by_status: { EARNINGS_USED: 470 } } }, origin_session: "2026-11-20", eligible_count: 487, meaning: "a percentile of this stock among the eligible stocks (100 = ranked best): not an expected return, not a probability and not a price target" },
      distribution: { status: "EXPERIMENTAL", model: "D_RISK", target: "Y_EXEC_LOG_v1", quantile_levels: ["5%", "25%", "50%", "75%", "95%"], return_percent: [-12.3, -5.1, 0.6, 6.4, 14.8], interval90_percent: [-12.3, 14.8], interval50_percent: [-5.1, 6.4], history_baseline_percent: [-13.0, -5.5, 0.2, 6.0, 15.5], evidence_grade: "PROSPECTIVE_SHADOW", weights_sha256: "ef".repeat(32), data_sha256: "01".repeat(32), units: "percent return over the holding period, from the open of the first session after the origin to the close of the 20th session after it", median_note: "the middle quantile is the distribution's centre, not a supported expected-return forecast" },
      history: [{ origin_session: "2026-11-20", written_utc: "2026-11-21T14:50:00+00:00", evidence_grade: "PROSPECTIVE_SHADOW", issue_class: "PROTECTED_PRE_RECEIPT", interval90_percent: [-12.3, 14.8], interval50_percent: [-5.1, 6.4], entry_session: "2026-11-23", exit_session: "2026-12-21", lifecycle: "BEFORE_ENTRY", outcome_visibility: "SEALED", outcome: null },
                { origin_session: "2025-01-10", written_utc: "2026-11-20T14:00:00+00:00", evidence_grade: "EXPOSED_DEVELOPMENT_REHEARSAL", issue_class: "AUTHORISED_HISTORICAL", interval90_percent: [-11.0, 13.2], interval50_percent: [-4.8, 5.9], entry_session: "2025-01-13", exit_session: "2025-02-07", lifecycle: "EXPIRED", outcome_visibility: "VISIBLE", outcome: { state: "SCORED", realised_percent: 3.4, inside_interval90: true, unresolved_reason: null } }],
      evidence: { distribution_study: study("distribution_v13", "Named-stock return range", "INCONCLUSIVE"), ranking_study: study("topselect_v12", "Top-20 selection", "INCONCLUSIVE"),
                  prospective: { price_journal: { predictions_prospective: 24, distinct_prospective_origins: 1, outcomes_prospective: 0 }, distribution_journal: { predictions_prospective: 4, distinct_prospective_origins: 1, windows_ended_prospective: 0, performance: "sealed until the single registered confirmation decision (not before 2027-06-14)" } }, validated: false, label: "No forecast of this workstation is validated: historical tests are exploratory and prospective records have not matured." },
      context_event: { source: "US Federal Reserve, official table of federal funds target-rate changes", source_url: "https://www.federalreserve.gov/monetarypolicy/openmarket.htm", effective_date: "2026-09-17", announcement_date: "2026-09-16", announcement_quality: "SCHEDULED_MEETING_CONFIRMED", change_bp: 25, range_low: 3.75, range_high: 4.0, units: "basis points; ranges in percent", released_about: "14:00 US Eastern on the announcement date (standard practice for scheduled meetings)", first_seen_locally_utc: "2026-11-21T14:49:00+00:00", last_checked_utc: "2026-11-21T14:49:00+00:00", label: "an announced change, not a surprise; shown as context only and not an input of the range or the ranking" },
      not_claims: ["not an expected return", "not a probability that the stock rises", "not a price target", "not advice"], replay: replayFor(t),
      price_data: t === "AAA.NS" ? { break_session: "2026-01-01", ratio: 1.5, what: "adjusted one session early", records_in_journal: 29, price_data_version: "UNCORRECTED_PROVIDER_SERIES", how_to_read: "the inputs contain a false -33% session", frozen_v1_by_origin: { "2026-11-20": { recorded_basis_uncorrected: 52.82, with_corrected_series: 70.66 } } } : null, ...over });
    await page.route("**/api/v2/serving/forecast/operations", route => route.fulfill({ json: { schema: "TR_OPERATIONS_RECEIPT_V1", as_of_ist: "2026-11-28T10:00+05:30", first_origin: "2026-11-20", scheduled_opportunities: 2,
      tally: { PENDING: 0, OPEN: 0, ISSUED: 1, ISSUED_PARTIAL: 0, ISSUED_LATE: 0, ABSTAINED: 0, MISSED: 1 }, midweek_issues_not_counted: ["2026-11-23"], confirmation_counts: { counted_weeks: 1, sample: 26, earliest_decision: "2027-06-14" },
      weeks: [{ origin: "2026-11-20", weekday: "Friday", state: "ISSUED", attempts: 1, runs_started: 1, support: { eligible: 489, four_leg_common: 479, d_risk_share: 1, four_leg_share: 0.98, meets_issuance_floor_d_risk_50pct: true, meets_registered_four_leg_floor_95pct: true } },
              { origin: "2026-11-27", weekday: "Friday", state: "MISSED", attempts: 0, runs_started: 0 }], sealed: "no outcome, hit, coverage, loss or drift statistic is read or shown here; the 26-week decision stays sealed until its gate" } }));
    await page.route("**/api/v2/serving/forecast/universe", route => route.fulfill({ json: { schema: "TR_FORECAST_UNIVERSE_V1", origin_session: "2026-11-20", eligible_count: 2, rows: [{ ticker: "AAA.NS", combo_pct: 71, risk_pct: 35 }, { ticker: "OLD.NS", combo_pct: 20, risk_pct: 60 }] } }));
    await page.route("**/api/v2/serving/forecast/stock/**", route => {
      const t = decodeURIComponent(route.request().url().split("/").pop() ?? "");
      if (t === "ZZZ") return route.fulfill({ json: base("ZZZ.NS", "NOT_IN_RESEARCH_UNIVERSE", { reasons: ["this stock was not among the securities eligible for the research ranking at the latest origin"], ranking: null, distribution: null, history: [] }) });
      if (t === "UNK") return route.fulfill({ json: base("UNK.NS", "AVAILABLE", { distribution: null, reasons: ["the range's drift-monitor state could not be read or is corrupt; the range is withheld until a valid state is written"], projection: { schema: "TR_PUBLIC_FORECAST_PROJECTION_V1", confirmation_receipt: "ABSENT", range_state: { state: "UNKNOWN", reason: "the range's drift-monitor state could not be read or is corrupt; the range is withheld until a valid state is written" }, outcome_policy: "sealed" } }) });
      if (t === "OLD") return route.fulfill({ json: base("OLD.NS", "EXPIRED", { reasons: ["the latest forecast is from origin 2026-09-01, 80 days ago: its exit date has passed. Run ./trendradar refresh for a new origin"] }) });
      return route.fulfill({ json: base("AAA.NS", "AVAILABLE") });
    });
    await page.goto(`${s.url}/forecasts`);
    await expect(page.getByRole("heading", { name: "Forecasts", exact: true })).toBeVisible({ timeout: 60_000 });
    const ops = page.getByTestId("operations");
    await expect(ops).toContainText("Issued on time 1");
    await expect(ops).toContainText("missed 1");
    await expect(ops.locator('tr[data-state="MISSED"]')).toContainText("missed (never backfilled)");
    await expect(ops).toContainText("479 of 489");
    await expect(ops).toContainText("Manual midweek issues (kept, never counted): 2026-11-23");
    const lookup = async (sym: string) => { await page.getByLabel("NSE symbol").fill(sym); await page.getByRole("button", { name: "Show forecast" }).click(); };
    await lookup("aaa");
    const panel = page.getByRole("region", { name: "Research forecast for AAA.NS", exact: true });
    await expect(panel).toHaveAttribute("data-state", "AVAILABLE");
    await expect(panel.getByTestId("forecast-state")).toContainText("Experimental research forecast. Not validated.");
    await expect(panel.getByTestId("interval90")).toContainText("-12.3% to +14.8%");
    await expect(panel.getByTestId("interval50")).toContainText("-5.1% to +6.4%");
    await expect(panel).toContainText("Entry, no earlier than");
    await expect(panel).toContainText("2026-11-23 (open)");
    await expect(panel).toContainText("2026-12-21 (close)");
    await expect(panel).toContainText("20 trading sessions");
    await expect(panel).toContainText("487 of 487 eligible");
    await expect(panel.getByTestId("rank")).toContainText("71");
    await expect(panel.getByRole("img", { name: /90% range -12\.3% to \+14\.8%/ })).toBeVisible();
    await expect(panel.getByRole("table", { name: "Return quantiles in percent" })).toContainText("Own history, last 3 years");
    const hist = panel.getByTestId("history");
    await expect(hist.getByTestId("sealed")).toHaveText("sealed until the registered decision");                    // a live record of the registered study: no realised value, no hit
    await expect(hist.locator('tr[data-visibility="SEALED"]')).toHaveCount(1);
    await expect(hist).toContainText("+3.4%");                                                                         // a labelled development rehearsal keeps its historical outcome
    await expect(panel.getByTestId("outcome-policy")).toContainText("sealed for every stock until its single confirmation decision");
    await expect(panel.getByTestId("head-ranking")).toHaveAttribute("data-lifecycle", "BEFORE_ENTRY");
    await expect(panel.getByTestId("head-distribution")).toContainText("2026-11-13");
    await expect(panel.getByTestId("head-distribution")).toContainText("2026-12-14");
    await expect(panel.getByTestId("range-state")).toHaveAttribute("data-state", "AVAILABLE");
    await expect(panel.getByTestId("feed-freshness")).toContainText("not fully refreshed (stale: announcements)");
    await expect(panel.getByTestId("prospective")).toContainText("holding windows ended 0; performance sealed");
    await expect(panel.getByTestId("study-distribution_v13")).toHaveText("Inconclusive");
    await expect(panel.getByTestId("not-validated")).toContainText("No forecast of this workstation is validated");
    await expect(panel.getByTestId("prospective")).toContainText("Several records on one date are one forecast date");
    await expect(panel.getByTestId("context-event")).toContainText("raised by 25 basis points to 3.75–4.00%, effective 2026-09-17");
    await expect(panel.getByTestId("context-event")).toContainText("not a surprise");
    await expect(panel.getByTestId("timeline")).toContainText("30.2 hours before the first entry");
    await expect(panel.getByTestId("timeline")).toContainText("Five moments, kept apart");
    await expect(panel.getByTestId("replay-status")).toContainText("keeping the inputs failed when this record was issued");
    await expect(panel.getByTestId("earnings-context")).toContainText("Quarter ended 30-Sep-2026, filed 2026-10-30 (consolidated); revenue +29% on the year; profit +34% on the year; net margin 8.88%.");
    await expect(panel.getByTestId("earnings-context")).toContainText("Filed 21 days before this forecast");
    await expect(panel.getByTestId("earnings-input")).toContainText("Yes: at least one as-filed earnings feature was available");
    await expect(panel.getByTestId("earnings-input")).toContainText("470 of 489 eligible stocks");
    await expect(panel.getByTestId("earnings-context")).toContainText("not an input of the range");
    const rep = panel.getByTestId("replay");                                              // the historical replay: aggregate on every stock, the dated example on its own stock
    await expect(rep.getByTestId("replay-label")).toContainText("not a forecast");
    await expect(rep.getByTestId("replay-verdict")).toHaveText("Inconclusive");
    await expect(rep.getByTestId("replay-ALL")).toContainText("407 weekly dates, 2019-01-07 to 2026-10-19");
    await expect(rep.getByTestId("replay-ALL")).toContainText("+0.064%");
    await expect(panel.getByTestId("price-data-note")).toContainText("29 journal records");
    await expect(panel.getByTestId("price-data-note")).toContainText("2026-11-20: 52.82 recorded, 70.66 corrected");
    await expect(rep.getByTestId("replay-audit")).toContainText("Data audit of 2026-11-22");
    await expect(rep.getByTestId("audit-corrections")).toContainText("GPIL 2024-01-01, ratio 5");
    await expect(rep.getByTestId("audit-verdict")).toContainText("moved from Inconclusive to Futile");
    await expect(rep.getByTestId("audit-verdict")).toContainText("0.096–0.098% after");
    await expect(rep.getByTestId("audit-gain")).toContainText("0.0089 pp before, 0.0091 pp after");
    await expect(rep.getByTestId("audit-momentum")).toContainText("3.61% against 3.28%");
    await expect(rep.getByTestId("replay-accuracy")).toContainText("How far off were the predicted returns?");
    await expect(rep.getByTestId("accuracy-ALL")).toContainText("All eligible stocks in the 499-name store: 407 weekly dates, 2019-01-07 to 2026-10-19");   // population, dates
    await expect(rep.getByTestId("accuracy-TOP250")).toContainText("250 most traded stocks in the 499-name store:");
    await expect(rep.getByTestId("replay-accuracy")).toContainText("simple 20-session return");                           // horizon of every error figure
    await expect(rep.getByTestId("benchmark-note")).toHaveText("On the separate point-in-time liquid-250 benchmark (the 250 most traded stocks as known on each of the same 407 dates, next open to the 20th close), the historical median missed by 8.24 percentage points.");
    await expect(rep.getByTestId("mae-ALL-R_BASE")).toHaveText("8.46 pp");
    await expect(rep.getByTestId("mae-ALL-ZERO")).toHaveText("8.48 pp");
    await expect(rep.getByTestId("shared-ALL")).toContainText("27% of the squared error");
    await expect(rep.getByTestId("shared-ALL")).toContainText("from 8.46 to 7.24 percentage points");
    await expect(rep.getByTestId("typical-R_BASE")).toHaveText("8.46 pp");
    await expect(rep.getByTestId("replay-source")).toContainText("Revenue ₹758.09 crore against ₹558.13 crore a year earlier");
    await expect(rep.getByTestId("replay-excluded")).toContainText("after the cutoff");
    await expect(rep.getByTestId("replay-predictions")).toContainText("+0.0179");
    await expect(rep.getByTestId("replay-predictions")).toContainText("26 of 466");
    await expect(rep.getByTestId("replay-outcome")).toContainText("-17.47%");
    await expect(rep.getByTestId("replay-outcome")).toContainText("not closer");
    await expect(rep.getByTestId("replay-range")).toContainText("below the 5% quantile");
    const text = await page.locator("main").innerText();
    expect(text, "no confidence percentage, probability or target price is ever shown").not.toMatch(/\d+(\.\d+)?\s*%\s*(probability|confidence|chance|upside)|target price|expected return of|surprise score/i);
    await noOverflowAndAxe(page, "forecast stock");
    await lookup("zzz");
    const none = page.getByRole("region", { name: "Research forecast for ZZZ.NS", exact: true });
    await expect(none).toHaveAttribute("data-state", "NOT_IN_RESEARCH_UNIVERSE");
    await expect(none.getByTestId("forecast-state")).toContainText("this stock is not in the research universe");
    await expect(none.getByTestId("interval90"), "no range is invented for a stock without a forecast").toHaveCount(0);
    await lookup("unk");
    const unk = page.getByRole("region", { name: "Research forecast for UNK.NS", exact: true });
    await expect(unk.getByTestId("range-state")).toHaveAttribute("data-state", "UNKNOWN");
    await expect(unk.getByTestId("range-state")).toContainText("verification unavailable: the range is withheld");
    await expect(unk.getByTestId("interval90"), "an unverifiable drift state never shows a range").toHaveCount(0);
    await expect(unk).toContainText("could not be read or is corrupt");
    await lookup("old");
    const old = page.getByRole("region", { name: "Research forecast for OLD.NS", exact: true });
    await expect(old).toHaveAttribute("data-state", "EXPIRED");
    await expect(old).toContainText("its exit date has passed");
    await expect(old.getByTestId("replay-example")).toHaveCount(0);                          // another stock shows the aggregate and a pointer, never someone else's example
    await old.getByRole("button", { name: "Open the example" }).click();
    await expect(page.getByRole("region", { name: "Research forecast for AAA.NS", exact: true }).getByTestId("replay-example")).toBeVisible();
    await noOverflowAndAxe(page, "forecast stock replay example");
    g.expectClean();
  });

  test("Ask is honest when the assistant is not set up: no key, no grant, nothing sent anywhere, no invented answer", async ({ page }) => {
    const g = guard(page, s);
    await page.goto(`${s.url}/ask`);
    await expect(page.getByRole("heading", { name: "Ask TrendRadar" })).toBeVisible({ timeout: 60_000 });
    await expect(page).toHaveTitle(/^Ask TrendRadar/);
    await expect(page.getByRole("status").filter({ hasText: /not set up|not ready/i })).toContainText("./trendradar ai setup");
    const providers = page.locator("details", { hasText: "AI providers (free tiers only)" });
    await providers.locator("summary").click();
    for (const name of ["Groq", "Cloudflare Workers AI", "OpenRouter (:free models)", "NVIDIA Build"]) await expect(providers).toContainText(name);
    await expect(providers, "NVIDIA is shown as evaluation-only, never as usable").toContainText("evaluation only");
    await expect(providers).toContainText("Nothing is ever paid for");
    for (const mode of ["Discover", "Investigate", "Explain", "Monitor"]) await expect(page.getByRole("radiogroup", { name: "Mode" }).getByText(mode, { exact: true })).toBeVisible();
    await page.getByRole("textbox", { name: "Your question" }).fill("Compare HFCL and LAURUSLABS");       // role-based: a streamed hidden server copy of the form can briefly exist
    await expect(page.getByRole("button", { name: "Ask", exact: true }), "cannot submit while the assistant is not ready").toBeDisabled();
    expect(await page.locator("body").innerText()).not.toMatch(/gsk_|GROQ_API_KEY|legacy/i);
    await page.getByRole("link", { name: "What is sent to Groq" }).click();
    await expect(page.getByRole("heading", { name: /The AI assistant \(Ask\)/ })).toBeVisible();
    await noOverflowAndAxe(page, "ask");
    g.expectClean();
    expect(g.posts, "the page sent nothing").toEqual([]);
    // the real POST path (proxy -> capability header -> backend) answers with an honest state, not a model answer
    const res = await page.request.post(`${s.url}/api/v2/copilot/ask`, { data: { question: "Compare HFCL and LAURUSLABS", mode: "investigate" } });
    expect(res.status()).toBe(200);
    const body = await res.json();
    expect(body).toMatchObject({ status: "AI_NOT_CONFIGURED", findings: [], interpretation: [], gaps: [] });
    expect(JSON.stringify(body)).not.toMatch(/gsk_/);
    expect((await page.request.post(`${s.url}/api/v2/copilot/ask`, { data: { question: "x", mode: "nope", extra: 1 } })).status()).toBe(422);
  });

  test("Ask renders every answer state safely: hostile text stays text, long text does not break the layout, unsupported statements are never findings", async ({ page }) => {
    const g = guard(page, s);
    const long = "A".repeat(400);
    const hostile = `<img src=x onerror="window.__xss=1"><script>window.__xss=2</script> **bold** [click](javascript:window.__xss=3)`;
    let reply: Record<string, unknown> = {};
    await page.route("**/api/v2/copilot/status", r => r.fulfill({ json: { state: "READY", message: "Ready.", model: "openai/gpt-oss-120b" } }));
    await page.route("**/api/v2/copilot/ask", r => r.fulfill({ json: reply }));
    const base = { disclaimer: "Not investment advice.", interpretation: [], gaps: [], findings: [] };
    await page.goto(`${s.url}/ask`);
    await expect(page.getByRole("button", { name: "Ask", exact: true })).toBeDisabled();                    // ready, but nothing typed yet
    await page.getByRole("textbox", { name: "Your question" }).fill("Tell me about HFCL");
    const ask = async () => { await page.getByRole("button", { name: "Ask", exact: true }).click(); await expect(page.getByRole("region", { name: "Answer" })).toBeFocused(); };

    reply = { ...base, status: "OK", mode: "investigate", model: "openai/gpt-oss-120b", summary: `HFCL will double ${hostile} ${long}`, usage: { requests: 2, input_tokens: 900, output_tokens: 120 },
      data_as_of: { session: "2026-10-19", scan_completed_at: "2026-10-19T10:00:00+00:00", age_days: 22, generation: "abcdef123456" }, findings_not_shown: 2, prose_removed: 1,
      findings: [{ text: `HFCL.NS · last close (provider-adjusted): ₹123.45 ${hostile} ${long}`, as_of: "2026-10-19", sources: [{ ref: "T1.last_price", tool: "stock_snapshot", field: "last_price", value: 123.45 }, { ref: "T2.x", tool: "a_very_long_tool_name_".repeat(8), field: "x", value: "x".repeat(300) }] }],
      news: [{ headline: `Order win ${hostile}`, publisher: "Some Blog", published_at: "2026-11-09", url: "https://example.com/a", verification: "UNVERIFIED_LEAD", issuer: "HFCL.NS", ref: "T3.n1" }],
      interpretation: [long], gaps: ["No news source is connected."] };
    await ask();
    const answer = page.getByRole("region", { name: "Answer" }).getByRole("article");
    await expect(answer.getByRole("heading", { name: "Facts from your scan", exact: true })).toBeVisible();
    await expect(answer, "the assistant's own words are labelled unverified and kept apart from the facts").toContainText("(its own words: unverified)");
    await expect(answer, "how old the data is is stated by the server").toContainText("data as of 2026-10-19 close (22 days old)");
    await expect(answer).toContainText("2 citations could not be matched to your data and were left out");
    await expect(answer.getByRole("region", { name: "Third-party news" }), "news is labelled unverified and kept out of the facts").toContainText("unverified: not facts from your scan");
    await expect(answer.getByRole("region", { name: "Third-party news" })).toContainText("unverified lead");
    await expect(answer).toContainText("1 sentence of the assistant's own text were removed");
    expect(await answer.locator("section[aria-label='Facts from your scan'] > ul > li").count(), "only the cited fact is a finding").toBe(1);
    expect(await page.evaluate(() => (window as unknown as { __xss?: number }).__xss), "hostile markup never executes").toBeUndefined();
    expect(await page.locator("article img, article script, article a[href^='javascript']").count()).toBe(0);
    await noOverflowAndAxe(page, "ask answer");

    reply = { ...base, status: "AI_RATE_LIMITED", message: "The free AI quota is used up for now. Try again in about 40 seconds.", retry_after: 40 };
    await ask();
    await expect(page.getByRole("region", { name: "Answer" })).toContainText("The free AI quota is used up for now");
    await expect(page.getByRole("region", { name: "Answer" }).getByRole("article")).toHaveCount(0);

    reply = { ...base, status: "OK", mode: "local", provider: "local", model: null, summary: null, findings: [{ text: "HFCL.NS · last close (provider-adjusted): ₹123.45", as_of: "2026-10-19", sources: [{ ref: "T1.last_price", tool: "stock_snapshot", field: "last_price", value: 123.45 }] }], usage: { requests: 0, input_tokens: 0, output_tokens: 0 } };
    await ask();
    await expect(page.getByRole("region", { name: "Answer" })).toContainText("no AI model was used and no quota was spent");
    reply = { ...base, status: "OK", mode: "investigate", provider: "openrouter", cached: false, providers_tried: [{ provider: "groq", state: "AI_RATE_LIMITED", reason: "quota" }], model: "openai/gpt-oss-120b:free", summary: null, usage: { requests: 2, input_tokens: 5, output_tokens: 5 } };
    await ask();
    await expect(page.getByRole("region", { name: "Answer" })).toContainText("(openrouter)");
    await expect(page.getByRole("region", { name: "Answer" })).toContainText("Tried first: groq");
    reply = { ...base, status: "OK", mode: "investigate", model: "m", summary: null, usage: { requests: 1, input_tokens: 5, output_tokens: 5 } };
    await ask();
    await expect(page.getByRole("region", { name: "Answer" })).toContainText("did not cite any fact from your scan");
    reply = { ...base, status: "AI_NO_FINDINGS", message: "The assistant did not cite any fact from your scan, so there is nothing reliable to show. Try rephrasing the question." };
    await ask();
    await expect(page.getByRole("region", { name: "Answer" })).toContainText("nothing reliable to show");
    reply = { ...base, status: "AI_NO_EVIDENCE", message: "The assistant did not look anything up in your scan, so there is no answer to show." };
    await ask();
    await expect(page.getByRole("region", { name: "Answer" })).toContainText("no answer to show");

    await page.route("**/api/v2/copilot/ask", r => r.abort());
    await ask();
    await expect(page.getByRole("region", { name: "Answer" })).toContainText("could not be sent");
    await noOverflowAndAxe(page, "ask error");
    expect(g.posts.length, "only the questions the test asked").toBe(8);
  });

  test("a refresh needs an explicit acknowledgement and cannot run while the app is open", async () => {
    const refused = cli(s.home, ["refresh"]);
    expect(refused.code).not.toBe(0);
    expect(refused.out).toMatch(/Stop TrendRadar first|contacts a market-data provider/);
    expect(cli(s.home, ["refresh", "--yes-contact-yahoo"]).out, "even with the flag it refuses while the stack runs").toContain("Stop TrendRadar first");
  });

  test("a watchlist of real stocks survives a full stop and start", async () => {
    const t = SAMPLE[1];
    const profile = path.join(s.home, "..", `browser-profile-${path.basename(s.home)}`);
    const open = async (): Promise<BrowserContext> => chromium.launchPersistentContext(profile, { executablePath: browserExecutable, viewport: { width: 1280, height: 900 } });
    let ctx = await open();
    let page: Page = ctx.pages()[0] ?? await ctx.newPage();
    await page.goto(`${s.url}/`);
    await expect(page.getByRole("heading", { name: "Momentum Leaderboard" })).toBeVisible({ timeout: 90_000 });
    await page.getByPlaceholder("Search ticker or name").fill(t.replace(".NS", ""));
    await page.getByRole("button", { name: `Add ${t} to watchlist` }).click();
    await page.goto(`${s.url}/watchlist`);
    await expect(page.locator("main")).toContainText(t.replace(".NS", ""), { timeout: 30_000 });
    await ctx.close();
    expect(s.stop().code).toBe(0);
    expect(osListeners([s.be, s.fe])).toEqual([]);
    await s.start();                                                          // same ports, so the same browser origin
    ctx = await open();
    page = ctx.pages()[0] ?? await ctx.newPage();
    await page.goto(`${s.url}/watchlist`);
    await expect(page.locator("main")).toContainText(t.replace(".NS", ""), { timeout: 60_000 });
    await ctx.close();
  });

  test("a corrupted generation gives a clear error, never wrong data, and recovers when restored", async ({ page }) => {
    expect(s.stop().code).toBe(0);
    const priv = path.join(s.home, "workspaces", "stocks", "screen", "private");
    const runs = readdirSync(priv).map(d => path.join(priv, d)).filter(d => existsSync(path.join(d, "universe_accounting.json"))).sort((x, y) => statSync(y).mtimeMs - statSync(x).mtimeMs);
    const file = path.join(runs[0], "universe_accounting.json");
    const good = readFileSync(file);
    try {
      writeFileSync(file, Buffer.concat([good, Buffer.from(" ")]));
      await s.start();
      await page.goto(`${s.url}/`);
      const alert = page.getByRole("alert").filter({ hasText: /could not be loaded/i });
      await expect(alert).toBeVisible({ timeout: 90_000 });
      expect(await alert.innerText(), "the error is in plain words, with no developer flags").not.toMatch(/legacy|--ui|--legacy-data/i);
      await expect(page.locator("table tbody tr, section[aria-label=Stocks] li")).toHaveCount(0);
    } finally {
      await page.goto("about:blank");
      writeFileSync(file, good);
      s.stop();
    }
    await s.start();
    await page.goto(`${s.url}/`, { waitUntil: "commit" });
    await expect(page.locator((page.viewportSize()?.width ?? 1440) < 768 ? "section[aria-label=Stocks] li" : "table tbody tr").first()).toBeVisible({ timeout: 90_000 });
  });

  test("stop leaves nothing behind", async () => {
    expect(s.stop().code).toBe(0);
    expect(osListeners([s.be, s.fe])).toEqual([]);
    expect(procs(`local-server.mjs.*--port ${s.fe}`) + procs(`serve_workstation.py.*--port ${s.be}`)).toBe(0);
  });
});
