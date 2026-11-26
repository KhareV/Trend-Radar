import { expect, test } from "@playwright/test";
import { defaultForm, formProblems } from "../../lib/candidates/spec";
const defaults = { universe_id: "U", benchmark_id: "B", archive_as_of: "2026-03-01T00:00:00+00:00", first_session: "2022-01-03", last_session: "2024-09-30" };
test("the client form mirrors the server limits and reports problems visibly instead of being silently blocked", () => {
  const f = defaultForm(defaults)!;
  expect(formProblems(f)).toBe("");
  expect(formProblems({ ...f, train: 5 })).toMatch(/Split plan values are out of range/);
  expect(formProblems({ ...f, minMargin: 0.9 })).toMatch(/IC margin must be 0 to 0.5/);
  expect(formProblems({ ...f, minMargin: 0.02 })).toBe("");
  expect(formProblems({ ...f, ridgeAlphas: "0.1, abc" })).toMatch(/Ridge alphas/);
  expect(formProblems({ ...f, ridgeAlphas: "0.0001" })).toMatch(/Ridge alphas/);
  expect(formProblems({ ...f, regime: true, regimeLookbacks: "2" })).toMatch(/Volatility lookbacks/);
  expect(formProblems({ ...f, sectorZ: false, ridge: false, regime: false })).toMatch(/at least one candidate/);
  expect(formProblems({ ...f, features: [] })).toMatch(/at least one factor/);
  expect(formProblems({ ...f, end: f.start })).toMatch(/end date must follow/);
  expect(formProblems({ ...f, draws: 0 })).toMatch(/draws/);
  expect(formProblems({ ...f, seed: Number.NaN })).toMatch(/Control seed/);
  expect(formProblems({ ...f, seed: -1 })).toMatch(/Control seed/);
  expect(formProblems({ ...f, seed: 2 ** 31 })).toMatch(/Control seed/);
  expect(formProblems({ ...f, title: "ab" })).toMatch(/Title/);
  expect(formProblems(null)).toMatch(/not ready/);
});

test("controlled observations require an explicit request and default to an unverified domain", async () => {
  const { buildSpec } = await import("../../lib/candidates/spec");
  const form = defaultForm(defaults)!;
  expect(form.controlledObservation).toBe(false);
  expect((buildSpec(form, defaults).adoption as Record<string, unknown>).observation_domain).toBe("UNVERIFIED");
  expect((buildSpec({ ...form, controlledObservation: true }, defaults).adoption as Record<string, unknown>).observation_domain).toBe("CONTROLLED_SYNTHETIC_STABLE_DIRECTION");
});
