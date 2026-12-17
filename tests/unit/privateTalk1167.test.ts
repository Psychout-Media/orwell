import { describe, it, expect } from "vitest";
import { GameSessionAdapter } from "../../src/adapters/engine/GameSessionAdapter";
import { GameSessionRegistry } from "../../src/composition/registry";
import { resolvePending } from "../../features/support/answerPending";
import { renderGameContext } from "../../src/engine/momentPrompts";
import { productionMinuteHasCome } from "../support/premiereAdvance";
import { isPrivateRoom, WALKABLE_ROOMS, type Room } from "../../src/domain/house";

/**
 * ORW-1167 (season 3 prod audit, 12-01; shapes only, no player text):
 *  case A (02:55Z): in a shared room with two houseguests, the player asked to go somewhere alone; nothing moved and a houseguest walked straight over. The engine now has the lever: the player goes off alone
 *    to an empty private room that is held closed (no tick, no narrated arrival, no approach), and the whereabouts and brief say ALONE.
 *  case B (04:17Z): a one-to-one the engine held (the ORW-1169 lock) still got a third houseguest "coming in": the brief allowed "an interruption the story shows". The brief now says nobody walks in, interrupts or overhears.
 *  control: a talk with two houseguests in the room stays a group: no lock, no private line, the plain EARSHOT line.
 */
type Live = { playedGame?: boolean; talkHold?: { npc: string; room: string; private: boolean; alone?: true } };
const liveOf = (s: GameSessionAdapter) => (s as unknown as { live: Live }).live;
const step = (s: GameSessionAdapter) => { productionMinuteHasCome(s); const v = s.advanceGame(); if (v.pending) resolvePending(v.pending, (req) => void s.submitDecision(req)); };
let n = 0;

/** A played game where the player stands in a shared (non-private) room `here` with exactly `company` houseguests, everyone else elsewhere. */
function inCompany(company: number): { s: GameSessionAdapter; here: Room; with: string[]; others: string[] } {
  for (let seed = 1; seed < 60; seed++) {
    const s = new GameSessionRegistry().sandboxFor(`orw1167-${n++}`).session as GameSessionAdapter;
    s.setPremiereEntrancesEnabled(true);
    s.setBedRushEnabled(false);
    s.createCharacter({ playerName: "P", seed });
    liveOf(s).playedGame = true;
    s.noteMessage({ messageId: "m1" });
    for (let i = 0; i < 80 && (s as unknown as { live: { premiereEntrance: { stage: string } } }).live.premiereEntrance.stage !== "done"; i++) step(s);
    for (let i = 0; i < 60 && s.whereabouts()?.houseEvent; i++) step(s);
    const w = s.whereabouts();
    if (!w || w.houseEvent || (w.present?.length ?? 0) < company) continue;
    { const pe = (s as unknown as { live: { premiereEntrance?: { stage: string } } }).live.premiereEntrance; if (pe && pe.stage !== "done") continue; } // ORW-1604: no private talk begins during the entrances, so a seed whose premiere did not finish is skipped
    const here = w.room as Room;
    if (isPrivateRoom(here)) continue;
    const occ = s.occupancy()! as unknown as Map<string, Room>;
    const keep = w.present!.slice(0, company).map((p) => p.id);
    const away = (WALKABLE_ROOMS as readonly Room[]).filter((r) => r !== here && !isPrivateRoom(r));
    const others: string[] = [];
    for (const id of [...occ.keys()]) {
      if (id === "player" || keep.includes(id)) continue;
      if (occ.get(id) === here || isPrivateRoom(occ.get(id)!)) occ.set(id, away[others.length % away.length]!);
      others.push(id);
    }
    return { s, here, with: keep, others };
  }
  throw new Error("no seed put the player in company in a shared room");
}

describe("ORW-1167 case A: 'go somewhere alone' (no one named) takes the player to an empty private room that stays closed", () => {
  it("the engine moves the player alone and holds the room; the whereabouts say ALONE", () => {
    const { s, here } = inCompany(2);
    const r = s.askToTalkAlone({ npcId: undefined as never, alone: true });
    expect(r?.outcome).toBe("accepted");
    const dest = r!.room as Room;
    expect(dest).not.toBe(here);
    expect(isPrivateRoom(dest)).toBe(true);
    const occ = s.occupancy()!;
    expect(occ.get("player" as never)).toBe(dest);
    expect([...occ].filter(([id, rm]) => id !== "player" && rm === dest)).toEqual([]);
    expect(liveOf(s).talkHold).toMatchObject({ room: dest, private: true, alone: true });
    expect(s.whereabouts()!.alone).toBe(true);
    expect(s.whereabouts()!.privateTalk).toBeUndefined();
  });
  it("nobody follows: a narrated arrival is refused and the movement tick keeps everyone out", () => {
    const { s, with: was } = inCompany(2);
    const dest = s.askToTalkAlone({ npcId: undefined as never, alone: true })!.room as Room;
    expect(s.recordHouseguestMove(was[0] as never, dest).status).toBe("illegal");
    for (let i = 0; i < 25; i++) s.presenceTick();
    expect([...s.occupancy()!].filter(([id, rm]) => id !== "player" && rm === dest)).toEqual([]);
  });
  it("the brief tells the narrator the player is alone and nobody comes over", () => {
    const { s } = inCompany(2);
    s.askToTalkAlone({ npcId: undefined as never, alone: true });
    const brief = renderGameContext(s.getGameState() as never);
    expect(brief).toContain("ALONE (engine truth)");
    expect(brief).toMatch(/Nobody follows, comes over, walks in/);
  });
  it("leaving the room ends it", () => {
    const { s, here } = inCompany(2);
    s.askToTalkAlone({ npcId: undefined as never, alone: true });
    s.movePlayer(here); // ORW-1300 slice 2: the move is typed (movePlayer), not read from words
    expect(s.whereabouts()!.alone).toBeUndefined();
  });
});

describe("ORW-1167 case B: a held one-to-one gets no third person in the brief", () => {
  it("the private-talk brief keeps the narrator from writing anyone in: only who the engine lists is there (ORW-1523: the room is not locked)", () => {
    const { s, with: [val] } = inCompany(1);
    s.noteConversationPartners([val as never], "strategy");
    expect(s.whereabouts()!.privateTalk?.with.id).toBe(val);
    const brief = renderGameContext(s.getGameState() as never);
    expect(brief).not.toMatch(/interruption the story shows/);
    const joined = s.whereabouts()!.privateTalk!.others ?? []; // ORW-1523: whoever the engine has walked in is named; nobody else may be written in
    if (joined.length === 0) {
      expect(brief).toContain("PRIVATE TALK (engine truth)");
      expect(brief).toMatch(/nobody else is in earshot right now/);
      expect(brief).toMatch(/write nobody else into the room unless the With-you list names them/);
    } else {
      expect(brief).toContain("PRIVATE TALK, JOINED (engine truth)");
      for (const o of joined) expect(brief).toContain(o.name);
    }
  });
  it("a private ask for one houseguest commits the lock the brief describes", () => {
    const { s, with: [val] } = inCompany(2);
    (s as unknown as { talkAloneConsent: () => boolean }).talkAloneConsent = () => true;
    const r = s.askToTalkAlone({ npcId: val as never, private: true });
    expect(r?.outcome).toBe("accepted");
    const dest = r!.room as Room;
    expect([...s.occupancy()!].filter(([id, rm]) => rm === dest).map(([id]) => id).sort()).toEqual(["player", val].sort());
    expect(s.whereabouts()!.privateTalk?.with.id).toBe(val);
    expect(renderGameContext(s.getGameState() as never)).not.toMatch(/interruption the story shows/);
  });
});

describe("ORW-1167 control: a group chat the player starts stays a group", () => {
  it("a scene with two houseguests in the room sets no lock, no private line and keeps the plain EARSHOT line", () => {
    const { s, with: two } = inCompany(2);
    s.noteConversationPartners(two as never);
    expect(liveOf(s).talkHold).toBeUndefined();
    const w = s.whereabouts()!;
    expect(w.privateTalk).toBeUndefined();
    expect(w.alone).toBeUndefined();
    const brief = renderGameContext(s.getGameState() as never);
    expect(brief).not.toContain("PRIVATE TALK (engine truth)");
    expect(brief).not.toContain("ALONE (engine truth)");
    expect(brief).toContain("EARSHOT: everyone else With you HEARS every word");
  });
});
