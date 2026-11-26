import CandidatesClient from "@/components/candidates/CandidatesClient";
import { notFound } from "next/navigation";
export const metadata = { title: "Candidate models (experimental)" };
export default function CandidatesPage() {
  if (process.env.NEXT_PUBLIC_TR_V2_ENABLED !== "1" || process.env.NEXT_PUBLIC_TR_V2_CANDIDATES !== "1") notFound();
  return <CandidatesClient />;
}
