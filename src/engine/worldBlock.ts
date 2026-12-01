/**
 * World first, slice S6 (ORW-1247, TC-2.8): the WORLD BLOCK. One pure, read-only text block the front end appends where the Show Brief goes, built ONLY from the frozen turn snapshot (slice S1's `TurnFactsView`)
 * and from public, player-visible facts the caller passes in. Nothing hidden can be expressed in it: every input field is a name, a room, a closed word or a short public phrase; there is no field that could carry
 * an agenda, a secret, a deal, an edge or score number or a private reason, and the cue for each move comes from the fixed table in `worldBlockCues.ts`.
 *
 * In a room with zones (the backyard) `here` is two lists, `withYou` (the player's own zone: they hear and answer) and `acrossRoom` (zone by zone: seen, not heard), with one fixed sentence saying so. In a room
 * without zones `here` is the one list. The wording of that sentence is the same as the narrator prompt's OUT OF EARSHOT line (audit/zones), so the two agree when both are on main.
 */
import { neutralizeForPrompt } from "./castingIntake";
import { worldBlockCue, type WorldBlockCueCause, type WorldBlockCueFn } from "./worldBlockCues";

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

export interface WorldBlockPerson { name: string; doingNow?: string }
export interface WorldBlockZoneGroup { zone: string; people: WorldBlockPerson[] }
/** `here`: the one list in a room without zones; two lists in a room with zones. */
export type WorldBlockHere = WorldBlockPerson[] | { withYou: WorldBlockPerson[]; acrossRoom: WorldBlockZoneGroup[] };
export type WorldBlockArrivalCause = "routine" | "production" | "summoned" | "approach" | "deferred";

export interface WorldBlockArrival { name: string; cue: string; cueMany: string; from?: string; groupId?: string; mustVoice: true; cause: WorldBlockArrivalCause }
export interface WorldBlockDeparture { name: string; cue: string; cueMany: string; to?: string; groupId?: string; wasPartner?: boolean; mustVoice: true }
export type WorldBlockProductionKind = "arrival" | "toast" | "reveal-round" | "event-call" | "competition-premise" | "ceremony-step";

export interface WorldBlock {
  snapshotId: string;
  partOfDay?: { band: string; light?: string };
  place: { room: string; roomName: string; playerInside: boolean };
  here: WorldBlockHere;
  /** The player's own zone name, in a room with zones only. */
  playerZone?: string;
  arrivals: WorldBlockArrival[];
  departures: WorldBlockDeparture[];
  inView: Array<{ roomName: string; people: WorldBlockPerson[]; moved?: Array<{ name: string; cue: string }> }>;
  asleep: Array<{ name: string; where?: string }>;
  wakes: Array<{ name: string }>;
  beds?: string;
  production: Array<{ kind: WorldBlockProductionKind; text: string; mustVoice: boolean }>;
  summon?: { name: string; outcome: "comes" | "on-the-way" | "not-coming"; cue: string; lead?: string };
  privateTalk?: { with: string; locked: true };
  upcoming?: string;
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
  /** True for a room with zones: `here` is then split by `playerZone`. */
  zoned?: boolean;
  playerZone?: string;
  /** Awake houseguests in the player's room (the snapshot's `here`), with their zone where the room has zones. */
  here: Array<{ id: string; name: string; zone?: string; doingNow?: string }>;
  /** Every houseguest who is asleep (the snapshot's `asleep`). Anyone here who is also in this list is dropped from `here`. */
  asleep: Array<{ id: string; name: string; where?: string }>;
  /** The snapshot's must-voice items, named. `cause` (S1's category) only picks the cue; `from` and `to` only when the player could see it. */
  moves: Array<{ id: string; name: string; kind: "arrival" | "departure" | "production"; groupId?: string; cause?: WorldBlockCueCause; arrivalCause?: WorldBlockArrivalCause; from?: string; to?: string; wasPartner?: boolean }>;
  inView?: WorldBlock["inView"];
  wakes?: Array<{ id?: string; name: string }>;
  beds?: string;
  production?: WorldBlock["production"];
  summon?: WorldBlock["summon"];
  privateTalk?: { with: string };
  upcoming?: string;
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
  for (const m of input.moves) {
    if (m.kind === "arrival") {
      const c = cueFn("arrival", m.cause);
      arrivals.push({ name: clean(m.name, 60), cue: c.one, cueMany: c.many, ...(m.from ? { from: clean(m.from, 40) } : {}), ...(m.groupId ? { groupId: m.groupId } : {}), mustVoice: true, cause: m.arrivalCause ?? "routine" });
    } else if (m.kind === "departure") {
      const c = cueFn("departure", m.cause);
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
    ...(zoned && input.playerZone ? { playerZone: clean(input.playerZone, 40) } : {}),
    arrivals,
    departures,
    inView: (input.inView ?? []).map((v) => ({ roomName: clean(v.roomName, 60), people: v.people.map(person), ...(v.moved?.length ? { moved: v.moved.map((m) => ({ name: clean(m.name, 60), cue: clean(m.cue, 40) })) } : {}) })),
    asleep: input.asleep.map((a) => ({ name: clean(a.name, 60), ...(a.where ? { where: clean(a.where, 40) } : {}) })),
    wakes: (input.wakes ?? []).filter((w) => w.id === undefined || !asleepIds.has(w.id)).map((w) => ({ name: clean(w.name, 60) })),
    ...(input.beds ? { beds: clean(input.beds, 4000) } : {}),
    production,
    ...(input.summon ? { summon: { name: clean(input.summon.name, 60), outcome: input.summon.outcome, cue: clean(input.summon.cue, 80), ...(input.summon.lead ? { lead: clean(input.summon.lead, 80) } : {}) } } : {}),
    ...(input.privateTalk ? { privateTalk: { with: clean(input.privateTalk.with, 60), locked: true as const } } : {}),
    ...(input.upcoming ? { upcoming: clean(input.upcoming, 200) } : {}),
    rule: WORLD_BLOCK_RULE,
  };
}

/** "A, B and C", at most `max` names, then "and N more". */
function nameList(names: string[], max = WORLD_BLOCK_NAMES_PER_LINE): string {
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

/** The text, under the one heading. Sections are listed in priority order; if the whole is over the cap the lowest-priority sections are dropped whole (never cut mid-sentence). */
export function renderWorldBlock(b: WorldBlock): string {
  type Section = { priority: number; text: string };
  const s: Section[] = [];
  if (b.partOfDay) s.push({ priority: 5, text: `Time: ${b.partOfDay.band}.${b.partOfDay.light ? ` ${b.partOfDay.light}` : ""}` });
  s.push({ priority: 9, text: b.place.playerInside ? `Place: you are in ${b.place.roomName}${b.playerZone ? ` (you are at ${zoneWord(b.playerZone)})` : ""}.` : `Place: you are outside the door of ${b.place.roomName}.` });
  if (isSplit(b.here)) {
    s.push({ priority: 9, text: `With you: ${b.here.withYou.length ? nameList(b.here.withYou.map(personText)) : "no one at your end"}.` });
    if (b.here.acrossRoom.length) {
      const far = b.here.acrossRoom.map((g) => `${nameList(g.people.map((p) => p.name), WORLD_BLOCK_NAMES_PER_LINE)} (${zoneWord(g.zone)})`).join("; ");
      s.push({ priority: 9, text: `OUT OF EARSHOT (engine truth, across this big room): ${far}. ${WORLD_BLOCK_ZONE_SENTENCE}` });
    }
  } else {
    s.push({ priority: 9, text: `Here with you: ${b.here.length ? nameList(b.here.map(personText)) : "no one: you have this room to yourself"}.` });
  }
  if (b.arrivals.length) s.push({ priority: 10, text: `Arrived this turn (must voice): ${moveClauses(b.arrivals, (a) => (a.from ? ` from ${a.from}` : "")).join("; ")}.` });
  if (b.departures.length) s.push({ priority: 10, text: `Left this turn (must voice): ${moveClauses(b.departures, (d) => (d.to ? `, heading to ${d.to}` : "")).join("; ")}.` });
  if (b.production.length) s.push({ priority: 10, text: `Production this turn: ${b.production.map((p) => `${p.text}${p.mustVoice ? " (must voice)" : ""}`).join("; ")}.` });
  if (b.summon) s.push({ priority: 8, text: `Your call: ${b.summon.name} ${b.summon.outcome === "comes" ? "comes" : b.summon.outcome === "on-the-way" ? "is on the way" : "is not coming"}${b.summon.cue ? `, ${b.summon.cue}` : ""}${b.summon.lead ? ` (${b.summon.lead})` : ""}.` });
  if (b.privateTalk) s.push({ priority: 8, text: `Private talk with ${b.privateTalk.with} is open: no one else comes in or overhears.` });
  if (b.wakes.length) s.push({ priority: 7, text: `Woke this turn: ${nameList(b.wakes.map((w) => w.name))}.` });
  if (b.asleep.length) s.push({ priority: 4, text: `Asleep (turned in): ${nameList(b.asleep.map((a) => (a.where ? `${a.name} (${a.where})` : a.name)))}.` });
  const view = b.inView.filter((v) => v.people.length || v.moved?.length).map((v) => {
    const names = v.people.length > WORLD_BLOCK_NAMES_PER_LINE ? `${v.people.length} people` : nameList(v.people.map(personText));
    const mv = v.moved?.length ? `; just moved: ${v.moved.map((m) => `${m.name} ${m.cue}`).join(", ")}` : "";
    return `${v.roomName}: ${names}${mv}`;
  });
  if (view.length) s.push({ priority: 3, text: `In view (noticeable, not required): ${view.join("; ")}.` });
  if (b.beds) s.push({ priority: 2, text: `Beds: ${b.beds}` });
  if (b.upcoming) s.push({ priority: 1, text: `Coming up: ${b.upcoming}` });
  const line = (list: Section[]): string => [WORLD_BLOCK_HEADING, ...list.map((x) => x.text), `Rule: ${b.rule}`].join("\n");
  let keep = s.slice();
  while (line(keep).length > WORLD_BLOCK_MAX_CHARS && keep.some((x) => x.priority < 9)) {
    const lowest = Math.min(...keep.map((x) => x.priority));
    const at = keep.map((x) => x.priority).lastIndexOf(lowest);
    keep = keep.filter((_, i) => i !== at);
  }
  return line(keep);
}
