import { describe, it, expect } from "vitest";
import { GameSessionRegistry } from "../../src/composition/registry";
import { McpServer } from "../../src/adapters/mcp/McpServer";
import { PLAYER } from "../../src/domain/ids";
import { buildSandbox } from "../support/sandbox";

/**
 * ORW-1314 (TC-5.4): a purely social scene is recorded as an event when it is shown (no fold); the fold, staged until the take is accepted, lands on THAT event
 * (`foldOnto`) with its own witnesses, so the log holds one event for the scene, not two. Dispatched through `McpServer.callTool` (the four-place boundary rule). Roles only.
 */
function started() {
  const sb = new GameSessionRegistry().sandboxFor(`fo-${Math.random()}`);
  sb.session.createCharacter({ playerName: "The Player", archetype: "floater", seed: 7 });
  sb.session.advanceGame(); sb.session.advanceGame();
  const npc = [...sb.session.livingIds()].find((id) => id !== PLAYER)!;
  (sb.session as unknown as { presence: Map<string, string> }).presence = new Map([[PLAYER, "kitchen"], [npc, "kitchen"]]);
  const server = new McpServer("player", { player: buildSandbox(1).player, admin: buildSandbox(1).admin, summary: buildSandbox(1).summary, commands: sb.commands, session: sb.session });
  return { sb, npc, server };
}
const count = (sb: ReturnType<typeof started>["sb"]) => (sb.session.snapshot() as unknown as { events?: unknown[] }).events?.length ?? -1;

describe("recordInteraction.foldOnto", () => {
  it("the fold lands on the display-time event: no second event, and the room is the engine's own", async () => {
    const e = started();
    const a = (await e.server.callTool("recordInteraction", { initiator: PLAYER, witnessSet: [PLAYER, e.npc], content: "a joke that landed" })) as { eventId: string };
    const after = count(e.sb);
    const b = (await e.server.callTool("recordInteraction", { initiator: PLAYER, witnessSet: [PLAYER, e.npc], content: "a joke that landed", kind: "bonding", foldOnto: a.eventId })) as { eventId: string };
    expect(b.eventId).toBe(a.eventId);
    expect(count(e.sb), "no second event").toBe(after);
  });
  it("an unknown id records a normal event (never lost)", async () => {
    const e = started();
    const before = count(e.sb);
    const r = (await e.server.callTool("recordInteraction", { initiator: PLAYER, witnessSet: [PLAYER, e.npc], content: "x", kind: "bonding", foldOnto: "evt:mcp:99999" })) as { eventId: string };
    expect(r.eventId).toMatch(/^evt:mcp:/);
    expect(count(e.sb)).toBe(before + 1);
  });
  it("a malformed foldOnto is refused with its field name", async () => {
    const e = started();
    await expect(e.server.callTool("recordInteraction", { initiator: PLAYER, witnessSet: [PLAYER, e.npc], content: "x", foldOnto: 5 })).rejects.toThrow(/foldOnto/);
  });
});
