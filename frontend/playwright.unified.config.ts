import { defineConfig, devices } from "@playwright/test";
import { browserExecutable } from "./playwright.runtime";

// The unified product (the original application on verified v2 data), driven through the REAL launcher in a disposable state directory, at the four release widths.
// Each project starts its own stack from scratch, so the first-run publication path is exercised four times.
const launch = { launchOptions: { executablePath: browserExecutable } };
const widths = { w390: { width: 390, height: 844 }, w768: { width: 768, height: 1024 }, w1024: { width: 1024, height: 768 }, w1440: { width: 1440, height: 900 } };
export default defineConfig({
  testDir: "./tests/personal", testMatch: "unified.spec.ts", timeout: 300_000, workers: 1, retries: 0, fullyParallel: false,
  projects: Object.entries(widths).map(([name, viewport]) => ({ name, use: { ...devices["Desktop Chrome"], viewport, hasTouch: viewport.width < 768, ...launch } })),
});
