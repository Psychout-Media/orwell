import { Given, When, Then } from "@cucumber/cucumber";
import assert from "node:assert/strict";
import type { BbWorld } from "../support/world";
import { GameSessionRegistry } from "../../src/composition/registry";
import { composeRuntime } from "../../src/composition/runtime";
import { FakeClock } from "../../src/adapters/time/FakeClock";
import { ASSURANCE } from "../../src/engine/assurances";
import { SeededRandom } from "../../src/adapters/random/SeededRandom";
import { PLAYER } from "../../src/domain/ids";

// Feature 0212 - the confession route (ORW-1340 slice 5). Roles only. A real seeded session through the live adapter; the pact row and each member's cunning are stubbed so the confession is the only variable
// (the same set-up as tests/unit/blocPactConfess1340.test.ts).
/* eslint-disable @typescript-eslint/no-explicit-any */
interface Ctx { sess?: any; mcp?: any; b?: string; k1?: string; k2?: string; other?: string; pool?: string[]; verdicts?: Record<string, string>; before?: any; second?: { sess: any; b: string; k1: string; k2: string } }
const state = new WeakMap<object, Ctx>();
const st = (w: BbWorld): Ctx => { let c = state.get(w); if (!c) { c = {}; state.set(w, c); } return c; };
let users = 0;

async function world(seed: number) {
  const user = `bdd1340c-${users++}`;
  const reg = composeRuntime({ clock: new FakeClock(), seed }).registry as GameSessionRegistry;
  const mcp = reg.resolver()("player", user);
  await mcp.callTool("createCharacter", { playerName: "The Player", seed, archetype: "floater" });
  const sess = reg.sandboxFor(user).session as any;
  await mcp.callTool("noteMessage", { messageId: "warm" }); // a played game
  const [b, k1, k2, other] = sess.livingIds().filter((i: string) => i !== PLAYER) as string[];
  sess.rel.bondStrength = (a: string, c: string) => (a === b && c === k1 ? 0.9 : 0.4); // the breaker is closest to the first kept member
  return { sess, mcp, b: b!, k1: k1!, k2: k2!, other: other! };
}
const VERDICTS = (b: string, k1: string, k2: string) => ({ [b]: "broken", [k1]: "kept", [k2]: "kept" });
const sev = (sess: any, holder: string, about: string): number => ((sess.live.npcMemory?.[holder]?.[about] ?? []) as any[]).filter((m) => m.kind === "deal-broken").reduce((n, m) => n + m.severity, 0);

Given("a pact of three houseguests in which one broke it and the other two kept it, the breaker honest", async function (this: BbWorld) {
  const c = st(this), w = await world(5);
  Object.assign(c, w);
  w.sess.fakingCunningOf = () => 0; // fully honest: the keyed roll owns up on every key
  c.pool = [w.b, w.k1, w.k2].sort();
  c.verdicts = VERDICTS(w.b, w.k1, w.k2);
});

Then("the breaker owns up to the kept member they are closest to and to no one else", function (this: BbWorld) {
  const c = st(this);
  assert.deepEqual(c.sess.pactConfessions("pact:1", c.pool, c.verdicts), [{ breaker: c.b, wronged: c.k1 }]);
});

Then("nobody owns up when nobody kept the pact, when nobody broke it, or to the player", function (this: BbWorld) {
  const c = st(this), s = c.sess;
  assert.deepEqual(s.pactConfessions("pact:1", [c.b!, c.k1!], { [c.b!]: "broken", [c.k1!]: "broken" }), [], "nobody kept it");
  assert.deepEqual(s.pactConfessions("pact:1", c.pool, { [c.b!]: "kept", [c.k1!]: "kept", [c.k2!]: "kept" }), [], "nobody broke it");
  assert.deepEqual(s.pactConfessions("pact:1", [PLAYER, c.b!], { [PLAYER]: "kept", [c.b!]: "broken" }), [], "the only kept member is the player");
  assert.deepEqual(s.pactConfessions("pact:1", [PLAYER, c.k1!], { [PLAYER]: "broken", [c.k1!]: "kept" }), [], "the player never confesses");
  // and a breaker who is not honest owns up to no one
  s.fakingCunningOf = () => 1;
  assert.deepEqual(s.pactConfessions("pact:1", c.pool, c.verdicts), [], "a fully cunning breaker never owns up");
});

When("the votes are counted and the break shows", function (this: BbWorld) {
  const c = st(this), s = c.sess;
  s.live.blocPacts = { seq: 1, formedWeeks: [s.live.week], items: [{ id: "pact:1", week: s.live.week, proposer: c.k1, members: c.pool, declined: [], target: c.other, other: c.b, source: "npc", status: "open", verdicts: c.verdicts }] };
  c.before = { k1: { mem: sev(s, c.k1!, c.b!), trust: 0.8 }, k2: { mem: sev(s, c.k2!, c.b!), trust: 0.8 } };
  for (const k of [c.k1!, c.k2!]) s.rel.edge(k, c.b!).trust = 0.8;
  // the breaker voted the other nominee, the two kept members the target: 2 for the target is fewer than the pool of 3, so the break shows
  const voteOf = new Map<string, string>([[c.b!, c.b!], [c.k1!, c.other!], [c.k2!, c.other!]]);
  s.blocPactsAtCount(voteOf, { [c.other!]: 2, [c.b!]: 1 }, [c.other!, c.b!]);
});

Then("the member owned up to remembers the breaker at the full severity and trusts them less by the full drop", function (this: BbWorld) {
  const c = st(this), s = c.sess;
  assert.equal(s.live.blocPacts.items[0].status, "resolved");
  assert.ok(Math.abs(sev(s, c.k1!, c.b!) - c.before.k1.mem - ASSURANCE.brokenMemorySeverity) < 1e-9, "the attributed break is the full severity");
  assert.ok(Math.abs(s.rel.edge(c.k1!, c.b!).trust - (0.8 - ASSURANCE.brokenTrustDrop)) < 1e-9, "trust drops by the full amount");
});

Then("the other kept member carries only the divided sealed share of the pool", function (this: BbWorld) {
  const c = st(this), s = c.sess;
  // the pool for the second kept member is the breaker and the first kept member: the severity and the drop are split two ways
  assert.ok(Math.abs(sev(s, c.k2!, c.b!) - c.before.k2.mem - ASSURANCE.brokenMemorySeverity / 2) < 1e-9, "the breaker carries half the severity");
  assert.ok(Math.abs(s.rel.edge(c.k2!, c.b!).trust - (0.8 - ASSURANCE.brokenTrustDrop / 2)) < 1e-9, "and half the trust drop");
});

Given("the same pact of three houseguests in two sessions of the same seed", async function (this: BbWorld) {
  const c = st(this), a = await world(7), b = await world(7);
  Object.assign(c, a);
  c.pool = [a.b, a.k1, a.k2].sort();
  c.verdicts = VERDICTS(a.b, a.k1, a.k2);
  c.second = b;
  // an honest enough breaker that the roll is a real coin, not a certainty
  for (const w of [a, b]) w.sess.fakingCunningOf = () => 0.5;
});

Then("both sessions give the same confession, however often it is asked, and a draw elsewhere does not move it", function (this: BbWorld) {
  const c = st(this), o = c.second!;
  const ask = (s: any, b: string, k1: string, k2: string) => s.pactConfessions("pact:1", [b, k1, k2].sort(), VERDICTS(b, k1, k2));
  const first = ask(c.sess, c.b!, c.k1!, c.k2!);
  assert.deepEqual(ask(o.sess, o.b, o.k1, o.k2), first, "the same seed, the same confession");
  new SeededRandom(1).next(); // a draw elsewhere
  assert.deepEqual(ask(c.sess, c.b!, c.k1!, c.k2!), first, "asked again, the same answer");
  // the keyed roll is the only rng: the rng the session draws its play from is not read
  const real = c.sess.rng; let drew = 0;
  if (real && typeof real.next === "function") { c.sess.rng = { ...real, next: () => { drew++; return real.next(); } }; ask(c.sess, c.b!, c.k1!, c.k2!); c.sess.rng = real; assert.equal(drew, 0, "no shared rng draw"); }
});

Then("no view, tool result or narrator prompt the player can read carries a confession or a verdict", async function (this: BbWorld) {
  const c = st(this);
  const out = JSON.stringify([
    await c.mcp.callTool("getGameState", {}),
    await c.mcp.callTool("gameStatus", {}),
    await c.mcp.callTool("getMomentPrompt", {}),
    await c.mcp.callTool("npcVoice", { id: c.b }).catch((e: unknown) => String(e)),
  ]);
  for (const needle of ["pact:1", "pact-confess", "pactConfess", "blocPact", "bloc-pact", "VOTE PACT", "verdicts", "keepChance", "owned up", "owns up"]) assert.ok(!out.includes(needle), `a player surface carried "${needle}"`);
});
