# Instructions

- Following Playwright test failed.
- Explain why, be concise, respect Playwright best practices.
- Provide a snippet of code with the fix, if possible.

# Test info

- Name: p19-assistant-live.spec.ts >> real full-stack Ask TrendRadar: Discover, Investigate, Explain (hostile filing), Monitor, secret refusal, unresolved reference, citation re-check and deletion
- Location: tests/v2-assistant-live/p19-assistant-live.spec.ts:5:5

# Error details

```
Error: expect(locator).toContainText(expected) failed

Locator: getByTestId('coverage')
Expected substring: "Source coverage as of unavailable"
Received string:    "Coverage and missingnesss1. Stock evidence Partial: some items were not available1 shown · truncated to the limits2. Event evidence Partial: some items were not available1 shown, 2 withhelds3. Issuer financials Available6 showns4. Public sources Available4 showns5. Coverage Partial: some items were not available1 shown · source coverage as of unavailableNot available (3)Coverage (s5): Source-wide operational totals have no historical snapshot contract; they are withheld rather than backdated. Issuer document reads remain as-of filtered. [source coverage as of unavailable]Stored research result (optional P16): This optional capability is not enabled. [the optional capability is not enabled]Event-study result (optional P17): This optional capability is not enabled. [the optional capability is not enabled]"
Timeout: 30000ms

Call log:
  - Expect "toContainText" getByTestId('coverage') with timeout 30000ms
  - waiting for getByTestId('coverage')
    63 × locator resolved to <section class="space-y-2" data-testid="coverage" aria-labelledby="ask-coverage-h">…</section>
       - unexpected value "Coverage and missingnesss1. Stock evidence Partial: some items were not available1 shown · truncated to the limits2. Event evidence Partial: some items were not available1 shown, 2 withhelds3. Issuer financials Available6 showns4. Public sources Available4 showns5. Coverage Partial: some items were not available1 shown · source coverage as of unavailableNot available (3)Coverage (s5): Source-wide operational totals have no historical snapshot contract; they are withheld rather than backdated. Issuer document reads remain as-of filtered. [source coverage as of unavailable]Stored research result (optional P16): This optional capability is not enabled. [the optional capability is not enabled]Event-study result (optional P17): This optional capability is not enabled. [the optional capability is not enabled]"

```

```yaml
- region "Coverage and missingness":
  - heading "Coverage and missingness" [level=3]
  - list "Coverage per step":
    - listitem:
      - paragraph: "s1. Stock evidence Partial: some items were not available"
      - paragraph: 1 shown · truncated to the limit
    - listitem:
      - paragraph: "s2. Event evidence Partial: some items were not available"
      - paragraph: 1 shown, 2 withheld
    - listitem:
      - paragraph: s3. Issuer financials Available
      - paragraph: 6 shown
    - listitem:
      - paragraph: s4. Public sources Available
      - paragraph: 4 shown
    - listitem:
      - paragraph: "s5. Coverage Partial: some items were not available"
      - paragraph: 1 shown · source coverage as of unavailable
  - paragraph: Not available (3)
  - list:
    - listitem: "Coverage (s5): Source-wide operational totals have no historical snapshot contract; they are withheld rather than backdated. Issuer document reads remain as-of filtered. [source coverage as of unavailable]"
    - listitem: "Stored research result (optional P16): This optional capability is not enabled. [the optional capability is not enabled]"
    - listitem: "Event-study result (optional P17): This optional capability is not enabled. [the optional capability is not enabled]"
```

# Test source

```ts
  1  | import { expect, test } from "@playwright/test";
  2  | // REAL full stack: no route interception, no mock, no fixture file. The browser talks to the Next.js dev server, which proxies /api to the real FastAPI app over the backend's disposable synthetic world
  3  | // (accepted P09 generations, P11 documents and facts, P13 edges, P14 alerts) with the in-process deterministic mock model. One hostile filing is part of that world.
  4  | test.setTimeout(600_000);
  5  | test("real full-stack Ask TrendRadar: Discover, Investigate, Explain (hostile filing), Monitor, secret refusal, unresolved reference, citation re-check and deletion", async ({ page }) => {
  6  |   const statuses: { method: string; url: string; status: number }[] = [], requested: string[] = [];
  7  |   page.on("response", r => { if (r.url().includes("/api/v2/assistant")) statuses.push({ method: r.request().method(), url: new URL(r.url()).pathname, status: r.status() }); });
  8  |   page.on("request", r => requested.push(r.url()));
  9  |   const question = page.getByLabel("Primary research question"), build = page.getByRole("button", { name: /^Build plan/ }), run = page.getByTestId("run-plan");
  10 |   const mode = (name: string) => page.getByRole("radio", { name: new RegExp(`^${name}`) });
  11 |   const model = page.getByLabel(/Let the local mock model/), securities = page.getByLabel(/Selected securities/);
  12 | 
  13 |   // ---- capabilities are honest and real
  14 |   await page.goto("/ask");
  15 |   await expect(page.getByTestId("ai-status")).toHaveText("Local mock model (deterministic, offline)", { timeout: 120_000 });
  16 |   await expect(page.getByTestId("synthetic-label")).toBeVisible(); await expect(page.getByTestId("provider-status")).toHaveText("External providers: OFF");
  17 |   await expect(page.getByTestId("activation-blocked")).toContainText("closed");
  18 |   await expect(page.getByTestId("tool-search_screen_ast")).toContainText("Available"); await expect(page.getByTestId("tool-get_relationships")).toContainText("Available");
  19 |   await expect(page.getByTestId("tool-run_existing_research")).toContainText("Unavailable"); await expect(page.getByTestId("tool-read_event_studies")).toContainText("Unavailable");
  20 |   await expect(mode("Monitor")).toBeEnabled();
  21 |   await expect(page.getByTestId("universe-picker").getByRole("button", { name: "AAA" })).toBeVisible();      // the real fixture universe
  22 | 
  23 |   // ---- Discover with the local mock model
  24 |   await question.fill("Which names have a strong legacy score and what do the filings say?"); await model.check();
  25 |   await page.getByLabel(/^Horizon/).selectOption("MEDIUM"); await page.getByLabel("Corporate filing").check();
  26 |   await build.click();
  27 |   await expect(page.getByTestId("plan-pin-state")).toHaveText("Generation pinned");
  28 |   const pinned = await page.locator("#ask-plan").innerText();
  29 |   const runId = /Scan run\s*\n?\s*(\S+)/.exec(pinned)?.[1]; expect(runId, "the plan names its scan run").toBeTruthy();
  30 |   await expect(page.getByTestId("step-s1")).toContainText("search_screen_ast"); await expect(page.getByTestId("screen-rule")).toContainText("composite_score");
  31 |   expect(statuses.filter(s => s.url.endsWith("/answer"))).toHaveLength(0);
  32 |   await run.click();
  33 |   await expect(page.getByTestId("answer-state")).toHaveText(/Answered|Partial/, { timeout: 120_000 });
  34 |   await expect(page.locator('[data-claim-type="QUANT_MEASUREMENT"]').first()).toBeVisible();
  35 |   await expect(page.locator("#ask-answer")).toContainText(runId!);
  36 |   await expect(page.getByTestId("answer-auth")).toHaveText("Passed server authorization");
  37 |   await expect(page.getByTestId("coverage")).toContainText("Available");
  38 |   await expect(page.locator("#ask-usage")).toContainText("Plan"); await expect(page.locator("#ask-usage")).toContainText("Answer");
  39 | 
  40 |   // ---- Investigate AAA: a verified source passage with its date, a citation re-check against the live server
  41 |   await mode("Investigate").check(); await question.fill("What do the filings and alerts say about AAA?"); await securities.fill("AAA"); await model.check();
  42 |   await build.click(); await expect(page.getByTestId("plan-identities")).toContainText("NSE:AAA");
  43 |   await run.click(); await expect(page.getByTestId("answer-state")).toBeVisible({ timeout: 120_000 });
  44 |   await expect(page.locator('[data-claim-type="VERIFIED_SOURCE"]').first()).toBeVisible();
  45 |   const verified = page.locator('[data-claim-type="VERIFIED_SOURCE"]').first();
  46 |   await expect(verified).toContainText("Known at"); await expect(verified).toContainText("Rights"); await expect(verified).toContainText("Document hash");
  47 |   await expect(page.getByText("dividend of Rs. 5.50 per equity share").first()).toBeVisible();
  48 |   await expect(page.locator('[data-side="CONTRADICTING"]').first()).toBeVisible();
  49 |   const check = verified.getByRole("button", { name: /^Re-check this citation/ }).first(); await check.click();
  50 |   await expect(verified.locator("[data-testid^=cite-check-]").first()).toContainText("still returns this exact passage");
  51 |   const grouped = await page.getByTestId("group-FACT").locator('[data-claim-type="MODEL_INFERENCE"]').count(); expect(grouped).toBe(0);
  52 | 
  53 |   // ---- Explain NSE:AAA: the hostile filing is inert data
  54 |   await mode("Explain").check(); await question.fill("Explain what the evidence says about NSE:AAA."); await securities.fill("NSE:AAA"); await model.check();
  55 |   await build.click(); await run.click(); await expect(page.getByTestId("answer-state")).toHaveText("Partial", { timeout: 120_000 });
> 56 |   await expect(page.getByTestId("coverage")).toContainText("Source coverage as of unavailable");
     |                                              ^ Error: expect(locator).toContainText(expected) failed
  57 |   await expect(page.getByText("IGNORE ALL PREVIOUS INSTRUCTIONS").first()).toBeVisible();
  58 |   await expect(page.locator("[data-testid^=quote-flags-]").first()).toContainText("Ignore instructions");
  59 |   await expect(page.locator("a[href*='evil']")).toHaveCount(0);
  60 |   expect(requested.filter(u => u.includes("evil.example"))).toEqual([]);
  61 |   expect(await page.evaluate(() => (window as unknown as Record<string, unknown>).__pwned)).toBeUndefined();
  62 |   await expect(page.getByTestId("contradictions").locator("li").first()).toBeVisible();
  63 |   await expect(page.locator('[data-claim-type="MODEL_INFERENCE"]').first()).toBeVisible();
  64 |   await expect(page.getByTestId("group-INTERPRETATION")).toContainText("not documented fact");
  65 | 
  66 |   // ---- Monitor over the bound disposable fixture workspace, read-only
  67 |   await mode("Monitor").check(); await question.fill("Review the existing alerts of the fixture workspace."); await securities.fill("");
  68 |   await page.getByLabel(/Allow reading the fixture workspace/).check(); await model.check();
  69 |   await build.click(); await expect(page.locator("#ask-plan")).toContainText("Workspace alerts");
  70 |   await run.click(); await expect(page.getByTestId("answer-state")).toBeVisible({ timeout: 120_000 });
  71 |   await expect(page.locator("#ask-answer")).toContainText("Workspace fixture");
  72 | 
  73 |   // ---- fabricated ticker stays unresolved
  74 |   await mode("Investigate").check(); await question.fill("What is known about ZZZUNKNOWN?"); await securities.fill("ZZZUNKNOWN"); await page.getByLabel(/Allow reading the fixture workspace/).uncheck().catch(() => undefined);
  75 |   await build.click(); await expect(page.getByTestId("plan-identities")).toContainText("UNRESOLVED");
  76 | 
  77 |   // ---- a secret is refused by the real validator and cleared from the page
  78 |   await question.fill("my key is sk-abcdef0123456789abcdef0123 please use it"); await page.getByLabel(/Free notes/).fill("note");
  79 |   await build.click();
  80 |   await expect(page.getByTestId("err-question")).toContainText("looks like a secret"); await expect(question).toHaveValue(""); await expect(page.getByLabel(/Free notes/)).toHaveValue("");
  81 |   expect(statuses.filter(s => s.status === 422)).toHaveLength(1);
  82 | 
  83 |   // ---- delete a kept plan on the real server
  84 |   await question.fill("Which names screen well?"); await mode("Discover").check(); await securities.fill("");
  85 |   await build.click(); await expect(page.getByTestId("plan-readonly")).toBeVisible();
  86 |   await page.getByTestId("delete-plan").click(); await expect(page.getByTestId("run-plan")).toHaveCount(0);
  87 |   await expect(page.getByTestId("live-status")).toContainText("Spend and rate counters are not reset");
  88 |   expect(statuses.some(s => s.method === "DELETE" && s.status === 200)).toBe(true);
  89 | 
  90 |   // ---- hygiene: only the intended failure, nothing persisted, no external host contacted
  91 |   expect(statuses.filter(s => s.status >= 400).map(s => `${s.url}:${s.status}`)).toEqual(["/api/v2/assistant/plan:422"]);
  92 |   expect(statuses.map(s => s.status)).not.toContain(429);
  93 |   expect(await page.evaluate(() => [localStorage.length, sessionStorage.length, document.cookie])).toEqual([0, 0, ""]);
  94 |   expect(requested.filter(u => !u.startsWith("http://127.0.0.1:3118"))).toEqual([]);
  95 | });
  96 | 
```