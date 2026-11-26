import { defineConfig, devices } from "@playwright/test";
import { randomBytes } from "node:crypto";
import { mkdtempSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { browserExecutable } from "./playwright.runtime";

// P21 cross-product journeys: the real FastAPI app (accepted P01-P14 synthetic world with the assistant OFF, the P15 archive and an evaluated P16 experiment)
// behind the Next.js dev server, driven at the four release widths (plus a 320 px reflow-only project). No route mocking except the explicit outage journey.
const root = mkdtempSync(join(tmpdir(), "tr-p21-journeys-"));
const capability = process.env.TR_JOURNEY_CAPABILITY || randomBytes(32).toString("hex");    // a pre-started stack (TR_REUSE_SERVERS=1) shares its capability
const reuse = process.env.TR_REUSE_SERVERS === "1";
const widths = { "w320": { width: 320, height: 640 }, "w390": { width: 390, height: 844 }, "w768": { width: 768, height: 1024 }, "w1024": { width: 1024, height: 768 }, "w1440": { width: 1440, height: 900 } };
export default defineConfig({
  testDir: "./tests/v2-journeys-live", testMatch: "p21-journeys.spec.ts", timeout: 120_000, workers: 1, retries: 0,
  projects: Object.entries(widths).map(([name, viewport]) => ({ name, ...(name === "w320" ? { grep: /reflow/ } : {}), use: { ...devices["Desktop Chrome"], viewport, hasTouch: viewport.width < 768, launchOptions: { executablePath: browserExecutable } } })),
  use: { baseURL: "http://127.0.0.1:3130" },
  webServer: [
    { command: `../backend/.venv312/bin/python tests/v2-journeys-live/serve_journeys_fixture.py ${root} 3998`, url: "http://127.0.0.1:3998/health", timeout: 360_000, reuseExistingServer: reuse,
      env: { PYTHONPATH: "../backend", PYTHONDONTWRITEBYTECODE: "1", AUTO_SCAN_ON_STARTUP: "false", DISABLE_SCHEDULER: "1", TR_OPS_FIXTURE_MODE: "1", TR_OPS_FIXTURE_CAPABILITY: capability } },
    { command: "npm run dev -- --hostname 127.0.0.1 --port 3130", url: "http://127.0.0.1:3130/", timeout: 240_000, reuseExistingServer: reuse,
      env: { NEXT_PUBLIC_BACKEND_URL: "http://127.0.0.1:3998", NEXT_PUBLIC_TR_V2_ENABLED: "1", NEXT_PUBLIC_TR_V2_FIXTURE_MODE: "1", NEXT_PUBLIC_TR_V2_EVIDENCE: "1", NEXT_PUBLIC_TR_V2_CONTEXT: "1",
             NEXT_PUBLIC_TR_V2_KNOWLEDGE: "1", NEXT_PUBLIC_TR_V2_RESEARCH: "1", NEXT_PUBLIC_TR_V2_RELATIONSHIPS: "1", NEXT_PUBLIC_TR_V2_MONITOR: "1", NEXT_PUBLIC_TR_V2_REPLAY: "1",
             NEXT_PUBLIC_TR_V2_LAB: "1", NEXT_PUBLIC_TR_V2_OPS: "1", TR_OPS_FIXTURE_MODE: "1", TR_OPS_FIXTURE_CAPABILITY: capability } },
  ],
});
