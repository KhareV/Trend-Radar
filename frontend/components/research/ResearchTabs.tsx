"use client";

import { useRef, useState } from "react";

export type ResearchSection = "technical" | "financials" | "events" | "governance" | "risk" | "evidence";
const SECTIONS: ReadonlyArray<{ id: ResearchSection; label: string }> = [
  { id: "technical", label: "Technical" },
  { id: "financials", label: "Financials" },
  { id: "events", label: "Events" },
  { id: "governance", label: "Governance / Ownership" },
  { id: "risk", label: "Risk" },
  { id: "evidence", label: "Evidence" },
];

export default function ResearchTabs({ panels, label = "Company research" }: { panels: Record<ResearchSection, React.ReactNode>; label?: string }) {
  const [active, setActive] = useState<ResearchSection>("technical");
  const buttons = useRef<Array<HTMLButtonElement | null>>([]);
  const choose = (index: number) => {
    const next = SECTIONS[(index + SECTIONS.length) % SECTIONS.length];
    setActive(next.id);
    buttons.current[SECTIONS.findIndex(item => item.id === next.id)]?.focus();
  };
  return <div className="space-y-4">
    <div role="tablist" aria-label={label} className="flex flex-wrap gap-2 border-b border-border pb-2">
      {SECTIONS.map((section, index) => <button key={section.id} ref={node => { buttons.current[index] = node; }}
        id={`research-tab-${section.id}`} type="button" role="tab" aria-controls={`research-panel-${section.id}`}
        aria-selected={active === section.id} tabIndex={active === section.id ? 0 : -1}
        onClick={() => setActive(section.id)} onKeyDown={event => {
          if (event.key === "ArrowRight") { event.preventDefault(); choose(index + 1); }
          if (event.key === "ArrowLeft") { event.preventDefault(); choose(index - 1); }
          if (event.key === "Home") { event.preventDefault(); choose(0); }
          if (event.key === "End") { event.preventDefault(); choose(SECTIONS.length - 1); }
        }}
        className={`min-h-11 rounded-t border px-3 py-2 text-sm font-medium focus-visible:outline focus-visible:outline-2 focus-visible:outline-accent ${active === section.id ? "border-accent bg-surface text-text" : "border-border text-muted hover:text-text"}`}>{section.label}</button>)}
    </div>
    {SECTIONS.map(section => <section key={section.id} id={`research-panel-${section.id}`} role="tabpanel" aria-labelledby={`research-tab-${section.id}`}
      hidden={active !== section.id} tabIndex={0} className="min-w-0 focus-visible:outline focus-visible:outline-2 focus-visible:outline-accent">
      {panels[section.id]}
    </section>)}
  </div>;
}
