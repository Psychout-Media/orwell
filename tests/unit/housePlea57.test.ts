import { describe, it, expect } from "vitest";
import { GameSessionAdapter } from "../../src/adapters/engine/GameSessionAdapter";
import { GameSessionRegistry } from "../../src/composition/registry";
import { PLAYER, type EntityId } from "../../src/domain/ids";

/** ORW-57: a house meeting that accuses nobody - the caller speaks about where they stand. Roles only. */
type Any = any; // eslint-disable-line @typescript-eslint/no-explicit-any

function season() {
  const s = new GameSessionRegistry().sandboxFor(`plea-${Math.random()}`).session as GameSessionAdapter;
  s.setNpcBeliefsEnabled(true);
  s.createCharacter({ playerName: "The Player", seed: 7 });
  const x = s as unknown as Any;
  x.live.playedGame = true;
  const npcs = s.livingIds().filter((id) => id !== PLAYER) as EntityId[];
  return { s, x, npcs };
}
const line = (s: GameSessionAdapter) => s.getMomentPrompt({}).systemPrompt.split("\n").find((l) => l.includes("HOUSE MEETING"));

describe("a house meeting that is not an accusation (ORW-57)", () => {
  it("the player gathers the house with nobody accused: everyone hears, reads move by who they are, and the week's meeting is spent", () => {
    const { s, x, npcs } = season();
    const [warm, cold] = npcs as [EntityId, EntityId];
    x.rel.edge(warm, PLAYER).trust = 0.9; x.rel.edge(warm, PLAYER).affinity = 0.9;
    x.rel.edge(cold, PLAYER).trust = 0.1; x.rel.edge(cold, PLAYER).affinity = 0.1; x.rel.edge(cold, PLAYER).threat = 0.3;
    const before = x.rel.edge(cold, PLAYER).threat;
    s.resolvePlayerMove({ text: "Everyone, living room. I want to say why I should stay.", meeting: {} });
    const plea = x.live.housePleas[0];
    expect(plea.caller).toBe(PLAYER);
    expect(plea.attendees).toEqual(expect.arrayContaining([PLAYER, warm, cold]));
    expect(x.rel.edge(warm, PLAYER).trust).toBeGreaterThan(0.9);
    expect(x.rel.edge(cold, PLAYER).threat).toBeGreaterThan(before);
    expect(line(s)).toMatch(/nobody is accused/);
    expect(s.holdHouseMeeting({ caller: warm, accused: cold, claim: { kind: "lying-about", subject: cold } }), "one meeting a week").toBeUndefined();
  });

  it("a nominee the voters are colder on may call one, once the block is set; never on the player's behalf", () => {
    let called = 0;
    for (let day = 1; day <= 30 && !called; day++) {
      const { x, npcs } = season();
      const [hoh, a, b] = npcs as [EntityId, EntityId, EntityId];
      x.live.beat = "eviction"; x.live.hoh = hoh; x.live.nominees = [a, b]; x.live.dayNumber = day;
      for (const v of npcs.slice(3)) { x.rel.edge(v, a).affinity = 0.1; x.rel.edge(v, b).affinity = 0.8; }
      x.nomineeMakesTheirCase(`1:${day}`);
      const p = x.live.housePleas?.[0];
      if (p) { called++; expect(p.caller).toBe(a); }
    }
    expect(called).toBe(1);
    const { x, npcs } = season();
    x.live.beat = "eviction"; x.live.hoh = npcs[0]; x.live.nominees = [PLAYER, npcs[1]];
    for (const v of npcs.slice(2)) x.rel.edge(v, PLAYER).affinity = 0;
    for (let day = 1; day <= 30; day++) x.nomineeMakesTheirCase(`1:${day}`);
    expect(x.live.housePleas ?? []).toHaveLength(0);
  });
});
