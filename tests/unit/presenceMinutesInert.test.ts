import { describe, it, expect } from "vitest";
import { MOVEMENT_INTENT } from "../../src/engine/presenceConstants";
import { GameSessionRegistry } from "../../src/composition/registry";
import { composeRuntime } from "../../src/composition/runtime";
import { FakeClock } from "../../src/adapters/time/FakeClock";

/** World first, slice S4: with the setting off the player-facing map moves exactly as on main (own file; nothing pins a digest of the export or of prompt text: every comparison is between runs made in the same test run). */
async function start(seed: number, user: string) {
  const reg = composeRuntime({ clock: new FakeClock(), seed }).registry as GameSessionRegistry;
  const mcp = reg.resolver()("player", user);
  await mcp.callTool("createCharacter", { playerName: "Wren Alder", seed, archetype: "floater" });
  const sb = reg.sandboxFor(user) as any;
  await mcp.callTool("noteMessage", { messageId: "warm" });
  await mcp.callTool("advanceGame", {});
  return { mcp, sess: sb.session as any };
}

type Mode = "plain" | "absent" | "false" | "optin";
const optArgs = (m: Mode): { worldFirst?: boolean } => (m === "absent" || m === "plain" ? {} : { worldFirst: m === "optin" });
type Out = { pulls: string[]; maps: string[]; exportJson: string; prompts: string[] };

/** `plain` never calls the settle or the minute step (the game as main plays it); `absent` / `false` call both without an opt-in; `optin` is the control. */
async function run(mode: Mode): Promise<Out> {
  const { mcp, sess } = await start(51, "s4-off");
  // The fixture must REACH the movement tunables: remembered favours and grudges bend where houseguests go (MOVEMENT_MEMORY), so a changed gain or threshold changes the pulls.
  sess.setNpcMemoryEnabled(true); sess.setNpcMemoryStandaloneEnabled(true);
  const ids: string[] = sess.livingIds().filter((i: string) => i !== sess.house.player.id);
  sess.live.npcMemory = {};
  ids.slice(0, 6).forEach((holder, k) => { sess.live.npcMemory[holder] = { [ids[(k + 1) % ids.length]!]: [{ kind: "veto-saved", week: sess.live.week, severity: 1 }], [ids[(k + 2) % ids.length]!]: [{ kind: "deal-broken", week: sess.live.week, severity: 1 }] }; });
  const prompts: string[] = [];
  const pulls: string[] = []; const maps: string[] = [];
  for (let i = 1; i <= 40; i++) {
    await mcp.callTool("noteMessage", { messageId: `m${i}`, ...optArgs(mode) });
    if (i % 4 === 0) sess.presenceTick();
    if (mode !== "plain" && i % 7 === 0) {
      sess.settleWorld({ messageId: `m${i}`, ...optArgs(mode) });
      const stepped = sess.presenceStepForMinutes?.(90, 100 + i) ?? [];
      if (mode !== "optin") expect(stepped).toEqual([]);
    }
    pulls.push(JSON.stringify(ids.map((id) => sess.movementIntentFor(id)))); // the movement pulls themselves
    maps.push(JSON.stringify([...sess.presence].sort()) + JSON.stringify([...sess.presenceBase].sort()));
    if (i % 10 === 0) prompts.push(sess.getMomentPrompt({ moment: "social" }).systemPrompt);
  }
  return { pulls, maps, exportJson: JSON.stringify(sess.snapshot()), prompts };
}
const sameGame = (x: Out, y: Out) => { expect(y.pulls).toEqual(x.pulls); expect(y.maps).toEqual(x.maps); expect(y.exportJson).toBe(x.exportJson); expect(y.prompts).toEqual(x.prompts); };

describe("world first off: the player-facing map moves exactly as on main", () => {
  it("settle without opt-in and a refused minute step leave pulls, maps, export and prompts the same as a run that never calls them (absent and explicit false alike)", async () => {
    const plain = await run("plain");
    sameGame(plain, await run("plain")); // deterministic fixture
    sameGame(plain, await run("absent"));
    sameGame(plain, await run("false"));
  }, 240_000);

  it("control: a run that really opts in moves houseguests differently, so the comparison is not vacuous", async () => {
    const plain = await run("plain");
    const o = await run("optin");
    expect(o.maps.join("\n") === plain.maps.join("\n") && o.exportJson === plain.exportJson).toBe(false);
  }, 240_000);

  it("a changed movement constant is caught: the remembered-favour pulls equal minCharge-or-base weight times (1 + 6 x |tilt|), computed here from main's values", async () => {
    const { sess } = await start(51, "s4-const");
    sess.setNpcMemoryEnabled(true); sess.setNpcMemoryStandaloneEnabled(true);
    const ids: string[] = sess.livingIds().filter((i: string) => i !== sess.house.player.id);
    const pullsOf = (holder: string): any[] => sess.movementIntentFor(holder) ?? [];
    const base = new Map<string, any[]>(); sess.live.npcMemory = {};
    for (const h of ids.slice(0, 6)) base.set(h, structuredClone(pullsOf(h)));
    ids.slice(0, 6).forEach((holder, k) => { sess.live.npcMemory[holder] = { [ids[(k + 1) % ids.length]!]: [{ kind: "veto-saved", week: sess.live.week, severity: 1 }], [ids[(k + 2) % ids.length]!]: [{ kind: "deal-broken", week: sess.live.week, severity: 1 }] }; });
    const GAIN = 6, MIN_TILT = 0.02; // main's MOVEMENT_MEMORY, written out on purpose
    let checked = 0;
    ids.slice(0, 6).forEach((holder, k) => {
      const other = ids[(k + 1) % ids.length]!;
      const tilt = sess.memoryTiltFor(other, holder);
      if (!(tilt < 0) || Math.abs(tilt) < MIN_TILT) return;
      const before = base.get(holder)!.find((p) => p.target === other);
      const after = pullsOf(holder).find((p) => p.target === other);
      expect(after.avoid).toBe(false);
      expect(after.weight).toBeCloseTo((before ? before.weight : MOVEMENT_INTENT.minCharge) * (1 + GAIN * Math.abs(tilt)), 9);
      checked++;
    });
    expect(checked).toBeGreaterThan(0);
  }, 120_000);
});
