import { expect, test } from "@playwright/test";
import { readFileSync, readdirSync } from "node:fs";
const read = (p: string) => readFileSync(p, "utf8");
const files = ["components/assistant", "lib/assistant"].flatMap(dir => readdirSync(dir).map(f => `${dir}/${f}`));
const components = files.filter(f => f.startsWith("components/"));

test("the assistant UI writes nothing in the browser and has exactly two network call sites in one module", () => {
  for (const f of [...files, "app/ask/page.tsx"]) expect(read(f), f).not.toMatch(/localStorage|sessionStorage|indexedDB|document\.cookie|caches\.|serviceWorker|history\.(push|replace)State/);
  for (const f of files.filter(x => x !== "lib/assistant/api.ts")) expect(read(f), f).not.toMatch(/\bfetch\(|XMLHttpRequest|sendBeacon|WebSocket|EventSource/);
  const api = read("lib/assistant/api.ts");
  expect(api).toContain('cache: "no-store"'); expect(api).toContain('credentials: "omit"'); expect(read("lib/assistant/contract.ts")).toContain('BASE = "/api/v2/assistant"'); expect(api).toContain("BASE + path"); expect(api.match(/\bfetch\(/g)).toHaveLength(1);
  expect(api).not.toMatch(/"PUT"|"PATCH"/);
  expect(files.map(read).join("\n")).not.toMatch(/api[_-]?key\s*[:=]|["']authorization["']|bearer\s+\w|credentials:\s*"include"|x-tr-workspace|workspace[_-]?key|localhost:\d/i);
});
test("server text is never rendered as markup, executed or turned into a link", () => {
  for (const f of components) expect(read(f), f).not.toMatch(/dangerouslySetInnerHTML|innerHTML|outerHTML|insertAdjacentHTML|eval\(|new Function|<iframe|<script|<object|<embed|target="_blank"|window\.open|document\.write/);
  for (const f of files.filter(f => f !== "lib/assistant/featureGate.ts")) expect(read(f), f).not.toMatch(/https?:\/\/(?!json-schema)/);
  // This non-routable base only normalizes a pathname into a boolean refusal;
  // the network-call-site test above still excludes fetch/HTTP primitives here.
  expect(read("lib/assistant/featureGate.ts").match(/https?:\/\/[^"'\s]+/g)).toEqual(["http://local.invalid"]);
  // Anchors exist only in two places: the in-page Jump (ids built from validated ids) and the fixed workstation links.
  const withLinks = components.filter(f => /<a\b|href=|<Link/.test(read(f))).sort();
  expect(withLinks).toEqual(["components/assistant/StatusPanels.tsx", "components/assistant/ui.tsx"]);
  expect(read("components/assistant/ui.tsx")).toContain('href={`#${to}`}');
  for (const m of read("components/assistant/StatusPanels.tsx").matchAll(/href="([^"]*)"/g)) expect(m[1]).toMatch(/^\/(#advanced-screener|sectors|compare|docs)?$/);
  const answer = read("components/assistant/AnswerView.tsx");
  const jumps = answer.match(/<Jump to=/g) ?? [], safe = [...answer.matchAll(/<Jump to=\{(`claim-\$\{\w+\}`|firstAnchor\.get\(\w+\) \?\? "")\}/g)];
  expect(jumps.length).toBeGreaterThan(3); expect(safe).toHaveLength(jumps.length);                 // every in-page link targets an id that exists in the parsed answer
});
test("a citation link can only be built from an evidence id that matched the server pattern AND appears in a claim of the same response", () => {
  const c = read("lib/assistant/contract.ts");
  expect(c).toContain("evidence: /^ev_[0-9a-f]{24}$/"); expect(c).toContain("contradiction cites an item that is not in the answer"); expect(c).toContain("one evidence id with two bodies");
  expect(read("components/assistant/AnswerView.tsx")).toContain("firstAnchor");
});
test("the page, nav and route table require BOTH the v2 flag and the assistant flag; the page renders nothing otherwise", () => {
  expect(read("app/ask/page.tsx")).toContain('NEXT_PUBLIC_TR_V2_ENABLED !== "1" || process.env.NEXT_PUBLIC_TR_V2_ASSISTANT !== "1"'); expect(read("app/ask/page.tsx")).toContain("notFound()");
  expect(read("next.config.js")).toContain('NEXT_PUBLIC_TR_V2_ENABLED === "1" && process.env.NEXT_PUBLIC_TR_V2_ASSISTANT === "1"');
  expect(read("next.config.js")).toContain('source: "/ask", destination: "/__assistant_disabled__"');
  expect(read("components/PrimaryNav.tsx")).toMatch(/NEXT_PUBLIC_TR_V2_ENABLED === "1" && process\.env\.NEXT_PUBLIC_TR_V2_ASSISTANT === "1"\s*\?\s*\[\{ href: "\/ask", label: "Ask TrendRadar" \}\]/);
});
test("honest wording is in the source: synthetic, no external provider, not advice, no provider settings, fallback to the deterministic workstation", () => {
  const all = files.map(read).join("\n");
  for (const s of ["SYNTHETIC FIXTURES", "External providers: OFF", "not investment advice", "Everything below works without the assistant", "none can be configured here", "is <strong>not</strong> production authentication"]) expect(all, s).toMatch(new RegExp(s.replace(/[.*+?^${}()|[\]\\]/g, "\\$&"), "i"));
  expect(all).not.toMatch(/\bwill (outperform|beat the market|rise|fall)\b|predicts? (future )?returns|buy signal|recommendation to (buy|sell)|guaranteed/i);
  expect(all).not.toMatch(/Export|Download|saveBlob|createObjectURL/);                      // no export UI: source redistribution checks are not part of this phase
  expect(all).not.toMatch(/placeOrder|submitOrder|broker|sendNotification|addToWatchlist|saveWatchlist/i);
  expect(all).not.toMatch(/provider (settings|key)|api key|add credentials|connect (openai|anthropic)/i);
});
test("there is no control that edits a plan or sends arbitrary steps: the plan view exposes only run, delete and discard", () => {
  const plan = read("components/assistant/PlanView.tsx");
  expect(plan).not.toMatch(/<input|<textarea|<select|contentEditable/);
  expect([...plan.matchAll(/<button\b/g)]).toHaveLength(3);
  expect(read("lib/assistant/api.ts")).toContain("{ session_id: ids.session_id, plan_id: ids.plan_id }");
});
test("notes are never echoed: no component renders the notes draft or stores it outside the form field", () => {
  for (const f of components.filter(x => x !== "components/assistant/AskForm.tsx" && x !== "components/assistant/AssistantClient.tsx")) expect(read(f), f).not.toMatch(/\.notes\b(?!_received)/);
  expect(read("components/assistant/AssistantClient.tsx")).not.toMatch(/announce\([^)]*notes/);
});

test("the live spec uses no interception, no fixture file and no mock: it is the real FastAPI app behind the real Next.js server", () => {
  const live = readdirSync("tests/v2-assistant-live").filter(f => f.endsWith(".spec.ts")).map(f => read(`tests/v2-assistant-live/${f}`)).join("\n");
  expect(live.length).toBeGreaterThan(2000);
  expect(live).not.toMatch(/\.route\(|unroute|fulfill\(|installBackend|TR_P19_BROWSER_FIXTURE|readFileSync/);
  const config = read("playwright.v2-assistant-live.config.ts");
  expect(config).toContain("3994"); expect(config).toContain("3118"); expect(config).toContain('AUTO_SCAN_ON_STARTUP: "false"'); expect(config).toContain('DISABLE_SCHEDULER: "1"'); expect(config).toContain("127.0.0.1");
  expect(config).not.toMatch(/0\.0\.0\.0|API_KEY|OPENAI|ANTHROPIC/);
  expect(read("tests/v2-assistant-live/serve_assistant_fixture.py")).toContain("host=\"127.0.0.1\"");
  expect(read("playwright.v2-assistant.config.ts")).toContain("3117");
});
