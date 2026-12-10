import { describe, it, expect } from "vitest";
import { mkdtempSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { FileSaveStore } from "../../src/adapters/engine/FileSaveStore";
import { GameSessionRegistry } from "../../src/composition/registry";
import { composeRuntime } from "../../src/composition/runtime";
import { FakeClock } from "../../src/adapters/time/FakeClock";

/**
 * ORW-1566: ORW-1518 (the deferred-move ledger survives a restart), reached through the player channel of a seeded game. The player only talks in world-first turns
 * (`noteMessage` + `settleWorld`); the house's own moves are queued and fired by the engine; nothing is set by hand. A second runtime opened on the same save folder
 * is the restart. Roles only.
 */
const runtime = (seed: number, dir: string) => composeRuntime({ clock: new FakeClock(), seed, saveStore: new FileSaveStore(dir) }).registry as GameSessionRegistry;

describe("ORW-1566 played: the deferred-move ledger across a restart", () => {
  it("ORW-1518: the counts the house's own held moves earned in play are still there after the game is reopened from its save", async () => {
    const seed = 32, user = "orw1566-ledger";
    const dir = mkdtempSync(join(tmpdir(), "orwell-1566-"));
    const reg = runtime(seed, dir);
    const mcp = reg.resolver()("player", user);
    await mcp.callTool("createCharacter", { playerName: "The Player", seed, archetype: "floater" });
    const sess = reg.sandboxFor(user).session as any;
    await mcp.callTool("noteMessage", { messageId: "warm" });
    for (let i = 0; i < 150 && sess.deferredMoveStats().queued === 0; i++) {
      await mcp.callTool("noteMessage", { messageId: `m${i}`, worldFirst: true });
      await mcp.callTool("settleWorld", { messageId: `m${i}`, worldFirst: true });
    }
    const before = sess.deferredMoveStats();
    expect(before.queued, "the house held a move in play").toBeGreaterThanOrEqual(1);
    // one more turn so the save on disk is the one that carries the ledger
    await mcp.callTool("noteMessage", { messageId: "last", worldFirst: true });
    await mcp.callTool("settleWorld", { messageId: "last", worldFirst: true });
    const saved = sess.deferredMoveStats();
    const again = runtime(seed, dir);
    await again.resolver()("player", user).callTool("getGameState", {});
    expect(again.sandboxFor(user).session.deferredMoveStats(), "the reopened game has the same ledger").toEqual(saved);
  }, 120_000);
});
