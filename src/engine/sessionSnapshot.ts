import type { GameHouse } from "./characterFactory";
import type { DeepProfile, StoryThread } from "./deepProfile";
import type { ShowrunnerNote } from "./showrunner";
import type { CastingIntake } from "./castingIntake";
import type { GameEvent } from "../domain/event";
import type { EntityId } from "../domain/ids";
import type { LiveSeasonState } from "./liveSeason";
import type { Deal } from "../domain/deal";
import type { Campaign, Drive } from "./campaigns";
import type { Trajectory, FoldSignal } from "./trajectory";
import type { Alliance } from "./alliances";
import { isAgendaSuperset, isAgendaSupersetOnTrustedPrefix } from "./agenda";
import { beliefStoreSuperset } from "./beliefStore";
import { claimLogSuperset } from "./spokenClaims";
import { sourceAsksSuperset } from "./sourceAsk";
import { toldLeadsSuperset } from "./toldLeads";
import { cleanActsSuperset } from "./comingClean";
import { denialsSuperset } from "./denial";
import { grudgeBookSuperset } from "./grudges";
import { bondStoreSuperset } from "./bondRecord";
import { groupIdentitySuperset } from "./groupIdentity";
import { houseTourSuperset } from "./houseTour";
import type { KnowledgeSnapshot } from "../domain/knowledge";
import type { EdgeRecord, GameState, PersistedCharacter, PersistedSoul } from "../domain/saveState";
import type { Room, Zone } from "../domain/house";
import type { HiddenRecord } from "../ports/VaultStore";
import type { AdvanceView, PlayerMoveView } from "../ports/GameSession";
import type { PersistedCanon } from "../domain/canon";
import { canonSupersetProblems, restoreCanon } from "./canonLedger";
import type { NarrationUse } from "./narrationUsage";
import { openLedgerSuperset, restoreOpenLedger, type OpenLedger } from "./openLedger";
import type { MoveDayTally } from "./roomEvents";

/**
 * The current durable-snapshot schema version (B40/audit C4). Bump when the shape changes; a save
 * carrying a HIGHER (unknown) version is rejected rather than silently mis-restored. A save with NO
 * version is a legacy (pre-B40) save and is migrated forward (it simply lacks the knowledge layer).
 */
export const SNAPSHOT_VERSION = 1;

/** A snapshot is loadable iff it is the current version or a versionless legacy save (migrate-forward). */
export function snapshotCompatible(snap: { snapshotVersion?: number }): boolean {
  return snap.snapshotVersion === undefined || snap.snapshotVersion === SNAPSHOT_VERSION;
}

/**
 * The durable per-user game snapshot (feature 0030) — what makes the LIVE game
 * survive an engine restart. It bundles the session core the `GameSessionAdapter`
 * owns (house + week/phase/ceremony) with the engine detail that must not degrade
 * (events + relationship beliefs, 0007/0023). Everything here is plain JSON, so a
 * disk round-trip through `FileSaveStore` is lossless.
 *
 * ENGINE-ONLY: it carries the house's souls + the hidden relationship layer, so no
 * outward module may import it (enforced by dependency-cruiser, like the Vault).
 */
export interface CeremonyState {
  hoh?: EntityId;
  nominees: EntityId[];
  vetoHolder?: EntityId;
  vetoUsed: boolean;
}

/**
 * A single persisted TRACKED-OCCUPANCY belief (0077 Phase 2): the player saw the subject (the map key)
 * head into `room` (+ `zone` flavor) at presence-tick `tick`; `pathway` + `confidence` make it a real
 * 0002 acquired-knowledge fact. Vault-free — position only, never the off-screen scene's content.
 */
export interface TrackedSighting {
  room: Room;
  zone?: Zone;
  tick: number;
  pathway: string;
  confidence: number;
}

/** The live-session core the `GameSessionAdapter` snapshots/restores. */
export interface SessionCore {
  started: boolean;
  /**
   * The monotonic per-sandbox beat counter (feature 0065 Part A) — increments by one on every
   * committed state mutation; stable on a no-op. Persisted here so the compare-and-swap stale-write
   * token is RESTART-SAFE and co-versioned with the save (0007/0030): after a resume the counter
   * resumes at the saved value, so a queued/in-flight write computed against the pre-restart board is
   * still correctly refused. NOT secret (a counter carries no Vault content), and it lives on the
   * 0007 GameState projection only as a scalar (never a `counts()` dimension), so it cannot trip a
   * non-degradation false positive. Absent on a pre-0065 save ⇒ 0 (a resumed game continues from 0;
   * the next commit bumps it — benign, since the FE's last-seen token resets across a restart too).
   */
  beatSeq?: number;
  /**
   * PERSIST-9 — the at-most-once idempotency cache (0065 Part B), persisted as insertion-ordered
   * `[key, AdvanceView]` pairs so at-most-once survives a restart AND the routine LRU sandbox-unload/
   * resume cycle (which both run `restore()`). Before this, `restore()` CLEARED the cache, so a retry
   * whose `expectedBeatSeq` had legitimately advanced past the lost-response commit would MISS the cache
   * and re-apply the mutation (a vote cast twice, a nomination confirmed twice). Bounded (already LRU-
   * trimmed to `IDEMPOTENCY_CACHE_MAX`) and plain JSON (an `AdvanceView`), so the snapshot cost is small
   * and precedented by the other small bookkeeping maps here. NOT secret (a replay of a player-witnessed
   * progression view — no Vault content) and NOT a `counts()` dimension (it legitimately shrinks via LRU
   * eviction, so it must never enter the non-degradation superset check). Absent ⇒ empty (byte-identical
   * to a pre-fix load).
   */
  idempotency?: Array<[string, AdvanceView]>;
  /**
   * T0-3 (issue #1778) — the STABLE announcement-id counter (`GameSessionAdapter.announcementSeq`),
   * persisted so a `BeatAnnouncementView.id` is never reused even across a restart (the FE dedups a
   * chyron by this id — F4: it must render exactly once). NOT a `counts()` dimension: it is a monotonic
   * counter with no "content" to thin, the same class as `beatSeq` above, not a non-degradation surface.
   * The announcement log/ring itself is deliberately NOT persisted (process-local convenience only —
   * see `GameSessionAdapter.announcementLog`'s own comment). Absent ⇒ 0 (byte-shaped as a pre-T0-3 save).
   */
  announcementSeq?: number;
  week: number;
  phase: string;
  ceremony: CeremonyState;
  house: GameHouse | null;
  /** The incremental weekly-loop state (0011), so progression survives a restart (0030). */
  live?: LiveSeasonState | null;
  /** Tracked promises the player is party to (0039), so deals survive a restart (0030). */
  deals?: Deal[];
  /** 0171 / Theme 3 slice 3 - the append-only favor ledger. ENGINE-ONLY, never projected; absent on a pre-0171 save or when no favor was ever owed. */
  favors?: import("./favors").FavorEntry[];
  /** Named alliances (feature 0107) — explicit multi-party pacts, persisted so they survive a restart
   *  (0030) and accumulate. ENGINE-ONLY (the cement/favor magnitudes never cross). Absent ⇒ none. */
  alliances?: Alliance[];
  /** ORW-544 / 0161 - the append-only alliance history (every form / join / leave / betray / fade / dissolve, ended alliances included). ENGINE-ONLY. Absent on a pre-0161 save / when no alliance ever existed. */
  allianceHistory?: import("./alliances").AllianceHistoryEntry[];
  /**
   * Live NPC CAMPAIGNS (feature 0085) — persistent, adaptive strategic agendas, so a multi-week
   * campaign and its accumulated history survive a restart (0030) and ACCUMULATE, never thin
   * (non-degradation #4). ENGINE-ONLY hidden strategy (it carries targets/plans/progress + the
   * per-perspective `knownTo` set), so it never crosses the wall — the snapshot already doesn't.
   * Absent on pre-0085 saves and whenever no campaign is running. (Phase A: the field + plumbing;
   * Phase B populates it from the live off-screen tick.)
   */
  campaigns?: Campaign[];
  /** The DEDICATED campaign-rng tick counter (0085 B2) — persisted so the campaign trajectory stays
   * reproducible across a restart; absent ⇒ 0. Never a calibration-spine input (its own forked stream). */
  campaignTickCount?: number;
  /**
   * Phase 2 of "the player can play offense" (0085 follow-on) — the player's OWN dedicated
   * campaign-move-rng draw counter, persisted so the player's own campaign stays reproducible across a
   * restart; absent ⇒ 0. Never a calibration-spine input (its own forked stream, mirroring
   * `campaignTickCount`'s isolation). Monotonic (++ only) — tracked in `SessionCoreCounts` below.
   */
  playerCampaignMoveCount?: number;
  /**
   * Phase 2 — the BEAT the player's own campaign last earned progress (the per-beat throttle), so a
   * restart mid-beat doesn't grant an extra progress-earning pitch; absent ⇒ null (no pitch yet). Current
   * state, not a monotonic count (mirrors `campaigns`/`drives`'s own exclusion from the checkpoint).
   */
  playerCampaignProgressBeat?: number | null;
  /** The DEDICATED jury-house-rng tick counter (0100) — persisted so the isolated grudge stream stays
   * reproducible across a restart; absent ⇒ 0. Never a calibration-spine input (its own forked stream).
   * The accumulated grudge itself rides on `live.juryGrudge` (engine-only; restored with the live state). */
  juryHouseTickCount?: number;
  /** 0100 limbo (owner ruling 2026-11-02, #1922): how many NPC evictions the jury house has already
   *  processed — one short stretch per arrival. Separate from `juryHouseTickCount` (the rng counter) so
   *  arrivals past the ninth juror still count, and so a pre-limbo save (counter only) resumes cleanly.
   *  Absent ⇒ derived on restore (see `GameSessionAdapter.juryHouseTick`). Monotonic. */
  juryHouseArrivals?: number;
  /**
   * Feature 0101 — NPC myth-making. `legendTickCount` is the DEDICATED legend-rng tick counter (forked
   * off the game seed, never the shared society/competition/vote stream — see
   * `GameSessionAdapter.legendTick`), persisted so the isolated stream stays reproducible across a
   * restart. `legendCount` is the per-season HARD CAP on legends minted (monotonic, ++ only — tracked
   * in `SessionCoreCounts` below, sibling of `surfacedThreadCount`). `legendLastActTick` is the
   * watermark (the highest consumed notable-act's `GameEvent.ts`) so a used act is never re-picked into
   * a second legend. All three absent ⇒ 0 (byte-shaped as a pre-0101 save / the layer off).
   */
  legendTickCount?: number;
  legendCount?: number;
  legendLastActTick?: number;
  /**
   * Feature 0122 — the last in-game day the daily confessional sweep closed (`GameSessionAdapter.
   * lastConfessionalSweepDay`), persisted so a mid-season reload doesn't re-sweep an already-closed day and,
   * on the standalone (non-registry) restart path where the adapter is reused across seasons, a stale value
   * can't suppress the new season's sweep (reset at every season boundary). Absent ⇒ 0.
   */
  lastConfessionalSweepDay?: number;
  /**
   * Feature 0099 (hidden half) — the off-screen NPC↔NPC secret barter. `secretBarterTickCount` is the
   * DEDICATED barter-rng tick counter (forked off the game seed, NEVER the shared society/competition/vote
   * stream — see `GameSessionAdapter.secretBarterTick`), persisted so the isolated stream stays
   * reproducible across a restart. `secretBarterCount` is the monotonic count of secrets spent into the
   * hidden economy this season (++ only — tracked in `SessionCoreCounts` below, sibling of
   * `secretTradeCount` / `legendCount`; the knowledge layer only DEEPENS as secrets change hands, never
   * thins — non-degradation #4). Both absent ⇒ 0 (byte-shaped as a pre-0099-barter save / the layer off).
   */
  secretBarterTickCount?: number;
  secretBarterCount?: number;
  /** ORW-688: each houseguest's recent trading, `{ n: decayed count at tick t }`, so the appetite for trading survives a restart. Absent => none. ENGINE-ONLY, never outward. */
  secretBarterRecent?: Record<EntityId, { n: number; t: number }>;
  /** ORW-889: the in-game day's derived house graph (cliques, hubs, loners, brokers), derived once a day, so a restart mid-day decides from the same one. Absent => derived on the next read. ENGINE-ONLY, never outward. */
  houseGraph?: import("./houseGraph").DailyHouseGraph;
  /** ORW-581 (Fable T1-14): the per-night conflict tally (0066 Phase-2 Extension 2) - a fight tonight sends the people in it to bed earlier. Persisted so a restart mid-night turns the same people in at the same hour. Cleared at each new morning. Absent => none (a pre-ORW-581 save, or no fight tonight). ENGINE-ONLY. */
  nightConflicts?: Record<EntityId, number>;
  /** ORW-1426: tonight's conflicts recorded while the turn's picture was frozen; they take effect at the next settle's minute step (absent => none). */
  heldNightConflicts?: Record<EntityId, number>;
  /** ORW-581 (Fable T1-14): per houseguest, the in-game day, how many memories of the player they have raised that day (`bringUp`) and which memories they raised lately (ORW-131). Persisted so a restart neither re-raises a memory nor grants an extra mention. Absent => none. ENGINE-ONLY. */
  bringUp?: Record<EntityId, { day: number; used: number; recent: Array<{ key: string; day: number }> }>;
  /** Every active houseguest's current DRIVE (0086) — sticky motivation+intensity, so an agenda survives a
   * restart instead of re-rolling. ENGINE-ONLY (hidden strategy). Absent on pre-0086 saves / when the
   * campaign layer is off. */
  drives?: Record<EntityId, Drive>;
  /**
   * Feature 0096 — the emergent NEMESIS bookkeeping: the currently-held nemesis (if any) + each
   * candidate's consecutive-tick sustained-threat streak, so the arc SURVIVES a save/restore and a
   * fresh context window (recalled, never re-guessed) and its history accumulates, never thins
   * (non-degradation #4). ENGINE-ONLY (ONLY the Vault-safe `rivalry` tone hint ever crosses, on
   * `npcVoice`). Absent on a pre-0096 save / whenever the campaign layer is off ⇒ no nemesis,
   * re-derived cleanly on the next `campaignTick` (back-compatible).
   */
  nemesis?: EntityId;
  nemesisStreak?: Record<EntityId, number>;
  /**
   * RELATIONSHIP TRAJECTORIES (feature 0087) — the hidden MOMENTUM per directed pair (`"a->b"` → {phase,
   * momentum}), so a multi-week arc RESUMES mid-curdle across a restart and ACCUMULATES, never thins
   * (non-degradation #4). VAULT-CLASS hidden engine state (it carries no player/admin-visible number): the
   * snapshot itself never crosses the wall. Absent on pre-0087 saves AND whenever the trajectory layer is
   * off ⇒ every pair resumes at `steady`/0 (byte-identical to a pre-feature load).
   */
  trajectories?: Record<string, Trajectory>;
  /**
   * Feature 0088 — per-NPC CURRENT-READ anchor bonds (the NPC→player bond at the start of the
   * current week), so `drift` reads warming/cooling/steady. A derived Vault-only convenience —
   * never a label, never crossed, never an input to any roll. Keyed by NPC id → the (trust+affinity)/2
   * bond at the anchor point. Absent on pre-0088 saves (drift reads "steady").
   */
  readAnchors?: Record<EntityId, number>;
  /**
   * The tiny per-pair ring buffer of recent FOLD signals (0087) the phase is derived from — `"a->b"` → the
   * last `recencyWindow` signed bond/threat deltas (+ betrayal flag). Persisted beside `trajectories` so a
   * restored game derives the SAME phase from the SAME history. ENGINE-ONLY + Vault-free (deltas of a
   * nature's constant shape, never a raw edge number). Absent on pre-0087 saves / when the layer is off.
   */
  trajectoryFolds?: Record<string, FoldSignal[]>;
  /** Who is in which room (0049), so presence survives a restart. Absent pre-0049 (reseeded on tick). */
  presence?: Record<EntityId, Room>;
  /**
   * The CALIBRATION-NEUTRAL base occupancy the off-screen society pairs on (L21/L24). Kept separate from
   * the personality-weighted `presence` (the player's view) so the society's co-presence — and thus the
   * seeded competition/vote outcomes — stays invariant to the movement-personality constants. Absent on
   * pre-L21/L24 saves (the next tick re-seeds it; `societyOccupancy` falls back to `presence` meanwhile).
   */
  presenceBase?: Record<EntityId, Room>;
  /** Room tenure — ticks each houseguest has held their current room (L21/L24). Absent on older saves (reseeded on the next tick). */
  presenceTenure?: Record<EntityId, number>;
  /** ORW-419 - the player's own engine-resolved move this turn ({from,to} or {refused,reason}); room ids + words only. Absent when none. Per-turn projection state: exempt from the non-degradation counts. */
  playerMove?: PlayerMoveView;
  /** ORW-473: the private talk the player walked in on (stamped with its message). Absent on older saves. Vault-free. */
  /** ORW-473: ids of the talks already walked in on, so one talk fires once (a bounded ring of the last few). Absent on older saves. */
  walkInDone?: string[];
  /** ORW-698 (B2-12): the first-time room card of THIS turn (engine-only, turn-scoped like `walkIn`), so a restart between the step and the narration does not lose a card whose room is already marked seen. Absent on an old save. Replaced each time, so not superset-guarded. */
  roomCardNow?: { msg?: string; room: Room };
  /** ORW-698 (B2-12): habit scenes seen from a public spot, waiting for the calm tick's whisper (engine-only queue; consumed and emptied by the whisper, so not superset-guarded). Absent on an old save. */
  habitSightings?: Array<{ pair: [EntityId, EntityId]; room: Room; onlookers: EntityId[] }>;
  /** ORW-694 / B1-11: long Diary Room stays the house saw, not yet whispered. */
  diaryStaySightings?: Array<{ who: EntityId; onlookers: EntityId[] }>;
  walkIn?: { msg?: string; room: Room; with: EntityId[]; reactions: { id: EntityId; reaction: "goes-quiet" | "carries-on-guarded" | "moves-the-talk" | "pulls-the-player-in"; left?: true; slipped?: true }[] };
  /**
   * The presence-tick COUNTER (L21/L24). Movement randomness rides a DEDICATED stream forked off the
   * game seed + this counter — never the orchestrator's shared per-user stream — so personality-weighted
   * movement can never perturb the competition/vote calibration (the seeded `juryReach` gate). Persisted
   * so the movement trajectory stays reproducible across a restart; absent ⇒ 0 (a resumed game continues
   * the deterministic sequence). The counter advances ONCE per `presenceTick`.
   */
  presenceTickCount?: number;
  /** B28: the monotonic count of tell ONSETS (a new tell kind beginning on any houseguest) - persists even after a tell fades, so the checkpoint can prove the tells layer never loses history. */
  tellOnsetCount?: number;
  /** B29 (ORWELL_TELL_REACTIONS): the observer-reaction state - decaying exploit tilts, the per-pair last-reacted week, monotonic counts by kind. Absent when nothing has reacted (byte-identical). */
  tellReactions?: { exploit: Record<string, number>; reactedWeek: Record<string, number>; counts: Record<string, number>; ticks: number; avoidUntil?: Record<string, number> };
  /**
   * SEATED sub-zones (issue #792 — the PO ruling: sub-zones SEATED into `assignRooms`, not computed
   * on-read). Each houseguest in a zoned big room (backyard/lounge) holds a per-id sub-zone (the
   * player-facing view), so a stay can DRIFT corner-to-corner and bonded houseguests can CLUSTER. Seeded
   * from the deterministic `zoneFor` on a fresh seat, evolved on the DEDICATED movement stream (never the
   * shared spine ⇒ calibration-neutral). Persisted so drift/cluster history survives a restart (0007,
   * only-forward); ABSENT on a pre-feature save ⇒ the next tick seats everyone fresh, no error. Vault-free
   * position projection (never Vault content).
   */
  presenceZone?: Record<EntityId, Zone>;
  /**
   * TRACKED OCCUPANCY (0077 Phase 2): the PLAYER's persisted beliefs about who is behind a closed door —
   * acquired knowledge (a witnessed movement), keyed by subject, carrying a pathway + confidence + the
   * sighting tick. Persisted so the privacy payoff accumulates across a restart (0007); absent on older
   * saves. Vault-free (position, never the scene's content).
   */
  trackedSightings?: Record<EntityId, TrackedSighting>;
  /** ORW-475: each houseguest's OWN last-known sighting of each other houseguest (viewer -> subject -> room, tick, day, part, heading). Played games only; absent on older saves. Vault-free. */
  npcSightings?: Record<EntityId, Record<EntityId, { room: Room; tick: number; day: number; part: string; heading?: boolean }>>;
  /** ORW-462: the player's last-known sighting of each houseguest in view (room, tick, day, part of day). Played games only; absent on older saves. Vault-free: a room and a time, never what anyone did. */
  lastSeenAt?: Record<EntityId, { room: Room; tick: number; day: number; part: string }>;
  /** ORW-343: the mood WORD the player last saw on each active houseguest (a memory, kept beside presence; Vault-free: a word only). Absent on older saves / when the cue is off. */
  lastSeenMood?: Record<EntityId, string>;
  /** The game's seed (B60/audit E12): the per-moment rng keys off it, so two same-named games diverge. */
  seed?: number;
  /**
   * The PRODUCER persona's seed (producer-persona feature). The producer is the OFF-CAMERA casting-interview
   * voice — a seeded, reproducible persona, NOT one of the 16 (no headshot, never in the roster). The
   * interview runs PRE-GAME, so this seed is established (and persisted) lazily before any season seed
   * exists, so the same producer is voiced across turns and a restart; at season start it is set to the
   * season `seed`. Absent on pre-feature saves AND a fresh pre-interview session (re-minted on first need).
   */
  producerSeed?: number;
  /**
   * The AI-authored producer-DEEPENING overlay (increment 3 of #1626): the OPTIONAL, Vault-free overlay
   * (backstory / temperament / disposition / wit / quirk) the FE writes back via `recordProducerProfile`
   * to enrich the seeded off-camera casting producer WITHOUT touching the seeded NAME (the byline stays
   * byte-stable). Open-set public voice PROSE only — no stat/number/hidden field (structural). Persisted
   * so an authored persona survives a restart and only ever deepens (#4). Absent on pre-feature saves /
   * an unauthored session ⇒ the seeded floor producer stands.
   */
  producerProfile?: import("./producerPersona").ProducerProfileOverlay;
  /** A half-done casting interview (0050) — additive/optional, so legacy saves stay version-1 loadable. */
  casting?: CastingIntake;
  /** Per-season photorealistic style anchor (0051): seeded at cast time, stable through the season. Absent on older saves (falls back to a default). */
  portraitStyleAnchor?: string;
  /**
   * The engine-only HIDDEN deep layer (feature 0058): the §3 secrets/goals/weakness/Day-1 perception
   * per NPC and the derived story THREADS (with their live `status`). Persisted here so a thread that
   * has ACTIVATED stays activated across a restart (0030) and the Day-1 perception re-seeds identically.
   * ENGINE-ONLY: the snapshot itself never crosses the wall (it carries the souls + relationships too),
   * so holding hidden profiles here leaks nothing. Absent on pre-0058 saves (re-derived deterministically
   * on restore from the persisted seed + cast — seed-stable & player-independent).
   */
  deepProfiles?: Record<EntityId, DeepProfile>;
  storyThreads?: StoryThread[];
  /**
   * 0065 — a PRE-WARMED but not-yet-finalized cast: the player-INDEPENDENT cast `preSeedCast` generates
   * during the casting interview (before `createCharacter`), possibly already FE-authored deeply. Persisted
   * so a half-warmed cast survives a restart and resumes (0030) rather than re-warming from scratch.
   * ENGINE-ONLY (it carries the hidden deep layer + private orientations). Absent once the season starts
   * (the cast is adopted onto the live house and the holding store is cleared). Absent on all prior saves.
   */
  prewarm?: {
    seed: number;
    npcs: GameHouse["npcs"];
    deepProfiles: Record<EntityId, DeepProfile>;
    storyThreads: StoryThread[];
    privateOrientations: Record<EntityId, import("./diversityConstants").Orientation>;
    groundedSkinTones: Record<EntityId, string>;
    portraitStyleAnchor: string;
    // 0116 — the model-authored genesis layer on the warm: the validated tie graph (adopted at
    // createCharacter, preferred over the floor draw) + the seeded brief + the authored-skeleton provenance.
    // Absent on a non-genesis warm / pre-0116 save (⇒ the deterministic floor cast, byte-neutral).
    genesisTies?: import("./seededRelationships").PreGameTie[];
    seasonBrief?: import("./castGenesis").SeasonBrief;
    genesisAuthored?: boolean;
  };
  /**
   * 0065 (advance-warm) — the durable NEXT-season holding-store mirror: the cast pre-warmed DURING the
   * current season's finale, off a NEW seed, into a per-user buffer that survives the cutover. Persisted
   * on the LIVE sandbox so an advance-warm begun mid-finale survives an engine restart and is still
   * adopted at the confirmed cutover. SAME shape as `prewarm` (it IS a held PrewarmCast). ENGINE-ONLY (it
   * carries the hidden deep layer + private orientations). Absent until an advance-warm runs; cleared once
   * the cutover consumes it. Absent on all prior saves.
   */
  nextSeasonWarm?: {
    seed: number;
    npcs: GameHouse["npcs"];
    deepProfiles: Record<EntityId, DeepProfile>;
    storyThreads: StoryThread[];
    privateOrientations: Record<EntityId, import("./diversityConstants").Orientation>;
    groundedSkinTones: Record<EntityId, string>;
    portraitStyleAnchor: string;
  };
  /**
   * Feature 0060 — the story-thread scheduler's engine-only, HIDDEN bookkeeping: the distinct weeks each
   * houseguest has been nominated (drives the `nominated-twice` trigger) and the count of threads that
   * have ever SURFACED this season (the hard restraint cap, §5). Persisted so both survive a restart
   * (0030) — a thread driven to a status stays at it, and the season cap is never re-opened by a reload.
   * Absent on pre-0060 saves (rebuilt forward from the current ceremony; the cap defaults to 0).
   */
  nominationWeeks?: Record<EntityId, number[]>;
  surfacedThreadCount?: number;
  /**
   * Feature 0091 — the per-season TRIGGER-ERUPTION count (sibling to `surfacedThreadCount`): how many
   * volatile triggers have fired this season. MONOTONIC, persisted so the hard `eruptionCapPerSeason` is
   * never re-opened by a reload (0007/0030) and a few-per-season pacing holds across a restart. ENGINE-ONLY
   * — a count carries no Vault content. Absent on a pre-0091 save / when the trigger layer is off ⇒ 0. (The
   * per-trigger `fired`/`lastFiredWeek` flags themselves ride on the byte-stable `Character.hiddenElements`.)
   */
  eruptionCount?: number;
  /**
   * Feature 0091 — the DEDICATED trigger-rng tick counter: the trigger check forks its rng off the game seed
   * + this counter, never the shared society/vote stream, so even the layer ON can't perturb calibration.
   * Persisted so the dedicated stream stays reproducible across a restart; absent ⇒ 0. Never a calibration
   * input (its own forked stream), never a `counts()` dimension. ENGINE-ONLY.
   */
  triggerTickCount?: number;
  /**
   * Feature 0092 — the secret-pacing drip's engine-only, HIDDEN weekly bookkeeping. `pacingDripWeek` is the
   * week `pacingDripCount` is FOR (a new week resets the count — the cadence is per-WEEK); `pacingDripCount`
   * is how many player-bound drips have fired this week (the hard weekly ceiling); `pacingTickCount` is the
   * DEDICATED rng's tick counter (so the seeded eligibility stream is reproducible across a restart);
   * `pacingLastDrippedWeek` maps a thread id → the last week it edged toward the player (the already-told
   * penalty / no-re-spam state). Persisted so the CADENCE + anti-spam survive a restart and the pace
   * RESUMES, never resets (non-degradation, 0007/0030). Absent on pacing-off / pre-0092 saves ⇒ 0/empty
   * (the season cap `surfacedThreadCount` still binds, so the relaxation is benign and never leaky).
   */
  pacingDripWeek?: number;
  pacingDripCount?: number;
  pacingTickCount?: number;
  pacingLastDrippedWeek?: Record<string, number>;
  /**
   * Feature 0101 (#1401) — the AI SHOWRUNNER's Vault-held "producer notes". `showrunnerNotes` is the
   * APPEND-ONLY production bible: one note per (week, phase) beat, each proposing which simmering hidden
   * story threads the next off-screen tick should EMPHASIZE (a clamped, boost-only multiplier over 0060's
   * seeded surfacing — never an outcome, ADR 0005). ENGINE-ONLY / Vault-held (this whole snapshot is
   * engine-only, like `storyThreads`), so no note ever reaches a player- OR admin-facing projection; it
   * unseals ONLY in the 0048 retrospective (rendered by `buildVaultUnseal`). `showrunnerNoteCount` is the
   * monotonic per-season count (++ only — a `SessionCoreCounts` dimension below, and the array is a
   * `sessionCoreIsSuperset` presence-guarded field), so the bible only ever DEEPENS (non-degradation #4).
   * Both absent on a pre-0101-showrunner save / when the layer is off ⇒ []/0 (byte-identical).
   */
  showrunnerNotes?: ShowrunnerNote[];
  showrunnerNoteCount?: number;
  /**
   * Feature 0101 (#1401) Phase-2 (#1455) — the monotonic per-season count of off-screen ticks on which the
   * OUTCOME-AFFECTING reweight (behind `ORWELL_SHOWRUNNER_REWEIGHT`, default on) actually RE-ORDERED the
   * scheduler (the producer's shortlist jumped a thread ahead of the derive order). A `SessionCoreCounts`
   * dimension (++ only, reset only at a season boundary), so a resumed game keeps the count durable and the
   * ON calibration run can prove the layer is non-vacuous. Absent on a pre-Phase-2 save / when the reweight
   * sub-flag is off ⇒ 0 (byte-identical).
   */
  showrunnerReweightCount?: number;
  /**
   * Feature 0075 — the trust-gated confidence ledger: per-houseguest, the highest TIER they have
   * confided to the player (monotonic for a true secret) + whether that disclosure was truthful (a
   * lie is engine-side only). `confideLieCount` is the per-season lie count (the hard cap). Persisted
   * so a restored game remembers exactly what the player was told, never re-tells a secret at a lower
   * tier, and never re-opens the lie cap. Absent on pre-0075 saves ⇒ empty/zero (non-degradation).
   */
  confideState?: Record<EntityId, { tier: "none" | "tease" | "partial" | "full"; truthful: boolean }>;
  /** 0129 slice 4 — the contents of facts a juror TOLD the player in the jury house via `askJuror` (the informed vote card's only source). Append-only. */
  jurorTold?: string[];
  confideLieCount?: number;
  /** B49 (ORWELL_NO_HARD_CAPS) - per NPC, how many confide lies it has told this season (the repetition roll). Absent flag-off / pre-B49 saves. */
  confideLiesBy?: Record<string, number>;
  /** 0196 (ORWELL_DODGING) - the append-only log of presses a houseguest turned aside and how (approach / carriage / pushes back). Absent flag-off / pre-0196 saves. */
  dodgeLog?: Array<{ npc: string; week: number; phase: string; approach: string; openness: string; pushesBack: boolean; stakes?: number }>;
  /**
   * Features 0093 + 0099 — secrets as power. `secretUsedAs` maps each learned `factId` the player has
   * WIELDED to how (`leverage` | `exposed` | `traded`), so a spent secret can't be re-wielded; the
   * counts are the per-season caps (expose/trade/player-bluff). Persisted so a restored game remembers
   * which secrets are spent and never re-opens a cap. Absent on pre-0093 saves ⇒ empty/zero (non-degradation).
   */
  secretUsedAs?: Record<string, "leverage" | "exposed" | "traded">;
  secretExposeCount?: number;
  secretTradeCount?: number;
  secretPlayerBluffCount?: number;
  /** deception — per NPC who BELIEVED a player bluff, the subject(s) lied about (the passive lie-catch ledger). */
  secretPlayerBluffBelief?: Record<EntityId, EntityId[]>;
  /**
   * The engine-only HIDDEN seeded relationship layer (feature 0059): the sparse pre-game ties +
   * showmances seeded at cast time, Vault-sealed from the player AND the admin. Persisted so a
   * showmance stage never silently resets and the layer survives a restart (0030). ENGINE-ONLY (same
   * reasoning as deepProfiles above). Absent on pre-0059 saves (re-derived from the seed on restore).
   */
  seededRelationships?: import("./seededRelationships").SeededRelationships;
  /**
   * Feature 0116 — the model-authored world-gen artifact (post-createCharacter): the SEEDED season brief the
   * genesis proposal was steered by (recalled, never regenerated — mandate #4) + the authored-skeleton
   * provenance flag. The genesis TIE graph is NOT persisted here — it lives in `seededRelationships` above
   * (folded + sealed at createCharacter). Absent on a floor cast / pre-0116 save (⇒ null/false).
   */
  seasonBrief?: import("./castGenesis").SeasonBrief;
  genesisAuthored?: boolean;
  /**
   * 0059 §5 — the organic tie-surfacing scheduler's hidden bookkeeping (the DEFERRED follow-on, opt-in).
   * `playerTieSurfaceCount` is the per-season count of pre-game ties that have surfaced TO THE PLAYER (the
   * hard cap); `surfacedTieSubjects` are the tie subjects already surfaced (so a tie never re-spends the
   * cap); `tieScheduleTickCount` is the DEDICATED rng's tick counter. Persisted so a discovered tie stays
   * discovered, the cap is never re-opened by a reload, and the stream stays reproducible (non-degradation,
   * 0007/0030). All ENGINE-ONLY (Vault-sealed). Absent on saves with the scheduler off / pre-§5 (⇒ 0/empty).
   */
  playerTieSurfaceCount?: number;
  surfacedTieSubjects?: string[];
  tieScheduleTickCount?: number;
  /**
   * Feature 0095 — the pre-show-TIE REVEAL pathway's own bookkeeping (a SEPARATE counter/cap from §5
   * above — a DIFFERENT pathway, a different rng stream). `tieExposureCount` is the per-season count of
   * ties EVER exposed (promoted past `sealed`, by the overhear pathway OR `accuseTie`) — the hard cap;
   * `tieRevealTickCount` is this pathway's own dedicated rng tick counter. Each tie's own `exposure`
   * state rides on `seededRelationships` above (a field on `PreGameTie`) — monotonic, never regresses.
   * Absent on pre-0095 saves / when the pathway has never fired ⇒ 0 (every tie defaults to `sealed`).
   */
  tieExposureCount?: number;
  tieRevealTickCount?: number;
  /**
   * The engine-only HIDDEN private-orientation map (feature 0063): the orientation of each houseguest who
   * holds it PRIVATELY (closeted / not-yet-out), Vault-sealed from the player AND the admin. Persisted so
   * a closeted orientation never silently resets and survives a restart (0030). ENGINE-ONLY (same
   * reasoning as deepProfiles above). The PUBLIC diversity facets (ethnicity, gender presentation, an out
   * orientation) ride on the byte-stable Character. Absent on pre-0063 saves (re-derived from the seed on
   * restore ONLY for a truly pre-0063 cast; a 0063 cast with an empty map simply had everyone out).
   */
  privateOrientations?: Record<EntityId, import("./diversityConstants").Orientation>;
  /**
   * The move-in zeitgeist snapshot (feature 0062): the ONE frozen, shared real-world flavor the whole
   * cast moved in with. Captured ONCE at season creation, FROZEN byte-stable, and persisted here so it
   * survives a restart (0030) and is recalled — never re-searched — all season (§9). OUTWARD-SAFE by
   * construction: it is public, shared real-world flavor (a THIRD state category — neither Vault-secret
   * nor game truth, §6), so carrying it on this engine-only core leaks nothing and it MAY cross to the
   * player- and off-screen-facing prompts. Absent on pre-0062 saves AND when no snapshot was captured
   * (the §8 fail-soft skip) — an absent snapshot round-trips as absent and changes no outcome.
   */
  worldSnapshot?: import("./zeitgeist").WorldSnapshot;
  /**
   * PREMIERE — the meet-everyone tracker (feature #380 follow-on): the ids of the houseguests the
   * player has been INTRODUCED to so far during the premiere. Persisted so a half-done premiere
   * survives a restart (0030) and resumes where it left off — the producer never re-introduces someone
   * already met, and never loses track of who is still to meet. Public ids (no Vault data). Absent on a
   * pre-feature save AND once the premiere is over (the tracker is cleared when the first HOH begins).
   */
  premiereIntros?: EntityId[];
  /**
   * A1 (ship-blocker, "the phantom-houseguest root") — the DURABLE superset of `premiereIntros`: every
   * houseguest id the player has EVER been introduced to (by name, in narration they witnessed) this
   * season. Unlike `premiereIntros`, this is never cleared once the premiere ends — it is the permanent
   * name-lock signal `recordCastProfile` consults so an async deep-authoring write-back (which can
   * complete well after move-in, even via the later authoring backfill) can never rename a houseguest
   * the player already knows by name. Persisted so the lock survives a restart (0030). Absent on a
   * pre-A1 save ⇒ empty (no false lock on old saves; any houseguest introduced from here on locks going
   * forward exactly as a fresh season does).
   */
  introducedNames?: EntityId[];
  /** ORW-1490: every public card value a dealt season's repair replaced (append-only, so nothing persisted is lost). */
  cardRepairs?: Array<{ houseguestId: EntityId; field: string; rule: string; before: string | string[] }>;
  /**
   * #1318 — PREMIERE, the player-formed HOT-READ set: the subset of `premiereIntros` reached through
   * GENUINE engagement (a model-driven introduction the player was part of, or a recorded player↔NPC
   * scene) rather than the FE regex name-belt. ONLY this set unlocks the asymmetric first-power gate, so
   * the first HOH no longer fires the moment two names are name-dropped. Premiere-scoped like
   * `premiereIntros` (cleared once the first HOH begins); persisted so a half-done premiere resumes with
   * its earned power state intact (0030). Absent on a pre-#1318 save ⇒ empty (no earned reads yet, so the
   * gate simply waits for the first genuine one — safe, never a spurious early unlock). Public ids only.
   */
  premiereHotReads?: EntityId[];
  /**
   * 0070 — the additive prose texture layer: model-voiced content indexed by event id. Only
   * applied when the underlying event is already hidden (never creates events, never alters the
   * closed set). Persisted so enriched scenes survive a restart byte-identical (0030). Absent on
   * pre-0070 saves (no texture; the deterministic template content simply stands).
   */
  textureOverrides?: Record<string, string>;
  /** 0070 / ORW-1526: the season's written overheard sound lines, per tone. Kept byte for byte (a line an overhear already used must stay the season's). */
  soundBank?: import("./overheardSound").SoundBank;
  /**
   * Showrunner memory (K4 §2.5) — the canon ledger: the small details the narration established on screen (a
   * nickname, a habit, a prop), each with where it came from. NEVER thinned: `sessionCoreIsSuperset` refuses a
   * save that drops an entry or rewrites its words. Absent until the first detail is recorded, so a game with no
   * canon saves byte-identically (and every pre-ledger save loads as an empty ledger).
   */
  canon?: PersistedCanon;
  /** ORW-407 - the open ledger: commitments and claims made to or by the player, free text with provenance. Append-only; absent until one is kept. */
  openLedger?: OpenLedger;
  /** ORW-510 - the live narration-use record: recent sentence openings, scene closers, and per-houseguest gestures and lines the narrator already used, plus season counters. ROLLING and bounded (not append-only, so no superset rule); absent until a turn is recorded. Player-visible words only. */
  narrationUse?: NarrationUse;
  /**
   * Issue #1322 (P2) — the approach-rotation anti-recency cooldown: per-NPC remaining STRETCHES (a
   * distinct week:phase) before they are eligible to lead `socialInitiatives`'s top-3 again, so the
   * same seeded-affinity NPC can't monopolize every approach. Persisted so the rotation survives a
   * restart instead of re-favoring the same top NPC (0030). PLAYER-FACING PROJECTION state only —
   * `rankApproaches` itself is untouched/pure; this is applied at the ONE call site that renders the
   * approach surface (`GameSessionAdapter.socialInitiatives`, via `conversation.ts`'s
   * `applyApproachCooldown`). Current, mutable per-stretch state (like `presence`) — a lapsed
   * cooldown legitimately drops back out of the map, so this is deliberately excluded from the
   * `sessionCoreCounts`/`sessionCoreIsSuperset` non-degradation guards below. Absent on a pre-feature
   * save ⇒ every NPC starts eligible (byte-identical to a pre-feature load).
   */
  approachCooldown?: Record<EntityId, number>;
  /**
   * The stretch key (`week:phase`) the cooldown bookkeeping above was last advanced for
   * (`GameSessionAdapter.syncProjection`) — so a read-only `socialInitiatives()` poll never
   * double-decrements within the same stretch; only an ACTUAL stretch transition rotates it. Absent
   * ⇒ the very next transition is treated as the first (harmless: an empty cooldown map decremented
   * once is still empty).
   */
  approachStretchKey?: string;
  /** ORW-1524: hours a "hang out" has spent that the house has not yet lived through (the next beat commit ticks them). Absent when none, so a reload in between keeps them. */
  hangOutPendingHours?: number;
  /**
   * Issue #1322 P1 follow-up (Greptile, PR #1335): the top-3 initiators the CURRENT stretch has
   * actually SHOWN the player (`socialInitiatives()`'s own record), plus the stretch key they were
   * shown FOR — persisted so a save+restart BETWEEN a `socialInitiatives()` read and the next
   * committed beat doesn't lose whom to cool down at the coming stretch transition. (Previously
   * this record was process-local only, so a mid-stretch restart cleared it, the transition
   * re-armed nobody, and the just-shown NPCs could lead again immediately — the exact
   * monopolization #1322 fixed, reopened through the restart door.) Same classification as
   * `approachCooldown` above: PLAYER-FACING PROJECTION state only, current/mutable per-stretch
   * (fully replaced on every stretch's first read), so it is deliberately excluded from the
   * `sessionCoreCounts`/`sessionCoreIsSuperset` non-degradation guards. Absent on a pre-feature
   * save OR when the surface was never read this stretch ⇒ nobody re-arms (correct: nothing was
   * shown). Public ids + a week:phase key only — no Vault content.
   */
  approachShown?: { key: string; initiators: EntityId[] };
  /**
   * P0g - the bounded ring (<=256, oldest dropped) of player-message ids `noteMessage` has already billed, so a retry after an engine restart does not bill the clock twice. Opaque client ids only
   * (no Vault content). Absent on a pre-feature save OR before any announcement - byte-identical load (and legacy per-commit billing until the first announcement).
   */
  seenMessageIds?: string[];
  /**
   * World first (ORW-1247, S4) - the memory the minute step and the owners' room-rate bound read, so a game with the setting on continues identically after a reload: the game minute the map was last stepped to,
   * the count of opted-in messages, the opted-in message number of each recent entrance or exit of the player's room, the moves waiting for the next settle, the production items waiting, and the move log.
   * Written ONLY while an opted-in message's memory exists (the last message opted in); absent otherwise, so a setting-off save, and one whose last message was not opted in, is byte-identical to before (a setting-off save is byte-identical to before) and absent on an older save (fresh defaults).
   */
  worldFirst?: {
    /** The step's counters (saved once the session has ever opted in). */
    lastStepAbsMinute?: number | null;
    msgNo?: number;
    touches?: number[];
    moveDay?: MoveDayTally; // ORW-1282
    closedMoveDay?: MoveDayTally;
    deferredRoomMoves?: Array<{ id: EntityId; to: string; cause: { category: string; source: string; [k: string]: unknown }; queuedAt: string; from?: string; bare?: boolean }>;
    pendingProduction?: Array<{ id: EntityId; groupId: string }>;
    /** ORW-1518: the deferred-move health ledger (counts, minutes, fixed reason codes; never a name or room). Written once a move was ever held; absent otherwise and on older saves (zero ledger). */
    deferredLedger?: { queued: number; fired: number; retried: number; expired: number; dropped: number; droppedByReason: Record<string, number>; waitMinutesTotal: number; waitMinutesMax: number; presenceMismatches: number };
    /** ORW-1286 (R2-3): the last crown's HOH-room lines not yet handed to a settle, and the open-to-the-house window (absolute game hour it ends). Written only when set. */
    hohRoom?: { hoh: EntityId; pending: Array<{ text: string; tag: "open" | "letter" | "detail" }>; until: number };
    roomEvents?: Array<{ id: EntityId; from?: string; to: string; category: string; kind: string; cue: string; atMinute: number; msg: string }>;
    roomEventsRefused?: number;
    /**
     * S5 - who the player is in conversation with and the partner-pull bound, so a reload right after a partner pull continues the same game: the game minute of the last routine pull, the player-message counter the tether
     * marks are measured against, the tether marks, and the calm-presence hold's partners. Written only when one of them is set.
     */
    partner?: { lastPull: number | null; turnNo: number; tether: Array<{ id: EntityId; turn: number; hour?: number }>; convo?: { ids: EntityId[]; tick: number }; away?: EntityId[] };
    /** The per-turn memory of S0 and S1 (plain data, bounded: the last two facts and settled views, the shown set at most the size of the house): the opted-in message the game stands on, the frozen picture and what the player was shown. */
    /** The marker: present only while an opted-in turn is in progress (a key without it means none). */
    turn?: string;
    frozen?: unknown;
    shownHere?: EntityId[];
    shownRoom?: string;
    facts?: unknown[];
    settledViews?: unknown[];
  };
  /**
   * B20 - the B10/B11 co-presence TOLD ledger (who already decided to share/slip/hold which fact to which listener), so a restart does not re-decide (and re-roll) a telling the house already saw.
   * Ids + a closed outcome only (no Vault content). Absent on a pre-feature save OR when nothing was ever decided => an empty ledger (byte-identical load). Not a monotonic accumulator: a superseded
   * fact can `reopen` (delete) its entries by design, so it is exempt from the superset/count guards.
   */
  toldLedger?: import("./heldFacts").ToldSnapshot;
  /** ORW-1624: the per-game random salt of the opaque outward event ids. Never projected; never derived from the seed (a player can choose the seed). An older save gets one minted on restore. */
  eventSalt?: string;
  /** ORW-509: the previous seasons' competition themes / alliance names / house themes / event lines this season was told to avoid. Absent on a pre-feature save => nothing avoided (byte-identical load). */
  worldAvoid?: import("./data/composedFloor").WorldAvoid;
}

/** The full durable unit: the session core plus the engine detail (for non-degradation). */
export interface SessionSnapshot extends SessionCore {
  /** Schema version (B40); absent on legacy pre-B40 saves (migrated forward). */
  snapshotVersion?: number;
  events: GameEvent[];
  relationships: EdgeRecord[];
  /** The whole knowledge layer (B40/audit C2): facts + suspicions + counters. Absent on legacy saves. */
  knowledge?: KnowledgeSnapshot;
  /**
   * The Vault's hidden records (B53/audit I7): sealed twists, confessionals, hidden threads — so the
   * producer's secrets survive a restart like everything else (0030). Absent on older saves. The
   * snapshot itself is ENGINE-ONLY (see above), so carrying Vault content here crosses no wall.
   */
  vault?: HiddenRecord[];
  /** ORW-401: the per-window relationship-fold counts (played games), so a restart does not refill them. Counts only. */
  foldMeter?: { key: string; counts: Record<string, number> };
  /**
   * ORW-730: the POSITION (draws made) of the engine's two stateful seeded streams, so a restart picks the
   * season up where it was instead of rerolling it. `tick` is the orchestrator's per-user off-screen stream,
   * `commands` the command seam's. ENGINE-ONLY like the rest of this snapshot: never projected to any read
   * (a position could reveal how far the seeded outcomes have been consumed). Optional and additive: a save
   * without it loads as before (the streams start fresh), so no schema bump. Every other draw in the live
   * path is a keyed hash of the game seed plus its own key, with nothing to save.
   */
  /** `commandsSeason` (ORW-853): the player-action stream was keyed on the season seed and the user; absent = an older save on the per-user stream. */
  streamPos?: { tick?: number; commands?: number; commandsSeason?: true };
  /** ORW-730: the in-game hour and absolute hour of the last off-screen society tick (the tick's debounce anchors) and the play-clock reading (tick seeds are keyed on it), engine-only like `streamPos`. Optional and additive. */
  tickAnchors?: { hour?: number; abs?: number; clock?: number };
}

export function cloneSession<T>(value: T): T {
  return JSON.parse(JSON.stringify(value)) as T;
}

/**
 * R3 — a structural deep clone that is BYTE-IDENTICAL to `cloneSession` (the JSON round-trip) for any
 * JSON-safe value, without paying to serialize+reparse every string char-by-char. It mirrors
 * `JSON.parse(JSON.stringify(x))` semantics exactly for the value types a `SessionCore`/`GameHouse`
 * holds (objects, arrays, string/number/boolean/null): a property whose value is `undefined`, a
 * function, or a symbol is DROPPED (as JSON does); the same in an array position becomes `null`; a
 * non-finite number becomes `null`; a `toJSON()` method (e.g. on a Date) is honored before recursion.
 * Immutable primitives (strings/numbers) are shared, not re-allocated — that is the whole win: the
 * per-turn snapshot export deep-clones each houseguest's ever-growing append-only `soul.memory`, and
 * re-JSON-serializing the full log every turn was the O(events) cost behind the late-season latency
 * (audit R3). Used ONLY where the input is known JSON-safe (the house/live clones); `cloneSession`
 * stays the default elsewhere. Verified equivalent in `tests/unit/incrementalSnapshot.test.ts`.
 */
export function fastClone<T>(value: T): T {
  return cloneJsonLike(value) as T;
}

function cloneJsonLike(v: unknown): unknown {
  if (v === null) return null;
  const t = typeof v;
  if (t === "string" || t === "boolean") return v;
  if (t === "number") return Number.isFinite(v as number) ? v : null; // JSON: NaN/±Infinity → null
  if (t !== "object") return undefined; // function/symbol/undefined → caller drops (object/array path)
  // Honor toJSON (Date etc.) exactly like JSON.stringify would, then clone the produced value.
  const obj = v as { toJSON?: (key?: string) => unknown };
  if (typeof obj.toJSON === "function") return cloneJsonLike(obj.toJSON());
  if (Array.isArray(v)) {
    const out = new Array(v.length);
    for (let i = 0; i < v.length; i++) {
      const e = v[i];
      // ORW-844: strings, booleans and finite numbers (most of a snapshot) are shared without a call
      const te = typeof e;
      if (te === "string" || te === "boolean" || (te === "number" && Number.isFinite(e as number))) { out[i] = e; continue; }
      const c = cloneJsonLike(e);
      out[i] = c === undefined ? null : c; // JSON: undefined/function in an array slot → null
    }
    return out;
  }
  const out: Record<string, unknown> = {};
  const src = v as Record<string, unknown>;
  const keys = Object.keys(src); // own enumerable string keys, in the same order `for..in` + hasOwnProperty gives
  for (let i = 0; i < keys.length; i++) {
    const k = keys[i]!;
    const e = src[k];
    const te = typeof e;
    if (te === "string" || te === "boolean" || (te === "number" && Number.isFinite(e as number))) { out[k] = e; continue; }
    const c = cloneJsonLike(e);
    if (c !== undefined) out[k] = c; // JSON: a property whose value is undefined/function is dropped
  }
  return out;
}

/**
 * Project a durable snapshot into the 0007 `GameState` shape so the existing
 * non-degradation helpers (`counts`/`isSuperset`/`countsNonDecreasing`) apply
 * across a restart. Characters map to the static baseline; souls to the dynamic
 * (deepening) layer; relationships are the hidden beliefs.
 */
/**
 * R3 — memoize the projection by snapshot IDENTITY. The integrity checkpoint (orchestrator) projects
 * the BASELINE and the CANDIDATE every commit, and the candidate of one commit is reused as the exact
 * baseline object of the next (orchestrator keeps it), and again as the supplementary off-screen tick's
 * baseline — so the same snapshot object is projected up to three times. `toGameState` is a PURE
 * function of its input, and snapshots are immutable once exported, so caching by object identity is
 * provably correct and cuts the redundant O(events) re-projection from the per-commit cost. A WeakMap
 * keeps it leak-free: an entry vanishes when the snapshot is collected.
 *
 * CONTRACT: callers MUST treat the result as READ-ONLY (the checkpoint's isSuperset/counts/playerSweep
 * all are). A mutating caller would corrupt a later memo hit — none exists, and none should.
 *
 * (This is the SAFE slice of R3. The remaining win — an incremental, O(Δ) export + isSuperset that
 * never walks the full event set — is a deeper redesign of the integrity spine and stays its own item.)
 */
const _gameStateCache = new WeakMap<SessionSnapshot, GameState>();

export function toGameState(snap: SessionSnapshot): GameState {
  const memo = _gameStateCache.get(snap);
  if (memo) return memo;
  const characters: Record<EntityId, PersistedCharacter> = {};
  const souls: Record<EntityId, PersistedSoul> = {};
  const all = snap.house ? [snap.house.player, ...snap.house.npcs] : [];
  // Group the edges by holder in ONE pass (preserving order) instead of re-`filter`ing the whole edge
  // list per houseguest — the old `snap.relationships.filter(e => e.from === hg.id)` inside the loop was
  // O(houseguests × edges). The grouped arrays are byte-identical to the per-holder filters (same order).
  const beliefsByHolder = new Map<EntityId, EdgeRecord[]>();
  for (const e of snap.relationships) {
    let list = beliefsByHolder.get(e.from);
    if (!list) { list = []; beliefsByHolder.set(e.from, list); }
    list.push(e);
  }
  for (const hg of all) {
    characters[hg.id] = {
      archetype: hg.character.archetype,
      strategyStyle: hg.character.strategyStyle,
      stats: hg.character.stats,
      background: hg.character.background,
      // L28: the diverse backstory facets are part of the byte-stable static baseline — included so
      // the 0031 checkpoint's superset/byte-compare guards them against regeneration/drift. Spread
      // (not nested) so an absent field on a pre-L28 save stays absent (no spurious superset failure).
      ...(hg.character.vocation !== undefined ? { vocation: hg.character.vocation } : {}),
      ...(hg.character.hometown !== undefined ? { hometown: hg.character.hometown } : {}),
      // L28 (voice register): part of the byte-stable baseline the checkpoint guards (conditional
      // spread keeps an absent field absent on a pre-demeanor save — no spurious superset failure).
      ...(hg.character.demeanor !== undefined ? { demeanor: hg.character.demeanor } : {}),
      // 0058: the PUBLIC deep-profile facets are part of the byte-stable static baseline — included so
      // the 0031 checkpoint's superset/byte-compare guards them against regeneration/drift. Spread
      // (not nested) so an absent field on a pre-0058 save stays absent (no spurious superset failure).
      ...(hg.character.biography !== undefined ? { biography: hg.character.biography } : {}),
      ...(hg.character.physicalCharacteristics !== undefined
        ? { physicalCharacteristics: hg.character.physicalCharacteristics } : {}),
      // #1067: the season-start authoring provenance flag — drives the ONE sanctioned floor→authored public-
      // facet upgrade the 0031 checkpoint permits. Spread (not nested) so it stays absent on the seeded floor
      // and on pre-#1067 saves (no spurious change to the byte-compare for an un-authored character).
      ...(hg.character.castingType !== undefined ? { castingType: hg.character.castingType } : {}), // ORW-381
      ...(hg.character.deepProfileAuthored === true ? { deepProfileAuthored: true } : {}),
    };
    souls[hg.id] = {
      emotionalState: hg.soul.emotionalState,
      volatility: hg.soul.volatility,
      // The live emotional trajectory (0041) — persisted + counted for non-degradation (0007/0030).
      emotionalHistory: [...(hg.soul.emotionalHistory ?? [])],
      memory: [...hg.soul.memory],
      relationshipBeliefs: beliefsByHolder.get(hg.id) ?? [],
    };
  }
  // The knowledge layer is now part of the snapshot (B40), so the non-degradation checkpoint (0031)
  // can see it — a restart that dropped what houseguests told the player would fail isSuperset/counts.
  const knowledge: GameState["knowledge"] = [];
  if (snap.knowledge) {
    for (const [entity, facts] of Object.entries(snap.knowledge.knowledge)) {
      for (const fact of facts) knowledge.push({ entity, fact });
    }
  }
  // Audit C4: suspicions + Vault records are persisted detail the checkpoint must see —
  // previously the projection dropped both, so whole classes of degradation were invisible
  // to the fail-closed 0031 gate. Vault crosses as IDS ONLY: the projection feeds the
  // checkpoint's counting/superset math, never an outward surface.
  const suspicions: NonNullable<GameState["suspicions"]> = [];
  if (snap.knowledge) {
    for (const [entity, list] of Object.entries(snap.knowledge.suspicions)) {
      for (const s of list) suspicions.push({ entity, suspicion: { id: s.id, content: s.content, ts: s.ts } });
    }
  }
  const gs: GameState = {
    coreVersion: 1,
    vaultVersion: 1,
    journalVersion: 1,
    events: snap.events,
    knowledge,
    relationships: snap.relationships,
    souls,
    characters,
    suspicions,
    vaultIds: (snap.vault ?? []).map((r) => r.id),
    // 0062 — the frozen zeitgeist snapshot rides into the 0007 projection so the non-degradation
    // checkpoint (0031) byte-stable-guards it (it must never regenerate or drift). Conditional spread
    // keeps an absent snapshot absent (a pre-0062 / no-provider save never trips a spurious failure).
    ...(snap.worldSnapshot !== undefined
      ? { worldSnapshot: snap.worldSnapshot as unknown as Record<string, unknown> }
      : {}),
  };
  _gameStateCache.set(snap, gs);
  return gs;
}

/**
 * PERSIST-8 — the 0031 checkpoint's `GameState` projection (above) is deliberately engine-agnostic
 * (0007 predates 0058+), so it never carried the newer `SessionCore` dimensions features 0058–0107
 * added. That left a real coverage gap: a regression in any of them was invisible to the fail-closed
 * non-degradation gate. These two functions are the engine-layer companion to `saveState.ts`'s
 * `counts`/`isSuperset` — SAME discipline (append-only ⇒ id/subset presence, monotonic accumulators ⇒
 * non-decreasing counts), applied directly to the `SessionSnapshot` (never routed through `GameState`,
 * so `src/domain` stays engine-type-free).
 *
 * ONLY dimensions with a verified append-only/monotonic contract in `GameSessionAdapter` are covered.
 * Deliberately EXCLUDED (checked against the source, not guessed) because they are legitimately
 * mutable CURRENT state — the mandate's "never thins" promise was never made for them, and guarding
 * them would fault on ordinary play:
 *   - `campaigns` / `drives` — pruned/rebuilt wholesale every `campaignTick` (finished or owner-evicted
 *     campaigns are filtered OUT; `drives` is fully replaced each tick).
 *   - `trajectories` / `trajectoryFolds` — an arc that decays to `steady` is deliberately DELETED
 *     ("dropped … and forgotten", `decayUntouchedTrajectories`); the fold ring buffer is capped to
 *     `recencyWindow` (oldest entries shifted out).
 *   - `alliances` — dissolves (removed from the list) the moment membership drops below two.
 *   - `storyThreads` — an authored profile update that changes secrets/goals/weakness REPLACES a source's dormant
 *     threads (progressed ones are kept, ORW-1544), so dormant thread ids do not persist stably.
 *   - `secretPlayerBluffBelief` — a resolved bluff removes the caught subject from the belief list.
 *   - `presence` / `presenceBase` / `presenceTenure` / `presenceZone` / `trackedSightings` / `walkIn` / `walkInDone` / `lastSeenAt` / `npcSightings` /
 *     `readAnchors` — current-position / per-week snapshot state, overwritten by design every tick/week
 *     (like `ceremony`/`live`, already outside the checkpoint).
 *   - `pacingDripCount` (resets every new week by design; `pacingDripWeek` moves with it).
 *   - `seenMessageIds` (P0g) - a bounded ring: once full it drops the oldest id for each new one (count holds at the cap, content rolls) - not a monotonic accumulator.
 *   - `approachCooldown` / `approachShown` (issue #1322) — the per-NPC remaining-stretches counter
 *     legitimately counts back DOWN to 0 and drops out of the map as the cooldown lapses, and the
 *     shown-initiators record is fully replaced each stretch, by design (like `presence` above) —
 *     neither is a monotonic accumulator.
 * Season boundaries (a brand-new game or the one sanctioned restart door) are exempt structurally: the
 * orchestrator only ever diffs a baseline against a LATER candidate of the SAME season — a season's
 * first commit has no baseline at all (`Orchestrator.commitPlayerTurn`), so a reset-to-empty at season
 * start is never seen as a "later" snapshot thinning an "earlier" one.
 */
export interface SessionCoreCounts {
  campaignTickCount: number;
  playerCampaignMoveCount: number;
  juryHouseTickCount: number;
  juryHouseArrivals: number;
  eruptionCount: number;
  triggerTickCount: number;
  pacingTickCount: number;
  confideLieCount: number;
  secretExposeCount: number;
  secretTradeCount: number;
  secretPlayerBluffCount: number;
  playerTieSurfaceCount: number;
  tieScheduleTickCount: number;
  surfacedThreadCount: number;
  tieExposureCount: number;
  tieRevealTickCount: number;
  legendTickCount: number;
  legendCount: number;
  legendLastActTick: number;
  secretBarterTickCount: number;
  secretBarterCount: number;
  showrunnerNoteCount: number;
  showrunnerReweightCount: number;
  presenceTickCount: number;
  tellOnsetCount: number;
  lastConfessionalSweepDay: number;
}

/** The newer monotonic per-season counters (0059/0060/0075/0085/0091/0092/0093/0099/0100/0101) — each is
 *  verified `++`-only (or, for `legendLastActTick`, non-decreasing) in `GameSessionAdapter`, reset only at
 *  a season boundary (never mid-season). */
export function sessionCoreCounts(snap: SessionSnapshot): SessionCoreCounts {
  return {
    campaignTickCount: snap.campaignTickCount ?? 0,
    playerCampaignMoveCount: snap.playerCampaignMoveCount ?? 0,
    juryHouseTickCount: snap.juryHouseTickCount ?? 0,
    juryHouseArrivals: snap.juryHouseArrivals ?? 0,
    eruptionCount: snap.eruptionCount ?? 0,
    triggerTickCount: snap.triggerTickCount ?? 0,
    pacingTickCount: snap.pacingTickCount ?? 0,
    confideLieCount: snap.confideLieCount ?? 0,
    secretExposeCount: snap.secretExposeCount ?? 0,
    secretTradeCount: snap.secretTradeCount ?? 0,
    secretPlayerBluffCount: snap.secretPlayerBluffCount ?? 0,
    playerTieSurfaceCount: snap.playerTieSurfaceCount ?? 0,
    legendTickCount: snap.legendTickCount ?? 0,
    legendCount: snap.legendCount ?? 0,
    legendLastActTick: snap.legendLastActTick ?? 0,
    secretBarterTickCount: snap.secretBarterTickCount ?? 0,
    secretBarterCount: snap.secretBarterCount ?? 0,
    tieScheduleTickCount: snap.tieScheduleTickCount ?? 0,
    surfacedThreadCount: snap.surfacedThreadCount ?? 0,
    tieExposureCount: snap.tieExposureCount ?? 0,
    tieRevealTickCount: snap.tieRevealTickCount ?? 0,
    showrunnerNoteCount: snap.showrunnerNoteCount ?? 0,
    showrunnerReweightCount: snap.showrunnerReweightCount ?? 0,
    presenceTickCount: snap.presenceTickCount ?? 0,
    tellOnsetCount: snap.tellOnsetCount ?? 0,
    lastConfessionalSweepDay: snap.lastConfessionalSweepDay ?? 0,
  };
}

/** Mirrors `saveState.ts`'s `countsNonDecreasing` for the counters above. */
export function sessionCoreCountsNonDecreasing(later: SessionCoreCounts, earlier: SessionCoreCounts): boolean {
  return (Object.keys(earlier) as Array<keyof SessionCoreCounts>).every((k) => later[k] >= earlier[k]);
}

/**
 * Mirrors `saveState.ts`'s `isSuperset` for the newer append-only `SessionCore` maps/sets — presence
 * (and, where the contract guarantees it, per-key non-regression) only. A field's VALUE may still
 * legitimately mutate in place (a deal's status resolves, a confided tier is caught out as a lie and
 * corrected) — only outright loss of an already-persisted key/entry is flagged, exactly like the
 * relationship-edge / Vault-id presence checks above.
 */
/** ORW-321: the NAME of the first SessionCore dimension that lost something (a field name only, never content), or null when `later` is a superset of `earlier`. The checkpoint reports it so a refusal is diagnosable in one look. */
export function sessionCoreSupersetViolation(later: SessionSnapshot, earlier: SessionSnapshot, opts: { trustPrefix?: boolean } = {}): string | null {
  // deals (0039): append-only by id — `DealTracker` only ever `.push()`s; `expireWeekScoped` flips
  // `status` in place and never removes an entry (src/engine/deals.ts).
  const laterDealIds = new Set((later.deals ?? []).map((d) => d.id));
  for (const d of earlier.deals ?? []) if (!laterDealIds.has(d.id)) return "deals";

  // allianceHistory (ORW-544 / 0161): append-only by seq; an entry is never dropped (only its `eventId` is filled in once).
  const laterAllianceSeqs = new Set((later.allianceHistory ?? []).map((e) => e.seq));
  for (const e of earlier.allianceHistory ?? []) if (!laterAllianceSeqs.has(e.seq)) return "allianceHistory";

  // deepProfiles (0058): the hidden §3 layer never loses a houseguest's entry once generated — an
  // authoring upgrade REPLACES a profile's content in place, never deletes the key.
  const laterProfiles = later.deepProfiles ?? {};
  for (const id of Object.keys(earlier.deepProfiles ?? {})) if (!(id in laterProfiles)) return "deepProfiles";

  // confideState (0075): the trust-gated confidence ledger never forgets a houseguest it has already
  // confided in. The {tier,truthful} VALUE may legitimately change (a caught lie flips to the truth,
  // `GameSessionAdapter.confide`), so only presence is guarded — not tier-rank monotonicity.
  const laterConfide = later.confideState ?? {};
  for (const id of Object.keys(earlier.confideState ?? {})) if (!(id in laterConfide)) return "confideState";

  // jurorTold (0129 slice 4): the contents a juror told the player in the jury house — append-only; a dropped
  // telling would silently erase part of the informed vote card.
  const laterJurorTold = new Set(later.jurorTold ?? []);
  for (const c of earlier.jurorTold ?? []) if (!laterJurorTold.has(c)) return "jurorTold";

  // secretUsedAs (0093/0099): once a wielded secret is recorded, the record is never lost. Its value can
  // still transition traded→exposed, so only presence is guarded, not value stability.
  const laterUsedAs = later.secretUsedAs ?? {};
  for (const id of Object.keys(earlier.secretUsedAs ?? {})) if (!(id in laterUsedAs)) return "secretUsedAs";

  // privateOrientations (0063): a closeted orientation is never silently dropped.
  const laterOrientations = later.privateOrientations ?? {};
  for (const id of Object.keys(earlier.privateOrientations ?? {})) if (!(id in laterOrientations)) return "privateOrientations";

  // textureOverrides (0070): once an off-screen event gets model-voiced prose, it is never un-textured.
  const laterTexture = later.textureOverrides ?? {};
  for (const id of Object.keys(earlier.textureOverrides ?? {})) if (!(id in laterTexture)) return "textureOverrides";
  for (const [tone, lines] of Object.entries(earlier.soundBank ?? {})) {
    if (JSON.stringify(later.soundBank?.[tone as keyof NonNullable<typeof later.soundBank>]) !== JSON.stringify(lines)) return "soundBank";
  }

  // nominationWeeks (0060 §3): the distinct weeks a houseguest has been nominated only ever grow
  // (`GameSessionAdapter.recordNominationWeeks`: `??= []` then push-if-absent, never a removal).
  for (const [id, weeks] of Object.entries(earlier.nominationWeeks ?? {})) {
    const laterWeeks = new Set(later.nominationWeeks?.[id] ?? []);
    for (const w of weeks) if (!laterWeeks.has(w)) return "nominationWeeks";
  }

  // surfacedTieSubjects (0059 §5): a discovered pre-game tie subject is never un-surfaced (Set, add-only).
  const laterTieSubjects = new Set(later.surfacedTieSubjects ?? []);
  for (const s of earlier.surfacedTieSubjects ?? []) if (!laterTieSubjects.has(s)) return "surfacedTieSubjects";

  // 0095 — a pre-show tie's `exposure` (sealed → surfaced-to-house → public) never regresses to a
  // LESS-exposed state across a save/restore. Matched by unordered pair (a/b order is not guaranteed
  // stable across a re-derive on an old save with no `seededRelationships` at all).
  const exposureRank: Record<string, number> = { sealed: 0, "surfaced-to-house": 1, public: 2 };
  const laterTieExposure = new Map<string, number>();
  for (const t of later.seededRelationships?.ties ?? []) {
    laterTieExposure.set([t.a, t.b].sort().join("|"), exposureRank[t.exposure ?? "sealed"]!);
  }
  for (const t of earlier.seededRelationships?.ties ?? []) {
    const key = [t.a, t.b].sort().join("|");
    const laterRank = laterTieExposure.get(key);
    const earlierRank = exposureRank[t.exposure ?? "sealed"]!;
    if (laterRank === undefined || laterRank < earlierRank) return "seededRelationships.ties";
  }

  // pacingLastDrippedWeek (0092): once a thread edges toward the player, the week it did so is recorded
  // and can only move FORWARD (it is always set to the current, monotonically-increasing season week).
  const laterDripped = later.pacingLastDrippedWeek ?? {};
  for (const [id, week] of Object.entries(earlier.pacingLastDrippedWeek ?? {})) {
    const laterWeek = laterDripped[id];
    if (laterWeek === undefined || laterWeek < week) return "pacingLastDrippedWeek";
  }

  // showrunnerNotes (0101/#1401): the Vault-held production bible is APPEND-ONLY by `seq` — a note is
  // never rewritten or dropped once composed, so every earlier note's seq must still be present. The
  // bible only ever DEEPENS over a season (non-degradation #4).
  const laterNoteSeqs = new Set((later.showrunnerNotes ?? []).map((n) => n.seq));
  for (const n of earlier.showrunnerNotes ?? []) if (!laterNoteSeqs.has(n.seq)) return "showrunnerNotes";

  // canon (K4 §2.5): the ledger is never thinned. No entry disappears, its words, category, scope and provenance
  // never change, its status only moves forward out of `active`, its reference counters never go back, and the
  // id counter never goes back (`canonSupersetProblems`). Both sides are read the way a load reads them.
  if (earlier.canon !== undefined || later.canon !== undefined) {
    if (canonSupersetProblems(restoreCanon(earlier.canon).ledger, restoreCanon(later.canon).ledger).length > 0) return "canon";
  }

  // openLedger (ORW-407): append-only; no entry disappears or has its words rewritten.
  if (earlier.openLedger !== undefined || later.openLedger !== undefined) {
    if (!openLedgerSuperset(restoreOpenLedger(earlier.openLedger).ledger, restoreOpenLedger(later.openLedger).ledger)) return "openLedger";
  }

  // agendas (ORW-312 / 0145): an NPC's resolved-goal history only ever grows (`isAgendaSuperset`), and an agenda once seeded is never dropped.
  const laterAgendas = later.live?.agendas ?? {};
  for (const [id, prev] of Object.entries(earlier.live?.agendas ?? {})) {
    const next = laterAgendas[id];
    if (!next || !(opts.trustPrefix === true ? isAgendaSupersetOnTrustedPrefix(prev, next) : isAgendaSuperset(prev, next))) return "agendas"; // ORW-844: the trusted window checks the ends, the full check every R3_FULL_CHECK_EVERY commits the whole history
  }

  // claims (0149 / ORW-591): the season's claim log is append-only - no claim told is ever lost, and its id counter never goes back.
  if (!claimLogSuperset(later.live?.claims, earlier.live?.claims)) return "claims";

  // sourceAsks (ORW-687): the questions houseguests put to the player are append-only, and a read once made stays.
  if (!sourceAsksSuperset(later.live?.sourceAsks, earlier.live?.sourceAsks)) return "sourceAsks";

  // toldLeads (0197 / ORW-631): the leads houseguests gave the player are append-only - none is ever lost.
  if (!toldLeadsSuperset(later.live?.toldLeads, earlier.live?.toldLeads)) return "toldLeads";

  // cleanActs (0203 / ORW-646): a confession or a loop-in, once made, is never lost.
  if (!cleanActsSuperset(later.live?.cleanActs, earlier.live?.cleanActs)) return "cleanActs";

  // denials (ORW-1705): a denial the player made, once made, is never lost (it is what limits the next one).
  if (!denialsSuperset(later.live?.denials, earlier.live?.denials)) return "denials";

  // houseTour (0206 / ORW-654): a room the player has stepped into is never forgotten (its one-time card has been given).
  if (!houseTourSuperset(later.live?.houseTour, earlier.live?.houseTour)) return "houseTour";

  // premiere introductions (0205 / ORW-653): a houseguest officially introduced at the circle is never un-introduced (append-only while the staged premiere lasts).
  const introBefore = earlier.live?.premiereEntrance?.introduced, introAfter = later.live?.premiereEntrance;
  if (introBefore && introAfter && !introBefore.every((id) => (introAfter.introduced ?? []).includes(id))) return "premiereIntroductions";
  // ORW-1573: a toast the player was shown is never forgotten (that houseguest would toast again).
  if (introAfter && (earlier.live?.premiereEntrance?.toastShown ?? []).some((id) => !(introAfter.toastShown ?? []).includes(id))) return "premiereToastShown";

  // beliefs (#2017 / ORW-591): a belief once held is never lost (nor a telling folded into it), except by the per-holder cap's compaction, which
  // takes refuted beliefs before live ones (`beliefStoreSuperset`).
  if (!beliefStoreSuperset(later.live?.beliefs, earlier.live?.beliefs)) return "beliefs";

  // votesTalked (ORW-686): an eviction whose vote talk was had is never un-had (append-only; a restore must not re-roll it).
  if ((earlier.live?.votesTalked ?? []).some((k) => !(later.live?.votesTalked ?? []).includes(k))) return "votesTalked";
  // aimedSeq / aimedAtPlayer (ORW-701): the id sequence never goes back and a record once made is never removed (a restore must not re-mint a used id).
  if ((earlier.live?.aimedSeq ?? 0) > (later.live?.aimedSeq ?? 0)) return "aimedSeq";
  if ((earlier.live?.aimedAtPlayer ?? []).some((r) => !(later.live?.aimedAtPlayer ?? []).some((x) => x.id === r.id))) return "aimedAtPlayer";
  // approachAsked (ORW-709): a houseguest's asked question is never un-asked and an answer never reverts (append-only per houseguest; a restore must not let a closed question be asked again).
  for (const [id, e] of Object.entries(earlier.live?.approachAsked ?? {})) { const l = later.live?.approachAsked?.[id]; if (!l) return "approachAsked"; if (l.q === e.q && e.answered === true && l.answered !== true) return "approachAsked"; if (l.q === e.q && l.n < e.n) return "approachAsked"; }
  // lobbiesRecorded / meetingCallsDecided (ORW-686): once-per-key decisions are never un-made (append-only; a restore must not re-roll them).
  if ((earlier.live?.lobbiesRecorded ?? []).some((k) => !(later.live?.lobbiesRecorded ?? []).includes(k))) return "lobbiesRecorded";
  if ((earlier.live?.meetingCallsDecided ?? []).some((k) => !(later.live?.meetingCallsDecided ?? []).includes(k))) return "meetingCallsDecided";

  // streamPos (ORW-730): a seeded stream's position only moves forward (a restore must not rewind it and reroll draws already made).
  if ((earlier.streamPos?.tick ?? 0) > (later.streamPos?.tick ?? 0)) return "streamPos.tick";
  if ((earlier.streamPos?.commands ?? 0) > (later.streamPos?.commands ?? 0)) return "streamPos.commands";
  // ORW-853: once the player-action stream is keyed on the season, it stays keyed (losing the marker would resume on the per-user stream and change every later roll); an older save may gain it.
  if (earlier.streamPos?.commandsSeason && !later.streamPos?.commandsSeason) return "streamPos.commandsSeason";

  // bonds, grudges, group identity (ORW-606): the season-long stores of Theme 3 are never thinned. (Room tenure is deliberately outside: it resets whenever a houseguest moves.)
  if (!bondStoreSuperset(later.live?.bonds, earlier.live?.bonds)) return "bonds";
  if (!grudgeBookSuperset(later.live?.grudges, earlier.live?.grudges)) return "grudges";
  if (!groupIdentitySuperset(later.live?.groupIdentity, earlier.live?.groupIdentity)) return "groupIdentity";

  // ORW-698 (B2-11): the engine-only stores below only ever grow, so a save that lost any of it lost detail. Each guard reads only what is monotone;
  // what is deliberately NOT guarded: `leveragePlays[].status` (an open play closes, so a status compare would fault normal play - only the record's
  // presence is guarded), `viewOfPlayer` values (the week's sample is overwritten by the latest of the week - only the week's presence is guarded),
  // `diaryCalls.byDay`/`away`/`playerLast` (per-day counters and the call in progress come and go), `bedRush.plan`/`done` (the plan is decided once
  // but `done`/`windowEnded` are state, not history), and `together` is guarded as a monotone counter (it only takes a max or adds).
  const lv = later.live, ev = earlier.live;
  const keysKept = (a: Record<string, unknown> | undefined, b: Record<string, unknown> | undefined): boolean => Object.keys(a ?? {}).every((k) => (b ?? {})[k] !== undefined);
  const numsKept = (a: Record<string, number> | undefined, b: Record<string, number> | undefined): boolean => Object.entries(a ?? {}).every(([k, v]) => (b ?? {})[k] !== undefined && (b ?? {})[k]! >= v);
  if (!keysKept(ev?.routines, lv?.routines) || Object.entries(ev?.routines ?? {}).some(([k, rs]) => (lv?.routines?.[k]?.length ?? 0) < rs.length)) return "routines";
  if (Object.entries(ev?.routines ?? {}).some(([k, rs]) => rs.some((r, i) => r.retiredWeek !== undefined && lv?.routines?.[k]?.[i]?.retiredWeek !== r.retiredWeek))) return "routines"; // ORW-980: a set-aside routine is history; never un-set or re-dated
  const sightKept = Object.entries(ev?.routineSightings ?? {}).every(([who, byKey]) => Object.entries(byKey).every(([key, days]) => days.every((d) => (lv?.routineSightings?.[who]?.[key] ?? []).includes(d))));
  if (!sightKept) return "routineSightings";
  const npcSightKept = Object.entries(ev?.npcRoutineSightings ?? {}).every(([o, byHolder]) => Object.entries(byHolder).every(([who, byKey]) => Object.entries(byKey).every(([key, days]) => days.every((d) => (lv?.npcRoutineSightings?.[o]?.[who]?.[key] ?? []).includes(d)))));
  if (!npcSightKept) return "npcRoutineSightings";
  const hauntsKept = Object.entries(ev?.playerHaunts ?? {}).every(([o, byKey]) => Object.entries(byKey).every(([key, days]) => days.every((d) => (lv?.playerHaunts?.[o]?.[key] ?? []).includes(d)))); // ORW-981
  if (!hauntsKept) return "playerHaunts";
  if (!numsKept(ev?.chemistry, lv?.chemistry)) return "chemistry";
  if (!numsKept(ev?.together, lv?.together)) return "together";
  if (!numsKept(ev?.romances, lv?.romances)) return "romances";
  if (Object.entries(ev?.showmancePace ?? {}).some(([k, r]) => (lv?.showmancePace?.[k]?.steps.length ?? -1) < r.steps.length)) return "showmancePace"; // ORW-736: a pair's pace record and its steps (up and down) are history: never lost
  if ((ev?.breakups ?? []).some((k) => !(lv?.breakups ?? []).includes(k))) return "breakups";
  if ((ev?.diaryCalls?.seen?.length ?? 0) > (lv?.diaryCalls?.seen?.length ?? 0)) return "diaryCalls";
  if ((ev?.leveragePlays ?? []).some((p) => !(lv?.leveragePlays ?? []).some((q) => q.id === p.id))) return "leveragePlays";
  if (Object.entries(ev?.viewOfPlayer ?? {}).some(([who, pts]) => pts.some((pt) => !(lv?.viewOfPlayer?.[who] ?? []).some((q) => q.week === pt.week)))) return "viewOfPlayer";
  if (!keysKept(ev?.returners, lv?.returners)) return "returners";
  // secretBreakDay (ORW-698): the day the nightly break pass last ran only moves forward (a restore must not re-run a night it already ran).
  if ((ev?.secretBreakDay ?? 0) > (lv?.secretBreakDay ?? 0)) return "secretBreakDay";
  if (ev?.bedRush && ((lv?.bedRush?.log?.length ?? 0) < ev.bedRush.log.length || (lv?.bedRush?.tick ?? 0) < ev.bedRush.tick)) return "bedRush";

  return null;
}

export function sessionCoreIsSuperset(later: SessionSnapshot, earlier: SessionSnapshot): boolean {
  return sessionCoreSupersetViolation(later, earlier) === null;
}

/**
 * ORW-800: a save written while the meet-the-cast circle was already running but before it was armed (a game with no house tour, written by code that only armed on the tour's branch) has a toast stage and no `introduced` record.
 * Loading it must arm the circle and keep what the player already saw: everyone who has already spoken in the toast (never the host) is introduced, in the order they spoke. Superset by construction: nothing a save held is
 * dropped, and an armed record (even an empty one) is never touched. Returns the ids to introduce, or undefined when there is nothing to arm (already armed, not in the toast, no premiere).
 */
export function retroArmedIntroductions(pe: { stage: string; spoke: readonly string[]; introduced?: readonly string[] } | undefined): string[] | undefined {
  if (!pe || pe.stage !== "toast" || pe.introduced !== undefined) return undefined;
  return pe.spoke.filter((id, i, all) => id !== "host" && all.indexOf(id) === i);
}
