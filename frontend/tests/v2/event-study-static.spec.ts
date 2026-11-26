import { expect, test } from "@playwright/test";
import { readFileSync, readdirSync } from "node:fs";
const read = (p: string) => readFileSync(p, "utf8");
const files = ["components/event-study", "lib/event-study"].flatMap(dir => readdirSync(dir).map(f => `${dir}/${f}`));
test("P17 has one network boundary, no browser cache, and no source markup", () => {
  for (const f of files) { const s = read(f); expect(s).not.toMatch(/localStorage|sessionStorage|indexedDB|document\.cookie|dangerouslySetInnerHTML|innerHTML|eval\(|new Function/); if (f !== "lib/event-study/api.ts") expect(s).not.toMatch(/\bfetch\(/); }
  expect(read("lib/event-study/api.ts")).toContain('cache: "no-store"');
  expect(read("lib/event-study/api.ts").match(/\bfetch\(/g)).toHaveLength(1);
});
test("P17 route and navigation require explicit feature flag", () => {
  expect(read("app/event-studies/page.tsx")).toContain('NEXT_PUBLIC_TR_V2_EVENT_STUDIES !== "1"');
  expect(read("next.config.js")).toContain('source: "/event-studies", destination: "/__event_studies_disabled__"');
  expect(read("components/PrimaryNav.tsx")).toContain('NEXT_PUBLIC_TR_V2_EVENT_STUDIES === "1"');
});
test("single-use confirmation and synthetic restrictions are visible", () => {
  const s = read("components/event-study/EventStudyClient.tsx");
  for (const wording of ["SYNTHETIC EXAMPLE", "association is not causation", "No validated prediction", "UNVERIFIED", "TEST_RESERVED", "INVALIDATED", "ConfirmTest"]) expect(s).toContain(wording);
  expect(read("lib/event-study/api.ts")).toContain("confirm_single_use: true");
});
