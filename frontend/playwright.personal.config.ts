import { defineConfig, devices } from "@playwright/test";
import { browserExecutable } from "./playwright.runtime";

// Personal workstation: the REAL launcher (`./trendradar`) is driven end to end in a disposable state directory on random loopback ports, in both interfaces
// (the v2 demo on invented data, and the legacy dashboard on the local snapshot). No route mocking. The desktop project runs everything; the phone project
// repeats only the tests tagged @phone (layout, egress and accessibility at 390 px).
const launch = { launchOptions: { executablePath: browserExecutable } };
export default defineConfig({
  testDir: "./tests/personal", testMatch: "workstation.spec.ts", timeout: 300_000, workers: 1, retries: 0, fullyParallel: false,
  projects: [
    { name: "desktop", use: { ...devices["Desktop Chrome"], viewport: { width: 1280, height: 900 }, ...launch } },
    { name: "phone", grep: /@phone/, use: { ...devices["Desktop Chrome"], viewport: { width: 390, height: 844 }, hasTouch: true, ...launch } },
  ],
});
