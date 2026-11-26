import { execFileSync } from "node:child_process";
import { mkdtempSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
/** One API capture per browser run, shared read-only by replacement workers. */
export default async function setup() {
  const root = mkdtempSync(join(tmpdir(), "tr-p17-browser-"));
  try {
    execFileSync("../backend/.venv312/bin/python", ["tests/v2/build_event_study_fixture.py", root], { env: { ...process.env, PYTHONPATH: "../backend", AUTO_SCAN_ON_STARTUP: "false", DISABLE_SCHEDULER: "1", PYTHONDONTWRITEBYTECODE: "1" }, stdio: "pipe" });
    process.env.TR_P17_BROWSER_FIXTURE = join(root, "p17.json");
    return () => rmSync(root, { recursive: true, force: true });
  } catch (e) { rmSync(root, { recursive: true, force: true }); throw e; }
}
