import { browserExecutable } from "./playwright.runtime";
import { defineConfig, devices } from "@playwright/test";
export default defineConfig({
  testDir: "./tests/v2-relationships-browser", timeout: 45_000, workers: 1, retries: 0,
  use: { baseURL: "http://127.0.0.1:3105", ...devices["Desktop Chrome"], launchOptions: { executablePath: browserExecutable } },
  webServer: { command: "npm run dev -- --hostname 127.0.0.1 --port 3105", url: "http://127.0.0.1:3105", timeout: 120_000, reuseExistingServer: false,
    env: { NEXT_PUBLIC_BACKEND_URL: "http://127.0.0.1:3999", NEXT_PUBLIC_TR_V2_ENABLED: "1", NEXT_PUBLIC_TR_V2_FIXTURE_MODE: "1", NEXT_PUBLIC_TR_V2_EVIDENCE: "1", NEXT_PUBLIC_TR_V2_RESEARCH: "1", NEXT_PUBLIC_TR_V2_RELATIONSHIPS: "1", AUTO_SCAN_ON_STARTUP: "false", DISABLE_SCHEDULER: "1" },
  },
});
