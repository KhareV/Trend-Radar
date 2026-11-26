import { expect, test, type Page } from "@playwright/test";
import { clone, fixtures, installBackend, normalize, type Any, type Opts } from "./mock";
test.setTimeout(120000);
let fx: Any;
test.beforeAll(() => { fx = fixtures(); });

async function open(page: Page, o: Opts = {}) {
  const b = installBackend(page, fx, o); await b.ready;
  await page.goto("/ask");
  await expect(page.getByTestId("status-banner")).toBeVisible({ timeout: 60000 });
  return b;
}
const question = (page: Page) => page.getByLabel("Primary research question");
const build = (page: Page) => page.getByRole("button", { name: /^Build(ing)? plan/ });
const run = (page: Page) => page.getByTestId("run-plan");
const mode = (page: Page, name: string) => page.getByRole("radio", { name: new RegExp(`^${name}`) });
const ready = async (page: Page) => { await expect(page.getByTestId("ai-status")).not.toContainText("checking", { timeout: 60000 }); await expect(question(page)).toBeVisible(); };
// Focus is moved after render (setTimeout 0), so it is polled, never sampled once.  expectFocus requires the EXACT target id (not "somewhere eventually"),
// then re-samples after two animation frames so a transient landing that is immediately stolen by another element cannot pass.
const focusedId = (page: Page) => page.evaluate(() => document.activeElement?.id ?? "");
const expectFocus = async (page: Page, id: string) => {
  await expect.poll(() => focusedId(page), { message: `focus should land on #${id}` }).toBe(id);
  await page.evaluate(() => new Promise<void>(resolve => requestAnimationFrame(() => requestAnimationFrame(() => resolve()))));
  expect(await focusedId(page), `focus must stay on #${id}`).toBe(id);
  await page.waitForTimeout(250);                                    // a delayed steal (effect, timer, late response) is still a defect
  expect(await focusedId(page), `focus must still be on #${id} after the page settled`).toBe(id);
};
async function discover(page: Page) { await question(page).fill(fx.discover_request.question); await page.getByLabel(/Let the local mock model/).check(); }
async function investigate(page: Page, q = fx.investigate_request.question) { await mode(page, "Investigate").check(); await question(page).fill(q); await page.getByLabel(/Selected securities/).fill("AAA"); await page.getByLabel(/Let the local mock model/).check(); }
const noClaims = async (page: Page) => { await expect(page.locator("[data-claim-type]")).toHaveCount(0); await expect(page.getByTestId("answer-state")).toHaveCount(0); };

test("validation: named visible errors with focus, raw drafts preserved, and nothing is sent", async ({ page }) => {
  const b = await open(page); await ready(page);
  await build(page).click();
  await expect(page.getByTestId("problem-summary")).toContainText("1 problem needs fixing");
  await expect(page.getByTestId("err-question")).toHaveText("Research question is required: write at least 3 characters.");
  await expectFocus(page, "ask-question"); await expect(question(page)).toHaveAttribute("aria-invalid", "true");
  await question(page).fill("Which names screen well?"); await expect(page.getByTestId("problem-summary")).toHaveCount(0);       // fixing a field clears its error immediately
  const asOf = page.getByLabel(/^As-of instant/), cutoff = page.getByLabel(/^Narrower evidence cutoff/);
  await asOf.fill("2026-10-30T10:00:00"); await cutoff.fill("2026-10-31T10:00:00Z");
  await build(page).click();
  await expect(page.getByTestId("problem-summary")).toContainText("1 problem needs fixing");                       // the cutoff is compared only once both instants are valid
  await expect(page.getByTestId("err-as-of")).toContainText("explicit offset"); await expect(page.getByTestId("err-as-of")).toContainText("As-of instant");
  await expectFocus(page, "ask-as-of");
  await expect(asOf).toHaveValue("2026-10-30T10:00:00"); await expect(cutoff).toHaveValue("2026-10-31T10:00:00Z");           // the raw draft is kept, never coerced
  await asOf.fill("2026-10-30T10:00:00Z"); await expect(page.getByTestId("err-cutoff")).toContainText("cannot be later than the as-of instant");
  await cutoff.fill("2026-10-29T10:00:00+00:00"); await expect(page.getByTestId("problem-summary")).toHaveCount(0);
  await mode(page, "Explain").check(); await page.getByLabel(/Selected securities/).fill("A B C D"); await page.getByLabel(/Sectors to include/).fill("Technology");
  await build(page).click();
  await expect(page.getByTestId("problem-summary")).toContainText("2 problems");
  await expect(page.getByTestId("err-securities")).toContainText("at most 3"); await expect(page.getByTestId("err-sectors")).toContainText("Discover");
  await page.getByTestId("problem-summary").getByRole("link").first().click(); await expectFocus(page, "ask-securities");
  expect(b.count("POST", "/plan")).toBe(0);
});

test("typed server errors are named, tied to the right field, and announced; secrets and personal data are cleared from the page", async ({ page }) => {
  const b = await open(page, { planFail: ["error_secret", "error_personal", "error_combination", "error_as_of_future"] }); await ready(page);
  await discover(page); await page.getByLabel(/Free notes/).fill("a private note");
  await build(page).click();
  await expect(page.getByTestId("err-question")).toContainText("looks like a secret"); await expect(page.getByTestId("err-question")).toContainText("did not store or echo it");
  await expect(question(page)).toHaveValue(""); await expect(page.getByLabel(/Free notes/)).toHaveValue(""); await expectFocus(page, "ask-question");
  await question(page).fill("Mail me at someone about AAA"); await build(page).click();
  await expect(page.getByTestId("err-question")).toContainText("personal data"); await expect(question(page)).toHaveValue("");
  await question(page).fill("Which names screen well?"); await build(page).click();
  await expect(page.getByTestId("err-mode")).toContainText("That combination of mode and context is not allowed"); await expectFocus(page, "ask-mode");
  await build(page).click();
  await expect(page.getByTestId("err-as-of")).toContainText("future according to the server clock"); await expectFocus(page, "ask-as-of");
  expect(b.count("POST", "/plan")).toBe(4);
  await expect(page.getByTestId("plan-readonly")).toHaveCount(0); await noClaims(page);
});

test("request-level failures (rate limit, server error, outage, invalid combination of state) say what happened and that nothing ran", async ({ page }) => {
  await open(page, { planFail: ["error_rate_limited", { status: 500, body: { detail: "boom" } }, { status: 503, body: { detail: { schema_version: "P19_V1", code: "STORE_UNAVAILABLE" } } }] }); await ready(page);
  await discover(page);
  await build(page).click(); await expect(page.locator("#ask-errors")).toContainText("Too many requests"); await expect(page.getByTestId("plan-error")).toContainText("Nothing was run");
  await build(page).click(); await expect(page.locator("#ask-errors")).toContainText("server failed to handle the request");
  await build(page).click(); await expect(page.locator("#ask-errors")).toContainText("session store is unavailable");
  await expect(page.locator("#ask-errors")).toHaveAttribute("role", "alert");
  await expect(build(page)).toBeEnabled();                                                                    // a failed request never leaves the control locked
  await build(page).click(); await expect(page.getByTestId("plan-readonly")).toBeVisible();                   // and the next attempt works
  await expect(page.locator("#ask-errors")).toHaveText("");
});

test("run-time failures: rate limited, expired, tampered, already answered and not found each stop cleanly and offer a new plan", async ({ page }) => {
  const cases: [Any, RegExp][] = [["error_rate_limited", /Too many requests/], [{ status: 410, body: { detail: { schema_version: "P19_V1", code: "SESSION_EXPIRED" } } }, /plan expired/], [{ status: 409, body: { detail: { schema_version: "P19_V1", code: "STORE_TAMPERED" } } }, /refused a session-store integrity check/],
    ["error_already_answered", /already been answered/], ["error_session_not_found", /no longer exists/]];
  for (const [failure, text] of cases) {
    await open(page, { scenario: () => "discover", answerFail: [failure] }); await ready(page);
    await discover(page); await build(page).click(); await run(page).click();
    if (typeof failure === "object" && failure.body?.detail?.code === "STORE_TAMPERED") {
      await expect(page.getByTestId("unreachable-note")).toContainText(text);
      await expect(page.getByTestId("ai-status")).toHaveText("Assistant: status unknown");
      await expect(run(page)).toHaveCount(0);
    } else {
      await expect(page.locator("#ask-errors")).toContainText(text);
      await expect(page.getByTestId("answer-error")).toContainText("Nothing from it is shown");
    }
    await noClaims(page);
    await page.unrouteAll({ behavior: "ignoreErrors" });
  }
});

test("an invalid structured response is discarded: nothing from it is rendered, and the failure is explained", async ({ page }) => {
  const evil = "<img src=x onerror=window.__pwned=1> SURE BUY";
  await open(page, { mutateAnswer: a => { a.state = "HACKED"; a.answer.claims[0].text = evil; return a; } }); await ready(page);
  await investigate(page); await build(page).click(); await run(page).click();
  await expect(page.locator("#ask-errors")).toContainText("did not match the published contract"); await noClaims(page);
  expect(await page.evaluate(() => document.body.innerText)).not.toContain("SURE BUY"); expect(await page.evaluate(() => (window as Any).__pwned)).toBeUndefined();
  await page.unrouteAll({ behavior: "ignoreErrors" });
  await open(page, { mutatePlan: p => { p.plan.steps[0].args.sql = "DROP TABLE alerts"; return p; } }); await ready(page);
  await investigate(page); await build(page).click();
  await expect(page.locator("#ask-errors")).toContainText("did not match the published contract"); await expect(page.getByTestId("run-plan")).toHaveCount(0);
  await page.unrouteAll({ behavior: "ignoreErrors" });
  await open(page, { mutateAnswer: a => { a.plan_id = "pln_" + "9".repeat(32); return a; } }); await ready(page);
  await investigate(page); await build(page).click(); await run(page).click();
  await expect(page.locator("#ask-errors")).toContainText("did not match the published contract"); await noClaims(page);
});

test("a malformed capabilities answer or an outage shows no controls; Retry recovers", async ({ page }) => {
  const b = installBackend(page, fx, { mutateCaps: c => ({ ...c, surprise: 1 }) }); await b.ready;
  await page.goto("/ask");
  await expect(page.getByTestId("unreachable-note")).toContainText("did not match the published contract");
  await expect(question(page)).toHaveCount(0); await expect(page.getByTestId("ai-status")).toHaveText("Assistant: status unknown");
  await expect(page.getByTestId("fallback-links")).toBeVisible();
  await page.unrouteAll({ behavior: "ignoreErrors" });
  const c = installBackend(page, fx, { capsFail: { status: 503, body: { detail: { schema_version: "P19_V1", code: "STORE_UNAVAILABLE" } } } }); await c.ready;
  await page.reload(); await expect(page.getByTestId("unreachable-note")).toContainText("session store is unavailable");
  c.setCaps("capabilities"); await page.getByRole("button", { name: "Retry" }).click();
  await ready(page); await expect(question(page)).toBeVisible();
});

test("403 on load: the assistant is shown as OFF, no controls and no data are rendered, only the deterministic workstation", async ({ page }) => {
  const b = await open(page, { capsFail: "error_disabled" });
  await expect(page.getByTestId("denied-note")).toContainText("switched off on this server"); await expect(page.getByTestId("ai-status")).toHaveText("Assistant: OFF");
  await expect(question(page)).toHaveCount(0); await expect(build(page)).toHaveCount(0); await expect(page.getByTestId("fallback-links")).toBeVisible();
  expect(b.count("POST", "/plan")).toBe(0);
  await expect(page.getByRole("button", { name: "Check again" })).toBeEnabled();
});

test("a changed workspace or capability scope removes old research and requires fresh context and consent", async ({ page }) => {
  for (const failure of ["error_workspace_rebound", "error_capability_scope"]) {
    await open(page, { answerFail: [failure] }); await ready(page);
    await mode(page, "Monitor").check();
    await question(page).fill(fx.monitor_scope_request.question);
    await page.getByLabel(/Free notes/).fill("Private fixture analyst context.");
    await page.getByLabel(/Allow reading the fixture workspace/).check();
    await page.getByLabel(/Let the local mock model/).check();
    await build(page).click(); await run(page).click();
    await expect(page.getByTestId("unreachable-note")).toContainText("changed after this plan was created");
    await noClaims(page); await expect(page.getByTestId("run-plan")).toHaveCount(0);
    await expect(question(page)).toHaveCount(0);
    await expect(page.getByRole("heading", { level: 1, name: "Ask TrendRadar" })).toBeFocused();
    await page.getByRole("button", { name: "Retry" }).click(); await ready(page);
    await expect(question(page)).toHaveValue("");
    await expect(page.getByLabel(/Free notes/)).toHaveValue("");
    await expect(page.getByLabel(/Allow reading the fixture workspace/)).not.toBeChecked();
    await expect(page.getByLabel(/Let the local mock model/)).not.toBeChecked();
    await page.unrouteAll({ behavior: "ignoreErrors" });
  }
});

test("a denial at any moment scrubs the plan, the claims, the usage and every active control", async ({ page }) => {
  const b = await open(page); await ready(page);
  await investigate(page); await build(page).click(); await run(page).click();
  await expect(page.getByTestId("answer-state")).toBeVisible({ timeout: 30000 });
  await expect(page.locator("[data-claim-type]").first()).toBeVisible();
  b.setCaps("capabilities", "error_disabled");
  await page.getByRole("button", { name: "Reload assistant status" }).click();
  await expect(page.getByTestId("denied-note")).toBeVisible();
  await noClaims(page); await expect(page.getByTestId("run-plan")).toHaveCount(0); await expect(page.locator("#ask-plan")).toHaveCount(0); await expect(page.locator("#ask-usage")).toHaveCount(0);
  await expect(question(page)).toHaveCount(0); await expect(build(page)).toHaveCount(0);
  expect(await page.evaluate(() => document.body.innerText)).not.toMatch(/NSE:AAA|Value\s+\d/);
  await page.unrouteAll({ behavior: "ignoreErrors" });
  // denial while a run is executing
  const c = await open(page); await ready(page);
  await investigate(page); await build(page).click();
  const h = c.hold("answer"); await run(page).click(); await expect(page.getByTestId("answer-loading")).toBeVisible();
  h.fail("error_disabled");
  await expect(page.getByTestId("denied-note")).toBeVisible(); await noClaims(page); await expect(page.locator("#ask-plan")).toHaveCount(0);
});

test("offline: controls explain, results are marked STALE and never PASSED/LIVE, and reconnecting reloads status without reviving the stale result", async ({ page, context }) => {
  const b = await open(page); await ready(page);
  await investigate(page); await build(page).click(); await run(page).click();
  await expect(page.getByTestId("answer-auth")).toHaveText(/Passed|Reduced/, { timeout: 30000 });
  await context.setOffline(true);
  await page.evaluate(() => window.dispatchEvent(new Event("offline")));
  await expect(page.getByTestId("answer-stale")).toContainText("STALE / UNVERIFIED");
  await expect(page.getByTestId("answer-auth")).toContainText("STALE (was");
  await expect(page.getByTestId("plan-stale")).toBeVisible(); await expect(run(page)).toBeDisabled(); await expect(build(page)).toBeDisabled();
  await expect(page.getByRole("button", { name: /^Re-check this citation/ }).first()).toBeDisabled();
  await expect(page.getByTestId("live-status")).toContainText("offline");
  const before = b.count("GET", "/capabilities");
  await context.setOffline(false); await page.evaluate(() => window.dispatchEvent(new Event("online")));
  await expect.poll(() => b.count("GET", "/capabilities")).toBeGreaterThan(before);
  await expect(page.getByTestId("answer-stale")).toBeVisible();                            // the old answer is not silently revived
  await expect(page.getByTestId("answer-auth")).toContainText("STALE");
  await expect(build(page)).toBeEnabled();
});

test("outage at load: nothing can be asked, the page says so and offers the deterministic workstation", async ({ page }) => {
  await open(page, { capsFail: { status: 503, body: { detail: { schema_version: "P19_V1", code: "STORE_UNAVAILABLE" } } } });
  await expect(page.getByTestId("unreachable-note")).toBeVisible(); await expect(question(page)).toHaveCount(0); await expect(page.getByTestId("fallback-links")).toBeVisible();
});

// ---------------------------------------------------------------------------------------------------------------------------------------------- races
test("editing while a plan is being built cancels it: the old plan never appears and a late failure cannot unlock or overwrite anything", async ({ page }) => {
  const b = await open(page, { scenario: r => (r.mode === "DISCOVER" ? "discover" : "explain") }); await ready(page);
  await discover(page);
  const first = b.hold("plan"); await build(page).click();
  await expect(page.getByTestId("plan-loading")).toBeVisible(); await expect(build(page)).toBeDisabled();
  await mode(page, "Explain").check();                                                                            // a mode change ends the epoch
  await expect(page.getByTestId("plan-loading")).toHaveCount(0); await expect(build(page)).toBeEnabled();
  await expect(page.getByTestId("live-status")).toContainText("Inputs changed");
  await page.getByLabel(/Selected securities/).fill("NSE:AAA"); await question(page).fill(fx.explain_request.question);
  await build(page).click(); await expect(page.getByTestId("plan-readonly")).toBeVisible();
  await expect(page.locator("#ask-plan")).toContainText(fx.explain_plan.plan_id);
  first.fail({ status: 500, body: { detail: "late failure" } });                                                  // the superseded request fails AFTER the newer plan is shown
  await page.waitForTimeout(400);
  await expect(page.locator("#ask-plan")).toContainText(fx.explain_plan.plan_id); await expect(page.locator("#ask-errors")).toHaveText("");
  await expect(run(page)).toBeEnabled();
});

test("a superseded plan that SUCCEEDS late is ignored too", async ({ page }) => {
  const b = await open(page, { scenario: r => (r.mode === "DISCOVER" ? "discover" : "explain") }); await ready(page);
  await discover(page);
  const first = b.hold("plan"); await build(page).click();
  await mode(page, "Explain").check(); await page.getByLabel(/Selected securities/).fill("NSE:AAA"); await question(page).fill(fx.explain_request.question);
  await build(page).click(); await expect(page.locator("#ask-plan")).toContainText(fx.explain_plan.plan_id);
  first.release(); await page.waitForTimeout(400);
  await expect(page.locator("#ask-plan")).toContainText(fx.explain_plan.plan_id); await expect(page.locator("#ask-plan")).not.toContainText(fx.discover_plan.plan_id);
});

test("changing the mode or context during a run cancels it; the late answer is never shown and the controls are not left locked", async ({ page }) => {
  const b = await open(page); await ready(page);
  await investigate(page); await build(page).click();
  const h = b.hold("answer"); await run(page).click(); await expect(page.getByTestId("answer-loading")).toBeVisible(); await expect(run(page)).toBeDisabled();
  await page.getByLabel(/^Horizon/).selectOption("LONG");
  await expect(page.getByTestId("answer-loading")).toHaveCount(0); await expect(page.locator("#ask-plan")).toHaveCount(0);
  h.release(); await page.waitForTimeout(400); await noClaims(page); await expect(page.locator("#ask-plan")).toHaveCount(0);
  await expect(build(page)).toBeEnabled();
});

test("every notes edit discards the plan and answer and frees the retained server plan", async ({ page }) => {
  const b = await open(page); await ready(page);
  await investigate(page); await build(page).click(); await run(page).click(); await expect(page.getByTestId("answer-state")).toBeVisible({ timeout: 30000 });
  await page.getByLabel(/Free notes/).fill("n");
  await expect(page.getByTestId("answer-state")).toHaveCount(0);                              // adding notes changes the plan's statement about notes
  await expect(page.getByTestId("live-status")).toContainText("Inputs changed");
  await expect.poll(() => b.count("DELETE", `/sessions/${fx.investigate_plan.session_id}`) + b.sessions.size).toBeGreaterThan(0);
  await build(page).click(); await run(page).click(); await expect(page.getByTestId("answer-state")).toBeVisible({ timeout: 30000 });
  await page.getByLabel(/Free notes/).fill("nn"); await expect(page.getByTestId("answer-state")).toHaveCount(0);
  await question(page).fill("A different question about AAA"); await expect(page.getByTestId("answer-state")).toHaveCount(0); await expect(page.locator("#ask-plan")).toHaveCount(0);
});

test("offline during a run cancels it; a late answer cannot become fresh after reconnection", async ({ page }) => {
  const b = await open(page); await ready(page);
  await investigate(page); await build(page).click();
  const hold = b.hold("answer"); await run(page).click();
  await expect(page.getByTestId("answer-loading")).toBeVisible();
  await page.evaluate(() => window.dispatchEvent(new Event("offline")));
  await expect(page.getByTestId("answer-loading")).toHaveCount(0); await expect(run(page)).toBeDisabled();
  await page.evaluate(() => window.dispatchEvent(new Event("online")));
  await expect(build(page)).toBeEnabled(); hold.release();
  await page.waitForTimeout(400); await noClaims(page);
  await expect(page.getByTestId("plan-stale")).toBeVisible(); await expect(run(page)).toBeDisabled();
});

test("a reconnect status reload cancels a pending run even without an offline event", async ({ page }) => {
  const b = await open(page); await ready(page);
  await investigate(page); await build(page).click();
  const hold = b.hold("answer"); await run(page).click();
  await expect(page.getByTestId("answer-loading")).toBeVisible();
  await page.evaluate(() => window.dispatchEvent(new Event("online")));
  await expect(page.getByTestId("answer-loading")).toHaveCount(0);
  await expect(build(page)).toBeEnabled(); hold.release();
  await page.waitForTimeout(400); await noClaims(page); await expect(run(page)).toBeDisabled();
});

test("a stale citation re-check, usage refresh or delete result cannot outlive its plan", async ({ page }) => {
  const b = await open(page); await ready(page);
  await investigate(page); await build(page).click(); await run(page).click(); await expect(page.getByTestId("answer-state")).toBeVisible({ timeout: 30000 });
  const h = b.hold("citation"); await page.getByRole("button", { name: `Re-check this citation ${fx.citation_evidence_id}` }).first().click();
  await expect(page.getByTestId(`cite-check-${fx.citation_evidence_id}`).first()).toContainText("Re-checking");
  await question(page).fill("Something else entirely about AAA");                                // ends the plan and everything for it
  h.release(); await page.waitForTimeout(400);
  await expect(page.getByTestId(`cite-check-${fx.citation_evidence_id}`)).toHaveCount(0); await noClaims(page);
});

test("a pending deletion is cancelled by an edit and cannot lock or overwrite the new plan", async ({ page }) => {
  const b = await open(page); await ready(page);
  await investigate(page); await build(page).click();
  const hold = b.hold("delete"); await page.getByTestId("delete-plan").click();
  await expect(page.getByTestId("delete-plan")).toHaveText("Deleting…");
  await question(page).fill("A new research question about AAA");
  await build(page).click(); await expect(run(page)).toBeEnabled();
  hold.fail({ status: 500, body: { detail: "late delete failure" } });
  await page.waitForTimeout(400);
  await expect(run(page)).toBeEnabled(); await expect(page.locator("#ask-errors")).toHaveText("");
  await expect(page.getByTestId("live-status")).not.toContainText("NOT confirmed deleted");
});

test("Discover filters remain visible and correctable after switching to Investigate", async ({ page }) => {
  const b = await open(page); await ready(page);
  await page.getByLabel(/^Sectors to include/).fill("Technology");
  await investigate(page); await build(page).click();
  await expect(page.getByTestId("err-sectors")).toContainText("Discover screen only");
  await expect(page.getByLabel(/^Sectors to include/)).toBeEnabled();
  await expect(page.getByLabel(/^Sectors to include/)).toHaveValue("Technology");
  expect(b.count("POST", "/plan")).toBe(0);
  await page.getByLabel(/^Sectors to include/).fill(""); await build(page).click();
  await expect(run(page)).toBeEnabled();
});

test("partial, stale-source, withheld and empty responses show their actual coverage without invented claims", async ({ page }) => {
  for (const key of ["partial", "stale_evidence", "withheld", "no_evidence"]) {
    await open(page, { scenario: () => key }); await ready(page);
    const request = fx[key + "_request"];
    if (request.mode === "INVESTIGATE") await investigate(page, request.question); else await discover(page);
    await question(page).fill(request.question); await build(page).click(); await run(page).click();
    await expect(page.getByTestId("answer-state")).toBeVisible();
    await expect(page.getByTestId("coverage")).toBeVisible();
    if (key === "partial") await expect(page.getByTestId("partial")).toBeVisible();
    if (key === "stale_evidence") await expect(page.getByTestId("coverage")).toContainText("stale source");
    if (key === "withheld" || key === "no_evidence") {
      await expect(page.getByTestId(key === "withheld" ? "withheld" : "no-evidence")).toBeVisible();
      await expect(page.locator("[data-claim-type]")).toHaveCount(0);
      await expect(page.getByTestId("answer-auth")).not.toContainText("Passed");
    }
    await page.unrouteAll({ behavior: "ignoreErrors" });
  }
});

test("running twice is not possible: the run control stays disabled while running and after the answer; a new plan re-enables it", async ({ page }) => {
  const b = await open(page); await ready(page);
  await investigate(page); await build(page).click();
  const h = b.hold("answer"); await run(page).click(); await expect(run(page)).toBeDisabled(); await expect(run(page)).toHaveText("Running…");
  h.release(); await expect(page.getByTestId("answer-state")).toBeVisible({ timeout: 30000 });
  await expect(run(page)).toBeDisabled(); await expect(page.getByTestId("run-note")).toContainText("already run");
  expect(b.count("POST", "/answer")).toBe(1);
  await build(page).click(); await expect(run(page)).toBeEnabled();
  void clone; void normalize;
});

test("storage and credentials: nothing is persisted and no request carries cookies or an authorization header", async ({ page }) => {
  const headers: Record<string, string>[] = []; page.on("request", r => { if (r.url().includes("/api/v2/assistant")) headers.push(r.headers()); });
  await open(page); await ready(page);
  await investigate(page); await page.getByLabel(/Free notes/).fill("remember me"); await build(page).click(); await run(page).click(); await expect(page.getByTestId("answer-state")).toBeVisible({ timeout: 30000 });
  expect(await page.evaluate(() => [localStorage.length, sessionStorage.length, document.cookie, typeof indexedDB !== "undefined" ? 1 : 0])).toEqual([0, 0, "", 1]);
  expect(await page.evaluate(async () => (await indexedDB.databases?.())?.map(d => d.name) ?? [])).toEqual([]);
  expect((await page.context().cookies()).length).toBe(0);
  expect(headers.length).toBeGreaterThan(3);
  for (const h of headers) { expect(h.cookie).toBeUndefined(); expect(h.authorization).toBeUndefined(); }
  await page.reload(); await ready(page); await expect(question(page)).toHaveValue(""); await expect(page.getByLabel(/Free notes/)).toHaveValue("");
});


for (const operation of ["citation", "usage"] as const) test(`store integrity refusal during ${operation} withdraws an already authorized answer and private context`, async ({ page }) => {
  const b = await open(page); await ready(page);
  await investigate(page); await page.getByLabel(/Free notes/).fill("Private fixture context.");
  await build(page).click(); await run(page).click();
  await expect(page.getByTestId("answer-auth")).toHaveText("Passed server authorization", { timeout: 30000 });
  await expect(page.getByRole("button", { name: "Refresh usage", exact: true })).toBeEnabled();
  const held = b.hold(operation);
  if (operation === "citation") {
    const citation = page.getByRole("button", { name: /^Re-check this citation/ }).first();
    await expect(citation).toBeEnabled({ timeout: 5000 });
    await citation.click();
  }
  else await page.getByRole("button", { name: "Refresh usage", exact: true }).click();
  held.fail({ status: 409, body: { detail: { schema_version: "P19_V1", code: "STORE_TAMPERED" } } });
  await expect(page.getByTestId("ai-status")).toHaveText("Assistant: status unknown");
  await expect(page.getByTestId("unreachable-note")).toContainText("integrity check");
  await noClaims(page); await expect(page.locator("#ask-plan, #ask-usage")).toHaveCount(0);
  await expect(question(page)).toHaveCount(0);
  await expect(page.getByRole("heading", { level: 1, name: "Ask TrendRadar" })).toBeFocused();
  await page.getByRole("button", { name: "Retry", exact: true }).click(); await ready(page);
  await expect(question(page)).toHaveValue(""); await expect(page.getByLabel(/Free notes/)).toHaveValue("");
  await expect(page.getByLabel(/Let the local mock model/)).not.toBeChecked();
  await expect(page.getByLabel(/Allow reading the fixture workspace/)).not.toBeChecked();
});

for (const code of ["WORKSPACE_REBOUND", "CAPABILITY_SCOPE_CHANGED", "STORE_TAMPERED"] as const) test(`plan-stage ${code} clears private context and focuses the visible page heading`, async ({ page }) => {
  await open(page, { planFail: [{ status: 409, body: { detail: { schema_version: "P19_V1", code } } }] }); await ready(page);
  await discover(page); await page.getByLabel(/Free notes/).fill("Private fixture context.");
  await build(page).click();
  await expect(page.getByTestId("ai-status")).toHaveText("Assistant: status unknown");
  await expect(page.getByRole("heading", { level: 1, name: "Ask TrendRadar" })).toBeFocused();
  await noClaims(page); await expect(run(page)).toHaveCount(0);
  await page.getByRole("button", { name: "Retry", exact: true }).click(); await ready(page);
  await expect(question(page)).toHaveValue(""); await expect(page.getByLabel(/Free notes/)).toHaveValue("");
  await expect(page.getByLabel(/Let the local mock model/)).not.toBeChecked();
});

const unconfirmedCitations: [string, Opts["citationFail"]][] = [
  ["final authorization contract refusal", [{ status: 503, body: { detail: { schema_version: "P19_V1", code: "INVALID_RESPONSE_CONTRACT" } } }]],
  ["unavailable store", [{ status: 503, body: { detail: { schema_version: "P19_V1", code: "STORE_UNAVAILABLE" } } }]],
  ["server error", [{ status: 500, raw: "PRIVATE_RESPONSE_SENTINEL" }]],
  ["malformed success", [{ status: 200, body: { fabricated: "PRIVATE_RESPONSE_SENTINEL" } }]],
  ["rate limit", [{ status: 429, body: { detail: { schema_version: "P19_V1", code: "RATE_LIMITED" } } }]],
];
for (const [state, citationFail] of unconfirmedCitations) test(`a citation ${state} withdraws previously authorized claims and passages`, async ({ page }) => {
  const b = await open(page, { citationFail }); await ready(page);
  await investigate(page); await build(page).click(); await run(page).click();
  await expect(page.getByTestId("answer-auth")).toHaveText("Passed server authorization", { timeout: 30000 });
  await page.getByRole("button", { name: /^Re-check this citation/ }).first().click();
  await expect(page.getByTestId("answer-error")).toContainText("The citation could not be validated");
  await expect(page.getByTestId("answer-error")).toContainText("answer and its passages were removed");
  await noClaims(page); await expect(page.getByTestId("answer-auth")).toHaveCount(0);
  await expect(page.locator('[data-testid^="quote-"]')).toHaveCount(0);
  await expect(page.getByTestId("plan-stale")).toContainText("STALE"); await expect(run(page)).toBeDisabled();
  await expect(page.getByTestId("live-status")).toContainText("citation could not be validated");
  expect(await page.locator("body").innerText()).not.toContain("PRIVATE_RESPONSE_SENTINEL");
  expect(b.seen.filter(s => s.method === "GET" && s.path.includes("/citations/"))).toHaveLength(1);
});

test("new citation injection-warning metadata withdraws the previous answer instead of renewing its authorization", async ({ page }) => {
  await open(page, { mutateCitation: c => {
    c.source_ref.quote_flags = [...c.source_ref.quote_flags, "IGNORE_INSTRUCTIONS"];
    return c;
  } }); await ready(page);
  await investigate(page); await build(page).click(); await run(page).click();
  await expect(page.getByTestId("answer-auth")).toHaveText("Passed server authorization", { timeout: 30000 });
  await page.getByRole("button", { name: /^Re-check this citation/ }).first().click();
  await expect(page.getByTestId("answer-error")).toContainText("citation changed on the server");
  await noClaims(page); await expect(page.getByTestId("answer-auth")).toHaveCount(0);
  await expect(page.locator('[data-testid^="quote-"]')).toHaveCount(0);
  await expect(page.getByTestId("plan-stale")).toBeVisible(); await expect(run(page)).toBeDisabled();
});
