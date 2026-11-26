import type { Metadata } from "next";
import StockClient from "./StockClient";
import V2StockClient from "./V2StockClient";
import { evidenceEnabled, privateSnapshotGeneration } from "@/lib/v2/serverGeneration";

interface PageProps { params: Promise<{ ticker: string }> }

/** A malformed percent-escape in the URL must not crash the page; the raw text is used instead. */
function decode(value: string): string {
  try { return decodeURIComponent(value); } catch { return value; }
}

// The page body is rendered client-side so the offline fallbacks
// (browser cache → committed static snapshot) apply — stock pages keep
// working on Vercel even while the backend laptop is off.
export async function generateMetadata({ params }: PageProps): Promise<Metadata> {
  const ticker = decode((await params).ticker).toUpperCase();
  return { title: `${ticker} — TrendRadar` };
}

export default async function Page({ params }: PageProps) {
  const raw = decode((await params).ticker);
  // Existing ticker URLs keep working: the v2 client resolves a ticker or listing ID
  // against one pinned generation and never guesses when more than one listing matches.
  if (process.env.NEXT_PUBLIC_TR_UNIFIED !== "1" && evidenceEnabled()) return <V2StockClient alias={raw} snapshotGeneration={await privateSnapshotGeneration()} />;
  return <StockClient ticker={raw.toUpperCase()} />;
}
