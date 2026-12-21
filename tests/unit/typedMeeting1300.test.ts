import { describe, it, expect } from "vitest";
import { composeRuntime } from "../../src/composition/runtime";
import { FakeClock } from "../../src/adapters/time/FakeClock";

/** ORW-1300 (the meeting call, slice 2): the reading's typed `meeting` through the MCP door. Words alone hold nothing. Roles only. */
/* eslint-disable @typescript-eslint/no-explicit-any */
async function game() {
  const reg = composeRuntime({ clock: new FakeClock(), seed: 7 }).registry;
  const mcp = reg.resolver()("player", "meet1300");
  const call = (name: string, args: Record<string, unknown> = {}): Promise<any> => mcp.callTool(name, args) as Promise<any>;
  await call("createCharacter", { playerName: "P", seed: 7 });
  const s = reg.sandboxFor("meet1300").session as any;
  s.live.playedGame = true; // a person is playing
  const npcs = s.getGameState().house.filter((h: { id: string }) => h.id !== "player").map((h: { id: string }) => h.id);
  return { call, s, npcs };
}

describe("resolvePlayerMove `meeting` at the MCP boundary", () => {
  it("a typed claim holds the meeting; the same words without it hold none", async () => {
    const g = await game();
    await g.call("resolvePlayerMove", { text: "I call a house meeting and accuse someone." });
    expect(g.s.houseMeetingThePlayerHeard()).toBeUndefined();
    await g.call("resolvePlayerMove", { text: "x", meeting: { accused: g.npcs[0], claim: "going-after", object: g.npcs[1] } });
    expect(g.s.houseMeetingThePlayerHeard()?.claim.kind).toBe("going-after");
  });

  it("an empty meeting is the player's own plea to the house", async () => {
    const g = await game();
    await g.call("resolvePlayerMove", { text: "x", meeting: {} });
    expect(g.s.live.housePleas?.[0]?.caller).toBe("player");
  });

  it("a bad shape is refused with nothing held", async () => {
    const g = await game();
    for (const meeting of [1, { claim: "going-after" }, { accused: g.npcs[0], claim: "made-up" }, { accused: g.npcs[0] }, { object: g.npcs[1] }]) {
      await expect(g.call("resolvePlayerMove", { text: "x", meeting })).rejects.toThrow(/meeting/);
    }
    expect(g.s.live.houseMeetings ?? []).toHaveLength(0);
  });
});
