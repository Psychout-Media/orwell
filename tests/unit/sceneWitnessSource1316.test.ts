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
 * ORW-1316 (TC-5.6, acceptance 1): a record of a scene takes its witness set from who the engine places in the speaker's room, never from the
 * proposal alone. The ORW-1226 shape: a four-person room scene whose proposal names only the player and one houseguest still records all four.
 * Roles only.
 */
function commandsWith(occupancy: Occupancy) {
  const rel = new RelationshipModel(0.5);
  const events = new InMemoryEventStore();
  const commands = new EngineCommandsAdapter(events, new InMemoryKnowledgeService(events), rel, new SeededRandom(7));
  commands.setPresenceProvider(() => occupancy);
  return { commands, events };
}
const witnessesOf = (events: InMemoryEventStore, id: string): readonly EntityId[] => events.queryAll().find((e) => e.id === id)!.witnessSet;

describe("a scene's witness set is the room, not the proposal (ORW-1226, TC-5.6)", () => {
  it("a four-person room scene whose proposal names one houseguest records all four", () => {
    const occ = new Map<EntityId, Room>([[PLAYER, "kitchen"], [npc(1), "kitchen"], [npc(2), "kitchen"], [npc(3), "kitchen"], [npc(4), "backyard"]]);
    const { commands, events } = commandsWith(occ);
    const { eventId } = commands.recordInteraction({ initiator: PLAYER, witnessSet: [PLAYER, npc(1)], kind: "bonding", content: "a talk at the counter" });
    expect([...witnessesOf(events, eventId)].sort()).toEqual([PLAYER, npc(1), npc(2), npc(3)].sort());
  });

  it("a proposal that names the whole room records the room once, with nobody doubled", () => {
    const occ = new Map<EntityId, Room>([[PLAYER, "kitchen"], [npc(1), "kitchen"], [npc(2), "kitchen"], [npc(3), "kitchen"]]);
    const { commands, events } = commandsWith(occ);
    const { eventId } = commands.recordInteraction({ initiator: PLAYER, witnessSet: [PLAYER, npc(1), npc(2), npc(3)], kind: "strategy", content: "a plan said aloud" });
    const ws = witnessesOf(events, eventId);
    expect(ws).toHaveLength(4);
    expect(new Set(ws).size).toBe(4);
  });

  it("a houseguest the engine places in another room is never recorded as a hearer, even when the proposal names them", () => {
    const occ = new Map<EntityId, Room>([[PLAYER, "kitchen"], [npc(1), "kitchen"], [npc(2), "backyard"]]);
    const { commands, events } = commandsWith(occ);
    const { eventId } = commands.recordInteraction({ initiator: PLAYER, witnessSet: [PLAYER, npc(1), npc(2)], kind: "bonding", content: "a quiet word" });
    expect(witnessesOf(events, eventId)).not.toContain(npc(2));
  });
});
