import { describe, it, expect } from "vitest";
import { surfaceOverheard } from "../../src/engine/presence";
import { InMemoryKnowledgeService } from "../../src/adapters/inmemory/InMemoryKnowledgeService";
import { InMemoryEventStore } from "../../src/adapters/inmemory/InMemoryEventStore";

/**
 * ORW-756 (child of ORW-741): an overheard fragment carries the subject of its scene, ENGINE-SIDE ONLY. The secret-break and leverage consumers read it off the knowledge service; the player's hearing stays
 * nameless (ORW-579 / ORW-1526), so no outward projection (the visible state, the player-knowledge reader) ever shows it. The played-season half is tests/uat/realPathOverheard.test.ts. Roles only.
 */
type Any = any; // eslint-disable-line @typescript-eslint/no-explicit-any

describe("ORW-756: an overheard fragment's subject is engine-side only", () => {
  it("surfaceOverheard keeps who it was about (`heardAbout`, never `subject`) on the holder's fact when given one, and nothing when not", () => {
    const events = new InMemoryEventStore();
    const k = new InMemoryKnowledgeService(events, () => 1);
    events.record({ id: "e1", ts: 1, type: "scheme", initiator: "npc:1", witnessSet: ["npc:1", "npc:2"], hidden: true, content: "a long hushed plan about the week ahead and who goes up" } as Any);
    surfaceOverheard("npc:3", { eventId: "e1", content: "a long hushed plan about the week ahead and who goes up", heardAbout: "npc:1", knowledge: k });
    expect(k.knownTo("npc:3").map((f) => [f.heardAbout, f.subject])).toEqual([["npc:1", undefined]]);
    surfaceOverheard("npc:4", { eventId: "e1", content: "a long hushed plan about the week ahead and who goes up", knowledge: k });
    expect(k.knownTo("npc:4")[0]!.heardAbout).toBeUndefined();
  });
});
