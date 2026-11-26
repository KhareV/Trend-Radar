/** Decode only to refuse ambiguous/private proxy paths; never build a destination from user text. */
function possibleApiPrefix(path: string): boolean {
  // A malformed suffix must not hide a separately valid encoded API prefix.
  // This conservative ASCII classification is never used as a destination.
  for (let depth = 0; depth < 8; depth += 1) {
    const normalized = path.replaceAll("\\", "/").replace(/\/{2,}/g, "/");
    try { if (new URL(normalized, "http://local.invalid").pathname.toLowerCase().startsWith("/api")) return true; }
    catch { return true; }
    const next = path.replace(/%([0-9a-f]{2})/gi, (_, hex: string) => String.fromCharCode(parseInt(hex, 16)));
    if (next === path) return false;
    path = next;
  }
  return true; // exhausted normalization budget: never infer permission
}
export function operationalPath(pathname: string): { path: string; ambiguous: boolean } {
  let path = pathname;
  for (let depth = 0; depth < 8; depth += 1) {
    let decoded: string;
    try { decoded = decodeURIComponent(path); } catch { return { path: possibleApiPrefix(path) ? "/api" : path.toLowerCase(), ambiguous: true }; }
    if (decoded === path) break;
    path = decoded;
    if (depth === 7) return { path: "/api", ambiguous: true };
  }
  if (path.includes("\\") || path.includes("//") || path.split("/").some(p => p === "." || p === "..")) return { path: "/api", ambiguous: true };
  return { path: path.toLowerCase(), ambiguous: false };
}
export function localFixtureRequest(url: URL, host: string | null, origin: string | null, site: string | null): boolean {
  const loopback = (name: string) => ["localhost", "127.0.0.1", "[::1]", "::1"].includes(name.toLowerCase());
  if (!host || !loopback(url.hostname) || url.protocol !== "http:" || site === "cross-site") return false;
  try {
    // Next dev may normalize the URL hostname to localhost. Validate the actual
    // Host independently and retain the exact browser origin/port boundary.
    const actual = new URL(`http://${host}`);
    if (!loopback(actual.hostname) || actual.username || actual.password || actual.pathname !== "/" || actual.search || actual.hash || actual.port !== url.port) return false;
    if (origin === null) return true;
    const source = new URL(origin);
    return source.origin === actual.origin && source.pathname === "/" && !source.search && !source.hash;
  } catch { return false; }
}
