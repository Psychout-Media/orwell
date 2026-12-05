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
const num = (id: string) => Number(id.split(":").pop());
const rec = (e: ReturnType<typeof started>, extra: Record<string, unknown> = {}) => e.server.callTool("recordInteraction", { initiator: PLAYER, witnessSet: [PLAYER, e.npc], content: "a joke that landed", ...extra }) as Promise<{ eventId: string }>;

describe("recordInteraction.foldOnto", () => {
  it("the fold lands on the display-time event: no second event is minted", async () => {
    const e = started();
    const a = await rec(e);
    const b = await rec(e, { kind: "bonding", foldOnto: a.eventId });
    expect(b.eventId).toBe(a.eventId);
    const c = await rec(e);
    expect(num(c.eventId), "the next event follows the first: the fold added none").toBe(num(a.eventId) + 1);
  });
  it("an unknown id records a normal event (never lost)", async () => {
    const e = started();
    const a = await rec(e);
    const r = await rec(e, { kind: "bonding", foldOnto: "evt:mcp:99999" });
    expect(num(r.eventId)).toBe(num(a.eventId) + 1);
  });
  it("a malformed foldOnto is refused with its field name", async () => {
    const e = started();
    await expect(rec(e, { foldOnto: 5 })).rejects.toThrow(/foldOnto/);
  });
});
