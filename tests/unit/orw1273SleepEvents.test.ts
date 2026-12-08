import { describe, expect, it } from "vitest";
import { GameSessionAdapter } from "../../src/adapters/engine/GameSessionAdapter";
import { buildWorldBlock, renderWorldBlock, type WorldBlockInput } from "../../src/engine/worldBlock";

type Changes = (msg: string, room: string, awake: string[], asleep: string[]) => { woke: string[]; fell: string[] };
const tracker = (): Changes => {
  const self = {} as Record<string, unknown>;
  const fn = (GameSessionAdapter.prototype as unknown as Record<string, Changes>).roomSleepChanges;
  return (...a) => fn.apply(self, a);
};

describe("ORW-1273 sleep events in the player's room", () => {
  it("says who fell asleep and who woke since the last message, once per message", () => {
    const t = tracker();
    expect(t("m1", "bedroom", ["npc:a", "npc:b"], ["npc:c"])).toEqual({ woke: [], fell: [] });
    const second = { woke: ["npc:c"], fell: ["npc:b"] };
    expect(t("m2", "bedroom", ["npc:a", "npc:c"], ["npc:b"])).toEqual(second);
    expect(t("m2", "bedroom", ["npc:a", "npc:c"], ["npc:b"])).toEqual(second); // the same message asked again
    expect(t("m3", "bedroom", ["npc:a", "npc:c"], ["npc:b"])).toEqual({ woke: [], fell: [] });
  });

  it("says nothing on walking into another room", () => {
    const t = tracker();
    t("m1", "kitchen", ["npc:a"], []);
    expect(t("m2", "bedroom", [], ["npc:a"])).toEqual({ woke: [], fell: [] });
  });

  it("is rendered as a must-voice line, and left out when nothing changed", () => {
    const base: WorldBlockInput = { snapshotId: "s:m", room: "bedroom", roomName: "the bedroom", zoned: false, here: [], asleep: [{ id: "npc:a", name: "Alpha", here: true }], moves: [] };
    expect(renderWorldBlock(buildWorldBlock({ ...base, fellAsleep: [{ id: "npc:a", name: "Alpha" }] }))).toContain("Fell asleep here this turn (must voice): Alpha.");
    expect(renderWorldBlock(buildWorldBlock(base))).not.toContain("Fell asleep here");
  });
});
