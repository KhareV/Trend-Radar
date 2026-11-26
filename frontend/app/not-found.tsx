import type { Metadata } from "next";
import Link from "next/link";

export const metadata: Metadata = { title: "Page not found — TrendRadar" };

export default function NotFound() {
  return (
    <div className="flex flex-col items-center justify-center py-32 text-center">
      <p aria-hidden="true" className="text-6xl font-bold text-muted">404</p>
      <h1 className="mt-4 text-xl font-semibold">Page not found</h1>
      <p className="mt-2 text-sm text-muted">
        This page, or this stock, is not in your saved scan. Check the ticker, or go back to the leaderboard.
      </p>
      <Link
        href="/"
        className="mt-6 rounded bg-accent px-4 py-2 text-sm font-medium text-bg hover:bg-accent/80"
      >
        ← Back to Leaderboard
      </Link>
    </div>
  );
}
