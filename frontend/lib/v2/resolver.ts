import { CACHE_KEY, MAX_CACHE_BYTES, RIGHTS_KEY, type ApiEnvelope, type CompleteGeneration, type Page, type ResolverResult, type ServingItem, type SnapshotTransport } from "./contracts";
import { canonical, complete, envelope, item, metadataKey, object, page, sha256 } from "./validation";
import { loadSnapshot } from "./snapshot";
import { EVIDENCE_CACHE_KEY, MAX_EVIDENCE_CACHE_BYTES, MAX_EVIDENCE_CACHE_ENTRIES, parseComparisonEnvelope, parseEvidenceEnvelope, type ComparisonResult, type EvidenceResult } from "./evidence";

interface StorageLike { getItem(key: string): string | null; setItem(key: string, value: string): void; removeItem(key: string): void }
interface ResolverOptions {
  fetcher?: typeof fetch;
  base?: string;
  storage?: StorageLike | null;
  snapshot?: SnapshotTransport;
  /** Already verified by the server-only private transport before RSC serialization. */
  snapshotGeneration?: CompleteGeneration | null;
  timeoutMs?: number;
  fixtureMode?: boolean;
}
class HttpError extends Error {
  constructor(public status: number, public code: string) { super(`Serving request rejected (${status}: ${code})`); }
}
class PartialError extends Error {}
// Resolver instances on different v2 routes share one in-process revocation
// clock. A denial must invalidate reads started by any instance, not just its owner.
let sharedRightsEpoch = 0;
let revocationSequence = 0;

/** One resolver instance owns one complete generation; requests never resolve latest per stock. */
export function createResolver(options: ResolverOptions = {}) {
  const fetcher = options.fetcher ?? fetch;
  const base = options.base ?? (typeof window === "undefined" ? `${process.env.NEXT_PUBLIC_BACKEND_URL ?? "http://localhost:8000"}/api/v2/serving` : "/api/v2/serving");
  const root = base.replace(/\/serving$/, "");
  const fixtureMode = options.fixtureMode ?? process.env.NEXT_PUBLIC_TR_V2_FIXTURE_MODE === "1";
  const storage = options.storage === undefined ? browserStorage() : options.storage;
  let rightsRevoked = false;
  function rightsMarker(): string | null {
    try { return storage?.getItem(RIGHTS_KEY) ?? null; } catch { return null; }
  }
  function revokeRights(): void {
    sharedRightsEpoch++;
    rightsRevoked = true;
    try { storage?.setItem(RIGHTS_KEY, JSON.stringify({ schema_version: "P05_RIGHTS_REVOCATION_V1", observed_at: new Date().toISOString(), token: `${++revocationSequence}:${Math.random()}` })); } catch { /* in-memory revocation remains active */ }
    try { storage?.removeItem(CACHE_KEY); storage?.removeItem(EVIDENCE_CACHE_KEY); } catch { /* best effort invalidation */ }
  }
  /** Another tab already recorded a denial: stop local use without rewriting the marker (no cross-tab ping-pong). */
  function acknowledgeRevocation(): void {
    sharedRightsEpoch++;
    rightsRevoked = true;
    try { storage?.removeItem(CACHE_KEY); storage?.removeItem(EVIDENCE_CACHE_KEY); } catch { /* best effort invalidation */ }
  }
  function revoked(): boolean {
    if (rightsRevoked) return true;
    try { return storage?.getItem(RIGHTS_KEY) != null; } catch { return true; }
  }
  async function writeCache(generation: CompleteGeneration, requestRightsEpoch: number): Promise<void> {
    if (generation.envelope.rights_mode !== "SYNTHETIC_ONLY") return;      // the owner's personal data is never written to browser storage (one shared key would let another build serve it later)
    try {
      const payload = canonical(complete(generation));
      const raw = JSON.stringify({ schema_version: "P05_CACHE_V1", payload, sha256: await sha256(payload) });
      if (requestRightsEpoch === sharedRightsEpoch && !revoked() && new TextEncoder().encode(raw).byteLength <= MAX_CACHE_BYTES) storage?.setItem(CACHE_KEY, raw);
    } catch { /* quota or unavailable storage does not discard verified live data */ }
  }

  async function request(path: string, prefix = base): Promise<unknown> {
    const response = await fetcher(`${prefix}${path}`, { cache: "no-store", signal: AbortSignal.timeout(options.timeoutMs ?? 4000) });
    if (!response.ok) {
      const body: unknown = await response.json().catch(() => null);
      let code = "HTTP_ERROR";
      try { const detail = object(object(body).detail); if (typeof detail.code === "string") code = detail.code; } catch { /* malformed error remains an HTTP error */ }
      throw new HttpError(response.status, code);
    }
    return response.json();
  }

  async function live(): Promise<CompleteGeneration> {
    let first: ApiEnvelope<Page> | null = null;
    const rows: ServingItem[] = [];
    const cursors = new Set<string>();
    let cursor: string | null = null;
    do {
      const suffix: string = cursor ? `&cursor=${encodeURIComponent(cursor)}` : "";
      const response = envelope(await request(`/leaderboard?limit=1000${suffix}`), page);
      if (first && metadataKey(first) !== metadataKey(response)) throw new Error("Mixed generation pages");
      first ??= response;
      if (response.quality.expected_count !== response.quality.accounted_count) throw new PartialError("Incomplete accounting");
      if (response.data.total_count !== first.data.total_count || response.data.total_count !== response.quality.eligible_count) throw new PartialError("Incomplete eligible population");
      rows.push(...response.data.items);
      if (rows.length > response.data.total_count) throw new Error("Duplicate pagination population");
      cursor = response.data.next_cursor;
      if (cursor && (cursors.has(cursor) || !response.data.items.length)) throw new Error("Non-progressing pagination");
      if (cursor) cursors.add(cursor);
    } while (cursor);
    if (!first || rows.length !== first.data.total_count) throw new PartialError("Interrupted population");
    return complete({ envelope: { ...first, data: { ...first.data, items: rows, limit: rows.length, next_cursor: null } }, stocks: {}, source_fetched_at: new Date().toISOString(), manifest_verified: true });
  }

  function result(mode: ResolverResult["mode"], generation: CompleteGeneration | null, reasons: string[]): ResolverResult {
    return { mode, generation, as_of: generation?.envelope.as_of_session_date ?? null,
      source_fetched_at: generation?.source_fetched_at ?? null, manifest_verified: generation?.manifest_verified ?? false,
      quality_reasons: reasons, scan_run_id: generation?.envelope.scan_run_id ?? null };
  }
  async function resolveLeaderboard(): Promise<ResolverResult> {
    if (!fixtureMode) return result("RIGHTS_BLOCKED", null, ["Synthetic fixture mode is disabled; data rights approval is required."]);
    const requestRightsEpoch = sharedRightsEpoch;
    const markerAtStart = rightsMarker();
    let liveError: unknown;
    try {
      const generation = await live();
      // A rights denial from another pinned endpoint can arrive while this
      // request is in flight. That earlier read cannot clear the denial.
      if (requestRightsEpoch !== sharedRightsEpoch || markerAtStart !== rightsMarker()) return result("RIGHTS_BLOCKED", null, ["Generation rights were revoked during this request."]);
      rightsRevoked = false;
      try { storage?.removeItem(RIGHTS_KEY); } catch { /* keep conservative persistent guard if storage cannot clear it */ }
      await writeCache(generation, requestRightsEpoch);
      if (requestRightsEpoch !== sharedRightsEpoch || rightsMarker() !== null) return result("RIGHTS_BLOCKED", null, ["Generation rights were revoked during this request."]);
      return result("LIVE", generation, []);
    } catch (error) { liveError = error; }
    // An explicit rights denial revokes fallbacks rather than bypassing policy with old data.
    if (liveError instanceof HttpError && (liveError.status === 403 || liveError.code === "RIGHTS_BLOCKED")) {
      revokeRights();
      return result("RIGHTS_BLOCKED", null, [liveError.message]);
    }
    if (revoked()) return result("RIGHTS_BLOCKED", null, ["Generation rights were revoked; a successful live validation is required."]);
    const reasons = [liveError instanceof Error ? liveError.message : "Live source unavailable"];
    try {
      const raw = storage?.getItem(CACHE_KEY);
      if (raw) {
        if (new TextEncoder().encode(raw).byteLength > MAX_CACHE_BYTES) throw new Error("Cache budget exceeded");
        const cached = object(JSON.parse(raw));
        if (cached.schema_version !== "P05_CACHE_V1" || typeof cached.payload !== "string" || await sha256(cached.payload) !== cached.sha256) throw new Error("Corrupt cache checksum/version");
        const generation = complete(JSON.parse(cached.payload));
        if (!generation.manifest_verified) throw new Error("Unverified cache manifest");
        if (requestRightsEpoch !== sharedRightsEpoch || revoked()) return result("RIGHTS_BLOCKED", null, ["Generation rights were revoked during cache validation."]);
        return result("STALE_CACHE", generation, reasons);
      }
    } catch (error) {
      reasons.push(error instanceof Error ? error.message : "Invalid cache");
      try { storage?.removeItem(CACHE_KEY); } catch { /* best effort */ }
    }
    if (options.snapshot) {
      try {
        const generation = await loadSnapshot(options.snapshot);
        if (requestRightsEpoch !== sharedRightsEpoch || revoked()) return result("RIGHTS_BLOCKED", null, ["Generation rights were revoked during snapshot validation."]);
        return result("STATIC_SNAPSHOT", generation, reasons);
      }
      catch (error) { reasons.push(error instanceof Error ? error.message : "Invalid snapshot"); }
    }
    if (options.snapshotGeneration) {
      try {
        const generation = complete(options.snapshotGeneration);
        if (!generation.manifest_verified || Object.keys(generation.stocks).length !== generation.envelope.data.total_count) throw new Error("Incomplete server snapshot");
        if (requestRightsEpoch !== sharedRightsEpoch || revoked()) return result("RIGHTS_BLOCKED", null, ["Generation rights were revoked during snapshot validation."]);
        return result("STATIC_SNAPSHOT", generation, reasons);
      } catch (error) { reasons.push(error instanceof Error ? error.message : "Invalid server snapshot"); }
    }
    return requestRightsEpoch !== sharedRightsEpoch || revoked()
      ? result("RIGHTS_BLOCKED", null, ["Generation rights were revoked during this request."])
      : result(liveError instanceof PartialError ? "PARTIAL" : "NO_DATA", null, reasons);
  }

  async function resolveStock(generation: CompleteGeneration, listingId: string): Promise<{ mode: "LIVE" | "STALE_CACHE" | "NO_DATA" | "RIGHTS_BLOCKED"; stock: ServingItem | null }> {
    if (!fixtureMode || revoked()) return { mode: "RIGHTS_BLOCKED", stock: null };
    const requestRightsEpoch = sharedRightsEpoch;
    const markerAtStart = rightsMarker();
    const pinned = complete(generation);
    if (!pinned.envelope.data.items.some(row => row.listing_id === listingId)) return { mode: "NO_DATA", stock: null };
    try {
      const stock = envelope(await request(`/stocks/${encodeURIComponent(listingId)}?scan_run_id=${encodeURIComponent(pinned.envelope.scan_run_id)}&manifest_sha256=${encodeURIComponent(pinned.envelope.manifest_sha256)}`), item);
      if (metadataKey(stock) !== metadataKey(pinned.envelope) || stock.data.listing_id !== listingId) throw new Error("Stock generation mismatch");
      if (canonical(stock.data) !== canonical(pinned.envelope.data.items.find(row => row.listing_id === listingId))) throw new Error("Contradictory stock values");
      if (requestRightsEpoch !== sharedRightsEpoch || markerAtStart !== rightsMarker() || revoked()) return { mode: "RIGHTS_BLOCKED", stock: null };
      pinned.stocks[listingId] = stock;
      generation.stocks[listingId] = stock;
      await writeCache(pinned, requestRightsEpoch);
      if (requestRightsEpoch !== sharedRightsEpoch || revoked()) return { mode: "RIGHTS_BLOCKED", stock: null };
      return { mode: "LIVE", stock: stock.data };
    } catch (error) {
      if (error instanceof HttpError && (error.status === 403 || error.code === "RIGHTS_BLOCKED")) {
        revokeRights();
        return { mode: "RIGHTS_BLOCKED", stock: null };
      }
      if (requestRightsEpoch !== sharedRightsEpoch || revoked()) return { mode: "RIGHTS_BLOCKED", stock: null };
      return pinned.stocks[listingId] ? { mode: "STALE_CACHE", stock: pinned.stocks[listingId].data } : { mode: "NO_DATA", stock: null };
    }
  }
  // ---- P09 evidence and comparison: same pin, rights epoch and revocation as stock detail ----
  type CacheEntry = { key: string; envelope: unknown };
  async function readEvidenceCache(): Promise<CacheEntry[]> {
    try {
      const raw = storage?.getItem(EVIDENCE_CACHE_KEY);
      if (!raw) return [];
      if (new TextEncoder().encode(raw).byteLength > MAX_EVIDENCE_CACHE_BYTES) throw new Error("budget");
      const cached = object(JSON.parse(raw));
      if (cached.schema_version !== "P09_CACHE_V1" || typeof cached.payload !== "string" || await sha256(cached.payload) !== cached.sha256) throw new Error("corrupt");
      const entries = JSON.parse(cached.payload);
      if (!Array.isArray(entries)) throw new Error("shape");
      return entries.map(entry => { const row = object(entry); return { key: String(row.key), envelope: row.envelope }; });
    } catch { try { storage?.removeItem(EVIDENCE_CACHE_KEY); } catch { /* best effort */ } return []; }
  }
  async function writeEvidenceCache(key: string, envelopeValue: unknown, requestRightsEpoch: number): Promise<void> {
    try {
      const entries = (await readEvidenceCache()).filter(entry => entry.key !== key);
      entries.push({ key, envelope: envelopeValue });
      while (entries.length > MAX_EVIDENCE_CACHE_ENTRIES) entries.shift();
      const payload = canonical(entries);
      const raw = JSON.stringify({ schema_version: "P09_CACHE_V1", payload, sha256: await sha256(payload) });
      if (requestRightsEpoch === sharedRightsEpoch && !revoked() && new TextEncoder().encode(raw).byteLength <= MAX_EVIDENCE_CACHE_BYTES) storage?.setItem(EVIDENCE_CACHE_KEY, raw);
    } catch { /* quota or unavailable storage never discards verified live data */ }
  }
  /** One consistency gate for live AND cached evidence/comparison, so a poisoned cache entry cannot skip a live-path check. */
  function assertEvidence(parsed: ReturnType<typeof parseEvidenceEnvelope>, pinned: CompleteGeneration, listingId: string): void {
    const row = pinned.envelope.data.items.find(item => item.listing_id === listingId);
    if (!row) throw new Error("Listing is not in the pinned generation");
    if (metadataKey(parsed) !== metadataKey(pinned.envelope)) throw new Error("Evidence generation mismatch");
    const data = parsed.data;
    if (data.identity.listing_id !== listingId || data.identity.ticker !== row.ticker) throw new Error("Evidence identity mismatch");
    if ((data.legacy_score.published_composite ?? null) !== (row.composite_score ?? null)) throw new Error("Evidence contradicts the leaderboard score");
    if (data.price_series.as_of_session_date !== pinned.envelope.as_of_session_date) throw new Error("Evidence session differs from the generation");
    if (data.price_series.bars.some(bar => bar.session_date > pinned.envelope.as_of_session_date)) throw new Error("Evidence price series exceeds the generation session");
  }
  function assertComparison(parsed: ReturnType<typeof parseComparisonEnvelope>, pinned: CompleteGeneration, listingIds: string[], sessions: number): void {
    if (metadataKey(parsed) !== metadataKey(pinned.envelope)) throw new Error("Comparison generation mismatch");
    const declared = new Set([...parsed.data.listings.map(item => item.listing_id), ...parsed.data.missing.map(item => item.listing_id)]);
    if (declared.size !== listingIds.length || listingIds.some(id => !declared.has(id))) throw new Error("Comparison listings differ from the request");
    const rows = new Map(pinned.envelope.data.items.map(item => [item.listing_id, item]));
    for (const listing of parsed.data.listings) {
      const row = rows.get(listing.listing_id);
      if (!row || row.ticker !== listing.ticker) throw new Error("Comparison listing differs from the pinned generation");
    }
    if (parsed.data.aligned_period.sessions_requested !== sessions) throw new Error("Comparison window differs from the request");
    if (parsed.data.aligned_period.state === "AVAILABLE" && parsed.data.aligned_period.end !== pinned.envelope.as_of_session_date) throw new Error("Comparison ends before the generation session");
  }
  const denied = (reason: string) => ({ mode: "RIGHTS_BLOCKED" as const, reason });

  async function resolveEvidence(generation: CompleteGeneration, listingId: string): Promise<EvidenceResult> {
    if (!fixtureMode || revoked()) return { ...denied("Data rights are blocked."), evidence: null };
    const requestRightsEpoch = sharedRightsEpoch, markerAtStart = rightsMarker();
    const pinned = complete(generation);
    if (!pinned.envelope.data.items.some(item => item.listing_id === listingId)) return { mode: "NO_DATA", evidence: null, reason: "Listing is not in the pinned generation." };
    const key = `E|${pinned.envelope.scan_run_id}|${pinned.envelope.manifest_sha256}|${listingId}`;
    try {
      const parsed = parseEvidenceEnvelope(await request(`/stocks/${encodeURIComponent(listingId)}/evidence?scan_run_id=${encodeURIComponent(pinned.envelope.scan_run_id)}&manifest_sha256=${encodeURIComponent(pinned.envelope.manifest_sha256)}`, root));
      assertEvidence(parsed, pinned, listingId);
      if (requestRightsEpoch !== sharedRightsEpoch || markerAtStart !== rightsMarker() || revoked()) return { ...denied("Rights were revoked during this request."), evidence: null };
      await writeEvidenceCache(key, parsed, requestRightsEpoch);
      if (requestRightsEpoch !== sharedRightsEpoch || revoked()) return { ...denied("Rights were revoked during this request."), evidence: null };
      return { mode: "LIVE", evidence: parsed, reason: null };
    } catch (error) {
      if (error instanceof HttpError && (error.status === 403 || error.code === "RIGHTS_BLOCKED")) { revokeRights(); return { ...denied(error.message), evidence: null }; }
      if (requestRightsEpoch !== sharedRightsEpoch || revoked()) return { ...denied("Rights were revoked during this request."), evidence: null };
      const reason = error instanceof Error ? error.message : "Evidence unavailable";
      try {
        const hit = (await readEvidenceCache()).find(entry => entry.key === key);
        if (hit) {
          const cached = parseEvidenceEnvelope(hit.envelope);
          assertEvidence(cached, pinned, listingId);
          if (requestRightsEpoch !== sharedRightsEpoch || revoked()) return { ...denied("Rights were revoked during cache validation."), evidence: null };
          return { mode: "STALE_CACHE", evidence: cached, reason };
        }
      } catch { try { storage?.removeItem(EVIDENCE_CACHE_KEY); } catch { /* best effort */ } }
      return { mode: "NO_DATA", evidence: null, reason };
    }
  }

  async function resolveComparison(generation: CompleteGeneration, listingIds: string[], sessions: number): Promise<ComparisonResult> {
    if (!fixtureMode || revoked()) return { ...denied("Data rights are blocked."), comparison: null };
    const requestRightsEpoch = sharedRightsEpoch, markerAtStart = rightsMarker();
    const pinned = complete(generation);
    const key = `C|${pinned.envelope.scan_run_id}|${pinned.envelope.manifest_sha256}|${listingIds.join(",")}|${sessions}`;
    try {
      const parsed = parseComparisonEnvelope(await request(`/compare?listing_ids=${encodeURIComponent(listingIds.join(","))}&scan_run_id=${encodeURIComponent(pinned.envelope.scan_run_id)}&manifest_sha256=${encodeURIComponent(pinned.envelope.manifest_sha256)}&sessions=${sessions}`, root));
      assertComparison(parsed, pinned, listingIds, sessions);
      if (requestRightsEpoch !== sharedRightsEpoch || markerAtStart !== rightsMarker() || revoked()) return { ...denied("Rights were revoked during this request."), comparison: null };
      await writeEvidenceCache(key, parsed, requestRightsEpoch);
      if (requestRightsEpoch !== sharedRightsEpoch || revoked()) return { ...denied("Rights were revoked during this request."), comparison: null };
      return { mode: "LIVE", comparison: parsed, reason: null };
    } catch (error) {
      if (error instanceof HttpError && (error.status === 403 || error.code === "RIGHTS_BLOCKED")) { revokeRights(); return { ...denied(error.message), comparison: null }; }
      if (requestRightsEpoch !== sharedRightsEpoch || revoked()) return { ...denied("Rights were revoked during this request."), comparison: null };
      const reason = error instanceof Error ? error.message : "Comparison unavailable";
      try {
        const hit = (await readEvidenceCache()).find(entry => entry.key === key);
        if (hit) {
          const cached = parseComparisonEnvelope(hit.envelope);
          assertComparison(cached, pinned, listingIds, sessions);
          if (requestRightsEpoch !== sharedRightsEpoch || revoked()) return { ...denied("Rights were revoked during cache validation."), comparison: null };
          return { mode: "STALE_CACHE", comparison: cached, reason };
        }
      } catch { try { storage?.removeItem(EVIDENCE_CACHE_KEY); } catch { /* best effort */ } }
      return { mode: "NO_DATA", comparison: null, reason };
    }
  }
  return { resolveLeaderboard, resolveStock, resolveEvidence, resolveComparison, revokeRights, acknowledgeRevocation };
}

function browserStorage(): StorageLike | null {
  try { return typeof window === "undefined" ? null : window.localStorage; } catch { return null; }
}
