import { RIGHTS_MODES, type ApiEnvelope, type CompleteGeneration, type Page, type RightsMode, type ServingItem, type SnapshotTransport } from "./contracts";
import { complete, count, envelope, item, ITEM_FIELDS, object, onlyFields, page, sha256, text } from "./validation";

/** Transport is injected: no implicit public bundle or filesystem access in client modules. */
export async function loadSnapshot(read: SnapshotTransport, timeoutMs = 4000): Promise<CompleteGeneration> {
  let timer: ReturnType<typeof setTimeout> | undefined;
  try {
    return await Promise.race([verifySnapshot(read), new Promise<never>((_, reject) => {
      timer = setTimeout(() => reject(new Error("Snapshot download timeout")), timeoutMs);
    })]);
  } finally { if (timer) clearTimeout(timer); }
}

async function verifySnapshot(read: SnapshotTransport): Promise<CompleteGeneration> {
  const pointer = object(JSON.parse(await read("active.json")));
  onlyFields(pointer, ["schema_version", "scan_run_id", "manifest_sha256"]);
  if (pointer.schema_version !== "P05_SNAPSHOT_POINTER_V1") throw new Error("Snapshot pointer version");
  const run = text(pointer.scan_run_id);
  if (!/^[A-Za-z0-9_-]+$/.test(run)) throw new Error("Unsafe run path");
  const manifestRaw = await read(`${run}/manifest.json`);
  if (await sha256(manifestRaw) !== pointer.manifest_sha256) throw new Error("Snapshot manifest checksum");
  const manifest = object(JSON.parse(manifestRaw));
  onlyFields(manifest, ["schema_version", "scan_run_id", "manifest_sha256", "universe_revision_id", "as_of_session_date", "published_at", "method_version", "provider_vintages", "rights_mode", "expected_count", "accounted_count", "eligible_count", "fields", "files"]);
  if (manifest.schema_version !== "P05_SNAPSHOT_V1" || manifest.scan_run_id !== run || !RIGHTS_MODES.includes(manifest.rights_mode as string)) throw new Error("Snapshot schema/generation/rights");
  const rights = manifest.rights_mode as RightsMode;
  const fields = object(manifest.fields);
  onlyFields(fields, ITEM_FIELDS);
  if (!Object.keys(fields).length || Object.values(fields).some(right => right !== rights)) throw new Error("Snapshot field rights denied");
  if (!Array.isArray(manifest.files)) throw new Error("Snapshot file index");
  const expected = count(manifest.expected_count), accounted = count(manifest.accounted_count), eligible = count(manifest.eligible_count);
  if (expected !== accounted || eligible > accounted || manifest.files.length !== eligible + 1) throw new Error("Snapshot partial population");
  const metadata = {
    schema_version: "P05_V1", scan_run_id: run, universe_revision_id: manifest.universe_revision_id,
    as_of_session_date: manifest.as_of_session_date, published_at: manifest.published_at,
    method_version: manifest.method_version, provider_vintages: manifest.provider_vintages,
    manifest_sha256: manifest.manifest_sha256, rights_mode: rights, source: "LIVE",
    quality: { expected_count: expected, accounted_count: accounted, eligible_count: eligible },
  };
  let leaderboard: ApiEnvelope<Page> | undefined;
  const stocks: Record<string, ApiEnvelope<ServingItem>> = Object.create(null);
  const seen = new Set<string>();
  let bytes = 0;
  for (const value of manifest.files) {
    const file = object(value), path = text(file.path);
    onlyFields(file, ["path", "listing_id", "sha256", "size"]);
    if (!/^(?:leaderboard\.json|stocks\/[a-f0-9]{64}\.json)$/.test(path) || seen.has(path)) throw new Error("Unsafe or duplicate snapshot path");
    seen.add(path);
    const raw = await read(`${run}/${path}`);
    const size = new TextEncoder().encode(raw).byteLength;
    bytes += size;
    if (size !== count(file.size) || bytes > 20_000_000 || await sha256(raw) !== file.sha256) throw new Error("Snapshot file checksum/size");
    const decoded: unknown = JSON.parse(raw);
    if (path === "leaderboard.json") {
      if (!Array.isArray(decoded)) throw new Error("Snapshot leaderboard invalid");
      for (const row of decoded) checkFields(row, fields);
      leaderboard = envelope({ ...metadata, data: { items: decoded, total_count: eligible, limit: eligible, next_cursor: null, order: "desc" } }, page);
    } else {
      checkFields(decoded, fields);
      const stock = envelope({ ...metadata, data: decoded }, item);
      if (file.listing_id !== stock.data.listing_id || stocks[stock.data.listing_id] || path !== `stocks/${await sha256(stock.data.listing_id)}.json`) throw new Error("Snapshot stock mapping");
      stocks[stock.data.listing_id] = stock;
    }
  }
  if (!leaderboard || Object.keys(stocks).length !== eligible) throw new Error("Missing snapshot files");
  return complete({ envelope: leaderboard, stocks, source_fetched_at: new Date().toISOString(), manifest_verified: true });
}

function checkFields(row: unknown, allowed: Record<string, unknown>): void {
  if (Object.keys(object(row)).some(field => !RIGHTS_MODES.includes(allowed[field] as string))) throw new Error("Undeclared field rights");
}
