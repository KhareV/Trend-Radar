import { expect, test } from "@playwright/test";
import { createGuard } from "../../lib/assistant/guard";

test("the newest request of a kind is the only current one; an older late finish cannot apply or unlock", () => {
  const g = createGuard();
  const a = g.begin("plan"), b = g.begin("plan");
  expect(a.signal.aborted).toBe(true); expect(b.signal.aborted).toBe(false);
  expect(g.isCurrent(a)).toBe(false); expect(g.isCurrent(b)).toBe(true);
  expect(g.busy("plan")).toBe(true);
  expect(g.end(a)).toBe(false);                    // the stale `finally` ...
  expect(g.busy("plan")).toBe(true);               // ... does not unlock the newer operation
  expect(g.isCurrent(b)).toBe(true);
  expect(g.end(b)).toBe(true); expect(g.busy("plan")).toBe(false); expect(g.busy()).toBe(false);
});
test("beginning a plan supersedes its answer; kinds are independent otherwise", () => {
  const g = createGuard();
  const ans = g.begin("answer"), usage = g.begin("usage");
  const plan = g.begin("plan", ["answer"]);
  expect(ans.signal.aborted).toBe(true); expect(g.isCurrent(ans)).toBe(false);
  expect(g.isCurrent(usage)).toBe(true); expect(g.isCurrent(plan)).toBe(true);
  expect(g.busy("answer")).toBe(false); expect(g.busy("usage")).toBe(true);
});
test("invalidate ends the epoch: everything in flight is aborted and nothing started before it is current again", () => {
  const g = createGuard();
  const a = g.begin("caps"), b = g.begin("answer");
  const epoch = g.invalidate();
  expect(epoch).toBe(1); expect(a.signal.aborted && b.signal.aborted).toBe(true);
  expect(g.isCurrent(a)).toBe(false); expect(g.isCurrent(b)).toBe(false); expect(g.busy()).toBe(false);
  const c = g.begin("caps"); expect(g.isCurrent(c)).toBe(true); expect(c.epoch).toBe(1);
});
test("cancel aborts a kind without touching others; a finished request is never current twice", () => {
  const g = createGuard();
  const a = g.begin("answer"), u = g.begin("usage");
  g.cancel("answer"); expect(a.signal.aborted).toBe(true); expect(g.isCurrent(a)).toBe(false); expect(g.isCurrent(u)).toBe(true);
  expect(g.end(u)).toBe(true); expect(g.isCurrent(u)).toBe(false); expect(g.end(u)).toBe(false);
});
test("a stale success / error / finally sequence replays harmlessly (the race the old P18 hook lost)", async () => {
  const g = createGuard();
  const applied: string[] = [];
  const run = async (name: string, ms: number, fail: boolean) => {
    const t = g.begin("plan");
    try { await new Promise<void>((res, rej) => { const h = setTimeout(() => (fail ? rej(new Error(name)) : res()), ms); t.signal.addEventListener("abort", () => { clearTimeout(h); rej(new DOMException("aborted", "AbortError")); }); });
      if (g.isCurrent(t)) applied.push(`ok:${name}`); }
    catch { if (g.isCurrent(t)) applied.push(`err:${name}`); }
    finally { if (g.end(t)) applied.push(`unlock:${name}`); }
  };
  const first = run("old", 60, false), second = run("new", 10, true);
  await Promise.all([first, second]);
  expect(applied).toEqual(["err:new", "unlock:new"]);
  expect(g.busy()).toBe(false);
});
