import { describe, it, expect } from "vitest";
import { GameSessionAdapter } from "../../src/adapters/engine/GameSessionAdapter";
import { GameSessionRegistry } from "../../src/composition/registry";
import { PLAYER, type EntityId } from "../../src/domain/ids";

/** ORW-607: a word broken outside a formal deal counts where a houseguest weighs how far to trust the player. Roles only. */
type Any = any; // eslint-disable-line @typescript-eslint/no-explicit-any

function season() {
  const s = new GameSessionRegistry().sandboxFor(`word-${Math.random()}`).session as GameSessionAdapter;
  s.createCharacter({ playerName: "The Player", seed: 7 });
  const x = s as unknown as Any;
  x.live.playedGame = true;
  const npc = s.livingIds().find((id) => id !== PLAYER) as EntityId;
  const goodwill = (): number => x.goodwillFromDeals(npc);
  return { s, x, npc, goodwill };
}

describe("a casual word broken is not invisible (ORW-607)", () => {
  it("the player nominates someone they told was safe: that houseguest opens up less", () => {
    const { s, x, npc, goodwill } = season();
    x.alliances.all = () => [{ id: "a", members: [PLAYER, npc], status: "active" }];
    s.recordAssurance({ from: PLAYER, to: npc, kind: "safe", sincerity: 0.9, source: "player" });
    const before = goodwill();
    s.assuranceNominated(PLAYER, npc);
    expect(x.brokenCasualWords(PLAYER, npc)).toBe(1);
    expect(goodwill()).toBeLessThanOrEqual(before);
    expect(goodwill()).toBe(Math.max(0, Math.min(1, before - 0.25)));
  });

  it("a break hidden by a secret ballot does not count", () => {
    const { s, x, npc } = season();
    s.recordAssurance({ from: PLAYER, to: npc, kind: "safe", sincerity: 0.9, source: "player" });
    s.assuranceNominated(PLAYER, npc, [PLAYER, s.livingIds()[3]!]);
    expect(x.brokenCasualWords(PLAYER, npc)).toBe(0);
  });
});
