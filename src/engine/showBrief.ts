/**
 * The SHOW BRIEF, v1 skeleton (Showrunner memory Part A; design K6 §3). One engine-built block the front end
 * appends as a TERMINAL system message, after the transcript, so the cached prompt prefix is untouched. It tells
 * the narrator, in a fixed order, what is true right now from the player's point of view:
 *
 *   header   the precedence rule (the brief wins over the chat)
 *   1. NOW   where the player is, who is HERE, who is in view, explicit absences (NOT HERE), who is out of view
 *   2. CHANGED SINCE YOUR LAST TURN   moves the player could see since the previous brief, and the clock
 *   3. WHAT YOU ESTABLISHED   what is built into this room (the house map, v0 pending C1), and how the last
 *            scene ended (the last lines the player saw)
 *
 * Only the sections that need no Ryne content are here: no producer's note, no rules wording, no story-so-far,
 * no threads, no callbacks, no speaker cards (those follow later). Pure and deterministic: the same view and
 * request give the same bytes. Vault-free by construction: it reads ONLY the player-visible `GameStateView`
 * (whereabouts is eyeshot-scoped; a closed door stays opaque), the FE's echoes, and (section 6) the persisted open ledger through a callback, which are re-validated and
 * used only to say what changed and whom to state absent; every name printed comes from the engine's roster.
 */
import type { EntityId } from "../domain/ids";
import { HOUSE_ROOMS, type Room } from "../domain/house";
import { fixturesForBrief, roomPhrase } from "../domain/houseFixtures";
import type { BriefSeenState, GameStateView, ShowBriefReq, ShowBriefView } from "../ports/GameSession";
import { neutralizeForPrompt } from "./castingIntake";
import { MILESTONE_LABEL, milestoneLabel } from "./daySchedule";
import { weekShapeLine } from "./weekShape";

/** The quoted tail of the last scene is capped (about 40 words). */
export const BRIEF_LAST_SHOWN_MAX_CHARS = 320;
/** At most this many asked-about houseguests get an explicit absence line. */
export const BRIEF_ABSENCES_MAX = 6;
/** A change line names at most this many people, then "and N more". */
export const BRIEF_NAMES_PER_LINE = 8;

/** ORW-1330 (TC-7.6): OPEN BETWEEN, OPEN THREADS, ALREADY USED and WHAT YOU'VE LEARNED together stay under this; the open ledger takes what the other three leave. */
export const TURN_FACTS_MAX_CHARS = 4000;

/** The OPEN THREADS section holds at most this many lines. */
export const BRIEF_THREADS_MAX = 6;

/**
 * ORW-223 slice 2: the "5. OPEN THREADS" section from pre-built, Vault-free "kind: status" lines (the adapter builds
 * them from state the player already knows). Capped, de-duplicated, deterministic; undefined when empty so a quiet
 * game's brief is byte-identical to before.
 */
export function openThreadsSection(lines: readonly string[] | undefined): string | undefined {
  const clean = [...new Set((lines ?? []).map((l) => neutralizeForPrompt(l, 120)).filter((l) => l.length > 0))].slice(0, BRIEF_THREADS_MAX);
  if (!clean.length) return undefined;
  return ["5. OPEN THREADS (kind and status only; nothing here is a fact beyond that)", ...clean.map((l) => `- ${l}`)].join("\n");
}

/** K6 §3.3 rule 9: the token estimate is chars / 4.1. */
export function estimateBriefTokens(text: string): number {
  return Math.ceil(text.length / 4.1);
}

const EVENT_LABEL: Readonly<Record<string, string>> = {
  "hoh-competition": "the HOH competition",
  "veto-draw": "the veto player draw",
  "veto-competition": "the veto competition",
  "nominations": "the nomination ceremony",
  "veto-ceremony": "the veto ceremony",
  "eviction": "the eviction",
  "champagne-circle": "the champagne toast",
  "premiere-entrances": "the premiere entrances",
};

const isRoom = (r: unknown): r is Room => typeof r === "string" && (HOUSE_ROOMS as readonly string[]).includes(r);
const roomOrder = (r: string): number => (HOUSE_ROOMS as readonly string[]).indexOf(r);
/** Stable person order: npc:N by number, anything else after, by string. */
const idOrder = (a: EntityId, b: EntityId): number => {
  const na = /^npc:(\d+)$/.exec(a)?.[1];
  const nb = /^npc:(\d+)$/.exec(b)?.[1];
  if (na !== undefined && nb !== undefined) return Number(na) - Number(nb);
  if (na !== undefined) return -1;
  if (nb !== undefined) return 1;
  return a < b ? -1 : a > b ? 1 : 0;
};
const room = (r: string): string => roomPhrase(r as Room);
const tenure = (n: number): string => (n <= 0 ? "just arrived" : n === 1 ? "1 turn" : `${n} turns`);
const ago = (n: number): string => (n <= 0 ? "just now" : n === 1 ? "1 turn ago" : `${n} turns ago`);

/** "A, B and C". Change lines cap at `BRIEF_NAMES_PER_LINE` ("..., and 3 more"); standing lines (`cap: false`) never do. */
function nameList(names: readonly string[], cap = true): string {
  const shown = cap ? names.slice(0, BRIEF_NAMES_PER_LINE) : [...names];
  const rest = names.length - shown.length;
  if (rest > 0) return `${shown.join(", ")} and ${rest} more`;
  if (shown.length <= 1) return shown.join("");
  return `${shown.slice(0, -1).join(", ")} and ${shown[shown.length - 1]}`;
}

/** A change line's items, capped like `nameList`: "a, b, ... and 3 more". */
function capped(items: readonly string[]): string {
  const rest = items.length - BRIEF_NAMES_PER_LINE;
  return rest > 0 ? `${items.slice(0, BRIEF_NAMES_PER_LINE).join(", ")} and ${rest} more` : items.join(", ");
}

/** Validate an FE echo of a previous brief's `seen` state. Anything malformed is treated as absent. */
export function parseSeenState(raw: unknown, known: ReadonlySet<EntityId>): BriefSeenState | undefined {
  if (!raw || typeof raw !== "object") return undefined;
  const s = raw as Record<string, unknown>;
  if (s.v !== 1 || typeof s.beatSeq !== "number" || !isRoom(s.room)) return undefined;
  const ids = (x: unknown): EntityId[] | undefined =>
    Array.isArray(x) && x.every((i) => typeof i === "string" && known.has(i)) ? [...new Set(x as EntityId[])].sort(idOrder) : undefined;
  const here = ids(s.here);
  if (!here || !Array.isArray(s.inView)) return undefined;
  const inView: BriefSeenState["inView"] = [];
  for (const v of s.inView) {
    if (!v || typeof v !== "object" || !isRoom((v as { room?: unknown }).room)) return undefined;
    const vIds = ids((v as { ids?: unknown }).ids);
    if (!vIds) return undefined;
    inView.push({ room: (v as { room: Room }).room, ids: vIds });
  }
  const clock = typeof s.clock === "string" && s.clock.length <= 40 ? s.clock : undefined;
  return { v: 1, beatSeq: s.beatSeq, ...(clock ? { clock } : {}), room: s.room, here, inView };
}

/** The last lines the player saw, made prompt-safe: asides removed, one line, capped. Undefined when empty. */
export function cleanLastShown(raw: unknown): string | undefined {
  if (typeof raw !== "string") return undefined;
  const noAsides = raw.replace(/\(\([\s\S]*?\)\)/g, " ");
  const flat = neutralizeForPrompt(noAsides, BRIEF_LAST_SHOWN_MAX_CHARS);
  return flat.length ? flat : undefined;
}

/** ORW-311: the house counts as "quieting down" once this share of the (non-player) active houseguests has turned in (2 of 3), and "nothing more tonight" once the next scheduled event is at least this far off. */
const QUIETING_NUM = 2;
const QUIETING_DEN = 3;
const QUIETING_QUIET_MINUTES = 120;

/** ORW-1251: an event due within this many in-game minutes is "due soon": only the wording changes ("soon" against "later"), never whether the line appears. */
export const UPCOMING_SOON_MINUTES = 60;

/**
 * ORW-1251: the ONE statement of what is coming up next, for the narrator's facts, in house terms ("this afternoon", "tomorrow morning"). Reads only the public schedule fields.
 * Present on every turn while an event is scheduled (today or tomorrow) and not yet due, exactly as the old game-context bullets were; an event due NOW is stated by the game context's "IT IS TIME" line, so nothing is said twice.
 * `undefined` when nothing is scheduled or it is due.
 */
export function upcomingLine(ds: GameStateView["daySchedule"]): string | undefined {
  if (!ds || ds.due || !(ds.next in MILESTONE_LABEL)) return undefined;
  const what = milestoneLabel(ds.next, ds.finalHohPart);
  if (ds.tomorrow || ds.todaysEvent) {
    const today = ds.todaysEvent ? `Today belongs to the ${MILESTONE_LABEL[ds.todaysEvent]}; nothing else` : "Nothing";
    return `Coming up: the ${what}, tomorrow ${ds.phase}. ${today} is called tonight: the house winds down for the night. Production has not announced it yet.`;
  }
  const soon = (ds.minutesUntil ?? Infinity) <= UPCOMING_SOON_MINUTES;
  return `Coming up: the ${what}, ${soon ? `this ${ds.phase}, soon` : `later this ${ds.phase}`}. Production has not announced it yet, though the house knows it is on the schedule. Let it colour the scene when it fits.`;
}

/**
 * Build the brief for this turn, or `undefined` when there is nothing to brief (pre-game, the player out of the
 * house, no whereabouts). `req` carries only the FE's optional echoes; the facts come from `view`.
 */
export function buildShowBrief(view: GameStateView, req: ShowBriefReq = {}, canonSection?: (room: Room, hereIds: readonly EntityId[]) => string | undefined, threadLines?: readonly string[], openLedgerSection?: (hereIds: readonly EntityId[]) => string | undefined, usedSection?: (hereIds: readonly EntityId[]) => string | undefined, doingNow?: (hereIds: readonly EntityId[], room: Room) => string | undefined, voicedMoves?: ReadonlyMap<EntityId, { dir: "in" | "out" }>): ShowBriefView | undefined {
  if (!view.started || !view.player) return undefined;
  const wa = view.whereabouts;
  if (!wa || !isRoom(wa.room)) return undefined;
  const me = view.player.id;

  // ── what the player can see now (the engine's own Vault-free projection) ──
  const nameOf = new Map<EntityId, string>();
  for (const h of view.house) nameOf.set(h.id, neutralizeForPrompt(h.name, 60));
  const statusOf = new Map(view.house.map((h) => [h.id, h.status] as const));
  const name = (id: EntityId): string => nameOf.get(id) ?? "someone";
  const tenureOf = new Map(wa.companions.map((c) => [c.id, c.turnsHere] as const));
  const hereIds = [...new Set(wa.present.map((p) => p.id))].filter((id) => id !== me && nameOf.has(id)).sort(idOrder);
  const hereSet = new Set(hereIds);
  const inView = wa.nearby
    .filter((n) => isRoom(n.room))
    .map((n) => ({ room: n.room as Room, ids: [...new Set(n.present.map((p) => p.id))].filter((id) => nameOf.has(id) && !hereSet.has(id)).sort(idOrder) }))
    .sort((a, b) => roomOrder(a.room) - roomOrder(b.room));
  const visible = new Map<EntityId, string>();
  for (const id of hereIds) visible.set(id, wa.room);
  for (const v of inView) for (const id of v.ids) if (!visible.has(id)) visible.set(id, v.room);
  const asleep = [...new Set((view.asleep ?? []).map((a) => a.id))].filter((id) => nameOf.has(id) && !visible.has(id)).sort(idOrder);
  const asleepSet = new Set(asleep);
  const trackedOf = new Map(wa.tracked.filter((t) => isRoom(t.room)).map((t) => [t.id, t] as const));
  const active = view.house.filter((h) => h.status === "active" && h.id !== me).map((h) => h.id);

  const known = new Set(nameOf.keys());
  const seen = parseSeenState(req.seen, known);
  const lastShown = cleanLastShown(req.lastShown);

  // ORW-1285 (world first S7, TC-2.8): with this turn's world block going to the narrator, the block is the ONE list of who is here, who arrived or left, who is asleep and who is in view. NOW and CHANGED
  // then keep only what the block does not say, and point at it; `handedOver` is still worked out (the front end's presence check reads it).
  const wbOn = view.worldBlockOn === true;
  const WB_POINTER = "Who is here, who arrived or left, who is asleep and who is in view: the THIS TURN block (the last message). It wins over anything here.";
  // ── 1. NOW ──
  const now: string[] = ["1. NOW"];
  if (typeof view.clockLabel === "string" && view.clockLabel) now.push(`It is ${neutralizeForPrompt(view.clockLabel, 40)}.`);
  // ORW-1236: with no clock label the part of the day is stated ONCE, in the GAME CONTEXT (`- Part of the day:`); the brief no longer repeats it as a second statement.
  // ORW-1251: what is coming up next in the day, as the house would know it (public schedule only: the event's name, a part of day, and whether production has called it yet; never a clock time or who is involved).
  const upcoming = upcomingLine(view.daySchedule);
  if (upcoming) now.push(upcoming);
  // ORW-1219: while the staged premiere entrances run and the player has not walked in, the brief says so instead of seating them in the living room.
  const prEnt = (view.premiere as { entrance?: { stage?: string; playerInside?: boolean } } | null | undefined)?.entrance;
  const outside = prEnt?.stage === "entrances" && prEnt.playerInside === false;
  if (wbOn) now.push(WB_POINTER);
  else now.push(outside ? "You are OUTSIDE the front door: you have not walked in yet." : `You are in ${room(wa.room)} (${tenure(wa.turnsHere)}${wa.turnsHere > 0 ? " here" : ""}).`);
  const ev = wa.houseEvent ? EVENT_LABEL[wa.houseEvent.kind] : undefined;
  if (ev) now.push(`The house is gathered here for ${ev}.`);
  // During a whole-house event everyone is gathered and the engine reports no tenure, so none is printed.
  if (!wbOn) now.push(outside
    ? (hereIds.length ? `Already inside the house (they have not seen you yet): ${hereIds.map(name).join(", ")}.` : "Nobody is inside yet.")
    : hereIds.length
    ? `HERE with you: ${hereIds.map((id) => (wa.houseEvent ? name(id) : `${name(id)} (${tenure(tenureOf.get(id) ?? 0)})`)).join(", ")}.`
    : "Nobody else is here.");
  // ORW-1251: what the houseguests with the player are doing now (their public, authored routines), when the engine supplies it.
  const doing = !outside && !wbOn && hereIds.length ? doingNow?.(hereIds, wa.room) : undefined; // S7: with the block, each person's doing-now rides the block
  if (doing) now.push(doing);
  if (wbOn) { /* the block lists who is in view */ } else if (inView.length) {
    now.push(`In view: ${inView.map((v) => `${room(v.room)}: ${v.ids.length ? nameList(v.ids.map(name), false) : "nobody"}`).join("; ")}.`);
  } else if (!wa.houseEvent) {
    now.push("You cannot see into any other room from here.");
  }

  // Explicit absences (K6 §3.3 rule 7): the people the player could plausibly ask about. The FE names the ones
  // in the player's message and the last scene; the engine adds whoever was with the player at the last brief.
  const departed = seen ? seen.here.filter((id) => !hereSet.has(id) && id !== me) : [];
  const asked = Array.isArray(req.askedAbout) ? req.askedAbout.filter((id): id is EntityId => typeof id === "string" && known.has(id) && id !== me) : [];
  const absent = [...new Set([...departed, ...asked])].filter((id) => !hereSet.has(id)).sort(idOrder).slice(0, BRIEF_ABSENCES_MAX);
  const absentSet = new Set(absent);
  const absenceLine = (id: EntityId): string => {
    const st = statusOf.get(id);
    if (st === "jury" || st === "evicted") return `${name(id)} is no longer in the house.`;
    if (asleepSet.has(id)) return `${name(id)} is NOT here; ${name(id)} has turned in for the night.`;
    const at = visible.get(id);
    if (at) return `${name(id)} is NOT here; ${name(id)} is in ${room(at)}.`;
    const t = trackedOf.get(id);
    if (t) return `${name(id)} is NOT here; you last saw ${name(id)} head into ${room(t.room)} ${ago(t.sinceTurns)}${t.stale ? " (that sighting is stale)" : ""}.`;
    return `${name(id)} is NOT here, and you cannot see where ${name(id)} is.`;
  };
  if (absent.length) now.push(`NOT HERE: ${absent.map(absenceLine).join(" ")}`);
  if (asleep.length && !wbOn) now.push(`Turned in for the night: ${nameList(asleep.map(name), false)}.`);
  // ORW-311 (Ryne 2026-11-12: one rule for every night, still 5 minutes a message): once most of the house has turned in, say so, so the narrator voices the house quieting down. Bed is the player's own choice every night (Ryne 2026-11-12): the cue never offers a fast-forward to morning. A text cue from the PUBLIC turned-in count only: no pacing change, no curfew, no hidden state. Same on every night, the premiere night included. Not during a whole-house event.
  const turnedInAll = new Set((view.asleep ?? []).map((a) => a.id).filter((x) => active.includes(x)));
  if (!wa.houseEvent && active.length > 0 && turnedInAll.size * QUIETING_DEN >= active.length * QUIETING_NUM) {
    const nothingLeft = view.daySchedule && !view.daySchedule.due && (view.daySchedule.minutesUntil ?? 0) >= QUIETING_QUIET_MINUTES;
    now.push(`The house is quieting down: ${turnedInAll.size} of ${active.length} houseguests have turned in.${nothingLeft ? " Nothing more is scheduled tonight." : ""} You can go to bed whenever you are ready.`);
  }
  const unseen = active.filter((id) => !visible.has(id) && !asleepSet.has(id) && !absentSet.has(id)).sort(idOrder);
  if (unseen.length) {
    now.push(wa.houseEvent?.kind === "premiere-entrances"
      ? `Not in the house yet: ${nameList(unseen.map(name), false)}.`
      : `Not in view (you cannot see where they are): ${nameList(unseen.map(name), false)}.`);
  }

  // ── 2. CHANGED SINCE YOUR LAST TURN (since the previous brief this conversation served) ──
  const changed: string[] = ["2. CHANGED SINCE YOUR LAST TURN"];
  let handedOver: { left: string[]; arrived: string[] } = { left: [], arrived: [] }; // ORW-1160: the exits and entrances this brief tells the narrator to show (the front end's presence check excuses these names)
  if (!seen) {
    changed.push(wbOn ? `Unknown: this is the first brief of this conversation. ${WB_POINTER}` : "Unknown: this is the first brief of this conversation. Trust section 1.");
  } else {
    const before = new Map<EntityId, string>();
    for (const id of seen.here) before.set(id, seen.room);
    for (const v of seen.inView) for (const id of v.ids) if (!before.has(id)) before.set(id, v.room);
    const byPlace = (ids: EntityId[], where: (id: EntityId) => string) =>
      ids.sort((a, b) => roomOrder(where(a)) - roomOrder(where(b)) || idOrder(a, b));
    if (seen.room !== wa.room) changed.push(`- You moved from ${room(seen.room)} to ${room(wa.room)}.`);
    const arrived = hereIds.filter((id) => !seen.here.includes(id));
    if (arrived.length) changed.push(`- Now here with you: ${nameList(arrived.map(name))}.`);
    const left = byPlace(seen.here.filter((id) => !hereSet.has(id) && known.has(id)), (id) => visible.get(id) ?? "~");
    if (left.length) {
      changed.push(`- No longer with you: ${capped(left.map((id) => {
        const at = visible.get(id);
        return `${name(id)} (${at ? `now in ${room(at)}` : statusOf.get(id) !== "active" ? "no longer in the house" : asleepSet.has(id) ? "turned in" : "out of view"})`;
      }))}.`);
    }
    // ORW-1160 / ORW-1251: every exit and entrance in the player's room is engine truth to voice in THIS reply, once, before anything else.
    const sameRoom = seen.room === wa.room; // when the PLAYER moved, nobody else "left": the move itself is the change
    // Only what the player has NOT been shown yet: a move the narration itself made and the engine adopted (`voicedMoves`), and the premiere arrival already voiced, were seen on the page.
    const premEnt = (view.premiere as { entrance?: { voiced?: boolean; justArrived?: { id?: string } } } | null | undefined)?.entrance;
    const premVoicedId = premEnt?.voiced ? premEnt.justArrived?.id : undefined;
    const unshownArrived = arrived.filter((id) => voicedMoves?.get(id)?.dir !== "in" && id !== premVoicedId);
    const unshownLeft = left.filter((id) => voicedMoves?.get(id)?.dir !== "out");
    const whole = (n: number) => n >= 3 && n >= active.length; // the whole house moves: one line, not a list
    const goneNow = !sameRoom || !unshownLeft.length ? [] : whole(unshownLeft.length) ? ["everyone left"] : [capped(unshownLeft.map((id) => {
      const at = visible.get(id);
      return `${name(id)} ${asleepSet.has(id) ? "went to bed" : at === "diary-room" ? "was called to the diary room" : at ? `left (heading to ${room(at)})` : "left the room"}`;
    }))];
    handedOver = sameRoom ? { left: unshownLeft.map((id) => name(id)), arrived: unshownArrived.map((id) => name(id)) } : { left: [], arrived: [] };
    const cameNow = !sameRoom || !unshownArrived.length ? [] : whole(unshownArrived.length) ? ["everyone walked in"] : [capped(unshownArrived.map((id) => `${name(id)} walked in`))];
    if (wbOn) {
      // the block says who arrived, left and moved in view (from the snapshot); only the player's own move and the clock stay here
      for (let i = changed.length - 1; i >= 1; i--) if (!changed[i]!.startsWith("- You moved")) changed.splice(i, 1);
      changed.push(`- ${WB_POINTER}`);
    } else if (goneNow.length || cameNow.length) changed.push(`- Show in this reply, once, in a clause, before anything else happens: ${[...goneNow, ...cameNow].join("; ")}. These are facts of the room to voice, in your own words.`);
    const movedInView = wbOn ? [] : byPlace([...visible.keys()].filter((id) => !hereSet.has(id) && before.has(id) && !seen.here.includes(id) && before.get(id) !== visible.get(id)), (id) => visible.get(id)!);
    if (movedInView.length) changed.push(`- Moved within view: ${capped(movedInView.map((id) => `${name(id)} from ${room(before.get(id)!)} to ${room(visible.get(id)!)}`))}.`);
    const newlyInView = wbOn ? [] : byPlace([...visible.keys()].filter((id) => !hereSet.has(id) && !before.has(id)), (id) => visible.get(id)!);
    if (newlyInView.length) changed.push(`- Now in view: ${capped(newlyInView.map((id) => `${name(id)} (in ${room(visible.get(id)!)})`))}.`);
    const goneFromView = wbOn ? [] : byPlace([...before.keys()].filter((id) => !visible.has(id) && !seen.here.includes(id) && known.has(id)), (id) => before.get(id)!);
    if (goneFromView.length) changed.push(`- Out of view now: ${capped(goneFromView.map((id) => `${name(id)} (was in ${room(before.get(id)!)})`))}.`);
    if (seen.clock && view.clockLabel && seen.clock !== view.clockLabel) {
      changed.push(`- Clock: ${neutralizeForPrompt(seen.clock, 40)} -> ${neutralizeForPrompt(view.clockLabel, 40)}.`);
    }
    else if (view.clockBand && seen.clock && seen.clock !== view.clockBand) {
      changed.push("- The part of the day has moved on since your last reply: the GAME CONTEXT names it; voice the change in the light."); // ORW-377: the new band only, never the stored (possibly raw-clock) old one
    }
    if (changed.length === 1) changed.push("Nothing you could see has changed.");
  }

  // ── 3. WHAT YOU ESTABLISHED ──
  const established: string[] = ["3. WHAT YOU ESTABLISHED"];
  const fixtures = fixturesForBrief(wa.room);
  if (fixtures) established.push(fixtures);
  established.push(lastShown
    ? `HOW THE LAST SCENE ENDED (the last lines the player saw, quoted from the chat; sections 1 and 2 win if they disagree):\n> ${lastShown}`
    : "HOW THE LAST SCENE ENDED: not available (a fresh conversation).");

  const header = [
    "SHOW BRIEF. Built by the engine for this turn from what the player can see; it is the truth about the show right now.",
    "If it disagrees with the chat above, THE BRIEF WINS. The headings below always come in this order.",
  ].join("\n");
  const sections: Array<{ id: "header" | "now" | "changed" | "established" | "canon" | "threads" | "open" | "used" | "shape"; text: string }> = [
    { id: "header" as const, text: header },
    { id: "now" as const, text: now.join("\n") },
    { id: "changed" as const, text: changed.join("\n") },
    { id: "established" as const, text: established.join("\n") },
  ];
  // 4. CANON (ORW-223, ORW-1312): what the narration established about THIS room and what those here said of their own lives, only when something is recorded.
  const canon = canonSection?.(wa.room, hereIds);
  if (canon) sections.push({ id: "canon" as const, text: canon });
  // 5. OPEN THREADS (ORW-223 slice 2): kind and status only, only when something is in motion.
  const threads = openThreadsSection(threadLines);
  if (threads) sections.push({ id: "threads" as const, text: threads });
  // 6. OPEN LEDGER (ORW-407): what the player said or heard (including claims and pacts between houseguests they overheard) and is still standing, for those here now.
  const open = openLedgerSection?.(hereIds);
  if (open) sections.push({ id: "open" as const, text: open });
  // 7. ALREADY USED (ORW-510): the narration's own recent openings, closers and per-houseguest habits (those HERE only), so it varies.
  const used = usedSection?.(hereIds);
  if (used) sections.push({ id: "used" as const, text: used });
  // 8. THE WEEK'S SHAPE (ORW-279 slice 1): one short line from the player-visible schedule and ceremony state; absent without a schedule, so older briefs are byte-identical.
  const shape = weekShapeLine(view);
  if (shape) sections.push({ id: "shape" as const, text: shape });
  const text = sections.map((s) => s.text).join("\n\n");
  const nextSeen: BriefSeenState = {
    v: 1,
    beatSeq: view.beatSeq,
    ...(typeof view.clockLabel === "string" && view.clockLabel ? { clock: view.clockLabel } : typeof view.clockBand === "string" && view.clockBand ? { clock: view.clockBand } : {}),
    room: wa.room,
    here: hereIds,
    inView: inView.map((v) => ({ room: v.room, ids: v.ids })),
  };
  return {
    text,
    seen: nextSeen,
    ...(handedOver.left.length || handedOver.arrived.length ? { handedOver } : {}),
    beatSeq: view.beatSeq,
    tokens: estimateBriefTokens(text),
    sections: sections.map((s) => ({ id: s.id, tokens: estimateBriefTokens(s.text) })),
  };
}
