import { browserExecutable } from "./playwright.runtime";
import { defineConfig, devices } from "@playwright/test";

// LIVE full stack for P17: the real FastAPI app on a disposable synthetic archive and an EMPTY experiment registry behind the Next.js dev server. No route mocking anywhere.
export default defineConfig({
  expect: { timeout: 60000 },
  testDir: "./tests/v2-event-study-live", timeout: 240_000, workers: 1, retries: 0,
  use: { baseURL: "http://127.0.0.1:3114", ...devices["Desktop Chrome"], launchOptions: { executablePath: browserExecutable } },
  webServer: [
    { command: "../backend/.venv312/bin/python tests/v2/serve_event_study_fixture.py 3994", url: "http://127.0.0.1:3994/api/v2/event-studies/capabilities", timeout: 180_000, reuseExistingServer: false,
      env: { PYTHONPATH: "../backend", PYTHONDONTWRITEBYTECODE: "1", AUTO_SCAN_ON_STARTUP: "false", DISABLE_SCHEDULER: "1" } },
    { command: "npm run dev -- --hostname 127.0.0.1 --port 3114", url: "http://127.0.0.1:3114", timeout: 120_000, reuseExistingServer: false,
      env: { NEXT_PUBLIC_BACKEND_URL: "http://127.0.0.1:3994", NEXT_PUBLIC_TR_V2_ENABLED: "1", NEXT_PUBLIC_TR_V2_FIXTURE_MODE: "1", NEXT_PUBLIC_TR_V2_LAB: "1", NEXT_PUBLIC_TR_V2_EVENT_STUDIES: "1", NEXT_PUBLIC_TR_V2_REPLAY: "1", NEXT_PUBLIC_TR_V2_RELATIONSHIPS: "1" } },
  ],
});
