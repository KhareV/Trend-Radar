# Instructions

- Following Playwright test failed.
- Explain why, be concise, respect Playwright best practices.
- Provide a snippet of code with the fix, if possible.

# Test info

- Name: p14-live.spec.ts >> live: lists, a rule, evaluation, an alert with its history, the calendar, the digest, consent and erasure
- Location: tests/v2-monitor-live/p14-live.spec.ts:5:5

# Error details

```
Error: expect(locator).toContainText(expected) failed

Locator: locator('#digest')
Expected substring: "Verified facts from official sources"
Received string:    "What changed since your last visitShowing changes available after 7 days ago (you have not marked a visit yet). Descriptive only: nothing here is a recommendation, forecast or probability.Technical observations — Changes between two comparable published generations.composite score 50 to 71 (+21)NSE:CCC · available 2026-11-08T12:12:55.092102Z · scan run id 8241c8ce8e5e44b7ba01074a4b3e · session date 2025-02-11 · method version legacy_v1Why it concerns you: NSE:CCC is on watchlist wl_bc644f7a8a7a501062e505b5.composite rank 2 to 1NSE:CCC · available 2026-11-08T12:12:55.092102Z · scan run id 8241c8ce8e5e44b7ba01074a4b3e · session date 2025-02-11 · method version legacy_v1Why it concerns you: NSE:CCC is on watchlist wl_bc644f7a8a7a501062e505b5.composite rank 3 to 2NSE:AAA · available 2026-11-08T12:12:55.092102Z · scan run id 8241c8ce8e5e44b7ba01074a4b3e · session date 2025-02-11 · method version legacy_v1Why it concerns you: NSE:AAA is on watchlist wl_bc644f7a8a7a501062e505b5.composite score 40 to 60 (+20)NSE:AAA · available 2026-11-08T12:12:55.092102Z · scan run id 8241c8ce8e5e44b7ba01074a4b3e · session date 2025-02-11 · method version legacy_v1Why it concerns you: NSE:AAA is on watchlist wl_bc644f7a8a7a501062e505b5.Coverage of this digesttechnical: availablecatalysts: availableevents: empty (no new events visible)financials: empty (no new fact revisions visible)relationships: unavailable (relationships not active)Descriptive changes in published data. Not a recommendation, forecast or probability.Mark everything as seen"
Timeout: 5000ms

Call log:
  - Expect "toContainText" locator('#digest') with timeout 5000ms
  - waiting for locator('#digest')
    3 × locator resolved to <section id="digest" aria-labelledby="digest-h" class="min-w-0 space-y-3 rounded border border-border bg-surface p-4">…</section>
      - unexpected value "What changed since your last visitShowing changes available after 7 days ago (you have not marked a visit yet). Descriptive only: nothing here is a recommendation, forecast or probability.Technical observations — Changes between two comparable published generations.composite score 50 to 71 (+21)NSE:CCC · available 2026-11-08T12:12:55.092102Z · scan run id 8241c8ce8e5e44b7ba01074a4b3e · session date 2025-02-11 · method version legacy_v1Why it concerns you: NSE:CCC is on watchlist wl_bc644f7a8a7a501062e505b5.composite rank 2 to 1NSE:CCC · available 2026-11-08T12:12:55.092102Z · scan run id 8241c8ce8e5e44b7ba01074a4b3e · session date 2025-02-11 · method version legacy_v1Why it concerns you: NSE:CCC is on watchlist wl_bc644f7a8a7a501062e505b5.composite rank 3 to 2NSE:AAA · available 2026-11-08T12:12:55.092102Z · scan run id 8241c8ce8e5e44b7ba01074a4b3e · session date 2025-02-11 · method version legacy_v1Why it concerns you: NSE:AAA is on watchlist wl_bc644f7a8a7a501062e505b5.composite score 40 to 60 (+20)NSE:AAA · available 2026-11-08T12:12:55.092102Z · scan run id 8241c8ce8e5e44b7ba01074a4b3e · session date 2025-02-11 · method version legacy_v1Why it concerns you: NSE:AAA is on watchlist wl_bc644f7a8a7a501062e505b5.Coverage of this digesttechnical: availablecatalysts: availableevents: empty (no new events visible)financials: empty (no new fact revisions visible)relationships: unavailable (relationships not active)Descriptive changes in published data. Not a recommendation, forecast or probability.Mark everything as seenRefreshing the digest…"
    11 × locator resolved to <section id="digest" aria-labelledby="digest-h" class="min-w-0 space-y-3 rounded border border-border bg-surface p-4">…</section>
       - unexpected value "What changed since your last visitShowing changes available after 7 days ago (you have not marked a visit yet). Descriptive only: nothing here is a recommendation, forecast or probability.Technical observations — Changes between two comparable published generations.composite score 50 to 71 (+21)NSE:CCC · available 2026-11-08T12:12:55.092102Z · scan run id 8241c8ce8e5e44b7ba01074a4b3e · session date 2025-02-11 · method version legacy_v1Why it concerns you: NSE:CCC is on watchlist wl_bc644f7a8a7a501062e505b5.composite rank 2 to 1NSE:CCC · available 2026-11-08T12:12:55.092102Z · scan run id 8241c8ce8e5e44b7ba01074a4b3e · session date 2025-02-11 · method version legacy_v1Why it concerns you: NSE:CCC is on watchlist wl_bc644f7a8a7a501062e505b5.composite rank 3 to 2NSE:AAA · available 2026-11-08T12:12:55.092102Z · scan run id 8241c8ce8e5e44b7ba01074a4b3e · session date 2025-02-11 · method version legacy_v1Why it concerns you: NSE:AAA is on watchlist wl_bc644f7a8a7a501062e505b5.composite score 40 to 60 (+20)NSE:AAA · available 2026-11-08T12:12:55.092102Z · scan run id 8241c8ce8e5e44b7ba01074a4b3e · session date 2025-02-11 · method version legacy_v1Why it concerns you: NSE:AAA is on watchlist wl_bc644f7a8a7a501062e505b5.Coverage of this digesttechnical: availablecatalysts: availableevents: empty (no new events visible)financials: empty (no new fact revisions visible)relationships: unavailable (relationships not active)Descriptive changes in published data. Not a recommendation, forecast or probability.Mark everything as seen"

```

```yaml
- region "What changed since your last visit":
  - heading "What changed since your last visit" [level=2]
  - paragraph: "Showing changes available after 7 days ago (you have not marked a visit yet). Descriptive only: nothing here is a recommendation, forecast or probability."
  - heading "Technical observations — Changes between two comparable published generations." [level=3]
  - list:
    - listitem:
      - paragraph: composite score 50 to 71 (+21)
      - paragraph: NSE:CCC · available 2026-11-08T12:12:55.092102Z · scan run id 8241c8ce8e5e44b7ba01074a4b3e · session date 2025-02-11 · method version legacy_v1
      - paragraph: "Why it concerns you: NSE:CCC is on watchlist wl_bc644f7a8a7a501062e505b5."
    - listitem:
      - paragraph: composite rank 2 to 1
      - paragraph: NSE:CCC · available 2026-11-08T12:12:55.092102Z · scan run id 8241c8ce8e5e44b7ba01074a4b3e · session date 2025-02-11 · method version legacy_v1
      - paragraph: "Why it concerns you: NSE:CCC is on watchlist wl_bc644f7a8a7a501062e505b5."
    - listitem:
      - paragraph: composite rank 3 to 2
      - paragraph: NSE:AAA · available 2026-11-08T12:12:55.092102Z · scan run id 8241c8ce8e5e44b7ba01074a4b3e · session date 2025-02-11 · method version legacy_v1
      - paragraph: "Why it concerns you: NSE:AAA is on watchlist wl_bc644f7a8a7a501062e505b5."
    - listitem:
      - paragraph: composite score 40 to 60 (+20)
      - paragraph: NSE:AAA · available 2026-11-08T12:12:55.092102Z · scan run id 8241c8ce8e5e44b7ba01074a4b3e · session date 2025-02-11 · method version legacy_v1
      - paragraph: "Why it concerns you: NSE:AAA is on watchlist wl_bc644f7a8a7a501062e505b5."
  - heading "Coverage of this digest" [level=3]
  - list:
    - listitem:
      - strong: "technical:"
      - text: available
    - listitem:
      - strong: "catalysts:"
      - text: available
    - listitem:
      - strong: "events:"
      - text: empty (no new events visible)
    - listitem:
      - strong: "financials:"
      - text: empty (no new fact revisions visible)
    - listitem:
      - strong: "relationships:"
      - text: unavailable (relationships not active)
  - paragraph: Descriptive changes in published data. Not a recommendation, forecast or probability.
  - button "Mark everything as seen"
  - status
  - status
```

# Test source

```ts
  1  | import AxeBuilder from "@axe-core/playwright";
  2  | import { expect, test } from "@playwright/test";
  3  | 
  4  | // No page.route anywhere: the page talks to the real FastAPI process and its disposable synthetic world.
  5  | test("live: lists, a rule, evaluation, an alert with its history, the calendar, the digest, consent and erasure", async ({ page }) => {
  6  |   const sent: { url: string; body: string }[] = [];
  7  |   page.on("request", request => { if (request.url().includes("/api/v2/monitor")) sent.push({ url: request.url(), body: request.postData() ?? "" }); });
  8  |   await page.goto("/monitor");
  9  |   await expect(page.getByRole("heading", { name: "Monitor", exact: true })).toBeVisible();
  10 |   await expect(page.getByText(/External delivery is OFF|Everything stays in this app unless you opt in/).first()).toBeVisible();
  11 | 
  12 |   // 1. identity-resolved watchlist
  13 |   const add = page.getByLabel("Add a stock (ticker or listing ID)");
  14 |   await expect(add).toBeVisible();
  15 |   await expect(page.getByRole("button", { name: "Add", exact: true })).toBeEnabled();                         // identities have loaded
  16 |   for (const ticker of ["AAA", "CCC"]) { await add.fill(ticker); await page.getByRole("button", { name: "Add", exact: true }).click(); }
  17 |   await expect(page.getByRole("region", { name: /Entries of Watchlist/ })).toContainText("Resolved to NSE:AAA");
  18 |   await expect(page.getByRole("region", { name: /Entries of Watchlist/ })).toContainText("Resolved to NSE:CCC");
  19 | 
  20 |   // 2. a typed rule, then a thesis that stays local
  21 |   await page.getByRole("spinbutton", { name: "Level" }).fill("50");
  22 |   await page.getByRole("button", { name: "Add rule" }).click();
  23 |   await expect(page.getByText(/Rule added: composite score at or above 50/)).toBeVisible();
  24 |   await page.locator("#theses").getByRole("combobox").first().selectOption({ label: "AAA (NSE:AAA)" });
  25 |   await page.getByLabel(/Assertions, one per line/).fill("PRIVATE-THESIS-TEXT margins keep expanding");
  26 |   await page.getByLabel(/Private notes/).fill("PRIVATE-NOTE-TEXT");
  27 |   await page.getByRole("button", { name: "Save thesis" }).click();
  28 |   await expect(page.getByText("Thesis saved in this browser.")).toBeVisible();
  29 | 
  30 |   // 3. evaluation needs explicit consent; the server then sees identifiers and rule parameters only
  31 |   const evaluate = page.getByRole("button", { name: "Evaluate now" });
  32 |   await expect(evaluate).toBeDisabled();
  33 |   await expect(page.locator("#alerts")).toContainText("Server features are off");                                  // nothing server-side loaded before consent
  34 |   await page.getByLabel(/I agree to send listing identifiers/).check();
  35 |   await expect(evaluate).toBeEnabled();
  36 |   await evaluate.click();
  37 |   await expect(page.getByText(/Evaluated: 1 new alert/)).toBeVisible();
  38 |   const outgoing = sent.map(s => s.body).join("\n");
  39 |   expect(outgoing).toContain("NSE:AAA");
  40 |   for (const secret of ["PRIVATE-THESIS-TEXT", "PRIVATE-NOTE-TEXT", "Watchlist"]) expect(outgoing, secret).not.toContain(secret);        // notes, thesis text and list names never leave the browser
  41 | 
  42 |   // 4. the alert, its reasons and history
  43 |   const alertsSection = page.locator("#alerts");
  44 |   await expect(alertsSection).toContainText("Technical observation");
  45 |   await expect(alertsSection).toContainText(/composite score is 60/);
  46 |   await alertsSection.getByRole("button", { name: "Why, source and history" }).click();
  47 |   await expect(alertsSection).toContainText("Why it fired");
  48 |   await expect(alertsSection).toContainText("Why it concerns you");
  49 |   await expect(alertsSection.getByRole("heading", { name: "History" })).toBeVisible();
  50 |   await expect(alertsSection).toContainText(/created/i);
  51 |   await alertsSection.getByRole("button", { name: "Acknowledge" }).click();
  52 |   await expect(alertsSection.locator("li span", { hasText: /^Acknowledged$/ })).toBeVisible();
  53 |   await evaluate.click();
  54 |   await expect(page.getByText(/Evaluated: 0 new alerts, [1-9]\d* unchanged/)).toBeVisible();                                                          // a repeat evaluation changes nothing
  55 | 
  56 |   // 5. the catalyst calendar states what the source did NOT say
  57 |   const calendar = page.locator("#catalysts");
  58 |   await expect(calendar).toContainText("2026-11-10");
  59 |   await expect(calendar).toContainText("time and timezone: not stated");
  60 |   await expect(calendar).toContainText(/confirmed/i);
  61 | 
  62 |   // 6. the digest keeps classes apart
  63 |   const digest = page.locator("#digest");
  64 |   await expect(digest).toContainText("Technical observations");
> 65 |   await expect(digest).toContainText("Verified facts from official sources");
     |                        ^ Error: expect(locator).toContainText(expected) failed
  66 |   await expect(digest).toContainText("Unverified reports");
  67 |   await expect(digest).toContainText("Why it concerns you");
  68 |   await expect(digest).toContainText("Coverage of this digest");
  69 | 
  70 |   // 7. notifications are off by default; real recipients are refused; a synthetic one is recorded but nothing is sent
  71 |   const notifications = page.locator("#notifications");
  72 |   await expect(notifications).toContainText("External delivery is OFF on this server. Nothing is sent");
  73 |   const email = notifications.locator("li", { hasText: "Email" });
  74 |   await email.getByLabel("Synthetic recipient only").fill("someone@gmail.com");
  75 |   await email.getByLabel(/I consent to alerts on this channel/).check();
  76 |   await email.getByRole("button", { name: "Grant consent" }).click();
  77 |   await expect(notifications.getByRole("alert")).toContainText("rejected");
  78 |   await email.getByLabel("Synthetic recipient only").fill("alice@example.invalid");
  79 |   await email.getByRole("button", { name: "Grant consent" }).click();
  80 |   await expect(email).toContainText("Consent is recorded but delivery is off");
  81 |   await expect(email).toContainText("Unsubscribe token");
  82 |   await email.getByRole("button", { name: "Withdraw consent" }).click();
  83 |   await expect(email).toContainText("withdrawn");
  84 | 
  85 |   // 8. accessibility of the finished page
  86 |   const result = await new AxeBuilder({ page }).analyze();
  87 |   expect(result.violations.filter(v => v.impact === "serious" || v.impact === "critical").map(v => ({ id: v.id, nodes: v.nodes.map(n => n.target.join(" ")).slice(0, 3) }))).toEqual([]);
  88 | 
  89 |   // 9. erasure removes server and browser data
  90 |   await notifications.getByRole("button", { name: "Delete…" }).click();
  91 |   await notifications.getByRole("button", { name: "Confirm: erase everything" }).click();
  92 |   await expect(notifications).toContainText("were erased");
  93 |   await expect(page.getByRole("region", { name: /Entries of/ })).toHaveCount(0);
  94 |   await expect(alertsSection).toContainText("No alerts");
  95 | });
  96 | 
```