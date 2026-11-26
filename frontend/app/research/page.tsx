import Link from "next/link";
import LabClient from "@/components/lab/LabClient";
import ResearchHub from "@/components/ResearchHub";

export const metadata = { title: "Research laboratory" };
export default function ResearchPage() {
  if (process.env.NEXT_PUBLIC_TR_UNIFIED === "1") return <ResearchHub />;        // unified: an honest map of the research tools and what each needs, not an empty lab
  if (process.env.NEXT_PUBLIC_TR_V2_ENABLED !== "1" || process.env.NEXT_PUBLIC_TR_V2_LAB !== "1") return <section className="space-y-3"><h1 className="text-2xl font-semibold">Research laboratory unavailable</h1><p>The research laboratory is disabled. Nothing was requested.</p></section>;
  return <><LabClient />{process.env.NEXT_PUBLIC_TR_V2_EVENT_STUDIES === "1" && <p className="mt-4"><Link href="/event-studies" className="text-accent underline">Explore event studies</Link></p>}</>;
}
