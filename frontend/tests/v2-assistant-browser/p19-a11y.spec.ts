import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "@playwright/test";
import { fixtures, installBackend, type Any, type Opts } from "./mock";
test.setTimeout(180000);
let fx: Any;
test.beforeAll(() => { fx = fixtures(); });
const VIEWPORTS = [{ width: 390, height: 844 }, { width: 768, height: 1024 }, { width: 1024, height: 768 }, { width: 1440, height: 900 }];
const LONG = "UNBROKEN" + "0123456789abcdef".repeat(30);                // 488 characters with no break opportunity (within the contract's own limits)

async function open(page: Page, o: Opts = {}) {
  const b = installBackend(page, fx, o); await b.ready;
  await page.goto("/ask"); await expect(page.getByTestId("status-banner")).toBeVisible({ timeout: 60000 });
  return b;
}
const question = (page: Page) => page.getByLabel("Primary research question");
async function toAnswer(page: Page) {
  await page.getByRole("radio", { name: /^Investigate/ }).check(); await question(page).fill(fx.investigate_request.question);
  await page.getByLabel(/Selected securities/).fill("AAA"); await page.getByLabel(/Let the local mock model/).check();
  await page.getByRole("button", { name: /^Build plan/ }).click(); await page.getByTestId("run-plan").click();
  await expect(page.getByTestId("answer-state")).toBeVisible({ timeout: 30000 });
}
async function expectNoHorizontalScroll(page: Page, what: string) {
  const o = await page.evaluate(() => ({ doc: document.documentElement.scrollWidth, win: window.innerWidth, wide: [...document.querySelectorAll<HTMLElement>("body *")].filter(e => { const r = e.getBoundingClientRect(); if (r.width === 0) return false; let p: HTMLElement | null = e.parentElement; while (p) { const cs = getComputedStyle(p); if (/(auto|scroll|hidden)/.test(cs.overflowX) && p !== document.body) return false; p = p.parentElement; } return r.right > window.innerWidth + 1; }).map(e => `${e.tagName}.${String(e.className).slice(0, 40)}`).slice(0, 5) }));
  expect(o.doc, `${what}: page scrolls horizontally (${o.wide.join(", ")})`).toBeLessThanOrEqual(o.win);
  expect(o.wide, `${what}: elements overflow the viewport`).toEqual([]);
}
async function axe(page: Page, what: string) {
  const r = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"]).analyze();
  expect(r.violations.map(v => `${v.id}: ${v.nodes.map(n => n.target.join(" ")).slice(0, 3).join(" | ")}`), `${what}: axe violations`).toEqual([]);
}

for (const vp of VIEWPORTS) {
  test(`axe zero and no horizontal scroll at ${vp.width}px: ready, validation error, plan, answer with long hostile text`, async ({ page }) => {
    await page.setViewportSize(vp);
    await open(page, { mutateAnswer: a => {
      a.answer.claims[0].text = LONG;
      const id = a.answer.claims[0].source_refs[0].evidence_id;
      // An evidence ID has one body throughout an answer, including template references.
      for (const claim of a.answer.claims) for (const r of claim.source_refs) if (r.evidence_id === id) {
        r.quote = `${LONG} http://evil.example/${LONG.slice(0, 150)}`; r.record_id = LONG.slice(0, 150);
      }
      return a;
    } });
    await expect(page.getByTestId("ai-status")).not.toContainText("checking"); await expect(question(page)).toBeVisible();
    await axe(page, "ready"); await expectNoHorizontalScroll(page, "ready");
    await page.getByRole("button", { name: /^Build plan/ }).click(); await expect(page.getByTestId("problem-summary")).toBeVisible();
    await axe(page, "validation error"); await expectNoHorizontalScroll(page, "validation error");
    await toAnswer(page);
    await axe(page, "answer"); await expectNoHorizontalScroll(page, "answer");
    await page.getByTestId("plan-steps").scrollIntoViewIfNeeded(); await axe(page, "plan and answer on screen");
  });
}
test("axe zero in the denied, unreachable, NO_AI, Monitor-unavailable and stale states", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  for (const [o, assert] of [
    [{ capsFail: "error_disabled" }, (p: Page) => expect(p.getByTestId("denied-note")).toBeVisible()],
    [{ capsFail: { status: 503, body: { detail: { schema_version: "P19_V1", code: "STORE_UNAVAILABLE" } } } }, (p: Page) => expect(p.getByTestId("unreachable-note")).toBeVisible()],
    [{ caps: "capabilities_noai" }, (p: Page) => expect(p.getByLabel(/Let the local mock model/)).toBeDisabled()],
    [{ caps: "capabilities_core" }, (p: Page) => expect(p.getByRole("radio", { name: /^Monitor/ })).toBeDisabled()],
  ] as [Opts, (p: Page) => Promise<void>][]) {
    await open(page, o); await assert(page); await axe(page, JSON.stringify(Object.keys(o))); await expectNoHorizontalScroll(page, JSON.stringify(Object.keys(o)));
    await page.unrouteAll({ behavior: "ignoreErrors" });
  }
  await open(page, { scenario: () => "fallback_budget" });
  await page.getByRole("radio", { name: /^Investigate/ }).check(); await question(page).fill("What do the filings say about AAA?"); await page.getByLabel(/Selected securities/).fill("AAA"); await page.getByLabel(/Let the local mock model/).check();
  await page.getByRole("button", { name: /^Build plan/ }).click(); await page.getByTestId("run-plan").click(); await expect(page.getByTestId("ai-fallback")).toBeVisible({ timeout: 30000 });
  await axe(page, "budget fallback");
  await page.evaluate(() => window.dispatchEvent(new Event("offline"))); await expect(page.getByTestId("answer-stale")).toBeVisible(); await axe(page, "stale answer");
});
test("axe zero for backend-produced partial, stale-source, rights-withheld and empty answers", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  for (const key of ["partial", "stale_evidence", "withheld", "no_evidence"]) {
    await open(page, { scenario: () => key });
    const req = fx[key + "_request"];
    await expect(question(page)).toBeVisible();
    await page.getByRole("radio", { name: new RegExp(`^${req.mode[0]}${req.mode.slice(1).toLowerCase()}`) }).check();
    await question(page).fill(req.question);
    if (req.selected_universe) await page.getByLabel(/Selected securities/).fill(req.selected_universe.join(" "));
    if (req.consent_flags.ai_processing) await page.getByLabel(/Let the local mock model/).check();
    await page.getByRole("button", { name: /^Build plan/ }).click(); await page.getByTestId("run-plan").click();
    await expect(page.getByTestId("answer-state")).toBeVisible();
    await axe(page, key); await expectNoHorizontalScroll(page, key);
    await page.unrouteAll({ behavior: "ignoreErrors" });
  }
});
test("text spacing (WCAG 1.4.12) and 320x256 viewport reflow: no clipping, no horizontal scroll", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await open(page); await toAnswer(page);
  await page.addStyleTag({ content: "* { line-height: 1.5 !important; letter-spacing: 0.12em !important; word-spacing: 0.16em !important; } p { margin-bottom: 2em !important; }" });
  await expectNoHorizontalScroll(page, "text spacing");
  const clipped = await page.evaluate(() => [...document.querySelectorAll<HTMLElement>("button, label, h1, h2, h3, h4, [role=status], [role=alert]")].filter(e => e.scrollHeight > e.clientHeight + 2 && getComputedStyle(e).overflowY !== "visible").map(e => e.tagName));
  expect(clipped).toEqual([]);
  await page.setViewportSize({ width: 320, height: 256 }); await expectNoHorizontalScroll(page, "320x256");
});
test("keyboard only: Enter submits, the plan is reachable and runnable by Tab, focus lands on the new content, focus is always visible", async ({ page }) => {
  await open(page); await expect(question(page)).toBeVisible();
  await question(page).fill(fx.investigate_request.question);
  await page.getByRole("radio", { name: /^Investigate/ }).focus(); await page.keyboard.press("Space");
  await expect(page.getByRole("radio", { name: /^Investigate/ })).toBeChecked();
  const sec = page.getByLabel(/Selected securities/); await sec.focus(); await page.keyboard.type("AAA");
  await page.getByLabel(/Let the local mock model/).focus(); await page.keyboard.press("Space");               // the captured plan was made with the local model option
  await sec.focus();
  await page.keyboard.press("Enter");                                                                                    // implicit form submission from a text input
  await expect(page.getByTestId("plan-readonly")).toBeVisible();
  await expect(page.locator("#ask-plan-h")).toBeFocused();                                    // focus moved to the new plan
  for (let i = 0; i < 80; i++) { await page.keyboard.press("Tab"); if (await page.evaluate(() => document.activeElement?.getAttribute("data-testid")) === "run-plan") break; }
  expect(await page.evaluate(() => document.activeElement?.getAttribute("data-testid"))).toBe("run-plan");
  const outline = await page.evaluate(() => { const cs = getComputedStyle(document.activeElement!); return [cs.outlineStyle, parseFloat(cs.outlineWidth)]; });
  expect(outline[0]).not.toBe("none"); expect(outline[1]).toBeGreaterThanOrEqual(2);
  await page.keyboard.press("Enter");
  await expect(page.getByTestId("answer-state")).toBeVisible({ timeout: 30000 });
  await expect(page.locator("#ask-answer-h")).toBeFocused();
  const heads = await page.evaluate(() => [...document.querySelectorAll("h1,h2,h3,h4")].map(h => +h.tagName[1]));
  expect(heads[0]).toBe(1); for (let i = 1; i < heads.length; i++) expect(heads[i] - heads[i - 1], `heading order at ${i}`).toBeLessThanOrEqual(1);
  // every interactive element has an accessible name
  const interactive = page.locator("button, input, select, textarea, a[href]");
  for (let i = 0; i < await interactive.count(); i++) await expect(interactive.nth(i)).toHaveAccessibleName(/\S/);
});
test("live regions exist before their content and announce plan, answer and error changes", async ({ page }) => {
  const b = await open(page, { planFail: [{ status: 500, body: { detail: "x" } }] });
  await expect(page.getByTestId("live-status")).toHaveAttribute("aria-live", "polite"); await expect(page.locator("#ask-errors")).toHaveAttribute("aria-live", "assertive");
  await question(page).fill("Which names screen well?");
  await page.getByRole("button", { name: /^Build plan/ }).click(); await expect(page.locator("#ask-errors")).toContainText("server failed");
  await page.getByRole("button", { name: /^Build plan/ }).click(); await expect(page.getByTestId("live-status")).toContainText("Plan ready");
  await page.getByTestId("run-plan").click(); await expect(page.getByTestId("live-status")).toContainText("Answer ready");
  void b;
});
