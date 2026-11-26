import { browserExecutable } from "./playwright.runtime";
import { defineConfig, devices } from "@playwright/test";

// P18 candidate-model UI against REAL backend-produced JSON served through route interception: states, failures, workflow, accessibility. (The live config runs the same UI on a real server.)
export default defineConfig({
  globalSetup: "./tests/v2-candidates-browser/setup.ts",
  testDir: "./tests/v2-candidates-browser", timeout: 90_000, workers: 1, retries: 0,
  use: { baseURL: "http://127.0.0.1:3115", ...devices["Desktop Chrome"], launchOptions: { executablePath: browserExecutable } },
  webServer: {
    command: "npm run dev -- --hostname 127.0.0.1 --port 3115", url: "http://127.0.0.1:3115", timeout: 120_000, reuseExistingServer: false,
    env: { NEXT_PUBLIC_BACKEND_URL: "http://127.0.0.1:3996", NEXT_PUBLIC_TR_V2_ENABLED: "1", NEXT_PUBLIC_TR_V2_FIXTURE_MODE: "1", NEXT_PUBLIC_TR_V2_LAB: "1", NEXT_PUBLIC_TR_V2_EVENT_STUDIES: "1", NEXT_PUBLIC_TR_V2_REPLAY: "1", NEXT_PUBLIC_TR_V2_RELATIONSHIPS: "1", NEXT_PUBLIC_TR_V2_CANDIDATES: "1" },
  },
});
