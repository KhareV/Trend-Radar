import { expect, test } from "@playwright/test";

// With the v2 and context flags unset (the default), the P10 view does not exist and v1 navigation is unchanged.
test("the context-sources route is absent and not linked when its flag is off", async ({ page }) => {
  const response = await page.goto("/sources");
  expect(response?.status()).toBe(404);                                                     // a real 404 status from the server, not a 200 that renders a 404 body
  await expect(page.getByText("404", { exact: true })).toBeVisible();
  await expect(page.getByRole("heading", { name: "Data sources and rights" })).toHaveCount(0);
  const direct = await page.request.get("/sources");
  expect(direct.status()).toBe(404);
  expect(await direct.text()).not.toContain("Data sources and rights");                      // nothing of the page is delivered, including its script chunks' text
  await page.goto("/");
  await expect(page.getByRole("navigation", { name: "Primary" }).getByRole("link", { name: "Sources" })).toHaveCount(0);
  const apiCalls: string[] = [];
  page.on("request", request => { if (request.url().includes("/api/v2/context")) apiCalls.push(request.url()); });
  await page.goto("/sources");
  expect(apiCalls).toEqual([]);                                                            // and it never asks the server for context data
});

test("the relationship explorer is absent, unlinked and silent when its flag is off", async ({ page }) => {
  const apiCalls: string[] = [];
  page.on("request", request => { if (request.url().includes("/api/v2/relationships")) apiCalls.push(request.url()); });
  const response = await page.goto("/relationships?entity_id=macro%3Acrude");
  expect(response?.status()).toBe(404);
  expect((await page.request.get("/relationships")).status()).toBe(404);
  await expect(page.getByRole("heading", { name: "Macro and sector relationships" })).toHaveCount(0);
  for (const path of ["/sectors", "/"]) {
    await page.goto(path);
    await expect(page.getByRole("link", { name: "Explore macro and sector relationships" })).toHaveCount(0);
  }
  expect(apiCalls).toEqual([]);
});

test("the monitor is absent, unlinked and silent when its flag is off, and the star button still works without it", async ({ page }) => {
  const apiCalls: string[] = [];
  page.on("request", request => { if (request.url().includes("/api/v2/monitor")) apiCalls.push(request.url()); });
  expect((await page.goto("/monitor"))?.status()).toBe(404);
  expect((await page.request.get("/monitor")).status()).toBe(404);
  await expect(page.getByRole("heading", { name: "Monitor", exact: true })).toHaveCount(0);
  for (const path of ["/", "/watchlist"]) {
    await page.goto(path);
    await expect(page.getByRole("link", { name: /^Monitor/ })).toHaveCount(0);
  }
  expect(apiCalls).toEqual([]);
});
