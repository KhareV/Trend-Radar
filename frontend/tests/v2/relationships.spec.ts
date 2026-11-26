import { expect, test } from "@playwright/test";
import { execFileSync } from "node:child_process";
import { mkdtempSync, readFileSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { parseRelationships, type RelationshipRequest } from "../../lib/v2/relationships";
const root = mkdtempSync(join(tmpdir(), "tr-p13-unit-"));
execFileSync(process.env.TR_P05_TEST_PYTHON ?? "../backend/.venv312/bin/python", ["tests/v2/build_relationship_fixture.py", root], { env: { ...process.env, PYTHONPATH: "../backend", AUTO_SCAN_ON_STARTUP: "false", DISABLE_SCHEDULER: "1", PYTHONDONTWRITEBYTECODE: "1" } });
const fixture = JSON.parse(readFileSync(join(root, "p13.json"), "utf8"));
test.afterAll(() => rmSync(root, { recursive: true, force: true }));
const expected = (data = fixture.fx): RelationshipRequest => ({ entity_id: data.root_entity_id, as_known_at: data.as_known_at, max_hops: 2, max_nodes: 30 });
const clone = <T,>(value: T): T => JSON.parse(JSON.stringify(value));
test("actual API separates crude sector hypothesis from sourced issuer exposure and preserves units", () => {
  const crude = parseRelationships(fixture.crude, expected(fixture.crude)), fx = parseRelationships(fixture.fx, expected());
  expect(crude.coverage.verified_issuer_edges).toBe(0);
  expect(crude.macro_observations[0].unit).toBe("USD_PER_BARREL");
  expect(crude.macro_observations[0].benchmark_state).toBe("HOLIDAY_MISMATCH");
  expect(fx.coverage.verified_issuer_edges).toBe(1);
  expect(fx.edges.find(e => e.relationship_class === "VERIFIED_ISSUER")?.evidence.length).toBeGreaterThan(0);
  expect(fx.macro_observations[0].unit).toBe("INR_PER_USD");
});
test("actual empty, cap-truncated and rights-revoked APIs retain honest coverage", () => {
  expect(parseRelationships(fixture.empty, expected(fixture.empty)).edges).toEqual([]);
  expect(parseRelationships(fixture.partial, { ...expected(), max_nodes: 2 }).coverage.truncated).toBe(true);
  const revoked = parseRelationships(fixture.revoked, expected());
  expect(revoked.coverage.verified_issuer_edges).toBe(0);
  expect(revoked.coverage.withheld).toBeGreaterThan(0);
});
test("rejects future, expired and invented verified issuer relationships", () => {
  for (const change of [
    (x: typeof fixture.fx) => { x.edges[0].available_at = "2099-01-01T00:00:00Z"; },
    (x: typeof fixture.fx) => { x.edges[0].effective_to = "2020-01-01"; },
    (x: typeof fixture.fx) => { x.edges.find((e: { relationship_class: string }) => e.relationship_class === "VERIFIED_ISSUER").evidence = []; },
    (x: typeof fixture.fx) => { x.edges[0].relationship_class = "VERIFIED_ISSUER"; },
  ]) { const data = clone(fixture.fx); change(data); expect(() => parseRelationships(data, expected())).toThrow(); }
});
test("conflict flags are required booleans and a withheld conflict forces a hypothesis grade", () => {
  const missing = clone(fixture.fx); delete missing.edges[0].conflict_withheld;
  expect(() => parseRelationships(missing, expected())).toThrow();
  const wrong = clone(fixture.fx); wrong.edges[0].conflict_withheld = "no";
  expect(() => parseRelationships(wrong, expected())).toThrow();
  const withheld = clone(fixture.fx), issuerEdge = withheld.edges.find((e: { relationship_class: string }) => e.relationship_class === "VERIFIED_ISSUER");
  issuerEdge.conflict_withheld = true;
  const solo = withheld.paths.find((p: { edge_ids: string[] }) => p.edge_ids.length === 1 && p.edge_ids[0] === issuerEdge.edge_id);
  if (solo) { solo.grade = "SOURCE_CONFIRMED_RELATIONSHIP"; expect(() => parseRelationships(withheld, { ...expected(), max_nodes: 30 })).toThrow(); }
});
test("path steps, composed grade and the not-yet-effective count are required and must agree with the edges", () => {
  const fx = parseRelationships(fixture.fx, expected());
  const two = fx.paths.find(p => p.edge_ids.length === 2);
  expect(two?.steps.map(s => s.edge_id)).toEqual(two?.edge_ids);
  expect(fx.coverage.not_yet_effective).toBe(0);
  for (const change of [
    (x: typeof fixture.fx) => { delete x.paths[0].steps; },
    (x: typeof fixture.fx) => { x.paths[0].steps[0].direction = "SIDEWAYS"; },
    (x: typeof fixture.fx) => { x.paths[0].steps[0].edge_id = "other"; },
    (x: typeof fixture.fx) => { delete x.coverage.not_yet_effective; },
    (x: typeof fixture.fx) => { x.paths.find((p: { edge_ids: string[] }) => p.edge_ids.length === 1).grade = "COMPOSED_FROM_CONFIRMED_EDGES"; },
    (x: typeof fixture.fx) => { x.paths.find((p: { grade: string }) => p.grade === "SCENARIO_HYPOTHESIS").grade = "COMPOSED_FROM_CONFIRMED_EDGES"; },
    (x: typeof fixture.fx) => { const step = x.paths[0].steps[0]; step.direction = step.direction === "FORWARD" ? "REVERSE" : "FORWARD"; },
  ]) { const data = clone(fixture.fx); change(data); expect(() => parseRelationships(data, expected())).toThrow(); }
});
test("rejects bad cutoffs, wrong roots, generation mismatch and unsupported schema", () => {
  for (const change of [
    (x: typeof fixture.fx) => { x.as_known_at = "2099-01-01T00:00:00Z"; },
    (x: typeof fixture.fx) => { x.root_entity_id = "issuer:someone_else"; },
    (x: typeof fixture.fx) => { x.scan_run_id = "other"; },
    (x: typeof fixture.fx) => { x.schema_version = "P14_V1"; },
  ]) { const data = clone(fixture.fx); change(data); expect(() => parseRelationships(data, expected())).toThrow(); }
});
test("rejects oversized and disconnected graphs, cycles and misleading scenario grades", () => {
  const oversized = clone(fixture.fx); oversized.nodes = Array.from({ length: 31 }, (_, i) => ({ entity_id: `sector:${i}`, kind: "SECTOR", label: String(i) }));
  expect(() => parseRelationships(oversized, expected())).toThrow();
  const disconnected = clone(fixture.fx); disconnected.paths[0].edge_ids = ["invented"];
  expect(() => parseRelationships(disconnected, expected())).toThrow();
  const cycle = clone(fixture.fx); cycle.paths[0].edge_ids = [cycle.edges[0].edge_id, cycle.edges[0].edge_id];
  expect(() => parseRelationships(cycle, expected())).toThrow();
  const grade = clone(fixture.fx); grade.paths[0].grade = "SOURCE_CONFIRMED_RELATIONSHIP";
  expect(() => parseRelationships(grade, expected())).toThrow();
});
test("rejects unsafe source links, fabricated materiality and macro observations beyond cutoff or cap", () => {
  for (const change of [
    (x: typeof fixture.fx) => { x.edges[0].source_links = ["javascript:alert(1)"]; },
    (x: typeof fixture.fx) => { x.edges[0].magnitude_status = "ESTIMATED"; },
    (x: typeof fixture.fx) => { x.paths[0].materiality_status = "HIGH"; },
    (x: typeof fixture.fx) => { x.macro_observations[0].available_at = "2099-01-01T00:00:00Z"; },
    (x: typeof fixture.fx) => { x.macro_observations = Array.from({ length: 101 }, () => x.macro_observations[0]); },
  ]) { const data = clone(fixture.fx); change(data); expect(() => parseRelationships(data, expected())).toThrow(); }
});

test("relationship code never persists or caches context: no web storage, caches, IndexedDB or service worker", () => {
  for (const file of ["lib/v2/relationships.ts", "components/v2/RelationshipPanel.tsx", "components/v2/RelationshipBridge.tsx", "app/relationships/RelationshipExplorer.tsx", "app/relationships/page.tsx"]) {
    const source = readFileSync(file, "utf8");
    expect(source, file).not.toMatch(/localStorage|sessionStorage|indexedDB|caches\.|serviceWorker|cookie/);
    if (file.endsWith("Panel.tsx")) expect(source).toContain('cache: "no-store"');
  }
});
