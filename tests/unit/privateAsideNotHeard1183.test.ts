import { describe, it, expect } from "vitest";
import { RelationshipModel } from "../../src/engine/relationships";
import { SeededRandom } from "../../src/adapters/random/SeededRandom";
import { EngineCommandsAdapter } from "../../src/adapters/engine/EngineCommandsAdapter";
import { InMemoryEventStore } from "../../src/adapters/inmemory/InMemoryEventStore";
import { InMemoryKnowledgeService } from "../../src/adapters/inmemory/InMemoryKnowledgeService";
import { PLAYER, npc } from "../../src/domain/ids";
import type { EntityId } from "../../src/domain/ids";
import type { Room, Occupancy } from "../../src/domain/house";

/**
 * ORW-1183 acceptance clause 3: a private aside does not reach a houseguest who was not in the room. A scene the player has with one houseguest in the kitchen is witnessed by the
 * two of them; a houseguest the engine seats in the backyard is not in its witness set, takes no fold, indexes nothing into recall, and has no knowledge of it, even when the caller names
 * them. (The same-room-bystander case is the engine's earshot rule, pinned in coPresenceReconcile.) Roles only.
 */
function harness(occ: Occupancy) {
  const rel = new RelationshipModel(0.5);
  const events = new InMemoryEventStore();
  const knowledge = new InMemoryKnowledgeService(events);
  const commands = new EngineCommandsAdapter(events, knowledge, rel, new SeededRandom(5));
  const memos: EntityId[] = [];
  commands.setPresenceProvider(() => occ);
  commands.setSoulMemo((hg) => memos.push(hg));
  return { commands, events, knowledge, memos };
}

describe("ORW-1183: a private aside is not known to a houseguest who was not in the room", () => {
  const occ = new Map<EntityId, Room>([[PLAYER, "kitchen"], [npc(1), "kitchen"], [npc(2), "backyard"]]);
  it("the houseguest seated elsewhere is not a witness, has no memory of it, and does not know it", () => {
    const h = harness(occ);
    const { eventId } = h.commands.recordInteraction({ initiator: PLAYER, witnessSet: [PLAYER, npc(1), npc(2)], kind: "strategy", content: "a private aside about a third houseguest" });
    const ev = h.events.queryAll().find((e) => e.id === eventId)!;
    expect(ev.witnessSet).toContain(npc(1));
    expect(ev.witnessSet).not.toContain(npc(2));
    expect(h.memos).not.toContain(npc(2));
    expect(h.knowledge.knownTo(npc(2)).some((f) => f.content.includes("private aside"))).toBe(false);
  });
});
