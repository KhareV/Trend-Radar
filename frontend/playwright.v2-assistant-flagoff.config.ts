import "./playwright.runtime";
import { defineConfig } from "@playwright/test";

// Production assistant flag OFF, with an independently ENABLED disposable API.
export default defineConfig({
  testDir: "./tests/v2-assistant-flagoff", timeout: 90_000, workers: 1, retries: 0,
  use: { baseURL: "http://127.0.0.1:3120" },
  webServer: [
    { command: "../backend/.venv312/bin/python tests/v2-assistant-live/serve_assistant_fixture.py 3994", url: "http://127.0.0.1:3994/api/v2/assistant/capabilities", timeout: 240_000, reuseExistingServer: false,
      env: { PYTHONPATH: "../backend", PYTHONDONTWRITEBYTECODE: "1", AUTO_SCAN_ON_STARTUP: "false", DISABLE_SCHEDULER: "1", AI_ENABLED: "true", TR_ASSISTANT_FIXTURE_MODE: "1" } },
    { command: "npm run build && npx next start --hostname 127.0.0.1 --port 3120", url: "http://127.0.0.1:3120", timeout: 300_000, reuseExistingServer: false,
      env: { NEXT_PUBLIC_BACKEND_URL: "http://127.0.0.1:3994", NEXT_PUBLIC_TR_V2_ENABLED: "1", NEXT_PUBLIC_TR_V2_ASSISTANT: "" } },
  ],
});
