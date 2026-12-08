import { advancePremiere } from "../support/premiereAdvance";
import { describe, it, expect } from "vitest";
import { GameSessionRegistry } from "../../src/composition/registry";
import { GameSessionAdapter } from "../../src/adapters/engine/GameSessionAdapter";

/**
 * TC-1.12 (ORW-1278) with world first on (the shipped default since ORW-1247) and its one picture in the prompt (S7, ORW-1285): on move-in night every houseguest who has arrived is in the
 * narrator's ONE list of who is there at every arrival, and before the player's own walk-in nobody is "with" the player. Engine level: each step is a world-first message, a settle, and the
 * moment prompt the front end would ask for. Roles only.
 */
type Live = { premiereEntrance: { order: string[]; arrived: number; playerPos: number } };
const liveOf = (s: GameSessionAdapter) => (s as unknown as { live: Live }).live;
let n = 0;
function start(seed: number, spoken = true): GameSessionAdapter {
  const s = new GameSessionRegistry().sandboxFor(`t1278-${n++}`).session as GameSessionAdapter;
  s.setPremiereEntrancesEnabled(true);
  s.setBedRushEnabled(true);
  s.setHouseTourEnabled(true);
  s.createCharacter({ playerName: "P", seed });
  if (spoken) s.noteMessage({ messageId: "m0" });
  return s;
}
const seedWithLateArrivals = (): number => [3, 5, 7, 9, 11, 13, 17, 19, 23].find((x) => { const t = start(x); const pe = liveOf(t).premiereEntrance; return pe.playerPos >= 3 && pe.playerPos < pe.order.length - 3; })!;

/** One world-first turn: announce the message, settle, read the prompt with the block and the brief. */
function worldFirstTurn(s: GameSessionAdapter, id: string): { systemPrompt: string; hardConstraints?: string; showBrief?: { text: string }; worldBlock?: string } {
  const a = s as unknown as { noteMessage: (r: object) => unknown; settleWorld: (r: object) => { snapshotId?: string }; getMomentPrompt: (r: object) => never };
  a.noteMessage({ messageId: id, worldFirst: true });
  const v = a.settleWorld({ messageId: id, worldFirst: true });
  return a.getMomentPrompt({ worldFirst: true, snapshotId: v.snapshotId, brief: {} });
}
// ORW-1524: the crowd is in pockets over the open rooms, so a person who has walked in is either with the player or listed in view next door.
const blockList = (block: string): string => block.split("\n").filter((l) => /^(Here with you|With you|Already inside the house[^:]*|In view[^:]*):/.test(l)).join("\n");
const HERE_LIST = /^\s*(?:With you|Here with you|HERE with you):/m;

describe("TC-1.12 crit 2 (engine level): every arrived houseguest is in the one list at each arrival", () => {
  it("arrival by arrival up to the last, the block names everyone who has walked in", () => {
    const s = start(seedWithLateArrivals());
    const pe = liveOf(s).premiereEntrance;
    let steps = 0;
    while (pe.arrived < pe.order.length && steps++ < 40) {
      const mp = worldFirstTurn(s, `w${steps}`);
      expect(mp.worldBlock, `step ${steps}: a block goes out`).toBeDefined();
      const listed = blockList(mp.worldBlock!);
      const inside = pe.order.slice(0, pe.arrived).filter((id) => id !== "player");
      for (const id of inside) expect(listed, `arrived ${pe.arrived} of ${pe.order.length}`).toContain((s as unknown as { nameOf: (x: string) => string }).nameOf(id));
      advancePremiere(s);
    }
    expect(pe.arrived).toBe(pe.order.length);
  });
});

describe("TC-1.12 crit 3 (prompt level): the player's entrance comes before any list of who is with them", () => {
  it("before the walk-in nobody is with the player; on the walk-in the beat is in the game context and the only who-is-here list is the block, which comes last", () => {
    const s = start(seedWithLateArrivals(), false);
    const pe = liveOf(s).premiereEntrance;
    const outside = (s as unknown as { getMomentPrompt: (r: object) => { systemPrompt: string; hardConstraints?: string } }).getMomentPrompt({});
    expect(`${outside.systemPrompt}\n${outside.hardConstraints ?? ""}`, "before the walk-in").not.toMatch(HERE_LIST);
    const mp = worldFirstTurn(s, "entrance"); // ORW-1524: the player's first message walks them in
    expect(pe.arrived).toBe(pe.playerPos + 1);
    expect(mp.systemPrompt).toContain("THIS ARRIVAL IS THE PLAYER");
    expect(mp.systemPrompt).not.toMatch(HERE_LIST);
    expect(mp.showBrief?.text ?? "").not.toMatch(HERE_LIST);
    // ORW-1278 crit 3, pinned in the order the narrator reads it (the front end puts the block LAST): the entrance beat comes before the first list of who is with the player.
    const assembled = [mp.systemPrompt, mp.hardConstraints ?? "", mp.showBrief?.text ?? "", mp.worldBlock ?? ""].join("\n");
    const beat = assembled.indexOf("THIS ARRIVAL IS THE PLAYER");
    const firstList = assembled.search(HERE_LIST);
    expect(beat).toBeGreaterThanOrEqual(0);
    if (firstList >= 0) expect(firstList, "a who-is-with-you list precedes the entrance beat").toBeGreaterThan(beat);
  });
});
