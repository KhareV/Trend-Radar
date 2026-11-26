/** @type {import('next').NextConfig} */
const BACKEND = process.env.NEXT_PUBLIC_BACKEND_URL || "http://localhost:8000";
// P20 supports disposable loopback backends only. Configuration is not an
// authorization to turn this frontend into an arbitrary URL proxy.
const backendUrl = (() => { try { return new URL(BACKEND); } catch { throw new Error("P20_LOOPBACK_BACKEND_REQUIRED"); } })();
if (backendUrl.protocol !== "http:" || !["localhost", "127.0.0.1", "[::1]"].includes(backendUrl.hostname) ||
    backendUrl.username || backendUrl.password || backendUrl.search || backendUrl.hash || backendUrl.pathname !== "/") {
  throw new Error("P20_LOOPBACK_BACKEND_REQUIRED");
}

const nextConfig = {
  reactStrictMode: true,
  logging: false,
  // P18 searches and locked tests run for tens of seconds to minutes on the server; the default 30 s rewrite-proxy timeout would reset those connections.
  experimental: { proxyTimeout: 600_000 },
  // P08 imports the canonical field registry from the repository's shared/
  // directory. Keep Turbopack's root at that boundary for dev and builds.
  turbopack: { root: `${__dirname}/..` },
  async rewrites() {
    // The context-sources view exists only when both flags are set. Otherwise the route is rewritten to a path that does not exist, so
    // the server answers 404 before any rendering starts (a page-level notFound() would stream a 200 behind the app loading boundary).
    const contextEnabled = process.env.NEXT_PUBLIC_TR_V2_ENABLED === "1" && process.env.NEXT_PUBLIC_TR_V2_CONTEXT === "1";
    // The P13 relationship explorer follows the same rule: no page, no chunks and no request unless both flags are set.
    const relationshipsEnabled = process.env.NEXT_PUBLIC_TR_V2_ENABLED === "1" && process.env.NEXT_PUBLIC_TR_V2_RELATIONSHIPS === "1";
    const monitorEnabled = process.env.NEXT_PUBLIC_TR_V2_ENABLED === "1" && process.env.NEXT_PUBLIC_TR_V2_MONITOR === "1";
    const replayEnabled = process.env.NEXT_PUBLIC_TR_V2_ENABLED === "1" && process.env.NEXT_PUBLIC_TR_V2_REPLAY === "1";
    const labEnabled = (process.env.NEXT_PUBLIC_TR_V2_ENABLED === "1" && process.env.NEXT_PUBLIC_TR_V2_LAB === "1") || process.env.NEXT_PUBLIC_TR_UNIFIED === "1";      // unified: /research is the research hub
    const eventStudiesEnabled = process.env.NEXT_PUBLIC_TR_V2_ENABLED === "1" && process.env.NEXT_PUBLIC_TR_V2_EVENT_STUDIES === "1";
    const candidatesEnabled = process.env.NEXT_PUBLIC_TR_V2_ENABLED === "1" && process.env.NEXT_PUBLIC_TR_V2_CANDIDATES === "1";
    const assistantEnabled = process.env.NEXT_PUBLIC_TR_V2_ENABLED === "1" && process.env.NEXT_PUBLIC_TR_V2_ASSISTANT === "1";
    const unifiedAsk = process.env.NEXT_PUBLIC_TR_UNIFIED === "1";      // unified: /ask is the Groq research copilot (the P19 fixture assistant API stays disabled)
    const opsEnabled = process.env.NEXT_PUBLIC_TR_V2_ENABLED === "1" && process.env.NEXT_PUBLIC_TR_V2_OPS === "1";
    // Test-only palette lifecycle harness (R-P20-10 regression): reachable solely on a development server started with the flag; a production build never
    // serves it, whatever the environment says. The flag is in the NEXT_PUBLIC_TR_V2_ family so the verification gates scrub it from their builds.
    const paletteHarnessEnabled = process.env.NODE_ENV !== "production" && process.env.NEXT_PUBLIC_TR_V2_PALETTE_HARNESS === "1";
    // Opt-in (the personal workstation enables it): serve the legacy `/data/*` snapshot through a path-safe route handler so its source can be a private directory
    // outside the repository, or switched off. Without the flag nothing changes: the static files in public/data are served as before.
    const legacyDataGuard = process.env.TR_LEGACY_DATA_GUARD === "1";
    return {
      beforeFiles: [
        ...(legacyDataGuard ? [{ source: "/data/:path*", destination: "/private-legacy-data/:path*" }] : []),
        ...(paletteHarnessEnabled ? [] : [{ source: "/palette-harness", destination: "/__palette_harness_disabled__" }]),
        ...(opsEnabled ? [] : [{ source: "/ops", destination: "/__ops_disabled__" }, { source: "/api/v2/ops/:path*", destination: "/ops-disabled-api/:path*" }]),
        ...(assistantEnabled ? [] : [
          ...(unifiedAsk ? [] : [{ source: "/ask", destination: "/__assistant_disabled__" }]),
          { source: "/api/v2/assistant/:path*", destination: "/assistant-disabled-api/:path*" },
        ]),
        ...(candidatesEnabled ? [] : [{ source: "/candidates", destination: "/__candidates_disabled__" }]),
        ...(eventStudiesEnabled ? [] : [{ source: "/event-studies", destination: "/__event_studies_disabled__" }]),
        ...(contextEnabled ? [] : [{ source: "/sources", destination: "/__context_sources_disabled__" }]),
        ...(relationshipsEnabled ? [] : [{ source: "/relationships", destination: "/__relationships_disabled__" }]),
        ...(monitorEnabled ? [] : [{ source: "/monitor", destination: "/__monitor_disabled__" }]),
        ...(replayEnabled ? [] : [{ source: "/replay", destination: "/__replay_disabled__" }]),
        ...(labEnabled ? [] : [{ source: "/research", destination: "/__research_disabled__" }]),
      ],
      afterFiles: [
        {
          source: "/api/:path*",
          destination: `${BACKEND}/api/:path*`,
        },
      ],
      fallback: [],
    };
  },
  async headers() {
    return [
      {
        // Existing snapshots can be replaced only through an approved
        // publication workflow; do not let a CDN/browser retain a stale copy.
        source: "/data/:path*",
        headers: [{ key: "Cache-Control", value: "no-cache" }],
      },
    ];
  },
};

module.exports = nextConfig;
