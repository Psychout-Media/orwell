import { describe, it, expect } from "vitest";
import { PLAYER, npc } from "../../src/domain/ids";
import type { GameEvent } from "../../src/domain/event";
import { buildEngineCore } from "../../src/composition/engineRoot";
import { VisibleStateService, OUTWARD_EVENT_KEYS } from "../../src/services/VisibleStateService";

/**
 * ORW-1624 (the Vault wall): the event projection that leaves for the player is an ALLOW-LIST. Every engine-only field an event can carry stays inside whatever the event type, and the outward
 * id is an opaque digest, so the gaps the hidden events leave in the numbering cannot be counted. Roles only.
 */
const TYPES = ["conversation", "confessional", "competition", "surfacing", "house-event", "strategy", "conflict", "bonding", "alliance", "ceremony", "comp-elimination", "toast-speech"];

function loaded(type: string, n: number): GameEvent {
  return {
    id: `roomlife:slot|npc:3|${n}`, ts: n, type, initiator: npc(3), witnessSet: [PLAYER, npc(3)], hidden: false, content: `a scene with ${npc(3)} and ${npc(4)}`,
    interactionKind: "alliance", sceneParties: [PLAYER, npc(3)], compRound: true, baseContent: `raw ${npc(3)} line`, reveal: true,
    feud: "blowup", houseLife: { action: "chat", place: "kitchen", manner: "warm", truthful: false, stretch: 4 }, seenBy: [npc(5)],
  } as unknown as GameEvent;
}

describe("the outward event is an allow-list (ORW-1624)", () => {
  const core = buildEngineCore();
  TYPES.forEach((t, i) => core.events.record(loaded(t, i * 2))); // the odd numbers belong to events the player was not shown
  const vss = new VisibleStateService(core.events, core.knowledge);
  vss.setIdSalt(() => "salt");
  const state = vss.getVisibleStateFor(PLAYER).visibleEvents;
  const delta = vss.visibleEventsSince(PLAYER, 0);

  for (const [label, events] of [["the visible state", state], ["the delta tail", delta]] as const) {
    it(`${label}: every event of every type carries only the allow-listed keys`, () => {
      expect(events.length).toBe(TYPES.length);
      for (const e of events) expect(Object.keys(e).sort(), `${e.type}`).toEqual([...OUTWARD_EVENT_KEYS].sort());
    });
    it(`${label}: no outward id carries the event count, and none shows the gaps`, () => {
      for (const e of events) expect(e.id).toMatch(/^ev:[0-9a-f]{16}$/);
      expect(new Set(events.map((e) => e.id)).size).toBe(events.length);
    });
  }

  it("the digest is stable for a game and differs between games", () => {
    const again = new VisibleStateService(core.events, core.knowledge);
    again.setIdSalt(() => "salt");
    expect(again.getVisibleStateFor(PLAYER).visibleEvents.map((e) => e.id)).toEqual(state.map((e) => e.id));
    again.setIdSalt(() => "other");
    expect(again.getVisibleStateFor(PLAYER).visibleEvents[0]!.id).not.toBe(state[0]!.id);
  });
});
