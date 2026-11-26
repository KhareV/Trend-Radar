/** Pure cross-checks between what the page asked for and what the server returned. A mismatch is a contract failure: the response is discarded, never rendered. */
import { AssistantApiError } from "./api";
import { ms, type AnswerResponse, type PlanResponse, type ResearchRequest, type SourceRef } from "./contract";

export const contractFailure = (): AssistantApiError => new AssistantApiError("INVALID_RESPONSE", null, 200);

/** A plan must answer THIS request: same mode and retention, and a pinned evidence cutoff that does not exceed the requested as-of / cutoff. */
export function checkPlanAgainstRequest(plan: PlanResponse, req: ResearchRequest): void {
  if (plan.plan.mode !== req.mode || plan.retain_session !== req.consent_flags.retain_session) throw contractFailure();
  const cutoff = ms(plan.pins.context_cutoff);
  if (req.as_of && cutoff > ms(req.as_of)) throw contractFailure();
  if (req.additional_context?.cutoff && cutoff > ms(req.additional_context.cutoff)) throw contractFailure();
  if (plan.ai_consented && !req.consent_flags.ai_processing) throw contractFailure();
}
/** An answer must belong to the plan on screen: same opaque ids, same plan hash and the very same pinned generation and cutoff. */
export function checkAnswerAgainstPlan(answer: AnswerResponse, plan: PlanResponse): void {
  if (answer.session_id !== plan.session_id || answer.plan_id !== plan.plan_id || answer.plan_hash !== plan.plan_hash) throw contractFailure();
  const a = answer.pins, p = plan.pins;
  if (a.state !== p.state || a.scan_run_id !== p.scan_run_id || a.manifest_sha256 !== p.manifest_sha256 || a.method_version !== p.method_version || a.as_of_session_date !== p.as_of_session_date || ms(a.context_cutoff) !== ms(p.context_cutoff)) throw contractFailure();
  if ((answer.ai.mode === "MOCK" && plan.ai_mode !== "MOCK") || answer.ai.consented !== plan.ai_consented) throw contractFailure();       // a fallback answer reports NO_AI even for a MOCK plan; the reverse is impossible
  for (const claim of answer.answer.claims) for (const r of claim.source_refs) {
    if (r.scan_run_id && p.scan_run_id && r.scan_run_id !== p.scan_run_id) throw contractFailure();
    if (r.manifest_sha256 && p.manifest_sha256 && r.manifest_sha256 !== p.manifest_sha256) throw contractFailure();
  }
}


/** A re-checked citation matches only if every identifying and temporal field of the passage is identical. */
export const sameSource = (a: SourceRef, b: SourceRef): boolean =>
  a.evidence_id === b.evidence_id && a.tool === b.tool && a.kind === b.kind && a.record_id === b.record_id && a.source_id === b.source_id && a.document_id === b.document_id && a.document_revision === b.document_revision && a.document_hash === b.document_hash
  && a.scan_run_id === b.scan_run_id && a.manifest_sha256 === b.manifest_sha256 && a.quote === b.quote && JSON.stringify(a.quote_flags) === JSON.stringify(b.quote_flags)
  && a.published_at === b.published_at && a.available_at === b.available_at && JSON.stringify(a.span) === JSON.stringify(b.span);
