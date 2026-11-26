import ForecastsClient from "@/components/forecast/ForecastsClient";

export const metadata = { title: "Forecasts — TrendRadar" };
export default function ForecastsPage() {
  return (
    <div className="space-y-5">
      <div><h1 className="text-2xl font-semibold tracking-tight">Forecasts</h1><p className="mt-0.5 text-sm text-muted">What can honestly be forecast from your data, and what cannot yet.</p></div>
      <ForecastsClient />
    </div>
  );
}
