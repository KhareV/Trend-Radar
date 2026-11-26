import { expect, test } from "@playwright/test";

const ORIGIN = "http://127.0.0.1:3102";

// The palette lifecycle harness (app/palette-harness) exists for the development test server only (NEXT_PUBLIC_TR_V2_PALETTE_HARNESS=1, never in a production
// build).  In a production build it must answer 404 for every spelling of the path and deliver none of the harness.  Same rule as sources-disabled.spec.ts:
// a redirect (trailing-slash normalisation) is acceptable only if its target is itself a 404.
const PATHS = ["/palette-harness", "/palette-harness/", "/Palette-Harness", "//palette-harness", "/palette-harness?x=1", "/palette-harness.rsc", "/palette-harness%2f"];
const MARKERS = ["Hide palette", "Show palette", "toggle-activity", "PaletteHarness"];

test("production build: the palette test harness answers 404 for every spelling and delivers nothing of it", async ({ request }) => {
  for (const path of PATHS) {
    const response = await request.get(`${ORIGIN}${path}`, { maxRedirects: 0, failOnStatusCode: false });   // absolute, so "//x" is a path and not a host
    expect([404, 308, 307, 400], path).toContain(response.status());
    if (response.status() >= 300 && response.status() < 400) {
      const target = response.headers()["location"];
      const followed = await request.get(new URL(target ?? "/", ORIGIN).toString(), { failOnStatusCode: false });
      expect(followed.status(), `${path} -> ${target}`).toBe(404);
      const followedBody = await followed.text();
      for (const marker of MARKERS) expect(followedBody, `${path} -> ${target}`).not.toContain(marker);
    }
    const body = await response.text();
    for (const marker of MARKERS) expect(body, path).not.toContain(marker);
  }
});
