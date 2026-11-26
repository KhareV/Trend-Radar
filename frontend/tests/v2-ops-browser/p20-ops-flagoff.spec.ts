import { expect, test } from "@playwright/test";

test("disabled ops has no page or backend-capable API", async ({ page, request }) => {
  const requests: string[] = [];
  page.on("request", r => { if (r.url().includes("3997")) requests.push(r.url()); });
  const pageResponse = await page.goto("/ops");
  expect(pageResponse?.status()).toBe(404);
  const api = await request.get("/api/v2/ops/health");
  expect(api.status()).toBe(403);
  expect(await api.json()).toEqual({ detail: { schema_version: "P20_V1", code: "OPS_DISABLED" } });
  expect(requests).toEqual([]);
});
