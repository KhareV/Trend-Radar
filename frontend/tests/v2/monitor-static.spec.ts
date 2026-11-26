import { expect, test } from "@playwright/test";
import { readFileSync, readdirSync } from "node:fs";

const read = (path: string) => readFileSync(path, "utf8");
const monitorFiles = ["components/monitor", "lib/monitor"].flatMap(dir => readdirSync(dir).map(f => `${dir}/${f}`));

test("browser storage is touched only by the single versioned store, never by the UI or the API client", () => {
  for (const file of monitorFiles) {
    const source = read(file);
    if (file === "lib/monitor/store.ts") continue;
    expect(source, file).not.toMatch(/localStorage|sessionStorage|indexedDB|document\.cookie|caches\.|serviceWorker/);
  }
  expect(read("lib/monitor/store.ts")).toContain("window.localStorage");
});

test("server calls go through one strict client: no raw fetch in components, every call uncacheable, no third-party host", () => {
  for (const file of monitorFiles.filter(f => f.startsWith("components/"))) expect(read(file), file).not.toMatch(/\bfetch\(/);
  const api = read("lib/monitor/api.ts");
  expect(api).toContain('cache: "no-store"');
  expect(api).toContain("/api/v2/monitor");
  expect(monitorFiles.map(read).join("\n")).not.toMatch(/https?:\/\/(?!example|hooks\.example)/);
});

test("the UI never renders server text as markup or builds a link from it", () => {
  for (const file of monitorFiles.filter(f => f.startsWith("components/"))) {
    const source = read(file);
    expect(source, file).not.toMatch(/dangerouslySetInnerHTML|innerHTML|eval\(|new Function/);
  }
  expect(read("components/monitor/Calendar.tsx")).toMatch(/href=\{`\/relationships\?entity_id=\$\{encodeURIComponent/);   // the only link built from server data is encoded and same-origin
});

test("the rule payload is built from allowlisted fields only and the local state never holds a server alert", () => {
  const rules = read("components/monitor/Rules.tsx");
  expect(rules).toContain("watchlist_id: list.id, listing_ids: ids, condition: condition()");
  const types = read("lib/monitor/types.ts");
  expect(types).not.toMatch(/alerts?:/i);                                                                                 // no alert content is persisted locally (rights are checked at read time)
});
