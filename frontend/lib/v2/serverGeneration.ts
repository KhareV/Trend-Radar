/** Server-only helper: the verified private snapshot generation used for offline fallback in v2 routes. */
import { connection } from "next/server";
import type { CompleteGeneration } from "./contracts";
import { loadSnapshot } from "./snapshot";
import { privateSnapshotTransport } from "./snapshotServer";

export function evidenceEnabled(): boolean {
  return process.env.NEXT_PUBLIC_TR_V2_ENABLED === "1" && process.env.NEXT_PUBLIC_TR_V2_EVIDENCE === "1";
}
export async function privateSnapshotGeneration(): Promise<CompleteGeneration | null> {
  const root = process.env.TR_V2_PRIVATE_SNAPSHOT_ROOT;
  if (process.env.NEXT_PUBLIC_TR_V2_FIXTURE_MODE !== "1" || !root) return null;
  await connection();
  try { return await loadSnapshot(privateSnapshotTransport(root)); }
  catch { return null; /* A broken or inaccessible private bundle stays explicitly unavailable. */ }
}
