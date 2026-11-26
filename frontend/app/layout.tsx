import type { Metadata } from "next";
import Link from "next/link";
import { IBM_Plex_Sans, IBM_Plex_Mono } from "next/font/google";
import { Star } from "lucide-react";
import { Analytics } from "@vercel/analytics/next";
import { SpeedInsights } from "@vercel/speed-insights/next";
import CommandPalette from "@/components/CommandPalette";
import RefreshControl from "@/components/RefreshControl";
import { OfflineProvider } from "@/lib/offline";
import PrimaryNav from "@/components/PrimaryNav";
import { ProvenanceProvider } from "@/components/ProvenanceRibbon";
import "./globals.css";

const plexSans = IBM_Plex_Sans({
  subsets:  ["latin"],
  weight:   ["400", "500", "600", "700"],
  variable: "--font-sans",
  display:  "swap",
});

const plexMono = IBM_Plex_Mono({
  subsets:  ["latin"],
  weight:   ["400", "500", "600"],
  variable: "--font-mono",
  display:  "swap",
});

const REPO_URL = "https://github.com/abeer555/Trend-Radar";

export const metadata: Metadata = {
  title:       "TrendRadar — Momentum Dashboard",
  description: "Free, rule-based swing-trading momentum screener. Educational tool only.",
};

function Logo() {
  return (
    <span className="relative inline-flex h-[22px] w-[22px] items-center justify-center">
      <svg width="22" height="22" viewBox="0 0 24 24" fill="none" aria-hidden="true">
        <circle cx="12" cy="12" r="10" stroke="#4f8eff" strokeOpacity="0.25" strokeWidth="1.5" />
        <circle cx="12" cy="12" r="5.5" stroke="#4f8eff" strokeOpacity="0.55" strokeWidth="1.5" />
        <path d="M12 12 L18.5 5.5" stroke="#4f8eff" strokeWidth="1.8" strokeLinecap="round" />
        <circle cx="16.2" cy="7.8" r="1.8" fill="#2fd672" />
      </svg>
    </span>
  );
}

export default function RootLayout({ children }: { children: React.ReactNode }) {
  // An assistant-enabled build can receive private analyst context after any
  // navigation. Do not load third-party telemetry anywhere in that build.
  // No third-party analytics scripts in the assistant/ops privacy mode, or when the personal workstation launcher sets NEXT_PUBLIC_TR_NO_TELEMETRY=1 (a private local tool must not call out).
  const assistantPrivacyMode = process.env.NEXT_PUBLIC_TR_NO_TELEMETRY === "1" || (process.env.NEXT_PUBLIC_TR_V2_ENABLED === "1" && (process.env.NEXT_PUBLIC_TR_V2_ASSISTANT === "1" || process.env.NEXT_PUBLIC_TR_V2_OPS === "1"));
  return (
    <html lang="en" className={`${plexSans.variable} ${plexMono.variable}`}>
      <body className="flex min-h-screen flex-col bg-bg font-sans text-text antialiased">
        <OfflineProvider>
        <ProvenanceProvider>
        <a href="#main-content" className="sr-only focus:not-sr-only focus:absolute focus:left-4 focus:top-2 focus:z-[100] focus:rounded focus:bg-accent focus:px-4 focus:py-2 focus:text-bg">Skip to main content</a>
        <nav aria-label="Site" className="sticky top-0 z-50 border-b border-border/70 bg-surface/70 backdrop-blur-xl backdrop-saturate-150">
          <div className="mx-auto flex h-14 w-full max-w-screen-2xl items-center justify-between gap-3 px-4">
            <Link href="/" className="flex items-center gap-2.5 shrink-0">
              <Logo />
              <span className="text-[15px] font-semibold tracking-tightest text-text">
                TrendRadar
              </span>
              <span className="hidden rounded-full border border-border bg-surface-2 px-2 py-0.5 text-[10px] font-medium uppercase tracking-wider text-muted lg:block">
                Momentum
              </span>
            </Link>

            <div className="flex items-center gap-1.5 md:gap-2">
              {process.env.NEXT_PUBLIC_TR_V2_ENABLED !== "1" && <><RefreshControl /><CommandPalette /></>}

              <Link
                href="/watchlist"
                className="inline-flex items-center gap-1 rounded-md px-3 py-1.5 text-sm text-text-dim transition-colors hover:bg-surface-2 hover:text-gold"
                title="Your watchlist"
              >
                <Star className="h-4 w-4" />
                <span className="hidden xl:inline">Watchlist</span>
              </Link>

              <a
                href={REPO_URL}
                target="_blank"
                rel="noopener noreferrer"
                className="inline-flex items-center gap-1.5 rounded-md px-2.5 py-1.5 text-sm text-text-dim transition-colors hover:bg-surface-2 hover:text-text"
                title="View source on GitHub"
              >
                <svg
                  aria-hidden="true"
                  className="h-4 w-4"
                  fill="currentColor"
                  viewBox="0 0 24 24"
                >
                  <path d="M12 .75a11.25 11.25 0 0 0-3.56 21.92c.56.1.77-.24.77-.54v-2.1c-3.14.68-3.8-1.33-3.8-1.33-.51-1.3-1.25-1.65-1.25-1.65-1.02-.7.08-.69.08-.69 1.13.08 1.73 1.16 1.73 1.16 1 .1.99 1.94 3.2 1.37.1-.72.39-1.2.71-1.48-2.51-.29-5.15-1.26-5.15-5.6 0-1.24.44-2.25 1.16-3.04-.12-.29-.5-1.44.11-3 0 0 .95-.3 3.1 1.16a10.75 10.75 0 0 1 5.64 0c2.15-1.46 3.1-1.16 3.1-1.16.61 1.56.23 2.71.11 3 .72.79 1.16 1.8 1.16 3.04 0 4.35-2.65 5.31-5.17 5.59.4.35.76 1.04.76 2.1v3.11c0 .3.2.65.78.54A11.25 11.25 0 0 0 12 .75Z" />
                </svg>
              </a>
            </div>
          </div>
        </nav>

        <PrimaryNav />

        <main id="main-content" tabIndex={-1} className="mx-auto w-full max-w-screen-2xl flex-1 px-4 py-6">{children}</main>

        {!assistantPrivacyMode && <><Analytics /><SpeedInsights /></>}

        <footer className="mt-16 border-t border-border/60 bg-surface/40">
          <div className="mx-auto w-full max-w-screen-2xl px-4 py-10 text-xs leading-relaxed text-muted">
            <div className="grid gap-8 md:grid-cols-3">
              <div>
                <p className="font-semibold text-text">TrendRadar</p>
                <p className="mt-2 max-w-sm">
                  {process.env.NEXT_PUBLIC_TR_UNIFIED === "1"
                    ? "A rule-based momentum screener for NSE stocks, running on your own saved scan. The data source's terms are undocumented: personal local viewing only."
                    : "A rule-based momentum screener for a legacy configured universe. Current membership and source rights have not been verified."}
                </p>
              </div>
              <div>
                <p className="font-semibold text-text-dim">Educational Tool — Not Investment Advice</p>
                <p className="mt-2 max-w-sm">
                  All signals are rule-based and historical. Past performance does not
                  predict future results. This tool does not recommend buying or selling
                  securities.
                </p>
              </div>
              <div>
                <p className="font-semibold text-text-dim">Regulatory note</p>
                <p className="mt-2 max-w-sm">
                  India users: sharing stock recommendations publicly may require SEBI
                  Research Analyst (RA) or Investment Adviser (IA) registration under
                  SEBI (Research Analysts) Regulations, 2014.
                </p>
              </div>
            </div>
            <div className="mt-8 flex flex-wrap items-center justify-between gap-2 border-t border-border/50 pt-6 text-muted-2">
              <span>Indian equity research · Verify source and membership dates</span>
              <span>New scans require operator authorization and data-use approval</span>
            </div>
          </div>
        </footer>
        </ProvenanceProvider>
        </OfflineProvider>
      </body>
    </html>
  );
}
