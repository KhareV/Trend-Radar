import { browserExecutable } from "./playwright.runtime";
import { defineConfig, devices } from "@playwright/test";

// A PRODUCTION build with every v2 flag unset, served by `next start`. The disabled context route must be a real 404 for every spelling of the path
// and must deliver none of the page's text or script. (The dev-server configs cannot prove this: they compile on demand.)
export default defineConfig({
  testDir: "./tests/prod-flagoff", timeout: 60_000, workers: 1, retries: 0,
  use: { baseURL: "http://127.0.0.1:3102", ...devices["Desktop Chrome"], launchOptions: { executablePath: browserExecutable } },
  webServer: {
    command: "npm run build && npx next start --hostname 127.0.0.1 --port 3102", url: "http://127.0.0.1:3102", timeout: 300_000, reuseExistingServer: false,
    env: { NEXT_PUBLIC_BACKEND_URL: "http://127.0.0.1:3999", NEXT_PUBLIC_TR_V2_ENABLED: "", NEXT_PUBLIC_TR_V2_CONTEXT: "" },
  },
});
