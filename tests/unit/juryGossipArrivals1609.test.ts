import { describe, it, expect } from "vitest";
import { GameSessionRegistry } from "../../src/composition/registry";
import type { GameEvent } from "../../src/domain/event";
import { PLAYER, type EntityId } from "../../src/domain/ids";
import { tellerHoldsItSealed } from "../support/juryGossipChecks";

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
  return { reg, sb, s, npcs, line, read, told };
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

// ── review of #4323 / #4335 (round 2) ──

describe("ORW-1609 review: a double eviction - the second newcomer starts their OWN reads", () => {
  it("what the first newcomer told the second a stretch ago is never the second one's starting read", () => {
    const { sb, s, npcs, line, read, told } = setup();
    const kn = sb.engine.knowledge;
    const [first, earlier, later] = [npcs[0]!, npcs[1]!, npcs[2]!];
    for (let i = 0; i < 4; i++) read(later, i); // the later newcomer's own house reads
    seat(s, []);
    s.stampJurySeats();
    seat(s, [first]);
    s.stampJurySeats();
    line("The house voted out a houseguest at the eviction.");
    seat(s, [first, earlier, later]); // the double eviction
    s.stampJurySeats();
    const jurors = [first, earlier, later];
    s.juryGossip(sb.engine.events, kn, jurors); // stretch 1: the earlier newcomer's
    // what the earlier newcomer's stretch left with the later one and not with the first juror (the case the review names): newer than every read of the later newcomer's own
    for (let i = 0; i < 4; i++) kn.transmitGossip(earlier, later, { content: `something the earlier newcomer said, number ${i}`, factId: `review-relay:${earlier}:${i}`, confidence: 0.8, source: earlier, hops: 1, distortion: 0 }, `told-by:${earlier}`);
    s.juryGossip(sb.engine.events, kn, jurors); // stretch 2: the later newcomer's
    expect(s.live.juryGossip.told).toContain(later);
    const fromLater = [first, earlier].flatMap((h) => told(h, later)).map((f: Any) => f.factId as string);
    expect(fromLater.filter((id) => id.startsWith(`review-relay:${earlier}:`)), "the later newcomer never starts what they were told in the jury house").toEqual([]);
    expect(fromLater.filter((id) => id.startsWith(`review-read:${later}:`)).length, "the later newcomer's own reads start spreading").toBeGreaterThan(0);
  });
});

describe("ORW-1609 review: an old save loaded just before an eviction", () => {
  it("the baseline is the jurors seated in the save, set when it loads; the juror the first commit seats tells and later hears", () => {
    const { reg, s, npcs, line, read } = setup();
    const [old1, old2, newcomer, next] = [npcs[0]!, npcs[1]!, npcs[2]!, npcs[3]!];
    for (let i = 0; i < 4; i++) { read(old1, i); read(old2, i); read(newcomer, i); read(next, i); }
    line("Earlier in the season, a houseguest was voted out.");
    seat(s, [old1, old2]);
    delete s.live.juryGossip; // the save predates jury gossip: jurors seated, no record
    const saved = JSON.parse(JSON.stringify(reg.snapshot("jury-gossip-arrivals")));
    expect(saved.live.juryGossip).toBeUndefined();
    const back = new GameSessionRegistry().restore("jury-gossip-arrivals", saved); // the load (the registry's restore runs the baseline hook)
    const r = back.session as Any;
    r.rel.edge = () => ({ trust: 0.5, affinity: 0.95, threat: 0 });
    expect([...(r.live.juryGossip?.baseline ?? [])].sort(), "the baseline is the jurors seated in the save, set at the load").toEqual([old1, old2].sort());
    const kn = back.engine.knowledge;
    const toldBy = (h: string, t: string) => kn.knownTo(h).filter((f: Any) => f.pathway === `told-by:${t}`);
    back.engine.events.record({ id: "season:review-load-1", ts: 0, type: "house-event", initiator: "host", witnessSet: [PLAYER], hidden: false, content: "The house voted out a houseguest at the eviction." } as Any);
    seat(r, [old1, old2, newcomer]); // the first commit after the load is an eviction
    r.stampJurySeats();
    expect(r.live.juryGossip.baseline, "the newcomer is not swept into the baseline").not.toContain(newcomer);
    r.juryGossip(back.engine.events, kn, [old1, old2, newcomer]);
    expect(r.live.juryGossip.told).toContain(newcomer);
    expect([old1, old2].flatMap((h) => toldBy(h, newcomer)).length, "the newcomer tells").toBeGreaterThan(0);
    back.engine.events.record({ id: "season:review-load-2", ts: 0, type: "house-event", initiator: "host", witnessSet: [PLAYER], hidden: false, content: "The house voted out another houseguest at the eviction." } as Any);
    seat(r, [old1, old2, newcomer, next]);
    r.stampJurySeats();
    r.juryGossip(back.engine.events, kn, [old1, old2, newcomer, next]);
    expect(toldBy(newcomer, next).some((f: Any) => f.factId?.startsWith("jury-news:")), "the newcomer hears the next arrival's news").toBe(true);
  });
});

describe("ORW-1609 review: the real-path sealed-attribution check can fail (tests/support/juryGossipChecks.ts)", () => {
  it("it finds a planted sealed attribution on the teller's own copy, and passes an ordinary read", () => {
    const { sb, npcs } = setup();
    const kn = sb.engine.knowledge, teller = npcs[0]!;
    kn.seedBelief(teller, { content: "a named houseguest voted the teller out", factId: "traitors-fury:blame:planted" }, `jury-house:blame:${teller}`);
    kn.seedBelief(teller, { content: "a lineage held under a blame pathway", factId: "planted:relabelled" }, `jury-house:blame:${teller}`);
    kn.seedBelief(teller, { content: "an ordinary house read", factId: "planted:ordinary" }, "witnessed");
    const knows = kn.knownTo(teller);
    expect(tellerHoldsItSealed(knows, "traitors-fury:blame:planted")).toBe(true);
    expect(tellerHoldsItSealed(knows, "planted:relabelled")).toBe(true);
    expect(tellerHoldsItSealed(knows, "planted:ordinary")).toBe(false);
  });
});
