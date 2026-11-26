import { browserExecutable } from "./playwright.runtime";
import { defineConfig, devices } from "@playwright/test";

// LIVE full stack for P19: the real FastAPI app on the backend's own disposable synthetic world behind the Next.js dev server. No route mocking anywhere.
// Unique ports: backend 3994, frontend 3118. Startup scans and the scheduler are off; the only model is the in-process deterministic mock; no provider key exists.
export default defineConfig({
  expect: { timeout: 30_000 },
  testDir: "./tests/v2-assistant-live", timeout: 240_000, workers: 1, retries: 0,
  use: { baseURL: "http://127.0.0.1:3118", ...devices["Desktop Chrome"], launchOptions: { executablePath: browserExecutable } },
  webServer: [
    { command: "../backend/.venv312/bin/python tests/v2-assistant-live/serve_assistant_fixture.py 3994", url: "http://127.0.0.1:3994/api/v2/assistant/capabilities", timeout: 240_000, reuseExistingServer: false,
      env: { PYTHONPATH: "../backend", PYTHONDONTWRITEBYTECODE: "1", AUTO_SCAN_ON_STARTUP: "false", DISABLE_SCHEDULER: "1", AI_ENABLED: "true", TR_ASSISTANT_FIXTURE_MODE: "1" } },
    { command: "npm run dev -- --hostname 127.0.0.1 --port 3118", url: "http://127.0.0.1:3118", timeout: 120_000, reuseExistingServer: false,
      env: { NEXT_PUBLIC_BACKEND_URL: "http://127.0.0.1:3994", NEXT_PUBLIC_TR_V2_ENABLED: "1", NEXT_PUBLIC_TR_V2_FIXTURE_MODE: "1", NEXT_PUBLIC_TR_V2_ASSISTANT: "1" } },
  ],
});
