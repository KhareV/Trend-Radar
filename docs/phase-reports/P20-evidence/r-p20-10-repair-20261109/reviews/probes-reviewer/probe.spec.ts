import { expect, test } from "@playwright/test";
const row = (t: string, n: string) => ({ ticker: t, name: n, sector: null, industry: null, last_price: 100, pct_change_1d: 0.01, composite_score: 50, rs_rank: 70 });
async function setup(page: any) {
  let release!: (ok: boolean) => void;
  const gate = new Promise<boolean>(r => { release = r; });
  await page.route((u: URL) => u.pathname.startsWith("/api/"), (r: any) => r.fulfill({ status: 503, body: "{}" }));
  await page.route("**/data/**", (r: any) => r.fulfill({ status: 404, body: "" }));
  await page.route((u: URL) => u.pathname === "/api/leaderboard" && u.searchParams.get("limit") === "500", async (r: any) => {
    const ok = await gate;
    await r.fulfill(ok ? { status: 200, contentType: "application/json", body: JSON.stringify([row("AAA","Alpha"), row("BBB","Beta")]) } : { status: 503, body: "{}" });
  });
  await page.goto("/docs");
  return release;
}
test("P1 arrow during loading leaves nothing highlighted", async ({ page }) => {
  const release = await setup(page);
  await page.getByRole("button", { name: "Search stocks" }).click();
  const dialog = page.getByRole("dialog", { name: "Search stocks" });
  await expect(dialog.getByRole("textbox")).toBeFocused();
  await page.keyboard.press("ArrowDown");
  release(true);
  await expect(dialog.locator("ul li button")).toHaveCount(2);
  await page.evaluate(() => new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r))));
  const classes = await dialog.locator("ul li button").evaluateAll(els => els.map(e => e.className.includes("bg-accent/10")));
  console.log("HIGHLIGHT_FLAGS", JSON.stringify(classes));
  await page.keyboard.press("Enter");
  await page.waitForTimeout(800);
  console.log("URL_AFTER_ENTER", page.url());
});
test("P2 ctrl+k close focus", async ({ page }) => {
  const release = await setup(page); release(true);
  const dialog = page.getByRole("dialog", { name: "Search stocks" });
  await expect(async () => { if (!(await dialog.isVisible())) await page.keyboard.press("Control+k"); await expect(dialog).toBeVisible({ timeout: 400 }); }).toPass();
  await expect(dialog.getByRole("textbox")).toBeFocused();
  await page.keyboard.press("Control+k");
  await expect(dialog).toHaveCount(0);
  await page.evaluate(() => new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r))));
  console.log("CTRLK_CLOSE_ACTIVE", await page.evaluate(() => document.activeElement?.tagName + ":" + (document.activeElement?.getAttribute("aria-label") ?? "")));
});
test("P3 overlay click close focus + click-in-dialog then Tab escapes trap", async ({ page }) => {
  const release = await setup(page); release(true);
  await page.getByRole("button", { name: "Search stocks" }).click();
  const dialog = page.getByRole("dialog", { name: "Search stocks" });
  await expect(dialog.getByRole("textbox")).toBeFocused();
  await dialog.locator("ul").click({ position: { x: 2, y: 2 } });
  await page.keyboard.press("Tab");
  console.log("TAB_AFTER_LIST_CLICK_ACTIVE", await page.evaluate(() => document.activeElement?.tagName + ":" + (document.activeElement?.getAttribute("aria-label") ?? "") + " inDialog=" + !!document.activeElement?.closest("[role=dialog]")));
  console.log('RECTS', await page.evaluate(() => { const o = document.querySelector('[role=presentation].fixed') as HTMLElement; const r=o.getBoundingClientRect(); let a:HTMLElement|null=o.parentElement; const anc:string[]=[]; while(a){const cs=getComputedStyle(a); if(cs.backdropFilter!=='none'||cs.transform!=='none'||cs.filter!=='none'||cs.contain!=='none') anc.push(a.tagName+'.'+a.className.slice(0,50)+' bf='+cs.backdropFilter+' tf='+cs.transform+' ct='+cs.contain); a=a.parentElement;} return JSON.stringify({x:r.x,y:r.y,w:r.width,h:r.height,anc}); }));
  console.log('ELEM', await page.evaluate(() => { const e = document.elementFromPoint(1270,300) as HTMLElement; return e.tagName+'|'+e.getAttribute('role')+'|'+e.className.slice(0,60); }));
  await page.mouse.click(1270, 300);
  await expect(dialog).toHaveCount(0);
  await page.evaluate(() => new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r))));
  console.log("OVERLAY_CLOSE_ACTIVE", await page.evaluate(() => document.activeElement?.getAttribute("aria-label")));
});
