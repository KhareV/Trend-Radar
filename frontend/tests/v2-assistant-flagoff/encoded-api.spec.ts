import { expect, test } from "@playwright/test";

test("a disabled production frontend blocks encoded assistant paths despite an active backend", async ({ request }) => {
  const direct = await request.get("http://127.0.0.1:3994/api/v2/assistant/capabilities");
  expect(direct.status()).toBe(403);
  const backend = await request.get("http://127.0.0.1:3994/api/v2/assistant/capabilities", {
    headers: { "X-TR-Ops-Fixture": process.env.TR_OPS_FIXTURE_CAPABILITY! },
  });
  expect(backend.status()).toBe(200);
  expect((await backend.json()).state).toBe("ENABLED_FIXTURE");
  for (const path of ["/api/v2/assistant/capabilities", "/api/v2/%61ssistant/capabilities", "/api/v2/ass%69stant/capabilities", "/api/v2/%2561ssistant/capabilities", "/API/v2/assistant/capabilities", "/api/v%32/assistant/capabilities", "/api%2fv2%2fassistant/capabilities", "/api/v2/assistant%2fcapabilities", "/api/v2/assistant%5ccapabilities", "/api/v2/x/%252e%252e/assistant/capabilities"]) {
    const response = await request.get(path);
    expect(response.status(), path).toBe(403);
    expect(await response.json(), path).toEqual({ detail: { schema_version: "P19_V1", code: "ASSISTANT_DISABLED" } });
    expect(response.headers()["cache-control"]).toContain("no-store");
  }
  for (const path of ["/api/v2/assistant/plan", "/api/v2/%61ssistant/plan", "/api/v2/ass%69stant/plan"]) {
    const response = await request.post(path, { data: { question: "Which names screen well?", mode: "DISCOVER" } });
    expect(response.status(), path).toBe(403);
    expect((await response.json()).detail.code).toBe("ASSISTANT_DISABLED");
  }
  expect((await request.get("/ask")).status()).toBe(404);
});
