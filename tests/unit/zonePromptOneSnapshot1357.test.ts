import { describe, it, expect } from "vitest";
import { GameSessionAdapter } from "../../src/adapters/engine/GameSessionAdapter";
import { PLAYER } from "../../src/domain/ids";
import type { EntityId } from "../../src/domain/ids";
import type { Room, Zone } from "../../src/domain/house";
import type { GameHouse } from "../../src/engine/characterFactory";
import { renderGameContext } from "../../src/engine/momentPrompts";

/**
 * ORW-1357 point 3: the narrator is told who is WITH the player and who is ACROSS the room from one snapshot (the zone named); no name is both with the player and out of earshot, in any line of the world block.
 */
type Priv = { presence: Map<EntityId, Room>; presenceZone: Map<EntityId, Zone> | null; live: { playedGame?: boolean } };
function scene(zones: Array<[number | "P", Zone]>): { text: string; names: string[] } {
  const s = new GameSessionAdapter();
  s.createCharacter({ playerName: "The Player", seed: 31 });
  const house = (s as unknown as { house: GameHouse }).house;
  const npcs = house.npcs.slice(0, 6);
  const p = s as unknown as Priv;
  (s as unknown as { live: { champagneCircle?: string } }).live.champagneCircle = undefined;
  p.live.playedGame = true;
  p.presence = new Map<EntityId, Room>([[PLAYER, "backyard"], ...npcs.map((n) => [n.id, "backyard"] as [EntityId, Room])]);
  p.presenceZone = new Map<EntityId, Zone>(zones.map(([k, z]) => [k === "P" ? PLAYER : npcs[k - 1]!.id, z]));
  const wa = s.whereabouts()!;
  const view = { ...s.getGameState(), whereabouts: wa, discretion: (s as unknown as { discretionForPrompt(): unknown }).discretionForPrompt() } as unknown as Parameters<typeof renderGameContext>[0];
  return { text: renderGameContext(view), names: npcs.map((n) => (wa.present.find((x) => x.id === n.id)?.name ?? n.id) as string) };
}
const line = (text: string, re: RegExp): string => text.split("\n").find((l) => re.test(l)) ?? "";

describe("ORW-1357 the prompt states one snapshot", () => {
  it("no name is both with the player and out of earshot, in any line; the far end is named by zone", () => {
    const { text, names } = scene([["P", "poolside"], [1, "poolside"], [2, "poolside"], [3, "workout"], [4, "workout"], [5, "patio"], [6, "patio"]]);
    const withLine = line(text, /With you:/);
    const farLine = line(text, /OUT OF EARSHOT/);
    const earLine = line(text, /in earshot of the player right now/);
    expect(withLine).toContain(names[0]!);
    expect(farLine).toContain(names[2]!);
    expect(farLine).toContain("workout end");
    expect(farLine).toContain("patio end");
    expect(farLine).toMatch(/only those listed With you hear and answer/);
    expect(farLine).toMatch(/walk over/);
    for (const n of names) {
      const near = withLine.includes(n) || earLine.includes(n);
      const far = farLine.includes(n);
      expect(near && far, `${n} in both`).toBe(false);
    }
    // The earshot list is built from the same set (2 near, 4 far): never all six.
    expect(earLine).toContain(names[0]!);
    expect(earLine).not.toContain(names[3]!);
  });

  it("when everyone is across the room the With-you line says nobody is at the player's end, and the earshot line is absent", () => {
    const { text, names } = scene([["P", "poolside"], [1, "workout"], [2, "workout"], [3, "workout"], [4, "workout"], [5, "workout"], [6, "workout"]]);
    expect(line(text, /With you:/)).toContain("no one at your end");
    expect(line(text, /in earshot of the player right now/)).toBe("");
    expect(line(text, /With you:/)).not.toContain(names[0]!);
  });

  it("a room without zones is unchanged: everyone is with the player and nobody is far", () => {
    const s = new GameSessionAdapter();
    s.createCharacter({ playerName: "The Player", seed: 31 });
    const house = (s as unknown as { house: GameHouse }).house;
    const p = s as unknown as Priv;
    p.presence = new Map<EntityId, Room>([[PLAYER, "kitchen"], [house.npcs[0]!.id, "kitchen"]]);
    const text = renderGameContext({ ...s.getGameState(), whereabouts: s.whereabouts() } as unknown as Parameters<typeof renderGameContext>[0]);
    expect(text).not.toContain("OUT OF EARSHOT");
    expect(line(text, /With you:/)).toContain("(");
  });
});
