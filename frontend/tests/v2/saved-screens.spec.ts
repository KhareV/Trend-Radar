import { expect, test } from "@playwright/test";
import { DEFAULT_SCREEN, validateScreen } from "@/lib/v2/screenAst";
import { LEGACY_BACKUP_KEY, SAVED_KEY, UNREADABLE_BACKUP_KEY, mergeImported, decodeShare, deleteScreen, duplicateScreen, encodeShare, exportScreens, hasLegacyBackup, importScreens, legacyQueryToScreen, persistScreens, readScreens, renameScreen, restoreLegacyScreens, saveScreen, serializeScreens, type StorageLike } from "@/lib/v2/savedScreens";
import { draftScreenFromText } from "@/lib/v2/screenNl";

function storage(denied = false): StorageLike & { values: Map<string, string> } { const values = new Map<string, string>(); return { values, getItem: key => values.get(key) ?? null, setItem: (key, value) => { if (denied) throw new Error("quota"); values.set(key, value); } }; }
const at = "2026-10-30T12:00:00Z";

test("local save, rename, duplicate, delete and refresh retain stable identities", () => {
  const store = storage();
  let library = readScreens(store);
  library = persistScreens(store, saveScreen(library, "Price screen", DEFAULT_SCREEN, at).records);
  const id = library.records[0].id;
  expect(readScreens(store).records[0].id).toBe(id);
  library = persistScreens(store, renameScreen(library, id, "Price and score", at).records);
  expect(readScreens(store).records[0].name).toBe("Price and score");
  library = persistScreens(store, duplicateScreen(library, id, at).records);
  expect(library.records).toHaveLength(2);
  expect(new Set(library.records.map(item => item.id)).size).toBe(2);
  library = persistScreens(store, deleteScreen(library, id).records);
  expect(readScreens(store).records).toHaveLength(1);
  expect(readScreens(store).records[0].id).not.toBe(id);
  expect(serializeScreens(library.records)).toBe(serializeScreens([...library.records].reverse()));
  expect(store.values.get(SAVED_KEY)).toBe(exportScreens(library));
  expect(() => saveScreen(library, "\ud800", DEFAULT_SCREEN, at)).toThrow(/name/);
});

test("quota failure preserves in-memory definitions and original storage bytes", () => {
  const store = storage(true);
  const memory = persistScreens(store, saveScreen(readScreens(store), "Local only", DEFAULT_SCREEN, at).records);
  expect(memory.persisted).toBe(false);
  expect(memory.records).toHaveLength(1);
  expect(memory.warnings.join(" ")).toMatch(/storage failed|quota/);
  expect(store.values.has(SAVED_KEY)).toBe(false);
  const corrupt = storage(); corrupt.values.set(SAVED_KEY, "{bad-json");
  expect(readScreens(corrupt).persisted).toBe(false);
  expect(corrupt.values.get(SAVED_KEY)).toBe("{bad-json");
});

test("versioned import/export and conservative legacy migration reject incompatible data", () => {
  const base = saveScreen(readScreens(storage()), "Fixture", DEFAULT_SCREEN, at);
  expect(importScreens(exportScreens(base)).records[0].screen).toEqual(validateScreen(DEFAULT_SCREEN));
  const legacy = JSON.stringify({ schema_version: "P08_SAVED_V1", records: [{ id: "legacy0001", name: "Old query", query: "sector=Technology&min_price=25&trend_template=false&unsupported=x", created_at: at, updated_at: at }] });
  const migrated = importScreens(legacy);
  expect(migrated.records[0].screen.root).toMatchObject({ op: "and" });
  expect(migrated.warnings.join(" ")).toContain("unsupported");
  expect(() => importScreens(JSON.stringify({ schema_version: "P09_SAVED_V1", records: [] }))).toThrow(/schema/);
  expect(() => importScreens(JSON.stringify({ schema_version: "P08_SAVED_V2", records: [{ ...base.records[0], private_rows: ["secret"] }] }))).toThrow(/property/);
  expect(() => legacyQueryToScreen("min_price=1&min_price=2")).toThrow(/Duplicate/);
  expect(() => legacyQueryToScreen("sector=%3Cscript%3E&sort_by=score%3BDROP")).toThrow(/sort/);
});

test("legacy migration commits only after exact backup and supports rollback", () => {
  const store=storage();
  const original=JSON.stringify({ schema_version: "P08_SAVED_V1", records: [{ id: "legacy0001", name: "Old query", query: "sector=Technology", created_at: at, updated_at: at }] });
  store.setItem(SAVED_KEY, original);
  const pending=readScreens(store);
  expect(pending.persisted).toBe(false);
  expect(pending.records[0].screen.root).toMatchObject({ op: "and" });
  expect(store.getItem(SAVED_KEY)).toBe(original);
  expect(persistScreens(store,pending.records).persisted).toBe(true);
  expect(store.getItem(LEGACY_BACKUP_KEY)).toBe(original);
  expect(hasLegacyBackup(store)).toBe(true);
  expect(restoreLegacyScreens(store).persisted).toBe(false);
  expect(store.getItem(SAVED_KEY)).toBe(original);
  const failed=storage(true); failed.values.set(SAVED_KEY,original);
  expect(persistScreens(failed,readScreens(failed).records).persisted).toBe(false);
  expect(failed.getItem(SAVED_KEY)).toBe(original);
});

test("share links round-trip only bounded versioned rules and reject malicious URL input", () => {
  const encoded = encodeShare(DEFAULT_SCREEN);
  expect(decodeShare(encoded)).toEqual(validateScreen(DEFAULT_SCREEN));
  expect(() => decodeShare("%3Cscript%3E")).toThrow();
  expect(() => decodeShare("A".repeat(2049))).toThrow(/Invalid/);
  const wrong = btoa(JSON.stringify({ ...DEFAULT_SCREEN, version: "P09_AST_V1" })).replaceAll("+", "-").replaceAll("/", "_").replace(/=+$/, "");
  expect(() => decodeShare(wrong)).toThrow(/Invalid|incompatible/);
});

test("optional local language compiler returns reviewable rules and never guesses unsupported mappings", () => {
  const draft = draftScreenFromText("price >= 100 INR and composite score >= 60 points");
  expect(draft.state).toBe("REVIEW_REQUIRED");
  if (draft.state === "REVIEW_REQUIRED") expect(draft.screen.root).toMatchObject({ op: "and", children: [{ field: "last_price", value: 100 }, { field: "composite_score", value: 60 }] });
  expect(draftScreenFromText("buy tomorrow's winners").state).toBe("UNSUPPORTED");
  expect(draftScreenFromText("price >= 100 USD").state).toBe("UNSUPPORTED");
});

test("a future-schema library is backed up byte-for-byte before the first save and never silently destroyed", () => {
  const store = storage();
  const future = JSON.stringify({ schema_version: "P08_SAVED_V3", records: [{ anything: true }] });
  store.values.set(SAVED_KEY, future);
  const library = readScreens(store);
  expect(library.records).toHaveLength(0);
  const saved = persistScreens(store, saveScreen(library, "New screen", DEFAULT_SCREEN, at).records, library.warnings);
  expect(saved.persisted).toBe(true);
  expect(store.values.get(UNREADABLE_BACKUP_KEY)).toBe(future);
  expect(saved.warnings.join(" ")).toContain(UNREADABLE_BACKUP_KEY);
  expect(readScreens(store).records).toHaveLength(1);
});

test("one invalid record in a V2 library cannot wipe the others without an exact backup", () => {
  const store = storage();
  const good = persistScreens(store, saveScreen(readScreens(store), "Good", DEFAULT_SCREEN, at).records);
  const parsed = JSON.parse(store.values.get(SAVED_KEY)!);
  parsed.records.push({ ...parsed.records[0], id: "BADRECORD1", name: "" });
  const damaged = JSON.stringify(parsed);
  store.values.set(SAVED_KEY, damaged);
  expect(readScreens(store).records).toHaveLength(0);
  persistScreens(store, saveScreen(readScreens(store), "After", DEFAULT_SCREEN, at).records);
  expect(store.values.get(UNREADABLE_BACKUP_KEY)).toBe(damaged);
  expect(good.records).toHaveLength(1);
});

test("different unreadable libraries rotate through numbered backup slots and are only refused when every slot is full", () => {
  const store = storage();
  for (let i = 1; i <= 5; i++) {
    const bytes = `unreadable-${i}{`;
    store.values.set(SAVED_KEY, bytes);
    const result = persistScreens(store, saveScreen(readScreens(store), `Screen ${i}`, DEFAULT_SCREEN, at).records);
    expect(result.persisted).toBe(true);
    expect(store.values.get(i === 1 ? UNREADABLE_BACKUP_KEY : `${UNREADABLE_BACKUP_KEY}.${i}`)).toBe(bytes);
  }
  store.values.set(SAVED_KEY, "unreadable-6{");
  const refused = persistScreens(store, saveScreen(readScreens(store), "Six", DEFAULT_SCREEN, at).records);
  expect(refused.persisted).toBe(false);
  expect(store.values.get(SAVED_KEY)).toBe("unreadable-6{");
});

test("an edited legacy library is backed up again after restore and re-migration (nothing silently lost)", () => {
  const store = storage();
  const v1 = (name: string) => JSON.stringify({ schema_version: "P08_SAVED_V1", records: [{ id: "LEGACYID01", name, query: "min_rs=50", created_at: at, updated_at: at }] });
  store.values.set(SAVED_KEY, v1("first"));
  persistScreens(store, readScreens(store).records);
  expect(store.values.get(LEGACY_BACKUP_KEY)).toBe(v1("first"));
  restoreLegacyScreens(store);
  store.values.set(SAVED_KEY, v1("edited in the older build"));
  persistScreens(store, readScreens(store).records);
  expect(store.values.get(`${LEGACY_BACKUP_KEY}.2`)).toBe(v1("edited in the older build"));
});

test("restoring a legacy backup keeps the current V2 library instead of discarding work saved since migration", () => {
  const store = storage();
  store.values.set(SAVED_KEY, JSON.stringify({ schema_version: "P08_SAVED_V1", records: [{ id: "LEGACYID01", name: "old", query: "min_rs=50", created_at: at, updated_at: at }] }));
  persistScreens(store, readScreens(store).records);
  const library = persistScreens(store, saveScreen(readScreens(store), "Work after migration", DEFAULT_SCREEN, at).records);
  const current = store.values.get(SAVED_KEY)!;
  expect(library.records.length).toBeGreaterThan(0);
  restoreLegacyScreens(store);
  expect(store.values.get(`${SAVED_KEY}.pre-restore-backup`)).toBe(current);
});

test("import merges and never replaces the existing library; collisions get fresh identities", () => {
  const store = storage();
  const library = persistScreens(store, saveScreen(readScreens(store), "Keep me", DEFAULT_SCREEN, at).records);
  expect(mergeImported(library, []).records).toHaveLength(1);
  const incoming = importScreens(exportScreens(library)).records;
  const merged = mergeImported(library, incoming, at);
  expect(merged.records).toHaveLength(2);
  expect(new Set(merged.records.map(item => item.id)).size).toBe(2);
  expect(merged.records.some(item => item.name === "Keep me")).toBe(true);
  expect(() => mergeImported({ ...library, records: Array.from({ length: 50 }, (_, i) => ({ ...library.records[0], id: `ID${String(i).padStart(8, "0")}` })) }, incoming)).toThrow(/limit/);
});

test("legacy numeric filters reject hexadecimal spellings and names reject bidirectional controls", () => {
  expect(() => legacyQueryToScreen("min_price=0x10")).toThrow(/numeric/);
  expect(() => legacyQueryToScreen("min_price=1e2")).not.toThrow();
  expect(() => saveScreen(readScreens(storage()), "evil\u202Egnp", DEFAULT_SCREEN, at)).toThrow(/name/);
});
