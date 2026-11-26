import { browserExecutable } from "./playwright.runtime";
import { defineConfig, devices } from "@playwright/test";

// P17 event-study UI against REAL backend-produced JSON served through route interception: states, failures, workflow, accessibility. (The live config runs the same UI on a real server.)
export default defineConfig({
  globalSetup: "./tests/v2-event-study-browser/setup.ts",
  testDir: "./tests/v2-event-study-browser", timeout: 60_000, workers: 1, retries: 0,
  use: { baseURL: "http://127.0.0.1:3113", ...devices["Desktop Chrome"], launchOptions: { executablePath: browserExecutable } },
  webServer: {
    command: "npm run dev -- --hostname 127.0.0.1 --port 3113", url: "http://127.0.0.1:3113", timeout: 120_000, reuseExistingServer: false,
    env: { NEXT_PUBLIC_BACKEND_URL: "http://127.0.0.1:3997", NEXT_PUBLIC_TR_V2_ENABLED: "1", NEXT_PUBLIC_TR_V2_FIXTURE_MODE: "1", NEXT_PUBLIC_TR_V2_LAB: "1", NEXT_PUBLIC_TR_V2_EVENT_STUDIES: "1", NEXT_PUBLIC_TR_V2_REPLAY: "1", NEXT_PUBLIC_TR_V2_RELATIONSHIPS: "1" },
  },
});
