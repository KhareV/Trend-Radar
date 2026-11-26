import { defineConfig, devices } from "@playwright/test";
import { randomBytes } from "node:crypto";
import { mkdtempSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { browserExecutable } from "./playwright.runtime";

const root = mkdtempSync(join(tmpdir(), "tr-p20-ops-live-"));
const capability = randomBytes(32).toString("hex");
export default defineConfig({
  testDir: "./tests/v2-ops-live", testMatch: "p20-ops-live.spec.ts", timeout: 120_000, workers: 1, retries: 0,
  use: { baseURL: "http://127.0.0.1:3122", ...devices["Desktop Chrome"], launchOptions: { executablePath: browserExecutable } },
  webServer: [
    { command: `../backend/.venv312/bin/python tests/v2-ops-live/serve_ops_fixture.py ${root} 3998`, url: "http://127.0.0.1:3998/health", timeout: 240_000, reuseExistingServer: false,
      env: { PYTHONPATH: "../backend", PYTHONDONTWRITEBYTECODE: "1", AUTO_SCAN_ON_STARTUP: "false", DISABLE_SCHEDULER: "1", TR_OPS_FIXTURE_MODE: "1", TR_OPS_FIXTURE_CAPABILITY: capability } },
    { command: "npm run dev -- --hostname 127.0.0.1 --port 3122", url: "http://127.0.0.1:3122/ops", timeout: 180_000, reuseExistingServer: false,
      env: { NEXT_PUBLIC_BACKEND_URL: "http://127.0.0.1:3998", NEXT_PUBLIC_TR_V2_ENABLED: "1", NEXT_PUBLIC_TR_V2_FIXTURE_MODE: "1", NEXT_PUBLIC_TR_V2_OPS: "1", TR_OPS_FIXTURE_MODE: "1", TR_OPS_FIXTURE_CAPABILITY: capability } },
  ],
});
