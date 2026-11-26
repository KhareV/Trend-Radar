import HomeClient from "./HomeClient";
import V2ServingClient from "./V2ServingClient";
import { loadSnapshot } from "@/lib/v2/snapshot";
import { privateSnapshotTransport } from "@/lib/v2/snapshotServer";
import type { CompleteGeneration } from "@/lib/v2/contracts";
import { connection } from "next/server";
import type { Metadata } from "next";

export const metadata: Metadata = { title: "Market — TrendRadar" };

// The leaderboard is rendered client-side so the offline fallbacks
// (browser cache → committed static snapshot) apply — the page works on
// Vercel even while the backend laptop is off.
export default async function Page() {
  if (process.env.NEXT_PUBLIC_TR_V2_ENABLED !== "1" || process.env.NEXT_PUBLIC_TR_UNIFIED === "1") return <HomeClient />;      // unified: the original dashboard, on v2 data
  let snapshotGeneration: CompleteGeneration | null = null;
  const root = process.env.TR_V2_PRIVATE_SNAPSHOT_ROOT;
  if (process.env.NEXT_PUBLIC_TR_V2_FIXTURE_MODE === "1" && root) {
    await connection();
    try { snapshotGeneration = await loadSnapshot(privateSnapshotTransport(root)); }
    catch { /* Broken or inaccessible private bundle remains explicitly unavailable. */ }
  }
  return <V2ServingClient snapshotGeneration={snapshotGeneration} />;
}
