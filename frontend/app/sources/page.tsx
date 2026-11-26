import type { Metadata } from "next";
import { notFound } from "next/navigation";
import V2SourcesClient from "./V2SourcesClient";

export const metadata: Metadata = { title: "Data sources and rights — TrendRadar" };

/** The context-sources view exists only when explicitly enabled; otherwise the route does not exist. */
export default function Page() {
  if (process.env.NEXT_PUBLIC_TR_V2_ENABLED !== "1" || process.env.NEXT_PUBLIC_TR_V2_CONTEXT !== "1") notFound();
  return <V2SourcesClient />;
}
