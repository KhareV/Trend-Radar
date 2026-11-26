/** Client for the Groq research copilot (backend app/copilot). Same-origin, no key or secret ever reaches the browser: the backend holds the key and decides what may be shown. */
export type CopilotMode = "discover" | "investigate" | "explain" | "monitor";
export interface CopilotSource { ref: string; tool: string; field: string | null; value: string | number | boolean | null }
export interface CopilotFinding { text: string; sources: CopilotSource[]; as_of?: string }
export interface CopilotProvider { provider: string; label: string; state: string; reason: string; automatic: boolean; note: string; usage_today?: { requests: number; tokens_in: number; tokens_out: number; neurons_est?: number; disabled?: string | null } }
export interface CopilotStatus { state: string; message: string; model?: string | null; providers?: CopilotProvider[] }
export interface CopilotAnswer {
  status: string; message?: string; mode?: CopilotMode; model?: string; model_note?: string; llama?: boolean; summary?: string | null;
  findings: CopilotFinding[]; findings_not_shown?: number; prose_removed?: number; interpretation: string[]; gaps: string[]; tools_used?: string[]; evidence_count?: number; disclaimer: string;
  news?: Array<{ headline: string | null; publisher: string | null; published_at: string | null; url: string | null; verification: string; issuer: string | null; ref: string }>;
  data_as_of?: { session: string; scan_completed_at: string | null; age_days: number | null; generation: string };
  provider?: string; task_class?: string; cached?: boolean; providers_tried?: Array<{ provider: string; state: string; reason: string }>;
  retry_after?: number | null; usage?: { requests: number; input_tokens: number; output_tokens: number };
}

const BASE = "/api/v2/copilot";

export async function fetchCopilotStatus(): Promise<CopilotStatus> {
  const res = await fetch(`${BASE}/status`, { cache: "no-store", signal: AbortSignal.timeout(8000) });
  if (!res.ok) throw new Error(`status ${res.status}`);
  return res.json();
}

export async function askCopilot(question: string, context: string, mode: CopilotMode): Promise<CopilotAnswer> {
  const res = await fetch(`${BASE}/ask`, {
    method: "POST", cache: "no-store", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ question, context: context.trim() ? context : null, mode }), signal: AbortSignal.timeout(120_000),
  });
  if (!res.ok) throw new Error(`ask ${res.status}`);
  return res.json();
}
