import { browserExecutable } from "./playwright.runtime";
import { defineConfig, devices } from "@playwright/test";

// Monitor UI against REAL backend-produced JSON served through route interception: local-store behaviour, states and failures. (The live config runs the same UI on a real server.)
export default defineConfig({
  testDir: "./tests/v2-monitor-browser", timeout: 45_000, workers: 1, retries: 0,
  use: { baseURL: "http://127.0.0.1:3107", ...devices["Desktop Chrome"], launchOptions: { executablePath: browserExecutable } },
  webServer: {
    command: "npm run dev -- --hostname 127.0.0.1 --port 3107", url: "http://127.0.0.1:3107", timeout: 120_000, reuseExistingServer: false,
    env: { NEXT_PUBLIC_BACKEND_URL: "http://127.0.0.1:3999", NEXT_PUBLIC_TR_V2_ENABLED: "1", NEXT_PUBLIC_TR_V2_FIXTURE_MODE: "1", NEXT_PUBLIC_TR_V2_MONITOR: "1", NEXT_PUBLIC_TR_V2_RELATIONSHIPS: "1" },
  },
});
