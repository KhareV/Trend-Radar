import { expect, test } from "@playwright/test";
import AxeBuilder from "@axe-core/playwright";
const row = (t: string, n: string) => ({ ticker: t, name: n, sector: null, industry: null, last_price: 100, pct_change_1d: -0.01, composite_score: 50, rs_rank: 70 });
for (const w of [390, 768, 1024, 1440]) test(`axe+layout ${w}`, async ({ page }) => {
  await page.setViewportSize({ width: w, height: 850 });
  await page.route((u: URL) => u.pathname === "/api/leaderboard" && u.searchParams.get("limit") === "500", (r: any) => r.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify([row("AAA","Alpha"), row("BBB","Beta")]) }));
  await page.route((u: URL) => u.pathname.startsWith("/api/") && u.searchParams.get("limit") !== "500", (r: any) => r.fulfill({ status: 503, body: "{}" }));
  await page.route("**/data/**", (r: any) => r.fulfill({ status: 404, body: "" }));
  await page.goto("/docs");
  await page.getByRole("button", { name: "Search stocks" }).click();
  const dialog = page.getByRole("dialog", { name: "Search stocks" });
  await expect(dialog.locator("ul li button")).toHaveCount(2);
  const box = await dialog.boundingBox();
  const vis = await page.evaluate(() => ({ sw: document.documentElement.scrollWidth, iw: innerWidth, covered: document.elementFromPoint(innerWidth - 4, 400)?.tagName }));
  const res = await new AxeBuilder({ page }).include('[role=dialog]').analyze();
  console.log("W", w, JSON.stringify(box), JSON.stringify(vis), JSON.stringify(res.violations.map(v => v.id + ":" + v.impact + ":" + v.nodes.map(n=>n.target.join(' ')+' '+(n.any[0]?.message??'')).join('|'))));
  if (w === 390 || w === 1440) await page.screenshot({ path: `../shot-${w}.png` });
});
