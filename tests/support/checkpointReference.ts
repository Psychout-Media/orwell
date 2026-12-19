/**
 * ORW-1703: the integrity checkpoint EXACTLY as it was before ORW-1703 made it cheaper, kept as the reference the equivalence tests run beside the real one (the checkpoint body of
 * `Orchestrator.checkpoint`, `isSuperset` and `patternsFoundIn`, copied verbatim from main at 4a1078674; only the names are prefixed, `when` is 0 and the player sweep is called directly).
 * Test-only: nothing in src imports it. Roles only.
 */
import type { UserSandbox } from "../../src/composition/registry";
import type { Fault, Trigger } from "../../src/composition/orchestrator";
import type { SessionSnapshot } from "../../src/engine/sessionSnapshot";
import { toGameState, sessionCoreCounts, sessionCoreCountsNonDecreasing, sessionCoreSupersetViolation } from "../../src/engine/sessionSnapshot";
import { counts, countsNonDecreasing, provenEqual, type GameState, type PersistedCharacter } from "../../src/domain/saveState";
import { PLAYER } from "../../src/domain/ids";

const sameJson = (a: unknown, b: unknown): boolean => provenEqual(a, b) || JSON.stringify(a) === JSON.stringify(b);

const AUTHORABLE_FACETS: ReadonlyArray<keyof PersistedCharacter> = [
  "biography", "physicalCharacteristics", "vocation",
];

function isSanctionedProfileUpgrade(early: PersistedCharacter, late: PersistedCharacter): boolean {
  // (1) strictly floor → authored.
  if (early.deepProfileAuthored === true || late.deepProfileAuthored !== true) return false;
  // (2) every field OTHER than the authorable facets (+ the provenance flag itself) must be byte-identical
  // — the upgrade can never smuggle a change into the byte-stable identity. Compare both with those keys
  // stripped from BOTH sides.
  const strip = (c: PersistedCharacter): Record<string, unknown> => {
    const rest: Record<string, unknown> = { ...(c as unknown as Record<string, unknown>) };
    for (const k of AUTHORABLE_FACETS) delete rest[k as string];
    delete rest["deepProfileAuthored"];
    return rest;
  };
  if (!sameJson(strip(early), strip(late))) return false;
  // (3) a public facet the floor HAD may never be dropped to absent on the upgrade (value→value only).
  for (const k of AUTHORABLE_FACETS) {
    if (early[k] !== undefined && late[k] === undefined) return false;
  }
  return true;
}

export function referenceIsSuperset(later: GameState, earlier: GameState, opts: { trustEventPrefix?: boolean } = {}): boolean {
  const trust = opts.trustEventPrefix === true;

  // The append-only-prefix guard (R3): trust the immutable, already-verified prefix and check only that
  // it was not truncated and its START/END boundary is intact — O(1), vs the full O(prefix) re-scan.
  const prefixIntact = (late: readonly unknown[], early: readonly unknown[]): boolean => {
    if (late.length < early.length) return false; // truncated
    const n = early.length;
    if (n > 0) {
      if (!sameJson(late[0], early[0])) return false;
      if (!sameJson(late[n - 1], early[n - 1])) return false;
    }
    return true;
  };

  // Events — the dominant append-only accumulator.
  if (trust) {
    if (!prefixIntact(later.events, earlier.events)) return false;
  } else {
    const laterEvents = new Map(later.events.map((e) => [e.id, e]));
    for (const e of earlier.events) {
      const l = laterEvents.get(e.id);
      if (!l || !sameJson(l, e)) return false;
    }
  }

  // Knowledge facts — append-only by id (`pushKnown` mints a fresh `know:N` and never mutates a prior
  // fact). The flattened projection is per-entity-grouped, so it is NOT a clean positional prefix (a new
  // fact for an existing holder lands mid-array); the id-keyed map is order-independent either way. On the
  // fast path we verify id PRESENCE only (no per-fact `sameJson` — the JSON.stringify per element was the
  // O(knowledge) cost), which catches every drop/replacement; the append-only contract covers an in-place
  // body rewrite, re-verified by the periodic full re-scan. The default path keeps the full content check.
  const laterFacts = new Map(later.knowledge.map((k) => [`${k.entity}:${k.fact.id}`, k.fact]));
  for (const k of earlier.knowledge) {
    const l = laterFacts.get(`${k.entity}:${k.fact.id}`);
    if (l === undefined) return false;
    if (!trust && !sameJson(l, k.fact)) return false;
  }

  const laterSusp = new Map((later.suspicions ?? []).map((s) => [`${s.entity}:${s.suspicion.id}`, s.suspicion]));
  for (const s of earlier.suspicions ?? []) {
    const l = laterSusp.get(`${s.entity}:${s.suspicion.id}`);
    if (!l || !sameJson(l, s.suspicion)) return false;
  }

  const laterVault = new Set(later.vaultIds ?? []);
  for (const id of earlier.vaultIds ?? []) if (!laterVault.has(id)) return false;

  const laterEdges = new Set(later.relationships.map((e) => `${e.from}->${e.to}`));
  for (const e of earlier.relationships) if (!laterEdges.has(`${e.from}->${e.to}`)) return false;

  for (const [id, early] of Object.entries(earlier.characters)) {
    const late = later.characters[id];
    if (!late) return false;
    if (sameJson(late, early)) continue;
    // The static CHARACTER is byte-stable — EXCEPT the ONE sanctioned season-start UPGRADE (#1067): the FE
    // authoring write-back (`recordCastProfile`) replaces the seeded-floor PUBLIC deep-profile facets
    // (`biography` / `physicalCharacteristics` / `vocation` / `appearance`) with a richer authored version.
    // That is an accretion of detail, not the memory-thinning this guard exists to catch — but a byte-
    // compare can't tell the two apart, so the `deepProfileAuthored` provenance flag is the discriminator
    // (mirrors the 0062 worldSnapshot web_search upgrade just below). The upgrade is permitted ONLY when:
    //   (a) the earlier side was NOT yet authored AND the later side IS — strictly one-directional, so an
    //       authored profile can never drift/thin back (`true → true` falls through to the byte-compare and
    //       a `true → unset` regression is refused);
    //   (b) EVERY field OTHER than the four authorable public facets is byte-identical — the upgrade may
    //       never smuggle a change into the byte-stable identity (archetype/stats/background/ethnicity/…);
    //   (c) `biography` does not SHORTEN — the authored bio must be at least as rich as the floor it
    //       replaces (defense in depth: the floor stays the lower bound even on the sanctioned path).
    if (!isSanctionedProfileUpgrade(early, late)) return false;
  }

  // 0062 — the move-in zeitgeist snapshot is a FROZEN artifact: once captured it must never regenerate
  // or drift (it is the world the cast moved in WITH). Byte-compare it like a static character, with ONE
  // sanctioned exception: the FE's one-time `web_search` REPLACEMENT of the deterministic fallback at
  // season creation (§8) is a legitimate UPGRADE, not degradation. So a `model-framed`/`absent` earlier
  // snapshot may be replaced by a `web_search` one; a `web_search` snapshot is then frozen forever, and a
  // fallback may never drift to a DIFFERENT fallback. An earlier save WITHOUT one may also gain one later
  // (a capture after a pre-0062 resume) — accretion, not degradation. Everything else is a frozen byte-compare.
  if (earlier.worldSnapshot !== undefined && !sameJson(later.worldSnapshot, earlier.worldSnapshot)) {
    const earlierSrc = (earlier.worldSnapshot as { source?: string }).source;
    const laterSrc = (later.worldSnapshot as { source?: string } | undefined)?.source;
    const upgradeToCapture = earlierSrc !== "web_search" && laterSrc === "web_search";
    if (!upgradeToCapture) return false;
  }

  // Soul memory / emotionalHistory — the OTHER dominant append-only accumulator (every off-screen scene
  // pushes a memory note; the arc samples grow every tick). Both are clean positional append-only arrays,
  // so the fast path trusts the prefix exactly like events (length + boundary), turning the per-soul cost
  // from O(memory) `sameJson` comparisons into O(1). The default path keeps the full prefix-equality check.
  const fullPrefix = (late: readonly unknown[], early: readonly unknown[]): boolean =>
    late.length >= early.length && early.every((v, i) => sameJson(late[i], v));
  const prefixOk = trust ? prefixIntact : fullPrefix;

  for (const [id, early] of Object.entries(earlier.souls)) {
    const late = later.souls[id];
    if (!late) return false;
    if (!prefixOk(late.memory, early.memory)) return false;
    if (!prefixOk(late.emotionalHistory, early.emotionalHistory)) return false;
    if (late.relationshipBeliefs.length < early.relationshipBeliefs.length) return false;
  }
  return true;
}


export function referencePatternsFoundIn(text: string, patterns: Iterable<string>): Set<string> {
  const found = new Set<string>();
  const unique = new Set<string>();
  let k = 16;
  for (const p of patterns) if (p) { unique.add(p); if (p.length < k) k = p.length; }
  if (unique.size === 0 || text.length < k) return found;
  const B = 0x9e3779b1 | 0;
  let top = 1; // B^(k-1): the weight of the code unit that leaves the window
  for (let i = 1; i < k; i++) top = Math.imul(top, B);
  const filed = new Map<number, string[]>();
  for (const p of unique) {
    let h = 0;
    for (let i = 0; i < k; i++) h = (Math.imul(h, B) + p.charCodeAt(i)) | 0;
    const list = filed.get(h);
    if (list) list.push(p); else filed.set(h, [p]);
  }
  let h = 0;
  for (let i = 0; i < k; i++) h = (Math.imul(h, B) + text.charCodeAt(i)) | 0;
  for (let at = 0; ; at++) {
    const list = filed.get(h);
    if (list) for (const p of list) if (!found.has(p) && text.startsWith(p, at)) found.add(p);
    if (at + k >= text.length) break;
    h = (Math.imul((h - Math.imul(text.charCodeAt(at), top)) | 0, B) + text.charCodeAt(at + k)) | 0;
  }
  return found;
}

/** The pre-ORW-1703 `Orchestrator.checkpoint`, verbatim. */
export function referenceCheckpoint(
  baseline: SessionSnapshot,
  candidate: SessionSnapshot,
  sandbox: UserSandbox,
  trigger: Trigger = "player-turn",
  opts: { requireDailyEvent?: boolean; trustEventPrefix?: boolean } = {},
): Fault[] {
    const faults: Fault[] = [];
    const when = 0;
    const gsBase = toGameState(baseline);
    const gsCand = toGameState(candidate);

    // Non-degradation (0007): nothing previously persisted may be dropped. R3 — the append-only event
    // PREFIX may be trusted on the fast path (the orchestrator runs a FULL re-verification periodically);
    // every other dimension is fully verified, and a net DROP is always caught by countsNonDecreasing.
    // PERSIST-8: the 0007 GameState projection predates features 0058–0107, so it never covered the
    // newer SessionCore dimensions (deals, deepProfiles, confideState, secrets-as-power, nomination
    // history, texture overrides, …) — a regression there was invisible to this gate. `sessionCore*`
    // (src/engine/sessionSnapshot.ts) is the engine-layer companion check, same discipline, always
    // fully verified (these maps are small — no fast-path relaxation needed).
    const firstDropped = (later: object, earlier: object): string | null => {
      for (const k of Object.keys(earlier)) if ((later as Record<string, number>)[k] < (earlier as Record<string, number>)[k]) return k;
      return null;
    };
    let degradation: string | null = null;
    if (!referenceIsSuperset(gsCand, gsBase, { trustEventPrefix: opts.trustEventPrefix === true })) degradation = "gameState";
    else if (!countsNonDecreasing(counts(gsCand), counts(gsBase))) degradation = `gameState.counts.${firstDropped(counts(gsCand), counts(gsBase)) ?? "?"}`;
    else {
      const core = sessionCoreSupersetViolation(candidate, baseline, { trustPrefix: opts.trustEventPrefix === true });
      if (core !== null) degradation = `sessionCore.${core}`;
      else if (!sessionCoreCountsNonDecreasing(sessionCoreCounts(candidate), sessionCoreCounts(baseline))) {
        degradation = `sessionCore.counts.${firstDropped(sessionCoreCounts(candidate), sessionCoreCounts(baseline)) ?? "?"}`;
      }
    }
    if (degradation !== null) {
      faults.push({ when, kind: "degradation", detail: degradation });
    }
    // Daily-event (0008): a progression advance must produce ≥1 new event. A player-turn COMMIT
    // (B41) opts out — not every player tool call adds a beat (a deal, a surfacing, a DR entry).
    const requireDailyEvent = opts.requireDailyEvent ?? trigger !== "audit";
    if (requireDailyEvent && counts(gsCand).events <= counts(gsBase).events) {
      faults.push({ when, kind: "no-daily-event" });
    }
    // Vault Wall (0001): no hidden event's content may appear in the player projection — UNLESS the
    // player legitimately holds it through a real pathway (B27b: gossip/overhears/tellings surface
    // sanctioned, traceable beliefs; flagging those would refuse every legal propagation). The 0001
    // sentinel canary remains the precise guard for content with NO pathway to the player.
    // Hidden contents are APPEND-ONLY (a hidden event is never mutated/removed — the same contract
    // `trustEventPrefix` rests on) and a vault-leak fault is TERMINAL (it rolls back, never commits) —
    // so a committed baseline holds ZERO unsanctioned hidden content in its view. On the fast path the
    // baseline's hidden PREFIX was therefore already verified leak-free; we re-scan only the hidden
    // contents NEW since the baseline against the full current view (O(Δ) rather than O(hidden×view),
    // the per-season quadratic this guard's `includes` scan was — CPU-profiled as ~88% of checkpoint
    // time). The full set is re-scanned on the first commit and at least every R3_FULL_CHECK_EVERY
    // commits (the SAME periodic belt-and-suspenders window `isSuperset`'s prefix trust uses), so the
    // rare case of an OLD hidden content newly surfacing verbatim in a re-rendered view is bounded
    // identically to the superset guard the owner sanctioned. The 0001 sentinel canary + the structural
    // Vault Wall remain the precise guards; this is the orchestrator's defense-in-depth.
    const allHidden = candidate.events.filter((e) => e.hidden).map((e) => e.content);
    const baselineHiddenCount = opts.trustEventPrefix === true
      ? baseline.events.reduce((n, e) => n + (e.hidden ? 1 : 0), 0)
      : 0;
    const hidden = baselineHiddenCount > 0 ? allHidden.slice(baselineHiddenCount) : allHidden;
    if (hidden.length > 0) {
      const view = sandbox.player.vaultLeakSweep();
      const playerFacts = (candidate.knowledge?.knowledge?.[PLAYER] ?? [])
        .filter((f) => /^(told-by:|overheard:|gossip|surfaced)/.test(f.pathway))
        .map((f) => f.content);
      // ORW-792: words the player had BEFORE the hidden record was written tell them nothing new (an engine line that happens to repeat one they saw). Order decides, so the other direction (hidden first,
      // then shown) is still a leak.
      const saidFirst = (c: string): boolean => {
        for (const e of candidate.events) {
          if (e.hidden && e.content === c) return false;
          if (!e.hidden && e.witnessSet.includes(PLAYER) && e.content.includes(c)) return true;
        }
        return false;
      };
      const sanctioned = (c: string): boolean => playerFacts.some((f) => f.includes(c)) || saidFirst(c);
      // ORW-832: one pass over the view for every hidden line at once (was one `view.includes` scan per line: hidden x view, both growing with the season); the same verdict.
      if ((hidden.length <= 12 ? hidden.filter((c) => c && view.includes(c)) : [...referencePatternsFoundIn(view, hidden)]).some((c) => !sanctioned(c))) faults.push({ when, kind: "vault-leak" });
    }
    return faults;
}
