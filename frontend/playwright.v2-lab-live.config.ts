import { browserExecutable } from "./playwright.runtime";
import { defineConfig, devices } from "@playwright/test";

// LIVE full stack for P16: the real FastAPI app on a disposable synthetic archive and an EMPTY experiment registry behind the Next.js dev server. No route mocking anywhere.
export default defineConfig({
  testDir: "./tests/v2-lab-live", timeout: 240_000, workers: 1, retries: 0,
  use: { baseURL: "http://127.0.0.1:3112", ...devices["Desktop Chrome"], launchOptions: { executablePath: browserExecutable } },
  webServer: [
    { command: "../backend/.venv312/bin/python tests/v2/serve_lab_fixture.py 3995", url: "http://127.0.0.1:3995/api/v2/research/capabilities", timeout: 180_000, reuseExistingServer: false,
      env: { PYTHONPATH: "../backend", PYTHONDONTWRITEBYTECODE: "1", AUTO_SCAN_ON_STARTUP: "false", DISABLE_SCHEDULER: "1" } },
    { command: "npm run dev -- --hostname 127.0.0.1 --port 3112", url: "http://127.0.0.1:3112", timeout: 120_000, reuseExistingServer: false,
      env: { NEXT_PUBLIC_BACKEND_URL: "http://127.0.0.1:3995", NEXT_PUBLIC_TR_V2_ENABLED: "1", NEXT_PUBLIC_TR_V2_FIXTURE_MODE: "1", NEXT_PUBLIC_TR_V2_LAB: "1" } },
  ],
});
