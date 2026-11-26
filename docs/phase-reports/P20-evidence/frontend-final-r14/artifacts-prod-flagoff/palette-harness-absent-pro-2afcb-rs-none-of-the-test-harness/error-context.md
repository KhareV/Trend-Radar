# Instructions

- Following Playwright test failed.
- Explain why, be concise, respect Playwright best practices.
- Provide a snippet of code with the fix, if possible.

# Test info

- Name: palette-harness-absent.spec.ts >> production build: //palette-harness is a 404 and delivers none of the test harness
- Location: tests/prod-flagoff/palette-harness-absent.spec.ts:8:7

# Error details

```
Error: expect(received).toBe(expected) // Object.is equality

Expected: 404
Received: 308
```

# Test source

```ts
  1  | import { expect, test } from "@playwright/test";
  2  | 
  3  | const ORIGIN = "http://127.0.0.1:3102";
  4  | 
  5  | // The palette lifecycle harness (app/palette-harness) exists for the development test server only (NEXT_PUBLIC_TR_PALETTE_HARNESS=1).  In a production build
  6  | // served without that variable it must be a real 404 that delivers none of the harness, for every spelling of the path.
  7  | for (const path of ["/palette-harness", "/palette-harness/", "/Palette-Harness", "//palette-harness", "/palette-harness?x=1", "/palette-harness.rsc"]) {
  8  |   test(`production build: ${path} is a 404 and delivers none of the test harness`, async ({ request }) => {
  9  |     const response = await request.get(`${ORIGIN}${path}`, { maxRedirects: 0 });
> 10 |     expect(response.status()).toBe(404);
     |                               ^ Error: expect(received).toBe(expected) // Object.is equality
  11 |     const body = await response.text();
  12 |     expect(body).not.toContain("Hide palette");
  13 |     expect(body).not.toContain("toggle-activity");
  14 |     expect(body).not.toContain("PaletteHarness");
  15 |   });
  16 | }
  17 | 
```