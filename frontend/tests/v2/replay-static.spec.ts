import { expect, test } from "@playwright/test";
import { readFileSync, readdirSync } from "node:fs";

const read = (path: string) => readFileSync(path, "utf8");
const files = ["components/replay", "lib/replay"].flatMap(dir => readdirSync(dir).map(f => `${dir}/${f}`));

test("replay writes nothing in the browser and talks to one strict read-only client", () => {
  for (const file of files) expect(read(file), file).not.toMatch(/localStorage|sessionStorage|indexedDB|document\.cookie|caches\.|serviceWorker/);
  for (const file of files.filter(f => f.startsWith("components/"))) expect(read(file), file).not.toMatch(/\bfetch\(/);
  const api = read("lib/replay/api.ts");
  expect(api).toContain('cache: "no-store"');
  expect(api).toContain("/api/v2/replay");
  expect(api).not.toMatch(/"PUT"|"DELETE"|"PATCH"/);
  expect(files.map(read).join("\n")).not.toMatch(/https?:\/\//);
});

test("server text is never rendered as markup or turned into a link", () => {
  for (const file of files.filter(f => f.startsWith("components/"))) {
    const s = read(file);
    expect(s, file).not.toMatch(/dangerouslySetInnerHTML|innerHTML|eval\(|new Function|<a\b|href=/);
  }
});

test("the page, the nav and the route table are gated by the same two flags", () => {
  expect(read("app/replay/page.tsx")).toMatch(/NEXT_PUBLIC_TR_V2_ENABLED !== "1" \|\| process\.env\.NEXT_PUBLIC_TR_V2_REPLAY !== "1"/);
  expect(read("components/PrimaryNav.tsx")).toMatch(/NEXT_PUBLIC_TR_V2_REPLAY === "1" \? \[\{ href: "\/replay"/);
  expect(read("next.config.js")).toMatch(/replayEnabled \? \[\] : \[\{ source: "\/replay", destination: "\/__replay_disabled__" \}\]/);
});

test("the request is built from allowlisted fields and never claims validation", () => {
  const client = read("components/replay/ReplayClient.tsx");
  expect(client).toContain("as_of_utc: utc, universe_id: universe, method_id:");
  expect(client).not.toMatch(/survivorship-bias-free\b(?!.*claim)/i);
  const result = read("components/replay/ReplayResultView.tsx");
  expect(result).toContain("No survivorship-bias-free, empirically validated or forecasting claim is made");
  expect(result).toContain("Realized after the decision");
});
