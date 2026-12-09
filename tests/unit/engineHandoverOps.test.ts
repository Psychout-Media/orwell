import { describe, it, expect } from "vitest";
import { mkdtempSync, writeFileSync, existsSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { EngineOwnership } from "../../src/adapters/engine/EngineOwnership";
import { createEngineSwitchOps, type HandoverRuntime } from "../../src/composition/handover";

/** ORW-1475: the hand-over ops order the steps over a faked runtime (no engine, no disk game): who may call what, in which order, and what each answer reports. */
function fake(own: EngineOwnership | undefined, calls: string[], users: string[] = ["a", "b"]): HandoverRuntime {
  return {
    ownership: own,
    registry: { usernames: () => users, loadedVersionOf: (u) => (u === "a" ? 7 : undefined) },
    catchUp: () => { calls.push("catchUp"); return { reloaded: ["a"], warmed: ["b", "c"], dropped: [] }; },
    flushSavesAsync: async () => { calls.push("flush"); },
  };
}
const file = (): string => join(mkdtempSync(join(tmpdir(), "handover-")), ".engine-owner.json");

describe("createEngineSwitchOps", () => {
  it("refuses an engine that was not started in a slot", () => {
    expect(() => createEngineSwitchOps({ runtime: fake(undefined, []), drain: async () => {} })).toThrow(/slot/);
  });

  it("quiesce closes intake, drains, flushes, then stops owning, in that order, and reports the hold", async () => {
    const f = file(); const calls: string[] = [];
    const own = new EngineOwnership({ file: f, id: "old", standby: false });
    let t = 1000;
    const ops = createEngineSwitchOps({
      runtime: fake(own, calls),
      drain: async (ms) => { calls.push(`drain:${ms}`); expect(own.admits()).toBe(false); },
      now: () => (t += 40),
    });
    const r = await ops.quiesce();
    expect(calls).toEqual(["drain:5000", "flush"]);
    expect(r).toMatchObject({ ok: true, ms: 40, quiesced: true, residentGames: 2, loadedVersions: [7, 0] });
    expect(own.isQuiesced()).toBe(true);
    // a second quiesce (this engine is no longer the owner) is refused and does nothing
    calls.length = 0;
    const again = await ops.quiesce();
    expect(again).toMatchObject({ ok: false, reason: "not the owner" });
    expect(calls).toEqual([]);
  });

  it("resume gives the old engine its intake back (a switch that was abandoned)", async () => {
    const own = new EngineOwnership({ file: file(), id: "old", standby: false });
    const ops = createEngineSwitchOps({ runtime: fake(own, []), drain: async () => {}, drainMs: 10, flushMs: 10 });
    await ops.quiesce();
    const r = await ops.resume();
    expect(r).toMatchObject({ ok: true, isOwner: true, quiesced: false });
  });

  it("catch-up reports counts only and never takes ownership; adopt does one last catch-up, then takes it", async () => {
    const f = file(); const calls: string[] = [];
    const old = new EngineOwnership({ file: f, id: "old", standby: false });
    const next = new EngineOwnership({ file: f, id: "new", standby: true });
    const ops = createEngineSwitchOps({ runtime: fake(next, calls), drain: async () => {} });
    const c = await ops.catchUp();
    expect(c).toMatchObject({ ok: true, reloaded: 1, warmed: 2, dropped: 0, isOwner: false });
    old.quiesce();
    calls.length = 0;
    const a = await ops.adopt();
    expect(calls).toEqual(["catchUp"]);
    expect(a).toMatchObject({ ok: true, isOwner: true, owner: "new" });
    expect(typeof a.epoch).toBe("number");
    // adopting twice is harmless and does not catch up again
    calls.length = 0;
    expect(await ops.adopt()).toMatchObject({ ok: true, already: true });
    expect(calls).toEqual([]);
    expect(ops.state()).toMatchObject({ slot: "new", owner: "new", admits: true });
  });

  it("the self-check plays a game of its own and probes the data dir; a broken loop or an unwritable dir is reported, never thrown", async () => {
    const own = new EngineOwnership({ file: file(), id: "new", standby: false });
    const calls: string[] = [];
    const runtime = { ...fake(own, calls), probeDataDir: () => { calls.push("probe"); } };
    expect(await createEngineSwitchOps({ runtime, drain: async () => {} }).selftest()).toMatchObject({ ok: true });
    expect(calls).toEqual(["probe"]);
    const broken = createEngineSwitchOps({ runtime, drain: async () => {}, selftest: async () => { throw new Error("a new game did not start"); } });
    expect(await broken.selftest()).toMatchObject({ ok: false, reason: "a new game did not start" });
    const readOnly = createEngineSwitchOps({ runtime: { ...runtime, probeDataDir: () => { throw new Error("EROFS"); } }, drain: async () => {} });
    expect(await readOnly.selftest()).toMatchObject({ ok: false, reason: "EROFS" });
  });

  it("state reads an empty owner record as no owner", () => {
    const own = new EngineOwnership({ file: file(), id: "x", standby: true });
    expect(createEngineSwitchOps({ runtime: fake(own, [], []), drain: async () => {} }).state()).toMatchObject({ owner: null, epoch: 0, isOwner: false, residentGames: 0 });
  });

  it("fromEnv: no slot means no ownership; a slot names the record file (default or explicit) and standby reads 1/true/yes/on", () => {
    const dir = mkdtempSync(join(tmpdir(), "own-env-"));
    expect(EngineOwnership.fromEnv(dir, {})).toBeUndefined();
    expect(EngineOwnership.fromEnv(dir, { ORWELL_ENGINE_SLOT: "  " })).toBeUndefined();
    const plain = EngineOwnership.fromEnv(`${dir}/`, { ORWELL_ENGINE_SLOT: "blue" })!;
    expect(plain.isOwner()).toBe(true);                       // not standby: it claimed the unowned dir
    expect(existsSync(join(dir, ".engine-owner.json"))).toBe(true);
    const waiting = EngineOwnership.fromEnv(dir, { ORWELL_ENGINE_SLOT: "green", ORWELL_ENGINE_STANDBY: "ON" })!;
    expect(waiting.isOwner()).toBe(false);
    const elsewhere = join(dir, "other.json");
    const custom = EngineOwnership.fromEnv(dir, { ORWELL_ENGINE_SLOT: "x", ORWELL_ENGINE_OWNER_FILE: elsewhere })!;
    expect(custom.isOwner()).toBe(true);
    expect(existsSync(elsewhere)).toBe(true);
  });

  it("an owner record that is not valid (garbage, wrong types) names nobody; a record with no timestamp still reads", () => {
    const f = file();
    const own = new EngineOwnership({ file: f, id: "z", standby: true });
    writeFileSync(f, "not json");
    expect(own.read()).toBeNull();
    writeFileSync(f, JSON.stringify({ id: 3, epoch: "1" }));
    expect(own.read()).toBeNull();
    writeFileSync(f, JSON.stringify({ id: "z", epoch: 4 }));
    expect(own.read()).toEqual({ id: "z", epoch: 4, at: "" });
  });
});
