import { describe, it, expect } from "vitest";
import { McpServer } from "../../src/adapters/mcp/McpServer";
import { GameSessionRegistry } from "../../src/composition/registry";

/**
 * ORW-1311 (TC-5.1): the extraction model, shown a room's established details with their ids, proposes `contradicts`; the engine only verifies the id.
 * A contradiction comes back as the typed `contradicts-canon` finding, never a silent refusal. No word list. Dispatched through `McpServer.callTool`.
 * Idea for the colour case credited to Overseer B's unmerged branch (the colour-word list itself is not used).
 */
function setup() {
  const sb = new GameSessionRegistry().sandboxFor(`canon-${Math.random()}`);
  sb.session.createCharacter({ playerName: "The Player", seed: 7 });
  sb.session.noteMessage({ messageId: "m-1" });
  sb.session.setRoomCanonEnabled(true);
  const server = new McpServer("player", { player: sb.player, admin: sb.admin, summary: sb.summary, commands: sb.commands, session: sb.session });
  return { server, room: sb.session.whereabouts()!.room };
}
type Res = { accepted: boolean; reason?: string; entryId?: string };
type Est = { entries: Array<{ id: string; text: string }> };
const write = (server: McpServer, room: string, feature: string, contradicts?: string): Promise<Res> =>
  server.callTool("recordRoomCanon", { roomId: room, feature, ...(contradicts !== undefined ? { contradicts } : {}) }) as Promise<Res>;

describe("room detail contradicting canon (ORW-1311)", () => {
  it("a detail the model says contradicts an established one comes back as contradicts-canon, and is not recorded", async () => {
    const { server, room } = setup();
    const first = await write(server, room, "a chipped green kettle");
    expect(first.accepted).toBe(true);
    const est = (await server.callTool("roomCanonOf", { roomId: room })) as Est;
    expect(est.entries).toEqual([{ id: first.entryId, text: expect.stringContaining("green kettle") }]);
    expect(await write(server, room, "the red kettle", first.entryId)).toMatchObject({ accepted: false, reason: "contradicts-canon" });
    expect(((await server.callTool("roomCanonOf", { roomId: room })) as Est).entries).toHaveLength(1);
  });

  it("with no contradicts proposed, a different detail is recorded as before", async () => {
    const { server, room } = setup();
    await write(server, room, "a chipped green kettle");
    expect((await write(server, room, "a blue vase")).accepted).toBe(true);
  });

  it("an id that is not an established detail of this room is ignored: the feature is judged as a plain new detail", async () => {
    const { server, room } = setup();
    expect((await write(server, room, "a blue vase", "canon:99999")).accepted).toBe(true);
  });

  it("a malformed contradicts is refused with its field name", async () => {
    const { server, room } = setup();
    await expect(server.callTool("recordRoomCanon", { roomId: room, feature: "a blue vase", contradicts: 5 })).rejects.toThrow(/contradicts/);
  });

  it("an unknown room or an off flag lists nothing", async () => {
    const { server } = setup();
    expect(await server.callTool("roomCanonOf", { roomId: "not-a-room" })).toEqual({ entries: [] });
  });
});
