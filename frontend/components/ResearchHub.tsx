import Link from "next/link";

const ROWS: { name: string; what: string; status: string; needs: string; href?: string }[] = [
  { name: "Forecasts", what: "Forward outcomes over 5, 20 and 60 sessions, with an honest evaluation status", status: "No valid forecast yet; exploratory evaluation only", needs: "At least 3 years of adjusted daily history for the whole universe", href: "/forecasts" },
  { name: "Watchlists", what: "Stocks you follow, kept in this browser", status: "Working", needs: "Nothing", href: "/watchlist" },
  { name: "Point-in-time archive and replay", what: "Re-open the market as it was known on a past date", status: "Not available for real data", needs: "Licensed historical data with the time each value became known" },
  { name: "Research laboratory and paper backtests", what: "Pre-registered experiments with a locked test period", status: "Runs on invented fixture data only", needs: "The point-in-time archive above, with rights to research on it" },
  { name: "Event studies", what: "What stocks did around earnings, results and other events", status: "Not available for real data", needs: "A licensed events and filings source" },
  { name: "Candidate models", what: "Challengers to the technical score, judged on locked out-of-sample data", status: "Invented data only; no model has been promoted", needs: "Enough real history and a passed evaluation" },
  { name: "Company financials and context", what: "Filings, results and news tied to a stock", status: "Not available", needs: "A licensed financial-data source" },
  { name: "Alerts and catalysts", what: "Notifications when something changes", status: "Off. Nothing is sent", needs: "A reliable data refresh and your decision to enable it" },
  { name: "AI research assistant", what: "Questions answered from evidence", status: "Off", needs: "Your explicit approval, credentials and a spending cap" },
];

export default function ResearchHub() {
  return (
    <div className="space-y-5">
      <div><h1 className="text-2xl font-semibold tracking-tight">Research</h1><p className="mt-0.5 text-sm text-muted">What each research tool does for your real data, and exactly what it needs to work. Nothing here is faked.</p></div>
      <div role="region" aria-label="Research capabilities, scroll for more columns" tabIndex={0} className="overflow-x-auto rounded border border-border">
        <table className="w-full min-w-[720px] text-left text-sm">
          <caption className="sr-only">Research capabilities, their status and requirements</caption>
          <thead><tr className="border-b border-border"><th scope="col" className="p-3">Tool</th><th scope="col" className="p-3">What it does</th><th scope="col" className="p-3">Status now</th><th scope="col" className="p-3">What it needs</th></tr></thead>
          <tbody>{ROWS.map(r => (
            <tr key={r.name} className="border-b border-border align-top">
              <th scope="row" className="p-3 font-medium">{r.href ? <Link className="text-accent underline" href={r.href}>{r.name}</Link> : r.name}</th>
              <td className="p-3 text-muted">{r.what}</td><td className="p-3">{r.status}</td><td className="p-3 text-muted">{r.needs}</td>
            </tr>))}</tbody>
        </table>
      </div>
    </div>
  );
}
