import { expect, test } from "@playwright/test";

const fixtureStatus = {
  status: "completed",
  is_running: false,
  has_data: true,
  is_stale: false,
  data_age_hours: 1,
  finished_at: "2026-10-30T10:00:00Z",
  tickers_scanned: 1,
};

test("scan status is read only at mobile and desktop widths", async ({ page }) => {
  let postCount = 0;
  page.on("request", (request) => {
    if (request.method() === "POST" && request.url().includes("/api/scan")) postCount += 1;
  });
  await page.route("**/api/scan/status", (route) =>
    route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(fixtureStatus) }),
  );
  await page.route("**/api/leaderboard**", (route) =>
    route.fulfill({ status: 200, contentType: "application/json", body: "[]" }),
  );
  await page.route("**/api/sectors", (route) =>
    route.fulfill({ status: 200, contentType: "application/json", body: "[]" }),
  );
  for (const width of [390, 1440]) {
    await page.setViewportSize({ width, height: 850 });
    await page.goto("/");
    const pill = page.locator("nav [role=status]");
    await expect(pill).toContainText("Legacy scan · 1h ago");
    await expect(pill).toHaveAttribute("aria-live", "polite");
    await expect(page.getByRole("button", { name: /trigger.*scan|refresh.*scan/i })).toHaveCount(0);
    await expect(page.getByText("No completed scan available")).toHaveCount(0);
  }
  expect(postCount).toBe(0);
});

test("503 and offline fallback never claim a scan started", async ({ page }) => {
  let postCount = 0;
  page.on("request", (request) => {
    if (request.method() === "POST" && request.url().includes("/api/scan")) postCount += 1;
  });
  await page.route("**/api/**", (route) =>
    route.fulfill({ status: 503, contentType: "application/json", body: '{"detail":{"code":"SCAN_DISABLED"}}' }),
  );
  await page.goto("/");
  const pill = page.locator("nav [role=status]");
  await expect(pill).toContainText(/Offline|Backend unreachable/);
  await expect(pill).not.toContainText("Scanning");
  expect(postCount).toBe(0);
});

test("unavailable backend and snapshot show an error, not empty data", async ({ page }) => {
  await page.route("**/api/**", (route) => route.abort());
  await page.route("**/data/**", (route) => route.fulfill({ status: 404, body: "" }));
  await page.goto("/");
  await expect(page.locator("nav [role=status]")).toContainText("Backend unreachable");
  await expect(
    page.locator('[role="alert"]').filter({ hasText: "Leaderboard data is unavailable" }),
  ).toHaveCount(1);
  await expect(page.getByText("No completed scan available")).toHaveCount(0);
});
