"use client";

import { Activity, StrictMode, useState } from "react";
import CommandPalette from "@/components/CommandPalette";

// Renders the real CommandPalette inside <StrictMode> and <Activity>. Hiding and re-showing an Activity runs the palette's effect cleanups and then runs its
// effects AGAIN while its state (including "open") is preserved: the double-run of the open effect that Strict Mode alone never produces for a palette that
// mounts closed. The test drives it through the real UI.
export default function PaletteHarness() {
  const [visible, setVisible] = useState(true);
  return (
    <StrictMode>
      <main className="p-6">
        <button type="button" data-testid="toggle-activity" onClick={() => setVisible(v => !v)}>{visible ? "Hide palette" : "Show palette"}</button>
        <div data-testid="harness">
          <Activity mode={visible ? "visible" : "hidden"}>
            <CommandPalette />
          </Activity>
        </div>
      </main>
    </StrictMode>
  );
}
