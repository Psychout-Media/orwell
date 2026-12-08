import { describe, it, expect } from "vitest";
import { McpServer } from "../../src/adapters/mcp/McpServer";
import { GameSessionRegistry } from "../../src/composition/registry";

/** ORW-1250 R3a: the houseguest-scoped canon door (`ownLife` item of `recordTexture`). Through `McpServer.callTool`. Roles only. */
function setup() {
  const sb = new GameSessionRegistry().sandboxFor(`own-life-${Math.random()}`);
  sb.session.createCharacter({ playerName: "The Player", seed: 7 });
  sb.session.noteMessage({ messageId: "m-1" });
  sb.session.setRoomCanonEnabled(true);
  const server = new McpServer("player", { player: sb.player, admin: sb.admin, summary: sb.summary, commands: sb.commands, session: sb.session });
  const here = sb.session.whereabouts()!.present[0]!.id as string;
  return { sb, server, here };
}
type Res = { accepted: boolean; results?: Array<{ type: string; accepted: boolean; reason?: string }> };
const call = (server: McpServer, mid: string, entry: unknown) => server.callTool("recordTexture", { messageId: mid, items: [{ type: "ownLife", entry }] }) as Promise<Res>;

describe("recordTexture ownLife (houseguest-scoped canon, ORW-1250 R3a)", () => {
  it("records a habit of a houseguest who is here, and a repeat of the same detail is a duplicate, not a second entry", async () => {
    const { server, here, sb } = setup();
    const a = await call(server, "r1", { npcId: here, category: "habit", text: "stirs the coffee counter-clockwise" });
    expect(a.results![0]).toMatchObject({ type: "ownLife", accepted: true });
    await call(server, "r2", { npcId: here, category: "habit", text: "stirs the coffee counter-clockwise" });
    const entries = ((sb.session as unknown as { canonLedger: { entries: Array<{ scope: { kind: string; id?: string } }> } }).canonLedger.entries).filter((e) => e.scope.kind === "houseguest");
    expect(entries).toHaveLength(1);
    expect(entries[0]!.scope.id).toBe(here);
  });

  it("refuses a houseguest who is not here, a category outside the own-life set, a card-style fact, and a wrong shape", async () => {
    const { server, here } = setup();
    expect((await call(server, "r3", { npcId: "npc:999", category: "habit", text: "hums while cooking" })).results![0]).toMatchObject({ accepted: false, reason: "not-present" });
    expect((await call(server, "r4", { npcId: here, category: "house-detail", text: "a red kettle" })).results![0]).toMatchObject({ accepted: false, reason: "bad-category" });
    expect((await call(server, "r5", { npcId: here, text: "hums while cooking" })).results![0]).toMatchObject({ accepted: false, reason: "bad-shape" });
    const trust = await call(server, "r6", { npcId: here, category: "habit", text: "trusts the player more than anyone, 0.8" });
    expect(trust.results![0]!.accepted).toBe(false); // relationships and numbers are fenced by the ledger itself
  });

  it("is refused when the canon setting is off", async () => {
    const { server, here, sb } = setup();
    sb.session.setRoomCanonEnabled(false);
    expect((await call(server, "r7", { npcId: here, category: "habit", text: "hums while cooking" })).results![0]).toMatchObject({ accepted: false, reason: "off" });
  });
});
