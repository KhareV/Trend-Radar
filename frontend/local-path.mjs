/** Request-path canonicalisation for the local listener.
 *
 * The legacy-data containment is a Next rewrite on the literal prefix `/data/`. Next decodes the path AFTER matching rewrites, so `/%64ata/x`, `/data%2Fx`, `/DATA/x`,
 * `//data/x` and `/./data/x` skipped the rewrite and reached the static copy in public/data. This returns the canonical `/data/...` spelling for ANY spelling of that
 * prefix (decoded up to five times, slashes collapsed, dot segments resolved, case ignored) so the rewrite and the guarded route handler always see it. Every other path
 * is returned unchanged (null), and a malformed percent sequence is left for Next to reject.
 */
export function canonicalLegacyDataUrl(rawUrl) {
  if (typeof rawUrl !== "string") return null;
  const q = rawUrl.indexOf("?");
  const rawPath = q < 0 ? rawUrl : rawUrl.slice(0, q);
  const query = q < 0 ? "" : rawUrl.slice(q);
  let path = rawPath;
  for (let i = 0; i < 5; i++) {
    let next;
    try { next = decodeURIComponent(path); } catch { return null; }
    if (next === path) break;
    path = next;
  }
  let resolved;
  try { resolved = new URL(path.replace(/\\/g, "/").replace(/\/{2,}/g, "/"), "http://local.invalid").pathname; } catch { return null; }
  const m = /^\/data(\/.*)?$/i.exec(resolved);
  if (!m) return null;
  const rest = (m[1] || "").split("/").map(seg => encodeURIComponent(seg)).join("/");
  return `/data${rest}${query}`;
}
