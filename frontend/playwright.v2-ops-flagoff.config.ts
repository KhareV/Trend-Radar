import { defineConfig, devices } from "@playwright/test";
import { browserExecutable } from "./playwright.runtime";

export default defineConfig({
  testDir: "./tests/v2-ops-browser", testMatch: "p20-ops-flagoff.spec.ts", timeout: 60_000, workers: 1,
  use: { baseURL: "http://127.0.0.1:3125", ...devices["Desktop Chrome"], launchOptions: { executablePath: browserExecutable } },
  webServer: { command: "npm run dev -- --hostname 127.0.0.1 --port 3125", url: "http://127.0.0.1:3125", timeout: 120_000, reuseExistingServer: false,
    env: { NEXT_PUBLIC_BACKEND_URL: "http://127.0.0.1:3997", NEXT_PUBLIC_TR_V2_ENABLED: "1", NEXT_PUBLIC_TR_V2_FIXTURE_MODE: "1", NEXT_PUBLIC_TR_V2_OPS: "0" } },
});
