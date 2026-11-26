import { readFile, realpath, stat } from "node:fs/promises";
import path from "node:path";

/**
 * Serves the legacy static snapshot (`/data/*`) from a directory the OWNER chose, only when the build enabled the guard (next.config.js rewrites `/data/:path*`
 * here when TR_LEGACY_DATA_GUARD=1). TR_LEGACY_DATA decides the source at run time:
 *   unset   → <frontend>/public/data (exactly what the static file server served before)
 *   "off"   → nothing: every request is a 404, so no legacy market data is shown
 *   /abs/dir → that directory (for example a private copy outside the repository)
 * Only plain `.json` files inside the chosen directory are served; ".." segments, odd characters, symlinks that leave the directory and oversized files are 404.
 */
export const dynamic = "force-dynamic";

const NAME = /^[A-Za-z0-9_.-]{1,128}$/;
const MAX_BYTES = 32 * 1024 * 1024;
const notFound = () => new Response(null, { status: 404, headers: { "cache-control": "no-store", "x-content-type-options": "nosniff" } });

export async function GET(_request: Request, context: { params: Promise<{ path: string[] }> }) {
  const parts = (await context.params).path ?? [];
  const configured = process.env.TR_LEGACY_DATA;
  if (configured === "off") return notFound();
  const base = configured ? configured : path.join(process.cwd(), "public", "data");
  if (!path.isAbsolute(base) || parts.length === 0 || parts.length > 3 || !parts.every(p => NAME.test(p) && p !== "." && p !== "..")) return notFound();
  const last = parts[parts.length - 1];
  if (!last.endsWith(".json") || last.startsWith(".")) return notFound();
  try {
    const root = await realpath(base);
    const file = await realpath(path.join(root, ...parts));
    if (file !== root && !file.startsWith(root + path.sep)) return notFound();
    const info = await stat(file);
    if (!info.isFile() || info.size > MAX_BYTES) return notFound();
    return new Response(await readFile(file), { status: 200, headers: { "content-type": "application/json; charset=utf-8", "cache-control": "no-cache", "x-content-type-options": "nosniff" } });
  } catch {
    return notFound();
  }
}
