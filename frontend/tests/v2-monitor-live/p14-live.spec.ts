import AxeBuilder from "@axe-core/playwright";
import { expect, test } from "@playwright/test";

// No page.route anywhere: the page talks to the real FastAPI process and its disposable synthetic world.
test("live: lists, a rule, evaluation, an alert with its history, the calendar, the digest, consent and erasure", async ({ page }) => {
  const sent: { url: string; body: string }[] = [];
  const scheduled: string[] = [];
  page.on("response", async response => { if (response.url().includes("/api/v2/monitor/catalysts") && response.ok()) { const body = await response.json().catch(() => null); for (const c of body?.catalysts ?? []) scheduled.push(c.scheduled_date); } });
  page.on("request", request => { if (request.url().includes("/api/v2/monitor")) sent.push({ url: request.url(), body: request.postData() ?? "" }); });
  await page.goto("/monitor");
  await expect(page.getByRole("heading", { name: "Monitor", exact: true })).toBeVisible();
  await expect(page.getByText(/External delivery is OFF|Everything stays in this app unless you opt in/).first()).toBeVisible();

  // 1. identity-resolved watchlist
  const add = page.getByLabel("Add a stock (ticker or listing ID)");
  await expect(add).toBeVisible();
  await expect(page.getByRole("button", { name: "Add", exact: true })).toBeEnabled();                         // identities have loaded
  for (const ticker of ["AAA", "CCC"]) { await add.fill(ticker); await page.getByRole("button", { name: "Add", exact: true }).click(); }
  await expect(page.getByRole("region", { name: /Entries of Watchlist/ })).toContainText("Resolved to NSE:AAA");
  await expect(page.getByRole("region", { name: /Entries of Watchlist/ })).toContainText("Resolved to NSE:CCC");

  // 2. a typed rule, then a thesis that stays local
  await page.getByRole("spinbutton", { name: "Level" }).fill("50");
  await page.getByRole("button", { name: "Add rule" }).click();
  await expect(page.getByText(/Rule added: composite score at or above 50/)).toBeVisible();
  await page.locator("#theses").getByRole("combobox").first().selectOption({ label: "AAA (NSE:AAA)" });
  await page.getByLabel(/Assertions, one per line/).fill("PRIVATE-THESIS-TEXT margins keep expanding");
  await page.getByLabel(/Private notes/).fill("PRIVATE-NOTE-TEXT");
  await page.getByRole("button", { name: "Save thesis" }).click();
  await expect(page.getByText("Thesis saved in this browser.")).toBeVisible();

  // 3. evaluation needs explicit consent; the server then sees identifiers and rule parameters only
  const evaluate = page.getByRole("button", { name: "Evaluate now" });
  await expect(evaluate).toBeDisabled();
  await expect(page.locator("#alerts")).toContainText("Server features are off");                                  // nothing server-side loaded before consent
  await page.getByLabel(/I agree to send listing identifiers/).check();
  await expect(evaluate).toBeEnabled();
  await evaluate.click();
  await expect(page.getByText(/Evaluated: 1 new alert/)).toBeVisible();
  const outgoing = sent.map(s => s.body).join("\n");
  expect(outgoing).toContain("NSE:AAA");
  for (const secret of ["PRIVATE-THESIS-TEXT", "PRIVATE-NOTE-TEXT", "Watchlist"]) expect(outgoing, secret).not.toContain(secret);        // notes, thesis text and list names never leave the browser

  // 4. the alert, its reasons and history
  const alertsSection = page.locator("#alerts");
  await expect(alertsSection).toContainText("Technical observation");
  await expect(alertsSection).toContainText(/composite score is 60/);
  await alertsSection.getByRole("button", { name: "Why, source and history" }).click();
  await expect(alertsSection).toContainText("Why it fired");
  await expect(alertsSection).toContainText("Why it concerns you");
  await expect(alertsSection.getByRole("heading", { name: "History" })).toBeVisible();
  await expect(alertsSection).toContainText(/created/i);
  await alertsSection.getByRole("button", { name: "Acknowledge" }).click();
  await expect(alertsSection.locator("li span", { hasText: /^Acknowledged$/ })).toBeVisible();
  await evaluate.click();
  await expect(page.getByText(/Evaluated: 0 new alerts, [1-9]\d* unchanged/)).toBeVisible();                                                          // a repeat evaluation changes nothing

  // 5. the catalyst calendar states what the source did NOT say
  const calendar = page.locator("#catalysts");
  // the catalyst is dated relative to the live world's present (tests/v2/serve_monitor_fixture.py: +9 days); read the date the server actually published
  await expect.poll(() => scheduled.length).toBeGreaterThan(0);
  await expect(calendar).toContainText(scheduled[scheduled.length - 1]);
  // the world is built at the real present with the catalyst nine days ahead (UTC date, +/- one day across a midnight): it must be shown as UPCOMING, never "date has passed"
  const utcDay = (offset: number) => new Date(Date.now() + offset * 86_400_000).toISOString().slice(0, 10);
  expect([utcDay(8), utcDay(9), utcDay(10)]).toContain(scheduled[scheduled.length - 1]);
  await expect(calendar).toContainText(/in (8|9|10) days/);
  await expect(calendar).not.toContainText("date has passed");
  await expect(calendar).toContainText("time and timezone: not stated");
  await expect(calendar).toContainText(/confirmed/i);

  // 6. FIRST USE (no visit marked yet): the default window is "after 7 days ago", measured from the browser's present, and that is what the server is
  // asked.  The live world's present is the real present (tests/v2/serve_monitor_fixture.py), so its evidence is inside that window whenever this runs.
  // The fixed-instant before/at/after cases of the window formula are in the mocked suite (p14-monitor.spec.ts) and the server's inclusion boundary is
  // asserted in test_monitoring_p14.py, so no test depends on the date it happens to run.
  const digest = page.locator("#digest");
  await expect(digest).toContainText("Showing changes available after 7 days ago (you have not marked a visit yet)");
  await expect.poll(() => sent.filter(r => r.url.includes("/digest")).length).toBeGreaterThan(0);
  const askedSince = Date.parse(JSON.parse(sent.filter(r => r.url.includes("/digest")).at(-1)!.body).since);
  expect(Math.abs(askedSince - (Date.now() - 7 * 86_400_000))).toBeLessThan(5 * 60_000);
  // the digest keeps classes apart
  await expect(digest).toContainText("Technical observations");
  await expect(digest).toContainText("Verified facts from official sources");
  await expect(digest).toContainText("Unverified reports");
  await expect(digest).toContainText("Why it concerns you");
  await expect(digest).toContainText("Coverage of this digest");

  // 7. notifications are off by default; real recipients are refused; a synthetic one is recorded but nothing is sent
  const notifications = page.locator("#notifications");
  await expect(notifications).toContainText("External delivery is OFF on this server. Nothing is sent");
  const email = notifications.locator("li", { hasText: "Email" });
  await email.getByLabel("Synthetic recipient only").fill("someone@gmail.com");
  await email.getByLabel(/I consent to alerts on this channel/).check();
  await email.getByRole("button", { name: "Grant consent" }).click();
  await expect(notifications.getByRole("alert")).toContainText("rejected");
  await email.getByLabel("Synthetic recipient only").fill("alice@example.invalid");
  await email.getByRole("button", { name: "Grant consent" }).click();
  await expect(email).toContainText("Consent is recorded but delivery is off");
  await expect(email).toContainText("Unsubscribe token");
  await email.getByRole("button", { name: "Withdraw consent" }).click();
  await expect(email).toContainText("withdrawn");

  // 8. accessibility of the finished page
  const result = await new AxeBuilder({ page }).analyze();
  expect(result.violations.filter(v => v.impact === "serious" || v.impact === "critical").map(v => ({ id: v.id, nodes: v.nodes.map(n => n.target.join(" ")).slice(0, 3) }))).toEqual([]);

  // 9. erasure removes server and browser data
  await notifications.getByRole("button", { name: "Delete…" }).click();
  await notifications.getByRole("button", { name: "Confirm: erase everything" }).click();
  await expect(notifications).toContainText("were erased");
  await expect(page.getByRole("region", { name: /Entries of/ })).toHaveCount(0);
  await expect(alertsSection).toContainText("No alerts");
});
