import { notFound } from "next/navigation";
import PaletteHarness from "./PaletteHarness";

// Test-only page (R-P20-10 regression): it exists only when the Playwright dev server sets NEXT_PUBLIC_TR_V2_PALETTE_HARNESS=1 (next.config.js rewrites it to a real 404 everywhere else); the guard below is a second layer.
export default function Page() {
  if (process.env.NODE_ENV === "production" || process.env.NEXT_PUBLIC_TR_V2_PALETTE_HARNESS !== "1") notFound();
  return <PaletteHarness />;
}
