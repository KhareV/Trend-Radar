import { expect, test } from "@playwright/test";
import { spawnSync } from "node:child_process";
import { NextRequest } from "next/server";
import { localFixtureRequest } from "../../lib/opsBoundary";
import { proxy } from "../../proxy";

test("literal percent listing pages reach their unresolved UI while ambiguous APIs fail closed", async () => {
  const prior = { enabled: process.env.NEXT_PUBLIC_TR_V2_ENABLED, assistant: process.env.NEXT_PUBLIC_TR_V2_ASSISTANT };
  process.env.NEXT_PUBLIC_TR_V2_ENABLED = "1";
  process.env.NEXT_PUBLIC_TR_V2_ASSISTANT = "1";
  try {
  const page = proxy(new NextRequest("http://127.0.0.1:3122/stock/100%25"));
  expect(page.headers.get("x-middleware-next")).toBe("1");
  const api = proxy(new NextRequest("http://127.0.0.1:3122/api/%25"));
  expect(api.status).toBe(400);
  expect((await api.json()).detail.code).toBe("AMBIGUOUS_PATH");
  for (const path of ["/%61pi/v2/ops/%ZZ", "/%61pi/%25ZZ", "/%2561pi/v2/ops/%ZZ", "/%2fapi/v2/ops/%ZZ", "/%5capi/v2/ops/%ZZ", "/%2e/api/v2/ops/%ZZ"]) {
    const hidden = proxy(new NextRequest(`http://127.0.0.1:3122${path}`));
    expect(hidden.status).toBe(400);
    expect((await hidden.json()).detail.code).toBe("AMBIGUOUS_PATH");
  }
  } finally {
    if (prior.enabled === undefined) delete process.env.NEXT_PUBLIC_TR_V2_ENABLED; else process.env.NEXT_PUBLIC_TR_V2_ENABLED = prior.enabled;
    if (prior.assistant === undefined) delete process.env.NEXT_PUBLIC_TR_V2_ASSISTANT; else process.env.NEXT_PUBLIC_TR_V2_ASSISTANT = prior.assistant;
  }
});

test("Next dev URL normalization retains the exact local Host and Origin port boundary", () => {
  const url = new URL("http://localhost:3122/api/v2/ops/health");
  expect(localFixtureRequest(url, "127.0.0.1:3122", null, "same-origin")).toBe(true);
  expect(localFixtureRequest(url, "127.0.0.1:3122", "http://127.0.0.1:3122", "same-origin")).toBe(true);
  for (const [host, origin, site] of [
    ["127.0.0.1:3122", "null", "same-origin"],
    ["127.0.0.1:3122", "http://evil.example", "same-origin"],
    ["127.0.0.1:3122", "http://127.0.0.1:3123", "same-origin"],
    ["evil.example:3122", null, "same-origin"],
    ["127.0.0.1:3123", null, "same-origin"],
    ["127.0.0.1:3122", "http://127.0.0.1:3122", "cross-site"],
  ] as const) expect(localFixtureRequest(url, host, origin, site)).toBe(false);
});

test("the local listener refuses a public bind before starting Next", () => {
  const result = spawnSync(process.execPath, ["local-server.mjs", "dev", "--hostname", "0.0.0.0", "--port", "3129"], { cwd: process.cwd(), encoding: "utf8", timeout: 10_000 });
  expect(result.status).not.toBe(0);
  expect(result.stderr).toContain("P20_LOCAL_LISTENER_ARGUMENT_REFUSED");
  expect(result.stdout).not.toContain("Local fixture server");
});

test("proxy without valid local listener proof cannot inject fixture authority", async () => {
  const prior = Object.fromEntries(["NEXT_PUBLIC_TR_V2_ENABLED", "NEXT_PUBLIC_TR_V2_OPS", "TR_OPS_FIXTURE_MODE", "TR_OPS_FIXTURE_CAPABILITY", "TR_OPS_LISTENER_PROOF"].map(k => [k, process.env[k]]));
  Object.assign(process.env, { NEXT_PUBLIC_TR_V2_ENABLED: "1", NEXT_PUBLIC_TR_V2_OPS: "1", TR_OPS_FIXTURE_MODE: "1", TR_OPS_FIXTURE_CAPABILITY: "private_fixture_capability_never_return", TR_OPS_LISTENER_PROOF: "server-only-proof" });
  try {
    for (const headers of [{ host: "127.0.0.1:3122" }, { host: "127.0.0.1:3122", "x-tr-local-listener-proof": "forged", "x-tr-ops-fixture": "forged" }] as Record<string, string>[]) {
      const response = proxy(new NextRequest("http://127.0.0.1:3122/api/v2/ops/health", { headers }));
      expect(response.status).toBe(403);
      expect(await response.json()).toEqual({ detail: { schema_version: "P20_V1", code: "PUBLIC_PROXY_BLOCKED" } });
      expect([...response.headers.values()].join(" ")).not.toContain("private_fixture_capability_never_return");
    }
  } finally { for (const [k, v] of Object.entries(prior)) if (v === undefined) delete process.env[k]; else process.env[k] = v; }
});
