import MonitorClient from "@/components/monitor/MonitorClient";

export const metadata = { title: "Monitor" };
export default function MonitorPage() {
  if (process.env.NEXT_PUBLIC_TR_V2_ENABLED !== "1" || process.env.NEXT_PUBLIC_TR_V2_MONITOR !== "1") return <section className="space-y-3"><h1 className="text-2xl font-semibold">Monitor unavailable</h1><p>Monitoring is disabled. Nothing was requested.</p></section>;
  return <MonitorClient />;
}
