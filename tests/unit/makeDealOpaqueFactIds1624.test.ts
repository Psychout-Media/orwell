import { it, expect } from "vitest";
import { McpServer } from "../../src/adapters/mcp/McpServer";

/** ORW-1624: the player holds opaque fact ids, so the ids nested in a deal's `leverage` and `tradedSecret` are resolved at the boundary too, not only a top-level `factId`. Roles only. */
it("makeDeal resolves the fact ids one level down before the engine sees them", async () => {
  let seen: Record<string, unknown> | undefined;
  const session = { makeDeal: (req: Record<string, unknown>) => { seen = req; return { ok: true }; } };
  const server = new McpServer("player", { session, resolveFactId: (id: string) => `real:${id}` } as never);
  await server.callTool("makeDeal", { with: "npc:1", kind: "vote", terms: "a vote", leverage: { factId: "op1" }, tradedSecret: { factId: "op2" }, idempotencyKey: "k" });
  expect(seen).toMatchObject({ leverage: { factId: "real:op1" }, tradedSecret: { factId: "real:op2" } });
});
