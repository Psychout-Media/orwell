import { describe, it, expect } from "vitest";
import { GameSessionRegistry } from "../../src/composition/registry";

/**
 * ORW-1566: ORW-1347 (the player's own view names the room of the bed they hold), reached through the player channel of a seeded game as shipped. Nothing is written to the live state:
 * the player only talks (`noteMessage`) until the premiere night and the goodnight is the `turnIn` lever. Roles only.
 */
type View = { awake?: unknown[]; phase?: string; timeOfDay?: string };
async function evening(seed: number, user: string) {
  const reg = new GameSessionRegistry();
  const mcp = reg.resolver()("player", user);
  await mcp.callTool("createCharacter", { playerName: "The Player", seed, archetype: "floater" });
  const sess = reg.sandboxFor(user).session as any;
  await mcp.callTool("noteMessage", { messageId: "warm" });
  const state = async () => (await mcp.callTool("getGameState", {})) as View;
  for (let n = 0; n < 600 && (await state()).timeOfDay !== "night"; n++) await mcp.callTool("noteMessage", { messageId: `m${n}` });
  return { mcp, sess, state };
}

describe("ORW-1347 played: the player's own bed room", () => {
  it("once the player has gone to bed, their own view names the room of the bed they hold", async () => {
    const { mcp, sess } = await evening(3, "orw1566-bed");
    expect(((await mcp.callTool("whereabouts", {})) as any).playerBedRoom, "no bed before bedtime").toBeUndefined();
    await mcp.callTool("turnIn", {});
    expect(sess.live.beds.owner.player, "the engine gave the player a bed").toBeDefined();
    const room = ((await mcp.callTool("whereabouts", {})) as any).playerBedRoom as string;
    expect(room).toMatch(/^bedroom/);
    expect(String(sess.live.beds.owner.player)).toContain(room);
  });
});
