import ReplayClient from "@/components/replay/ReplayClient";

export const metadata = { title: "Historical replay" };
export default function ReplayPage() {
  if (process.env.NEXT_PUBLIC_TR_V2_ENABLED !== "1" || process.env.NEXT_PUBLIC_TR_V2_REPLAY !== "1") return <section className="space-y-3"><h1 className="text-2xl font-semibold">Historical replay unavailable</h1><p>Replay is disabled. Nothing was requested.</p></section>;
  return <ReplayClient />;
}
