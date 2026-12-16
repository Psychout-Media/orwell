import type { EntityId } from "../domain/ids";
import { COMMON_WORD_NAMES } from "./commonWordNames";
import type { RandomnessSource } from "../ports/RandomnessSource";
import { SeededRandom } from "../adapters/random/SeededRandom";
import { hashSeed } from "./characterFactory";
import type { Houseguest } from "./characterFactory";
import { nameGenderOf, pickGivenNameFor } from "./data/nameGender";
import type { NameGender } from "./data/nameGender";
import {
  MIN_BIPOC, MIN_QUEER, MIN_PER_BINARY_GENDER, MIN_PER_AGE_BAND, MAX_PER_AGE_BAND,
  AGE_BANDS, AGE_ELIGIBILITY_FLOOR, ageBandOf,
  BIPOC_ETHNICITIES, NON_BIPOC_ETHNICITIES, ALL_ETHNICITIES, MAX_PER_ETHNICITY,
  GENDER_PRESENTATIONS, MAX_NONBINARY, nonbinaryRateForAge,
  ORIENTATIONS, QUEER_ORIENTATIONS, PUBLICLY_OUT_PROB, nonStraightRateForAge, NON_STRAIGHT_LABEL_WEIGHTS,
} from "./diversityConstants";
import type { EthnicityIdentity, GenderPresentation, Orientation } from "./diversityConstants";

/**
 * Feature 0063 — the casting diversity floor: engine-guaranteed FLOORS (BIPOC ≥ MIN_BIPOC, LGBTQ+ ≥
 * MIN_QUEER, gender roughly balanced, ages spread across bands), an ethnicity-grounded identity facet,
 * and a character-driven sexual-orientation model split across the Vault Wall by DISCLOSURE.
 *
 * RNG ISOLATION (the #338 lesson — CRITICAL): EVERY diversity-attribute draw (ethnicity / gender /
 * orientation / disclosure) runs on a DEDICATED, isolated seeded sub-stream forked off the cast seed via
 * `hashSeed`, NEVER the shared house/competition/vote stream. These attributes are DESCRIPTIVE ONLY —
 * they never feed a competition, a vote, or any outcome — so the public competition/vote sequence is
 * byte-for-byte unchanged with or without them. (Verified by the juryReach gate + a golden test.)
 *
 * VALIDATE / REPAIR (the L28 caps' symmetric operation): the layer is DEALT off the sub-stream, then a
 * post-pass CHECKS each floor and REPAIRS the minimum number of picks to satisfy it (swap the next
 * legal-ish draw, never spin — the same guard-budget discipline `spreadFacet` uses). Deterministic per
 * seed and player-INDEPENDENT (the sub-stream keys off the cast's seeded NAMES, never the player).
 *
 * THE VAULT SPLIT: the layer returns PUBLIC facets (ethnicity, gender presentation, an out orientation)
 * that fold onto the byte-stable public Character, AND a HIDDEN `privateOrientations` map (closeted /
 * not-yet-out houseguests) that the caller seals into the Vault — it NEVER appears on any player or
 * admin projection until a 0002 pathway surfaces it.
 */

/** The PUBLIC, Vault-free diversity facets that fold onto a houseguest's byte-stable Character. */
export interface PublicDiversityFacets {
  /** The heritage / cultural-identity label — a lived facet of a full character (§3.2). */
  ethnicity: string;
  /** Whether this houseguest counts toward the BIPOC floor (engine-internal; not a projected stat). */
  bipoc: boolean;
  /** The grounded complexion cue 0058's physicalCharacteristics.skinTone reads (so text+portrait agree). */
  skinTone: string;
  /** How the houseguest presents — descriptive PUBLIC facet, never a competition input (§3.3). */
  genderPresentation: GenderPresentation;
  /**
   * #1140 — the (possibly RE-PICKED) display name. The given-name TOKEN is swapped to one of the final
   * `genderPresentation` (KEEPING the surname) whenever the drawn name disagreed with the final facet, so
   * the NAME, the portrait, and the narration all read the same gender (no "Marlon, a woman" mismatch).
   * PRESENT only when the name actually changed from the drawn one; ABSENT ⇒ the drawn name already cohered
   * (the caller keeps the existing Character name). Descriptive-only — a public string, never a game input.
   */
  name?: string;
  /**
   * The (possibly age-spread-REPAIRED) age — descriptive only (age is NOT a competition/vote input), so
   * the caller writes it back onto the public Character to satisfy the age-band floor. Equal to the
   * drawn age when no repair was needed. The ageLook (0058) then reads this so text+portrait agree.
   */
  age: number;
  /**
   * #1140 — now ALWAYS true by construction: after the gender repairs are final, any draft whose name
   * disagreed with the final presentation has its given name RE-PICKED to match (above). Retained as
   * provenance (`coherenceFlipped` still records that the gender-balance repair flipped a draft), and as a
   * standing invariant the tests assert: `nameGenderOf(name)` agrees with `genderPresentation` for everyone.
   */
  nameCoheres: boolean;
  /**
   * ORW-1471 — PRESENT (true) only for a NONBINARY houseguest whose given name reads as a man's or a woman's
   * (not a unisex one). Allowed on purpose (owner ruling 2026-12-04: a nonbinary houseguest with a traditionally
   * gendered name is fine and is not "corrected"), so it is a RECORDED, deliberate outcome, never an accident of
   * a skipped rename. Engine-internal provenance; never folded onto the Character.
   */
  nonbinaryKeepsGenderedName?: true;
  /** A PUBLICLY-OUT orientation (the house knows it) — a public facet; ABSENT when held privately. */
  outOrientation?: Orientation;
}

/**
 * The AI-driven half of the 0063 diversity floor (the 2026-06-23 ruling, issue #544) — the LLM-PROPOSED
 * descriptive identity facets for ONE houseguest, written BACK to the engine via `recordCastIdentity`.
 * Every field is OPTIONAL and DESCRIPTIVE-ONLY (heritage / gender presentation / orientation / disclosure /
 * age) — NEVER a hidden game weight (those stay engine-seeded; anti-sycophancy + the juryReach calibration
 * depend on the seeded, net-zero-balanced Day-1 read).
 *
 * The engine does NOT trust this blindly: each proposed value is matched against the known pools and folded
 * in as the INITIAL deal (replacing the seeded random pick), then the SAME validate/repair pipeline runs to
 * GUARANTEE the four floors hold regardless of what the model returns (a lazy/biased model can never skew
 * the cast). An unrecognized/absent field falls back to the engine's seeded deal for that houseguest — so
 * with NO proposal the layer is byte-identical to `generateDiversityLayer` (graceful degradation).
 */
export interface ProposedIdentityFacets {
  /** The proposed heritage label — matched (case-insensitively) against `ALL_ETHNICITIES`; unknown ⇒ seeded deal. */
  ethnicity?: string;
  /** The proposed gender presentation — accepted only if it is one of the known presentations. */
  genderPresentation?: GenderPresentation;
  /** The proposed orientation — accepted only if it is one of the known orientations. */
  orientation?: Orientation;
  /** Whether the (queer) orientation is publicly out; absent ⇒ the engine's seeded disclosure roll decides. */
  out?: boolean;
  /** The proposed age — accepted only at/above the eligibility floor (descriptive; never a game input). */
  age?: number;
}

/** The per-houseguest layer: public facets + (when private) the Vault-sealed orientation. */
export interface DiversityLayer {
  /** Public facets per NPC id — fold onto the byte-stable Character. */
  public: Record<EntityId, PublicDiversityFacets>;
  /**
   * The HIDDEN, Vault-sealed orientation per NPC id — present ONLY for houseguests who hold their
   * orientation privately (closeted / not-yet-out). The caller seals these; they NEVER project. Out
   * houseguests are absent here (their orientation is the public `outOrientation`).
   */
  privateOrientations: Record<EntityId, Orientation>;
  /** ORW-906: how many recognized non-straight orientation proposals there were, how many the engine changed for not fitting (`unfit`), and how many the age-rate roll refused (`rateRefused`, information). Counts only (never a word or an id), safe to project. */
  orientationProposals?: { proposed: number; unfit: number; rateRefused: number };
}

/** Internal working record (one per NPC) — assembled, then validated/repaired, then split. */
interface Draft {
  id: EntityId;
  name: string;
  nameGender: NameGender;
  age: number;
  ethnicity: EthnicityIdentity;
  genderPresentation: GenderPresentation;
  orientation: Orientation;
  /** ORW-893: the orientation was a recognized model proposal (kept as proposed; only the seeded deal is fitted to gender). ORW-1499: set only when the proposal was accepted. */
  orientationProposed?: boolean;
  /** ORW-906: a recognized non-straight proposal the age-rate roll refused (counted, never named). */
  rateRefused?: boolean;
  /** ORW-1499: the model's proposed orientation (recognized), weighed against the age-rate roll at step 2.45. */
  proposedOrientation?: Orientation;
  /** ORW-1471: the engine's own nonbinary roll (real age-specific rate) allows THIS houseguest to be nonbinary. */
  nbAllowed: boolean;
  /** True when the orientation is public (out); false when held privately (Vault-sealed). */
  out: boolean;
  /** True when the balance repair had to flip a clearly-gendered name (a bounded, documented exception). */
  coherenceFlipped?: boolean;
  /** #1140 — the RE-PICKED display name when the drawn name disagreed with the final gender presentation
   * (given-name token swapped to the target gender, surname kept). Absent ⇒ the drawn name already cohered. */
  renamed?: string;
}

/** ORW-1499: the non-straight word for a houseguest the age-rate roll allows, from one uniform draw (descriptive only). gay stands for both same-gender words and is fitted to the gender presentation by `coherentOrientation`. */
const NON_STRAIGHT_WEIGHT_TOTAL = NON_STRAIGHT_LABEL_WEIGHTS.reduce((s, [, w]) => s + w, 0);
function pickNonStraightLabel(u: number): Orientation {
  let r = u * NON_STRAIGHT_WEIGHT_TOTAL;
  for (const [o, w] of NON_STRAIGHT_LABEL_WEIGHTS) { r -= w; if (r < 0) return o; }
  return NON_STRAIGHT_LABEL_WEIGHTS[NON_STRAIGHT_LABEL_WEIGHTS.length - 1]![0];
}
/**
 * ORW-906: a model's PROPOSED gay/lesbian word is changed only when it truly contradicts the presentation: "lesbian" on a man becomes "gay", and "gay" or "lesbian" on a nonbinary houseguest becomes "queer".
 * "gay" on a woman is a real usage and stands: the attraction reading (`canBeDrawnTo`) takes gay and lesbian alike as drawn to the same presentation, so a gay woman is drawn to women. Every other word stands.
 */
export function fitProposedOrientation(o: Orientation, g: GenderPresentation): Orientation {
  if (o === "lesbian" && g === "man") return "gay";
  if ((o === "gay" || o === "lesbian") && g === "nonbinary") return "queer";
  return o;
}
/** gay/lesbian fitted to the gender presentation: a man is gay, a woman is lesbian, a nonbinary houseguest is queer. Every other orientation stands. */
export function coherentOrientation(o: Orientation, g: GenderPresentation): Orientation {
  if (o !== "gay" && o !== "lesbian") return o;
  return g === "man" ? "gay" : g === "woman" ? "lesbian" : "queer";
}

const orientationSpec = (o: Orientation) => ORIENTATIONS.find((s) => s.orientation === o)!;
const isQueer = (o: Orientation): boolean => orientationSpec(o).queer;

/** Counts toward the LGBTQ+ floor: a non-straight orientation OR a nonbinary presentation (owner #4). */
function countsQueer(d: Pick<Draft, "orientation" | "genderPresentation">): boolean {
  return isQueer(d.orientation) || d.genderPresentation === "nonbinary";
}

/**
 * A WEIGHTED capped draw (owner amendment 2026-06-23): pick from `pool` proportional to `weightOf`,
 * restricted to entries still under their per-key `maxEach`. This is what makes a cast approximate U.S.
 * population rates instead of dealing uniformly over a BIPOC-heavy pool (the old ~70% skew). The cap
 * still flattens the high-weight heritages so no single one dominates. Deterministic off the seeded rng;
 * relaxes to the full pool (never spins) if every entry has hit its cap.
 */
function pickWeightedCapped<T>(
  rng: RandomnessSource, pool: readonly T[], keyOf: (t: T) => string,
  uses: Map<string, number>, maxEach: number, weightOf: (t: T) => number,
): T {
  const avail = pool.filter((v) => (uses.get(keyOf(v)) ?? 0) < maxEach);
  const from = avail.length ? avail : pool;
  const total = from.reduce((s, v) => s + Math.max(0, weightOf(v)), 0);
  let pick: T = from[from.length - 1]!;
  if (total > 0) {
    let r = rng.next() * total;
    for (const v of from) {
      r -= Math.max(0, weightOf(v));
      if (r <= 0) { pick = v; break; }
    }
  } else {
    pick = from[rng.int(from.length)]!; // all-zero weights ⇒ uniform fallback
  }
  uses.set(keyOf(pick), (uses.get(keyOf(pick)) ?? 0) + 1);
  return pick;
}

/** Case-insensitive lookup of a proposed heritage label against the known pool (unknown ⇒ undefined). */
function ethnicityByHeritage(label: string | undefined): EthnicityIdentity | undefined {
  if (!label) return undefined;
  const want = label.trim().toLowerCase();
  return want ? ALL_ETHNICITIES.find((e) => e.heritage.toLowerCase() === want) : undefined;
}

const isKnownGenderPresentation = (v: unknown): v is GenderPresentation =>
  v === "man" || v === "woman" || v === "nonbinary";
const isKnownOrientation = (v: unknown): v is Orientation =>
  typeof v === "string" && ORIENTATIONS.some((o) => o.orientation === v);

/**
 * Generate + validate/repair the diversity layer for the whole cast off a DEDICATED isolated sub-stream.
 * `seed` is the cast seed; the sub-streams fork off it via `hashSeed` (never the shared house stream).
 * The houseguests supply their seed-stable NAME (for gender coherence) and AGE (for the age-band floor);
 * NO competition-relevant draw happens here, so the season's outcome sequence is unchanged.
 *
 * `proposed` (issue #544 — the AI-driven half) optionally supplies the LLM's PROPOSED descriptive facets
 * per NPC id; each recognized field SEEDS the initial deal in place of the seeded random pick (an
 * unrecognized/absent field falls back to the seeded pick), then the SAME repair pipeline below runs.
 * Absent `proposed` (the live-game path / no model) is byte-identical to the pre-#544 deal.
 *
 * #1140 — the gender-coherent RENAME pass (step 7.5) avoids collisions only with given names already in THIS
 * cast. CROSS-SEASON name memory (NAME-1/#547) is applied SEPARATELY by the caller AFTER this layer (the
 * `decollidePriorNames` post-pass in GameSessionAdapter), so the warm-cast and plain-restart paths — which
 * adopt vs. re-seed — stay byte-identical here (this layer never sees prior-season names).
 */
export function generateDiversityLayer(
  seed: number, npcs: readonly Houseguest[], proposed?: Record<EntityId, ProposedIdentityFacets>,
): DiversityLayer {
  // Dedicated, isolated sub-streams — each forked off the cast seed, NEVER the shared house stream.
  const ethRng = new SeededRandom(hashSeed(`${seed}:diversity:ethnicity`));
  const genRng = new SeededRandom(hashSeed(`${seed}:diversity:gender`));
  const orRng = new SeededRandom(hashSeed(`${seed}:diversity:orientation`));
  const discRng = new SeededRandom(hashSeed(`${seed}:diversity:disclosure`));

  // ── 1. Initial deal (capped spreads, off the sub-streams) ────────────────────────────────────────
  // The seeded RANDOM picks are ALWAYS DRAWN (every NPC consumes one ethnicity + one gender pick off the
  // sub-streams), so the sub-stream consumption — and therefore the layer when no proposal is present —
  // is byte-identical to the pre-#544 deal. An accepted PROPOSED facet then OVERRIDES the drawn value for
  // that NPC. Drawing-then-overriding (never skipping the draw) keeps the deal player-/proposal-position-
  // independent and preserves the #338 RNG isolation: these are descriptive sub-streams, never the outcome
  // stream, so the public competition/vote sequence is unchanged regardless of any proposal.
  const ethUses = new Map<string, number>();
  const drafts: Draft[] = npcs.map((n) => {
    const want = proposed?.[n.id];
    const nameGender = nameGenderOf(n.name);
    // Gender presentation defaults to the name's typical gender; unisex names get a seeded pick (man/
    // woman here — nonbinary is decided later by the engine's own real-rate roll, step 2.5/4). A clearly-gendered
    // name presents that way at the deal. A PROPOSED presentation (when
    // recognized) overrides the deal; the seeded pick is still consumed off the sub-stream above it.
    const dealtGender: GenderPresentation =
      nameGender === "man" ? "man"
      : nameGender === "woman" ? "woman"
      : genRng.next() < 0.5 ? "man" : "woman";
    const genderPresentation: GenderPresentation =
      want && isKnownGenderPresentation(want.genderPresentation) ? want.genderPresentation : dealtGender;
    // Ethnicity dealt off the whole pool, U.S.-population-WEIGHTED + capped (owner 2026-06-23) — so the
    // cast centers near the real ~40% BIPOC mix rather than the old uniform ~70% skew. BIPOC is still
    // repaired UP below in the rare tail where a weighted deal falls under the small-cast floor. A PROPOSED
    // heritage (when it matches a known pool entry AND is still UNDER the per-heritage cap) overrides the
    // dealt one; the dealt pick is still drawn (sub-stream isolation). A proposal that piles ALL 15 onto one
    // heritage is REPAIRED at the source: the first MAX_PER_ETHNICITY proposers get it, the OVERFLOW falls
    // back to the seeded capped deal — so even a monochrome proposal can never violate the spread cap.
    const dealtEthnicity = pickWeightedCapped(ethRng, ALL_ETHNICITIES, (e) => e.heritage, ethUses, MAX_PER_ETHNICITY, (e) => e.weight);
    const proposedEthnicity = ethnicityByHeritage(want?.ethnicity);
    const proposedUnderCap = proposedEthnicity !== undefined
      && (ethUses.get(proposedEthnicity.heritage) ?? 0) < MAX_PER_ETHNICITY;
    const ethnicity = proposedUnderCap ? proposedEthnicity! : dealtEthnicity;
    if (proposedUnderCap && proposedEthnicity!.heritage !== dealtEthnicity.heritage) {
      // Keep `ethUses` counting the FINAL heritages so the per-heritage cap stays honest for later NPCs:
      // un-count the dealt pick that was overridden, count the proposed one instead. (No-op when no
      // proposal — that branch never runs, so the pre-#544 deal is byte-identical.)
      ethUses.set(dealtEthnicity.heritage, Math.max(0, (ethUses.get(dealtEthnicity.heritage) ?? 1) - 1));
      ethUses.set(ethnicity.heritage, (ethUses.get(ethnicity.heritage) ?? 0) + 1);
    }
    // Orientation is decided at step 2.45 (ORW-1499), once each age is final. The orientation stream's old per-NPC
    // draw is still consumed here, unused, so the MIN_QUEER repair's draws (step 6) sit where they always did.
    orRng.next();
    // Age: a proposed age at/above the eligibility floor overrides the seeded age (descriptive only — age
    // is NOT a competition/vote input, so this never perturbs the outcome stream; the age-band repair below
    // still guarantees the spread). Below the floor / absent ⇒ the seed-stable Character age stands.
    const age = want && typeof want.age === "number" && want.age >= AGE_ELIGIBILITY_FLOOR
      ? Math.floor(want.age) : n.character.age;
    return { id: n.id, name: n.name, nameGender, age, ethnicity, genderPresentation, orientation: "straight" as Orientation, nbAllowed: false, out: true, ...(want && isKnownOrientation(want.orientation) ? { proposedOrientation: want.orientation } : {}) };
  });

  // ── 2. Repair — BIPOC floor (swap non-BIPOC drafts up to BIPOC heritages, respecting the cap) ────
  const bipocCount = () => drafts.filter((d) => d.ethnicity.bipoc).length;
  if (bipocCount() < MIN_BIPOC) {
    const bipocUses = new Map<string, number>();
    for (const d of drafts) if (d.ethnicity.bipoc) bipocUses.set(d.ethnicity.heritage, (bipocUses.get(d.ethnicity.heritage) ?? 0) + 1);
    for (const d of drafts) {
      if (bipocCount() >= MIN_BIPOC) break;
      if (d.ethnicity.bipoc) continue;
      d.ethnicity = pickWeightedCapped(ethRng, BIPOC_ETHNICITIES, (e) => e.heritage, bipocUses, MAX_PER_ETHNICITY, (e) => e.weight);
    }
  }

  // ── 2.4. Repair — age-band spread (ORW-1471: moved up from the old step 5, code unchanged, so the nonbinary roll
  //     below reads each houseguest's FINAL age; it touches only ages and `ageRng`, so no other output changes).
  //     The AGES are byte-stable; the floor only VALIDATES and, when a band is short, BUMPS a surplus-band draft's
  //     age into the short band on the DEDICATED sub-stream — age is NOT a competition input, so this never
  //     perturbs outcomes. ────────────────────────────────────────────────────────────────────────────
  const ageRng = new SeededRandom(hashSeed(`${seed}:diversity:age`));
  const bandCount = (id: string) => drafts.filter((d) => ageBandOf(d.age) === id).length;
  for (const band of AGE_BANDS) {
    let guard = 0;
    while (bandCount(band.id) < MIN_PER_AGE_BAND && guard++ < 100) {
      // Pull from the most-overfull band (one with > MIN_PER_AGE_BAND), so the spread evens out.
      const donorBand = [...AGE_BANDS]
        .filter((b) => b.id !== band.id && bandCount(b.id) > MIN_PER_AGE_BAND)
        .sort((a, b) => bandCount(b.id) - bandCount(a.id))[0];
      if (!donorBand) break;
      const donor = drafts.find((d) => ageBandOf(d.age) === donorBand.id);
      if (!donor) break;
      // A concrete in-band age (deterministic): the band floor + a seeded offset within the band.
      const span = Math.min(band.maxExclusive, 70) - band.min;
      donor.age = Math.max(AGE_ELIGIBILITY_FLOOR, band.min + ageRng.int(Math.max(1, span)));
    }
  }

  // ── 2.45. Orientation — the ENGINE rolls who is not straight, from real rates by age (ORW-1499) ─────────────
  // Gallup 2025 (`nonStraightRateForAge`, see diversityConstants.ts): 23% under 30, 10% at 30 to 49, 3% at 50+.
  // Every houseguest is rolled exactly ONCE, in cast order, on a DEDICATED `${seed}:diversity:orientation-rate`
  // sub-stream: two draws each (the roll, then the word), always both, so the stream reads the same with or without
  // a proposal and no other stream's consumption changes here. A houseguest the roll does not allow is straight,
  // whatever a model proposed. A houseguest the roll allows takes the model's proposed non-straight word when there
  // is one (kept as proposed, ORW-893); otherwise, including a proposal of "straight", the engine deals the word
  // (the same shape as ORW-1471's nonbinary roll: the roll decides whether, the model may say which).
  const orRateRng = new SeededRandom(hashSeed(`${seed}:diversity:orientation-rate`));
  for (const d of drafts) {
    const allowed = orRateRng.next() < nonStraightRateForAge(d.age);
    const dealtLabel = pickNonStraightLabel(orRateRng.next());
    if (!allowed) { d.orientation = "straight"; if (d.proposedOrientation !== undefined && isQueer(d.proposedOrientation)) d.rateRefused = true; continue; }
    if (d.proposedOrientation !== undefined && isQueer(d.proposedOrientation)) {
      d.orientation = d.proposedOrientation;
      d.orientationProposed = true;
    } else {
      d.orientation = dealtLabel;
    }
  }

  // ── 2.5. Nonbinary — the ENGINE rolls who MAY be nonbinary (ORW-1471) ─────────────────────────────────
  // Real U.S. rates, by age (`nonbinaryRateForAge`, Pew 2022 — see diversityConstants.ts), not a coin flip and
  // not whatever a model proposes. Every houseguest is rolled exactly ONCE, in cast order, on a DEDICATED
  // `${seed}:diversity:nonbinary` sub-stream (no other stream's consumption changes), so the roll is the same with
  // or without a proposal. A houseguest the roll does not allow can never be nonbinary: a model's proposal of
  // nonbinary is accepted only where the roll allows it (and at most MAX_NONBINARY). A refused or surplus
  // proposal is converted back to a coherent binary BEFORE the gender-balance repair (the name's gender when
  // clear, else the currently under-represented binary) — RNG-free, so the no-proposal path (no draft is
  // nonbinary yet) runs this as a pure no-op apart from the roll.
  const nbRng = new SeededRandom(hashSeed(`${seed}:diversity:nonbinary`));
  for (const d of drafts) d.nbAllowed = nbRng.next() < nonbinaryRateForAge(d.age);
  const nbCountNow = (): number => drafts.filter((d) => d.genderPresentation === "nonbinary").length;
  {
    const countBinary = (g: GenderPresentation): number => drafts.filter((d) => d.genderPresentation === g).length;
    let kept = 0;
    for (const d of drafts) {
      if (d.genderPresentation !== "nonbinary") continue;
      if (d.nbAllowed && kept < MAX_NONBINARY) { kept++; continue; }
      d.genderPresentation = d.nameGender === "man" ? "man"
        : d.nameGender === "woman" ? "woman"
        : countBinary("man") <= countBinary("woman") ? "man" : "woman";
    }
  }

  // ── 3. Repair — gender balance (bring each binary up to its floor) ───────────────────────────────
  // Coherence-first: flip UNISEX-named drafts (a "Jordan" presents either way) before anything else.
  // Only if the seeded NAME draw skewed so hard that unisex flips can't reach the floor does it fall back
  // to flipping a draft from the OVER-represented side — marking it `coherenceFlipped` so the test treats
  // it as a documented, bounded exception (names are byte-stable on the calibration stream, so an extreme
  // single-gender name draw is genuinely possible; the floor is the owner's locked guarantee).
  const countGender = (g: GenderPresentation) => drafts.filter((d) => d.genderPresentation === g).length;
  for (const target of ["man", "woman"] as const) {
    const other: GenderPresentation = target === "man" ? "woman" : "man";
    let guard = 0;
    while (countGender(target) < MIN_PER_BINARY_GENDER && guard++ < 100) {
      // (a) a unisex-named draft on the other binary, then (b) a unisex draft currently nonbinary…
      let flip = drafts.find((d) => d.nameGender === "unisex" && d.genderPresentation === other)
        ?? drafts.find((d) => d.nameGender === "unisex" && d.genderPresentation === "nonbinary");
      // (c) last resort: a clearly-gendered draft from the SURPLUS side (only while it stays in surplus).
      if (!flip && countGender(other) > MIN_PER_BINARY_GENDER) {
        flip = drafts.find((d) => d.genderPresentation === other);
        if (flip) flip.coherenceFlipped = true;
      }
      if (!flip) break; // nothing flippable without dropping the other side below its floor — give up
      flip.genderPresentation = target;
    }
  }

  // ── 4. Nonbinary — when the roll allows one and a model has not already placed one, the engine does ────
  // ORW-1471: the houseguest is the first in cast order whom the step-2.5 roll allowed, on ANY given name (the
  // owner's ruling 2026-12-04: a nonbinary houseguest with a traditionally gendered name is fine and is not
  // "corrected"; the old rule gave nonbinary only to a unisex name). Done after the binary floor so it never
  // undercuts it: a draft converts only while its binary stays above its floor.
  //
  // LEGACY DISCLOSURE BURN: the old step 4 drew from the DISCLOSURE stream (`discRng`) to decide who was
  // nonbinary. The disclosure roll in step 7 reads that same stream later, so dropping those draws would shift
  // every out/private flag of every seed. To keep each houseguest's out/private roll exactly where it was, the old
  // loop's consumption is replayed here WITHOUT applying its result (it mutates nothing until its first success,
  // and the draft state it read is the one the new step reads), only when it would have run (no nonbinary yet).
  if (nbCountNow() < MAX_NONBINARY) {
    for (const d of drafts) {
      if (d.nameGender !== "unisex" || d.genderPresentation === "nonbinary") continue;
      if (discRng.next() >= 0.5) continue;
      if (countGender(d.genderPresentation) <= MIN_PER_BINARY_GENDER) continue;
      break;
    }
    for (const d of drafts) {
      if (nbCountNow() >= MAX_NONBINARY) break;
      if (!d.nbAllowed || d.genderPresentation === "nonbinary") continue;
      if (countGender(d.genderPresentation) <= MIN_PER_BINARY_GENDER) continue; // never drop a binary below its floor
      d.genderPresentation = "nonbinary";
    }
  }

  // ── 6. Repair — LGBTQ+ floor (queer orientations / nonbinary), counted across the cast ───────────
  const queerCount = () => drafts.filter((d) => countsQueer(d)).length;
  if (queerCount() < MIN_QUEER) {
    // ORW-1499: the lift goes to the houseguests with the highest rate first (under 30, then 30 to 49, then 50+;
    // cast order within an age band), so the floor does not undo the age rates. One draw per lift, as before.
    const byRate = drafts.map((d, i) => ({ d, i }))
      .sort((a, b) => nonStraightRateForAge(b.d.age) - nonStraightRateForAge(a.d.age) || a.i - b.i)
      .map((x) => x.d);
    for (const d of byRate) {
      if (queerCount() >= MIN_QUEER) break;
      if (countsQueer(d)) continue;
      // Assign a seeded queer orientation (never nonbinary here — that's gender, repaired above).
      d.orientation = QUEER_ORIENTATIONS[orRng.int(QUEER_ORIENTATIONS.length)]!.orientation;
    }
  }

  // ── 6b. Coherence — gay/lesbian name the houseguest's own gender (ORW-893): "man, lesbian" and "woman, gay" never stand. A man or woman is relabelled to the matching word; a nonbinary houseguest holds the open "queer". A model's proposed word is fitted only where it truly contradicts the presentation (`fitProposedOrientation`, ORW-906: lesbian on a man, gay/lesbian on a nonbinary houseguest); "gay" on a woman stands.
  for (const d of drafts) d.orientation = d.orientationProposed ? fitProposedOrientation(d.orientation, d.genderPresentation) : coherentOrientation(d.orientation, d.genderPresentation);

  // ── 7. Disclosure — character-driven: some queer houseguests are OUT (public), some PRIVATE ───────
  // A seeded per-houseguest roll (NOT a uniform rule). Only NON-straight orientations can be "private";
  // a straight orientation is simply public/unremarkable. A nonbinary-but-straight houseguest's gender
  // is public (presentation is observable) but carries no private-orientation secret. The seeded roll is
  // ALWAYS consumed (sub-stream isolation), and a PROPOSED `out` (issue #544, when present) then overrides
  // it for a queer houseguest — the model may author whether this person is out or holds it privately.
  for (const d of drafts) {
    if (!isQueer(d.orientation)) { d.out = true; continue; }
    const rolledOut = discRng.next() < PUBLICLY_OUT_PROB;
    const want = proposed?.[d.id];
    d.out = want && typeof want.out === "boolean" ? want.out : rolledOut;
  }
  // §4/§5 guarantee: a season should reliably carry BOTH an out queer houseguest AND a private one when
  // it has ≥2 queer houseguests — so the scenarios always have a subject. If the roll made them ALL out
  // (or all private), flip exactly one of the queer-by-orientation drafts to the missing side.
  const queerByOrientation = drafts.filter((d) => isQueer(d.orientation));
  if (queerByOrientation.length >= 2) {
    if (!queerByOrientation.some((d) => !d.out)) queerByOrientation[queerByOrientation.length - 1]!.out = false;
    if (!queerByOrientation.some((d) => d.out)) queerByOrientation[0]!.out = true;
  }

  // ── 7.5. #1140 — RE-PICK the given name to MATCH the final gender presentation ────────────────────
  // Root cause: the NAME is drawn FIRST on the byte-stable MAIN house stream; the gender presentation is
  // decided HERE, LATER, and can DISAGREE with the name (the gender-balance flip above, a unisex-overlap
  // name like "Adrian"/"Marlon"/"Shawn" that reads gendered to an image model, or an AI-override via
  // recordCastIdentity). The PORTRAIT reads the FACET but also puts the NAME in the prompt, so the image
  // model renders the NAME's gender — the face contradicts the stored facet. Fix: now that every gender
  // repair is FINAL, swap the given-name TOKEN to one of the target gender (KEEPING the surname) for any
  // draft whose final presentation is a GENDERED value the name doesn't already read as. The name then
  // reads the SAME gender the portrait + narration encode — coherence by construction.
  //
  // CALIBRATION-NEUTRALITY (load-bearing): this runs on a DEDICATED `:diversity:rename` sub-stream forked
  // off the cast seed (NEVER the shared house/competition/vote stream, NOR any other diversity sub-stream),
  // and mutates ONLY a descriptive `name` STRING — never an outcome input. So the seeded competition / vote
  // / jury sequence is BYTE-IDENTICAL with the rename on vs. off (proven by the heavy jury + gradient gates
  // and the ORWELL_DISABLE_DIVERSITY golden path).
  //
  // CAVEAT (why the re-pick is HERE, not earlier): the drawn name is the seed key for several SIDE streams
  // (appearance / hidden / voice in characterFactory.ts), which run BEFORE this diversity layer. The re-pick
  // is applied AFTER generation (here / at the fold), so it does NOT retroactively change those side draws —
  // which is CORRECT for byte-stability. Do NOT move this earlier: re-picking the name on the MAIN stream
  // would shift every downstream stat / volatility / age draw and break the calibration goldens.
  const renRng = new SeededRandom(hashSeed(`${seed}:diversity:rename`));
  // Track the given names in play so a re-pick keeps the cast's given names unique (the main-stream draw's
  // own invariant) — seeded with every current first token, then updated as each draft is renamed. (Cross-
  // season avoidance is a SEPARATE post-pass in the caller — see the doc-comment above.)
  const usedGiven = new Set(drafts.map((d) => d.name.split(" ")[0]!));
  for (const d of drafts) {
    const g = d.genderPresentation;
    // A nonbinary houseguest keeps the drawn given name, WHATEVER it reads as (ORW-1471: the owner's ruling is that a
    // gendered name on a nonbinary houseguest is fine, so it is not re-picked). Step 8 records the case.
    if (g !== "man" && g !== "woman") continue;
    if (nameGenderOf(d.name) === g) continue; // name already reads UNAMBIGUOUSLY as the final gender
    const parts = d.name.split(" ");
    const oldGiven = parts[0]!;
    const surname = parts.slice(1).join(" "); // keep the whole surname (the corpus surname is one token)
    usedGiven.delete(oldGiven); // free the old given name before picking the replacement
    const newGiven = pickGivenNameFor(g, renRng, usedGiven);
    usedGiven.add(newGiven);
    d.renamed = surname ? `${newGiven} ${surname}` : newGiven;
  }

  // ── 8. Split across the Vault Wall ───────────────────────────────────────────────────────────────
  const pub: Record<EntityId, PublicDiversityFacets> = {};
  const privateOrientations: Record<EntityId, Orientation> = {};
  for (const d of drafts) {
    // #1140 — the FINAL name (the re-pick when one happened, else the drawn name). Coherence is now a
    // GUARANTEE the step-7.5 pass establishes, so we compute `nameCoheres` against the FINAL name as a
    // standing self-check: a gendered presentation reads its own name-gender. A nonbinary houseguest coheres with
    // ANY given name (owner ruling 2026-12-04); one whose name reads as a man's or a woman's is RECORDED as
    // `nonbinaryKeepsGenderedName`, a deliberate outcome rather than a skipped step.
    // (The `coherenceFlipped` provenance is retained on the draft but no longer makes a name incohere.)
    const finalName = d.renamed ?? d.name;
    const finalNameGender = nameGenderOf(finalName);
    const nameCoheres = d.genderPresentation === "nonbinary" ? true : finalNameGender === d.genderPresentation;
    const keepsGenderedName = d.genderPresentation === "nonbinary" && finalNameGender !== "unisex";
    pub[d.id] = {
      ethnicity: d.ethnicity.heritage,
      bipoc: d.ethnicity.bipoc,
      skinTone: d.ethnicity.skinTone,
      genderPresentation: d.genderPresentation,
      // PRESENT only when the name actually changed (the caller writes it back onto the Character); ABSENT
      // ⇒ the drawn name already cohered and the existing Character name stands.
      ...(d.renamed !== undefined ? { name: d.renamed } : {}),
      age: d.age,
      nameCoheres,
      ...(keepsGenderedName ? { nonbinaryKeepsGenderedName: true as const } : {}),
      ...(d.out && isQueer(d.orientation) ? { outOrientation: d.orientation } : {}),
    };
    if (isQueer(d.orientation) && !d.out) privateOrientations[d.id] = d.orientation;
  }
  // ORW-906: counts of the model's recognized non-straight orientation proposals: how many there were, how many the age-rate roll refused (information), and how many name a word that does not fit the final gender presentation by the ORW-893 rule (UNFIT, `fitProposedOrientation`: lesbian for a man, gay or lesbian for a nonbinary houseguest), counted on the proposal whether or not the engine kept it. The prompt's fit rule reads unfit / proposed. Counts only: no word, no id, no value.
  const proposals = drafts.filter((d) => d.proposedOrientation !== undefined && isQueer(d.proposedOrientation));
  const orientationProposals = { proposed: proposals.length, unfit: proposals.filter((d) => fitProposedOrientation(d.proposedOrientation!, d.genderPresentation) !== d.proposedOrientation).length, rateRefused: proposals.filter((d) => d.rateRefused === true).length };
  return { public: pub, privateOrientations, orientationProposals };
}

/**
 * The AI-driven repair entry (issue #544): take the LLM's PROPOSED descriptive identity facets per NPC id
 * and produce the engine-GUARANTEED diversity layer. Recognized proposed facets seed the initial deal; the
 * SAME validate/repair pipeline then enforces the four floors (BIPOC / gender balance / age spread / LGBTQ+)
 * and the per-heritage cap — so a lazy/biased/monochrome proposal can NEVER skew the cast, and `skinTone`
 * is always re-grounded from the FINAL (possibly repaired) heritage. Deterministic per seed + proposal, and
 * still player-INDEPENDENT (the sub-streams key off the seeded NAMES, never the player). Calibration-neutral:
 * these are descriptive facets on isolated sub-streams, never a competition/vote input. An EMPTY proposal is
 * byte-identical to `generateDiversityLayer` (the deterministic floor — what stands when no model is wired).
 */
export function repairDiversityLayer(
  seed: number, npcs: readonly Houseguest[], proposed: Record<EntityId, ProposedIdentityFacets>,
): DiversityLayer {
  return generateDiversityLayer(seed, npcs, proposed);
}

// ── Vault sealing helper for a private orientation (engine-only — never projected) ──────────────────
/** The Vault kind a sealed private orientation rides under (a hidden attribute; no schema change). */
export const PRIVATE_ORIENTATION_KIND = "hidden-attribute" as const;

/** Stable Vault id for one NPC's sealed private orientation (idempotent re-seal on restore). */
export function privateOrientationVaultId(sourceId: EntityId): string {
  return `private-orientation:${sourceId}`;
}

/** ORW-261 / spec 0141: placeholder tuning for a houseguest choosing to tell the player a private orientation. Trust bar guards it; risk = their own stakes; pressure sits below a straight confidence press. */
export const ORIENTATION_DISCLOSURE = {
  trustBar: 0.5, risk: 0.55, pressure: 0.6,
  /** the UNPROMPTED variant (nobody pressed): a higher trust bar, no press, and a further rarity draw - far rarer than the pressed path (spec 0141). */
  unpromptedTrustBar: 0.75, unpromptedPressure: 0, unpromptedRarity: 0.12,
} as const;

/** ORW-261: the houseguest's own words when they choose to tell. Roles only; no label shown on any panel - the narrator voices it as speech. */
export function orientationDisclosureText(orientation: Orientation): string {
  return `They tell you, in confidence and in their own words, that they are ${orientation}.`;
}

/** Serialize a private orientation to ONE engine-only Vault record content string (never projected). */
export function privateOrientationToVaultContent(sourceId: EntityId, orientation: Orientation): string {
  return `private-orientation ${sourceId}: ${orientation} (hidden — surfaces only via a 0002 pathway, never forced)`;
}

// ── §4.1 — orientation-aware showmance ELIGIBILITY (the 0059 tie) ───────────────────────────────────
// The full per-NPC identity the showmance plausibility predicate reads — assembled from the layer's
// PUBLIC facets + the (engine-only) private orientations. Used ONLY engine-side, never projected.
export interface ShowmanceIdentity {
  orientation: Orientation;
  genderPresentation: GenderPresentation;
}

/**
 * Reassemble each NPC's full identity (public + private orientation) from a generated layer — for the
 * 0059 showmance ELIGIBILITY check. Engine-only; the private orientation here never leaves the engine.
 */
export function showmanceIdentities(layer: DiversityLayer): Record<EntityId, ShowmanceIdentity> {
  const out: Record<EntityId, ShowmanceIdentity> = {};
  for (const [id, pub] of Object.entries(layer.public)) {
    const orientation: Orientation =
      pub.outOrientation ?? layer.privateOrientations[id] ?? "straight";
    out[id] = { orientation, genderPresentation: pub.genderPresentation };
  }
  return out;
}

/**
 * Is a romance between two houseguests PLAUSIBLE given their identities (owner decision #3 —
 * eligibility-only gating)? A QUEER showmance is a FIRST-CLASS possible pairing (the genesis design
 * explicitly wanted one), never a special case. The predicate is permissive by design — it only rules
 * OUT a pairing that makes no sense for both parties (e.g. two strictly straight same-gender houseguests,
 * or two strictly gay/lesbian different-gender houseguests). Bi/pan/queer pair with anyone. It NEVER
 * forces a showmance — the L40 sparseness/earned discipline still dominates; this only gates WHO is eligible.
 */
export function showmancePlausible(a: ShowmanceIdentity, b: ShowmanceIdentity): boolean {
  const sameGender = a.genderPresentation === b.genderPresentation;
  // "Open" orientations (attracted regardless of gender) make any pairing plausible from that side.
  const open = (o: Orientation): boolean => o === "bisexual" || o === "pansexual" || o === "queer";
  const attractedSame = (o: Orientation): boolean => open(o) || o === "gay" || o === "lesbian";
  const attractedDiff = (o: Orientation): boolean => open(o) || o === "straight";
  return sameGender
    ? attractedSame(a.orientation) && attractedSame(b.orientation)
    : attractedDiff(a.orientation) && attractedDiff(b.orientation);
}

// re-export so the cap is a single source of truth in tests/imports
export { MAX_PER_AGE_BAND };

/** A word before the name that makes a common-word reading ("in May", "the will", "her faith", "last summer") the likelier one. */
const COMMON_USE_BEFORE: ReadonlySet<string> = new Set([
  "in", "of", "on", "last", "next", "this", "every", "each", "since", "until", "during", "early", "late", "mid", "the", "a", "an",
  "her", "his", "their", "my", "our", "your", "its", "free", "good", "bad", "ill", "some", "no", "any",
]);
const MONTH_NAMES: ReadonlySet<string> = new Set(["may", "june", "april", "august"]);
const DETERMINERS: ReadonlySet<string> = new Set(["the", "a", "an"]);
const PREPOSITIONS: ReadonlySet<string> = new Set(["of", "in", "on"]);
/** After a determiner, a name followed by one of these starts a clause about a person ("the Mark she grew up with"). */
const CLAUSE_STARTERS: ReadonlySet<string> = new Set(["she", "he", "they", "who", "whom", "that", "i", "we", "you"]);
/** "friend of Grace", "daughter of Hope": a person relation before the preposition makes the name a person. */
const RELATIONS: ReadonlySet<string> = new Set([
  "friend", "daughter", "son", "sister", "brother", "mother", "father", "cousin", "wife", "husband", "partner", "boyfriend",
  "girlfriend", "roommate", "rival", "ally", "aunt", "uncle", "niece", "nephew", "grandmother", "grandfather", "grandma", "grandpa",
  "mom", "dad", "mum", "mother-in-law", "father-in-law", "stepmother", "stepfather", "boss", "mentor", "coach", "neighbour",
  "neighbor", "student", "teacher", "care",
]);

/** ORW-463: capitalised words that start a sentence rather than name a person when they follow a given name at a sentence start. */
const NOT_A_SURNAME: ReadonlySet<string> = new Set([
  "monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday",
  "january", "february", "july", "september", "october", "november", "december",   // (March, April, May, June, August are also surnames or given names: not listed)
  "she", "he", "they", "it", "we", "i", "you", "now", "then", "later", "today", "tonight", "tomorrow", "yesterday", "still", "always", "never", "often", "also", "just", "only", "even", "once",
  "when", "while", "after", "before", "because", "since", "if", "but", "and", "so", "as", "at", "in", "on", "with", "from", "for", "by", "every", "each", "some", "all", "no",
  "alabama", "alaska", "arizona", "arkansas", "california", "colorado", "connecticut", "delaware", "florida", "hawaii", "idaho", "illinois", "indiana", "iowa", "kansas", "kentucky",
  "louisiana", "maine", "maryland", "massachusetts", "michigan", "minnesota", "mississippi", "missouri", "montana", "nebraska", "nevada", "ohio", "oklahoma", "oregon", "pennsylvania",
  "tennessee", "texas", "utah", "vermont", "wisconsin", "wyoming",   // (Georgia, Virginia, Washington are also names: not listed)
]);
/** True when `offset` starts a sentence: the start of the text, a line start, or after . ! ? (and any closing quote) plus blanks, or after an opening quote at such a position. */
function atSentenceStart(text: string, offset: number): boolean {
  return /(?:^|[.!?\n][)"'\u201d\u2019]*[ \t]*["'\u201c\u2018(]?)$/.test(text.slice(0, offset));
}

/**
 * ORW-430: carry a given-name change into a public prose string. Swaps the old FIRST name (whole word, with its
 * possessive) for the new first name, only when the first name changed. Pure; a no-op otherwise.
 *
 * Name-shaped occurrences only (review of #2748). The match is case-sensitive, so a lower-case use ("free will",
 * "the mark") is never touched. When the old given name is also an everyday word or a month (May, Will, Grace, Hope,
 * Summer, Faith, Mark, Art, Rose ...), a capitalised occurrence right after a preposition ("in", "of", "on"), article,
 * possessive or time word ("last", "next", "every") is left alone ("in May", "last Summer", "the Art"), EXCEPT a
 * possessive ("May's"), which is always a person. Sentence-initial uses and uses after a verb, comma, "and",
 * "named", "with" or "by" are renamed. Two overrides keep real names: after the/a/an, a name followed by a
 * pronoun or relative ("the Mark she grew up with") is a person; after of/in/on, a non-month name whose preceding word
 * is a person relation ("friend of Grace", "daughter of Hope") is a person. Months (May, June, April, August) after
 * in/of/last/next/this/every always stay. Any other given name is renamed everywhere.
 *
 * An occurrence followed by a capitalised word that is not the card's own surname is another person's full name
 * ("Lola Other" when the card is "Lola Lawrence") and is never renamed.
 */
export function renameGivenNameInProse(text: string, priorName: string, nextName: string): string {
  const oldGiven = priorName.trim().split(/\s+/)[0] ?? "";
  const newGiven = nextName.trim().split(/\s+/)[0] ?? "";
  if (!oldGiven || !newGiven || oldGiven === newGiven) return text;
  const esc = oldGiven.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
  const common = COMMON_WORD_NAMES.has(oldGiven.toLowerCase());
  // ORW-437: a hyphen or an apostrophe-prefix keeps a longer name whole ("Nia-Lee", "D'Nia" are other people); the card
  // name's own possessive ("Nia's") is still swapped because only a following word character or hyphen blocks a match.
  const ownSurname = new Set(priorName.trim().split(/\s+/).slice(1));
  return text.replace(new RegExp(`(?<![\\p{L}\\p{N}_'\u2019-])${esc}(?![\\p{L}\\p{N}_-])`, "gu"), (m, offset: number) => {
    const rest = text.slice(offset + m.length);
    const sur = /^[ \t]+([A-Z][\p{L}'\u2019-]*)/u.exec(rest); // spaces and tabs only: a capitalised word on the NEXT line is not a surname (review of #2775)
    if (sur && !ownSurname.has(sur[1]!.replace(/['\u2019]s$/i, ""))) {
      // ORW-463: at a sentence start the capitalised word is often just the next sentence word, not a surname ("Lola Monday mornings are slow", "Lola Now sings", "Lola She says", "Lola Texas born"):
      // a day, month, pronoun, common sentence opener or state name that continues into lower-case text is not another person's name.
      const after = rest.slice(sur[0].length);
      if (!(NOT_A_SURNAME.has(sur[1]!.toLowerCase()) && atSentenceStart(text, offset) && /^[ \t]+[a-z]/.test(after))) return m; // another person's full name ("Lola Other")
    }
    if (!common) return newGiven;
    if (/^['\u2019]s\b/i.test(rest)) return newGiven; // a possessive is a person
    const before = text.slice(0, offset);
    const words = before.match(/[A-Za-z]+(?:-[A-Za-z]+)*/g) ?? []; // keep a hyphenated relation whole ("mother-in-law", review of #2775)
    const prevWord = /([A-Za-z]+)\s*$/.exec(before)?.[1]?.toLowerCase();
    if (prevWord === undefined || !COMMON_USE_BEFORE.has(prevWord)) return newGiven;
    if (DETERMINERS.has(prevWord)) {
      const next = /^\s+([A-Za-z]+)/.exec(rest)?.[1]?.toLowerCase();
      return next !== undefined && CLAUSE_STARTERS.has(next) ? newGiven : m;
    }
    if (MONTH_NAMES.has(oldGiven.toLowerCase())) return m;
    if (PREPOSITIONS.has(prevWord)) {
      const rel = words.length >= 2 ? words[words.length - 2]!.toLowerCase() : "";
      return RELATIONS.has(rel) ? newGiven : m;
    }
    return m;
  });
}
