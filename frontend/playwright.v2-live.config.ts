import { browserExecutable } from "./playwright.runtime";
import { defineConfig, devices } from "@playwright/test";

// LIVE full stack: the real FastAPI app (seeded with the synthetic P13 fixture in a disposable store) behind the Next.js dev server. No route mocking.
export default defineConfig({
  testDir: "./tests/v2-live-browser", timeout: 60_000, workers: 1, retries: 0,
  use: { baseURL: "http://127.0.0.1:3106", ...devices["Desktop Chrome"], launchOptions: { executablePath: browserExecutable } },
  webServer: [
    { command: "../backend/.venv312/bin/python tests/v2/serve_relationship_fixture.py 3998", url: "http://127.0.0.1:3998/api/v2/relationships/capabilities", timeout: 120_000, reuseExistingServer: false,
      env: { PYTHONPATH: "../backend", PYTHONDONTWRITEBYTECODE: "1", AUTO_SCAN_ON_STARTUP: "false", DISABLE_SCHEDULER: "1" } },
    { command: "npm run dev -- --hostname 127.0.0.1 --port 3106", url: "http://127.0.0.1:3106", timeout: 120_000, reuseExistingServer: false,
      env: { NEXT_PUBLIC_BACKEND_URL: "http://127.0.0.1:3998", NEXT_PUBLIC_TR_V2_ENABLED: "1", NEXT_PUBLIC_TR_V2_FIXTURE_MODE: "1", NEXT_PUBLIC_TR_V2_RELATIONSHIPS: "1" } },
  ],
});
