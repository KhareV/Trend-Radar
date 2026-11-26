import { browserExecutable } from "./playwright.runtime";
import { defineConfig, devices } from "@playwright/test";
export default defineConfig({
  testDir: "./tests/v2-browser", timeout: 45_000, workers: 1, retries: 0,
  use: { baseURL: "http://127.0.0.1:3101", ...devices["Desktop Chrome"], launchOptions: { executablePath: browserExecutable } },
  webServer: {
    command: "npm run dev -- --hostname 127.0.0.1 --port 3101", url: "http://127.0.0.1:3101", timeout: 120_000, reuseExistingServer: false,
    env: { NEXT_PUBLIC_BACKEND_URL: "http://127.0.0.1:3999", NEXT_PUBLIC_TR_V2_ENABLED: "1", NEXT_PUBLIC_TR_V2_FIXTURE_MODE: "1", NEXT_PUBLIC_TR_V2_EVIDENCE: "1", NEXT_PUBLIC_TR_V2_CONTEXT: "1", NEXT_PUBLIC_TR_V2_RELATIONSHIPS: "1", TR_V2_PRIVATE_SNAPSHOT_ROOT: process.env.TR_P05_BROWSER_SNAPSHOT_ROOT ?? "" },
  },
});
