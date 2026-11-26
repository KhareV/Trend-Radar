import { execFileSync } from "node:child_process";
import { existsSync, mkdirSync, mkdtempSync, readdirSync, renameSync, rmSync, statSync } from "node:fs";
import { tmpdir } from "node:os";
import { join, resolve } from "node:path";
/** One backend-built capture (about 20 s) is cached across runs and rebuilt only when the assistant backend, its world or the capture script is newer than the cache.
 *  The capture runs the REAL FastAPI app in-process over the backend's own synthetic world; no socket, provider, scan or scheduler. */
const CACHE = join(tmpdir(), "tr-p19-fixture-cache-v1");
const sources = (): string[] => [resolve("../backend/app"), resolve("../backend/tests/p19_world.py"), resolve("tests/v2-assistant-browser/build_assistant_fixtures.py")];
function newest(path: string): number {
  const s = statSync(path); if (!s.isDirectory()) return s.mtimeMs;
  return Math.max(0, ...readdirSync(path).filter(f => statSync(join(path, f)).isDirectory() || f.endsWith(".py")).map(f => newest(join(path, f))));
}
export function ensureFixtures(): string {
  const file = join(CACHE, "p19.json");
  if (existsSync(file) && statSync(file).mtimeMs >= Math.max(...sources().map(newest))) return file;
  mkdirSync(CACHE, { recursive: true });
  const capture = mkdtempSync(join(CACHE, "capture-"));
  try {
    execFileSync("../backend/.venv312/bin/python", ["tests/v2-assistant-browser/build_assistant_fixtures.py", capture], { env: { ...process.env, PYTHONPATH: "../backend", AUTO_SCAN_ON_STARTUP: "false", DISABLE_SCHEDULER: "1", PYTHONDONTWRITEBYTECODE: "1" }, stdio: "inherit", timeout: 600_000 });
    renameSync(join(capture, "p19.json"), file); // complete JSON replaces complete JSON; concurrent captures never share SQLite files
  } finally { rmSync(capture, { recursive: true, force: true }); }
  return file;
}
