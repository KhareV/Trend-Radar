import { browserExecutable } from "./playwright.runtime";
import { defineConfig, devices } from "@playwright/test";
export default defineConfig({
  testDir: ".",
  timeout: 45_000, retries: 0,
  use: { baseURL: "http://127.0.0.1:3100", ...devices["Desktop Chrome"], launchOptions: { executablePath: browserExecutable } },
  webServer: { command: "npm run dev -- --hostname 127.0.0.1 --port 3100", cwd: "/Users/Home/Downloads/trendradar-milestone-1/Trend-Radar/frontend", url: "http://127.0.0.1:3100", timeout: 120_000, reuseExistingServer: false, env: { NEXT_PUBLIC_BACKEND_URL: "http://127.0.0.1:3999", AUTO_SCAN_ON_STARTUP: "false", DISABLE_SCHEDULER: "1" } },
});
