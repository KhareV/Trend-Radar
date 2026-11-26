import { NextResponse, type NextRequest } from "next/server";
import { assistantNamespace } from "./lib/assistant/featureGate";
import { operationalPath, localFixtureRequest } from "./lib/opsBoundary";

/** Runs before generic rewrites, including encoded/case-varied API paths. */
export function proxy(request: NextRequest) {
  const enabled = process.env.NEXT_PUBLIC_TR_V2_ENABLED === "1" && process.env.NEXT_PUBLIC_TR_V2_ASSISTANT === "1";
  if (!enabled && assistantNamespace(request.nextUrl.pathname)) {
    return NextResponse.json(
      { detail: { schema_version: "P19_V1", code: "ASSISTANT_DISABLED" } },
      { status: 403, headers: { "Cache-Control": "no-store" } },
    );
  }
  const parsed = operationalPath(request.nextUrl.pathname);
  const opsEnabled = process.env.NEXT_PUBLIC_TR_V2_ENABLED === "1" && process.env.NEXT_PUBLIC_TR_V2_OPS === "1";
  if ((parsed.ambiguous && parsed.path.startsWith("/api")) || (!opsEnabled && (parsed.path === "/api/v2/ops" || parsed.path.startsWith("/api/v2/ops/")))) {
    return NextResponse.json({ detail: { schema_version: "P20_V1", code: parsed.ambiguous ? "AMBIGUOUS_PATH" : "OPS_DISABLED" } }, { status: parsed.ambiguous ? 400 : 403, headers: { "Cache-Control": "no-store" } });
  }
  if (parsed.path === "/api" || parsed.path.startsWith("/api/")) {
    const headers = new Headers(request.headers);
    // A browser-supplied capability is never forwarded as server authority.
    headers.delete("x-tr-ops-fixture");
    headers.delete("x-tr-local-listener-proof");
    if (process.env.TR_OPS_FIXTURE_MODE === "1" && process.env.TR_OPS_FIXTURE_CAPABILITY) {
      const listenerProof = process.env.TR_OPS_LISTENER_PROOF;
      if (!listenerProof || request.headers.get("x-tr-local-listener-proof") !== listenerProof || !localFixtureRequest(request.nextUrl, request.headers.get("host"), request.headers.get("origin"), request.headers.get("sec-fetch-site"))) {
        return NextResponse.json({ detail: { schema_version: "P20_V1", code: "PUBLIC_PROXY_BLOCKED" } }, { status: 403, headers: { "Cache-Control": "no-store" } });
      }
      headers.set("x-tr-ops-fixture", process.env.TR_OPS_FIXTURE_CAPABILITY);
    }
    return NextResponse.next({ request: { headers } });
  }
  return NextResponse.next();
}

// A literal /api matcher can miss casing/encoding accepted by later rewrites.
export const config = { matcher: "/:path*" };
