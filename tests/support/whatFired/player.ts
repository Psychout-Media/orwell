import { composeRuntime, type Runtime } from "../../../src/composition/runtime";
import { FileSaveStore } from "../../../src/adapters/engine/FileSaveStore";
import { autoResolve, type PendingDecision } from "../../uat/fullGameUatHarness";
import type { MixScene } from "../houseMixDriver";
import { createHash } from "node:crypto";
import { isMateriallyDistorted } from "../../../src/domain/beliefReliability";
import { WAKE_HOUR } from "../../../src/engine/timeOfDay";
import { TIE_BEHAVIOR } from "../../../src/engine/tieBehavior";
import { firstCeremonyBeatResolved } from "../../../src/engine/liveSeason";

/**
 * ORW-729 (Automation 1): the SCRIPTED TALKING PLAYER and the played season it drives. Engine-side developer tooling: it holds the engine's own full access in-process,
 * calls the same player-channel tools a person's front end calls (never a model: the narrator is not involved), is deterministic per seed, and reads only COUNTS, KINDS and
 * hashes out of the sandbox. Nothing here is reachable from any MCP/HTTP tool, and nothing prints game content (see `report.ts` for the clean-report check).
 *
 * The player talks in rotation (bonding, strategy, gossip, conflict scenes; deals, alliances, confiding, accusing, the diary room, calling in favours), answers every approach
 * (`socialInitiatives`) and every pending decision (nominations, veto, comps, votes, the finale), passes a held night the way a person does (hang out through the day, turn in
 * at night), and plays on until the crown or the message cap.
 */
export type Call = (name: string, args: Record<string, unknown>) => Promise<any>;

/** One row of a season's trace: the message index, the event count, a hash of the newest event, (at sample points) a digest of the whole saved state, and (ORW-1196) `nv`, a running
 * hash of every player-channel tool result so far: what the narrator is handed (a game-state view, a decision's result). A flag that only changes what the narrator is told (a sealed
 * beat's facts, a view field) changes no event and no saved state, so without it the ablation could not see such a flag at all. Older traces have no `nv` and are not compared on it. */
export interface TraceRow { i: number; ev: number; last: string; st?: string; nv?: string }

export interface PlayOpts {
  seed: number;
  /** ORW-852: the sandbox name. It is part of the game's identity (with the seed it keys the player-action and off-screen streams), so a real-path test pins it; default `wf-<seed>`. */
  user?: string;
  maxMessages?: number;
  advanceEvery?: number;
  talkEvery?: number;
  sampleEvery?: number;
  /** restart the runtime (a new process's worth of state, loaded from the durable save) after this message index; needs `saveDir`. */
  restartAt?: number;
  /** a durable save folder (FileSaveStore); when absent the run is in-memory. */
  saveDir?: string;
  /** ORW-741: called once right after the character is created, with the live session: the flag-off runs switch a feature off here through the session's own setter (the same switch the env var sets). */
  setup?: (sess: any) => void;
  /** ORW-813: the player's own choice on a pending decision (e.g. how they vote): return a submitDecision request, or undefined to let the script decide as usual. Read-only on the session. */
  decide?: (pending: any, sess: any) => Record<string, unknown> | undefined;
  /**
   * ORW-778: play to STAY in the game (the survival script below). Off by default: the real-path tests under tests/realpath and tests/uat read states the plain script reaches (a chosen seed's moment), and a player who
   * lasts longer plays a different season. The nightly what-fired report, the whole-season mix guard and the survival tests turn it on.
   */
  survive?: boolean;
  /**
   * ORW-1563: try each late-game lever a few times from week `PROBE_FROM_WEEK`, while the player is still in. The surviving player keeps these for week `HOSTILE_FROM_WEEK` on, so a season that voted it out earlier
   * measured every flag behind them as ZERO. The nightly what-fired report turns it on; the real-path tests and the mix guard do not (their seeded seasons stay as they are).
   */
  probeLevers?: boolean;
  /** ORW-1569: the player walks the house like a real one (seeded, on its own stream): now and then they go to a neighbouring room, so walk-ins, interruptions and room features get a chance. */
  roams?: boolean;
  /**
   * ORW-1633: measure what the plain script cannot see. The nightly turns it on (every run of a seed: baseline, restart and ablation alike, so they still compare); the real-path tests and the mix guard do not.
   * (1) the narrator's reads on some talk turns (`getMomentPrompt`, `npcVoice`, `playerReceipts`), as the front end makes them every turn, so a flag that only changes what the narrator is handed is traced;
   * (2) one traced post-crown read (`seasonRetrospective`, `hallOfFame`), so a flag that only acts after the crown is compared; (3) a few moves a real player makes that the rotation never does:
   * asking the house where an out-of-view houseguest is, an open-ended hang-out on the Day-1 morning, an assurance said with a second houseguest listening, a houseguest telling the room what they heard about the player.
   */
  measureMore?: boolean;
  /**
   * ORW-1575 (with `survive`): the social player. Before HOSTILE_FROM_WEEK, whatever the survival script leaves free goes to talk, mostly with the same few houseguests: no assurances, confiding, alliances of their own
   * making or deals outside the lobbying the survival script already does. From that week on it plays the usual rotation. Over 12 seeds it lasted longer than plain `survive`; asking for deals and alliances early lasted no longer.
   */
  active?: boolean;
  /**
   * ORW-1596 (with `survive`): the SOLID social player, for the whole season. Steady bonding with the same few houseguests (SOLID_CLOSE), one lasting alliance of its own (a second only
   * when the first has lost members), a little planning talk with allies only, no confrontation, exposure or accusation unless provoked (the sitting HOH put the player on the block:
   * one confrontation with them, once a season), and deals only when on the block (one vote deal a week, with a friend who votes). Replaces the talk rotation; the decisions stay the caller's.
   */
  solid?: boolean;
  /** ORW-810: called once with the live session BEFORE the character is created: the place for a switch read at createCharacter (the premiere entrances). */
  beforeCreate?: (sess: any) => void;
  /** ORW-741: called once when the season ends (finished, capped or watched), with the live session: the place to read a post-season view, or flip a read-only feature and read it again. */
  after?: (ctx: { sess: any; engine: any; call: Call }) => void | Promise<void>;
  /** ORW-741: called after every message with the live session (engine-side, in-process) and the player-channel caller; returning true ends the season early. The real-path tests use it to stop at the first moment the feature under test has fired: nothing is hand-set, the season is played. */
  watch?: (ctx: { sess: any; engine: any; call: Call; msg: number }) => boolean | Promise<boolean>;
  /** ORW-1196: keep the narrator-view hash (TraceRow.nv; default on). A run that never compares on it (a restart check) can switch it off: hashing every tool result costs time. */
  narratorView?: boolean;
  /** compare against this trace as the run goes and STOP at the first difference (the ablation's early exit). */
  against?: readonly TraceRow[];
}

export interface FaultSeen { kind: string; detail: string; firstAt: number; count: number }
export interface SeasonRecord {
  seed: number;
  finished: boolean;
  messages: number;
  advances: number;
  week: number;
  /** why the run stopped early, when it did: "stalled" (no progress for a long time), "cap" (message cap, no crown), "diverged" (against a trace) */
  stopped: "finished" | "cap" | "stalled" | "diverged" | "watched";
  /** ORW-777: when the run stopped as "stalled", the stage it was stuck at (week, phase, day, pending kind and why: the advance refused, or no day change). Counts and kinds only. */
  stalledAt?: string;
  divergedAt?: number;
  eventTypes: Record<string, number>;
  /** ORW-1611 review: the events the season recorded (the total; `eventTypes` also carries marker rows such as feud-recur, which are not extra events). Absent in an older record. */
  eventCount?: number;
  houseLifeActions: Record<string, number>;
  eventFields: Record<string, number>;
  /** state keys (live.<key> / top-level <key>) that were non-empty at any sample */
  stateKeysPopulated: string[];
  stateKeysSeen: string[];
  pendingKinds: Record<string, number>;
  /** the most times one decision was re-raised after being answered, by kind */
  pendingRepeats: Record<string, number>;
  faults: FaultSeen[];
  /** exceptions out of the load-bearing tools (advanceGame / noteMessage / submitDecision / turnIn ...): tool + class + scrubbed head */
  crashes: Array<{ tool: string; at: number; what: string; count: number }>;
  /** social actions the engine refused (a legal refusal, not a crash), by tool */
  refused: Record<string, number>;
  /** social actions the engine took in (no exception) but that did nothing: a success flag of false (landed / accepted / disclosed ...) */
  noEffect: Record<string, number>;
  /** social actions the script tried, by tool */
  tried: Record<string, number>;
  /** ORW-1633 (`measureMore` only): how many (HOH or voter, nominee) pairs in the season share a pre-show tie; the ablation seed `+tie` replays the season with the most */
  tieTouches?: number;
  /** ORW-1633 (`measureMore` only): how many talks the player walked in on, on the late nights */
  walkIns?: number;
  /**
   * ORW-1633 slice 3 (`measureMore` only): how many times the season took each measuring step (see MEASURE_STEPS), so the report can say, for a flag that stayed ZERO, whether the script reached
   * its moment at all (the step never ran) or reached it and the flag still changed nothing. Counts only; recording them changes no game.
   */
  steps?: Record<string, number>;
  /** ORW-991 (leftover of ORW-749): each deal the player pitched, by the houseguest's announced consent stance just before the pitch (the narrator's `dealConsent` tell) and the outcome: `<stance>><accepted|refused>`. A pitch accepted against "will-decline" contradicts what the narrator was told (target 0). */
  dealStances?: Record<string, number>;
  /** the game week the player left the game (evicted), when they did: a season where the player goes early exercises the late game only as a spectator */
  playerOutWeek?: number;
  /** ORW-1575: this season was played by the social player (`PlayOpts.active`) */
  active?: boolean;
  /** ORW-1596: this season was played by the solid social player (`PlayOpts.solid`) */
  solid?: boolean;
  /** ORW-741: generic footprints of what the season reached (counts), derived from the saved state and the post-season views, not from a list of features: see `milestonesOf`. */
  milestones: Record<string, number>;
  scenes: MixScene[];
  trace: TraceRow[];
}

const hash = (s: string): string => createHash("sha1").update(s).digest("hex").slice(0, 12);

/** The keys named here are dropped before a state digest or event hash: values that differ between two identical runs for a reason that is not a game difference. Listed in every report. */
export const MASKS: ReadonlyArray<{ key: string; why: string }> = [
  { key: "ts", why: "an event's logical-clock stamp (a restart re-seeds the play clock; the order of events is compared, not their stamps)" },
  { key: "savedAt", why: "a save's own write stamp" },
];
const MASKED = new Set(MASKS.map((m) => m.key));
// Canonical form: object keys sorted, so a state that was saved and loaded (keys re-inserted in file order) compares equal to the same state that never was (ORW-730).
const stable = (v: unknown): string => JSON.stringify(v, (k, x) => (MASKED.has(k) ? undefined : x && typeof x === "object" && !Array.isArray(x) ? Object.fromEntries(Object.entries(x).sort(([a], [b]) => (a < b ? -1 : a > b ? 1 : 0))) : x));

const mulberry = (a: number) => () => { a |= 0; a = (a + 0x6d2b79f5) | 0; let t = Math.imul(a ^ (a >>> 15), 1 | a); t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t; return ((t ^ (t >>> 14)) >>> 0) / 4294967296; };
const nonEmpty = (v: unknown): boolean => v !== null && v !== undefined && v !== false && v !== 0 && v !== "" && !(Array.isArray(v) && v.length === 0) && !(typeof v === "object" && !Array.isArray(v) && Object.keys(v as object).length === 0);

/** Scrub an error head so a report never carries a name or an id: ids become npc:N, two capitalised words become <name>. */
export function scrub(s: string): string {
  return s.replace(/npc:\d+/g, "npc:N").replace(/\b[A-Z][a-z]+ [A-Z][a-z]+\b/g, "<name>").replace(/\d{3,}/g, "N").slice(0, 80);
}

/**
 * ORW-741: the milestone footprints, all DERIVED (no list of feature names): (1) every saved-state key under `live` that is a list or a map: its size, `state.<key>`; (2) every `kind` / `shape` / `action` string
 * in the post-season views (the story, the edit's moments, the reunion): `view.<head>.<field>:<value>`, one count per occurrence; (3) the pathway family of every fact the player holds
 * (`pathway.<word before the first colon or dash>`). Counts and kinds only: no name, no content and no id is ever copied.
 */
export function milestonesOf(live: Record<string, unknown>, retro: unknown, knowledge: ReadonlyArray<{ pathway?: unknown }>): Record<string, number> {
  const out: Record<string, number> = {};
  const bump = (k: string, n = 1): void => { out[k] = (out[k] ?? 0) + n; };
  for (const [k, v] of Object.entries(live)) {
    if (Array.isArray(v) && v.length) bump(`state.${k}`, v.length);
    else if (v && typeof v === "object" && !Array.isArray(v) && Object.keys(v as object).length) bump(`state.${k}`, Object.keys(v as object).length);
  }
  const FIELDS = new Set(["kind", "shape", "action"]);
  const walk = (v: unknown, head: string, depth: number): void => {
    if (depth > 6 || v === null || typeof v !== "object") return;
    if (Array.isArray(v)) { for (const x of v) walk(x, head, depth + 1); return; }
    for (const [f, x] of Object.entries(v as Record<string, unknown>)) {
      if (FIELDS.has(f) && typeof x === "string" && /^[a-z][a-z0-9-]{0,30}$/.test(x)) bump(`view.${head}.${f}:${x}`);
      else walk(x, head, depth + 1);
    }
  };
  if (retro && typeof retro === "object") for (const [h, v] of Object.entries(retro as Record<string, unknown>)) walk(v, h, 0);
  for (const f of knowledge) { const w = typeof f.pathway === "string" ? /^[a-z]+/.exec(f.pathway)?.[0] : undefined; if (w) bump(`pathway.${w}`); }
  return out;
}

/** ORW-777: how many advances in a row the engine may refuse, and how many messages the game may sit on one (week, phase, day, pending) stage, before the season is called stalled. */
export const STALL_REFUSED_ADVANCES = 40;
export const STALL_SAME_STAGE_MESSAGES = 3000;
/**
 * ORW-777: the season's progress watchdog. It watches the STAGE (week, phase, day, pending kind), never the event count: a stuck game keeps recording talk, so a counter that moves with every message (the old
 * test) never fires. It also fires fast when the engine refuses the advance again and again (a refused turn never moves the game). `note` returns the named stage when the season is stalled, else null.
 */
export class StallWatch {
  private stage = ""; private since = 0; private refused = 0;
  note(msg: number, s: { week?: number; phase?: string; day?: number; pending?: string | null }, advance: "ok" | "refused" | "none"): string | null {
    const stage = `week ${s.week ?? "?"}, phase ${s.phase ?? "?"}, day ${s.day ?? "?"}, pending ${s.pending ?? "none"}`;
    if (stage !== this.stage) { this.stage = stage; this.since = msg; }
    if (advance === "refused") this.refused++; else if (advance === "ok") this.refused = 0;
    if (this.refused >= STALL_REFUSED_ADVANCES) return `${stage}: the engine refused the last ${this.refused} advances`;
    if (msg - this.since > STALL_SAME_STAGE_MESSAGES) return `${stage}: no change of stage for ${msg - this.since} messages`;
    return null;
  }
}

const SCENES = ["bonding", "strategy", "gossip", "conflict", "alliance"] as const;
const DEALS = ["safety", "final-two", "vote"] as const;
/** ORW-1099: every deal kind a player can ask for (the nine single promises and the two-part package). The surviving player asks each once a season, from the hostile weeks on, so the nightly report can say whether each one works. */
export const ALL_DEAL_KINDS = ["safety", "vote", "final-two", "target-other", "comp-throw", "veto-save", "protect-third", "conditional", "information", "package"] as const;
/** ORW-1099: how many times a kind is tried before the player gives up on it for the season (a deal can be illegal at the moment it is asked: no vote to give, the same deal already live). */
const DEAL_TRIES = 3;
/** ORW-778: the game week from which the scripted player plays its hostile and risky moves (fights, accusations, exposing, confronting, and making deals: a houseguest may take a deal with a plan to break it, and the first scripted seasons showed a player with many deals flipped on by most of the house). Before it the player is a pleasant floater building a base. */
export const HOSTILE_FROM_WEEK = 9;
/** ORW-1596: how many houseguests the solid social player keeps close (the Coordinator's 3-4). */
export const SOLID_CLOSE = 4;
/** ORW-1563: the week the probe moves start, and the moves, one per eligible talk turn in this order: deals pitched with a third houseguest in the room, two accusations, two public claims (the second one carries the repetition cost). */
export const PROBE_FROM_WEEK = 2;
export const LEVER_PROBES = ["makeDeal", "makeDeal", "makeDeal", "accuseTie", "accuseTie", "exposeSecret", "exposeSecret"] as const;

/** ORW-1575: the nightly report's extra seeds, played by the social player (`active`) because that player reached the end in them. A game change can move them; the report's weeks-with-the-player line shows it. */
export const ACTIVE_SEEDS: readonly number[] = [12, 30];

/** ORW-1603 (`measureMore`): how often (per talk turn) the player asks someone for a private word, and how many of the next talk turns it keeps talking to them there (a break-in needs the word to last). Its own stream. */
export const PRIVATE_WORD_CHANCE = 0.06;
export const PRIVATE_WORD_TURNS = 6;
/** ORW-1569: how often (per talk turn) a roaming player goes next door. */
export const ROAM_CHANCE = 0.15;
/** ORW-1633 (`measureMore`): every Nth talk turn reads what the narrator is handed; every Mth asks the house where someone out of view is. */
export const NARRATOR_READ_EVERY = 24;
export const SEARCH_EVERY = 16;
/** ORW-1633: the Day-1 social time after the toast (until the HOH competition), played open-ended (no stated wait) within the first this-many messages, so an approach after the toast can come. */
export const OPEN_MORNING_MESSAGES = 240;
/** ORW-1633: how many times a season the measuring player makes each rare move (going back to bed, a misfired confrontation) and walks in on the late house */
export const MEASURE_TRIES = 1;
export const WALK_TRIES = 4;
/** ORW-1633: nights a season the measuring player stays up late, and the hang-outs it spends up each time */
export const LATE_NIGHTS = 3;
/** ORW-1638: lies told to the player that the measuring player asks the liar about ("who told you that?"), a season */
export const SOURCE_ASKS = 3;
/** ORW-1685: "who told you that?" asks a season of a houseguest who used the player's own words back (ORW-52), one step of the chain each, so the report can count the chain walked and the lies told (echoLies) */
export const ECHO_ASKS = 3;
export const LATE_NIGHT_BEATS = 12;
/** ORW-1633 slice 3: the measuring steps a season counts (SeasonRecord.steps). Each is the moment one or more flags act on; the report maps the flags to them. */
export const MEASURE_STEPS = ["casting-interview", "narrator-read", "post-crown-read", "whereabouts-search", "open-morning", "assurance-heard", "heard-about-me", "doze", "walk-in", "walk-in-group", "drifted-confront", "liar-ask", "tie-touch", "couch", "private-word", "confide-sentence", "echo-ask"] as const;
export type MeasureStep = (typeof MEASURE_STEPS)[number];

/**
 * The marker rows of the event-kind table: kinds the engine marks on an event (or counts in its own state) that are not event types of their own, so they add a row and never an event.
 * ORW-1611 (ORW-48): `feud-recur` / `feud-blowup`, a chore feud back on its sore point and its boiling-over. ORW-821: `night-wind-down`, a spent houseguest's easy night; `fight-to-bed`
 * (a night fight moved that houseguest's bedtime an hour) and `fight-to-bed-capped` (they were already pulled tonight, so the one-hour cap held), counted apart from the social-fatigue switch.
 * ORW-1603: `talk-break-in` (a houseguest broke in on a private word), `talk-pull-away` (the pair then left together) and `talk-pull-stayed` (the partner stayed, the asker's read cooled).
 * ORW-52 slice 2: `phrase-echo`, a second-hand holder picked the player's own words to use back (one per holder and fact, from the saved list).
 * ORW-1685 (ORW-1664 leftovers): `echo-lie`, the times a cunning holder asked "who told you that?" about the player's own words named someone outside the chain (the engine's echoLies, never shown).
 * Its sibling `echo-walk` (the steps walked back along a chain) is counted by the measuring player at the ask, not here: a later echo of the same fact starts its chain over.
 * ORW-1780: `cold-welcome`, the directed warm-scene folds a holder's fresh grievance cooled, and `cold-welcome-player`, those toward the player (the engine's own tally).
 */
export function markerRows(evs: ReadonlyArray<{ feud?: string; windDown?: true }>, live: unknown): Record<string, number> {
  const rows: Record<string, number> = {};
  const add = (k: string, n = 1): void => { if (n > 0) rows[k] = (rows[k] ?? 0) + n; };
  for (const e of evs) {
    if (e.feud) add(`feud-${e.feud}`);
    if (e.windDown) add("night-wind-down");
  }
  const ftb = (live as { fightToBed?: { pulled: number; capped: number } } | undefined)?.fightToBed;
  add("fight-to-bed", ftb?.pulled ?? 0);
  add("fight-to-bed-capped", ftb?.capped ?? 0);
  const tb = (live as { talkBreaks?: { brokeIn: number; pulledAway: number; pullStayed: number } } | undefined)?.talkBreaks;
  add("talk-break-in", tb?.brokeIn ?? 0);
  add("talk-pull-away", tb?.pulledAway ?? 0);
  add("talk-pull-stayed", tb?.pullStayed ?? 0);
  const hh = (live as { heardHunches?: { made: number; used: number } } | undefined)?.heardHunches;
  add("overheard-hunch", hh?.made ?? 0); // ORW-1656: overheard facts a houseguest holds with a heardAbout tag
  add("overheard-hunch-used", hh?.used ?? 0); // ORW-1656: secret breaks whose subject that tag named
  // ORW-1611: feud formation and where each subject came from; counts only, never the pair key or the subject text.
  // `feud-formed` = records in choreFeuds (a record can exist before its first counted quarrel, so it is the same measure as the older state.choreFeuds row);
  // an older save has no `startedWith`/`fromHistory`, so its feuds count as routine and never as re-aimed.
  const feuds = Object.values((live as { choreFeuds?: Record<string, { fromHistory?: true; startedWith?: string }> } | undefined)?.choreFeuds ?? {});
  const fromClash = feuds.filter((f) => f.fromHistory).length;
  add("feud-formed", feuds.length);
  add("feud-from-clash", fromClash);
  add("feud-from-routine", feuds.length - fromClash);
  add("feud-reaimed", feuds.filter((f) => f.startedWith).length);
  add("phrase-echo", (live as { phraseEchoed?: string[] } | undefined)?.phraseEchoed?.length ?? 0);
  add("echo-lie", (live as { echoLies?: unknown[] } | undefined)?.echoLies?.length ?? 0);
  const cw = (live as { coldWelcome?: { scenes: number; toPlayer: number } } | undefined)?.coldWelcome;
  add("cold-welcome", cw?.scenes ?? 0); // ORW-1780: warm-scene folds a fresh grievance cooled
  add("cold-welcome-player", cw?.toPlayer ?? 0); // ORW-1780: of those, toward the player
  return rows;
}

export async function playSeason(opts: PlayOpts): Promise<SeasonRecord> {
  const { seed } = opts;
  const maxMessages = opts.maxMessages ?? 40000, advEvery = opts.advanceEvery ?? 6, talkEvery = opts.talkEvery ?? 2, sampleEvery = opts.sampleEvery ?? 25;
  const user = opts.user ?? `wf-${seed}`;
  const rnd = mulberry(seed * 7919 + 13);
  const wordRoll = mulberry(seed * 4001 + 53); // ORW-1603: its own stream; drawn only by a measuring run, so every other run draws what it did before
  let word: { npc: string; left: number } | null = null;
  let confided = false; // ORW-1664: the one fixed sentence the measuring player confides early in week 1
  const roam = mulberry(seed * 6007 + 29); // ORW-1569: its own stream, so a run without roaming draws exactly what it did before
  // the production clock (a fixed-epoch logical play-clock) in BOTH the in-memory and the durable run, so the only difference a comparison can see is the save and the restart
  const mk = (): Runtime => composeRuntime(opts.saveDir ? { saveStore: new FileSaveStore(opts.saveDir), seed } : { seed });
  let rt = mk();
  let narratorView = "-"; // ORW-1196: the running hash of the player-channel results (see TraceRow.nv)
  const trackView = opts.narratorView !== false;
  const bind = (): { call: Call; admin: Call } => ({
    call: async (n, a) => { const r = await (rt.registry.resolver()("player", user).callTool(n, a) as Promise<any>); if (trackView) narratorView = hash(`${narratorView}|${n}|${stable(r)}`); return r; },
    admin: (n, a) => rt.registry.resolver()("admin", user).callTool(n, a) as Promise<any>,
  });
  let { call, admin } = bind();
  const rec: SeasonRecord = { seed, finished: false, messages: 0, advances: 0, week: 1, stopped: "cap", eventTypes: {}, houseLifeActions: {}, eventFields: {}, stateKeysPopulated: [], stateKeysSeen: [], pendingKinds: {}, pendingRepeats: {}, faults: [], crashes: [], refused: {}, noEffect: {}, tried: {}, scenes: [], milestones: {}, trace: [], ...(opts.active === true ? { active: true } : {}), ...(opts.solid === true ? { solid: true } : {}) };
  const populated = new Set<string>(), seen = new Set<string>();
  const crash = (tool: string, at: number, e: unknown): void => {
    const what = scrub(`${(e as Error)?.name ?? "Error"}: ${(e as Error)?.message ?? String(e)}`);
    const hit = rec.crashes.find((c) => c.tool === tool && c.what === what);
    if (hit) hit.count++; else rec.crashes.push({ tool, at, what, count: 1 });
  };
  /** a load-bearing call: an exception here is a finding. */
  const must = async (tool: string, args: Record<string, unknown>, at: number): Promise<any> => { try { return await call(tool, args); } catch (e) { crash(tool, at, e); return null; } };
  /** a social action: the engine may legally refuse it. */
  const social = async (tool: string, args: Record<string, unknown>): Promise<any> => {
    rec.tried[tool] = (rec.tried[tool] ?? 0) + 1;
    try {
      const r = await call(tool, args);
      if (r === null || r === undefined || typeof r.refused === "string") rec.refused[tool] = (rec.refused[tool] ?? 0) + 1;
      else if (r && typeof r === "object" && ["landed", "accepted", "disclosed", "ok", "recorded", "applied"].some((k) => r[k] === false)) rec.noEffect[tool] = (rec.noEffect[tool] ?? 0) + 1;
      return r;
    } catch { rec.refused[tool] = (rec.refused[tool] ?? 0) + 1; return null; }
  };
  /** ORW-991: a deal the player pitches, noted against the houseguest's announced consent stance (a pure engine read, no side effect) just before it. */
  const pitchDeal = async (req: Record<string, unknown>): Promise<any> => {
    const stance: string = (typeof req.with === "string" ? sess().dealConsentStanceFor?.(req.with) : undefined) ?? "none";
    const d = await social("makeDeal", req);
    const key = `${stance}>${d && !d.refused ? "accepted" : "refused"}`;
    rec.dealStances = rec.dealStances ?? {};
    rec.dealStances[key] = (rec.dealStances[key] ?? 0) + 1;
    return d;
  };
  /** a read: not counted as something the player tried. */
  const read = async (tool: string, args: Record<string, unknown>): Promise<any> => { try { return await call(tool, args); } catch { return null; } };

  const sess = (): any => rt.registry.sandboxFor(user).session;
  const events = (): ReadonlyArray<any> => rt.registry.sandboxFor(user).engine.events.queryAll();
  const eventHash = (e: any): string => (e ? hash(stable({ t: e.type, i: e.initiator, w: e.witnessSet, h: e.hidden, c: e.content, a: e.houseLife?.action })) : "-");

  opts.beforeCreate?.(sess());
  // ORW-1633: the casting interview's first answers and the pre-game view, as the front end reads them, so what the interview asks next is compared (CASTING_PRONOUN_ASK)
  const step = (k: MeasureStep, n = 1): void => { if (opts.measureMore !== true) return; rec.steps = rec.steps ?? {}; rec.steps[k] = (rec.steps[k] ?? 0) + n; };
  if (opts.measureMore === true) { await must("updateCasting", { castPhoto: "skipped", playerName: "The Player" }, -1); await must("getGameState", {}, -1); step("casting-interview"); }
  await must("createCharacter", { playerName: "The Player", seed, archetype: "floater" }, -1);
  opts.setup?.(sess());
  let msg = 0, nonce = 0, stampedUpTo = 0, week = 1, finished = false, restarted = false;
  const stallWatch = new StallWatch();
  let advanceOutcome: "ok" | "refused" | "none" = "none";
  let lastPendingKey = "", repeats = 0;
  const stamp: Array<{ msg: number; week: number; out: boolean }> = [];
  const factIds: string[] = [];
  /** ORW-1099 (surviving player only): the facts the player really holds about a houseguest (never a Diary Room note, which the engine refuses to wield), for the secret levers. */
  const facts: Array<{ id: string; subject: string }> = [];
  const spentFacts = new Set<string>(); const tradedTo = new Set<string>();
  const dealTries = new Map<string, number>(); const dealMade = new Set<string>();
  let allianceId: string | undefined;
  const probes: Array<(typeof LEVER_PROBES)[number]> = opts.probeLevers === true ? [...LEVER_PROBES] : [];

  let toldAboutMe = false, dozes = 0, walks = 0, confronts = 0;
  let lateNights = 0;
  const holdsHoh = (): boolean => { const h = sess().live?.ceremony?.hoh ?? sess().getGameState().ceremony?.hoh; return (typeof h === "string" ? h : h?.id) === "player"; };
  const pass = async (tag: string): Promise<void> => { // the held night, played the way a person plays it: hang out through the day, turn in at night
    for (let k = 0; k < 60; k++) {
      const st = await must("gameStatus", {}, msg);
      const tod = st?.timeOfDay;
      if (tod === "evening" || tod === "night" || tod === "late-night") {
        // ORW-1633 (`measureMore`): a few nights a season the player stays up with the night owls instead of turning in at dusk, so the late house is played (night talks, walk-ins).
        // Only in a week the player is HOH: they cannot play the next HOH competition, so the hidden rest cost of a late night does not decide whether they last (it cut a season from week 9 to week 2)
        if (opts.measureMore === true && lateNights < LATE_NIGHTS && k === 0 && holdsHoh()) {
          lateNights++;
          for (let b = 0; b < LATE_NIGHT_BEATS && ["evening", "night", "late-night"].includes((await must("gameStatus", {}, msg))?.timeOfDay); b++) {
            if (walks < WALK_TRIES && await walkIn()) continue;
            await must("hangOut", { maxBeats: 2 }, msg);
          }
        }
        const t = await must("turnIn", {}, msg);
        if (!t?.held) return;
        for (let q = 0; q < Math.max(1, Math.ceil((t.held.minutesUntil ?? 5) / 5)); q++) await must("noteMessage", { messageId: `${tag}-${k}-${q}-${nonce++}` }, msg);
      } else {
        const gs = await must("getGameState", {}, msg);
        if (gs?.daySchedule?.due) return;
        await must("hangOut", { untilBandEnd: true }, msg);
        const r = await must("advanceGame", {}, msg);
        if (r && !r.held) { await answer(r); return; }
      }
    }
    await must("turnIn", {}, msg);
  };

  const answer = async (r: any): Promise<void> => {
    const p = r?.pending as PendingDecision | null | undefined;
    if (!p) { lastPendingKey = ""; repeats = 0; return; }
    rec.pendingKinds[p.kind] = (rec.pendingKinds[p.kind] ?? 0) + 1;
    // ORW-1562: every watch step of a staged ceremony is its own `ceremony-step` card, so the step is part of what makes it "the same card again".
    const c = (p.kind as string) === "ceremony-step" ? sess().live?.ceremony : undefined;
    const key = `${p.kind}|${r.status?.week ?? ""}|${(p.options ?? []).map((o) => o.id).join(",")}${c ? `|${c.kind}:${c.at}` : ""}`;
    if (key === lastPendingKey) { repeats++; rec.pendingRepeats[p.kind] = Math.max(rec.pendingRepeats[p.kind] ?? 0, repeats); } else { lastPendingKey = key; repeats = 0; }
    if ((p.kind as string) === "ceremony-step") { await must("advanceGame", {}, msg); return; }
    if ((p.kind as string) === "spectator-choice") step("couch"); // a player out before the jury watches from the couch (autoResolve answers "watch"; COUCH_WATCH)
    const veto = p.kind === "veto-decision" || rnd() < 0.4 ? "always-use-veto" : "never-use-veto"; // a player on the block (or holding the veto) uses it // a varied player: sometimes uses the veto
    try { await call("submitDecision", opts.decide?.(p, sess()) ?? survivalChoice(p) ?? autoResolve(p, veto)); } catch (e) { crash("submitDecision", msg, e); await must("advanceGame", {}, msg); }
  };

  /** ORW-778: the houseguests the player stands with (any alliance they are in), refreshed whenever the player reads the board. */
  let allies = new Set<string>();
  const joinTried = new Set<string>(); // a pitch is answered once
  const dealtWith = new Set<string>(); // anyone the player holds a deal with: a vote against them breaks it, so the vote goes elsewhere
  const notAllies = (opts: ReadonlyArray<{ id: string }>): string[] => { const free = opts.filter((o) => !allies.has(o.id) && !dealtWith.has(o.id)).map((o) => o.id); return free.length ? free : opts.map((o) => o.id); };
  /**
   * ORW-778: a player who wants to stay answers the board the way a person does: a nomination goes on someone outside the player's alliances, a vote goes against someone outside them, and a player on the block
   * uses the veto on THEMSELF (the old script saved whoever was listed first, which was often the other nominee). Null leaves every other decision to the shared harness.
   */
  const survivalChoice = (p: PendingDecision): Record<string, unknown> | null => {
    if (opts.survive !== true) return null;
    const choices = (p.options ?? []) as Array<{ id: string }>;
    if (p.kind === "veto-decision" && choices.some((o) => o.id === "player")) return { kind: "veto-decision", use: true, save: "player" };
    if (p.kind === "nominations" && choices.length >= 2) { const pick = notAllies(choices).slice(0, 2); if (pick.length === 2) return { kind: "nominations", choice: pick }; }
    if ((p.kind === "eviction-vote" || p.kind === "tie-break") && choices.length >= 1) return { kind: p.kind, vote: notAllies(choices)[0] };
    if (p.kind === "replacement" && choices.length >= 1) return { kind: "replacement", replacement: notAllies(choices)[0] };
    return null;
  };
  /**
   * ORW-778: the play-to-stay moves, all through the player channel a person has: take the offers made to them (a deal, an alliance pitch), make the case to the sitting HOH in the short window before nominations
   * (a private word, a strategy talk, a safety deal), and when on the block lobby the veto holder, then the HOH, then the voters (a vote deal, a favour called in). Returns true when it used the turn.
   */
  const survive = async (t: number, present: readonly string[]): Promise<boolean> => {
    const st = await read("gameStatus", {});
    if (!st) return false;
    const mine = new Set<string>();
    for (const a of (st.alliances ?? []) as Array<{ members?: Array<{ id: string }> }>) for (const m of a.members ?? []) if (m.id !== "player") mine.add(m.id);
    allies = mine;
    if (st.openDealOffer) await social("submitDecision", { kind: "deal-offer", vote: "accept" });
    // ORW-1596: the solid player keeps to one or two lasting alliances, so it stops joining once it holds two
    const joinOk = opts.solid !== true || ((st.alliances ?? []) as unknown[]).length < 2;
    for (const a of (st.alliancePitches ?? []) as Array<{ id: string }>) if (joinOk && !joinTried.has(a.id)) { joinTried.add(a.id); await social("joinAlliance", { allianceId: a.id }); break; }
    const hoh: string | undefined = st.hoh?.id, noms: string[] = (st.nominees ?? []).map((n: { id: string }) => n.id), vetoHolder: string | undefined = st.veto?.holder?.id ?? (typeof st.veto?.holder === "string" ? st.veto.holder : undefined);
    const lobby = async (npcId: string, deal: (typeof DEALS)[number] | null): Promise<void> => {
      if (!present.includes(npcId)) await social("askToTalkAlone", { npcId });
      await social("recordInteraction", { initiator: "player", witnessSet: ["player", npcId], content: "I make my case for staying and ask what they need from me", kind: "strategy" });
      // ORW-1596: the solid player pitches at most one deal a week (deals only when needed); the others keep pitching on every lobby from the late game
      if (deal && week >= HOSTILE_FROM_WEEK && !(opts.solid === true && solidDealWeeks.has(week))) { if (opts.solid === true) solidDealWeeks.add(week); const d = await pitchDeal({ with: npcId, kind: deal, terms: "keep me off the block" }); if (d && !d.refused) dealtWith.add(npcId); }
    };
    if (hoh && hoh !== "player" && noms.length === 0) { await lobby(hoh, t % 3 === 0 ? "safety" : null); return true; } // the window before nominations is short: every talk goes to the HOH
    if (noms.includes("player")) {
      const voters = present.filter((id) => id !== "player" && !noms.includes(id) && id !== hoh);
      const target = t % 4 === 0 && vetoHolder && vetoHolder !== "player" ? vetoHolder : t % 4 === 1 && hoh && hoh !== "player" ? hoh : voters[t % Math.max(1, voters.length)];
      if (!target) return false;
      await lobby(target, "vote");
      if (t % 3 === 2) await social("callInFavor", { npcId: target });
      return true;
    }
    // off the block but not safe: the veto holder may name a replacement and the HOH decides who is next, so every other talk keeps the sitting power on side
    const power = [vetoHolder, hoh].filter((id): id is string => !!id && id !== "player" && !noms.includes(id));
    if (hoh !== "player" && power.length && t % 2 === 0) { await lobby(power[(t >> 1) % power.length]!, t % 6 === 0 ? "safety" : null); return true; }
    return false;
  };

  /** ORW-1099: a held fact whose subject is still in the house, for each secret lever (the surviving player only). */
  const outNow = (): Set<string> => new Set<string>((sess().live?.evictionOrder ?? []) as string[]);
  const usable = (): Array<{ id: string; subject: string }> => { const out = outNow(); return facts.filter((x) => !out.has(x.subject)); };
  /** a trade needs a secret about a third party the recipient has not been given yet */
  const tradeFact = (recipient: string): string | undefined => usable().find((x) => x.subject !== recipient && !spentFacts.has(x.id) && !tradedTo.has(`${x.id}|${recipient}`))?.id;
  /** the NPC confronted is the subject of the fact when the player holds one about them, else any fact still about someone in the house */
  const confrontFact = (npc: string): string | undefined => { const u = usable(); return (u.find((x) => x.subject === npc) ?? u[0])?.id; };
  const exposeFact = (): string | undefined => usable().find((x) => !spentFacts.has(x.id))?.id;
  /** ORW-1099: ask the next deal kind not yet made this season (each kind is tried up to DEAL_TRIES times). True when the turn was used. */
  const askNextDealKind = async (npc: string, other: string): Promise<boolean> => {
    // the kind tried least so far goes next, so a kind the houseguests keep refusing cannot starve the others of turns
    const kind = ALL_DEAL_KINDS.filter((k) => !dealMade.has(k) && (dealTries.get(k) ?? 0) < DEAL_TRIES && !(k === "protect-third" && other === npc)).sort((a, b) => (dealTries.get(a) ?? 0) - (dealTries.get(b) ?? 0))[0];
    if (!kind) return false;
    dealTries.set(kind, (dealTries.get(kind) ?? 0) + 1);
    const req: Record<string, unknown> = { with: npc, kind, terms: "let's look after each other" };
    if (kind === "protect-third") req["third"] = other;
    if (kind === "comp-throw" || kind === "veto-save") req["direction"] = "ask";
    if (kind === "package") req["parts"] = [{ kind: "safety" }, { kind: "information" }];
    rec.tried[`deal:${kind}`] = (rec.tried[`deal:${kind}`] ?? 0) + 1;
    const d = await pitchDeal(req);
    if (d && !d.refused) { dealtWith.add(npc); dealMade.add(kind); } else rec.refused[`deal:${kind}`] = (rec.refused[`deal:${kind}`] ?? 0) + 1;
    return true;
  };

  /** ORW-1575: the houseguests the social player keeps close (the first five met who are still in the house). */
  let close: string[] = [];
  /** ORW-1596: the solid player's own state: alliances it formed, the weeks it pitched a vote deal, whether its one provoked confrontation is spent. */
  let solidAlliances = 0, solidAllianceMembers: string[] = [], solidProvoked = false;
  const solidDealWeeks = new Set<number>();
  const solidChat = async (t: number, present: readonly string[]): Promise<void> => {
    const out = outNow();
    close = close.filter((id) => !out.has(id));
    for (const id of present) if (close.length < SOLID_CLOSE && !close.includes(id)) close.push(id);
    const near = close.filter((id) => present.includes(id));
    const st = sess().live, noms: string[] = (st?.nominees ?? []) as string[], hoh: string | undefined = st?.hoh;
    // provoked: the sitting HOH put the player on the block. One confrontation with them, once a season, with a fact the player really holds about them
    if (!solidProvoked && hoh && hoh !== "player" && noms.includes("player") && present.includes(hoh)) {
      const f = usable().find((x) => x.subject === hoh)?.id;
      if (f) { solidProvoked = true; await social("confront", { npcId: hoh, factId: f }); return; }
    }
    // deals only when needed: on the block, one vote deal a week with a friend who votes
    if (noms.includes("player") && !solidDealWeeks.has(week)) {
      const voter = near.find((id) => id !== hoh && !noms.includes(id));
      if (voter) { solidDealWeeks.add(week); const d = await pitchDeal({ with: voter, kind: "vote", terms: "keep me in this week" }); if (d && !d.refused) dealtWith.add(voter); return; }
    }
    // one lasting alliance of its own (a second only when the first has lost members), with two of the houseguests it is close to
    const lost = solidAllianceMembers.some((id) => out.has(id));
    if (week >= 2 && near.length >= 2 && (solidAlliances === 0 || (solidAlliances === 1 && lost))) {
      const members = near.slice(0, 2), r = await social("formAlliance", { name: `Alliance ${t}`, members });
      if (r && r.refused !== true) { solidAlliances++; solidAllianceMembers = members; allianceId = r?.id ?? r?.allianceId ?? allianceId; return; }
    }
    if (t % 16 === 12) { await social("diaryRoom", { entry: "I think I am in a decent spot this week." }); return; }
    const npc = near.length ? near[t % near.length]! : present[t % present.length]!;
    const ally = allies.has(npc);
    if (ally && t % 6 === 1) { await social("recordInteraction", { initiator: "player", witnessSet: ["player", npc], content: "we plan the week together", kind: "strategy" }); return; }
    if (ally && t % 12 === 5) { await social("confide", { npcId: npc }); return; }
    await social("recordInteraction", { initiator: "player", witnessSet: ["player", npc], content: t % 3 === 0 ? "we trade stories about home" : "we talk about home and laugh for a while", kind: "bonding" });
  };
  const chat = async (t: number, present: readonly string[]): Promise<void> => {
    const out = outNow();
    close = close.filter((id) => !out.has(id));
    for (const id of present) if (close.length < 5 && !close.includes(id)) close.push(id);
    const near = close.filter((id) => present.includes(id));
    const npc = t % 3 !== 0 && near.length ? near[t % near.length]! : present[t % present.length]!;
    if (t % 16 === 12) { await social("diaryRoom", { entry: "I think I am in a decent spot this week." }); return; }
    await social("recordInteraction", { initiator: "player", witnessSet: ["player", npc], content: t % 4 === 1 ? "we plan the week together" : "we talk about home and laugh for a while", kind: t % 4 === 1 ? "strategy" : "bonding" });
  };

  /** ORW-1633: the scene's named witnesses: the player and `npc`, plus `other` on every second such turn when `measureMore` is on and two are here. */
  const listening = (npc: string, other: string, t: number): string[] => (opts.measureMore === true && other !== npc && (t >> 4) % 2 === 1 ? ["player", npc, other] : ["player", npc]);
  /** ORW-1633: the reads and moves `measureMore` adds to a talk turn. Reads go through `read` (traced in the narrator view, not counted as tried); moves through `social`. */
  /** ORW-1633: the player walks into the room where a late talk of the still-awake house just happened (a night-owl talk is walked in on only with WALKIN_GROUPS on; the harness reads the record to find it, a person would hear it). True when it moved. */
  const walkIn = async (): Promise<boolean> => {
    const s = sess();
    // ORW-1670: a player who has left the house cannot walk anywhere (`moveTo` throws) and each failed try burned one of WALK_TRIES: the tries wait for a player who is in
    if (s.presence?.get("player") === undefined || (s.live?.evictionOrder ?? []).includes("player")) return false;
    const mine = s.presence?.get("player"), awake = new Set<string>(s.awakeAmong(s.livingIds().filter((id: string) => id !== "player")));
    const evs = events(), recent = evs.slice(Math.max(0, evs.length - 40)).reverse();
    const catchable = (e: any, least: number): boolean => e.hidden && e.houseLife?.nightOwl === true && e.houseLife.place && e.houseLife.place !== mine
      && e.witnessSet.filter((x: string) => x !== "player").length >= least && e.witnessSet.every((x: string) => x === "player" || (awake.has(x) && s.presence?.get(x) === e.houseLife.place));
    // ORW-1670: a talk of THREE or more is looked for first: that is the only talk ORWELL_WALKIN_GROUPS changes (a pair is walked in on with it on or off), so a script that took only pairs measured nothing for the flag
    const talk = recent.find((e: any) => catchable(e, 3)) ?? recent.find((e: any) => catchable(e, 2));
    if (!talk) return false;
    walks++;
    const before = (s.walkInDone ?? []).length;
    await social("moveTo", { room: talk.houseLife.place });
    if ((sess().walkInDone ?? []).length > before) { rec.walkIns = (rec.walkIns ?? 0) + 1; step("walk-in"); if (talk.witnessSet.filter((x: string) => x !== "player").length >= 3) step("walk-in-group"); }
    return true;
  };
  const confronted = new Set<string>(), tieSeen = new Set<string>(), askedLiars = new Set<string>();
  const echoAsked = new Set<string>(); // ORW-1685: a holder's answer about one fact is fixed (seeded), so each holder is asked about it once
  let echoAsks = 0, echoWalked = 0; // ORW-1685: the walk is counted at the ask, since a later echo of the same fact starts its chain over (echoReveal back to 1)
  const measureTurn = async (t: number, present: readonly string[]): Promise<void> => {
    if (t % NARRATOR_READ_EVERY === 3) {
      step("narrator-read");
      await read("getMomentPrompt", {});
      if (present.length) await read("npcVoice", { id: present[t % present.length]! });
      await read("playerReceipts", {});
    }
    if (t % SEARCH_EVERY === 7) {
      const out = outNow(), here = new Set(present);
      const away = ((sess().house?.npcs ?? []) as Array<{ id: string }>).map((x) => x.id).filter((id) => !here.has(id) && !out.has(id));
      if (away.length) { step("whereabouts-search"); await social("whereabouts", { search: true, lookingFor: away[t % away.length]! }); }
    }
    // the Day-1 social time after the toast (MORNING_APPROACH): the premiere's entrances are over and the champagne circle released, and the first ceremony beat (the HOH competition) has not resolved.
    // The premiere plays on the Day-1 evening and the window runs into the next morning, so it is read from the engine's own gate, never the time of day (the first cut waited for a "morning" of day 1, which
    // never comes, so the step never ran)
    const pre = sess().live;
    if (msg < OPEN_MORNING_MESSAGES && pre && !firstCeremonyBeatResolved(pre) && (!pre.premiereEntrance || pre.premiereEntrance.stage === "done") && pre.champagneCircle !== "gathered" && t % 4 === 1) { step("open-morning"); await social("hangOut", {}); }
    // once a season (it turns the listeners on whoever the tale is about, so a repeated one would end the player's game early and cost the late weeks their coverage)
    const lv = sess().live;
    // a player up before the house goes back to bed until the wake-up call (DOZE_BACK_TO_BED); the engine refuses a morning bed outside that window.
    // Only in the player's HOH week or the late game: a doze early in the season cost the turns the player needs (two seasons out in week 2 instead of 10 and 11)
    if (dozes < MEASURE_TRIES && (holdsHoh() || week >= HOSTILE_FROM_WEEK) && lv?.timeOfDay === "morning" && lv.wakeHour !== undefined && typeof lv.nightDepth === "number" && lv.nightDepth >= 0 && lv.nightDepth < WAKE_HOUR && !lv.pending) { dozes++; step("doze"); await social("turnIn", {}); return; }
    if (walks < WALK_TRIES && (lv?.timeOfDay === "night" || lv?.timeOfDay === "late-night") && await walkIn()) return;
    // a told fact that drifted in the retelling, thrown at the houseguest it is about (GOSSIP_CONSEQUENCE: the confrontation misfires)
    if (confronts < MEASURE_TRIES && week >= HOSTILE_FROM_WEEK && present.length) { // late, like the other hostile moves: the misfire costs as much as a betrayal
      const out = outNow(), here = new Set(present);
      const f = (rt.registry.sandboxFor(user).engine.knowledge.knownTo("player") as any[]).find((x) => x.pathway !== "witnessed" && x.pathway !== "diary-room" && !confronted.has(x.factId ?? x.id) && isMateriallyDistorted(x) && (x.subject ? here.has(x.subject) && !out.has(x.subject) : true));
      if (f) { const id = f.factId ?? f.id; confronted.add(id); confronts++; step("drifted-confront"); await social("confront", { npcId: f.subject ?? present[0]!, factId: id }); return; }
    }
    // ORW-1638: a lie a houseguest told the player, and the liar is here: the player asks them "who told you that?" (COVER_SLIPS: the liar's cover may slip)
    if (askedLiars.size < SOURCE_ASKS && (holdsHoh() || week >= HOSTILE_FROM_WEEK) && present.length) { // the HOH week or the late game, like the other costly moves: a slip rattles the liar against the player
      const here = new Set(present);
      const lie = ((lv?.claims?.items ?? []) as any[]).slice().reverse().find((c) => c.listener === "player" && c.intent === "mislead" && c.isTrue === false && here.has(c.speaker) && !askedLiars.has(c.id));
      const name = lie ? ((sess().house?.npcs ?? []) as Array<{ id: string; name: string }>).find((n) => n.id === lie.speaker)?.name : undefined;
      if (lie && name) { askedLiars.add(lie.id); step("liar-ask"); await social("resolvePlayerMove", { text: `${name}, who told you that?`, source: { kind: "ask", who: [lie.speaker] } }); return; }
    }
    // ORW-1685: a houseguest used the player's own words back (ORW-52) and the one the chain has reached so far is here: the player asks them "who told you that?". A true name lets the named teller be
    // asked next, a cunning one may name someone else (echoLies). No hostile gate: the ask folds no read, it only walks the chain
    if (echoAsks < ECHO_ASKS && present.length) {
      const here = new Set(present), chains = lv?.echoChains as Record<string, string[]> | undefined;
      const at = Object.keys(chains ?? {}).sort().map((f) => ({ f, id: chains![f]![((lv?.echoReveal as Record<string, number> | undefined)?.[f] ?? 1) - 1] })).find((x) => x.id !== undefined && x.id !== "player" && here.has(x.id) && !echoAsked.has(`${x.id}|${x.f}`));
      const name = at ? ((sess().house?.npcs ?? []) as Array<{ id: string; name: string }>).find((n) => n.id === at.id)?.name : undefined;
      if (at && name) { echoAsked.add(`${at.id}|${at.f}`); echoAsks++; step("echo-ask"); const reveal = (): number => Object.values((sess().live?.echoReveal ?? {}) as Record<string, number>).reduce((n, r) => n + r, 0), before = reveal();
        await social("resolvePlayerMove", { text: `${name}, who told you that?`, source: { kind: "ask", who: [at.id] } });
        echoWalked += Math.max(0, reveal() - before); return; }
    }
    // who the HOH and the voters are tied to before the show, for the `+tie` ablation seed. TIE_BEHAVIOR moves a decision only through a PUSHING tie (family, rival, old friend: a nature with a non-zero
    // push in the tie table) between two houseguests: an NPC HOH and anyone they could nominate (counted once the HOH is crowned, before the shield or the push has picked the nominees), and an NPC voter and a nominee
    const c = lv?.ceremony ?? sess().getGameState().ceremony, noms: string[] = (c?.nominees ?? []).map((n: any) => (typeof n === "string" ? n : n?.id)).filter(Boolean);
    const hoh: string | undefined = typeof c?.hoh === "string" ? c.hoh : c?.hoh?.id;
    if (hoh && hoh !== "player") {
      const s = sess(), out = outNow();
      const pushes = (a: string, b: string, k: "nominationPush" | "votePush"): boolean => { try { const t = s.tieBetween(a, b); return !!t && (TIE_BEHAVIOR[t.nature as keyof typeof TIE_BEHAVIOR]?.[k] ?? 0) !== 0; } catch { return false; } };
      const living = (s.livingIds() as string[]).filter((id) => !out.has(id));
      let n = 0;
      if (!tieSeen.has(`${week}|${hoh}`)) { tieSeen.add(`${week}|${hoh}`); n += living.filter((id) => id !== hoh && id !== "player" && pushes(hoh, id, "nominationPush")).length; }
      const key = `${week}|${hoh}|${noms.join(",")}`;
      if (noms.length && !tieSeen.has(key)) { tieSeen.add(key); n += living.filter((id) => id !== hoh && id !== "player" && !noms.includes(id)).reduce((k, v) => k + noms.filter((m) => m !== "player" && pushes(v, m, "votePush")).length, 0); }
      if (n) { rec.tieTouches = (rec.tieTouches ?? 0) + n; step("tie-touch", n); }
    }
    if (!toldAboutMe && week >= PROBE_FROM_WEEK && present.length >= 2) {
      toldAboutMe = true;
      step("heard-about-me");
      const [teller, listener] = [present[t % present.length]!, present[(t + 1) % present.length]!];
      await social("recordInteraction", { initiator: teller, witnessSet: ["player", teller, listener], content: "they tell the room what they heard about me", kind: "gossip", heardAboutMe: { nature: "targeting", from: teller } });
    }
  };

  /** ORW-1603: now and then the player asks someone for a private word (askToTalkAlone) and keeps talking to them there for a few turns, as a real player does, so a break-in on a private word can come. True when it used the turn. */
  const privateWord = async (present: string[]): Promise<boolean> => {
    if (word && word.left > 0 && present.includes(word.npc)) {
      word.left--;
      await social("recordInteraction", { initiator: "player", witnessSet: ["player", word.npc], content: "we keep our voices down and talk it through", kind: "strategy" });
      return true;
    }
    word = null;
    if (present.length === 0 || wordRoll() >= PRIVATE_WORD_CHANCE) return false;
    const npc = present[Math.floor(wordRoll() * present.length)]!;
    step("private-word");
    const r = await social("askToTalkAlone", { npcId: npc });
    if (r && r.accepted !== false && typeof r.refused !== "string") word = { npc, left: PRIVATE_WORD_TURNS };
    return true;
  };

  /** ORW-1664: once, early in week 1, the player confides one fixed sentence to a houseguest (typed through resolvePlayerMove so the exact words are kept, then recorded as their own secret), so the phrase echo (ORW-52) can come back to them second-hand and the report can show it across seeds. True when it used the turn. */
  const confideSentence = async (present: string[]): Promise<boolean> => {
    if (confided || present.length === 0 || week > 1) return false;
    const npc = present[0]!;
    const name = ((sess().house?.npcs ?? []) as Array<{ id: string; name: string }>).find((n) => n.id === npc)?.name;
    if (!name) return false;
    confided = true;
    step("confide-sentence");
    await social("resolvePlayerMove", { text: `Okay, quick. ${name}, I would rather lose the veto than let anyone see my real plan this week. Anyway.` });
    await social("recordInteraction", { initiator: "player", witnessSet: ["player", npc], content: "a private word about the plan", ownSecret: true });
    return true;
  };

  const talk = async (t: number): Promise<void> => {
    let wa = await read("whereabouts", {});
    if (opts.roams === true && roam() < ROAM_CHANCE) {
      const rooms: string[] = (wa?.nearby ?? []).map((x: { room?: string }) => x.room).filter((r: unknown): r is string => typeof r === "string" && !!r);
      if (rooms.length) { await social("moveTo", { room: rooms[Math.floor(roam() * rooms.length)]! }); wa = await read("whereabouts", {}); }
    }
    const present: string[] = (wa?.present ?? []).map((x: { id: string }) => x.id).filter((id: string) => id !== "player");
    if (opts.measureMore === true) await measureTurn(t, present);
    if (opts.measureMore === true && await confideSentence(present)) return;
    if (opts.measureMore === true && await privateWord(present)) return;
    // answer an approach first: a houseguest who came to the player is spoken to (a bonding approach warmly, a probing one carefully)
    const inits = (await read("socialInitiatives", {})) as Array<{ houseguest: { id: string }; motive: string }> | null;
    if (inits?.length) { const a = inits[0]!; await social("recordInteraction", { initiator: a.houseguest.id, witnessSet: ["player", a.houseguest.id], content: a.motive === "bond" ? "they came over to talk and we got along" : "they came over to feel me out and I gave little away", kind: a.motive === "bond" ? "bonding" : "strategy" }); }
    // ORW-1117: the surviving player takes a one-hour daytime nap now and then, so the nap lever (flag ORWELL_NAP) is reached and the nightly ablation can measure it (the lever refuses by itself outside its window)
    if (opts.survive === true && t % 24 === 11 && ["morning", "afternoon"].includes(sess().live?.timeOfDay)) { const n = await social("nap", { hours: 1 }); if (n?.ok === true) return; }
    // ORW-1788 made a left player's wait pass game time (before, the lever refused and nothing moved). Here that gave the post-eviction late sample 3.4x more scenes and tightened the season-mix guard's interval
    // above its late-conflict limit, with the shares themselves barely changed. The driver keeps the old no-op for a player who has left, so the guard's trajectory is unchanged; the standing late conflict at-risk
    // (about 19-20%) is tracked under ORW-702, not hidden by this.
    if (present.length === 0) { if (!((sess().live?.evictionOrder ?? []) as string[]).includes("player")) await social("hangOut", { maxBeats: 2 }); return; }
    if (probes.length && week >= PROBE_FROM_WEEK && t % 4 === 2 && present.length >= 2 && !sess().live?.evictionOrder?.includes(sess().house?.player?.id)) {
      const move = probes.shift()!, a = present[probes.length % present.length]!, b = present[(probes.length + 1) % present.length]!;
      if (move === "makeDeal") { const d = await pitchDeal({ with: a, kind: "safety", terms: "let's look after each other" }); if (d && !d.refused) dealtWith.add(a); }
      else if (move === "accuseTie") await social("accuseTie", { aId: a, bId: b });
      else await social("exposeSecret", { bluff: true, subject: a });
      return;
    }
    if (opts.survive === true && await survive(t, present)) return;
    if (opts.solid === true) { await solidChat(t, present); return; }
    if (opts.active === true && week < HOSTILE_FROM_WEEK) { await chat(t, present); return; }
    const npc = present[t % present.length]!, other = present[(t + 1) % present.length]!;
    // ORW-778: the hostile moves (a fight, an accusation, a secret used against someone, a confrontation) make enemies and raise the player's threat, so a player who means to last keeps them for the late game
    const hostile = opts.survive !== true || week >= HOSTILE_FROM_WEEK;
    switch (t % 16) {
      case 0: case 5: case 9: case 13: await social("recordInteraction", { initiator: "player", witnessSet: ["player", npc], content: "we talk about home and laugh for a while", kind: SCENES[t % SCENES.length] }); break;
      case 1: if (!hostile) await social("recordInteraction", { initiator: "player", witnessSet: ["player", npc], content: "we get to know each other over a long talk", kind: "bonding" }); else if (opts.survive === true && await askNextDealKind(npc, other)) break; else { const d = await pitchDeal({ with: npc, kind: DEALS[(t >> 4) % DEALS.length], terms: "let's look after each other" }); if (d && !d.refused) dealtWith.add(npc); } break;
      case 2: await social("confide", { npcId: npc }); break;
      // ORW-1633 (`measureMore`): now and then the assurance is said with a second houseguest listening (who heard it is part of what is remembered)
      case 3: if (listening(npc, other, t).length === 3) step("assurance-heard"); await social("recordInteraction", { initiator: "player", witnessSet: listening(npc, other, t), content: "I tell them they are safe with me this week", kind: "alliance", assurance: { kind: "safe" } }); break;
      case 4: if (listening(npc, other, t).length === 3) step("assurance-heard"); await social("recordInteraction", { initiator: npc, witnessSet: listening(npc, other, t), content: "they tell me I am safe with them this week", kind: "alliance", assurance: { kind: "vote" } }); break;
      case 6: if (present.length >= 2) { const r = await social("formAlliance", { name: `Alliance ${t}`, members: [npc, other] }); allianceId = r?.id ?? r?.allianceId ?? allianceId; } break;
      case 7: if (allianceId) await social("joinAlliance", { allianceId }); break;
      case 8: if (hostile && t % 64 === 8) await social("recordInteraction", { initiator: "player", witnessSet: ["player", npc], content: "we argue about the last vote", kind: "conflict" }); else await social("recordInteraction", { initiator: "player", witnessSet: ["player", npc], content: "we plan the week together", kind: "strategy" }); break;
      case 10: if (hostile && present.length >= 2 && t % 48 === 10) await social("accuseTie", { aId: npc, bId: other }); break;
      case 11: await social("callInFavor", { npcId: npc }); break;
      case 12: await social("diaryRoom", { entry: "I think I am in a decent spot this week." }); break;
      case 14: { const f = opts.survive === true ? tradeFact(npc) : factIds[t % Math.max(1, factIds.length)]; if (!hostile) await social("recordInteraction", { initiator: "player", witnessSet: ["player", npc], content: "we trade stories and laugh", kind: "bonding" }); else if (f) { const r = await social("tradeSecret", { toNpcId: npc, factId: f }); if (opts.survive === true && r && !r.refused) tradedTo.add(`${f}|${npc}`); } else await social("tradeSecret", { toNpcId: npc, bluff: true, subject: other }); break; }
      default: {
        const confronting = t % 32 === 15;
        const f = opts.survive === true ? (confronting ? confrontFact(npc) : exposeFact()) : factIds[0];
        if (!hostile) await social("recordInteraction", { initiator: "player", witnessSet: ["player", npc], content: "we sit together and talk about the week", kind: "bonding" });
        else if (f) { const r = await social(confronting ? "confront" : "exposeSecret", confronting ? { npcId: npc, factId: f } : { factId: f }); if (opts.survive === true && !confronting && r && r.exposed === true) spentFacts.add(f); }
        else await social("moveTo", { room: "kitchen" });
      }
    }
  };

  const sampleState = (): string => {
    const snap = sess().snapshot();
    const st = hash(stable(snap));
    const top: Record<string, unknown> = { ...snap, live: undefined };
    for (const [k, v] of Object.entries(top)) { if (v === undefined) continue; seen.add(k); if (nonEmpty(v)) populated.add(k); }
    for (const [k, v] of Object.entries(snap.live ?? {})) { seen.add(`live.${k}`); if (nonEmpty(v)) populated.add(`live.${k}`); }
    return st;
  };

  const faultsNow = async (): Promise<void> => {
    try {
      const h = (await admin("sandboxHealth", {})) as { faults?: Array<{ kind: string; detail?: string }>; circuitOpen?: boolean };
      for (const f of h.faults ?? []) {
        const detail = scrub(f.detail ?? "");
        const hit = rec.faults.find((x) => x.kind === f.kind && x.detail === detail);
        if (hit) hit.count = Math.max(hit.count, 1); else rec.faults.push({ kind: f.kind, detail, firstAt: msg, count: 1 });
      }
      if (h.circuitOpen && !rec.faults.some((x) => x.kind === "circuit-open")) rec.faults.push({ kind: "circuit-open", detail: "", firstAt: msg, count: 1 });
    } catch (e) { crash("sandboxHealth", msg, e); }
  };

  rec.stopped = "cap";
  let roomWas: { me: string; here: Set<string> } | null = null, hourWas: number | null = null, roomChanges = 0, gameHours = 0;
  let wanderChanges = 0; const movedBy = new Map<string, string>(); // ORW-1243: the last reason a houseguest was moved by the engine since the last sample (production and a summons are not the house wandering)
  for (; msg < maxMessages && !finished; msg++) {
    await must("noteMessage", { messageId: `m${msg}` }, msg);
    if (opts.saveDir && msg % 10 === 0) await new Promise<void>((r) => setImmediate(r)); // the durable store syncs in the background: let it, or its files pile up in a loop that never yields
    if (msg % talkEvery === 0) await talk(msg / talkEvery | 0);
    if (msg % 40 === 20) { // learn what the player knows: the facts a secret trade or confrontation can use
      const d = await read("getVisibleStateFor", { entity: "player" });
      for (const f of (d?.knowledge ?? []) as Array<{ id?: string; pathway?: string; subject?: string }>) {
        if (f.id && !factIds.includes(f.id) && factIds.length < 24) factIds.push(f.id);
        if (opts.survive === true && f.id && f.pathway !== "diary-room" && f.subject && f.subject !== "player" && !facts.some((x) => x.id === f.id) && facts.length < 40) facts.push({ id: f.id, subject: f.subject });
      }
    }
    if (msg % advEvery === advEvery - 1) {
      const r = await must("advanceGame", {}, msg); rec.advances++;
      advanceOutcome = r === null ? "refused" : "ok";
      if (r?.held) { if (r.held.next !== "premiere-arrival" && r.held.next !== "champagne-circle") await pass(`h${msg}`); } else await answer(r); // ORW-1524: production owns the premiere's timing; the player just keeps talking
      if (r?.finished) finished = true;
      await faultsNow();
    }
    const gs = await must("getGameState", {}, msg);
    week = gs?.week ?? week;
    if (gs?.finished) finished = true;
    const evs = events();
    const out = !!sess().live?.evictionOrder?.includes(sess().house?.player?.id);
    if (out && rec.playerOutWeek === undefined) rec.playerOutWeek = week;
    while (stampedUpTo < evs.length) stamp[stampedUpTo++] = { msg, week, out };
    { const ss = sess(); if (ss && !ss.__moveTag1243 && typeof ss.engineMoveNpc === "function") { ss.__moveTag1243 = true; const orig = ss.engineMoveNpc.bind(ss); ss.engineMoveNpc = (id: string, to: string, cause: { category?: string }, opts?: unknown) => { const r = orig(id, to, cause, opts); if (r !== false && cause?.category) movedBy.set(id, cause.category); return r; }; } } // ORW-1243: read-only tag of why the engine moved someone; the move itself is untouched (a restart builds a new session, tagged again here)
    { // ORW-1243 (TC-2.3, acceptance 4): entrances and exits of the player's room, and the game hours they happened over; counts only, read off the presence map whatever path moved people
      const me = sess().house?.player?.id, pres = sess().presence as Map<string, string> | undefined, h = sess().inGameAbsHour?.() as number | undefined;
      if (me !== undefined && pres) {
        const here = new Set<string>([...pres].filter(([id, r]) => id !== me && r === pres.get(me)).map(([id]) => id));
        if (roomWas !== null && roomWas.me === pres.get(me)) for (const id of new Set([...here, ...roomWas.here])) if (here.has(id) !== roomWas.here.has(id)) { roomChanges++; if (!["show-pacing", "summoned"].includes(movedBy.get(id) ?? "")) wanderChanges++; }
        movedBy.clear();
        roomWas = { me: pres.get(me) as string, here };
      }
      if (h !== undefined) { if (hourWas !== null && h > hourWas && !out) gameHours += h - hourWas; hourWas = h; } // hours count only while the player is in the house: after an eviction their room changes stop, so spectator hours would dilute the rate
    }
    const row: TraceRow = { i: msg, ev: evs.length, last: eventHash(evs[evs.length - 1]), ...(trackView ? { nv: narratorView } : {}) };
    if (msg % sampleEvery === 0) row.st = sampleState();
    rec.trace.push(row);
    if (opts.against) { // the ablation's early exit: the first row that differs from the baseline is where the toggled flag first changed the game
      const b = opts.against[msg];
      if (!b || b.ev !== row.ev || b.last !== row.last || (b.st !== undefined && row.st !== undefined && b.st !== row.st) || (b.nv !== undefined && b.nv !== row.nv)) { rec.stopped = "diverged"; rec.divergedAt = msg; msg++; break; }
    }
    if (opts.watch && (await opts.watch({ sess: sess(), engine: rt.registry.sandboxFor(user).engine, call, msg }))) { rec.stopped = "watched"; msg++; break; }
    const stalled = stallWatch.note(msg, { week, phase: gs?.phase, day: gs?.dayNumber, pending: gs?.pending?.kind ?? null }, advanceOutcome);
    advanceOutcome = "none";
    if (stalled) { rec.stopped = "stalled"; rec.stalledAt = stalled; msg++; break; }
    if (opts.restartAt !== undefined && msg === opts.restartAt && !restarted && opts.saveDir) {
      restarted = true;
      rt = mk(); ({ call, admin } = bind()); // a fresh runtime over the same durable save: the game resumes from disk
    }
  }
  // ORW-1633 (`measureMore`): one traced read after the crown, so a flag that only changes the post-season views (the edit, the reunion) is compared like any other turn
  if (finished && opts.measureMore === true && rec.stopped !== "diverged" && rec.stopped !== "watched") {
    step("post-crown-read");
    await read("seasonRetrospective", {}); await read("hallOfFame", {});
    const evs = events();
    const row: TraceRow = { i: msg, ev: evs.length, last: eventHash(evs[evs.length - 1]), st: sampleState(), ...(trackView ? { nv: narratorView } : {}) };
    rec.trace.push(row);
    const b = opts.against?.[msg];
    if (opts.against && (!b || b.ev !== row.ev || b.last !== row.last || (b.st !== undefined && b.st !== row.st) || (b.nv !== undefined && b.nv !== row.nv))) { rec.stopped = "diverged"; rec.divergedAt = msg; finished = false; }
    msg++;
  }
  if (finished) rec.stopped = "finished";
  rec.milestones = milestonesOf(sess().snapshot()?.live ?? {}, finished ? await read("seasonRetrospective", {}) : null, rt.registry.sandboxFor(user).engine.knowledge.knownTo("player" as never));
  rec.milestones = { ...rec.milestones, "player-room changes": roomChanges, "player-room changes wandering": wanderChanges, "game hours played": Math.round(gameHours) };
  await opts.after?.({ sess: sess(), engine: rt.registry.sandboxFor(user).engine, call });
  rec.finished = finished; rec.messages = msg; rec.week = week;
  const evs = events();
  rec.eventCount = evs.length;
  for (const e of evs) {
    rec.eventTypes[e.type] = (rec.eventTypes[e.type] ?? 0) + 1;
    for (const f of Object.keys(e)) rec.eventFields[f] = (rec.eventFields[f] ?? 0) + 1;
    if (e.houseLife) {
      const a = String(e.houseLife.action);
      rec.houseLifeActions[a] = (rec.houseLifeActions[a] ?? 0) + 1;
      for (const f of Object.keys(e.houseLife)) rec.eventFields[`houseLife.${f}`] = (rec.eventFields[`houseLife.${f}`] ?? 0) + 1;
    }
  }
  Object.assign(rec.eventTypes, markerRows(evs, sess().snapshot()?.live));
  if (echoWalked > 0) rec.eventTypes["echo-walk"] = echoWalked; // ORW-1685
  evs.forEach((e, idx) => { if (!e.houseLife) return; const s = stamp[idx] ?? { msg: msg - 1, week, out: false }; rec.scenes.push({ type: e.type, action: String(e.houseLife.action), msg: s.msg, week: s.week, playerOut: s.out }); });
  rec.stateKeysPopulated = [...populated].sort(); rec.stateKeysSeen = [...seen].sort();
  return rec;
}
