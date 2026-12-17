import { Given, When, Then } from "@cucumber/cucumber";
import assert from "node:assert/strict";
import type { BbWorld } from "../support/world";
import { GameSessionRegistry } from "../../src/composition/registry";
import type { UserSandbox } from "../../src/composition/registry";
import { Orchestrator } from "../../src/composition/orchestrator";
import { FakeClock } from "../../src/adapters/time/FakeClock";
import { PLAYER } from "../../src/domain/ids";

// Feature 0135 - Traitors' Fury. Roles only. Seasons are driven through the real orchestrator + session; the steps read
// the Vault-free finale view, the player's knowledge and the persisted live state (an engine-side test seam, like the unit gates).
const SEED = 3; // the seed for the scenarios that need a season in which the player reaches the Final 2 (the bearing and no-leak scenarios); about 1 seed in 6 has the player evicted first and those two cannot run. The flag-neutrality scenarios do NOT pin a seed: they play NEUTRAL_SEEDS (ORW-325, 2026-11-14).
/** ORW-325: the flag-neutrality scenarios hold across every one of these seeds (seeds 1-30 are neutral on main since the per-purpose rng streams, ORW-334; the unit test plays all 30). */
const NEUTRAL_SEEDS = [1, 2, 3, 4, 5, 6, 7, 8, 9, 10];
type Internals = { live?: { juryGrudge?: Record<string, Record<string, number>>; evictionOrder?: string[] } };
interface Ctx {
  sb?: UserSandbox;
  other?: UserSandbox;
  askingBlock?: Record<string, unknown>;
  viewJson?: string;
  burning?: boolean;
  retroBefore?: unknown;
  orch?: Orchestrator;
  user?: string;
  blameJurors?: string[];
  pairs?: Array<{ sb: UserSandbox; other: UserSandbox; seed: number }>;
}
const state = new WeakMap<object, Ctx>();
const st = (w: BbWorld): Ctx => { let c = state.get(w); if (!c) { c = {}; state.set(w, c); } return c; };

function stepLoop(sb: UserSandbox): boolean {
  const adv = sb.session.advanceGame();
  if (adv.pending) {
    const p = adv.pending;
    if (p.kind === "nominations") sb.session.submitDecision({ kind: "nominations", choice: [p.options[0]!.id, p.options[1]!.id] });
    else if (p.kind === "veto-decision") sb.session.submitDecision({ kind: "veto-decision", use: false });
    else if (p.kind === "replacement") sb.session.submitDecision({ kind: "replacement", replacement: p.options[0]!.id });
    else if (p.kind === "finale-statement") sb.session.submitDecision({ kind: "finale-statement", statement: "x" });
    else if (p.kind === "finale-answer") sb.session.submitDecision({ kind: "finale-answer", appeal: p.appeals![0]! });
    else if (p.kind === "juror-vote") sb.session.submitDecision({ kind: "juror-vote", vote: p.options[0]!.id });
    else sb.session.submitDecision({ kind: p.kind, vote: p.options[0]!.id } as never);
  }
  return adv.finished;
}

/** ORW-414: a finished season is a pure function of (flag, seed) and the scenarios that share one only READ it (knowledge, edges, snapshot), so the two scenarios that play the
 *  same NEUTRAL_SEEDS pairs play each season once. Seasons driven to a stop point, or continued afterwards, are never cached. */
const finishedSeasons = new Map<string, { sb: UserSandbox; finished: boolean; orch: Orchestrator; user: string }>();
function driveFinished(fury: boolean, seed: number): { sb: UserSandbox } {
  const key = `${fury}:${seed}`;
  let hit = finishedSeasons.get(key);
  if (!hit) { hit = drive(fury, seed); finishedSeasons.set(key, hit); }
  return hit;
}

/** Drive a seeded season; stopAt returns true to halt early (e.g. at the questions stage). */
function drive(fury: boolean, seed: number, stopAt?: (sb: UserSandbox) => boolean): { sb: UserSandbox; finished: boolean; orch: Orchestrator; user: string } {
  const reg = new GameSessionRegistry();
  const user = `tfury-${seed}`; // same user id ON and OFF: the sandbox id feeds the seeding, so only the flag may differ
  const sb = reg.sandboxFor(user);
  sb.session.createCharacter({ playerName: "The Player", archetype: "floater", seed });
  sb.session.setJuryHouseEnabled(true);
  sb.session.setTraitorsFuryEnabled(fury);
  const orch = new Orchestrator(reg, new FakeClock(), { seed });
  let finished = false;
  for (let i = 0; i < 500 && !finished; i++) {
    finished = stepLoop(sb);
    if (stopAt?.(sb)) return { sb, finished, orch, user };
    if (!finished) orch.advance(user, "offscreen-tick");
  }
  assert.ok(finished, "the season finished within the drive budget");
  return { sb, finished, orch, user };
}
const atQuestions = (sb: UserSandbox): boolean => { const v = sb.session.finaleView(); return v?.stage === "questions" && !!v.asking; };
const isBlame = (f: { factId?: string; pathway?: string }): boolean =>
  (f.pathway ?? "").startsWith("jury-house:blame") || (f.factId ?? "").startsWith("traitors-fury:blame");
const BEARINGS = ["settled", "cold", "warm", "burning"];

// --- Scenario: a juror's bearing is a word, never a number ---
Given("a juror holding a grudge from a deduced culprit", function (this: BbWorld) {
  const { sb } = drive(true, SEED, atQuestions);
  const asking = sb.session.finaleView()!.asking!;
  const live = (sb.session as unknown as Internals).live!;
  const finalist = sb.session.snapshot().live!.finalTwo?.includes(PLAYER) ? PLAYER : (sb.session.finaleView()!.finalists[0]!.id);
  (live.juryGrudge ??= {})[asking.id] = { [PLAYER]: 0.16, [finalist]: 0.16 };
  st(this).sb = sb;
});
When("the finale view is read", function (this: BbWorld) {
  const v = st(this).sb!.session.finaleView()!;
  st(this).askingBlock = v.asking as unknown as Record<string, unknown>;
  st(this).viewJson = JSON.stringify(v);
});
Then("the juror's bearing is one of settled, cold, warm or burning", function (this: BbWorld) {
  const b = st(this).askingBlock!["bearing"];
  assert.ok(typeof b === "string" && BEARINGS.includes(b), `bearing ${String(b)}`);
  assert.equal(b, "burning", "a deep grudge reads as burning");
});
Then("no grudge number is present", function (this: BbWorld) {
  assert.ok(!/grudge/i.test(st(this).viewJson!));
  assert.ok(!/0\.16/.test(st(this).viewJson!));
  for (const v of Object.values(st(this).askingBlock!)) assert.notEqual(typeof v, "number");
});

// --- Scenario: a deduced culprit stays a juror-only belief ---
let fullSeason: { fury: UserSandbox; off: UserSandbox } | undefined;
Given("a juror who deduced, possibly wrongly, who voted them out", function (this: BbWorld) {
  // Every seed in the window whose season actually seeds blame into an NPC (pre-show ties are rare) joins the check; the first one drives the juror-only steps.
  const pairs: NonNullable<Ctx["pairs"]> = [];
  for (const seed of NEUTRAL_SEEDS) {
    const { sb } = driveFinished(true, seed);
    const evicted = sb.session.snapshot().live!.evictionOrder ?? [];
    const jurors = evicted.filter((id) => sb.engine.knowledge.knownTo(id).some(isBlame));
    if (jurors.length === 0) continue;
    const other = driveFinished(false, seed).sb;
    if (pairs.length === 0) { st(this).sb = sb; st(this).other = other; st(this).blameJurors = jurors; fullSeason = { fury: sb, off: other }; }
    pairs.push({ sb, other, seed });
  }
  if (pairs.length === 0) assert.fail("no seed in the window seeds blame into a juror");
  st(this).pairs = pairs;
});
When("the blame is routed and diffused through the jury house", function (this: BbWorld) {
  // The routing runs inside the season drive (jury-house stretch per eviction); nothing further to trigger.
  assert.ok(st(this).blameJurors!.length > 0);
});
Then("the belief is held in the jurors' own knowledge only", function (this: BbWorld) {
  const c = st(this);
  assert.ok(c.blameJurors!.every((j) => j !== PLAYER));
  assert.ok(c.blameJurors!.some((j) => c.sb!.engine.knowledge.knownTo(j).some(isBlame)));
  // The same season with the flag off seeds no blame anywhere.
  const evicted = c.other!.session.snapshot().live!.evictionOrder ?? [];
  assert.ok(!evicted.some((j) => c.other!.engine.knowledge.knownTo(j).some(isBlame)));
});
Then("it is not added to the player's knowledge", function (this: BbWorld) {
  const known = st(this).sb!.engine.knowledge.knownTo(PLAYER);
  assert.deepEqual(known.filter(isBlame), []);
  assert.ok(!known.some((f) => /turned on them in the eviction vote/.test(f.content)));
});
Then("it applies no relationship fold", function (this: BbWorld) {
  const edges = (sb: UserSandbox): string => {
    const live = sb.session.snapshot().live!;
    const all = [...new Set([...(live.evictionOrder ?? []), ...(live.finalTwo ?? [])])];
    return JSON.stringify(all.map((id) => [id, sb.engine.relationships.edge(id, PLAYER), sb.engine.relationships.edge(PLAYER, id)]));
  };
  for (const { sb, other, seed } of st(this).pairs!) assert.equal(edges(sb), edges(other), `seed ${seed}: the relationship edges differ with the flag on`);
});

// --- Scenario: the reveal regrouping never changes the result ---
Given("a seeded finale played with the flag on and off", function (this: BbWorld) {
  st(this).pairs = NEUTRAL_SEEDS.map((seed) => ({ sb: driveFinished(true, seed).sb, other: driveFinished(false, seed).sb, seed }));
});
When("the votes are revealed", function (this: BbWorld) {
  // Every pair of seasons ran through the reveal stage to the crowning.
  for (const { sb, other, seed } of st(this).pairs!) assert.ok(sb.session.snapshot().live!.finished && other.session.snapshot().live!.finished, `seed ${seed}: the season finished`);
});
Then("the winner, finalists and tally are identical in both runs", function (this: BbWorld) {
  // The seasons above may be the ones another scenario already played (driveFinished): prove that sharing one is the same as replaying it, on one seed.
  const first = st(this).pairs![0]!;
  assert.deepEqual(drive(true, first.seed).sb.session.snapshot().live, first.sb.session.snapshot().live, "a replayed season is byte-identical to the shared one");
  for (const { sb, other, seed } of st(this).pairs!) {
    const a = sb.session.snapshot().live!;
    const b = other.session.snapshot().live!;
    assert.deepEqual(a.winner, b.winner, `seed ${seed}: the winner differs`);
    assert.deepEqual(a.finalTwo, b.finalTwo, `seed ${seed}: the finalists differ`);
    assert.deepEqual(a.finale?.votes, b.finale?.votes, `seed ${seed}: the tally differs`);
  }
});

// --- Scenario: no ballot attribution leaks before the retrospective ---
Given("a finale with an asking juror", function (this: BbWorld) {
  const { sb, orch, user } = drive(true, SEED, atQuestions);
  st(this).sb = sb; st(this).orch = orch; st(this).user = user;
  st(this).retroBefore = sb.session.seasonRetrospective();
});
When("the asking view is read", function (this: BbWorld) {
  const v = st(this).sb!.session.finaleView()!;
  st(this).askingBlock = v.asking as unknown as Record<string, unknown>;
  st(this).viewJson = JSON.stringify(v);
});
Then("it carries no belief about who voted against the juror", function (this: BbWorld) {
  const keys = Object.keys(st(this).askingBlock!).sort();
  assert.ok(keys.every((k) => ["bearing", "id", "name"].includes(k)), keys.join(","));
  assert.ok(!/heldBelief|turned on them|believes/.test(st(this).viewJson!));
});
Then("attribution unseals only in the post-season retrospective", function (this: BbWorld) {
  assert.equal(st(this).retroBefore, null, "no retrospective while the season is live");
  const c = st(this);
  let finished = false;
  for (let i = 0; i < 500 && !finished; i++) {
    finished = stepLoop(c.sb!);
    if (!finished) c.orch!.advance(c.user!, "offscreen-tick");
  }
  assert.ok(finished);
  assert.notEqual(c.sb!.session.seasonRetrospective(), null, "the retrospective unseals once the season is over");
});
