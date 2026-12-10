import { Given, When, Then } from "@cucumber/cucumber";
import assert from "node:assert/strict";
import type { BbWorld } from "../support/world";
import { GameSessionRegistry } from "../../src/composition/registry";
import { composeRuntime } from "../../src/composition/runtime";
import { FakeClock } from "../../src/adapters/time/FakeClock";
import { PLAYER } from "../../src/domain/ids";

// Feature 0212 - the scene formation and telling routes (ORW-1340 slices 3 and 4). Roles only. A real seeded session through the live adapter; the bloc and the pact row are stubbed so the scene / the verdict is the only variable
// (the same set-up as tests/unit/blocPactScene1340.test.ts and blocPactTell1340.test.ts). The confession route (slice 5) is not here: it is not on main yet.
/* eslint-disable @typescript-eslint/no-explicit-any */
interface Ctx {
  sess?: any; mcp?: any; hoh?: string; n1?: string; n2?: string; a?: string; b?: string; c?: string; proposer?: string; breaker?: string; keeper?: string; other?: string;
  rowFor?: (target: string, verdicts: Record<string, string>) => any; told?: () => any[];
}
const state = new WeakMap<object, Ctx>();
const st = (w: BbWorld): Ctx => { let c = state.get(w); if (!c) { c = {}; state.set(w, c); } return c; };
let users = 0;

async function session(seed: number): Promise<{ sess: any; mcp: any; npcs: string[] }> {
  const user = `bdd1340-${users++}`;
  const reg = composeRuntime({ clock: new FakeClock(), seed }).registry as GameSessionRegistry;
  const mcp = reg.resolver()("player", user);
  await mcp.callTool("createCharacter", { playerName: "The Player", seed, archetype: "floater" });
  const sess = reg.sandboxFor(user).session as any;
  await mcp.callTool("noteMessage", { messageId: "warm" }); // the person has played: a played game
  return { sess, mcp, npcs: sess.livingIds().filter((i: string) => i !== PLAYER) };
}
const weekRows = (c: Ctx): any[] => (c.sess.live.blocPacts?.items ?? []).filter((p: any) => p.week === c.sess.live.week);
const count = (c: Ctx, actor: string, withs: string[], kind = "count-votes"): void => c.sess.pactFromScene({ actor, with: withs, kind });

// --- Scene formation -------------------------------------------------------------------------------------------------------------------------

Given("a bloc of three houseguests with ballots, and the eviction vote live", async function (this: BbWorld) {
  const c = st(this);
  // seeds are tried until the bloc's own vote reads agree a pact: the scene is the variable, the members' own read decides whether it forms
  for (const seed of [3, 5, 7, 11, 13, 17]) {
    const { sess, mcp, npcs } = await session(seed);
    const [hoh, n1, n2, a, b, cc] = npcs;
    sess.live.hoh = hoh; sess.live.nominees = [n1, n2];
    sess.pactGroups = () => [{ members: [a, b, cc].sort() }];
    Object.assign(c, { sess, mcp, hoh, n1, n2, a, b, c: cc });
    sess.pactFromScene({ actor: a, with: [b, cc], kind: "count-votes" });
    if (weekRows(c).length > 0) { sess.live.blocPacts = { ...sess.live.blocPacts, items: sess.live.blocPacts.items.filter((p: any) => p.week !== sess.live.week) }; sess.live.blocPacts.formed = []; return; }
  }
  throw new Error("no seed agreed a pact in the scene");
});

Given("the same bloc and the same vote, with nothing yet agreed", async function (this: BbWorld) {
  const c = st(this);
  const { sess, mcp, npcs } = await session(5);
  const [hoh, n1, n2, a, b, cc] = npcs;
  sess.live.hoh = hoh; sess.live.nominees = [n1, n2];
  sess.pactGroups = () => [{ members: [a, b, cc].sort() }];
  Object.assign(c, { sess, mcp, hoh, n1, n2, a, b, c: cc });
  assert.equal(weekRows(c).length, 0);
});

When("one member of the bloc counts the votes with the others in a scene", function (this: BbWorld) {
  const c = st(this);
  count(c, c.a!, [c.b!, c.c!]);
});

Then("a pact row records that member as the proposer, a nominee as the target and only members of the bloc", function (this: BbWorld) {
  const c = st(this), rows = weekRows(c);
  assert.ok(rows.length > 0, "the scene agreed a pact");
  for (const p of rows) {
    assert.equal(p.source, "npc");
    assert.equal(p.proposer, c.a);
    assert.ok([c.n1, c.n2].includes(p.target), "the target is a nominee on the block");
    assert.ok(p.members.every((m: string) => [c.a, c.b, c.c].includes(m)), "only the bloc's members");
    assert.ok(p.members.length >= 2);
  }
});

When("the same members talk about something other than votes, or the player is in the scene, or a houseguest without a ballot is", function (this: BbWorld) {
  const c = st(this);
  count(c, c.a!, [c.b!], "gossip");
  count(c, c.a!, [PLAYER, c.b!]);
  count(c, c.a!, [c.hoh!]); // the HOH has no ballot
  count(c, c.n1!, [c.b!]); // a nominee has no ballot
});

Then("no pact is agreed", function (this: BbWorld) {
  assert.equal(weekRows(st(this)).length, 0);
});

When("the pact flag is off and the same members count the votes", function (this: BbWorld) {
  const c = st(this);
  c.sess.setBlocPactEnabled(false);
  count(c, c.a!, [c.b!, c.c!]);
});

// --- The telling route ------------------------------------------------------------------------------------------------------------------------

async function pactSetup(w: BbWorld): Promise<Ctx> {
  const c = st(w);
  const { sess, mcp, npcs } = await session(5);
  const [proposer, breaker, keeper, other] = npcs;
  Object.assign(c, { sess, mcp, proposer, breaker, keeper, other });
  c.rowFor = (target, verdicts) => ({ id: "pact:1", week: sess.live.week, proposer, members: [proposer, breaker, keeper].sort(), declined: [], target, other, source: "npc", status: "open", verdicts });
  c.told = () => (sess.live.claims?.items ?? []).filter((x: any) => x.listener === PLAYER && x.kind === "targets-you");
  return c;
}
const near = (c: Ctx, who: string): void => { c.sess.presence?.set?.(who, c.sess.presence.get(PLAYER)); };
const bond = (c: Ctx, who: string, on: boolean): void => { c.sess.rel.bondStrength = (a: string, b: string) => (a === who && b === PLAYER ? (on ? 1 : 0) : 0.5); };

Given("a pact among three houseguests aimed at the player, whose member means to break it, is in the player's room and is close to them", async function (this: BbWorld) {
  const c = await pactSetup(this);
  near(c, c.breaker!); bond(c, c.breaker!, true);
});

When("the pact is agreed", function (this: BbWorld) {
  const c = st(this);
  c.sess.pactBreakerWarnsPlayer(c.rowFor!(PLAYER, { [c.proposer!]: "kept", [c.breaker!]: "broken", [c.keeper!]: "kept" }));
});

Then("the player is told, by the breaker and about the proposer, that the proposer's group means them", function (this: BbWorld) {
  const c = st(this), t = c.told!();
  assert.equal(t.length, 1);
  assert.equal(t[0].speaker, c.breaker);
  assert.equal(t[0].subject, c.proposer);
});

Then("what they were told is true", function (this: BbWorld) {
  assert.equal(st(this).told!()[0].isTrue, true);
});

Given("a pact aimed at the player in which the breaker is out of the room, or not close to them, or is not the one breaking, or the pact is aimed at someone else", async function (this: BbWorld) {
  const c = await pactSetup(this);
  near(c, c.breaker!); near(c, c.keeper!); near(c, c.proposer!); bond(c, c.breaker!, true);
});

When("each of those pacts is agreed", function (this: BbWorld) {
  const c = st(this), s = c.sess;
  // a keeper and the proposer in the room
  s.pactBreakerWarnsPlayer(c.rowFor!(PLAYER, { [c.proposer!]: "broken", [c.breaker!]: "kept", [c.keeper!]: "kept" }));
  // a pact aimed at someone else
  s.pactBreakerWarnsPlayer(c.rowFor!(c.other!, { [c.proposer!]: "kept", [c.breaker!]: "broken", [c.keeper!]: "kept" }));
  // a breaker who is not close to the player
  bond(c, c.breaker!, false);
  s.pactBreakerWarnsPlayer(c.rowFor!(PLAYER, { [c.proposer!]: "kept", [c.breaker!]: "broken", [c.keeper!]: "kept" }));
  // a breaker out of the room
  bond(c, c.breaker!, true);
  s.presence?.set?.(c.breaker!, "elsewhere-room");
  s.pactBreakerWarnsPlayer(c.rowFor!(PLAYER, { [c.proposer!]: "kept", [c.breaker!]: "broken", [c.keeper!]: "kept" }));
});

Then("the player is told nothing", function (this: BbWorld) {
  assert.equal(st(this).told!().length, 0);
});

// --- The Vault check ------------------------------------------------------------------------------------------------------------------------

Then("no view, tool result or narrator prompt the player can read carries a verdict, a keep chance or the pact row", async function (this: BbWorld) {
  const c = st(this);
  const out = JSON.stringify([
    await c.mcp.callTool("getGameState", {}),
    await c.mcp.callTool("gameStatus", {}),
    await c.mcp.callTool("getMomentPrompt", {}),
    await c.mcp.callTool("npcVoice", { id: c.breaker }).catch((e: unknown) => String(e)),
  ]);
  for (const needle of ["pact:1", "blocPact", "bloc-pact", "VOTE PACT", "verdicts", "keepChance", "pactPull"]) assert.ok(!out.includes(needle), `a player surface carried "${needle}"`);
});
