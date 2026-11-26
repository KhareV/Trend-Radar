/** Test-only loopback fixture setup. No credential is exported to browser code. */
import { existsSync } from "node:fs";
import { randomBytes } from "node:crypto";

process.env.TR_OPS_FIXTURE_MODE = "1";
process.env.TR_OPS_FIXTURE_CAPABILITY ||= randomBytes(32).toString("hex");
process.env.NEXT_TELEMETRY_DISABLED = "1";
const macChrome = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome";
export const browserExecutable = process.env.TR_BROWSER_EXECUTABLE || (existsSync(macChrome) ? macChrome : undefined);
