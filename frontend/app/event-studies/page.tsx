import EventStudyClient from "@/components/event-study/EventStudyClient";
import { notFound } from "next/navigation";
export const metadata = { title: "Event studies" };
export default function EventStudiesPage() {
  if (process.env.NEXT_PUBLIC_TR_V2_ENABLED !== "1" || process.env.NEXT_PUBLIC_TR_V2_EVENT_STUDIES !== "1") notFound();
  return <EventStudyClient />;
}
