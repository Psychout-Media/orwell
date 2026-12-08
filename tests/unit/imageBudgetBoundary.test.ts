import { describe, it, expect } from "vitest";
import { GameSessionAdapter } from "../../src/adapters/engine/GameSessionAdapter";
import { EngineCommandsAdapter } from "../../src/adapters/engine/EngineCommandsAdapter";
import { McpServer } from "../../src/adapters/mcp/McpServer";
import { IMAGE_BUDGET } from "../../src/engine/imageConstants";
import { buildSandbox } from "../support/sandbox";

// IMG-NEW-1 — the image-generation budget (`IMAGE_BUDGET`) was a DEAD constant: generation, the most
// expensive lever, was bounded by nothing. The cap is enforced in `recordImageBeat` and MUST be
// reachable over the MCP boundary (the four-place write-back template). Roles only — image refs are
// opaque strings, houseguests are engine ids.

function playerServer(): { server: McpServer; commands: EngineCommandsAdapter } {
  const sb = buildSandbox(1);
  const session = new GameSessionAdapter();
  const commands = new EngineCommandsAdapter(sb.engine.events, sb.engine.knowledge);
  const server = new McpServer("player", { player: sb.player, admin: sb.admin, summary: sb.summary, commands, session });
  return { server, commands };
}

describe("IMG-NEW-1 — recordImageBeat enforces the generation budget over the MCP boundary", () => {
  it("the season-start move-in shoot is exempt: a first image per houseguest never trips the cap", async () => {
    const { server } = playerServer();
    // A full 16-houseguest cast move-in shoot — far past both caps — must all succeed (FIRST image each).
    for (let i = 0; i < 16; i++) {
      const res = (await server.callTool("recordImageBeat", {
        houseguestId: `npc:${i}`, imageRef: `move-in-${i}`,
      })) as { eventId: string };
      expect(res.eventId).toBeTruthy();
    }
  });

  it("RE-generations of an already-portrayed houseguest are metered and refused past the per-turn cap", async () => {
    const { server } = playerServer();
    // First image = exempt move-in portrait.
    await server.callTool("recordImageBeat", { houseguestId: "npc:1", imageRef: "move-in" });
    // The next `perTurnCap` re-shoots in the same turn window are metered but allowed.
    for (let i = 0; i < IMAGE_BUDGET.perTurnCap; i++) {
      const res = (await server.callTool("recordImageBeat", {
        houseguestId: "npc:1", imageRef: `re-shoot-${i}`,
      })) as { eventId: string };
      expect(res.eventId).toBeTruthy();
    }
    // The one past the cap is a deliberate engine refusal (so the FE loop stops re-shooting).
    await expect(
      server.callTool("recordImageBeat", { houseguestId: "npc:1", imageRef: "over-cap" }),
    ).rejects.toThrow(/budget/i);
  });

  it("the cap counts ACROSS houseguests within a turn (a backfill(force) re-shoot of the cast is bounded)", async () => {
    const { server } = playerServer();
    // Move-in every houseguest first (exempt), then re-shoot the cast in one turn (the backfill abuse).
    for (let i = 0; i < 6; i++) await server.callTool("recordImageBeat", { houseguestId: `npc:${i}`, imageRef: `move-in-${i}` });
    let allowed = 0;
    for (let i = 0; i < 6; i++) {
      try {
        await server.callTool("recordImageBeat", { houseguestId: `npc:${i}`, imageRef: `reshoot-${i}` });
        allowed++;
      } catch {
        /* refused past the cap */
      }
    }
    expect(allowed).toBe(IMAGE_BUDGET.perTurnCap); // exactly perTurnCap metered re-generations land, the rest refused
  });
});

// BE-5 — recordImageBeat now carries the same optional sync-spine `expectedBeatSeq` field every other
// mutating write-back on this port has (0065 Part A parity). The behavioral CAS guard itself is covered
// end to end (adapter + registry-wired beatSeqProvider) in tests/unit/syncSpine.test.ts; this proves the
// MCP boundary's own arg-shape guard (`McpServer.requireShape`'s `recordImageBeat` case) is wired for the
// new field too — the four-place write-back gotcha (CLAUDE.md) means step 1-2 (port+adapter) can ship
// while step 4 (this shape guard) silently stays unwired.
describe("BE-5 — recordImageBeat's expectedBeatSeq is shape-guarded at the MCP boundary", () => {
  it("a malformed (non-number) expectedBeatSeq is refused before it ever reaches the adapter", async () => {
    const { server } = playerServer();
    await expect(
      server.callTool("recordImageBeat", { houseguestId: "npc:1", imageRef: "move-in", expectedBeatSeq: "not-a-number" }),
    ).rejects.toThrow(/expectedBeatSeq/);
  });

  it("a well-typed numeric expectedBeatSeq is accepted (shape-valid; unwired provider here ⇒ no-op CAS)", async () => {
    const { server } = playerServer();
    const res = (await server.callTool("recordImageBeat", {
      houseguestId: "npc:1", imageRef: "move-in", expectedBeatSeq: 0,
    })) as { eventId: string };
    expect(res.eventId).toBeTruthy();
  });
});

describe("ORW-1386 - casting re-shoots keep their shown records before the first competition", () => {
  const reshootCast = async (hoh: unknown) => {
    const { server, commands } = playerServer();
    commands.setBoardProvider(() => ({ week: 1, hoh }));
    for (let i = 0; i < 15; i++) await server.callTool("recordImageBeat", { houseguestId: `npc:${i}`, imageRef: `move-in-${i}` });
    let allowed = 0;
    for (let i = 0; i < 15; i++) await server.callTool("recordImageBeat", { houseguestId: `npc:${i}`, imageRef: `reshoot-${i}` }).then(() => { allowed++; }, () => {});
    return { server, allowed };
  };

  it("every houseguest's first re-shoot is recorded; second re-shoots are metered", async () => {
    const { server, allowed } = await reshootCast(null);
    expect(allowed).toBe(15);
    let second = 0;
    for (let i = 0; i < 15; i++) await server.callTool("recordImageBeat", { houseguestId: `npc:${i}`, imageRef: `again-${i}` }).then(() => { second++; }, () => {});
    expect(second).toBe(IMAGE_BUDGET.perTurnCap);
  });

  it("once a head of household exists the first re-shoot is metered as before", async () => {
    expect((await reshootCast({ id: "npc:1", name: "x" })).allowed).toBe(IMAGE_BUDGET.perTurnCap);
  });
});
