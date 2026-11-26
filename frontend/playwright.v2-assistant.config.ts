import { browserExecutable } from "./playwright.runtime";
import { defineConfig, devices } from "@playwright/test";

// P19 Ask TrendRadar UI against REAL backend-produced JSON (captured through the accepted services) served through route interception: states, failures, races, workflow, accessibility.
// (playwright.v2-assistant-live.config.ts runs the same UI against the real FastAPI app with NO interception.) Unique ports: frontend 3117; nothing listens on 3994 here, so an un-mocked call fails loudly.
export default defineConfig({
  globalSetup: "./tests/v2-assistant-browser/setup.ts",
  testDir: "./tests/v2-assistant-browser", timeout: 90_000, workers: 1, retries: 0,
  use: { baseURL: "http://127.0.0.1:3117", ...devices["Desktop Chrome"], launchOptions: { executablePath: browserExecutable } },
  webServer: {
    command: "npm run dev -- --hostname 127.0.0.1 --port 3117", url: "http://127.0.0.1:3117", timeout: 120_000, reuseExistingServer: false,
    env: { NEXT_PUBLIC_BACKEND_URL: "http://127.0.0.1:3994", NEXT_PUBLIC_TR_V2_ENABLED: "1", NEXT_PUBLIC_TR_V2_FIXTURE_MODE: "1", NEXT_PUBLIC_TR_V2_ASSISTANT: "1" },
  },
});
