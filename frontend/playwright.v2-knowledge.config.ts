import { browserExecutable } from "./playwright.runtime";
import { defineConfig, devices } from "@playwright/test";

// Same fixture-mode build as the other v2 browser config, plus the knowledge panel flag. Kept separate so the main config proves the panel is absent without it.
export default defineConfig({
  testDir: "./tests/v2-knowledge-browser", timeout: 45_000, workers: 1, retries: 0,
  use: { baseURL: "http://127.0.0.1:3103", ...devices["Desktop Chrome"], launchOptions: { executablePath: browserExecutable } },
  webServer: {
    command: "npm run dev -- --hostname 127.0.0.1 --port 3103", url: "http://127.0.0.1:3103", timeout: 120_000, reuseExistingServer: false,
    env: { NEXT_PUBLIC_BACKEND_URL: "http://127.0.0.1:3999", NEXT_PUBLIC_TR_V2_ENABLED: "1", NEXT_PUBLIC_TR_V2_FIXTURE_MODE: "1", NEXT_PUBLIC_TR_V2_CONTEXT: "1", NEXT_PUBLIC_TR_V2_KNOWLEDGE: "1" },
  },
});
