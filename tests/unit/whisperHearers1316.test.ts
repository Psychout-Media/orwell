import { describe, it, expect } from "vitest";
import { GameSessionAdapter } from "../../src/adapters/engine/GameSessionAdapter";
import { PLAYER } from "../../src/domain/ids";
import type { EntityId } from "../../src/domain/ids";
import type { Room, Zone } from "../../src/domain/house";
import type { GameHouse } from "../../src/engine/characterFactory";

/**
 * ORW-1316 (TC-5.6, acceptance 2): a line said aside (`discreet: true`) is recorded as heard only by the speaker and the people it names, never the room.
 * Without the flag the whole earshot hears, exactly as before. Roles only.
 */
type Priv = { openLedger: { entries: Array<{ witnesses: string[]; speaker: string }> }; presence: Map<EntityId, Room>; presenceZone: Map<EntityId, Zone> | null; live?: { champagneCircle?: unknown } };

function room(): { g: GameSessionAdapter; speaker: EntityId; addressee: EntityId; bystander: EntityId } {
  const g = new GameSessionAdapter();
  g.createCharacter({ playerName: "The Player", seed: 31 });
  g.noteMessage({ messageId: "m-1316-w" });
  const house = (g as unknown as { house: GameHouse }).house;
  const p = g as unknown as Priv;
  p.live!.champagneCircle = undefined;
  const [speaker, addressee, bystander] = house.npcs.map((n) => n.id) as [EntityId, EntityId, EntityId];
  p.presence = new Map<EntityId, Room>([[PLAYER, "kitchen"], [speaker, "kitchen"], [addressee, "kitchen"], [bystander, "kitchen"]]);
  p.presenceZone = null;
  return { g, speaker, addressee, bystander };
}
const line = (speaker: string, to: string, extra: Record<string, unknown> = {}) => ({ text: "I will keep your name off the block", speaker, addressedTo: [to], kind: "promise", ...extra });

describe("a line said aside is heard only by those it names (TC-5.6)", () => {
  it("a whisper to one houseguest records the speaker and the addressee among the cast, never the bystander (the player stays: the ledger holds only what the player saw)", () => {
    const { g, speaker, addressee, bystander } = room();
    expect(g.recordOpenLedger(line(speaker, addressee, { discreet: true }) as never)).toMatchObject({ accepted: true });
    const w = (g as unknown as Priv).openLedger.entries[0]!.witnesses;
    expect([...w].sort()).toEqual([speaker, addressee, "player"].sort());
    expect(w).not.toContain(bystander);
  });

  it("a whisper to the player is heard by the speaker and the player only", () => {
    const { g, speaker, bystander } = room();
    expect(g.recordOpenLedger(line(speaker, "player", { discreet: true }) as never)).toMatchObject({ accepted: true });
    const w = (g as unknown as Priv).openLedger.entries[0]!.witnesses;
    expect([...w].sort()).toEqual([speaker, "player"].sort());
    expect(w).not.toContain(bystander);
  });

  it("the same line without the flag is heard by the whole room, as before", () => {
    const { g, speaker, addressee, bystander } = room();
    expect(g.recordOpenLedger(line(speaker, addressee) as never)).toMatchObject({ accepted: true });
    const w = (g as unknown as Priv).openLedger.entries[0]!.witnesses;
    expect([...w].sort()).toEqual([speaker, addressee, bystander, "player"].sort());
  });

  it("a flag that is not exactly true changes nothing", () => {
    const { g, speaker, addressee } = room();
    g.recordOpenLedger(line(speaker, addressee, { discreet: "yes" }) as never);
    expect((g as unknown as Priv).openLedger.entries[0]!.witnesses).toHaveLength(4);
  });
});
