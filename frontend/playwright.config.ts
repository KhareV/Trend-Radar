import { browserExecutable } from "./playwright.runtime";
import { defineConfig, devices } from "@playwright/test";

export default defineConfig({
  testDir: "./tests/browser",
  timeout: 45_000,
  retries: 0,
  use: {
    baseURL: "http://127.0.0.1:3100",
    ...devices["Desktop Chrome"],
    launchOptions: {
      executablePath: browserExecutable,
    },
  },
  webServer: {
    command: "npm run dev -- --hostname 127.0.0.1 --port 3100",
    url: "http://127.0.0.1:3100",
    timeout: 120_000,
    reuseExistingServer: false,
    env: { NEXT_PUBLIC_BACKEND_URL: "http://127.0.0.1:3999", NEXT_PUBLIC_TR_V2_PALETTE_HARNESS: "1" },
  },
});
