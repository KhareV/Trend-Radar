import { expect, test } from "@playwright/test";
import { assistantNamespace } from "../../lib/assistant/featureGate";

test("assistant refusal covers every namespace spelling a generic proxy could decode", () => {
  for (const path of ["/api/v2/assistant", "/api/v2/assistant/plan", "/api/v2/%61ssistant/plan", "/api/v2/ass%69stant/capabilities", "/API/v2/assistant/plan", "/api/v%32/assistant/plan", "/api%2fv2%2fassistant/capabilities", "/api/v2/%2561ssistant/plan", "/api/v2/x/../assistant/answer", "/api/v2/x/%252e%252e/assistant/answer", "/api/v2/assistant%2fcapabilities", "/api/v2/assistant%5ccapabilities"])
    expect(assistantNamespace(path), path).toBe(true);
  expect(assistantNamespace("/api/v2/%61ssistant/plan%ZZ")).toBe(true);
});

test("the refusal leaves existing workstation routes and other API namespaces usable", () => {
  for (const path of ["/", "/ask", "/watchlist", "/_next/static/main.js", "/api/v2/serving/leaderboard", "/api/v2/research/capabilities", "/api/v2/assistant-other", "/api/v2/candidates/capabilities"])
    expect(assistantNamespace(path), path).toBe(false);
});
