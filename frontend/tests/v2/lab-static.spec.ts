import { expect, test } from "@playwright/test";
import { readFileSync, readdirSync } from "node:fs";

const read = (path: string) => readFileSync(path, "utf8");
const files = ["components/lab", "lib/lab"].flatMap(dir => readdirSync(dir).map(f => `${dir}/${f}`));
const components = files.filter(f => f.startsWith("components/"));

test("the laboratory writes nothing in the browser and talks to one strict module", () => {
  for (const file of files) expect(read(file), file).not.toMatch(/localStorage|sessionStorage|indexedDB|document\.cookie|caches\.|serviceWorker/);
  for (const file of files.filter(f => f !== "lib/lab/api.ts")) expect(read(file), file).not.toMatch(/\bfetch\(|XMLHttpRequest|sendBeacon|WebSocket|EventSource/);
  const api = read("lib/lab/api.ts");
  expect(api).toContain('cache: "no-store"'); expect(api).toContain("/api/v2/research"); expect(api).not.toMatch(/"PUT"|"DELETE"|"PATCH"/);
  expect(api.match(/\bfetch\(/g)).toHaveLength(1);
  expect(files.map(read).join("\n")).not.toMatch(/https?:\/\//);
});

test("server text is never rendered as markup or turned into a link", () => {
  for (const file of components) expect(read(file), file).not.toMatch(/dangerouslySetInnerHTML|innerHTML|eval\(|new Function|<a\b|href=|<iframe|<script/);
  const download = read("lib/lab/download.ts");                                   // the one place a link element exists: a blob URL made from bytes already in memory
  expect(download).toContain("URL.createObjectURL"); expect(download).not.toMatch(/innerHTML|dangerouslySetInnerHTML/);
  expect(files.filter(f => f !== "lib/lab/download.ts").map(read).join("\n")).not.toMatch(/\.href\s*=|setAttribute\("href"/);
});

test("the page, the nav and the route table are gated by the same two flags", () => {
  expect(read("app/research/page.tsx")).toMatch(/NEXT_PUBLIC_TR_V2_ENABLED !== "1" \|\| process\.env\.NEXT_PUBLIC_TR_V2_LAB !== "1"/);
  expect(read("components/PrimaryNav.tsx")).toMatch(/NEXT_PUBLIC_TR_V2_ENABLED === "1" && process\.env\.NEXT_PUBLIC_TR_V2_LAB === "1"/);
  expect(read("components/PrimaryNav.tsx")).toContain('href="/research"'); expect(read("components/PrimaryNav.tsx")).toContain("Research · unavailable");
  // the same two flags, OR the unified personal product (where /research is the research hub that states what each tool needs); never any other condition
  expect(read("next.config.js")).toMatch(/labEnabled = \(process\.env\.NEXT_PUBLIC_TR_V2_ENABLED === "1" && process\.env\.NEXT_PUBLIC_TR_V2_LAB === "1"\) \|\| process\.env\.NEXT_PUBLIC_TR_UNIFIED === "1";/);
  expect(read("next.config.js")).toMatch(/labEnabled \? \[\] : \[\{ source: "\/research", destination: "\/__research_disabled__" \}\]/);
});

test("requests are built from fixed paths and allowlisted fields", () => {
  const api = read("lib/lab/api.ts");
  expect(api).toContain("body: { confirm_single_use: true }");                                          // the only body the test endpoint ever gets
  expect(api).toMatch(/EXP_ID = \/\^exp_\[0-9a-f\]\{24\}\$\//);
  expect(api).toContain("/^(TEST|t_[0-9a-f]{16})$/");
  for (const call of ["lockExperiment", "searchExperiment"]) expect(api).toContain(`export const ${call} = async (id: string`);
  const spec = read("lib/lab/spec.ts");                                                                  // the form builds the specification field by field; nothing is spread from the form
  expect(spec).toContain("research_family: f.family, mode: f.mode, primary_metric: f.metric");
  expect(spec).not.toMatch(/\.\.\.f\b|\.\.\.form\b/);
  expect(read("components/lab/LabClient.tsx")).toContain("registerExperiment(built.spec!, s)");
});

test("the wording never presents a result as a finding", () => {
  const sentence = "No claim of alpha, future returns, survivorship-bias-freedom, empirical validation or model promotion is made.";
  expect(read("components/lab/Overview.tsx")).toContain(sentence);
  const text = components.map(read).join("\n").replace(sentence, "");
  expect(text).not.toMatch(/\b(alpha|edge|profitable|profit|outperform\w*|beat the market|winning|alpha-generating)\b/i);
  expect(components.map(read).join("\n")).not.toMatch(/text-bull|text-bear|bg-bull|bg-bear|text-green|text-red|bg-green|bg-red|border-bull|border-bear/);
  expect(read("components/lab/Workflow.tsx")).toContain("cannot be re-tuned afterwards");
  expect(read("components/lab/Workflow.tsx")).toContain("<strong>once</strong>");
  expect(read("components/lab/HypothesisForm.tsx")).toContain("not an official Indian fee schedule");
  expect(read("components/lab/Overview.tsx")).toContain("SYNTHETIC_EXAMPLE");
});
