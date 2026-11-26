import { expect, test } from "@playwright/test";
import { readFileSync, readdirSync } from "node:fs";
const read = (p: string) => readFileSync(p, "utf8");
const files = ["components/candidates", "lib/candidates"].flatMap(dir => readdirSync(dir).map(f => `${dir}/${f}`));
const components = files.filter(f => f.startsWith("components/"));
test("the candidate UI writes nothing in the browser and talks to one strict module", () => {
  for (const f of files) expect(read(f), f).not.toMatch(/localStorage|sessionStorage|indexedDB|document\.cookie|caches\.|serviceWorker/);
  for (const f of files.filter(x => x !== "lib/candidates/api.ts")) expect(read(f), f).not.toMatch(/\bfetch\(|XMLHttpRequest|sendBeacon|WebSocket|EventSource/);
  const api = read("lib/candidates/api.ts");
  expect(api).toContain('cache: "no-store"'); expect(api).toContain("/api/v2/candidates"); expect(api).not.toMatch(/"PUT"|"DELETE"|"PATCH"/); expect(api.match(/\bfetch\(/g)).toHaveLength(1);
  expect(api).toContain('"Content-Type": "application/json"');
  expect(files.map(read).join("\n")).not.toMatch(/https?:\/\//);
});
test("server text is never rendered as markup or turned into a link", () => {
  for (const f of components) expect(read(f), f).not.toMatch(/dangerouslySetInnerHTML|innerHTML|eval\(|new Function|<a\b|href=|<iframe|<script|<Link/);
});
test("the page, nav and route table require BOTH the v2 flag and the candidates flag", () => {
  expect(read("app/candidates/page.tsx")).toContain('NEXT_PUBLIC_TR_V2_ENABLED !== "1" || process.env.NEXT_PUBLIC_TR_V2_CANDIDATES !== "1"');
  expect(read("components/PrimaryNav.tsx")).toMatch(/NEXT_PUBLIC_TR_V2_ENABLED === "1" && process\.env\.NEXT_PUBLIC_TR_V2_CANDIDATES === "1" \? \[\{ href: "\/candidates", label: "Candidate models" \}\]/);
  expect(read("next.config.js")).toContain('NEXT_PUBLIC_TR_V2_ENABLED === "1" && process.env.NEXT_PUBLIC_TR_V2_CANDIDATES === "1"');
  expect(read("next.config.js")).toContain('source: "/candidates", destination: "/__candidates_disabled__"');
});
test("the permanent experimental banner, synthetic label and promotion-blocked wording are in the source", () => {
  const ui = read("components/candidates/ui.tsx"), panels = read("components/candidates/Panels.tsx"), client = read("components/candidates/CandidatesClient.tsx");
  expect(ui).toContain("EXPERIMENTAL — not a ranking. Candidate scores never change or blend into the production legacy_v1 score"); expect(ui).toContain("SYNTHETIC_EXAMPLE");
  expect(client).toContain("<Banner"); expect(panels).toContain("Promotion BLOCKED"); expect(panels).toContain("UNVERIFIED: no p-value or CI");
  expect(panels).toContain("NOT_APPLICABLE"); expect(files.map(read).join("\n")).not.toMatch(/non-gating|not gating/i); expect(client).toContain("Evaluate once");
  expect(files.map(read).join("\n")).not.toMatch(/\bwill (outperform|beat the market)|predicts? (future )?returns|buy signal|recommendation to (buy|sell)/i);
});
