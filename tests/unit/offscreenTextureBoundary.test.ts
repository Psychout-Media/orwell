import { describe, it, expect } from "vitest";
import { GameSessionAdapter } from "../../src/adapters/engine/GameSessionAdapter";
import { EngineCommandsAdapter } from "../../src/adapters/engine/EngineCommandsAdapter";
import { McpServer } from "../../src/adapters/mcp/McpServer";
import { PLAYER_TOOLS } from "../../src/surfaces/tools/registry";
import { buildSandbox } from "../support/sandbox";
import { GameSessionRegistry } from "../../src/composition/registry";

// Feature 0070 — off-screen society texture enrichment. The four-place write-back: proves both
// tools are on the player channel AND can be dispatched through McpServer.callTool. Roles only.

describe("0070 — off-screen texture enrichment reaches the engine over the MCP boundary", () => {
  function playerServer(): { server: McpServer; session: GameSessionAdapter; reg: GameSessionRegistry; user: string } {
    const reg = new GameSessionRegistry();
    const user = "tx-boundary";
    const sb = reg.sandboxFor(user);
    const session = sb.session;
    const commands = new EngineCommandsAdapter(sb.engine.events, sb.engine.knowledge);
    const server = new McpServer("player", { player: sb.player, admin: sb.admin, summary: sb.summary, commands, session });
    return { server, session, reg, user };
  }

  it("getOffscreenSceneSkeletons is on the player channel", () => {
    const names = PLAYER_TOOLS.map((t) => t.name);
    expect(names).toContain("getOffscreenSceneSkeletons");
  });

  it("recordOffscreenSceneTexture is on the player channel", () => {
    const names = PLAYER_TOOLS.map((t) => t.name);
    expect(names).toContain("recordOffscreenSceneTexture");
  });

  it("getOffscreenSceneSkeletons is not rejected as 'not available'", async () => {
    const { server, session } = playerServer();
    session.createCharacter({ playerName: "The Player", seed: 801 });
    const res = await server.callTool("getOffscreenSceneSkeletons", {});
    expect(Array.isArray(res)).toBe(true);
  });

  const LINES = ["two low voices, quickly hushed.", "a long whisper and a tight reply.", "murmuring that never quite carries."];

  it("returns nothing before a game starts, and the fixed tones once one has", async () => {
    const { server, session } = playerServer();
    expect(await server.callTool("getOffscreenSceneSkeletons", {})).toEqual([]);
    session.createCharacter({ playerName: "The Player", seed: 802 });
    const res = (await server.callTool("getOffscreenSceneSkeletons", {})) as { tone: string; brief: string; wanted: number }[];
    expect(res.map((r) => r.tone)).toEqual(["raised", "everyday", "tender", "hushed"]);
  });

  it("recordOffscreenSceneTexture dispatches, keeps the batch and stops asking for that tone", async () => {
    const { server, session } = playerServer();
    session.createCharacter({ playerName: "The Player", seed: 804 });
    expect(await server.callTool("recordOffscreenSceneTexture", { tone: "hushed", lines: LINES })).toEqual({ ok: true });
    const res = (await server.callTool("getOffscreenSceneSkeletons", {})) as { tone: string }[];
    expect(res.map((r) => r.tone)).not.toContain("hushed");
    expect(session.snapshot().soundBank).toEqual({ hushed: LINES });
    expect(session.snapshot().week).toBe(1);
  });

  for (const [field, extra] of [
    ["eventId", { eventId: "offscreen:gossip:0:0" }],
    ["witnessSet", { witnessSet: ["player"] }],
    ["hidden", { hidden: false }],
    ["relationshipDelta", { relationshipDelta: 0.5 }],
  ] as const) {
    it(`refuses a write-back carrying ${field}`, async () => {
      const { server, session } = playerServer();
      session.createCharacter({ playerName: "The Player", seed: 807 });
      await expect(server.callTool("recordOffscreenSceneTexture", { tone: "hushed", lines: LINES, ...extra })).rejects.toThrow(field);
    });
  }

  it("refuses a missing tone or missing lines", async () => {
    const { server, session } = playerServer();
    session.createCharacter({ playerName: "The Player", seed: 810 });
    await expect(server.callTool("recordOffscreenSceneTexture", { lines: LINES })).rejects.toThrow(/tone/);
    await expect(server.callTool("recordOffscreenSceneTexture", { tone: "hushed" })).rejects.toThrow(/lines/);
    await expect(server.callTool("recordOffscreenSceneTexture", { tone: "hushed", lines: [4] })).rejects.toThrow(/lines/);
  });
});
