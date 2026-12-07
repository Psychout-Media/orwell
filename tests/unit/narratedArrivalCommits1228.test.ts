import { advancePremiere } from "../support/premiereAdvance";
import { describe, it, expect } from "vitest";
import { GameSessionRegistry } from "../../src/composition/registry";
import { GameSessionAdapter } from "../../src/adapters/engine/GameSessionAdapter";
import { PLAYER } from "../../src/domain/ids";

/**
 * ORW-1228 (Ryne 12-01, session e0639534): the narrator walked a houseguest into the player's empty bedroom and voiced them asking the player something. The front end recorded the arrival through
 * `recordHouseguestMove`; the engine then has to KEEP it: on the premiere tour the placement used to re-place every houseguest on a message, so the houseguest the player was talking to vanished and
 * someone else answered. Location is bidirectional: the story and the engine both move people, one record. Roles only. Passes with or without the ORW-1220 tour change (#3543).
 */
type Internals = { presence: Map<string, string>; presenceBase: Map<string, string> | null; live: { premiereEntrance: { order: string[]; arrived: number; playerPos: number } }; awakeNow(): Set<string> | null };
let n = 0;
function start(seed: number): GameSessionAdapter {
  const s = new GameSessionRegistry().sandboxFor(`t1228-${n++}`).session as GameSessionAdapter;
  s.setPremiereEntrancesEnabled(true);
  s.setBedRushEnabled(true);
  s.setHouseTourEnabled(true);
  s.createCharacter({ playerName: "P", seed });
  s.noteMessage({ messageId: "m0" });
  return s;
}
const seedWithLateArrivals = (): number => [3, 5, 7, 9, 11, 13, 17, 19, 23].find((x) => { const pe = (start(x) as unknown as Internals).live.premiereEntrance; return pe.playerPos >= 3 && pe.playerPos < pe.order.length - 3; })!;
function onTour() {
  const s = start(seedWithLateArrivals());
  const i = s as unknown as Internals;
  const pe = i.live.premiereEntrance;
  for (let k = 0; k < 30 && pe.arrived <= pe.playerPos; k++) advancePremiere(s);
  s.whereabouts();
  const inside = pe.order.slice(0, pe.arrived).filter((id) => id !== PLAYER);
  i.presence.set(PLAYER, "bathroom"); i.presenceBase?.set(PLAYER, "bathroom"); // the player is in an empty room (ORW-1524: the bedrooms are locked this night)
  return { s, i, pe, inside };
}
const here = (s: GameSessionAdapter): string[] => (s.whereabouts() as unknown as { present: { id: string }[] }).present.map((p) => p.id);

describe("ORW-1228: a narrated arrival into the player's room commits and sticks", () => {
  it("on the tour the houseguest the story walked in is still there for every following message (so they answer)", () => {
    const { s, i, inside } = onTour();
    const darren = inside[0]!;
    i.presence.set(darren, "living-room");
    expect(s.recordHouseguestMove(darren, "bathroom").status).toBe("moved");
    for (let m = 1; m <= 5; m++) {
      s.noteMessage({ messageId: `a${m}`, withIds: [darren] } as { messageId: string }); // the talk goes on: the scene fold of the last reply names them, as the front end announces it
      expect(here(s), `message ${m}`).toContain(darren);
      expect(i.presence.get(darren), `message ${m}`).toBe("bathroom");
    }
  });
  it("also while the house is still gathering (an arrival is still to come)", () => {
    const { s, i, pe, inside } = onTour();
    expect(pe.arrived).toBeLessThan(pe.order.length);
    const darren = inside[1]!;
    expect(s.recordHouseguestMove(darren, "bathroom").status).toBe("moved");
    advancePremiere(s); s.whereabouts(); // another arrival walks in
    s.noteMessage({ messageId: "b1" });
    expect(here(s)).toContain(darren);
    expect(i.presence.get(darren)).toBe("bathroom");
  });
});

describe("ORW-1228: the engine's hard reasons still refuse the arrival (negative controls)", () => {
  it("an asleep houseguest is not committed", () => {
    const { s, i, inside } = onTour();
    const sleeper = inside[0]!;
    i.presence.set(sleeper, "kitchen");
    i.awakeNow = () => new Set<string>([PLAYER, ...inside.filter((x) => x !== sleeper)]);
    expect(s.recordHouseguestMove(sleeper, "bathroom").status).toBe("illegal");
    expect(i.presence.get(sleeper)).not.toBe("bathroom");
  });
  it("a houseguest the premiere has not let in yet is not committed", () => {
    const { s, i, pe } = onTour();
    const late = pe.order[pe.arrived]!;
    expect(late).not.toBe(PLAYER);
    i.presence.set(late, "kitchen");
    expect(s.recordHouseguestMove(late, "bathroom").status).toBe("illegal");
    expect(i.presence.get(late)).not.toBe("bathroom");
  });
  it("a houseguest production has called to the Diary Room is not committed", () => {
    const { s, i, inside } = onTour();
    const called = inside[2]!;
    i.presence.set(called, "diary-room");
    expect(s.recordHouseguestMove(called, "bathroom").status).toBe("illegal");
    expect(i.presence.get(called)).not.toBe("bathroom");
  });
  it("an unknown id is not committed", () => {
    const { s } = onTour();
    expect(s.recordHouseguestMove("npc:999", "bathroom").status).toBe("illegal");
  });
});
