import { describe, it, expect } from "vitest";
import { GameSessionRegistry } from "../../src/composition/registry";
import { composeRuntime } from "../../src/composition/runtime";
import { FakeClock } from "../../src/adapters/time/FakeClock";

/**
 * World first, slice S0 (ORW-1247 / TC-2.2): `noteMessage` takes an optional per-turn opt-in `worldFirst`. Without it (or with false) the engine export is byte-identical to a call that never knew the field;
 * with it, the memory-only marker `worldFirstTurn` is set (it never reaches a save); since S4 the player-facing map is also not re-seated by the society tick, so the save may differ in the map alone.
 */
async function start(seed: number, user: string) {
  const reg = composeRuntime({ clock: new FakeClock(), seed }).registry as GameSessionRegistry;
  const mcp = reg.resolver()("player", user);
  await mcp.callTool("createCharacter", { playerName: "The Player", seed, archetype: "floater" });
  const sess = reg.sandboxFor(user).session as any;
  return { mcp, sess };
}
const exportOf = (sess: any) => JSON.stringify(sess.snapshot());

describe("noteMessage worldFirst opt-in", () => {
  it("absent, false and true all leave the save byte-identical; only the memory marker differs", async () => {
    const a = await start(7, "wf");
    const b = await start(7, "wf");
    const c = await start(7, "wf");
    expect(exportOf(a.sess)).toBe(exportOf(b.sess));
    const ra = await a.mcp.callTool("noteMessage", { messageId: "m1" });
    const rb = await b.mcp.callTool("noteMessage", { messageId: "m1", worldFirst: false });
    const rc = await c.mcp.callTool("noteMessage", { messageId: "m1", worldFirst: true });
    expect(JSON.stringify(rb)).toBe(JSON.stringify(ra));
    expect(JSON.stringify(rc)).toBe(JSON.stringify(ra));
    expect(exportOf(b.sess)).toBe(exportOf(a.sess));
    // Slice S4: an opted-in message keeps the player-facing map from re-seating on the society tick (the house moves on game minutes instead), so its export may differ in that map and what the house saw of it, and in nothing else.
    const strip = (sess: any) => { const o = JSON.parse(exportOf(sess)); for (const k of ["presence", "presenceTenure", "presenceZone", "npcSightings", "lastSeenAt", "trackedSightings", "lastSeenMood"]) delete o[k]; return JSON.stringify(o); };
    expect(strip(c.sess)).toBe(strip(a.sess));
    expect(a.sess.worldFirstTurn).toBeNull();
    expect(b.sess.worldFirstTurn).toBeNull();
    expect(c.sess.worldFirstTurn).toBe("m1");
  });

  it("the marker is per turn: the next message without the field clears it; a retried id changes nothing", async () => {
    const { mcp, sess } = await start(11, "wf-d");
    await mcp.callTool("noteMessage", { messageId: "m1", worldFirst: true });
    expect(sess.worldFirstTurn).toBe("m1");
    await mcp.callTool("noteMessage", { messageId: "m1" }); // a retry of the same id is not accepted and must not clear the marker
    expect(sess.worldFirstTurn).toBe("m1");
    await mcp.callTool("noteMessage", { messageId: "m2" });
    expect(sess.worldFirstTurn).toBeNull();
  });

  it("the marker is never serialized, and a non-boolean worldFirst is refused", async () => {
    const { mcp, sess } = await start(13, "wf-e");
    await mcp.callTool("noteMessage", { messageId: "m1", worldFirst: true });
    expect(exportOf(sess)).not.toContain("worldFirst");
    await expect(Promise.resolve(mcp.callTool("noteMessage", { messageId: "m2", worldFirst: "yes" }))).rejects.toThrow();
  });

  it("TC-2.2 crit 1: three plain messages cost fifteen game minutes, with the setting on and off alike", async () => {
    const delta = async (user: string, wf: boolean) => {
      const { mcp, sess } = await start(5, user);
      await mcp.callTool("noteMessage", { messageId: "warm" }); // starts the clock
      const t0 = sess.live.nightDepth as number;
      for (const id of ["m1", "m2", "m3"]) await mcp.callTool("noteMessage", wf ? { messageId: id, worldFirst: true } : { messageId: id });
      return (sess.live.nightDepth as number) - t0;
    };
    const off = await delta("wf", false);
    const on = await delta("wf", true);
    expect(off).toBeCloseTo(15 / 60, 6);
    expect(on).toBeCloseTo(15 / 60, 6);
  });
});
