import { describe, it, expect, afterEach } from "vitest";
import { GameSessionAdapter } from "../../src/adapters/engine/GameSessionAdapter";
import { GameSessionRegistry } from "../../src/composition/registry";
import { resolvePending } from "../../features/support/answerPending";
import { PLAYER } from "../../src/domain/ids";
import { PULL_AWAY, boldnessOf, partnerGoesWith, pullAwayWill } from "../../src/engine/talkWalkIn";

/**
 * ORW-1603 (ORW-1535 slice 2): a houseguest bonded to the player's talk partner, who reads the player as a danger to that bond, can come to take the partner away. Rare, once per talk, shown; the partner decides from
 * their own reads of the two; if they go the engine moves them and the player saw it; if they stay the one who asked notes it (hidden). The player may object (askForPrivacy). Roles only.
 */
describe("ORW-1603: the pure rules", () => {
  it("only one bonded to the partner and worried about the player comes, the bold far more than the shy", () => {
    const bold = boldnessOf("hothead", "aggressive"), shy = boldnessOf("peacemaker", "under-the-radar");
    expect(pullAwayWill({ bonded: false, worry: 0.9, boldness: bold }, 0)).toBe(false);
    expect(pullAwayWill({ bonded: true, worry: PULL_AWAY.worryAt - 0.01, boldness: bold }, 0)).toBe(false);
    expect(pullAwayWill({ bonded: true, worry: 0.9, boldness: bold }, 0.1)).toBe(true);
    expect(PULL_AWAY.base * shy * shy).toBeLessThan(0.01);
    expect(PULL_AWAY.base * bold * bold).toBeLessThanOrEqual(PULL_AWAY.base);
  });
  it("the partner goes only when they lean to the one asking more than to the player; a tie stays; the player's objection counts for the player", () => {
    expect(partnerGoesWith({ towardPlayer: 0.2, towardPuller: 0.1, objected: false })).toBe(false);
    expect(partnerGoesWith({ towardPlayer: 0.1, towardPuller: 0.1, objected: false })).toBe(false);
    expect(partnerGoesWith({ towardPlayer: 0, towardPuller: 0.1, objected: false })).toBe(true);
    expect(partnerGoesWith({ towardPlayer: 0, towardPuller: 0.1, objected: true })).toBe(false);
  });
});

type S = any;
afterEach(() => GameSessionAdapter.setTimeOfDayEnabled(false));
type Lean = "puller" | "player" | "slight-puller";
const step = (s: S): void => { const v = s.advanceGame(); if (v.pending) resolvePending(v.pending, (req) => void s.submitDecision(req)); };
const set = (s: S, a: string, b: string, v: Record<string, number>): void => { Object.assign(s.rel.edge(a, b), v); };

/** A played seed, the player in a granted private word with one houseguest, and one other houseguest (`puller`) made bold, bonded to the partner and worried about the player. The partner's own reads are set by `lean`. */
function talk(seed: number, n: number): { s: S; partner: string; puller: string; events: () => S[] } | null {
  const box = new GameSessionRegistry().sandboxFor(`orw1603-${n}-${seed}`) as S;
  const s = box.session as S;
  GameSessionAdapter.setTimeOfDayEnabled(true);
  s.createCharacter({ playerName: "P", seed });
  s.setPerConversationClockEnabled(true); s.setHangOutEnabled(true);
  let quiet = false; // past the first HOH, at a moment with nothing due (as ORW-1535's slice 1 test parks the session)
  for (let i = 0; i < 800 && !quiet; i++) { step(s); const st = s.getGameState(); quiet = !!st.daySchedule && st.daySchedule.due === false && !st.pending && s.live.hoh !== undefined; }
  if (!quiet) return null;
  s.noteMessage({ messageId: "m0" }); // a person is playing
  const w = s.whereabouts();
  if (!w || w.houseEvent || !w.present?.length) return null;
  const partner = w.present[0].id as string;
  if (s.askToTalkAlone({ npcId: partner, private: true })?.outcome !== "accepted" || !s.live.talkHold?.private) return null;
  const up = s.awakeNow();
  const puller = (s.livingIds() as string[]).find((x) => x !== PLAYER && x !== partner && (!up || up.has(x)) && s.presence.get(x) !== "diary-room" && s.roomAccessFor(s.live.talkHold.room, x) === "open");
  if (!puller) return null;
  const orig = s.agendaCharacterOf.bind(s);
  s.agendaCharacterOf = (id: string) => (id === puller ? { ...orig(id), archetype: "hothead", strategyStyle: "aggressive" } : orig(id));
  return { s, partner, puller, events: () => box.engine.events.queryAll() };
}
function lean(s: S, partner: string, puller: string, how: Lean): void {
  set(s, puller, partner, { affinity: 0.9, trust: 0.8 });
  set(s, puller, PLAYER, { threat: 0.85, trust: 0.2 });
  const hi = { trust: 0.85, affinity: 0.85, threat: 0.1 }, lo = { trust: 0.3, affinity: 0.3, threat: 0.6 };
  if (how === "puller") { set(s, partner, puller, hi); set(s, partner, PLAYER, lo); }
  else if (how === "player") { set(s, partner, PLAYER, hi); set(s, partner, puller, lo); }
  else { set(s, partner, puller, { trust: 0.6, affinity: 0.6, threat: 0.3 }); set(s, partner, PLAYER, { trust: 0.55, affinity: 0.55, threat: 0.3 }); }
}
/** One player message through the world-first settle (the path the live game takes), the talk kept up. */
function message(s: S, id: string, partner: string): { facts: S; board: S } {
  s.noteMessage({ messageId: id, worldFirst: true });
  const facts = s.turnFacts({ snapshotId: s.settleWorld({ messageId: id, worldFirst: true }).snapshotId });
  const board = s.getGameState();
  if (s.live.talkHold?.npc === partner) s.noteConversationPartners([partner]);
  return { facts, board };
}
/** Messages until the puller asks for the partner (null when they never did on this seed). */
function untilAsked(t: { s: S; partner: string; puller: string; events: () => S[] }, how: Lean): { board: S } | null {
  for (let i = 0; i < 24; i++) {
    lean(t.s, t.partner, t.puller, how);
    const { board } = message(t.s, `a${i}`, t.partner);
    const p = t.s.live.talkPull;
    if (p) return p.npc === t.puller && p.outcome === undefined ? { board } : null;
    if (!t.s.live.talkHold) return null;
  }
  return null;
}

describe("ORW-1603: through played seeds", () => {
  it("(1) the partner's engine room changes only when the partner agreed, and the turn says who left with whom", () => {
    let went = 0, stayed = 0, n = 0;
    for (let seed = 1; seed < 60 && (went < 3 || stayed < 3); seed++) {
      const how: Lean = seed % 2 ? "puller" : "player";
      const t = talk(seed, n++);
        if (!t) continue;
      const asked = untilAsked(t, how);
      if (!asked) continue;
      const { s, partner, puller } = t;
      const room = s.live.talkPull.room;
      expect(asked.board.talkPull, "the ask is on the board, names only").toEqual({ puller: s.nameOf(puller), partner: s.nameOf(partner) });
      expect(s.presence.get(puller), "the one who asked came into the room").toBe(room);
      expect(s.presence.get(partner), "the partner has not moved yet").toBe(room);
      expect(s.live.talkHold.brokeIn, "once per talk").toBe(true);
      lean(s, partner, puller, how);
      const { facts, board } = message(s, "answer", partner);
      const out = s.live.talkPull?.outcome;
      expect(out, `seed ${seed}: answered`).toBeDefined();
      if (out === "went") {
        went++;
        expect(how, "only a partner who leans to the one asking goes").toBe("puller");
        expect(s.presence.get(partner)).not.toBe(room);
        expect(s.presence.get(puller), "they left together").toBe(s.presence.get(partner));
        expect(board.talkPull).toEqual({ puller: s.nameOf(puller), partner: s.nameOf(partner), outcome: "went" });
        const dep = facts.mustVoice.filter((m: S) => m.kind === "departure").map((m: S) => m.id);
        expect(dep, "both exits are must-voice").toEqual(expect.arrayContaining([partner, puller]));
        expect(facts.here, "the turn's facts no longer place them in the room (the presence rule reads these)").not.toContain(partner);
        expect(facts.here).not.toContain(puller);
        const left = t.events().find((e: S) => String(e.content).includes("left the player's talk with"));
        expect(left, "the exit is a recorded event").toBeDefined();
        expect([...left.witnessSet]).toEqual(expect.arrayContaining([PLAYER, partner, puller]));
        expect(left.hidden, "the player saw it: not secret").not.toBe(true);
      } else {
        stayed++;
        expect(s.presence.get(partner), "a partner who did not agree is where they were").toBe(room);
        expect(board.talkPull.outcome).toBe("stayed");
      }
    }
    expect(went, "a partner who leans to the one asking went with them").toBeGreaterThan(0);
    expect(stayed, "a partner who leans to the player stayed").toBeGreaterThan(0);
  }, 600_000);

  it("(2) a partner with a stronger bond to the player than to the one asking stays, and the talk goes on", () => {
    let asks = 0, n = 0;
    for (let seed = 1; seed < 60 && asks < 4; seed++) {
      const t = talk(seed, n++);
      if (!t) continue;
      if (!untilAsked(t, "player")) continue;
      asks++;
      const { s, partner, puller } = t;
      const room = s.live.talkPull.room;
      lean(s, partner, puller, "player");
      message(s, "answer", partner);
      expect(s.live.talkPull.outcome).toBe("stayed");
      expect(s.presence.get(partner)).toBe(room);
      expect(s.live.talkHold?.npc, "the talk goes on").toBe(partner);
      lean(s, partner, puller, "player");
      message(s, "after", partner);
      expect(s.live.talkPull, "told once, then cleared").toBeUndefined();
      expect(s.presence.get(partner)).toBe(room);
    }
    expect(asks).toBeGreaterThan(0);
  }, 600_000);

  it("(3) after a refusal the one who asked reads the partner worse (hidden: no number reaches the board or the lever's answer)", () => {
    let refusals = 0, n = 0;
    for (let seed = 1; seed < 60 && refusals < 3; seed++) {
      const t = talk(seed, n++);
      if (!t) continue;
      if (!untilAsked(t, "player")) continue;
      const { s, partner, puller } = t;
      lean(s, partner, puller, "player");
      const before = { ...s.rel.edge(puller, partner) };
      message(s, "answer", partner);
      if (s.live.talkPull?.outcome !== "stayed") continue;
      refusals++;
      const after = s.rel.edge(puller, partner);
      expect(after.trust).toBeLessThan(before.trust);
      expect(after.affinity).toBeLessThan(before.affinity);
      const shown = JSON.stringify(s.getGameState().talkPull);
      expect(shown).not.toMatch(/\d/);
      expect(Object.keys(s.getGameState().talkPull).sort()).toEqual(["outcome", "partner", "puller"]);
    }
    expect(refusals).toBeGreaterThan(0);
  }, 600_000);

  it("the player's objection counts: a partner who leans only slightly to the one asking stays when the player objects (askForPrivacy), and the answer says so with names only", () => {
    let wentUnopposed = 0, n = 0;
    for (let seed = 1; seed < 60 && wentUnopposed < 2; seed++) { // the control: the same lean with no objection goes
      const t = talk(seed, n++);
      if (!t || !untilAsked(t, "slight-puller")) continue;
      lean(t.s, t.partner, t.puller, "slight-puller");
      message(t.s, "answer", t.partner);
      if (t.s.live.talkPull?.outcome === "went") wentUnopposed++;
    }
    expect(wentUnopposed, "unopposed, a partner leaning slightly to the one asking goes").toBeGreaterThan(0);
    let objected = 0;
    for (let seed = 1; seed < 60 && objected < 3; seed++) {
      const t = talk(seed, n++);
      if (!t) continue;
      if (!untilAsked(t, "slight-puller")) continue;
      const { s, partner, puller } = t;
      const room = s.live.talkPull.room;
      lean(s, partner, puller, "slight-puller");
      const r = s.askForPrivacy({ npcIds: [puller] });
      objected++;
      expect(r.pull).toEqual({ puller: s.nameOf(puller), partner: s.nameOf(partner), outcome: "stayed" });
      expect(s.presence.get(partner)).toBe(room);
      expect(s.live.talkPull.objected).toBe(true);
    }
    expect(objected).toBeGreaterThan(0);
  }, 600_000);
});
