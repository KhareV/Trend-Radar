import { browserExecutable } from "./playwright.runtime";
import { defineConfig, devices } from "@playwright/test";

// LIVE full stack for P14: the real FastAPI app on a disposable synthetic world behind the Next.js dev server. No route mocking anywhere.
export default defineConfig({
  testDir: "./tests/v2-monitor-live", timeout: 90_000, workers: 1, retries: 0,
  use: { baseURL: "http://127.0.0.1:3108", ...devices["Desktop Chrome"], launchOptions: { executablePath: browserExecutable } },
  webServer: [
    { command: "../backend/.venv312/bin/python tests/v2/serve_monitor_fixture.py 3997", url: "http://127.0.0.1:3997/api/v2/monitor/capabilities", timeout: 180_000, reuseExistingServer: false,
      env: { PYTHONPATH: "../backend", PYTHONDONTWRITEBYTECODE: "1", AUTO_SCAN_ON_STARTUP: "false", DISABLE_SCHEDULER: "1" } },
    { command: "npm run dev -- --hostname 127.0.0.1 --port 3108", url: "http://127.0.0.1:3108", timeout: 120_000, reuseExistingServer: false,
      env: { NEXT_PUBLIC_BACKEND_URL: "http://127.0.0.1:3997", NEXT_PUBLIC_TR_V2_ENABLED: "1", NEXT_PUBLIC_TR_V2_FIXTURE_MODE: "1", NEXT_PUBLIC_TR_V2_MONITOR: "1", NEXT_PUBLIC_TR_V2_RELATIONSHIPS: "1" } },
  ],
});
