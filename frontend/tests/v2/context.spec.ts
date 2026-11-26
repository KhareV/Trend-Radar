import { expect, test } from "@playwright/test";
import { mkdtemp, readFile, rm } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { execFileSync } from "node:child_process";
import { flagLabel, parseDocuments, parseSources } from "../../lib/v2/context";

// eslint-disable-next-line @typescript-eslint/no-explicit-any
type Json = any;
let fx: Json;
let root = "";
test.beforeAll(async () => {
  root = await mkdtemp(join(tmpdir(), "tr-p10-fixture-"));
  execFileSync(process.env.TR_P05_TEST_PYTHON ?? "../backend/.venv312/bin/python", ["tests/v2/build_context_fixture.py", root], { encoding: "utf8", env: { ...process.env, PYTHONPATH: "../backend", AUTO_SCAN_ON_STARTUP: "false", DISABLE_SCHEDULER: "1", PYTHONDONTWRITEBYTECODE: "1" } });
  fx = JSON.parse(await readFile(join(root, "p10.json"), "utf8"));
});
test.afterAll(async () => { if (root) await rm(root, { recursive: true, force: true }); });
const clone = <T,>(value: T): T => JSON.parse(JSON.stringify(value));

test("real backend readiness parses and tells the truth about every source", () => {
  const body = parseSources(fx.sources);
  expect(body.sources).toHaveLength(12);
  const real = body.sources.filter(s => !s.synthetic);
  expect(real.map(s => s.mode)).toEqual(Array(7).fill("RIGHTS_BLOCKED"));
  for (const s of real) { expect(s.last_attempt).toBeNull(); expect(s.rights.every(r => !r.allowed)).toBe(true); expect(s.coverage.documents).toEqual({}); }
  const byId = Object.fromEntries(body.sources.map(s => [s.source_id, s]));
  expect(byId.synthetic_news.mode).toBe("UNCONFIGURED");
  expect(byId.synthetic_news.credential_state).toBe("MISSING");
  expect(byId.synthetic_filings.mode).toBe("SYNTHETIC_ONLY");
  expect(byId.synthetic_macro.last_attempt?.status).toBe("FAILED");
  expect(byId.synthetic_macro.coverage.last_complete_at).toBeNull();
  expect(byId.synthetic_filings.coverage.quarantined).toBe(2);
  expect(parseSources(fx.sources_empty).store_state).toBe("NOT_INITIALISED");
});

test("a contradictory or unrecognised readiness response is refused, never rendered", () => {
  const cases: Array<[string, (v: Json) => void]> = [
    ["a real candidate shown as running", v => { v.sources[0].mode = "SYNTHETIC_ONLY"; }],
    ["rights-blocked while ingest is allowed", v => { const s = v.sources.find((x: Json) => x.source_id === "synthetic_filings"); s.mode = "RIGHTS_BLOCKED"; }],
    ["running without an ingest grant", v => { const s = v.sources.find((x: Json) => x.source_id === "synthetic_filings"); s.rights.find((r: Json) => r.operation === "ingest").allowed = false; }],
    ["a real candidate reporting documents", v => { v.sources[0].coverage.documents = { RETAINED: 3 }; }],
    ["a real candidate with a successful run", v => { v.sources[0].last_attempt = { ...v.sources.find((x: Json) => x.source_id === "synthetic_filings").last_attempt }; }],
    ["an undeclared field", v => { v.sources[0].api_key = "x"; }],
    ["a missing coverage_withheld flag", v => { delete v.sources[0].coverage_withheld; }],
    ["a different schema version", v => { v.schema_version = "P10_V2"; }],
    ["a live rights mode", v => { v.rights_mode = "LIVE"; }],
    ["an unknown mode", v => { v.sources[0].mode = "READY"; }],
    ["an unknown credential state", v => { v.sources[0].credential_state = "PRESENT"; }],
    ["a duplicate source", v => { v.sources[1].source_id = v.sources[0].source_id; }],
    ["a negative count", v => { v.sources[7].coverage.quarantined = -1; }],
    ["a non-UTC instant", v => { v.generated_at = "2026-11-01T12:00:00+05:30"; }],
    ["a javascript reference URL", v => { v.sources[0].reference_url = "javascript:alert(1)"; }],
    ["a reference URL with credentials", v => { v.sources[0].reference_url = "https://user:pw@example.com/"; }],
    ["a running source missing its credential", v => { const s = v.sources.find((x: Json) => x.source_id === "synthetic_filings"); s.credential_state = "MISSING"; }],
    ["a real candidate holding a granted right", v => { v.sources[0].rights[0].allowed = true; v.sources[0].mode = "DISABLED"; }],
    ["too many sources", v => { v.sources = Array(65).fill(v.sources[0]); }],
    ["missing statement", v => { delete v.statement; }],
  ];
  for (const [name, mutate] of cases) { const bad = clone(fx.sources); mutate(bad); expect(() => parseSources(bad), name).toThrow(); }
  expect(() => parseSources(null)).toThrow();
  expect(() => parseSources([])).toThrow();
});

test("real backend documents parse with every clock and the rights basis", () => {
  const body = parseDocuments(fx.documents);
  expect(body.total).toBe(7);
  const injected = body.documents.find(d => d.source_item_id === "filing-2")!;
  expect(injected.excerpt).toContain("<img src=x onerror=alert(1)>");                   // delivered as inert text; rendering escapes it
  expect(injected.flags).toContain("MULTI_ISSUER");
  const names = injected.issuer_links.filter(l => l.ref_kind === "COMPANY_NAME");
  expect(names.every(l => l.resolution === "UNRESOLVED" && l.issuer_id === null)).toBe(true);
  const unknownTime = body.documents.find(d => d.source_item_id === "cpi") ?? null;
  expect(unknownTime).toBeNull();                                                         // the failed macro source stored nothing
  const revised = body.documents.filter(d => d.source_item_id === "filing-1").sort((a, b) => a.revision_no - b.revision_no);
  expect(revised.map(d => d.state)).toEqual(["SUPERSEDED", "RETAINED"]);
  expect(revised[1].revision_of).toBe(revised[0].document_id);
  const page1 = parseDocuments(fx.documents_page1), page2 = parseDocuments(fx.documents_page2);
  expect(page1.documents).toHaveLength(3);
  expect(page1.next_cursor).not.toBeNull();
  expect(new Set([...page1.documents, ...page2.documents].map(d => d.document_id)).size).toBe(6);
  const withheld = parseDocuments(fx.documents_display_revoked);
  expect(withheld.documents).toEqual([]);
  expect(withheld.total).toBe(0);                                                       // counts follow the same right as the rows
  expect(withheld.withheld).toBe(0);
  expect(withheld.withheld_on_page).toBe(0);
  expect(parseDocuments(fx.documents_excerpt_revoked).documents.every(d => d.excerpt === null)).toBe(true);
});

test("a document response that leaks beyond its rights or contradicts itself is refused", () => {
  const cases: Array<[string, (v: Json) => void]> = [
    ["an excerpt the viewer may not see", v => { v.documents[0].display_allowed.excerpt = false; v.documents[0].excerpt = "leaked"; }],
    ["an excerpt without held text", v => { v.documents[0].text_state = "PURGED_EXPIRED"; v.documents[0].excerpt = "stale"; }],
    ["an over-long excerpt", v => { v.documents[0].excerpt = "x".repeat(401); }],
    ["metadata outside display rights", v => { v.documents[0].display_allowed.metadata = false; }],
    ["a body field", v => { v.documents[0].body = "<script>"; }],
    ["a live rights mode", v => { v.documents[0].rights_mode = "LIVE"; }],
    ["publication long after availability", v => { v.documents[0].published_at = "2999-01-01T00:00:00.000000+00:00"; }],
    ["availability before first sight", v => { v.documents[0].available_at = "2000-01-01T00:00:00.000000+00:00"; }],
    ["first sight after retrieval", v => { v.documents[0].first_seen_at = "2999-01-01T00:00:00.000000+00:00"; }],
    ["a resolved link without an issuer", v => { v.documents[0].issuer_links = [{ ref_kind: "ISIN", ref_value: "INE002A01018", resolution: "RESOLVED", issuer_id: null, instrument_id: null, listing_id: null, note: null }]; }],
    ["a name that resolved an identity", v => { v.documents[0].issuer_links = [{ ref_kind: "COMPANY_NAME", ref_value: "Alpha", resolution: "RESOLVED", issuer_id: "iss_a", instrument_id: null, listing_id: null, note: null }]; }],
    ["an unresolved link carrying an issuer", v => { v.documents[0].issuer_links = [{ ref_kind: "ISIN", ref_value: "X", resolution: "UNRESOLVED", issuer_id: "iss_a", instrument_id: null, listing_id: null, note: null }]; }],
    ["a duplicate document", v => { v.documents[1] = v.documents[0]; }],
    ["a document not yet available at the stated time", v => { v.as_of = "2000-01-01T00:00:00.000000+00:00"; }],
    ["an unknown state", v => { v.documents[0].state = "REVOKED"; }],
    ["an unknown source type", v => { v.documents[0].source_type = "TWEET"; }],
    ["a non-integer revision", v => { v.documents[0].revision_no = 1.5; }],
    ["a missing envelope field", v => { delete v.withheld; }],
    ["a retained document whose text is purged", v => { v.documents[0].state = "RETAINED"; v.documents[0].text_state = "PURGED_EXPIRED"; v.documents[0].excerpt = null; }],
    ["metadata-only that still holds text", v => { v.documents[0].state = "METADATA_ONLY"; v.documents[0].text_state = "HELD"; }],
    ["a duplicate without its canonical document", v => { v.documents[0].state = "DUPLICATE"; v.documents[0].duplicate_of = null; }],
    ["more documents than the total", v => { v.total = 1; }],
    ["a missing per-page withheld count", v => { delete v.withheld_on_page; }],
    ["too many documents", v => { v.documents = Array.from({ length: 101 }, (_, i) => ({ ...v.documents[0], document_id: `d${i}` })); }],
  ];
  for (const [name, mutate] of cases) { const bad = clone(fx.documents); mutate(bad); expect(() => parseDocuments(bad), name).toThrow(); }
});

test("flags are explained in plain language and unknown codes are shown as themselves", () => {
  expect(flagLabel("PUBLISHED_AT_UNKNOWN")).toMatch(/not stated/);
  expect(flagLabel("SOME_FUTURE_CODE")).toBe("SOME_FUTURE_CODE");
});

test("format characters that can disguise text are removed from everything displayed", () => {
  const body = clone(fx.documents);
  body.documents[0].title = "safe\u202etitle\u200b";
  body.documents[0].source_url = "https://fixtures.trendradar.test/\u202eexe";
  body.documents[0].issuer_links = [{ ref_kind: "COMPANY_NAME", ref_value: "A\u2066B", resolution: "UNRESOLVED", issuer_id: null, instrument_id: null, listing_id: null, note: null }];
  const parsed = parseDocuments(body).documents[0];
  expect(parsed.title).toBe("safetitle");
  expect(parsed.source_url).toBe("https://fixtures.trendradar.test/exe");
  expect(parsed.issuer_links[0].ref_value).toBe("AB");
  const readiness = clone(fx.sources);
  readiness.sources[0].display_name = "NSE\u202e filings"; readiness.sources[0].owner_gate = "gate\u2066 text"; readiness.sources[0].operator = "Op\u200berator";
  const source = parseSources(readiness).sources[0];
  expect([source.display_name, source.owner_gate, source.operator]).toEqual(["NSE filings", "gate text", "Operator"]);
});
