import { browserExecutable } from "./playwright.runtime";
import { defineConfig, devices } from "@playwright/test";

// LIVE full stack for P18: the real FastAPI app on a disposable synthetic archive (with saved production generations), an EMPTY candidate registry and an EMPTY model-operations log behind the Next.js dev server.
// No route mocking anywhere. Building the world and running the lifecycle takes several minutes, so every timeout is generous.
export default defineConfig({
  expect: { timeout: 120_000 },
  testDir: "./tests/v2-candidates-live", timeout: 1_200_000, workers: 1, retries: 0,
  use: { baseURL: "http://127.0.0.1:3116", ...devices["Desktop Chrome"], launchOptions: { executablePath: browserExecutable } },
  webServer: [
    { command: "../backend/.venv312/bin/python tests/v2-candidates-live/serve_candidates_fixture.py 3995", url: "http://127.0.0.1:3995/api/v2/candidates/capabilities", timeout: 600_000, reuseExistingServer: false,
      env: { PYTHONPATH: "../backend", PYTHONDONTWRITEBYTECODE: "1", AUTO_SCAN_ON_STARTUP: "false", DISABLE_SCHEDULER: "1" } },
    { command: "npm run dev -- --hostname 127.0.0.1 --port 3116", url: "http://127.0.0.1:3116", timeout: 120_000, reuseExistingServer: false,
      env: { NEXT_PUBLIC_BACKEND_URL: "http://127.0.0.1:3995", NEXT_PUBLIC_TR_V2_ENABLED: "1", NEXT_PUBLIC_TR_V2_FIXTURE_MODE: "1", NEXT_PUBLIC_TR_V2_LAB: "1", NEXT_PUBLIC_TR_V2_EVENT_STUDIES: "1", NEXT_PUBLIC_TR_V2_REPLAY: "1", NEXT_PUBLIC_TR_V2_RELATIONSHIPS: "1", NEXT_PUBLIC_TR_V2_CANDIDATES: "1" } },
  ],
});
