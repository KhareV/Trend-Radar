"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { usePathname } from "next/navigation";

const UNIFIED = process.env.NEXT_PUBLIC_TR_UNIFIED === "1";
const unifiedLinks = [
  { href: "/", label: "Market" }, { href: "/sectors", label: "Sectors" }, { href: "/compare", label: "Compare" }, { href: "/watchlist", label: "Watchlist" },
  { href: "/ask", label: "Ask" }, { href: "/forecasts", label: "Forecasts" }, { href: "/research", label: "Research" }, { href: "/docs", label: "Methodology" },
];
const fullLinks = [
  { href: "/", label: "Market" },
  { href: "/#discover", label: "Discover" },
  ...(process.env.NEXT_PUBLIC_TR_V2_ENABLED === "1" && process.env.NEXT_PUBLIC_TR_PERSONAL_STOCKS !== "1" ? [{ href: "/#advanced-screener", label: "Advanced screen" }] : []),     // the rule screener needs rights-cleared data
  { href: "/sectors", label: "Sectors" },
  ...(process.env.NEXT_PUBLIC_TR_V2_ENABLED === "1" && process.env.NEXT_PUBLIC_TR_V2_RELATIONSHIPS === "1" ? [{ href: "/relationships", label: "Relationships" }] : []),
  { href: "/compare", label: "Compare" },
  ...(process.env.NEXT_PUBLIC_TR_V2_ENABLED === "1" && process.env.NEXT_PUBLIC_TR_V2_CONTEXT === "1" ? [{ href: "/sources", label: "Sources" }] : []),
  { href: "/watchlist", label: "Watch" },
  ...(process.env.NEXT_PUBLIC_TR_V2_ENABLED === "1" && process.env.NEXT_PUBLIC_TR_V2_MONITOR === "1" ? [{ href: "/monitor", label: "Monitor" }] : []),
  ...(process.env.NEXT_PUBLIC_TR_V2_ENABLED === "1" && process.env.NEXT_PUBLIC_TR_V2_REPLAY === "1" ? [{ href: "/replay", label: "Replay" }] : []),
  ...(process.env.NEXT_PUBLIC_TR_V2_ENABLED === "1" && process.env.NEXT_PUBLIC_TR_V2_EVENT_STUDIES === "1" ? [{ href: "/event-studies", label: "Event studies" }] : []),
  ...(process.env.NEXT_PUBLIC_TR_V2_ENABLED === "1" && process.env.NEXT_PUBLIC_TR_V2_CANDIDATES === "1" ? [{ href: "/candidates", label: "Candidate models" }] : []),
  ...(process.env.NEXT_PUBLIC_TR_V2_ENABLED === "1" && process.env.NEXT_PUBLIC_TR_V2_OPS === "1" ? [{ href: "/ops", label: "Local operations" }] : []),
  { href: "/docs", label: "Methodology" },
  ...(process.env.NEXT_PUBLIC_TR_V2_ENABLED === "1" && process.env.NEXT_PUBLIC_TR_V2_ASSISTANT === "1" ? [{ href: "/ask", label: "Ask TrendRadar" }] : []),
];
const links = UNIFIED ? unifiedLinks : fullLinks;
const labEnabled = !UNIFIED && process.env.NEXT_PUBLIC_TR_V2_ENABLED === "1" && process.env.NEXT_PUBLIC_TR_V2_LAB === "1";

export default function PrimaryNav() {
  const pathname = usePathname();
  const [compact, setCompact] = useState(false);
  useEffect(() => {
    let saved = false;
    try { saved = localStorage.getItem("trendradar.density") === "compact"; } catch { /* Browser storage is optional. */ }
    setCompact(saved);
    document.documentElement.dataset.density = saved ? "compact" : "comfortable";
  }, []);
  function toggleDensity() {
    const next = !compact;
    setCompact(next);
    document.documentElement.dataset.density = next ? "compact" : "comfortable";
    try { localStorage.setItem("trendradar.density", next ? "compact" : "comfortable"); } catch { /* Keep in-memory preference. */ }
  }
  return <div className="relative"><nav aria-label="Primary" className="overflow-x-auto border-b border-border bg-surface">
    <div className="mx-auto flex w-max min-w-full max-w-screen-2xl items-center gap-1 px-4 py-1 text-sm">
      {links.map(link => <Link key={link.href} href={link.href}
        aria-current={(pathname === link.href || (UNIFIED && link.href === "/" && pathname.startsWith("/stock"))) && link.href !== "/#discover" ? "page" : undefined}
        className="inline-flex min-h-11 shrink-0 items-center rounded-md px-3 text-text-dim hover:bg-surface-2 hover:text-text aria-[current=page]:bg-accent/10 aria-[current=page]:text-accent"
      >{link.label}</Link>)}
      {labEnabled ? <Link href="/research" aria-current={pathname === "/research" ? "page" : undefined} className="inline-flex min-h-11 shrink-0 items-center rounded-md px-3 text-text-dim hover:bg-surface-2 hover:text-text aria-[current=page]:bg-accent/10 aria-[current=page]:text-accent">Research lab</Link>
        : process.env.NEXT_PUBLIC_TR_PERSONAL === "1" ? null : <span aria-disabled="true" title="Research history requires approved point-in-time data" className="inline-flex min-h-11 shrink-0 items-center px-3 text-muted">Research · unavailable</span>}
      <button type="button" aria-pressed={compact} onClick={toggleDensity} className="inline-flex min-h-11 shrink-0 items-center rounded-md border border-border px-3 text-text-dim hover:text-text">Compact tables</button>
    </div>
  </nav><span aria-hidden="true" className="pointer-events-none absolute inset-y-0 right-0 w-10 bg-gradient-to-l from-surface to-transparent md:hidden" /></div>;
}
