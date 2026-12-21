import { GOSSIP } from "./gossip";

/**
 * Feature 0100 — the JURY-HOUSE grudge magnitudes (the SINGLE tunable for the sequestered second
 * society, mirroring `juryConstants.ts` / `gossip.ts`'s `GOSSIP` / `offscreen.ts`'s `SOCIETY`).
 * **Every number the jury-house stretch + the grudge fold use lives here** (the B59 grep gate: each
 * constant has a real consumer in `juryHouse.ts` / the adapter's `juryHouseTick`).
 *
 * Sizing discipline (the 0086 ruling-#1 lesson): the bounded grudge adjustment is sized *under* the
 * eviction-MANNER lean it deepens — a fully-SATURATED grudge moves a juror's finale lean by strictly
 * less than a single recorded grievance manner (`MANNER_LEAN.betrayed × JURY_WEIGHTS.manner`). So the
 * jury house SHARPENS an already-bitter jury and pays off a clean exit; it never becomes a second flat
 * knob that swamps how the game actually went. The player never sees any of these (mandate #2 / 0020).
 *
 * The grudge is BOUNDED + MONOTONIC + SATURATED so it can never run away over a long sequester
 * (mandate #4 — it accumulates and deepens, but caps): each diffusion hop that reaches a juror adds a
 * confidence-scaled increment, the per-juror total is clamped to `adjustmentCap`, and it persists with
 * the season so a restored game resumes with the accumulated bitterness intact (never re-rolled).
 */
export const JURY_HOUSE = {
  /**
   * Hidden juror↔juror scenes per sequestered off-screen tick — the default for direct callers of
   * `runJuryHouseStretch`. The live adapter instead runs ONE stretch per new juror arrival with
   * `scenesPerArrival` scenes (below).
   */
  scenesPerTick: 2,
  /**
   * Owner ruling 2026-11-02 (#1922): the jury house is a FAST-FORWARD LIMBO, like the show — not a focus
   * of the game and never a drag on it. It advances once each time a new juror enters (about once a
   * week), with 1–3 hidden juror scenes, instead of on every off-screen tick. Inclusive bounds.
   */
  scenesPerArrival: { min: 1, max: 3 },
  /**
   * Grievance retelling rounds in one arrival stretch. A stretch now stands in for about a week of
   * sequester (it used to run every off-screen tick at `rounds` per tick), so the word spreads further
   * per stretch. The grudge each juror takes is still once per stretch and saturates at `adjustmentCap`.
   */
  roundsPerArrival: 6,
  /**
   * The grudge DIFFUSION transmit/decay over the jury-house affinity graph — reuse `GOSSIP`'s proven
   * shape (open-question §2 default) so a grievance spreads with the SAME low per-edge transmission,
   * decaying confidence, and bounded hop count main-house gossip uses. A grievance one juror carries
   * out can reach a second along their bond, but distorted and lower-confidence with each retelling.
   */
  transmitProb: GOSSIP.transmitProb,
  decay: GOSSIP.decay,
  rounds: GOSSIP.rounds,
  /** Affinity above this makes a jury-house social-graph edge (who talks to whom) — same as `GOSSIP`. */
  affinityEdge: GOSSIP.affinityEdge,
  /**
   * The PER-HOP grudge increment when a grievance belief about the player REACHES a juror, BEFORE the
   * confidence scale. A high-confidence (close-source) grievance lands near this; a fifth-hand whisper
   * barely registers (× its decayed confidence). Sized so several hops are needed to approach the cap —
   * the bitterness compounds over sequester, it does not arrive in one telling.
   */
  grudgePerHop: 0.06,
  /**
   * The bounded per-juror grudge-adjustment CAP (saturation) — a juror's accumulated jury-house grudge
   * can never lower their finale read of the responsible finalist by more than this. Sized strictly
   * UNDER a single recorded grievance manner so it DEEPENS the eviction-manner baseline, never swamps
   * it. The `juryHouse.test.ts` sizing-discipline gate pins `adjustmentCap < |MANNER_LEAN.betrayed|`.
   */
  adjustmentCap: 0.18,
} as const;


/**
 * #1790 — the JUROR-BEARING tier thresholds (the B59 rule: every jury-house number is defined here).
 * Maps a grudge value on the bounded grudge scale (0..`adjustmentCap`) to a bearing word via an
 * ordered threshold table. Each tier has a lower bound (inclusive) so the mapper reads
 * "first highest threshold whose min <= clamped value".
 *
 * Grudge scale (0..0.18, cap `adjustmentCap:0.18`):
 *   settled: < 0.02 (includes negative/zero — clamp input to 0)
 *   cold:    0.02–0.07
 *   warm:    0.07–0.13
 *   burning: >= 0.13
 */
export const BEARING_THRESHOLDS = [
  { min: 0,    word: 'settled' },   // [0, 0.02)
  { min: 0.02, word: 'cold' },      // [0.02, 0.07)
  { min: 0.07, word: 'warm' },      // [0.07, 0.13)
  { min: 0.13, word: 'burning' },   // [0.13, ∞)
] as const;

/** The upper bound for the last tier (adjustment cap — grudge never exceeds this). */
export const BEARING_MAX = 0.18;

/**
 * ORW-110: how a juror's recorded MANNER toward a finalist (how they were treated on the way out) sets a floor on the finale "bearing" word. The jury-house grudge never carries the juror who took the
 * grievance out of the house, so the manner is read too and the LARGER of the two wins. Values sit on the BEARING_THRESHOLDS tiers (0.07 = "warm" anger, 0.13 = "burning"). ASSUMED, pending Ryne.
 */
export const MANNER_GRUDGE = { disrespected: 0.07, wronged: 0.13 } as const;

/**
 * ORW-582 - the jury house is calmer than the house: a juror's feelings fade only a little, and their
 * grudges ease a little faster, at a rate set by who they are. `baseRate` MUST stay below the in-house
 * `OVERNIGHT_DRIFT.RATE` (pinned by test). `keeperMult`/`easygoingMult`/`sentimentalMult` bound the
 * personality multiplier; `jitter` is the seeded per-juror spread; `easeGain` scales the grudge-ease boost.
 * Played games only; the dial to shrink if a gate moves is `baseRate` (and `easeGain`).
 */
export const JURY_FADE = {
  baseRate: 0.015,
  keeperMult: 0.35,
  easygoingMult: 1.4,
  sentimentalMult: 0.6,
  jitter: 0.15,
  easeGain: 0.25,
} as const;

/**
 * ORW-618 (0189) - the jury house has a life: jurors compare notes, find out who lied to whom, and arrive at the finale changed. Played games only.
 * Every number the note-sharing and the feeling shift use lives here. Bounded on purpose: a chill house, a small change per person.
 */
export const JURY_LIFE = {
  /** The base chance, per teller and listener pair and direction per stretch, that the teller passes one thing on (scaled by the teller's openness toward the subject). */
  shareProb: 0.45,
  /** Most things shared in one stretch, across the whole jury house. */
  maxSharesPerStretch: 4,
  /** A passed-on belief lands at the teller's confidence times this (a retelling is a little less sure). */
  retellDecay: 0.85,
  /** Below this confidence a juror does not pass a belief on. */
  minConfidence: 0.3,
  /** The trust a juror loses toward the subject of an adverse thing they were told, before confidence and personality scaling. */
  trustShift: 0.05,
  /** The most trust one juror can lose toward one subject through what other jurors told them, over the whole stay (derived from the recorded impact, nothing extra persisted). */
  shiftCap: 0.12,
} as const;

/**
 * ORW-745 (0129 leftovers) - the PLAYER's jury-house pacing, like the show's jury house: a few short talks a day, news when a new juror walks in, and a one-time catch-up on
 * the public ceremonies since the player left. Presentation and counting only: no rng, no seeded draw, nothing folded into the house.
 */
export const JURY_HOUSE_PACING = {
  /** Conversations (askJuror calls) the player gets with the jurors per in-game day. Past it the jurors are "wrapped up for the day". */
  talksPerDay: 3,
  /** The plain reason the narrator voices once the day's talks are used. */
  wrappedUpReason: "the jurors are wrapped up for the day",
  /** Most public lines carried for ONE arrival. */
  arrivalLines: 2,
  /** Most public ceremony lines in one catch-up. */
  digestLines: 8,
  /**
   * ORW-1782 (0129: "a juror lobbying for their pick"): a juror has a pick to lobby for when the player has SEEN them be warm (`JURY_PICK_SCENES` by scene kind, not hidden, the player in
   * the witness set, the people in the scene only, counted from the last falling-out the player saw) with one houseguest still in the game, never one who nominated them (a finalist, once there are finalists) at least `pickScenes` times AND `pickLead` more than with anyone else. The player's own knowledge,
   * never a hidden edge (ORW-583 holds a third party's read back from the narrator); voiced as a name.
   */
  pickScenes: 2,
  pickLead: 1,
} as const;

/**
 * ORW-1609 (0129 jury gossip) - a new juror walks in with the house's news, like the show. Each juror already seated is told the PUBLIC ceremony results they missed (the broadcast
 * record, between their own seat and the newcomer's), and the newcomer's own freshest house reads spread through the jury by retelling (0038: less sure and drifting with each hop).
 * Played games only, under `ORWELL_JURY_HOUSE`. Every number lives here.
 */
/** ORW-1782: the warm scene kinds a juror's pick is read from (the player-witnessed ones only). */
export const JURY_PICK_SCENES: ReadonlySet<string> = new Set(["bonding", "alliance", "showmance"]);
/** ORW-1782: a falling-out the player saw (a fight, a betrayal) resets the count between the two; strategy talk is neither (it is often scheming). */
export const JURY_PICK_BREAKS: ReadonlySet<string> = new Set(["conflict", "betrayal"]);

export const JURY_GOSSIP = {
  /** Most public ceremony lines one newcomer passes to one juror (the most recent). */
  newsLines: 8,
  /** How sure a juror is of a public result a newcomer told them (an eyewitness telling, nothing drifts). */
  newsConfidence: 0.9,
  /** Most of the newcomer's own house reads that start spreading through the jury on their arrival (the freshest). */
  readsPerArrival: 2,
  /** Retelling rounds for those reads through the jury-house graph: a week of sequester, the same as the grievance retelling (each hop is less sure, `JURY_HOUSE.decay`). */
  rounds: JURY_HOUSE.roundsPerArrival,
} as const;

/** ORW-1609: the lineage prefix of a public result a newcomer told a juror (`jury-news:<event id>`), so a juror holds each one once and `askJuror` never spends a talk on the broadcast. */
export const JURY_NEWS_PREFIX = "jury-news:";
