import { execFileSync } from "node:child_process";
import { existsSync, mkdirSync, readdirSync, statSync } from "node:fs";
import { tmpdir } from "node:os";
import { join, resolve } from "node:path";
/** One backend-built capture (about five minutes the first time) is cached across runs and rebuilt only when the candidate engine, its world or the capture script is newer than the cache. */
const CACHE = join(tmpdir(), "tr-p18-fixture-cache-v1");
const sources = (): string[] => [resolve("../backend/app"), resolve("../backend/tests/p18_world.py"), resolve("tests/v2-candidates-browser/build_candidate_fixtures.py")];
function newest(path: string): number {
  const s = statSync(path); if (!s.isDirectory()) return s.mtimeMs;
  return Math.max(0, ...readdirSync(path).filter(f => f.endsWith(".py") || statSync(join(path, f)).isDirectory()).map(f => newest(join(path, f))));
}
export function ensureFixtures(): string {
  const file = join(CACHE, "p18.json");
  if (existsSync(file) && process.env.TR_P18_REUSE_FIXTURES === "1") return file;      // iteration aid only: skips the staleness check
  if (existsSync(file) && statSync(file).mtimeMs >= Math.max(...sources().map(newest))) return file;
  mkdirSync(CACHE, { recursive: true });
  execFileSync("../backend/.venv312/bin/python", ["tests/v2-candidates-browser/build_candidate_fixtures.py", CACHE], { env: { ...process.env, PYTHONPATH: "../backend", AUTO_SCAN_ON_STARTUP: "false", DISABLE_SCHEDULER: "1", PYTHONDONTWRITEBYTECODE: "1" }, stdio: "pipe", timeout: 900_000 });
  return file;
}
