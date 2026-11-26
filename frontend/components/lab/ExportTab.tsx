"use client";
import { exportExperiment, type Experiment } from "@/lib/lab/api";
import { saveBlob } from "@/lib/lab/download";
import { Alert, Live, Note, Section, btn, failure, useMessage } from "./ui";
import { useState } from "react";

export default function ExportTab({ exp, online }: { exp: Experiment; online: boolean }) {
  const [msg, setMsg] = useMessage(), [err, setErr] = useState(""), [busy, setBusy] = useState<string | null>(null);
  const can = exp.test_status === "EVALUATED";
  async function go(format: "csv" | "json") {
    setBusy(format); setErr(""); setMsg("");
    try { const f = await exportExperiment(exp.experiment_id, format); saveBlob(f.blob, f.filename); setMsg(`Downloaded ${f.filename} (${f.blob.size} bytes). The file carries its watermark inside.`); }
    catch (e) { const x = failure(e); setErr(x.kind === "DISABLED" ? `Export refused: ${x.text}` : x.text); }
    finally { setBusy(null); }
  }
  return <Section id="exp" title="Export" hint="The held-out result as a file. CSV lists the fills; JSON holds the full test report.">
    <Note>{exp.labels.includes("SYNTHETIC_EXAMPLE") ? "Every export of this experiment is watermarked SYNTHETIC_EXAMPLE inside the file (a column in the CSV, a field in the JSON)." : "Exports are watermarked inside the file, and data obtained under a licence leaves only if the rights registry allows redistribution now."}</Note>
    {!can && !exp.results_withheld && <p className="text-sm">There is nothing to export until the held-out test has been evaluated.</p>}
    <div className="flex flex-wrap gap-3">
      <button type="button" className={btn} disabled={!online || busy !== null || (!can && !exp.results_withheld)} onClick={() => void go("csv")}>{busy === "csv" ? "Preparing…" : "Download CSV"}</button>
      <button type="button" className={btn} disabled={!online || busy !== null || (!can && !exp.results_withheld)} onClick={() => void go("json")}>{busy === "json" ? "Preparing…" : "Download JSON"}</button>
    </div>
    <Live>{msg}</Live><Alert>{err}</Alert>
  </Section>;
}
