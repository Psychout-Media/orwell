import { describe, it, expect } from "vitest";
import { createHash } from "node:crypto";
import { GameSessionRegistry } from "../../src/composition/registry";
import { composeRuntime } from "../../src/composition/runtime";
import { FakeClock } from "../../src/adapters/time/FakeClock";
import { GameSessionRegistry as Reg } from "../../src/composition/registry";
import { GameSessionAdapter } from "../../src/adapters/engine/GameSessionAdapter";
import { resolvePending } from "../../features/support/answerPending";

/**
 * World first, slice S1 (ORW-1247): with the setting off (no message opts in) a fixed fixture turn produces an engine export and an assembled prompt byte-identical to main. The digests below were taken on the
 * slice's base (S0, the same engine as main for this path) by running this very fixture; the fixture exercises the call sites S1 routed through `engineMoveNpc` (ceremony gather, tour placement, approach) with no opt-in.
 */
async function run(): Promise<{ exportDigest: string; promptDigest: string }> {
  const seed = 41;
  const reg = composeRuntime({ clock: new FakeClock(), seed }).registry as GameSessionRegistry;
  const mcp = reg.resolver()("player", "inert");
  await mcp.callTool("createCharacter", { playerName: "The Player", seed, archetype: "floater" });
  const sess = reg.sandboxFor("inert").session as any;
  const prompts: string[] = [];
  for (let i = 1; i <= 8; i++) {
    await mcp.callTool("noteMessage", { messageId: `m${i}` });
    if (i === 4) { sess.live.pending = undefined; sess.live.competition = undefined; sess.live.ceremony = undefined; sess.live.champagneCircle = undefined; sess.ceremonyBeat = "nominations"; sess.ceremonyHeld = null; sess.gatherForCeremony(true); }
    prompts.push(sess.getMomentPrompt({ moment: "social" }).systemPrompt);
  }
  const h = (x: string) => createHash("sha256").update(x).digest("hex");
  return { exportDigest: h(JSON.stringify(sess.snapshot())), promptDigest: h(prompts.join("\n--\n")) };
}

describe("world first off: byte-identical to main", () => {
  it("a fixed fixture gives the pinned engine export and prompt digests", async () => {
    const a = await run();
    const b = await run();
    expect(b).toEqual(a); // deterministic fixture
    expect(a).toEqual({ exportDigest: "93596324fc08eae387443127c344fea14d2ee4d50a1176bcd7b1ff8c5b912379", promptDigest: "314ecd4b09c567d2a19cae421c2b4a163b2031f34db2efc21afa404fc80b5a2a" });
  });
});

/** The open tour, the premiere's call to the circle, a walk-out on a walk-in and an approach, with no opt-in: the engine export and the prompt are what the base produced. */
function tourRun(): { exportDigest: string; promptDigest: string } {
  const s = new Reg().sandboxFor("inert-tour").session as GameSessionAdapter;
  const a = s as any;
  s.setPremiereEntrancesEnabled(true); s.setBedRushEnabled(true); s.setHouseTourEnabled(true);
  s.createCharacter({ playerName: "P", seed: 7 });
  s.noteMessage({ messageId: "t1" });
  const step = () => { const v = s.advanceGame(); if (v.pending) resolvePending(v.pending, (req) => void s.submitDecision(req)); return v; };
  const pe = () => a.live.premiereEntrance;
  for (let i = 0; i < 20 && pe().arrived <= pe().playerPos; i++) step(); // the tour opens
  const prompts: string[] = [];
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
  s.noteMessage({ messageId: "t2" });
  prompts.push(s.getMomentPrompt({ moment: "social" }).systemPrompt);
  const h = (x: string) => createHash("sha256").update(x).digest("hex");
  return { exportDigest: h(JSON.stringify(s.snapshot())), promptDigest: h(prompts.join("\n--\n")) };
}
// ORW-1220/1221: re-pinned on purpose. The tour digests changed because Ryne's ruling (12-01) changed what the tour does: the house stays gathered in the living room until the last arrival is in, and each houseguest then has one stable tour spot. Same fixture, deterministic (run twice), no assertion removed.
describe("world first off: the tour, the circle, a walk-out and an approach", () => {
  it("give the pinned digests", () => {
    expect(tourRun()).toEqual(tourRun());
    expect(tourRun()).toEqual({ exportDigest: "0d832e01cdfde2e0a2b24bdaf2ba73259af4806135a42576c5058cc0bc6e77d8", promptDigest: "46017219a5014f832c7717597357013f45159d382d34972cd58654357e2c68db" });
  });
});
