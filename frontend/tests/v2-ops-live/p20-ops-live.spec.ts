import { expect, test } from "@playwright/test";

test("real FastAPI health passes through the local Next boundary without browser capability", async ({ page, request }) => {
  const direct = await request.get("http://127.0.0.1:3998/api/v2/ops/health");
  expect(direct.status()).toBe(403);
  const proxied = await request.get("http://127.0.0.1:3122/api/v2/ops/health");
  const body = await proxied.text();
  expect(proxied.status(), body).toBe(200);
  expect(Object.keys(proxied.headers()).some(k => k.includes("middleware-request") || k.includes("ops-fixture") || k.includes("listener-proof"))).toBe(false);
  expect(body).not.toMatch(/fixture\.cap|TR_OPS_ROOT|workspace_root|\/tmp\//);
  for (const path of ["/%61pi/v2/ops/%ZZ", "/%2fapi/v2/ops/%ZZ", "/%5capi/v2/ops/%ZZ", "/%2e/api/v2/ops/%ZZ"]) {
    const refused = await request.get(`http://127.0.0.1:3122${path}`);
    expect(refused.status()).toBeGreaterThanOrEqual(400);
    expect(await refused.text()).not.toContain("Current local fixture health received");
    expect(Object.keys(refused.headers()).some(k => /ops-fixture|listener-proof|middleware-request/.test(k))).toBe(false);
  }
  const methods: string[] = [], headers: string[] = [];
  page.on("request", r => { if (r.url().includes("/api/v2/ops/health")) { methods.push(r.method()); headers.push(r.headers()["x-tr-ops-fixture"] || ""); } });
  await page.goto("/ops");
  await expect(page.getByTestId("ops-live")).toHaveText("Current local fixture health received.", { timeout: 60_000 });
  const provenance = page.getByRole("complementary", { name: "Data provenance" });
  await expect(provenance).toContainText("Market data: not used on this page");
  await expect(provenance).not.toContainText("v1 data");
  await expect(page.getByTestId("ops-source_rights")).toBeVisible();
  await expect(page.getByTestId("ops-backup")).toBeVisible();
  await expect(page.getByTestId("ops-assistant")).toBeVisible();
  expect(methods.length).toBeGreaterThanOrEqual(1); expect(methods.length).toBeLessThanOrEqual(2); // React Strict Mode replays the mount effect in dev.
  expect(methods.every(m => m === "GET")).toBe(true); expect(headers.every(h => h === "")).toBe(true);
  expect(await page.evaluate(() => [localStorage.length, sessionStorage.length, document.cookie])).toEqual([0, 0, ""]);
});
