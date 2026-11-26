# Instructions

- Following Playwright test failed.
- Explain why, be concise, respect Playwright best practices.
- Provide a snippet of code with the fix, if possible.

# Test info

- Name: encoded-api.spec.ts >> a disabled production frontend blocks encoded assistant paths despite an active backend
- Location: tests/v2-assistant-flagoff/encoded-api.spec.ts:3:5

# Error details

```
Error: expect(received).toBe(expected) // Object.is equality

Expected: 200
Received: 403
```

# Test source

```ts
  1  | import { expect, test } from "@playwright/test";
  2  | 
  3  | test("a disabled production frontend blocks encoded assistant paths despite an active backend", async ({ request }) => {
  4  |   const backend = await request.get("http://127.0.0.1:3994/api/v2/assistant/capabilities");
> 5  |   expect(backend.status()).toBe(200);
     |                            ^ Error: expect(received).toBe(expected) // Object.is equality
  6  |   expect((await backend.json()).state).toBe("ENABLED_FIXTURE");
  7  |   for (const path of ["/api/v2/assistant/capabilities", "/api/v2/%61ssistant/capabilities", "/api/v2/ass%69stant/capabilities", "/api/v2/%2561ssistant/capabilities", "/API/v2/assistant/capabilities", "/api/v%32/assistant/capabilities", "/api%2fv2%2fassistant/capabilities", "/api/v2/assistant%2fcapabilities", "/api/v2/assistant%5ccapabilities", "/api/v2/x/%252e%252e/assistant/capabilities"]) {
  8  |     const response = await request.get(path);
  9  |     expect(response.status(), path).toBe(403);
  10 |     expect(await response.json(), path).toEqual({ detail: { schema_version: "P19_V1", code: "ASSISTANT_DISABLED" } });
  11 |     expect(response.headers()["cache-control"]).toContain("no-store");
  12 |   }
  13 |   for (const path of ["/api/v2/assistant/plan", "/api/v2/%61ssistant/plan", "/api/v2/ass%69stant/plan"]) {
  14 |     const response = await request.post(path, { data: { question: "Which names screen well?", mode: "DISCOVER" } });
  15 |     expect(response.status(), path).toBe(403);
  16 |     expect((await response.json()).detail.code).toBe("ASSISTANT_DISABLED");
  17 |   }
  18 |   expect((await request.get("/ask")).status()).toBe(404);
  19 | });
  20 | 
```