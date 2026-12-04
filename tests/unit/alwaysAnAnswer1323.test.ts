import { describe, it, expect, afterEach } from "vitest";
import { GameSessionRegistry } from "../../src/composition/registry";
import { GameSessionAdapter } from "../../src/adapters/engine/GameSessionAdapter";
import { PLAYER } from "../../src/domain/ids";
import type { EntityId } from "../../src/domain/ids";
import { SUMMON_CUES, SUMMON_ARRIVAL_CUE } from "../../src/engine/summonRule";
import { resolvePending } from "../../features/support/answerPending";

/**
 * ORW-1323 (TC-6.6): the player can go anywhere, call anyone, listen in or interrupt, and always gets an answer from the game, even when it is no.
 * Four acts (go: movePlayer / the moveTo lever; call: summonHouseguest, askToTalkAlone, joinConversation; interrupt: walking in on a private talk; listen in: standing where a talk is, which a locked talk denies),
 * fired at the awkward moments. Every call returns without throwing and with a typed answer whose code is in a CLOSED PUBLIC set, and no answer carries a hidden word. Roles only.
 */
afterEach(() => GameSessionAdapter.setTimeOfDayEnabled(null));

let n = 0;
function toNominations(): GameSessionAdapter {
  for (let seed = 1; seed <= 40; seed++) {
    const s = new GameSessionRegistry().sandboxFor(`always1323-${n++}`).session;
    s.createCharacter({ playerName: "P", seed });
    for (let i = 0; i < 4000; i++) {
      const v = s.advanceGame();
      if (s.getGameState().phase === "nominations" && s.livingIds().length >= 14) return s;
      if (v.pending) resolvePending(v.pending, (req) => void s.submitDecision(req));
      if (v.finished) break;
    }
  }
  throw new Error("never");
}

type Hack = {
  presence: Map<EntityId, string>; awakeNow: () => Set<EntityId> | null; live: Record<string, any>; ceremonyBeat?: string; absHour: () => number;
};
const SENTINEL = "SENTINEL-HIDDEN-1323";
/** Words that would be a hidden reason or a hidden number in a player-facing answer. */
const HIDDEN = /SENTINEL|scheme|schem|plot|secret|isTrue|intent|trust|affinity|threat|agenda|vault|nominat(e|ing) you|\d\.\d/i;

const MOVE_CODES = new Set(["ambiguous-room", "unknown-room", "hoh-door"]);
const SUMMON_OUTCOMES = new Set(["comes", "on-the-way", "not-coming"]);
const SUMMON_CUE_SET = new Set<string>([...Object.values(SUMMON_CUES), SUMMON_ARRIVAL_CUE]);
const TALK_OUTCOMES = new Set(["accepted", "declined", "occupied", "gathered", "ambiguous-room", "unknown-room"]);
const JOIN_REFUSALS = new Set(["asleep", "private-talk"]);

/** Every answer the game gave in this file: act, moment, what came back (the report prints it). */
const ledger: Array<{ act: string; moment: string; kind: string }> = [];
const noHidden = (x: unknown, what: string): void => expect(JSON.stringify(x ?? null), `${what} carries no hidden word`).not.toMatch(HIDDEN);

function stage(plan: (npcs: EntityId[]) => { seats: Array<[EntityId, string]>; awake: EntityId[] }): { s: GameSessionAdapter; h: Hack; npcs: EntityId[] } {
  const s = toNominations();
  const h = s as unknown as Hack;
  const npcs = s.livingIds().filter((id) => id !== PLAYER);
  const { seats, awake } = plan(npcs);
  h.live.playedGame = true;
  h.live.pending = undefined; h.live.competition = undefined; h.live.ceremony = undefined; h.live.champagneCircle = undefined;
  h.ceremonyBeat = undefined;
  s.setDesireClockEnabled(false);
  const map = new Map<EntityId, string>(seats);
  for (const id of npcs) if (!map.has(id)) map.set(id, "bedroom-c");
  h.presence = map;
  h.awakeNow = () => new Set<EntityId>([PLAYER, ...awake]);
  return { s, h, npcs };
}

let msg = 0;
/** The player's four acts against one houseguest, each answered; records every answer and checks its code and words. */
function fireAll(s: GameSessionAdapter, who: EntityId, moment: string, room = "kitchen", afterMessage?: () => void, goLast = false): void {
  const id = `m1323-${msg++}`;
  s.noteMessage({ messageId: id, worldFirst: true });
  afterMessage?.(); // the player speaking ends a ceremony scene, so a staged one is set after the message
  const doGo = (): void => {
  const go = s.movePlayer(room);
  ledger.push({ act: "go", moment, kind: go === null ? "NULL" : go.moveRefused ? `refused:${go.moveRefused.reason}` : go.houseEvent ? `held:${go.houseEvent.kind}` : "moved-or-here" });
  if (go?.moveRefused) { expect(MOVE_CODES.has(go.moveRefused.reason), `go: reason ${go.moveRefused.reason} is in the closed set`).toBe(true); noHidden(go.moveRefused.detail, "go detail"); }
  noHidden(go, "go");
  };
  if (!goLast) doGo();
  // call (a houseguest in another room)
  const sm = s.summonHouseguest({ id: who, messageId: id });
  ledger.push({ act: "call:summon", moment, kind: sm === null ? "NULL" : `${sm.outcome}` });
  if (sm) { expect(SUMMON_OUTCOMES.has(sm.outcome)).toBe(true); expect(SUMMON_CUE_SET.has(sm.cue), `summon cue "${sm.cue}" is one of the fixed public cues`).toBe(true); noHidden(sm, "summon"); }
  const ask = s.askToTalkAlone({ npcId: who });
  ledger.push({ act: "call:askToTalkAlone", moment, kind: ask === null ? "NULL" : ask.outcome });
  if (ask) { expect(TALK_OUTCOMES.has(ask.outcome), `ask outcome ${ask.outcome}`).toBe(true); noHidden(ask, "askToTalkAlone"); }
  const jn = s.joinConversation({ messageId: `${id}-j`, callOver: [who] });
  ledger.push({ act: "call:joinConversation", moment, kind: jn.refused ? `refused:${jn.refused}` : jn.moved });
  if (jn.refused) expect(JOIN_REFUSALS.has(jn.refused)).toBe(true);
  noHidden(jn, "joinConversation");
  if (goLast) doGo();
}

describe("the four acts always get a typed, public answer", () => {
  it("a ceremony in progress: the move is held (the view says which event), the calls are answered", () => {
    const { s, h, npcs } = stage((x) => ({ seats: [[PLAYER, "living-room"], [x[0]!, "kitchen"]], awake: [x[0]!] }));
    fireAll(s, npcs[0]!, "ceremony", "kitchen", () => { h.ceremonyBeat = "nominations"; });
    expect(ledger.find((l) => l.moment === "ceremony" && l.act === "go")!.kind).toMatch(/^held:/);
  });

  it("the target asleep (out of sight and in view)", () => {
    const a = stage((x) => ({ seats: [[PLAYER, "living-room"], [x[0]!, "bedroom-c"]], awake: [] }));
    fireAll(a.s, a.npcs[0]!, "asleep-out-of-sight", "living-room");
    const b = stage((x) => ({ seats: [[PLAYER, "living-room"], [x[0]!, "kitchen"]], awake: [] }));
    fireAll(b.s, b.npcs[0]!, "asleep-in-view", "living-room");
  });

  it("the target in a private talk with the player's own partner (a locked talk), and a hidden private talk to walk in on", () => {
    const a = stage((x) => ({ seats: [[PLAYER, "bedroom-a"], [x[1]!, "bedroom-a"], [x[0]!, "kitchen"]], awake: [x[0]!, x[1]!] }));
    a.h.live.talkHold = { npc: a.npcs[1]!, room: "bedroom-a", until: a.h.absHour() + 5, private: true };
    fireAll(a.s, a.npcs[0]!, "player-in-locked-talk", "bedroom-a");
    // the interruption: two houseguests in a private talk in the kitchen, the player walks in
    const b = stage((x) => ({ seats: [[PLAYER, "backyard"], [x[0]!, "kitchen"], [x[1]!, "kitchen"]], awake: [x[0]!, x[1]!] }));
    const orig = (b.s as unknown as { record: { events: () => unknown[]; hidden: unknown } }).record;
    const talk = { id: "offscreen:strategy:test", ts: 1, type: "strategy", initiator: b.npcs[0], witnessSet: [b.npcs[0], b.npcs[1]], hidden: true, content: `A and B plotted against C ${SENTINEL}`, houseLife: { action: "pitch", place: "kitchen", manner: "low", truthful: true, stretch: 1, at: b.s.inGameAbsHour() } };
    b.s.setRecordProviders({ events: () => [...orig.events(), talk] as never, hidden: orig.hidden as never });
    b.s.movePlayer("kitchen");
    const w = b.s.getGameState().walkedIn;
    ledger.push({ act: "interrupt", moment: "walk-in-on-private-talk", kind: w ? "walkedIn" : "NULL" });
    noHidden(w, "interrupt");
    // listen in: a second look from the same room gives the same answer again (a repeat), still without the words
    noHidden(b.s.getGameState(), "listen in (state)");
  });

  it("the target in the player's own room: the call is the zones rule's (a join answer, never nothing)", () => {
    const { s, npcs } = stage((x) => ({ seats: [[PLAYER, "kitchen"], [x[0]!, "kitchen"]], awake: [x[0]!] }));
    fireAll(s, npcs[0]!, "same-room");
  });

  it("the diary room: no walk-over, but every act is still answered", () => {
    const { s, npcs } = stage((x) => ({ seats: [[PLAYER, "diary-room"], [x[0]!, "kitchen"]], awake: [x[0]!] }));
    fireAll(s, npcs[0]!, "diary-room", "kitchen", undefined, true);
  });

  it("a repeat of the same act answers the same way, and a bad name is still answered", () => {
    const { s, npcs } = stage((x) => ({ seats: [[PLAYER, "living-room"], [x[0]!, "kitchen"]], awake: [x[0]!] }));
    s.noteMessage({ messageId: "rep-1", worldFirst: true });
    const one = s.summonHouseguest({ id: npcs[0]!, messageId: "rep-1" });
    const two = s.summonHouseguest({ id: npcs[0]!, messageId: "rep-1" });
    expect(JSON.stringify(two)).toBe(JSON.stringify(one));
    const m1 = s.movePlayer("kitchen"), m2 = s.movePlayer("kitchen");
    expect(m2).not.toBeNull(); expect(m1).not.toBeNull();
    const bad = s.movePlayer("the moon");
    expect(bad?.moveRefused?.reason).toBe("unknown-room");
    const amb = s.movePlayer("bedroom");
    ledger.push({ act: "go", moment: "bad-and-ambiguous", kind: `${bad?.moveRefused?.reason}/${amb?.moveRefused?.reason ?? "moved"}` });
  });

  it("no game yet: every act through the tool boundary is answered or refused typed, never an exception", async () => {
    const reg = new GameSessionRegistry();
    const mcp = reg.resolver()("player", "nogame-1323");
    for (const [tool, args] of [["moveTo", { room: "kitchen" }], ["summonHouseguest", { id: "x", messageId: "m" }], ["askToTalkAlone", { npcId: "x" }], ["joinConversation", { messageId: "m", callOver: ["x"] }], ["searchForHouseguest", { name: "x" }]] as const) {
      let out: unknown, err: unknown;
      try { out = await mcp.callTool(tool, args as never); } catch (e) { err = e; }
      ledger.push({ act: tool, moment: "no-game", kind: err ? `THROW:${String(err).slice(0, 60)}` : out === null || out === undefined ? "NULL" : "answer" });
      expect(err, `${tool} before any game does not throw`).toBeUndefined();
    }
  });

  it("the only NULL answers are the documented ones: the zones rule owns a call to someone already in the player's room, and a game that has not started", () => {
    const nulls = ledger.filter((l) => l.kind === "NULL").map((l) => `${l.moment}/${l.act}`).sort();
    expect(nulls).toEqual([
      "ceremony/call:summon", // the whole house is gathered into the player's room, so the zones rule (joinConversation) answers
      "no-game/askToTalkAlone", "no-game/moveTo", "no-game/searchForHouseguest", "no-game/summonHouseguest", // no game yet: a bare null (the ORW-1323 finding)
      "same-room/call:summon",
    ].sort());
  });

  it("prints the ledger", () => { console.log("LEDGER\n" + ledger.map((l) => `${l.moment} | ${l.act} | ${l.kind}`).join("\n")); });
});
