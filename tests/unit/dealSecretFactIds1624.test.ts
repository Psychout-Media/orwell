import { describe, it, expect } from "vitest";
import { McpServer } from "../../src/adapters/mcp/McpServer";
import { buildSandbox } from "../support/sandbox";

/** ORW-1624 review: the opaque fact ids the player holds are turned back at the boundary for a deal's nested secrets (`leverage`, `tradedSecret`) as well as a top-level `factId`. Roles only. */
describe("a deal's nested secret ids are resolved at the boundary", () => {
  it("resolves leverage.factId and tradedSecret.factId, and leaves the rest of the call alone", async () => {
    const sb = buildSandbox(1);
    let seen: Record<string, unknown> | undefined;
    const session = { makeDeal: (a: Record<string, unknown>) => { seen = a; return { ok: true }; } } as never;
    const server = new McpServer("player", { player: sb.player, admin: sb.admin, summary: sb.summary, commands: {} as never, session, resolveFactId: (id: string) => `real:${id}` });
    await server.callTool("makeDeal", { with: "npc:1", kind: "alliance", terms: "t", leverage: { factId: "opaque-a" }, tradedSecret: { factId: "opaque-b", about: "npc:2" } });
    const s = seen as { leverage: { factId: string }; tradedSecret: { factId: string; about: string }; terms: string };
    expect(s.leverage.factId).toBe("real:opaque-a");
    expect(s.tradedSecret).toEqual({ factId: "real:opaque-b", about: "npc:2" });
    expect(s.terms).toBe("t");
  });
});
