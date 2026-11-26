import Link from "next/link";

/** Context has its own source clocks and never changes the quantitative screen. */
export default function RelationshipBridge({ entity = "macro:crude", asKnown, scanRunId, manifest }: { entity?: string; asKnown?: string; scanRunId?: string; manifest?: string }) {
  if (process.env.NEXT_PUBLIC_TR_V2_ENABLED !== "1" || process.env.NEXT_PUBLIC_TR_V2_RELATIONSHIPS !== "1") return null;
  const params = new URLSearchParams({ entity_id: entity });
  if (asKnown) params.set("as_known_at", asKnown);
  if (scanRunId && manifest) { params.set("scan_run_id", scanRunId); params.set("manifest_sha256", manifest); }
  return <p className="break-words text-sm"><Link href={`/relationships?${params}`} className="inline-flex min-h-11 items-center text-accent underline">Explore macro and sector relationships</Link><span className="block text-muted">Synthetic scenario hypotheses and sourced issuer exposures are separate. Effect and materiality are unestimated; legacy_v1 is unchanged.</span></p>;
}
