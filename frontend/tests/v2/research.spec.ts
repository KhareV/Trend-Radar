import { expect, test } from "@playwright/test";
import { execFileSync } from "node:child_process";
import { mkdtempSync, readFileSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { parseResearch } from "../../lib/v2/research";

// The producer calls the actual P12 FastAPI route with disposable synthetic storage.
const root = mkdtempSync(join(tmpdir(), "tr-p12-unit-"));
execFileSync(process.env.TR_P05_TEST_PYTHON ?? "../backend/.venv312/bin/python", ["tests/v2/build_research_fixture.py", root], {
  env: { ...process.env, PYTHONPATH: "../backend", AUTO_SCAN_ON_STARTUP: "false", DISABLE_SCHEDULER: "1", PYTHONDONTWRITEBYTECODE: "1" },
});
const fixture = JSON.parse(readFileSync(join(root, "p12.json"), "utf8"));
test.afterAll(() => rmSync(root, { recursive: true, force: true }));
const original = fixture.research["NSE:AAA"];
const expected = { issuer_id: original.issuer_id, listing_id: original.listing_id, scan_run_id: original.technical.scan_run_id,
  manifest_sha256: original.technical.manifest_sha256, consolidation: "CONSOLIDATED" as const };
const clone = <T,>(value: T): T => JSON.parse(JSON.stringify(value));

test("real P12 response binds issuer, listing, generation and default publication cutoff", () => {
  const parsed = parseResearch(original, expected);
  expect(parsed.facts.length).toBeGreaterThan(0);
  expect(parsed.as_known_at).toBe(parsed.technical.published_at);
  expect(parsed.derived_metrics.some(metric => metric.input_revision_ids.length > 0)).toBe(true);
});

test("research parser refuses a future cutoff and unsupported metric evidence", () => {
  const future = clone(original);
  future.as_known_at = fixture.later_cutoff;
  expect(() => parseResearch(future, expected)).toThrow();
  const invented = clone(original);
  const cited = invented.derived_metrics.find((metric: { input_revision_ids: string[] }) => metric.input_revision_ids.length > 0);
  cited.input_revision_ids = ["revision_not_returned"];
  expect(() => parseResearch(invented, expected)).toThrow();
});

test("research parser refuses explanation references outside the returned evidence", () => {
  const invented = clone(original);
  invented.why_now = [{ kind: "VERIFIED_EVENT", description: "Invented claim", source_refs: ["unrelated_document"],
    available_at: invented.as_known_at, verification_state: "CONFIRMED_FILING_FACT", quant_method_id: null }];
  expect(() => parseResearch(invented, expected)).toThrow();
});

test("metric state and available-number provenance cannot contradict each other", () => {
  const valueWithUnavailableState = clone(original);
  const available = valueWithUnavailableState.derived_metrics.find((metric: { state: string }) => metric.state === "AVAILABLE");
  expect(available).toBeDefined();
  available.state = "UNAVAILABLE";
  available.reason = "MISSING_INPUT";
  expect(() => parseResearch(valueWithUnavailableState, expected)).toThrow();
  const uncited = clone(original);
  uncited.derived_metrics.find((metric: { state: string }) => metric.state === "AVAILABLE").input_revision_ids = [];
  expect(() => parseResearch(uncited, expected)).toThrow();
});
