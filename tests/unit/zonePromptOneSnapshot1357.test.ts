import { describe, it, expect } from "vitest";
import { createHash } from "node:crypto";

/** sha256 of (whereabouts JSON, assembled game context, hard constraints) for the fixed fixture below, taken on origin/main 9f2e547ae in a scratch worktree (no opt-in: the pre-change text). */
const MAIN_DIGEST = "664b27fb73aa8bcf81191baf7c4388519411e1c13fde0d4d737d926272c01bd3";
import { GameSessionAdapter } from "../../src/adapters/engine/GameSessionAdapter";
import { PLAYER } from "../../src/domain/ids";
import type { EntityId } from "../../src/domain/ids";
import type { Room, Zone } from "../../src/domain/house";
import type { GameHouse } from "../../src/engine/characterFactory";
import { renderGameContext, renderHardConstraints } from "../../src/engine/momentPrompts";

/**
 * ORW-1357 point 3: the narrator is told who is WITH the player and who is ACROSS the room from one snapshot (the zone named); no name is both with the player and out of earshot, in any line of the world block.
 */
type Priv = { presence: Map<EntityId, Room>; presenceZone: Map<EntityId, Zone> | null; live: { playedGame?: boolean } };
function scene(zones: Array<[number | "P", Zone]>, optIn = true): { text: string; hard: string; names: string[]; s: GameSessionAdapter } {
  const s = new GameSessionAdapter();
  s.createCharacter({ playerName: "The Player", seed: 31 });
  const house = (s as unknown as { house: GameHouse }).house;
  const npcs = house.npcs.slice(0, 6);
  const p = s as unknown as Priv;
  (s as unknown as { live: { champagneCircle?: string } }).live.champagneCircle = undefined;
  p.live.playedGame = true;
  p.presence = new Map<EntityId, Room>([[PLAYER, "backyard"], ...npcs.map((n) => [n.id, "backyard"] as [EntityId, Room])]);
  p.presenceZone = new Map<EntityId, Zone>(zones.map(([k, z]) => [k === "P" ? PLAYER : npcs[k - 1]!.id, z]));
  if (optIn) (s as unknown as { zoneOptTurn: number }).zoneOptTurn = (s as unknown as { playerTurnNo: number }).playerTurnNo; // the live web tier opts the message in
  const wa = s.whereabouts()!;
  const view = { ...s.getGameState(), whereabouts: wa, discretion: (s as unknown as { discretionForPrompt(): unknown }).discretionForPrompt() } as unknown as Parameters<typeof renderGameContext>[0];
  return { text: renderGameContext(view), hard: renderHardConstraints(view) ?? "", s, names: npcs.map((n) => (wa.present.find((x) => x.id === n.id)?.name ?? n.id) as string) };
}
const line = (text: string, re: RegExp): string => text.split("\n").find((l) => re.test(l)) ?? "";

describe("ORW-1357 the prompt states one snapshot", () => {
  it("no name is both with the player and out of earshot, in any line; the far end is named by zone", () => {
    const { text, hard, names } = scene([["P", "poolside"], [1, "poolside"], [2, "poolside"], [3, "workout"], [4, "workout"], [5, "patio"], [6, "patio"]]);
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
    // Version 2 rule G: the binding constraints block uses the same set.
    const onlyLine = hard.split("\n").find((l) => l.includes("The ONLY people with the player")) ?? "";
    expect(onlyLine).toContain(names[0]!);
    for (const n of names.slice(2)) expect(onlyLine, `${n} in the ONLY-people line and out of earshot`).not.toContain(n);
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

  it("rule F: the join's answer reaches the narrator as ONE fixed item in the same block, no reason given", () => {
    const { s, names } = scene([["P", "poolside"], [1, "poolside"], [2, "workout"], [3, "workout"]]);
    const ids = (s as unknown as { house: GameHouse }).house.npcs.slice(0, 3).map((n) => n.id);
    s.joinConversation({ messageId: "f1", callOver: [ids[1]!] });
    const text = (t: GameSessionAdapter): string => renderGameContext({ ...t.getGameState(), whereabouts: t.whereabouts() } as unknown as Parameters<typeof renderGameContext>[0]);
    const item = text(s).split("\n").find((l) => l.includes("JUST NOW")) ?? "";
    expect(item).toContain(`${names[1]!} walks over to the player.`);
    // a player who walks over, a sleeper and a private talk each get their one line
    const g = scene([["P", "poolside"], [1, "workout"], [2, "workout"], [3, "workout"], [4, "workout"], [5, "workout"], [6, "workout"]]);
    const gid = (g.s as unknown as { house: GameHouse }).house.npcs[0]!.id;
    g.s.joinConversation({ messageId: "f2", addressed: gid });
    expect(text(g.s)).toContain("The player walks over to the group at the workout end.");
  });

  it("rule H (inert): with nothing opted in the engine export and the assembled prompt for a fixed backyard fixture equal origin/main's", () => {
    const { s, text, hard } = scene([["P", "poolside"], [1, "poolside"], [2, "poolside"], [3, "workout"], [4, "workout"], [5, "patio"], [6, "patio"]], false);
    const wa = s.whereabouts()!;
    const digest = createHash("sha256").update(JSON.stringify(wa)).update("\n").update(text).update("\n").update(hard).digest("hex");
    expect(digest).toBe(MAIN_DIGEST);
  });
});
