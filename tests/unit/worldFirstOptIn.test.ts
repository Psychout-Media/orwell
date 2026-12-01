import { describe, it, expect } from "vitest";
import { GameSessionRegistry } from "../../src/composition/registry";
import { composeRuntime } from "../../src/composition/runtime";
import { FakeClock } from "../../src/adapters/time/FakeClock";

/**
 * World first, slice S0 (ORW-1247 / TC-2.2): `noteMessage` takes an optional per-turn opt-in `worldFirst`. Without it (or with false) the engine export is byte-identical to a call that never knew the field;
 * with it, only the memory-only marker `worldFirstTurn` is set, and it never reaches a save.
 */
async function start(seed: number, user: string, minuteMap = true) {
  const reg = composeRuntime({ clock: new FakeClock(), seed }).registry as GameSessionRegistry;
  const mcp = reg.resolver()("player", user);
  await mcp.callTool("createCharacter", { playerName: "The Player", seed, archetype: "floater" });
  const sess = reg.sandboxFor(user).session as any;
  sess.setMinuteMapEnabled(minuteMap); // production runs with the minute map on; only the byte-identity claim below needs the old re-seat (with the map on, the first tick after an opted-in message leaves the map where it is, by design)
  return { mcp, sess };
}
const exportOf = (sess: any) => JSON.stringify(sess.snapshot());
/** The save of a session that has opted in carries its world-first memory (S4: the minute step and the room-rate bound), under one key; every other byte is the setting-off save. */
const withoutWorldFirst = (sess: any) => JSON.stringify({ ...sess.snapshot(), worldFirst: undefined });

describe("noteMessage worldFirst opt-in", () => {
  it("absent, false and true all leave the save byte-identical; only the memory marker differs", async () => {
    const a = await start(7, "wf", false);
    const b = await start(7, "wf", false);
    const c = await start(7, "wf", false);
    expect(exportOf(a.sess)).toBe(exportOf(b.sess));
    const ra = await a.mcp.callTool("noteMessage", { messageId: "m1" });
    const rb = await b.mcp.callTool("noteMessage", { messageId: "m1", worldFirst: false });
    const rc = await c.mcp.callTool("noteMessage", { messageId: "m1", worldFirst: true });
    expect(JSON.stringify(rb)).toBe(JSON.stringify(ra));
    expect(JSON.stringify(rc)).toBe(JSON.stringify(ra));
    expect(exportOf(b.sess)).toBe(exportOf(a.sess));
    expect(exportOf(a.sess)).not.toContain('"worldFirst"'); // a setting-off save is byte-identical to main: the key is absent
    expect(exportOf(b.sess)).not.toContain('"worldFirst"');
    expect(withoutWorldFirst(c.sess)).toBe(exportOf(a.sess)); // opted in: the same save plus the one memory key
    expect(c.sess.snapshot().worldFirst).toBeDefined();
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

  it("the per-turn memory is saved only while an opted-in turn's memory exists (amended: a reload continues the same game); a non-boolean worldFirst is refused", async () => {
    const { mcp, sess } = await start(13, "wf-e");
    expect(exportOf(sess)).not.toContain('"worldFirst"');
    await mcp.callTool("noteMessage", { messageId: "m1", worldFirst: true });
    expect(exportOf(sess)).not.toContain("worldFirstTurn"); // the field's name never appears; the marker is the key's `turn`
    expect(sess.snapshot().worldFirst.turn).toBe("m1");
    await mcp.callTool("noteMessage", { messageId: "m2" }); // a message that does not opt in ends the per-turn memory; the step's counters stay (the session has opted in once)
    expect(sess.snapshot().worldFirst.turn).toBeUndefined();
    expect(sess.snapshot().worldFirst.msgNo).toBe(1);
    await expect(Promise.resolve(mcp.callTool("noteMessage", { messageId: "m3", worldFirst: "yes" }))).rejects.toThrow();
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
