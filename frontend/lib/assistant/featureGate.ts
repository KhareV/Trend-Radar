/** Normalize only for refusal: the decoded value is never used as a proxy URL. */
export function assistantNamespace(pathname: string): boolean {
  let path = pathname;
  for (let depth = 0; depth < 8; depth += 1) {
    let decoded: string;
    try { decoded = decodeURIComponent(path); }
    catch { return /^\/api(?:\/|$)/i.test(path); }
    if (decoded === path) break;
    path = decoded;
    // Excessively nested encoding is ambiguous and must not reach a proxy.
    if (depth === 7) return true;
  }
  path = path.replaceAll("\\", "/").replace(/\/{2,}/g, "/");
  try { path = new URL(path, "http://local.invalid").pathname; }
  catch { return /^\/api(?:\/|$)/i.test(path); }
  return /^\/api\/v2\/assistant(?:\/|$)/i.test(path);
}
