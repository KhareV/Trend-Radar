import { DEFAULT_SCREEN, validateScreen, type ScreenAST, type ScreenNode } from "./screenAst";

export type DraftResult = { state: "REVIEW_REQUIRED"; compiler_version: "P08_LOCAL_GRAMMAR_V1"; screen: ScreenAST; explanation: string } | { state: "UNSUPPORTED"; compiler_version: "P08_LOCAL_GRAMMAR_V1"; explanation: string };
/** Optional fixed grammar, never an external AI call or automatic screen execution. */
export function draftScreenFromText(text: string): DraftResult {
  if (text.length > 256) return { state: "UNSUPPORTED", compiler_version: "P08_LOCAL_GRAMMAR_V1", explanation: "Request is too long for the local grammar." };
  const parts = text.trim().toLowerCase().split(/\s+and\s+/);
  if (!parts.length || parts.length > 4) return { state: "UNSUPPORTED", compiler_version: "P08_LOCAL_GRAMMAR_V1", explanation: "Use up to four supported conditions joined by 'and'." };
  const children: ScreenNode[] = [];
  for (const part of parts) {
    const match = /^(price|composite score|rs rank|observed turnover)\s*(>=|<=)\s*(\d+(?:\.\d+)?)\s*(inr|points|inr\/observed session)?$/.exec(part);
    if (!match) return { state: "UNSUPPORTED", compiler_version: "P08_LOCAL_GRAMMAR_V1", explanation: `Unsupported phrase: ${part}. No field was guessed.` };
    const field = { price: "last_price", "composite score": "composite_score", "rs rank": "rs_rank", "observed turnover": "avg_turnover_20" }[match[1]]!;
    const requiredUnit = field === "last_price" ? "inr" : field === "avg_turnover_20" ? "inr/observed session" : "points";
    if (match[4] !== requiredUnit) return { state: "UNSUPPORTED", compiler_version: "P08_LOCAL_GRAMMAR_V1", explanation: `Use explicit ${requiredUnit} units for ${match[1]}.` };
    children.push({ kind: "predicate", field, op: match[2] === ">=" ? "gte" : "lte", value: Number(match[3]) });
  }
  try { return { state: "REVIEW_REQUIRED", compiler_version: "P08_LOCAL_GRAMMAR_V1", screen: validateScreen({ ...DEFAULT_SCREEN, root: { kind: "group", op: "and", children } }), explanation: "Review every field, unit and threshold before applying this local draft." }; }
  catch { return { state: "UNSUPPORTED", compiler_version: "P08_LOCAL_GRAMMAR_V1", explanation: "The requested value exceeds the approved field bounds." }; }
}
