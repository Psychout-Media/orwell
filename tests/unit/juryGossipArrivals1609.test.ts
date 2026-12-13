import { describe, it, expect } from "vitest";
import { GameSessionRegistry } from "../../src/composition/registry";
import type { GameEvent } from "../../src/domain/event";
import { PLAYER, type EntityId } from "../../src/domain/ids";

/**
 * ORW-1609 review (#4323) - jury gossip's newcomers, driven on the engine's own jury-gossip pass with the jury-house knowledge and record (no season played; the order of the
 * arrivals is set the way the engine stamps it). (1) A double eviction seats two newcomers at once: BOTH bring the house's news, one stretch each, in seat order (the earlier in
 * eviction order first), so the earlier one's reads spread too. (2) A save from before jury gossip existed already has jurors seated and no `juryGossip`: those seats are a baseline that
 * never tells and is not caught up; only a newcomer after the load tells. Deterministic: no rng is drawn to pick a teller. Roles only.
 */
type Any = any;
/** Seat these jurors (the eviction order, all of them jurors). */
const seat = (s: Any, ids: EntityId[]): void => { s.live.evictionOrder = [...ids]; s.live.jurorIds = [...ids]; };

function setup() {
  const reg = new GameSessionRegistry();
  const sb = reg.sandboxFor("jury-gossip-arrivals");
  const s = sb.session as Any;
  s.createCharacter({ playerName: "The Player", seed: 5 });
  s.setJuryHouseEnabled(true);
  s.live.playedGame = true;
  const npcs: EntityId[] = s.house.npcs.map((n: Any) => n.id);
  s.rel.edge = () => ({ trust: 0.5, affinity: 0.95, threat: 0 }); // every pair of jurors is close enough to talk
  let n = 0;
  const line = (content: string): void => {
    const e: GameEvent = { id: `season:review-${n++}`, ts: 0, type: "house-event", initiator: "host" as EntityId, witnessSet: [PLAYER], hidden: false, content } as GameEvent;
    sb.engine.events.record(e);
  };
  const read = (holder: EntityId, i: number): void => {
    sb.engine.knowledge.seedBelief(holder, { content: `a house read the juror held, number ${i}`, factId: `review-read:${holder}:${i}`, confidence: 0.9 }, "witnessed");
  };
  const told = (holder: EntityId, teller: EntityId) => sb.engine.knowledge.knownTo(holder).filter((f: Any) => f.pathway === `told-by:${teller}`);
  return { sb, s, npcs, line, read, told };
}

describe("ORW-1609 review: a double eviction - both newcomers tell, the earlier first", () => {
  it("each of two jurors seated by one beat brings the news in its own stretch, and the earlier one's reads spread", () => {
    const { sb, s, npcs, line, read, told } = setup();
    const [first, earlier, later] = [npcs[0]!, npcs[1]!, npcs[2]!];
    for (let i = 0; i < 6; i++) { read(earlier, i); read(later, i); }
    seat(s, []);
    s.stampJurySeats(); // the game's first commit: nobody seated yet
    seat(s, [first]);
    s.stampJurySeats();
    line("The house voted out a houseguest at the eviction.");
    line("A new Head of Household was crowned.");
    seat(s, [first, earlier, later]); // the double eviction: both seated by one beat
    s.stampJurySeats();
    const jurors = [first, earlier, later];
    s.juryGossip(sb.engine.events, sb.engine.knowledge, jurors);
    expect(s.live.juryGossip.told, "the first stretch is the earlier newcomer's").toContain(earlier);
    expect(told(first, earlier).some((f: Any) => f.factId.startsWith("jury-news:")), "the earlier newcomer told the seated juror the news").toBe(true);
    s.juryGossip(sb.engine.events, sb.engine.knowledge, jurors);
    expect(s.live.juryGossip.told, "the second stretch is the later newcomer's").toContain(later);
    const spreadFromEarlier = jurors.filter((h) => h !== earlier).flatMap((h) => told(h, earlier)).filter((f: Any) => f.factId.startsWith(`review-read:${earlier}:`));
    expect(spreadFromEarlier.length, "the earlier newcomer's own reads spread").toBeGreaterThan(0);
  });
});

describe("ORW-1609 review: a save from before jury gossip", () => {
  it("the jurors already seated are a baseline that never tells and is not caught up; only the newcomer tells", () => {
    const { sb, s, npcs, line, read, told } = setup();
    const [old1, old2, newcomer] = [npcs[0]!, npcs[1]!, npcs[2]!];
    for (let i = 0; i < 6; i++) { read(old1, i); read(old2, i); read(newcomer, i); }
    line("Earlier in the season, a houseguest was voted out.");
    seat(s, [old1, old2]);
    delete s.live.juryGossip; // the save predates the feature
    s.stampJurySeats(); // the first commit after the load
    line("The house voted out a houseguest at the eviction.");
    seat(s, [old1, old2, newcomer]);
    s.stampJurySeats();
    const jurors = [old1, old2, newcomer];
    for (let k = 0; k < 3; k++) s.juryGossip(sb.engine.events, sb.engine.knowledge, jurors);
    for (const old of [old1, old2]) {
      // (relaying the newcomer's read on is ordinary gossip; what a baseline seat never does is bring news or start its own reads)
      for (const h of jurors) {
        expect(told(h, old).filter((f: Any) => f.factId.startsWith("jury-news:")), "a juror seated before the load never brings news").toEqual([]);
        expect(sb.engine.knowledge.knownTo(h).filter((f: Any) => h !== old && f.factId?.startsWith(`review-read:${old}:`)), "a juror seated before the load never starts their reads").toEqual([]);
      }
      expect(sb.engine.knowledge.knownTo(old).some((f: Any) => f.factId?.startsWith("jury-news:")), "a baseline seat is not caught up on the news").toBe(false);
    }
    expect(s.live.juryGossip.told).toContain(newcomer);
    expect([old1, old2].flatMap((h) => told(h, newcomer)).length, "the newcomer's reads reach the jurors seated before them").toBeGreaterThan(0);
  });
});

describe("ORW-1609 review: what a newcomer never starts spreading", () => {
  it("the Diary Room class, a sealed ballot attribution, a reputation belief, a jury-house lineage and a canary never leave the newcomer", () => {
    const { sb, s, npcs, told } = setup();
    const [first, newcomer] = [npcs[0]!, npcs[1]!];
    const kn = sb.engine.knowledge;
    const excluded = [
      kn.seedBelief(newcomer, { content: "what the player said in the Diary Room", factId: "review-excluded:diary" }, "diary-room"),
      kn.seedBelief(newcomer, { content: "a named houseguest voted the newcomer out", factId: `traitors-fury:blame:${newcomer}:review` }, `jury-house:blame:${newcomer}`),
      kn.seedBelief(newcomer, { content: "a houseguest keeps their word", factId: "reliable:review" }, "witnessed"),
      kn.seedBelief(newcomer, { content: "an older jury-house lineage", factId: "jury-news:review" }, "witnessed"),
      kn.seedBelief(newcomer, { content: "a canary line", factId: "canary:review" }, "witnessed"),
    ].map((f: Any) => f.factId as string);
    kn.seedBelief(newcomer, { content: "an ordinary house read the newcomer held", factId: "review-read:ordinary" }, "witnessed");
    seat(s, []);
    s.stampJurySeats();
    seat(s, [first]);
    s.stampJurySeats();
    seat(s, [first, newcomer]);
    s.stampJurySeats();
    s.juryGossip(sb.engine.events, kn, [first, newcomer]);
    expect(s.live.juryGossip.told).toContain(newcomer);
    const reached = kn.knownTo(first).map((f: Any) => f.factId);
    expect(reached, "the ordinary read is the one that spread (so the pass ran)").toContain("review-read:ordinary");
    for (const id of excluded) expect(reached, `${id} reached a listener`).not.toContain(id);
    expect(told(first, newcomer).every((f: Any) => !excluded.includes(f.factId))).toBe(true);
  });
});
