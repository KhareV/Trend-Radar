import OpsClient from "@/components/ops/OpsClient";

export const metadata = { title: "Local operations | TrendRadar", robots: { index: false, follow: false } };
export default function OpsPage() {
  if (process.env.NEXT_PUBLIC_TR_V2_ENABLED !== "1" || process.env.NEXT_PUBLIC_TR_V2_OPS !== "1") return null;
  return <OpsClient />;
}
