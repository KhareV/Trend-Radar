import { notFound } from "next/navigation";
import AssistantClient from "@/components/assistant/AssistantClient";
import AskClient from "@/components/copilot/AskClient";

export const metadata = { title: "Ask TrendRadar" };
/** Unified product: the Groq research copilot over your saved scan (components/copilot). Otherwise the original P19 fixture assistant, default OFF: with either flag unset the route is
 *  rewritten to a missing path (next.config.js) and this page also refuses to render, so no assistant chunk is requested and no /api/v2/assistant call is made. */
export default function AskPage() {
  if (process.env.NEXT_PUBLIC_TR_UNIFIED === "1") return <AskClient />;
  if (process.env.NEXT_PUBLIC_TR_V2_ENABLED !== "1" || process.env.NEXT_PUBLIC_TR_V2_ASSISTANT !== "1") notFound();
  return <AssistantClient />;
}
