import { describe, it, expect } from "vitest";
import { GameSessionRegistry } from "../../src/composition/registry";
import { McpServer } from "../../src/adapters/mcp/McpServer";
import { PLAYER } from "../../src/domain/ids";

/**
 * ORW-1573 (the 11-28 shape): two toasts released, ONE reply voices the whole circle, and the engine then released every one of those houseguests again, so they toasted twice. A toast the player was shown is
 * written back (`recordToastsShown`, over the MCP boundary) and that houseguest is never released again. The player's own slot is never taken by it. Roles only.
 */
let n = 0;
function circle(seed: number) {
  const sb = new GameSessionRegistry().sandboxFor(`t1573-${n++}`);
  sb.session.setPremiereEntrancesEnabled(true);
  sb.session.createCharacter({ playerName: "The Player", seed });
  for (let i = 0; i < 40 && sb.session.premiereIntros()?.entrance?.stage === "entrances"; i++) sb.session.advanceGame();
  const server = new McpServer("player", { player: sb.player, admin: sb.admin, summary: sb.summary, commands: sb.commands, session: sb.session });
  return { sb, server };
}
type Detail = { speakers?: Array<string | { id: string; name: string; isPlayer?: boolean }>; closed?: boolean };
const releasedIn = (v: { event?: { detail?: unknown } | null }) => ((v.event?.detail as Detail | undefined)?.speakers ?? []).filter((x): x is { id: string; name: string; isPlayer?: boolean } => typeof x !== "string");

describe("ORW-1573: a toast shown ahead of its release is never released again", () => {
  for (const seed of [41, 44]) {
    it(`seed ${seed}: two released, one reply voices the whole circle; every houseguest toasts exactly once and the player keeps their turn`, async () => {
      const { sb, server } = circle(seed);
      const toasts = new Map<string, number>();
      let playerTurns = 0;
      const release = () => {
        const v = sb.session.advanceGame();
        for (const x of releasedIn(v)) if (x.isPlayer) playerTurns++; else toasts.set(x.name, (toasts.get(x.name) ?? 0) + 1);
        return v;
      };
      while (toasts.size < 2) release();
      const everyone = sb.session.premiereIntros()!.entrance!.arrivedNames!;
      const ahead = everyone.filter((name) => !toasts.has(name));
      const seqBefore = sb.session.snapshot().beatSeq;
      const res = (await server.callTool("recordToastsShown", { names: [...everyone, "The Player", "The host"] })) as { recorded: number };
      expect(res.recorded).toBe(ahead.length);
      for (const name of ahead) toasts.set(name, (toasts.get(name) ?? 0) + 1);
      expect(sb.session.snapshot().beatSeq, "no beat moves for a write-back").toBe(seqBefore);
      expect(((await server.callTool("recordToastsShown", { names: ahead })) as { recorded: number }).recorded).toBe(0);
      for (let i = 0; i < 40 && sb.session.premiereIntros()?.entrance?.stage === "toast"; i++) release();
      expect(sb.session.premiereIntros()?.entrance?.stage).toBe("done");
      expect([...toasts.values()].every((c) => c === 1), JSON.stringify([...toasts])).toBe(true);
      expect(toasts.size).toBe(everyone.length);
      expect(playerTurns).toBe(1);
      expect(sb.session.snapshot().live!.premiereEntrance!.toastShown).not.toContain(PLAYER);
    });
  }

  it("outside the toast nothing is recorded, and a malformed call is refused", async () => {
    const sb = new GameSessionRegistry().sandboxFor(`t1573-${n++}`);
    sb.session.setPremiereEntrancesEnabled(true);
    sb.session.createCharacter({ playerName: "The Player", seed: 41 });
    sb.session.advanceGame();
    const server = new McpServer("player", { player: sb.player, admin: sb.admin, summary: sb.summary, commands: sb.commands, session: sb.session });
    expect(sb.session.premiereIntros()?.entrance?.stage).toBe("entrances");
    expect(await server.callTool("recordToastsShown", { names: sb.session.premiereIntros()!.entrance!.arrivedNames })).toEqual({ recorded: 0 });
    await expect(server.callTool("recordToastsShown", { names: "everyone" })).rejects.toThrow();
  });
});
