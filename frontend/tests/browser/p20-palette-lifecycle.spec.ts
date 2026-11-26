import { expect, test, type Page } from "@playwright/test";
import { readFileSync } from "node:fs";
import { join } from "node:path";

// R-P20-10 regression suite for the legacy search palette (components/CommandPalette.tsx).
//
// The palette lazy-loads the stock universe (GET /api/leaderboard?limit=500).  Defects found in P20: the open effect depended on [open, rows], so when the
// load settled it cleared what the user typed, reset the highlight and re-seated focus on the input even after the user had moved; and there was no
// ordering guard, so an old request (from an earlier opening) could overwrite newer data or replace it with a stale error.
//
// Every request is held on a deferred promise that the test settles explicitly, so ordering is exact and nothing sleeps.  The page's own 4 s fetch timeout
// (lib/api.ts LIVE_TIMEOUT_MS) bounds how long a request may be held.  "Flushed" means: the response body has arrived in the page AND two animation frames
// have passed, so React has committed whatever the response caused.

type Outcome = { ok: true; rows: unknown[] } | { ok: false };
interface Call { n: number; settle(outcome: Outcome): Promise<void> }

const row = (ticker: string, name: string) => ({
  ticker, name, sector: null, industry: null, last_price: 100, pct_change_1d: 0.01, composite_score: 50, rs_rank: 70,
  trend_template_pass: null, vcp_detected: null, adx: null, volume_surge: null,
});
const ROWS_A = [row("AAA", "Alpha Industries"), row("BBB", "Beta Systems"), row("CCC", "Gamma Corporation")];
const ROWS_B = [row("ZZZ", "Zeta Works"), row("YYY", "Yotta Holdings")];

const frames = (page: Page) => page.evaluate(() => new Promise<void>(resolve => requestAnimationFrame(() => requestAnimationFrame(() => resolve()))));
const activeLabel = (page: Page) => page.evaluate(() => {
  const el = document.activeElement as HTMLElement | null;
  return el ? (el.getAttribute("aria-label") ?? el.tagName.toLowerCase()) : "none";
});

async function install(page: Page) {
  const calls: Call[] = [];
  // Record, per call, that its response body has fully arrived in the page (the route tags each response with x-call: n), so "call n has been delivered"
  // is observable per call and cannot be satisfied by a different call finishing.
  await page.addInitScript(() => {
    const w = window as unknown as { __lb: { done: number[] } };
    w.__lb = { done: [] };
    const original = window.fetch.bind(window);
    window.fetch = async (input: RequestInfo | URL, init?: RequestInit) => {
      const response = await original(input, init);
      const call = Number(response.headers.get("x-call"));
      if (call) response.clone().text().then(() => { w.__lb.done.push(call); }, () => { w.__lb.done.push(call); });
      return response;
    };
  });
  await page.route(url => url.pathname.startsWith("/api/"), route => route.fulfill({ status: 503, body: "{}" }));   // everything else: fast, harmless failure
  await page.route("**/data/**", route => route.fulfill({ status: 404, body: "" }));                                  // no static snapshot: a failed load stays failed
  await page.route(url => url.pathname === "/api/leaderboard" && url.searchParams.get("limit") === "500", async route => {
    let release!: (outcome: Outcome) => void;
    const gate = new Promise<Outcome>(resolve => { release = resolve; });
    const n = calls.length + 1;
    calls.push({
      n,
      settle: async outcome => {
        release(outcome);
        await page.waitForFunction(call => (window as unknown as { __lb: { done: number[] } }).__lb.done.includes(call), n);
        await frames(page);
      },
    });
    const outcome = await gate;
    try {
      const headers = { "x-call": String(n) };
      await route.fulfill(outcome.ok ? { status: 200, headers, contentType: "application/json", body: JSON.stringify(outcome.rows) } : { status: 503, headers, body: "{}" });
    } catch { /* the page gave up first */ }
  });
  return calls;
}

async function begin(page: Page) {
  const calls = await install(page);
  await page.goto("/docs");
  const trigger = page.getByRole("button", { name: "Search stocks" });
  const dialog = page.getByRole("dialog", { name: "Search stocks" });
  const box = dialog.getByRole("textbox", { name: "Search ticker or company" });
  const close = dialog.getByRole("button", { name: "Close search" });
  const open = async () => { await trigger.click(); await expect(box).toBeFocused(); };
  const arrived = async (n: number) => { await expect.poll(() => calls.length, { message: `request #${n} should have been issued` }).toBe(n); };
  return { calls, trigger, dialog, box, close, open, arrived };
}

const shown = (dialog: ReturnType<Page["getByRole"]>) => dialog.locator("ul button .font-mono");

for (const viewport of [{ name: "mobile 390px", width: 390, height: 850 }, { name: "desktop 1280px", width: 1280, height: 800 }]) {
  test.describe(`palette at ${viewport.name}`, () => {
    test.use({ viewport: { width: viewport.width, height: viewport.height } });

    test("text typed before the data arrives survives the load, and focus the user placed elsewhere is not taken back", async ({ page }) => {
      const { calls, dialog, box, close, open, arrived } = await begin(page);
      await open();
      await arrived(1);
      await expect(dialog.getByText("Loading…")).toBeVisible();
      await page.keyboard.type("AAA");                                  // real keystrokes into the focused input
      await page.keyboard.press("Tab");                                 // real keyboard move to the next control
      await expect(close).toBeFocused();
      await calls[0].settle({ ok: true, rows: ROWS_A });
      await expect(box).toHaveValue("AAA");                             // not erased
      expect(await activeLabel(page)).toBe("Close search");             // not stolen
      await expect(shown(dialog)).toHaveText(["AAA"]);                  // and the results honour the retained text
    });

    test("the load finishing while the user is still typing neither drops characters nor moves focus", async ({ page }) => {
      const { calls, dialog, box, open, arrived } = await begin(page);
      await open();
      await arrived(1);
      await page.keyboard.type("alp");
      await calls[0].settle({ ok: true, rows: ROWS_A });
      await expect(box).toBeFocused();
      await page.keyboard.type("ha");
      await expect(box).toHaveValue("alpha");
      await expect(shown(dialog)).toHaveText(["AAA"]);
    });

    test("focus requested by other code (programmatic) is respected too, not only real keyboard focus", async ({ page }) => {
      const { calls, box, close, open, arrived } = await begin(page);
      await open();
      await arrived(1);
      await close.evaluate(element => (element as HTMLElement).focus());   // programmatic focus request, no key press
      await expect(close).toBeFocused();
      await calls[0].settle({ ok: true, rows: ROWS_A });
      expect(await activeLabel(page)).toBe("Close search");
      await expect(box).not.toBeFocused();
    });

test.describe("palette lifecycle: ordering of requests across openings", () => {
  test("a reopen while the first load is pending issues a new load; the old, late success cannot overwrite the newer data", async ({ page }) => {
    const { calls, dialog, trigger, box, open, arrived } = await begin(page);
    await open();
    await arrived(1);
    await page.keyboard.press("Escape");
    await expect(trigger).toBeFocused();                                // closed with a pending request
    await open();                                                        // reopened while the old request is still pending
    await arrived(2);
    await calls[1].settle({ ok: true, rows: ROWS_B });                   // the newer request answers first
    await expect(shown(dialog)).toHaveText(["ZZZ", "YYY"]);
    await calls[0].settle({ ok: true, rows: ROWS_A });                   // reverse order: the OLD request answers last
    await expect(shown(dialog)).toHaveText(["ZZZ", "YYY"]);             // data from the previous opening must not replace it
    await expect(box).toBeFocused();
  });

  test("an old request failing after a newer one succeeded cannot replace valid results with an error", async ({ page }) => {
    const { calls, dialog, open, arrived } = await begin(page);
    await open();
    await arrived(1);
    await page.keyboard.press("Escape");
    await open();
    await arrived(2);
    await calls[1].settle({ ok: true, rows: ROWS_A });
    await expect(shown(dialog)).toHaveText(["AAA", "BBB", "CCC"]);
    await calls[0].settle({ ok: false });                                // stale error, arrives last
    await expect(dialog.getByRole("alert")).toHaveCount(0);
    await expect(shown(dialog)).toHaveText(["AAA", "BBB", "CCC"]);
  });

  test("in forward order the older response is ignored too: only the newest request's outcome is ever applied", async ({ page }) => {
    const { calls, dialog, open, arrived } = await begin(page);
    await open();
    await arrived(1);
    await page.keyboard.press("Escape");
    await open();
    await arrived(2);
    await calls[0].settle({ ok: true, rows: ROWS_A });                   // older answers first ...
    await expect(dialog.getByText("Loading…")).toBeVisible();            // ... and is not applied: the newest request is still the one awaited
    await calls[1].settle({ ok: true, rows: ROWS_B });
    await expect(shown(dialog)).toHaveText(["ZZZ", "YYY"]);
  });

  test("closing with a request pending keeps the answer for the next opening without issuing another request or resetting focus wrongly", async ({ page }) => {
    const { calls, dialog, trigger, box, open, arrived } = await begin(page);
    await open();
    await arrived(1);
    await page.keyboard.press("Escape");
    await expect(trigger).toBeFocused();
    await calls[0].settle({ ok: true, rows: ROWS_A });                   // answers while the palette is closed
    await expect(trigger).toBeFocused();                                 // a response must not move focus when nothing is open
    await open();
    expect(calls.length).toBe(1);                                        // nothing new was requested: the answer was kept
    await expect(shown(dialog)).toHaveText(["AAA", "BBB", "CCC"]);
    await expect(box).toHaveValue("");
  });

  test("a failure that arrives while closed is shown on reopen as the real current state, and Retry recovers without losing typed text", async ({ page }) => {
    const { calls, dialog, box, close, open, arrived } = await begin(page);
    await open();
    await arrived(1);
    await page.keyboard.press("Escape");
    await calls[0].settle({ ok: false });
    await open();
    await expect(dialog.getByRole("alert")).toContainText("Search data is unavailable");
    expect(calls.length).toBe(1);
    await page.keyboard.type("be");
    await dialog.getByRole("button", { name: "Retry search" }).click();
    await arrived(2);
    await expect(dialog.getByText("Loading…")).toBeVisible();
    await expect(box).toBeFocused();                                     // deliberate: the Retry button disappeared, focus goes to the input
    await expect(box).toHaveValue("be");                                 // the user's text is kept
    await calls[1].settle({ ok: true, rows: ROWS_A });
    await expect(shown(dialog)).toHaveText(["BBB"]);
    await expect(close).toBeVisible();
  });

  test("repeated open/close cycles are deterministic: state resets once per opening, one request in total, focus always correct", async ({ page }) => {
    const { calls, dialog, trigger, box, open, arrived } = await begin(page);
    await open();
    await arrived(1);
    await calls[0].settle({ ok: true, rows: ROWS_A });
    for (let cycle = 1; cycle <= 5; cycle++) {
      await page.keyboard.type(`c${cycle}`);
      await expect(box).toHaveValue(`c${cycle}`);
      await page.keyboard.press("Escape");
      await expect(dialog).toHaveCount(0);
      await expect(trigger).toBeFocused();
      await open();
      await expect(box).toHaveValue("");                                 // reset exactly once per opening
      await expect(shown(dialog)).toHaveText(["AAA", "BBB", "CCC"]);
    }
    expect(calls.length).toBe(1);
  });

  test("closing and reopening within one animation frame still lands focus on the input: the pending 'return focus to the trigger' frame must be cancelled", async ({ page }) => {
    const { calls, box, open, arrived } = await begin(page);
    await open();
    await arrived(1);
    await calls[0].settle({ ok: true, rows: ROWS_A });
    await page.evaluate(() => new Promise<void>(resolve => {            // two separate tasks, both well inside one animation frame (a person cannot do this; assistive scripts can)
      document.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", bubbles: true }));
      setTimeout(() => { (document.querySelector('button[aria-label="Search stocks"]') as HTMLButtonElement).click(); resolve(); }, 0);
    }));
    await expect(box).toBeFocused();
    await frames(page);
    await frames(page);
    await expect(box).toBeFocused();                                      // and it stays on the input once the stale frame would have run
  });
});

test.describe("palette lifecycle: states, keyboard and announcements", () => {
  test("loading, no-match and success each render their own state", async ({ page }) => {
    const { calls, dialog, open, arrived } = await begin(page);
    await open();
    await arrived(1);
    await expect(dialog.getByText("Loading…")).toBeVisible();
    await expect(dialog.getByRole("alert")).toHaveCount(0);
    await calls[0].settle({ ok: true, rows: ROWS_A });
    await expect(dialog.getByText("Loading…")).toHaveCount(0);
    await expect(shown(dialog)).toHaveText(["AAA", "BBB", "CCC"]);
    await page.keyboard.type("nomatch");
    await expect(dialog.getByText("No matches for “nomatch”")).toBeVisible();
  });

  test("a failed load renders the error state, announced once, with a working Retry", async ({ page }) => {
    const { calls, dialog, open, arrived } = await begin(page);
    await open();
    await arrived(1);
    await calls[0].settle({ ok: false });
    await expect(dialog.getByRole("alert")).toContainText("Search data is unavailable");
    await expect(dialog.getByText("Loading…")).toHaveCount(0);
    await dialog.getByRole("button", { name: "Retry search" }).click();
    await arrived(2);
    await expect(dialog.getByText("Loading…")).toBeVisible();
    await calls[1].settle({ ok: true, rows: ROWS_A });
    await expect(dialog.getByRole("alert")).toHaveCount(0);
    await expect(shown(dialog)).toHaveText(["AAA", "BBB", "CCC"]);
  });

  test("keyboard: arrows move the highlight, Enter opens the highlighted stock, Escape closes and returns focus, Ctrl+K toggles", async ({ page }) => {
    const { calls, dialog, trigger, box, open, arrived } = await begin(page);
    // The hotkey listener exists only after hydration, which cannot be observed directly: press until the dialog is open (never toggling it back).
    await expect(async () => {
      if (!(await dialog.isVisible())) await page.keyboard.press("Control+k");
      await expect(dialog).toBeVisible({ timeout: 400 });
    }).toPass();
    await expect(box).toBeFocused();
    await arrived(1);
    await calls[0].settle({ ok: true, rows: ROWS_A });
    await page.keyboard.press("ArrowDown");
    await page.keyboard.press("ArrowDown");
    await page.keyboard.press("ArrowUp");
    await expect(dialog.locator("ul li button").nth(1)).toHaveClass(/bg-accent/);
    await page.keyboard.press("Escape");
    await expect(dialog).toHaveCount(0);
    await expect(trigger).toBeFocused();
    await open();
    await page.keyboard.press("ArrowDown");
    await page.keyboard.press("Enter");
    await page.waitForURL("**/stock/BBB");
    expect(calls.length).toBe(1);
  });

  test("ArrowDown pressed while the data is still loading leaves the first row highlighted once it arrives (not row -1), and Enter opens it", async ({ page }) => {
    const { calls, dialog, box, open, arrived } = await begin(page);
    await open();
    await arrived(1);
    await page.keyboard.press("ArrowDown");                              // nothing to move to yet: the highlight must not leave the first slot
    await page.keyboard.press("ArrowDown");
    await calls[0].settle({ ok: true, rows: ROWS_A });
    await expect(dialog.locator("ul li button").nth(0)).toHaveClass(/bg-accent/);   // the first row is highlighted, not "row -1"
    await expect(box).toBeFocused();
    await page.keyboard.press("Enter");
    await page.waitForURL("**/stock/AAA");
  });

  test("Escape closes the dialog from a result button too", async ({ page }) => {
    const { calls, dialog, trigger, open, arrived } = await begin(page);
    await open();
    await arrived(1);
    await calls[0].settle({ ok: true, rows: ROWS_A });
    await dialog.locator("ul li button").nth(1).focus();
    await page.keyboard.press("Escape");
    await expect(dialog).toHaveCount(0);
    await expect(trigger).toBeFocused();
  });

  test("Escape closes the dialog from any control inside it (not only from the input) and returns focus to the trigger", async ({ page }) => {
    const { calls, dialog, trigger, close, open, arrived } = await begin(page);
    await open();
    await arrived(1);
    await page.keyboard.press("Tab");                                    // focus is now on Close, not on the input
    await expect(close).toBeFocused();
    await page.keyboard.press("Escape");
    await expect(dialog).toHaveCount(0);
    await expect(trigger).toBeFocused();
    await calls[0].settle({ ok: true, rows: ROWS_A });                   // the late answer for a dialog that is gone moves nothing
    await expect(trigger).toBeFocused();
  });

  test("the focus trap wraps Tab and Shift+Tab inside the dialog while data loads and after it settles", async ({ page }) => {
    const { calls, dialog, box, close, open, arrived } = await begin(page);
    await open();
    await arrived(1);
    await page.keyboard.press("Shift+Tab");                              // first -> last (Close)
    await expect(close).toBeFocused();
    await page.keyboard.press("Tab");                                    // last -> first
    await expect(box).toBeFocused();
    await calls[0].settle({ ok: true, rows: ROWS_A });
    await page.keyboard.press("Shift+Tab");                              // from the input, backwards, wraps to the LAST control: the last result
    await expect(dialog.locator("ul li button").last()).toBeFocused();
    expect(await page.evaluate(() => !!document.activeElement?.closest("[role=dialog]"))).toBe(true);
  });

  test("screen readers: the dialog is modal and named, the failure is announced exactly once, and a stale success cannot retract or duplicate it", async ({ page }) => {
    const { calls, dialog, open, arrived } = await begin(page);
    await open();
    await expect(dialog).toHaveAttribute("aria-modal", "true");
    await arrived(1);
    await page.evaluate(() => {
      const w = window as unknown as { __alerts: number };
      w.__alerts = 0;
      new MutationObserver(records => {
        for (const record of records) for (const node of record.addedNodes) {
          if (node instanceof HTMLElement && (node.getAttribute("role") === "alert" || node.querySelector("[role=alert]"))) w.__alerts += 1;
        }
      }).observe(document.body, { childList: true, subtree: true });
    });
    await page.keyboard.press("Escape");
    await open();
    await arrived(2);
    await calls[1].settle({ ok: false });                                // the current request fails: announced
    await expect(dialog.getByRole("alert")).toHaveCount(1);
    await calls[0].settle({ ok: true, rows: ROWS_A });                   // a stale SUCCESS must not silently retract the current error (a call settles once)
    await frames(page);
    await expect(dialog.getByRole("alert")).toHaveCount(1);
    await expect(dialog.getByRole("alert")).toContainText("Search data is unavailable");
    await expect(shown(dialog)).toHaveCount(0);
    expect(await page.evaluate(() => (window as unknown as { __alerts: number }).__alerts)).toBe(1);
  });

  test("the dev server runs React Strict Mode, and one opening issues exactly one request (the genuine double-effect test is the Activity harness below)", async ({ page }) => {
    expect(readFileSync(join(process.cwd(), "next.config.js"), "utf8")).toMatch(/reactStrictMode:\s*true/);
    const { calls, open, arrived } = await begin(page);
    await open();
    await arrived(1);
    await frames(page);
    expect(calls.length).toBe(1);
    await page.keyboard.press("Escape");
    await page.keyboard.press("Control+k");                               // the other opening path
    await frames(page);
    expect(calls.length).toBe(2);                                         // reopen while pending is a deliberate new request (superseding), never two per opening
  });
});

  test.describe("palette lifecycle: Strict Mode and Activity (effects run twice for ONE opening, state preserved)", () => {
    async function harnessPage(page: Page) {
      const calls = await install(page);
      await page.goto("/palette-harness");
      const scope = page.getByTestId("harness");
      const trigger = scope.getByRole("button", { name: "Search stocks" });
      const dialog = scope.getByRole("dialog", { name: "Search stocks" });
      const box = dialog.getByRole("textbox", { name: "Search ticker or company" });
      const toggle = page.getByTestId("toggle-activity");           // the open palette's overlay covers the page, so the toggle is driven with a DOM click event
      return { calls, trigger, dialog, box, toggle, scope };
    }

    test("hiding and re-showing an OPEN palette re-runs its effects without a second request, without clearing the text, and focus returns to the input", async ({ page }) => {
      const { calls, trigger, dialog, box, toggle } = await harnessPage(page);
      await trigger.click();
      await expect(box).toBeFocused();
      await expect.poll(() => calls.length).toBe(1);
      await page.keyboard.type("al");
      await toggle.dispatchEvent("click");                                              // Hide: effect cleanups run
      await expect(dialog).toBeHidden();
      await toggle.dispatchEvent("click");                                              // Show: the open effect runs AGAIN with open === true
      await expect(dialog).toBeVisible();
      await expect(box).toBeFocused();
      await expect(box).toHaveValue("al");                               // text kept
      expect(calls.length).toBe(1);                                      // no duplicate request for the same opening
      await calls[0].settle({ ok: true, rows: ROWS_A });
      await expect(shown(dialog)).toHaveText(["AAA"]);                   // and the one request's answer still arrives and is applied
      await expect(box).toBeFocused();
    });

    test("an answer that arrives while the palette is hidden is applied, not lost", async ({ page }) => {
      const { calls, trigger, dialog, toggle } = await harnessPage(page);
      await trigger.click();
      await expect.poll(() => calls.length).toBe(1);
      await toggle.dispatchEvent("click");                                              // hidden: cleanups have run
      await calls[0].settle({ ok: true, rows: ROWS_A });                 // the response lands while hidden
      await toggle.dispatchEvent("click");
      await expect(dialog).toBeVisible();
      await expect(dialog.getByText("Loading…")).toHaveCount(0);         // not stuck loading
      await expect(shown(dialog)).toHaveText(["AAA", "BBB", "CCC"]);
      expect(calls.length).toBe(1);
    });

    test("a failure that arrives while hidden is shown as the real state once visible again", async ({ page }) => {
      const { calls, trigger, dialog, toggle } = await harnessPage(page);
      await trigger.click();
      await expect.poll(() => calls.length).toBe(1);
      await toggle.dispatchEvent("click");
      await calls[0].settle({ ok: false });
      await toggle.dispatchEvent("click");
      await expect(dialog.getByRole("alert")).toContainText("Search data is unavailable");
      expect(calls.length).toBe(1);
    });
  });
  });
}
