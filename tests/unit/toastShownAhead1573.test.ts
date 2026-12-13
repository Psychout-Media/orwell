import { describe, it, expect } from "vitest";
import { GameSessionRegistry } from "../../src/composition/registry";
import { McpServer } from "../../src/adapters/mcp/McpServer";
import { PLAYER } from "../../src/domain/ids";
import { GameSessionAdapter } from "../../src/adapters/engine/GameSessionAdapter";
import { advancePremiere } from "../support/premiereAdvance";
import { resolvePending } from "../../features/support/answerPending";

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

  for (const seed of [41, 44]) {
    it(`seed ${seed} (slice 3): toasts shown during the entrances count only for houseguests who have walked in, and those are never released at the circle`, async () => {
      const sb = new GameSessionRegistry().sandboxFor(`t1573-${n++}`);
      sb.session.setPremiereEntrancesEnabled(true);
      sb.session.createCharacter({ playerName: "The Player", seed });
      const server = new McpServer("player", { player: sb.player, admin: sb.admin, summary: sb.summary, commands: sb.commands, session: sb.session });
      const ent = () => sb.session.premiereIntros()!.entrance!;
      for (let i = 0; i < 40 && (ent().arrivedNames!.length < 5 || !ent().playerInside); i++) sb.session.advanceGame();
      expect(ent().stage).toBe("entrances");
      const inside = [...ent().arrivedNames!];
      const pe = sb.session.snapshot().live!.premiereEntrance!;
      const outsideIds = pe.order.slice(pe.arrived).filter((id) => id !== PLAYER);
      expect(outsideIds.length).toBeGreaterThan(0);
      const allNames = (sb.session.snapshot().house!.npcs as Array<{ id: string; name: string }>);
      const outside = outsideIds.map((id) => allNames.find((h) => h.id === id)!.name);
      const seqBefore = sb.session.snapshot().beatSeq;
      const res = (await server.callTool("recordToastsShown", { names: [...inside, ...outside, "The Player"] })) as { recorded: number };
      expect(res.recorded, "only those inside count").toBe(inside.length);
      expect(sb.session.snapshot().beatSeq, "no beat moves for a write-back").toBe(seqBefore);
      expect(sb.session.snapshot().live!.premiereEntrance!.toastShown).not.toContain(PLAYER);
      for (const id of outsideIds) expect(sb.session.snapshot().live!.premiereEntrance!.toastShown).not.toContain(id);
      const toasts = new Map<string, number>(inside.map((x) => [x, 1]));
      let playerTurns = 0;
      for (let i = 0; i < 80 && ent().stage !== "done"; i++) {
        const v = sb.session.advanceGame();
        for (const x of releasedIn(v)) if (x.isPlayer) playerTurns++; else toasts.set(x.name, (toasts.get(x.name) ?? 0) + 1);
      }
      expect(ent().stage).toBe("done");
      expect([...toasts.entries()].filter(([, c]) => c !== 1), "every houseguest toasts exactly once").toEqual([]);
      for (const name of outside) expect(toasts.get(name), `${name} had not walked in, so is still released`).toBe(1);
      expect(toasts.size).toBe(ent().arrivedNames!.length);
      expect(playerTurns).toBe(1);
    });
  }

  it("slice 3, a played game: a houseguest whose toast was shown during the entrances is still introduced once when the circle is called", async () => {
    const reg = new GameSessionRegistry().sandboxFor(`t1573-${n++}`);
    const s = reg.session as GameSessionAdapter;
    s.setPremiereEntrancesEnabled(true); s.setBedRushEnabled(true); s.setHouseTourEnabled(true); s.setMeetTheCastEnabled(true);
    s.createCharacter({ playerName: "The Player", seed: 7 });
    s.noteMessage({ messageId: "m1" });
    const pe = () => s.snapshot().live!.premiereEntrance!;
    for (let i = 0; i < 40 && (pe().arrived < 6 || pe().arrived <= pe().playerPos); i++) advancePremiere(s);
    expect(pe().stage).toBe("entrances");
    const inside = s.premiereIntros()!.entrance!.arrivedNames!;
    expect((s.recordToastsShown({ names: inside })).recorded).toBe(inside.length);
    expect(pe().introduced, "nobody is introduced before the circle").toBeUndefined();
    for (let i = 0; i < 40 && pe().stage === "entrances"; i++) advancePremiere(s);
    expect(pe().stage).toBe("toast");
    expect(pe().introduced!.length, "the shown toasts are introduced as the circle arms").toBe(inside.length);
    for (let i = 0; i < 40 && pe().stage === "toast"; i++) { const v = advancePremiere(s); if (v.pending) resolvePending(v.pending, (req) => void s.submitDecision(req)); }
    const intro = pe().introduced!;
    expect(new Set(intro).size, "no one twice").toBe(intro.length);
    expect([...intro].sort()).toEqual([...pe().order].sort());
  });

  it("before the premiere or after the circle nothing is recorded, and a malformed call is refused", async () => {
    const sb = new GameSessionRegistry().sandboxFor(`t1573-${n++}`);
    sb.session.setPremiereEntrancesEnabled(true);
    sb.session.createCharacter({ playerName: "The Player", seed: 41 });
    const server = new McpServer("player", { player: sb.player, admin: sb.admin, summary: sb.summary, commands: sb.commands, session: sb.session });
    for (let i = 0; i < 80 && sb.session.premiereIntros()?.entrance?.stage !== "done"; i++) sb.session.advanceGame();
    expect(sb.session.premiereIntros()?.entrance?.stage).toBe("done");
    const names = (sb.session.snapshot().house!.npcs as Array<{ name: string }>).map((h) => h.name);
    expect(await server.callTool("recordToastsShown", { names })).toEqual({ recorded: 0 });
    await expect(server.callTool("recordToastsShown", { names: "everyone" })).rejects.toThrow();
  });
});
