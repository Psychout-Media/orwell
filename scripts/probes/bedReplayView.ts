/**
 * ORW-1607 - what a repeated bed (the same `turnIn` idempotency key) must replay unchanged.
 *
 * A keyed `turnIn` replay returns the stored first view. The ONE field allowed to differ is `beatsCommitted` (ORW-1017): the MCP
 * server adds it to a call's result only when THAT call committed beats, for the front end's sync ledger. The first bed commits
 * beats (it carries the count); the replay commits none (it carries no count). It is accounting for the ledger, not part of the
 * wake-up the player is shown. Every other field must match byte for byte, so a real change in the replayed view still fails N3.
 * Why the replay must NOT repeat the first count: the ledger SUMS `beatsCommitted` per tool (frontend/src/orwell_sync_ledger.py,
 * `_note_window_beats`), so a repeat that carried it would count the first bed's beats twice whenever both replies arrive. A repeat
 * with no count falls back to the ledger's cap of two per call (`classify_gap`), and a bed dispatched inside a ledgered turn is never
 * summed at all (`note_engine_write` returns first).
 */
export const BED_REPLAY_ACCOUNTING_FIELDS = ["beatsCommitted"] as const;

/** The bed reply without the per-call accounting fields: the view a replay must repeat exactly. */
export function bedReplayView(result: unknown): unknown {
  if (result === null || typeof result !== "object" || Array.isArray(result)) return result;
  const out: Record<string, unknown> = { ...(result as Record<string, unknown>) };
  for (const f of BED_REPLAY_ACCOUNTING_FIELDS) delete out[f];
  return out;
}

/** N3's comparison: the replay shows the same view as the first bed, and carries no accounting field (a replay commits nothing, so a beat
 * count on it, even one equal to the first bed's, is a wrong report the ledger would sum twice). */
export function sameBedView(first: unknown, replay: unknown): boolean {
  if (replay !== null && typeof replay === "object" && BED_REPLAY_ACCOUNTING_FIELDS.some((f) => f in (replay as object))) return false;
  return JSON.stringify(bedReplayView(first)) === JSON.stringify(bedReplayView(replay));
}
