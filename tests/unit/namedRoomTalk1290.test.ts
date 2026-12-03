import { describe, it, expect } from "vitest";
import { GameSessionRegistry } from "../../src/composition/registry";
import { PLAYER } from "../../src/domain/ids";
import type { EntityId } from "../../src/domain/ids";
import type { AskToTalkAloneResult } from "../../src/ports/GameSession";

/**
 * ORW-1290 (dev practice season, turn 110: "Can we talk in private for a minute? I go to the backyard with her." put the player in the bathroom). A room the player NAMED that is not a private one is where both
 * go, and the result says the talk is not walled off. A named private room, and no room at all, are unchanged. Roles only.
 */
type Seam = {
  livingIds(): EntityId[]; noteMessage(a: object): unknown; createCharacter(a: object): unknown;
  askToTalkAlone(r: { npcId: EntityId; room?: string; private?: boolean }): AskToTalkAloneResult | null;
  presence: Map<EntityId, string>;
  rel: { edge(a: EntityId, b: EntityId): { affinity: number; trust: number; threat: number } };
  live: Record<string, unknown>;
};
let n = 0;
function stage(seed: number, from: string) {
  const s = new GameSessionRegistry().sandboxFor(`orw1290-${n++}`).session as unknown as Seam;
  s.createCharacter({ playerName: "The Player", seed });
  s.noteMessage({ messageId: "m1" });
  Object.assign(s.live, { champagneCircle: "done", pending: undefined, ceremony: undefined, dayNumber: 2, nightDepth: 12 });
  (s as unknown as { phase: string }).phase = "social";
  const ids = s.livingIds().filter((i) => i !== PLAYER);
  for (const id of [...s.presence.keys()]) s.presence.set(id, "living-room");
  s.presence.set(PLAYER, from);
  s.presence.set(ids[0]!, from);
  for (const id of ids) { const e = s.rel.edge(id, PLAYER); e.trust = 0.9; e.affinity = 0.9; e.threat = 0.1; }
  return { s, npc: ids[0]! };
}

describe("ORW-1290: a private talk with a named room that is not private goes to that room", () => {
  it("'the backyard': both are in the backyard, the result says shared", () => {
    const { s, npc } = stage(11, "bathroom");
    const r = s.askToTalkAlone({ npcId: npc, room: "the backyard", private: true });
    expect(r?.outcome).toBe("accepted");
    expect(r?.room).toBe("backyard");
    expect(r?.shared).toBe(true);
    expect(s.presence.get(PLAYER)).toBe("backyard");
    expect(s.presence.get(npc)).toBe("backyard");
  });
  it("no room named: a private room, not shared (unchanged)", () => {
    const { s, npc } = stage(12, "living-room");
    const r = s.askToTalkAlone({ npcId: npc, private: true });
    expect(r?.outcome).toBe("accepted");
    expect(r?.shared).toBeUndefined();
    expect(s.presence.get(PLAYER)).toBe(r?.room);
  });
  it("a private room named and free: that room, not shared (unchanged)", () => {
    const { s, npc } = stage(13, "living-room");
    const r = s.askToTalkAlone({ npcId: npc, room: "the bathroom", private: true });
    expect(r?.outcome).toBe("accepted");
    expect(r?.room).toBe("bathroom");
    expect(r?.shared).toBeUndefined();
  });
});
