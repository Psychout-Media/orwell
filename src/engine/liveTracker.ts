/**
 * ORW-1489 (ORW-1464 step 4): which top-level keys of the live loop may have changed since the last per-turn export.
 *
 * `trackLive` wraps the live-loop object in a Proxy that records, per top-level key, "this key's value was handed to a caller as an object, or was written, or was deleted". The export
 * (`GameSessionAdapter.cloneLiveShared`) hands the previous clone of every UNMARKED object key out again with no comparison at all, and only compares-then-clones the marked ones.
 *
 * Why a writer cannot be missed: every mutation of the loop is either (a) a write/delete/define on the top-level object (the set / deleteProperty / defineProperty traps mark the key), or
 * (b) a nested write, which needs a reference to the nested object, which in the usual case comes from reading the top-level key (a reference handed in through the set trap, or one taken before an export and kept, is the hole below) (the get trap marks every key read as an object, before the caller can write
 * through it). Reads of primitive keys are not marked (a primitive cannot be written through). The mark is a superset of "touched" by construction (a read-only look also marks; it costs one compare).
 * The one hole is a nested reference obtained BEFORE an export and written AFTER it with no new read of its key in between; the self-check (on every export when `setLiveExportStrict(true)` is set (a test seam), otherwise
 * on every `LIVE_EXPORT_CHECK_EVERY`-th) compares every unmarked key's shared clone with the live value, and a mismatch throws (strict) or is recorded as a fault and healed by re-cloning.
 */
export const LIVE_EXPORT_CHECK_EVERY = 64;

/** A key the export treated as unchanged (no mark) but whose live value no longer equals the clone it was about to share. */
export class LiveExportMissError extends Error {
  readonly keys: readonly string[];
  constructor(keys: readonly string[]) {
    super(`live export: key(s) ${keys.join(", ")} changed without being marked (a writer bypassed the tracked live object)`);
    this.name = "LiveExportMissError";
    this.keys = keys;
  }
}

/**
 * ORW-1762: `epochs` (optional) counts, per top-level key, every access that `dirty` marks (an object handed out, a write, a delete, a define) and is never cleared by an export, so "nobody has
 * touched this key since I last looked" is a question a memo can ask (`GameSessionAdapter.foldAtCommit`). Same superset argument as `dirty`: a nested write needs a reference that came from a read
 * of its key, which counts. The one hole is the same one (a nested reference taken earlier and written later); the memo's strict seam checks it.
 */
export function trackLive<T extends object>(raw: T, dirty: Set<string>, epochs?: Map<string, number>): T {
  const bump = (k: string): void => { dirty.add(k); if (epochs) epochs.set(k, (epochs.get(k) ?? 0) + 1); };
  return new Proxy(raw, {
    get(t, k) {
      const v = (t as Record<string | symbol, unknown>)[k];
      if (typeof v === "object" && v !== null && typeof k === "string") bump(k);
      return v;
    },
    set(t, k, v) {
      if (typeof k === "string") bump(k);
      (t as Record<string | symbol, unknown>)[k] = v;
      return true;
    },
    deleteProperty(t, k) {
      if (typeof k === "string") bump(k);
      return Reflect.deleteProperty(t, k);
    },
    defineProperty(t, k, d) {
      if (typeof k === "string") bump(k);
      return Reflect.defineProperty(t, k, d);
    },
  });
}
