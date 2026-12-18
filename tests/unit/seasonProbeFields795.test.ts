import { readFileSync } from "node:fs";
import { describe, it, expect } from "vitest";
import { GameSessionAdapter } from "../../src/adapters/engine/GameSessionAdapter";
import { McpServer } from "../../src/adapters/mcp/McpServer";
import { EngineCommandsAdapter } from "../../src/adapters/engine/EngineCommandsAdapter";
import { AllianceStore } from "../../src/engine/alliances";
import { RelationshipModel } from "../../src/engine/relationships";
import { buildSandbox } from "../support/sandbox";
import { PLAYER } from "../../src/domain/ids";
import type { EntityId } from "../../src/domain/ids";

/**
 * ORW-795 season probe, field-name pin. The L3 season driver (scripts/live-run/live_week.py) reads two optional fields of the player's `gameStatus`
 * to stage and judge a spoken yes to an alliance pitch: `alliancePitches` (a pitch is open) and `alliances` (the player is in). A wrong name would
 * print "n" all season and read as a failed check. This reads both through the same door the driver uses (the player channel's callTool) on the
 * real session, and pins that the driver script names exactly these fields and the per-entry keys it reads.
 */
interface Pokeable { alliances: AllianceStore }
const poke = (s: GameSessionAdapter): Pokeable => s as unknown as Pokeable;

function mk(seed: number): { server: McpServer; s: GameSessionAdapter; rel: RelationshipModel; ids: EntityId[] } {
  const sb = buildSandbox(seed);
  const rel = new RelationshipModel(0.5);
  const s = new GameSessionAdapter(rel);
  s.setCampaignsEnabled(true);
  const commands = new EngineCommandsAdapter(sb.engine.events, sb.engine.knowledge);
  const server = new McpServer("player", { player: sb.player, admin: sb.admin, summary: sb.summary, commands, session: s });
  s.createCharacter({ playerName: "The Player", seed });
  const ids = (s.snapshot().house?.npcs ?? []).map((n) => n.id);
  return { server, s, rel, ids };
}

describe("ORW-795 probe reads the engine's real gameStatus fields", () => {
  it("a pitch shows under alliancePitches, then the player's own alliances list, through callTool", async () => {
    const { server, s, rel, ids } = mk(7);
    for (const [x, y] of [[PLAYER, ids[0]!], [ids[0]!, PLAYER]] as const) { const e = rel.edge(x, y); e.trust = 0.85; e.affinity = 0.85; }
    const a = poke(s).alliances.add("The Brigade", ids[0]!, [ids[0]!, ids[1]!], 1);
    poke(s).alliances.reveal(a.id, PLAYER);

    const open = (await server.callTool("gameStatus", {})) as { alliancePitches?: Array<{ id: string; name: string }>; alliances?: unknown[] };
    expect(open.alliancePitches?.[0]?.id).toBe(a.id); // the driver reads .id off each pitch
    expect(open.alliancePitches?.[0]?.name).toBe("The Brigade");
    expect(open.alliances).toBeUndefined(); // absent (not an empty list) until the player is in

    await server.callTool("joinAlliance", { allianceId: a.id });
    const inList = (await server.callTool("gameStatus", {})) as { alliancePitches?: unknown[]; alliances?: Array<{ id: string; name: string }> };
    expect(inList.alliances?.map((x) => x.id)).toContain(a.id); // the driver compares ids before and after
    expect(inList.alliancePitches).toBeUndefined();
  });

  it("the driver script names exactly these fields", () => {
    const src = readFileSync(new URL("../../scripts/live-run/live_week.py", import.meta.url), "utf8");
    expect(src).toMatch(/gs\.get\("alliancePitches"\)/);
    expect(src).toMatch(/gs\.get\("alliances"\)/);
    expect(src).toMatch(/\.get\("alliances"\)/);
    expect(src).not.toMatch(/alliancePitch\b(?!es)/); // no near-miss spelling
  });

  // ORW-796: the eviction leg reads, from the same real session, the player's name and the engine's evicted list, and from the pending card its kind. The kind strings are the ones the played
  // eviction test (tests/uat/realPathPlayerEvicted.test.ts, heavy lane) already sees on `getGameState().pending.kind`; here the driver, the report, the ledger and the engine are pinned to the same names.
  it("ORW-796: the eviction leg's reads exist on the real session", async () => {
    const { server } = mk(11);
    const state = (await server.callTool("getGameState", {})) as { player?: { name?: string } };
    expect(typeof state.player?.name).toBe("string"); // the driver compares the player's first name to the evicted names
    const recap = (await server.callTool("seasonRecap", {})) as { evicted?: unknown };
    expect(Array.isArray(recap.evicted)).toBe(true); // an array of refs; empty before the first eviction
  });

  it("ORW-796: the driver, the report and the ledger name the same card kinds and ledger fields as the engine", () => {
    const read = (rel: string): string => readFileSync(new URL(`../../${rel}`, import.meta.url), "utf8");
    const port = read("src/ports/GameSession.ts");
    const report = read("scripts/live-run/l3_read.py");
    const driver = read("scripts/live-run/live_week.py");
    const ledger = read("frontend/src/orwell_sync_ledger.py");
    for (const kind of ["exit-interview", "spectator-choice"]) {
      expect(port, `the engine's pending kinds name ${kind}`).toContain(`"${kind}"`);
      expect(report, `the report counts ${kind}`).toContain(`"${kind}"`);
    }
    expect(driver).toMatch(/pk\.get\("kind"\)/); // card_kind comes from getGameState().pending.kind
    expect(driver).toMatch(/"card_kind"/);
    expect(report).toMatch(/\.get\("card_kind"\)/);
    for (const f of ["beatSeqBefore", "beatSeqAfter", "toolsCalled"]) {
      expect(ledger, `the sync ledger writes ${f}`).toContain(`"${f}"`);
      expect(report, `the report reads ${f}`).toContain(f);
    }
    expect(report).toContain('"advanceGame"');
    expect(read("src/surfaces/tools/registry.ts")).toContain("advanceGame");
  });
});
