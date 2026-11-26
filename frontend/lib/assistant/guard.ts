/** Operation guard for Ask TrendRadar. Two rules make stale work harmless:
 *   1. every request belongs to an EPOCH; any change of mode / question / context / consent, a denied response or a capability reload ends the epoch, aborting everything in flight;
 *   2. within an epoch only the newest request of each KIND is current; an older one that finishes later (success, error or finally) is ignored and can neither overwrite nor unlock newer work.
 *  `busy()` is derived from what is CURRENTLY in flight, never from a boolean that a finished-late request could clear. */
export type Kind = "caps" | "plan" | "answer" | "usage" | "delete" | "universe" | (string & {});
export interface Token { kind: Kind; seq: number; epoch: number; signal: AbortSignal }
export function createGuard() {
  let epoch = 0, counter = 0;
  const latest = new Map<Kind, number>();
  const live = new Map<number, { kind: Kind; ctl: AbortController }>();
  const abortKind = (kind: Kind) => { for (const [seq, e] of live) if (e.kind === kind) { e.ctl.abort(); live.delete(seq); } };
  return {
    /** Start a request of `kind`; the previous request of the same kind is aborted. `supersedes` also cancels those kinds (an answer is meaningless once its plan changes). */
    begin(kind: Kind, supersedes: Kind[] = []): Token {
      for (const k of [kind, ...supersedes]) { abortKind(k); latest.delete(k); }
      const ctl = new AbortController(), seq = ++counter;
      latest.set(kind, seq); live.set(seq, { kind, ctl });
      return { kind, seq, epoch, signal: ctl.signal };
    },
    isCurrent(t: Token): boolean { return t.epoch === epoch && latest.get(t.kind) === t.seq && !t.signal.aborted; },
    /** Mark a request finished; returns true only when it was still current (so the caller may apply its result / clear its busy flag). */
    end(t: Token): boolean { const current = this.isCurrent(t); if (latest.get(t.kind) === t.seq) latest.delete(t.kind); live.delete(t.seq); return current; },
    /** End the epoch: abort and forget everything in flight. */
    invalidate(): number { epoch++; for (const e of live.values()) e.ctl.abort(); live.clear(); latest.clear(); return epoch; },
    cancel(kind: Kind): void { abortKind(kind); latest.delete(kind); },
    busy(kind?: Kind): boolean { if (kind === undefined) return live.size > 0; for (const e of live.values()) if (e.kind === kind) return true; return false; },
    get epoch(): number { return epoch; },
  };
}
export type Guard = ReturnType<typeof createGuard>;
