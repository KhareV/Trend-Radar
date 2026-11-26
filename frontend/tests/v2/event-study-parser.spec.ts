import { expect, test } from "@playwright/test";
import { ID, parseCapabilities, parseList, parseStudy, parseReproduction, studyPath } from "../../lib/event-study/api";
// Negative contract inputs contain no financial fixtures; positive fixtures come only from the backend.
test("P17 rejects wrong envelopes and unbounded data", () => {
  for (const v of [null, [], {}, { schema_version: "P17_V2" }, { schema_version: "P17_V1", state: "ACTIVE", extra: 1 }]) expect(() => parseCapabilities(v)).toThrow();
  expect(() => parseStudy({})).toThrow();
  expect(() => parseList({ schema_version: "P17_V1", studies: [{ study_id: "../", title: "x", state: "REGISTERED" }] })).toThrow();
  expect(() => parseCapabilities({ schema_version: "P17_V1", state: "ACTIVE", claims: { causal_effect_established: true } })).toThrow();
  expect(() => parseCapabilities({ schema_version: "P17_V1", state: "ACTIVE", limitations: ["x".repeat(4001)] })).toThrow();
});
test("P17 safe path building rejects source-derived path injection", () => {
  for (const id of ["../capabilities", "exp_123", "javascript:alert(1)", "exp_" + "a".repeat(24) + "/test"]) { expect(ID.test(id)).toBe(false); expect(() => studyPath(id)).toThrow(); }
  expect(studyPath("exp_" + "a".repeat(24), "/lock")).toBe("/studies/exp_" + "a".repeat(24) + "/lock");
});
test("P17 reproduction cannot claim a match with different hashes", () => {
  expect(() => parseReproduction({ schema_version: "P17_V1", reproducible: true, match: true, stored_hash: "a", recomputed_hash: "b" })).toThrow();
});
