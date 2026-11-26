/** Pure operations on the local state: validation, migration and every edit. No storage, no network, no clock except what the caller passes. */
import { EVIDENCE_KINDS, HORIZONS, LIMITS, LOCAL_SCHEMA, SOURCE_PREFERENCES, type Entry, type LocalState, type RuleJson, type Thesis, type WatchList } from "./types";

export const randomId = (prefix: string): string => {
  const bytes = new Uint8Array(12);
  (globalThis.crypto ?? { getRandomValues: (a: Uint8Array) => a.map(() => Math.floor(Math.random() * 256)) }).getRandomValues(bytes);
  return `${prefix}_${Array.from(bytes, b => b.toString(16).padStart(2, "0")).join("")}`;
};
export const newKey = (): string => Array.from(globalThis.crypto.getRandomValues(new Uint8Array(24)), b => b.toString(16).padStart(2, "0")).join("");

export function emptyState(now: string, key = newKey()): LocalState {
  const id = randomId("wl");
  return { schema_version: LOCAL_SCHEMA, rev: 1, nonce: randomId("n"), updated_at: now, workspace_key: key, lists: { [id]: { id, name: "Watchlist", tags: [], entries: [], created_at: now, updated_at: now } },
    order: [id], default_list: id, theses: {}, rules: {}, settings: { evaluator_consent: false, last_visit: null, last_evaluated_at: null } };
}

// ---- validation: anything that does not fit is refused, never repaired in place ---------------------------------------------------
class Invalid extends Error {}
const rec = (v: unknown): Record<string, unknown> => { if (!v || typeof v !== "object" || Array.isArray(v)) throw new Invalid("object"); return v as Record<string, unknown>; };
const str = (v: unknown, max: number, min = 0): string => { if (typeof v !== "string" || v.length < min || v.length > max) throw new Invalid("string"); return v; };
const iso = (v: unknown): string => { const s = str(v, 40, 10); if (!Number.isFinite(Date.parse(s))) throw new Invalid("time"); return s; };
const only = (o: Record<string, unknown>, keys: string[]): void => { for (const k of Object.keys(o)) if (!keys.includes(k)) throw new Invalid(`field ${k}`); };
const RESERVED = new Set([...Object.getOwnPropertyNames(Object.prototype), "prototype"]);                     // every inherited name, so no lookup can hit the prototype chain
const id = (v: unknown): string => { const s = str(v, 64, 1); if (!/^[A-Za-z0-9_.:-]+$/.test(s) || RESERVED.has(s)) throw new Invalid("id"); return s; };
const list = <T,>(v: unknown, max: number, f: (x: unknown) => T): T[] => { if (!Array.isArray(v) || v.length > max) throw new Invalid("list"); return v.map(f); };

function entry(v: unknown): Entry {
  const o = rec(v); only(o, ["listing_id", "ticker", "identity", "issuer_id", "added_at"]);
  const listing = o.listing_id === null ? null : id(o.listing_id);
  if (o.identity !== (listing ? "RESOLVED" : "UNRESOLVED")) throw new Invalid("identity must follow the listing id");
  return { listing_id: listing, ticker: str(o.ticker, 64, 1), identity: o.identity as Entry["identity"], issuer_id: o.issuer_id === null ? null : id(o.issuer_id), added_at: iso(o.added_at) };
}
function watchList(v: unknown): WatchList {
  const o = rec(v); only(o, ["id", "name", "tags", "entries", "created_at", "updated_at"]);
  const entries = list(o.entries, LIMITS.entries, entry);
  if (new Set(entries.map(e => e.listing_id ?? `t:${e.ticker}`)).size !== entries.length) throw new Invalid("duplicate entries");
  return { id: id(o.id), name: str(o.name, LIMITS.nameChars, 1), tags: list(o.tags, LIMITS.tags, t => str(t, LIMITS.tagChars, 1)), entries, created_at: iso(o.created_at), updated_at: iso(o.updated_at) };
}
function thesis(v: unknown): Thesis {
  const o = rec(v); only(o, ["thesis_id", "list_id", "listing_id", "ticker", "assertions", "horizon", "evidence_refs", "invalidation_rule_ids", "source_preference", "created_at", "updated_at", "method", "notes"]);
  const m = rec(o.method); only(m, ["method_id", "scan_run_id", "captured_at"]);
  if (!HORIZONS.includes(o.horizon as never) || !SOURCE_PREFERENCES.includes(o.source_preference as never)) throw new Invalid("enum");
  return { thesis_id: id(o.thesis_id), list_id: id(o.list_id), listing_id: o.listing_id === null ? null : id(o.listing_id), ticker: str(o.ticker, 64, 1),
    assertions: list(o.assertions, LIMITS.assertions, a => str(a, LIMITS.assertionChars, 1)), horizon: o.horizon as Thesis["horizon"],
    evidence_refs: list(o.evidence_refs, LIMITS.evidence, e => { const r = rec(e); only(r, ["kind", "ref"]); if (!EVIDENCE_KINDS.includes(r.kind as never)) throw new Invalid("kind"); return { kind: r.kind as never, ref: str(r.ref, 200, 1) }; }),
    invalidation_rule_ids: list(o.invalidation_rule_ids, 20, id), source_preference: o.source_preference as Thesis["source_preference"], created_at: iso(o.created_at), updated_at: iso(o.updated_at),
    method: { method_id: m.method_id === null ? null : str(m.method_id, 80, 1), scan_run_id: m.scan_run_id === null ? null : str(m.scan_run_id, 128, 1), captured_at: iso(m.captured_at) }, notes: str(o.notes, LIMITS.notesChars) };
}
function rule(v: unknown): RuleJson {
  const o = rec(v);
  const cond = rec(o.condition);
  if (typeof cond.kind !== "string" || o.schema_version !== undefined && o.schema_version !== "P14_RULES_V1") throw new Invalid("rule");
  id(o.rule_id); id(o.watchlist_id); list(o.listing_ids, LIMITS.entries, id);
  if (JSON.stringify(o).length > 4000) throw new Invalid("rule size");
  return o as RuleJson;
}

export type Parsed = { state: LocalState } | { error: "NEWER" | "INVALID" };
export function parseState(raw: string): Parsed {
  let data: unknown;
  try { data = JSON.parse(raw); } catch { return { error: "INVALID" }; }
  try {
    const o = rec(data);
    const version = typeof o.schema_version === "string" ? /^P14_LOCAL_V(\d+)$/.exec(o.schema_version) : null;
    if (version && Number(version[1]) > 1) return { error: "NEWER" };
    only(o, ["schema_version", "rev", "nonce", "updated_at", "workspace_key", "lists", "order", "default_list", "theses", "rules", "settings"]);
    if (o.schema_version !== LOCAL_SCHEMA || !Number.isSafeInteger(o.rev) || (o.rev as number) < 1) throw new Invalid("version");
    const lists: LocalState["lists"] = {}, rawLists = rec(o.lists);
    if (Object.keys(rawLists).length > LIMITS.lists) throw new Invalid("too many lists");
    for (const [k, v] of Object.entries(rawLists)) { const w = watchList(v); if (w.id !== k) throw new Invalid("list key"); lists[k] = w; }
    const order = list(o.order, LIMITS.lists, id);
    if (order.length !== Object.keys(lists).length || order.some(k => !lists[k]) || !lists[id(o.default_list)]) throw new Invalid("order/default");
    const theses: LocalState["theses"] = {}, rawTheses = rec(o.theses);
    if (Object.keys(rawTheses).length > LIMITS.theses) throw new Invalid("too many theses");
    for (const [k, v] of Object.entries(rawTheses)) { const t = thesis(v); if (t.thesis_id !== k || !lists[t.list_id]) throw new Invalid("thesis link"); theses[k] = t; }
    const rules: LocalState["rules"] = {}, rawRules = rec(o.rules);
    if (Object.keys(rawRules).length > LIMITS.rules) throw new Invalid("too many rules");
    for (const [k, v] of Object.entries(rawRules)) { const r = rule(v); if (r.rule_id !== k) throw new Invalid("rule key"); rules[k] = r; }
    const s = rec(o.settings); only(s, ["evaluator_consent", "last_visit", "last_evaluated_at"]);
    if (typeof s.evaluator_consent !== "boolean") throw new Invalid("settings");
    return { state: { schema_version: LOCAL_SCHEMA, rev: o.rev as number, nonce: str(o.nonce, 64, 1), updated_at: iso(o.updated_at), workspace_key: str(o.workspace_key, 128, 32), lists, order, default_list: o.default_list as string,
      theses, rules, settings: { evaluator_consent: s.evaluator_consent, last_visit: s.last_visit === null ? null : iso(s.last_visit), last_evaluated_at: s.last_evaluated_at === null ? null : iso(s.last_evaluated_at) } } };
  } catch (error) {
    if (error instanceof Invalid) return { error: "INVALID" };
    throw error;
  }
}

/** The pre-P14 format was a bare JSON array of ticker strings. Tickers are NOT identities: they migrate as UNRESOLVED until matched to a published generation. */
export function migrateLegacy(raw: string, now: string): LocalState | null {
  let data: unknown;
  try { data = JSON.parse(raw); } catch { return null; }
  if (!Array.isArray(data)) return null;
  const tickers = [...new Set(data.filter((t): t is string => typeof t === "string" && t.length > 0 && t.length <= 64))].slice(0, LIMITS.entries);
  const state = emptyState(now);
  const list = state.lists[state.default_list];
  list.entries = tickers.map(ticker => ({ listing_id: null, ticker, identity: "UNRESOLVED", issuer_id: null, added_at: now }));
  return state;
}

// ---- edits (each returns a new state; nothing mutates its input) ---------------------------------------------------------------
type Op = (s: LocalState, now: string) => LocalState;
const touch = (s: LocalState, listId: string, now: string, edit: (l: WatchList) => WatchList): LocalState => {
  if (!s.lists[listId]) throw new Error("UNKNOWN_LIST");
  return { ...s, lists: { ...s.lists, [listId]: { ...edit(s.lists[listId]), updated_at: now } } };
};
const cleanName = (name: string): string => { const n = name.trim().replace(/\s+/g, " "); if (!n || n.length > LIMITS.nameChars) throw new Error("INVALID_NAME"); return n; };
const cleanTag = (t: string): string => { const n = t.trim().toLowerCase().replace(/\s+/g, "-"); if (!n || n.length > LIMITS.tagChars) throw new Error("INVALID_TAG"); return n; };

export const ops = {
  createList: (name: string): Op => (s, now) => {
    if (Object.keys(s.lists).length >= LIMITS.lists) throw new Error("TOO_MANY_LISTS");
    const lid = randomId("wl");
    return { ...s, lists: { ...s.lists, [lid]: { id: lid, name: cleanName(name), tags: [], entries: [], created_at: now, updated_at: now } }, order: [...s.order, lid] };
  },
  renameList: (listId: string, name: string): Op => (s, now) => touch(s, listId, now, l => ({ ...l, name: cleanName(name) })),
  setTags: (listId: string, tags: string[]): Op => (s, now) => touch(s, listId, now, l => ({ ...l, tags: [...new Set(tags.map(cleanTag))].slice(0, LIMITS.tags) })),
  duplicateList: (listId: string, name: string): Op => (s, now) => {
    if (!s.lists[listId]) throw new Error("UNKNOWN_LIST");
    if (Object.keys(s.lists).length >= LIMITS.lists) throw new Error("TOO_MANY_LISTS");
    const lid = randomId("wl"), src = s.lists[listId];
    return { ...s, lists: { ...s.lists, [lid]: { ...src, id: lid, name: cleanName(name), entries: src.entries.map(e => ({ ...e })), tags: [...src.tags], created_at: now, updated_at: now } }, order: [...s.order, lid] };
  },
  deleteList: (listId: string): Op => (s) => {
    if (!s.lists[listId]) throw new Error("UNKNOWN_LIST");
    if (s.order.length === 1) throw new Error("LAST_LIST");
    const lists = { ...s.lists }; delete lists[listId];
    const theses = Object.fromEntries(Object.entries(s.theses).filter(([, t]) => t.list_id !== listId));
    const rules = Object.fromEntries(Object.entries(s.rules).filter(([, r]) => r.watchlist_id !== listId));
    const order = s.order.filter(k => k !== listId);
    return { ...s, lists, theses, rules, order, default_list: s.default_list === listId ? order[0] : s.default_list };
  },
  setDefault: (listId: string): Op => (s) => { if (!s.lists[listId]) throw new Error("UNKNOWN_LIST"); return { ...s, default_list: listId }; },
  /** Add by listing id (RESOLVED) or by bare ticker (UNRESOLVED). A repeat is a no-op, never a second entry. */
  addEntry: (listId: string, input: { ticker: string; listing_id?: string | null; issuer_id?: string | null }): Op => (s, now) => touch(s, listId, now, l => {
    const listing = input.listing_id ?? null;
    const existing = l.entries.find(e => (listing && e.listing_id === listing) || (!listing && e.ticker === input.ticker) || (listing && !e.listing_id && e.ticker === input.ticker));
    if (existing && (!listing || existing.listing_id === listing)) return l;
    if (existing) return { ...l, entries: l.entries.map(e => e === existing ? { ...e, listing_id: listing, identity: "RESOLVED", issuer_id: input.issuer_id ?? null } : e) };
    if (l.entries.length >= LIMITS.entries) throw new Error("LIST_FULL");
    return { ...l, entries: [...l.entries, { listing_id: listing, ticker: input.ticker, identity: listing ? "RESOLVED" : "UNRESOLVED", issuer_id: input.issuer_id ?? null, added_at: now }] };
  }),
  removeEntry: (listId: string, ticker: string, listingId: string | null): Op => (s, now) => {
    const next = touch(s, listId, now, l => ({ ...l, entries: l.entries.filter(e => !(e.ticker === ticker && e.listing_id === listingId)) }));
    return next;
  },
  /** Match UNRESOLVED tickers against a published generation. Exactly one match resolves; zero or several stay unresolved (never guessed). */
  resolveEntries: (listId: string, rows: { listing_id: string; ticker: string }[]): Op => (s, now) => touch(s, listId, now, l => ({
    ...l, entries: l.entries.map(e => {
      if (e.identity === "RESOLVED") return e;
      const hits = rows.filter(r => r.ticker === e.ticker || r.listing_id === e.ticker);
      return hits.length === 1 ? { ...e, listing_id: hits[0].listing_id, identity: "RESOLVED" as const } : e;
    }),
  })),
  putThesis: (t: Thesis): Op => (s) => {
    if (!s.lists[t.list_id]) throw new Error("UNKNOWN_LIST");
    if (!s.theses[t.thesis_id] && Object.keys(s.theses).length >= LIMITS.theses) throw new Error("TOO_MANY_THESES");
    const checked = parseState(JSON.stringify({ ...s, theses: { [t.thesis_id]: t } }));
    if ("error" in checked) throw new Error("INVALID_THESIS");
    return { ...s, theses: { ...s.theses, [t.thesis_id]: t } };
  },
  deleteThesis: (thesisId: string): Op => (s) => { const theses = { ...s.theses }; delete theses[thesisId]; return { ...s, theses }; },
  putRule: (r: RuleJson): Op => (s) => {
    if (!s.rules[r.rule_id] && Object.keys(s.rules).length >= LIMITS.rules) throw new Error("TOO_MANY_RULES");
    rule(r);
    return { ...s, rules: { ...s.rules, [r.rule_id]: r } };
  },
  deleteRule: (ruleId: string): Op => (s) => {
    const rules = { ...s.rules }; delete rules[ruleId];
    const theses = Object.fromEntries(Object.entries(s.theses).map(([k, t]) => [k, { ...t, invalidation_rule_ids: t.invalidation_rule_ids.filter(x => x !== ruleId) }]));
    return { ...s, rules, theses };
  },
  settings: (patch: Partial<LocalState["settings"]>): Op => (s) => ({ ...s, settings: { ...s.settings, ...patch } }),
};
