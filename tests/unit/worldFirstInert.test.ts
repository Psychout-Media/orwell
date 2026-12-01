import { describe, it, expect } from "vitest";
import { GameSessionRegistry } from "../../src/composition/registry";
import { composeRuntime } from "../../src/composition/runtime";
import { FakeClock } from "../../src/adapters/time/FakeClock";
import { GameSessionRegistry as Reg } from "../../src/composition/registry";
import { GameSessionAdapter } from "../../src/adapters/engine/GameSessionAdapter";
import { resolvePending } from "../../features/support/answerPending";

/**
 * World first (ORW-1247): the switch is inert unless a message opts in. The engine reads no setting; the front end passes `worldFirst: true` on a message only when its setting is on, so "setting off" and
 * "setting on but this message does not opt in" both reach the engine as a `noteMessage` without `worldFirst: true` (absent or false). Nothing here pins a digest of prompt text or of the engine export:
 * other branches change both, and a pinned value fails the merge queue whenever two of them land together. Each fixture is run in the same test run with the opt-in absent and with it explicitly false, and the
 * engine export and every assembled prompt must be identical. A run that really opts in is the control: it must show its own opted-in answer, so the comparison cannot pass by the opt-in doing nothing.
 */
type Mode = "absent" | "false" | "optin";
const optArgs = (m: Mode): { worldFirst?: boolean } => (m === "absent" ? {} : { worldFirst: m === "optin" });
type Out = { exportJson: string; prompts: string[]; settle: unknown[] };

async function run(mode: Mode): Promise<Out> {
  const seed = 41;
  const reg = composeRuntime({ clock: new FakeClock(), seed }).registry as GameSessionRegistry;
  const mcp = reg.resolver()("player", "inert");
  await mcp.callTool("createCharacter", { playerName: "The Player", seed, archetype: "floater" });
  const sess = reg.sandboxFor("inert").session as any;
  const prompts: string[] = [];
  const settle: unknown[] = [];
  for (let i = 1; i <= 8; i++) {
    await mcp.callTool("noteMessage", { messageId: `m${i}`, ...optArgs(mode) });
    settle.push(await mcp.callTool("settleWorld", { messageId: `m${i}`, ...optArgs(mode) }));
    if (i === 4) { sess.live.pending = undefined; sess.live.competition = undefined; sess.live.ceremony = undefined; sess.live.champagneCircle = undefined; sess.ceremonyBeat = "nominations"; sess.ceremonyHeld = null; sess.gatherForCeremony(true); }
    prompts.push(sess.getMomentPrompt({ moment: "social" }).systemPrompt);
  }
  return { exportJson: JSON.stringify(sess.snapshot()), prompts, settle };
}

/** Identical engine export and identical prompts (the settle views are compared separately: they are the opt-in's own answer). */
const sameGame = (x: Out, y: Out) => { expect(y.exportJson).toBe(x.exportJson); expect(y.prompts).toEqual(x.prompts); };
const optedIn = (o: Out) => o.settle.some((v: any) => v && v.reason === undefined && typeof v.snapshotId === "string" && v.snapshotId !== "");

describe("world first off: the ceremony-gather fixture is the same with and without a message opting in", () => {
  it("is deterministic, and an absent opt-in equals an explicit false", async () => {
    const a = await run("absent");
    sameGame(a, await run("absent")); // deterministic fixture
    const f = await run("false");
    sameGame(a, f);
    expect(optedIn(a)).toBe(false);
    expect(optedIn(f)).toBe(false);
  });
  it("control: a run that really opts in is recognised as opted in (the comparison is not vacuous)", async () => {
    const o = await run("optin");
    expect(optedIn(o)).toBe(true);
    const a = await run("absent");
    expect(o.prompts.join("\n--\n") === a.prompts.join("\n--\n") && o.exportJson === a.exportJson).toBe(false); // the opt-in changes what the engine and the prompts say
  });
});

/** The open tour, the premiere's call to the circle, a walk-out on a walk-in and an approach, with no opt-in: the engine export and the prompt are what the base produced. */
function tourRun(mode: Mode): Out {
  const s = new Reg().sandboxFor("inert-tour").session as GameSessionAdapter;
  const a = s as any;
  s.setPremiereEntrancesEnabled(true); s.setBedRushEnabled(true); s.setHouseTourEnabled(true);
  s.createCharacter({ playerName: "P", seed: 7 });
  s.noteMessage({ messageId: "t1", ...optArgs(mode) });
  const step = () => { const v = s.advanceGame(); if (v.pending) resolvePending(v.pending, (req) => void s.submitDecision(req)); return v; };
  const pe = () => a.live.premiereEntrance;
  for (let i = 0; i < 20 && pe().arrived <= pe().playerPos; i++) step(); // the tour opens
  const prompts: string[] = [];
  const settle: unknown[] = [];
  const arrived = a.house.npcs[0].id;
  a.presence.set(arrived, "kitchen"); a.leaveOnWalkIn("kitchen", [{ id: arrived, reaction: "moves-the-talk" }]); // the walk-out, while the tour is open
  a.applyTourPlacement();
  prompts.push(s.getMomentPrompt({ moment: "social" }).systemPrompt);
  for (let i = 0; i < 20 && pe().arrived < pe().order.length; i++) step();
  s.movePlayer("backyard");
  step(); // production calls the circle
  prompts.push(s.getMomentPrompt({ moment: "social" }).systemPrompt);
  const first = a.house.npcs[0].id, second = a.house.npcs[1].id;
  a.noteApproach(second, "talk", false, "a question?");
  s.noteMessage({ messageId: "t2", ...optArgs(mode) });
  settle.push(s.settleWorld({ messageId: "t2", ...optArgs(mode) }));
  prompts.push(s.getMomentPrompt({ moment: "social" }).systemPrompt);
  return { exportJson: JSON.stringify(s.snapshot()), prompts, settle };
}
describe("world first off: the tour, the circle, a walk-out and an approach", () => {
  it("is deterministic, and an absent opt-in equals an explicit false", () => {
    const a = tourRun("absent");
    sameGame(a, tourRun("absent"));
    sameGame(a, tourRun("false"));
    expect(optedIn(a)).toBe(false);
  });
  it("control: a run that really opts in is recognised as opted in", () => {
    expect(optedIn(tourRun("optin"))).toBe(true);
  });
});
