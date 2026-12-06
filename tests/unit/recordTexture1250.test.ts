import { describe, it, expect } from "vitest";
import { McpServer } from "../../src/adapters/mcp/McpServer";
import { GameSessionRegistry } from "../../src/composition/registry";

/**
 * ORW-1250 / ORW-1317 (turn contract step 5, slice R1): `recordTexture` is the one recorder door. This dispatches it through `McpServer.callTool`
 * (the boundary a write-back can silently miss, CLAUDE.md "four-place" rule) and pins: every item goes through the writer its own door uses; a repeat
 * of the same shown reply's message id records nothing again; the bounds and the refusals hold.
 */
function setup() {
  const sb = new GameSessionRegistry().sandboxFor(`texture-${Math.random()}`);
  sb.session.createCharacter({ playerName: "The Player", seed: 7 });
  sb.session.noteMessage({ messageId: "m-1" });
  sb.session.setOpenLedgerEnabled(true);
  sb.session.setRoomCanonEnabled(true);
  const server = new McpServer("player", { player: sb.player, admin: sb.admin, summary: sb.summary, commands: sb.commands, session: sb.session });
  const wa = sb.session.whereabouts()!;
  return { sb, server, here: wa.present[0]!.id as string, room: wa.room };
}
type Res = { accepted: boolean; reason?: string; repeated?: true; results?: Array<{ type: string; accepted: boolean; reason?: string; duplicate?: boolean }> };

describe("recordTexture (the one recorder door, ORW-1250 R1)", () => {
  it("records a ledger item and a room detail from one shown reply, through the tool surface", async () => {
    const { server, here, room } = setup();
    const out = (await server.callTool("recordTexture", { messageId: "reply-1", items: [
      { type: "ledger", entry: { text: "I will keep your secret", speaker: here, addressedTo: ["player"], kind: "promise" } },
      { type: "roomCanon", entry: { roomId: room, feature: "a chipped mug sits by the window" } },
    ] })) as Res;
    expect(out.accepted).toBe(true);
    expect(out.results!.map((r) => r.type)).toEqual(["ledger", "roomCanon"]);
    expect(out.results![0]).toMatchObject({ type: "ledger", accepted: true });
    const list = (await server.callTool("openLedgerHere", {})) as Array<{ id: string; text: string }>;
    expect(list.map((x) => x.text)).toEqual(["I will keep your secret"]);
  });

  it("a repeat of the same message id records nothing a second time (one recorder run per shown reply)", async () => {
    const { server, here } = setup();
    const items = [{ type: "ledger", entry: { text: "We meet in the kitchen tomorrow", speaker: here, addressedTo: ["player"], kind: "plan" } }];
    expect(((await server.callTool("recordTexture", { messageId: "reply-2", items })) as Res).accepted).toBe(true);
    const again = (await server.callTool("recordTexture", { messageId: "reply-2", items })) as Res;
    expect(again).toMatchObject({ accepted: true, repeated: true, results: [] });
    const list = (await server.callTool("openLedgerHere", {})) as Array<{ id: string }>;
    expect(list).toHaveLength(1);
  });

  it("the hearers are the engine's, not the proposer's: a speaker who is not here is refused by the ledger's own rule", async () => {
    const { server } = setup();
    const out = (await server.callTool("recordTexture", { messageId: "reply-3", items: [
      { type: "ledger", entry: { text: "I will vote with you", speaker: "npc:not-in-the-house", addressedTo: ["player"], kind: "promise" } },
    ] })) as Res;
    expect(out.accepted).toBe(false);
    expect(out.results![0]).toMatchObject({ type: "ledger", accepted: false });
    expect(await server.callTool("openLedgerHere", {})).toEqual([]);
  });

  it("an unknown item type and a non-object entry are refused per item; the others still run", async () => {
    const { server, here } = setup();
    const out = (await server.callTool("recordTexture", { messageId: "reply-4", items: [
      { type: "deal", entry: { text: "x" } },
      { type: "ledger", entry: "not an object" },
      { type: "ledger", entry: { text: "I will back you", speaker: here, addressedTo: ["player"], kind: "promise" } },
    ] })) as Res;
    expect(out.results!.map((r) => [r.accepted, r.reason])).toEqual([[false, "bad-type"], [false, "bad-entry"], [true, undefined]]);
    expect(out.accepted).toBe(true);
  });

  it("refuses an empty or oversized item list and a missing message id, and writes nothing", async () => {
    const { server, here } = setup();
    expect(await server.callTool("recordTexture", { messageId: "r5", items: [] })).toMatchObject({ accepted: false, reason: "bad-items" });
    const many = Array.from({ length: 13 }, (_, i) => ({ type: "ledger", entry: { text: `I will help ${i}`, speaker: here, addressedTo: ["player"], kind: "promise" } }));
    expect(await server.callTool("recordTexture", { messageId: "r6", items: many })).toMatchObject({ accepted: false, reason: "bad-items" });
    await expect(server.callTool("recordTexture", { items: [] })).rejects.toThrow();
    expect(await server.callTool("openLedgerHere", {})).toEqual([]);
  });

  it("refuses before a game is played, and when the writer's own setting is off", async () => {
    const sb = new GameSessionRegistry().sandboxFor(`texture-pre-${Math.random()}`);
    const server = new McpServer("player", { player: sb.player, admin: sb.admin, summary: sb.summary, commands: sb.commands, session: sb.session });
    expect(await server.callTool("recordTexture", { messageId: "r7", items: [{ type: "ledger", entry: {} }] })).toMatchObject({ accepted: false, reason: "no-game" });
    // the ledger setting is per writer: with it off, the item is refused with that writer's own reason
    const here = setup().here;
    const sb2 = new GameSessionRegistry().sandboxFor(`texture-off-${Math.random()}`);
    sb2.session.createCharacter({ playerName: "The Player", seed: 7 });
    sb2.session.noteMessage({ messageId: "m-1" });
    sb2.session.setOpenLedgerEnabled(false);
    const s3 = new McpServer("player", { player: sb2.player, admin: sb2.admin, summary: sb2.summary, commands: sb2.commands, session: sb2.session });
    const out = (await s3.callTool("recordTexture", { messageId: "r8", items: [{ type: "ledger", entry: { text: "I will help", speaker: here, addressedTo: ["player"], kind: "promise" } }] })) as Res;
    expect(out.results![0]).toMatchObject({ accepted: false, reason: "off" });
  });
});
