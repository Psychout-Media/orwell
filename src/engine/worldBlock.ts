/**
 * World first, slice S6 (ORW-1247, TC-2.8): the WORLD BLOCK. One pure, read-only text block the front end appends where the Show Brief goes, built ONLY from the frozen turn snapshot (slice S1's `TurnFactsView`)
 * and from public, player-visible facts the caller passes in. Nothing hidden can be expressed in it: every input field is a name, a room, a closed word or a short public phrase; there is no field that could carry
 * an agenda, a secret, a deal, an edge or score number or a private reason, and the cue for each move comes from the fixed table in `worldBlockCues.ts`. The one exception is `answers[].content` (ORW-1293): a fact the
 * engine has just decided a houseguest TELLS the player, already recorded as the player's own knowledge before the block is built.
 *
 * In a room with zones (the backyard) `here` is two lists, `withYou` (the player's own zone: they hear and answer) and `acrossRoom` (zone by zone: seen, not heard), with one fixed sentence saying so. In a room
 * without zones `here` is the one list. The wording of that sentence is the same as the narrator prompt's OUT OF EARSHOT line (audit/zones), so the two agree when both are on main.
 */
import { neutralizeForPrompt } from "./castingIntake";
import { EARSHOT_ITEM_SEPARATOR, EARSHOT_LINE_PREFIX } from "./earshot";
import type { AskTopic } from "../ports/GameSession";
import { FEELING_PHRASES, type FeelingWord } from "./askAnswer";
import type { HeldVoicing } from "./heldVoicing";
import type { DodgeApproach } from "./dodging";
import { EARSHOT_MAX_ITEMS } from "./earshot";
import { worldBlockCue, pluralCue, type WorldBlockCueCause, type WorldBlockCueFn } from "./worldBlockCues";

/** The block never renders more than this many characters (a 15-person room). */
export const WORLD_BLOCK_MAX_CHARS = 2500;
/** A line names at most this many people, then "and N more" (the same cap as the Show Brief). */
export const WORLD_BLOCK_NAMES_PER_LINE = 8;
/** The heading the block is rendered under. */
export const WORLD_BLOCK_HEADING = "THIS TURN: what the player can perceive (engine)";
/** The one fixed rule line. */
export const WORLD_BLOCK_RULE = "Voice every arrival and departure above in this reply, once, a group may be one clause; bring nobody in and take nobody out who is not listed.";
/** The one fixed sentence for a room with zones (the words of the prompt's OUT OF EARSHOT line). */
export const WORLD_BLOCK_ZONE_SENTENCE = "Only those listed With you hear and answer; these do not join, answer or react to what is said at the player's end. The player can walk over to them.";

/** ORW-1227 (Coordinator ruling 2026-12-21): in a room without zones, once this many awake houseguests are with the player only a few are NEAR; the rest are across the room. */
export const CROWD_FROM = 6;
export const CROWD_NEAR_CAP = 4;
export const WORLD_BLOCK_CROWD_SENTENCE = "The player can see them but they are not part of this exchange: show what they are doing in a clause if it helps, and give them no lines. A houseguest the player addresses by name steps in and answers.";

/**
 * ORW-1227: who is NEAR the player in a crowded, un-zoned room. Under CROWD_FROM awake houseguests everyone is near (today's behaviour: returns []). Otherwise the near set is, in order, those approaching the player this turn,
 * then the player's companions by tenure (the longest-lingering first), up to CROWD_NEAR_CAP; the ids returned are the ones ACROSS the room. Pure, deterministic (list order breaks ties), ids only.
 */
export function crowdAcross(hereIds: readonly string[], tenure: ReadonlyMap<string, number>, approaching: ReadonlySet<string>): string[] {
  if (hereIds.length < CROWD_FROM) return [];
  const idx = new Map(hereIds.map((id, i) => [id, i] as const));
  const rank = (id: string): number => (approaching.has(id) ? 1e6 : 0) + (tenure.get(id) ?? 0);
  const near = [...hereIds].sort((a, b) => rank(b) - rank(a) || idx.get(a)! - idx.get(b)!).slice(0, CROWD_NEAR_CAP);
  const nearSet = new Set(near);
  return hereIds.filter((id) => !nearSet.has(id));
}

export interface WorldBlockPerson { name: string; doingNow?: string }
export interface WorldBlockZoneGroup { zone: string; people: WorldBlockPerson[] }
/** `here`: the one list in a room without zones; two lists in a room with zones. */
export type WorldBlockHere = WorldBlockPerson[] | { withYou: WorldBlockPerson[]; acrossRoom: WorldBlockZoneGroup[] };
/** ORW-1519: `called` = the player called them. A silent entry is only ever a called one (an unasked approach that stays silent is simply not listed). */
export interface WorldBlockHeld { name: string; voicing: HeldVoicing; called?: boolean }
/**
 * ORW-1293 (TC-3.5): the engine's answer to a question the player put to a houseguest this message. Only what is SAID: a lie reads exactly like the honest answer it imitates (no mode field exists here, so the
 * narrator cannot give it away).
 */
export type WorldBlockAnswer = { name: string; about: string; topic: AskTopic } & (
  | { says: "no-idea" }
  | { says: "nothing-new" }
  | { says: "dodge"; approach?: DodgeApproach }
  | { says: "room"; room: string; heading: boolean; when: string }
  | { says: "tells"; content: string; manner: "plain" | "hedged" | "slip" }
  | { says: "vote"; evict: string; leaning: boolean }
  | { says: "not-voting"; because: "hoh" | "on-block" }
  | { says: "feeling"; word: FeelingWord; hedged: boolean }
);
export type WorldBlockArrivalCause = "routine" | "production" | "summoned" | "approach" | "deferred";

export interface WorldBlockArrival { name: string; cue: string; cueMany: string; from?: string; groupId?: string; mustVoice: true; cause: WorldBlockArrivalCause }
export interface WorldBlockDeparture { name: string; cue: string; cueMany: string; to?: string; groupId?: string; wasPartner?: boolean; mustVoice: true }
export type WorldBlockProductionKind = "arrival" | "toast" | "reveal-round" | "event-call" | "competition-premise" | "ceremony-step" | "hoh-room";

/** The engine's answer to the player's call for one houseguest (ORW-1520: one each when several are called at once). */
export interface WorldBlockSummon { name: string; outcome: "comes" | "on-the-way" | "not-coming"; cue: string; lead?: string }

export interface WorldBlock {
  snapshotId: string;
  partOfDay?: { band: string; light?: string };
  place: { room: string; roomName: string; playerInside: boolean };
  here: WorldBlockHere;
  /** ORW-1227: in a crowded un-zoned room, the names of those across the room (still in `here`, so every other reader of the list is unchanged); the text lists them apart from the near ones. */
  crowdAcross?: string[];
  /** The player's own zone name, in a room with zones only. */
  playerZone?: string;
  arrivals: WorldBlockArrival[];
  departures: WorldBlockDeparture[];
  inView: Array<{ roomName: string; people: WorldBlockPerson[]; moved?: Array<{ name: string; cue: string }> }>;
  /** Asleep in the player's own room (always rendered). `arrivedAsleep`: the player did not see them arrive awake. */
  asleepHere: Array<{ name: string; arrivedAsleep?: true }>;
  /** Asleep elsewhere: named only when in view, otherwise a count. */
  asleepElsewhere: { names: string[]; count: number };
  wakes: Array<{ name: string }>;
  /** ORW-1273 (TC-0.14): who in the player's room went from awake to asleep since the last message. Left out when nobody did. */
  fellAsleep?: Array<{ name: string }>;
  beds?: string;
  production: Array<{ kind: WorldBlockProductionKind; text: string; mustVoice: boolean }>;
  summon?: WorldBlockSummon | WorldBlockSummon[];
  privateTalk?: { with: string; others?: string[]; asked?: Array<{ name: string; left: boolean }>; drawnIn?: string[] };
  /** ORW-1421: story moves the record has not allowed yet; voiced as pending, never as done. */
  pending?: Array<{ name: string; dir: "coming" | "leaving" }>;
  /** ORW-1519: houseguests held up this turn, with the manner (their own) in which it shows. */
  held?: WorldBlockHeld[];
  /** ORW-1293: the engine's answers to the player's questions in this message (never dropped). */
  answers?: WorldBlockAnswer[];
  upcoming?: string;
  /** ORW-1492: how pairs here get on, from public records only (closed words, names). */
  pairs?: Array<{ a: string; b: string; word: string }>;
  /** ORW-1320: what can be heard from next door, at most three short items, nameless (see `earshot.ts`). */
  earshot?: string[];
  rule: string;
}

/** What the caller hands over. People are keyed by id so a houseguest who is asleep can never also be listed as here. */
export interface WorldBlockInput {
  snapshotId: string;
  band?: string;
  light?: string;
  room: string;
  roomName: string;
  playerInside?: boolean;
  /** ORW-1227: ids from `here` that are across a crowded un-zoned room (see `crowdAcross`). Ignored in a zoned room. */
  acrossCrowd?: readonly string[];
  /** True for a room with zones: `here` is then split by `playerZone`. */
  zoned?: boolean;
  playerZone?: string;
  /** Awake houseguests in the player's room (the snapshot's `here`), with their zone where the room has zones. */
  here: Array<{ id: string; name: string; zone?: string; doingNow?: string }>;
  /** Every houseguest who is asleep (the snapshot's `asleep`), with `here: true` for those in the player's own room. Anyone in `here` who is also in this list is dropped from it. */
  asleep: Array<{ id: string; name: string; here?: boolean; inView?: boolean }>;
  /** The snapshot's must-voice items, named. `cause` (S1's category) only picks the cue; `from` and `to` only when the player could see it. */
  moves: Array<{ id: string; name: string; kind: "arrival" | "departure" | "production"; groupId?: string; cause?: WorldBlockCueCause; /** The recorded public cue phrase for this move (slice S3's fixed table); replaces the injectable function's output. */ cueText?: string; arrivalCause?: WorldBlockArrivalCause; from?: string; to?: string; wasPartner?: boolean }>;
  inView?: WorldBlock["inView"];
  wakes?: Array<{ id?: string; name: string }>;
  fellAsleep?: Array<{ id?: string; name: string }>;
  beds?: string;
  production?: WorldBlock["production"];
  summon?: WorldBlock["summon"];
  privateTalk?: { with: string; others?: string[]; asked?: Array<{ name: string; left: boolean }>; drawnIn?: string[] };
  pending?: Array<{ name: string; dir: "coming" | "leaving" }>;
  held?: WorldBlockHeld[];
  answers?: WorldBlockAnswer[];
  upcoming?: string;
  /** ORW-1492: pairs among `here` with a public-record footing word (see pairFooting.ts), named. */
  pairs?: Array<{ a: string; b: string; word: string }>;
  /** ORW-1320: earshot items already built from engine activity (`earshotItems`). */
  earshot?: readonly string[];
  /** Slice S3 plugs its table in through `worldBlockCues.ts`; a caller may also pass one. */
  cue?: WorldBlockCueFn;
}

const clean = (s: string, max = 80): string => neutralizeForPrompt(s, max);
const person = (p: { name: string; doingNow?: string }): WorldBlockPerson => ({ name: clean(p.name, 60), ...(p.doingNow ? { doingNow: clean(p.doingNow, 60) } : {}) });

export function buildWorldBlock(input: WorldBlockInput): WorldBlock {
  const cueFn = input.cue ?? worldBlockCue;
  const asleepIds = new Set(input.asleep.map((a) => a.id));
  const awakeHere = input.here.filter((h) => !asleepIds.has(h.id));
  const zoned = input.zoned === true;
  let here: WorldBlockHere;
  if (!zoned) {
    here = awakeHere.map(person);
  } else {
    const mine = (z: string | undefined): boolean => z === undefined || input.playerZone === undefined || z === input.playerZone;
    const byZone = new Map<string, WorldBlockPerson[]>();
    for (const h of awakeHere) if (!mine(h.zone)) { const l = byZone.get(h.zone!) ?? []; l.push(person(h)); byZone.set(h.zone!, l); }
    here = {
      withYou: awakeHere.filter((h) => mine(h.zone)).map(person),
      acrossRoom: [...byZone.entries()].sort(([a], [b]) => (a < b ? -1 : a > b ? 1 : 0)).map(([zone, people]) => ({ zone: clean(zone, 40), people })),
    };
  }
  const arrivals: WorldBlockArrival[] = [];
  const departures: WorldBlockDeparture[] = [];
  const production: WorldBlock["production"] = (input.production ?? []).map((p) => ({ kind: p.kind, text: clean(p.text, 240), mustVoice: p.mustVoice === true }));
  const asleepHereIds = new Set(input.asleep.filter((a) => a.here).map((a) => a.id));
  const arrivedAsleep = new Set<string>();
  for (const m of input.moves) {
    if (m.kind === "arrival" && asleepHereIds.has(m.id)) {
      // Never "walks in" for someone asleep: one fixed line, still a must-voice item.
      arrivedAsleep.add(m.id);
    } else if (m.kind === "arrival") {
      const c = m.cueText ? { one: m.cueText, many: pluralCue(m.cueText) } : cueFn("arrival", m.cause);
      arrivals.push({ name: clean(m.name, 60), cue: c.one, cueMany: c.many, ...(m.from ? { from: clean(m.from, 40) } : {}), ...(m.groupId ? { groupId: m.groupId } : {}), mustVoice: true, cause: m.arrivalCause ?? "routine" });
    } else if (m.kind === "departure") {
      const c = m.cueText ? { one: m.cueText, many: pluralCue(m.cueText) } : cueFn("departure", m.cause);
      departures.push({ name: clean(m.name, 60), cue: c.one, cueMany: c.many, ...(m.to ? { to: clean(m.to, 40) } : {}), ...(m.groupId ? { groupId: m.groupId } : {}), ...(m.wasPartner ? { wasPartner: true } : {}), mustVoice: true });
    } else {
      // A whole-house gather that seated the player too: a production item, voiced as part of the scene change.
      production.push({ kind: "ceremony-step", text: `${clean(m.name, 60)} is seated with you for the event`, mustVoice: true });
    }
  }
  return {
    snapshotId: input.snapshotId,
    ...(input.band ? { partOfDay: { band: clean(input.band, 40), ...(input.light ? { light: clean(input.light, 160) } : {}) } } : {}),
    place: { room: input.room, roomName: clean(input.roomName, 60), playerInside: input.playerInside !== false },
    here,
    ...(!zoned && input.acrossCrowd?.length ? { crowdAcross: awakeHere.filter((h) => input.acrossCrowd!.includes(h.id)).map((h) => clean(h.name, 60)) } : {}),
    ...(zoned && input.playerZone ? { playerZone: clean(input.playerZone, 40) } : {}),
    arrivals,
    departures,
    inView: (input.inView ?? []).map((v) => ({ roomName: clean(v.roomName, 60), people: v.people.map(person), ...(v.moved?.length ? { moved: v.moved.map((m) => ({ name: clean(m.name, 60), cue: clean(m.cue, 40) })) } : {}) })),
    asleepHere: input.asleep.filter((a) => a.here).map((a) => ({ name: clean(a.name, 60), ...(arrivedAsleep.has(a.id) ? { arrivedAsleep: true as const } : {}) })),
    asleepElsewhere: { names: input.asleep.filter((a) => !a.here && a.inView).map((a) => clean(a.name, 60)), count: input.asleep.filter((a) => !a.here).length },
    wakes: (input.wakes ?? []).filter((w) => w.id === undefined || !asleepIds.has(w.id)).map((w) => ({ name: clean(w.name, 60) })),
    ...(input.fellAsleep?.length ? { fellAsleep: input.fellAsleep.map((x) => ({ name: clean(x.name, 60) })) } : {}),
    ...(input.beds ? { beds: clean(input.beds, 4000) } : {}),
    production,
    ...(input.summon ? { summon: [input.summon].flat().map((s) => ({ name: clean(s.name, 60), outcome: s.outcome, cue: clean(s.cue, 80), ...(s.lead ? { lead: clean(s.lead, 80) } : {}) })) } : {}),
    ...(input.pending?.length ? { pending: input.pending.map((x) => ({ name: clean(x.name, 60), dir: x.dir })) } : {}),
    ...(input.held?.length ? { held: input.held.map((h) => ({ name: clean(h.name, 60), voicing: h.voicing, ...(h.called ? { called: true } : {}) })) } : {}),
    ...(input.answers?.length ? { answers: input.answers.map((a) => ({ ...a, name: clean(a.name, 60), about: clean(a.about, 60), ...(a.says === "room" ? { room: clean(a.room, 60), when: clean(a.when, 40) } : {}), ...(a.says === "tells" ? { content: clean(a.content, 300) } : {}), ...(a.says === "vote" ? { evict: clean(a.evict, 60) } : {}) })) } : {}),
    ...(input.privateTalk ? { privateTalk: { with: clean(input.privateTalk.with, 60), ...(input.privateTalk.others?.length ? { others: input.privateTalk.others.map((n) => clean(n, 60)) } : {}), ...(input.privateTalk.asked?.length ? { asked: input.privateTalk.asked.map((a) => ({ name: clean(a.name, 60), left: a.left })) } : {}), ...(input.privateTalk.drawnIn?.length ? { drawnIn: input.privateTalk.drawnIn.map((n) => clean(n, 60)) } : {}) } } : {}),
    ...(input.upcoming ? { upcoming: clean(input.upcoming, 200) } : {}),
    ...(input.pairs?.length ? { pairs: input.pairs.map((p) => ({ a: clean(p.a, 60), b: clean(p.b, 60), word: clean(p.word, 20) })) } : {}),
    ...(input.earshot?.length ? { earshot: input.earshot.slice(0, EARSHOT_MAX_ITEMS).map((e) => clean(e, 80)) } : {}),
    rule: WORLD_BLOCK_RULE,
  };
}

/** ORW-1519: the manner only, for the narrator to write in its own words; never a line to recite, a reason or a room. */
function heldLine(h: WorldBlockHeld): string {
  const who = `${h.name}${h.called ? ", whom you called," : ""}`;
  const manner = h.voicing === "silent"
    ? "sends no word: show nothing from them, and do not say whether they are coming"
    : h.voicing === "hint"
      ? "wants the player and cannot come yet: show it only as something the player can notice from here, in this person's own manner; they say nothing to the player"
      : "cannot come yet and lets the player know it will have to be later: from where they are, in this person's own words";
  return `Held up (not here; do not bring them in): ${who} ${manner}.`;
}

const DODGE_WORDS: Record<DodgeApproach, string> = { "change-subject": "changes the subject", "ask-back": "asks something back", "laugh-off": "laughs it off", "go-quiet": "goes quiet", "narrow-answer": "answers something narrower", stall: "stalls" };

/** ORW-1293: the fact to voice, in the houseguest's own words; never why, and never whether it is true. */
function answerLine(a: WorldBlockAnswer): string {
  const q = { whereabouts: `where ${a.about} is`, secret: `what they know about ${a.about}`, vote: "how they are voting", feeling: `how they feel about ${a.about}`, said: `what ${a.about} has said` }[a.topic];
  const only = {
    whereabouts: "Name no other room and no destination.", secret: `Add nothing else about ${a.about}: no secret, no rumour.`, vote: "Name no other target and promise nothing more.",
    feeling: `Add nothing else about ${a.about}: no secret, no rumour, no plan.`, said: `Put no other words in ${a.about}'s mouth.`,
  }[a.topic];
  const say = (what: string): string => `Answer (must voice): ${a.name}, asked ${q}, ${what} ${only}`;
  if (a.says === "room") return say(`says ${a.about} ${a.heading ? "was heading into" : "was in"} ${a.room} ${a.when}, as something that may be out of date.`);
  if (a.says === "tells") return say(`${a.manner === "slip" ? "lets slip" : a.manner === "hedged" ? "hedges and tells it their own way" : "tells the player"}: "${a.content}"`);
  if (a.says === "vote") return say(a.leaning ? `says they are leaning toward voting to evict ${a.evict}, not locked in.` : `says they are voting to evict ${a.evict}.`);
  if (a.says === "not-voting") return say(`says they have no vote this week, ${a.because === "hoh" ? "as Head of Household (only a tie)" : "being on the block"}.`);
  if (a.says === "feeling") return say(`${a.hedged ? "carefully, hedging, " : ""}says ${FEELING_PHRASES[a.word](a.about)}.`);
  if (a.says === "dodge") return say(`gives no straight answer${a.approach ? ` (${DODGE_WORDS[a.approach]})` : ""}: nothing is given away.`);
  if (a.says === "nothing-new") return say("has nothing beyond what the player has already heard.");
  return say(a.topic === "whereabouts" ? "says they have no idea." : a.topic === "said" ? `says they have heard nothing from ${a.about} worth passing on.` : "says they do not know of anything.");
}

/** "A, B and C", at most `max` names, then "and N more". */
function nameList(names: string[], max: number = WORLD_BLOCK_NAMES_PER_LINE): string {
  const shown = names.slice(0, max);
  const rest = names.length - shown.length;
  if (rest > 0) return `${shown.join(", ")} and ${rest} more`;
  return shown.length <= 1 ? shown.join("") : `${shown.slice(0, -1).join(", ")} and ${shown[shown.length - 1]}`;
}
const personText = (p: WorldBlockPerson): string => (p.doingNow ? `${p.name} (${p.doingNow})` : p.name);
const zoneWord = (z: string): string => `the ${z} end`;
const isSplit = (h: WorldBlockHere): h is { withYou: WorldBlockPerson[]; acrossRoom: WorldBlockZoneGroup[] } => !Array.isArray(h);

/** Moves sharing a `groupId` voice as one clause; the rest are one clause each. */
function moveClauses<T extends { name: string; cue: string; cueMany: string; groupId?: string }>(items: T[], tail: (x: T) => string): string[] {
  const groups = new Map<string, T[]>();
  const out: string[] = [];
  for (const it of items) {
    if (!it.groupId) { out.push(`${it.name} ${it.cue}${tail(it)}`); continue; }
    const g = groups.get(it.groupId) ?? [];
    g.push(it);
    groups.set(it.groupId, g);
  }
  for (const g of groups.values()) out.push(`${g.map((x) => x.name).join(", ").replace(/, ([^,]*)$/, " and $1")} ${g[0]!.cueMany}${tail(g[0]!)}`);
  return out;
}

/**
 * The text, under the one heading. Never dropped: place, everyone in the player's room (awake and asleep, every one named), every arrival and departure, wakes, the summon answer, the private-talk line, must-voice production
 * and the rule. When over the cap, in this order: the in-view rooms collapse to counts, then the coming-up line, the beds and the asleep-elsewhere line go. If it is still over it stays over (logged): a truncated fact is worse than a long block.
 */
export function renderWorldBlock(b: WorldBlock): string {
  const render = (opts: { viewCounts: boolean; upcoming: boolean; beds: boolean; elsewhere: boolean }): string => {
    const L: string[] = [WORLD_BLOCK_HEADING];
    if (b.partOfDay) L.push(`Time: ${b.partOfDay.band}.${b.partOfDay.light ? ` ${b.partOfDay.light}` : ""}`);
    L.push(b.place.playerInside ? `Place: you are in ${b.place.roomName}${b.playerZone ? ` (you are at ${zoneWord(b.playerZone)})` : ""}.` : `Place: you are outside the door of ${b.place.roomName}.`);
    const sleepers = b.asleepHere.filter((a) => !a.arrivedAsleep).map((a) => a.name);
    const arrivedAsleep = b.asleepHere.filter((a) => a.arrivedAsleep).map((a) => a.name);
    const sleptLine = sleepers.length ? `Asleep here: ${nameList(sleepers, Infinity)}.` : "";
    const nobodyAwake = !isSplit(b.here) ? b.here.length === 0 : b.here.withYou.length === 0 && b.here.acrossRoom.length === 0;
      const roomEmpty = nobodyAwake && b.asleepHere.length === 0;
    let sleptInline = false;
    if (isSplit(b.here)) {
      const w = b.here.withYou;
      if (w.length) L.push(`With you: ${nameList(w.map(personText), Infinity)}.`);
      else if (nobodyAwake && b.asleepHere.length) { L.push(`With you: nobody awake.${sleptLine ? ` ${sleptLine}` : ""}`); sleptInline = true; }
      else L.push("With you: no one at your end.");
      if (b.here.acrossRoom.length) {
        const far = b.here.acrossRoom.map((g) => `${nameList(g.people.map((p) => p.name), Infinity)} (${zoneWord(g.zone)})`).join("; ");
        L.push(`OUT OF EARSHOT (engine truth, across this big room): ${far}. ${WORLD_BLOCK_ZONE_SENTENCE}`);
      }
    } else if (b.here.length && !b.place.playerInside) {
      L.push(`Already inside the house (they have not seen you yet): ${nameList(b.here.map(personText), Infinity)}.`); // ORW-1285 (S7): the player has not walked in
    } else if (b.here.length && b.crowdAcross?.length) {
      const far = new Set(b.crowdAcross);
      const nearP = b.here.filter((p) => !far.has(p.name));
      L.push(`Here with you: ${nameList(nearP.map(personText), Infinity)}.`);
      L.push(`ACROSS THE ROOM (engine truth, a crowd): ${nameList(b.crowdAcross, Infinity)}. ${WORLD_BLOCK_CROWD_SENTENCE}`);
    } else if (b.here.length) {
      L.push(`Here with you: ${nameList(b.here.map(personText), Infinity)}.`);
    } else if (roomEmpty) {
      L.push("Here with you: no one: you have this room to yourself.");
    } else {
      L.push(`Here with you: nobody awake.${sleptLine ? ` ${sleptLine}` : ""}`);
      sleptInline = true;
    }
    if (sleptLine && !sleptInline) L.push(sleptLine);
    if (arrivedAsleep.length) L.push(`Asleep here with you (arrived asleep, must voice): ${nameList(arrivedAsleep, Infinity)}.`);
    if (b.production.length) L.push(`Production this turn: ${b.production.map((p) => `${p.text}${p.mustVoice ? " (must voice)" : ""}`).join("; ")}.`);
    if (b.departures.length) L.push(`Left this turn (must voice): ${moveClauses(b.departures, (d) => (d.to ? `, heading to ${d.to}` : "")).join("; ")}.`);
    if (b.arrivals.length) L.push(`Arrived this turn (must voice): ${moveClauses(b.arrivals, (a) => (a.from ? ` from ${a.from}` : "")).join("; ")}.`);
    // ORW-1487: when two or more kinds of must-voice item stand, the narrator is told which to open with (production, then a departure, then an arrival): the order above is the rank.
    if ([b.production.some((p) => p.mustVoice), b.departures.length > 0, b.arrivals.length > 0].filter(Boolean).length >= 2) L.push("Lead with the first must-voice line above (production, then who left, then who arrived); the rest follow in a clause or a beat.");
    if (b.pairs?.length) L.push(`How two here get on (public record): ${b.pairs.map((p) => `${p.a} and ${p.b}: ${p.word}`).join("; ")}.`); // ORW-1492
    for (const s of [b.summon ?? []].flat()) L.push(`Your call: ${s.name} ${s.outcome === "comes" ? "comes" : s.outcome === "on-the-way" ? "is on the way" : "is not coming"}${s.cue ? `, ${s.cue}` : ""}${s.lead ? ` (${s.lead})` : ""}.`);
    if (b.pending?.length) L.push(`Not yet happened (pending; do NOT narrate as done, they may still arrive or be held up): ${b.pending.map((x) => `${x.name} ${x.dir === "coming" ? "on the way in" : "about to step out"}`).join("; ")}.`);
    for (const h of b.held ?? []) L.push(heldLine(h));
    for (const a of b.answers ?? []) L.push(answerLine(a));
    if (b.privateTalk) {
      const t = b.privateTalk;
      L.push(`Private talk with ${t.with}: ${t.others?.length ? `${t.others.join(", ")} walked in and can hear` : "nobody else is in earshot right now; anyone may walk in"}.`);
      for (const a of t.asked ?? []) L.push(`${t.with} asked ${a.name} for a moment with you (must voice): ${a.name} ${a.left ? "stepped out" : "stayed"}.`);
      for (const n of t.drawnIn ?? []) L.push(`${t.with} drew ${n} into the talk (must voice, in ${t.with}'s own words): ${n} is part of it now.`); // ORW-1604
    }
    if (b.wakes.length) L.push(`Woke this turn (must voice): ${nameList(b.wakes.map((w) => w.name), Infinity)}.`);
    if (b.fellAsleep?.length) L.push(`Fell asleep here this turn (must voice): ${nameList(b.fellAsleep.map((x) => x.name), Infinity)}.`);
    if (opts.elsewhere && (b.asleepElsewhere.count > 0)) {
      const named = b.asleepElsewhere.names;
      const rest = b.asleepElsewhere.count - named.length;
      L.push(`Asleep elsewhere (turned in): ${named.length ? `${nameList(named)}${rest > 0 ? ` and ${rest} others` : ""}` : `${b.asleepElsewhere.count} in the house`}.`);
    }
    const view = b.inView.filter((v) => v.people.length || v.moved?.length).map((v) => {
      const names = opts.viewCounts || v.people.length > WORLD_BLOCK_NAMES_PER_LINE ? `${v.people.length} ${v.people.length === 1 ? "person" : "people"}` : nameList(v.people.map(personText));
      const mv = v.moved?.length ? `; just moved: ${v.moved.map((m) => `${m.name} ${m.cue}`).join(", ")}` : "";
      return `${v.roomName}: ${names}${mv}`;
    });
    if (view.length) L.push(`In view (noticeable, not required): ${view.join("; ")}.`);
    if (b.earshot?.length) L.push(`${EARSHOT_LINE_PREFIX}${b.earshot.join(EARSHOT_ITEM_SEPARATOR)}.`);
    if (opts.beds && b.beds) L.push(`Beds: ${b.beds}`);
    if (opts.upcoming && b.upcoming) L.push(`Coming up: ${b.upcoming}`);
    L.push(`Rule: ${b.rule}`);
    return L.join("\n");
  };
  const steps = [
    { viewCounts: false, upcoming: true, beds: true, elsewhere: true },
    { viewCounts: true, upcoming: true, beds: true, elsewhere: true },
    { viewCounts: true, upcoming: false, beds: true, elsewhere: true },
    { viewCounts: true, upcoming: false, beds: false, elsewhere: true },
    { viewCounts: true, upcoming: false, beds: false, elsewhere: false },
  ];
  let text = "";
  for (const st of steps) { text = render(st); if (text.length <= WORLD_BLOCK_MAX_CHARS) return text; }
  console.warn(`[world-block] over the cap after every collapse: ${text.length} characters (cap ${WORLD_BLOCK_MAX_CHARS})`);
  return text;
}
