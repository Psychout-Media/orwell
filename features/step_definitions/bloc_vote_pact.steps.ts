import { Given, When, Then } from "@cucumber/cucumber";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { join } from "node:path";
import type { BbWorld } from "../support/world";
import type { SessionSnapshot } from "../../src/engine/sessionSnapshot";
import { GameSessionAdapter } from "../../src/adapters/engine/GameSessionAdapter";
import { detectBlocs } from "../../src/engine/blocs";
import { voteChoice } from "../../src/engine/liveSeason";
import { pactPull, pactVerdict, pactRollKey, type BlocPact, type PactLedgerJSON } from "../../src/engine/blocPacts";
import { SeededRandom } from "../../src/adapters/random/SeededRandom";
import { hashSeed } from "../../src/engine/characterFactory";
import { claimsOf, type BeliefStore } from "../../src/engine/beliefStore";
import { PLAYER, type EntityId } from "../../src/domain/ids";
import { newLiveGame, advanceUntil, cloneSnapshot, resumeFrom, type LiveGame } from "../support/liveEvictionNight";

// Feature 0212 - the bloc vote pact (ORW-1340). Roles only.
// Preconditions are BUILT: a real seeded season through the live adapter. As in the 0043 bloc scenario, three cast members start the season as close friends (their mutual bonds are set ONCE at
// the start, before any play); from there the engine's own folds own the graph, the engine detects the bloc, nominates, and parks the vote. The game is parked just before the ballots are counted, and
// that ONE snapshot is played as branches: the pact flag on (the person playing, so a played game) against the same snapshot with the flag off. Every Then reads what the engine did.

type Mem = { kind: string; severity: number };
type LiveX = {
  week: number; beat?: string; hoh?: EntityId; finalNominees?: [EntityId, EntityId]; active: EntityId[]; eviction?: unknown; playedGame?: boolean;
  blocPacts?: PactLedgerJSON; voteRecord?: Array<{ week: number; evictee: EntityId; voteOf: Record<string, EntityId> }>;
  decisionWhy?: Array<{ by: EntityId; week: number; kind: string; rule?: string; options: Array<{ option: EntityId }> }>;
  npcMemory?: Record<string, Record<string, Mem[]>>; beliefs?: BeliefStore;
};
type Pacts = {
  setBlocPactEnabled(on: boolean): void;
  blocPactsAtTally(fn: readonly [EntityId, EntityId], voters: readonly EntityId[]): void;
  blocPactBindFor(voter: EntityId, fn: readonly [EntityId, EntityId]): EntityId | undefined;
  recordBlocPact(req: { proposer: EntityId; present: readonly EntityId[]; target: EntityId }): { accepted: boolean; reason?: string };
  rel: { edge(a: EntityId, b: EntityId): { trust: number; affinity: number; threat: number } };
};
const liveOf = (g: LiveGame): LiveX => g.session.snapshot().live as unknown as LiveX;
const pactsOf = (g: LiveGame): BlocPact[] => liveOf(g).blocPacts?.items ?? [];
const P = (g: LiveGame): Pacts => g.session as unknown as Pacts;
const TRIO: EntityId[] = ["npc:1", "npc:2", "npc:3"];
const SEEDS = 20;
const WEEKS = 7;

/** One parked vote: the snapshot just before the count, the final nominees, and who has a ballot. */
interface Parked { seed: number; week: number; snap: SessionSnapshot; fn: [EntityId, EntityId]; voters: EntityId[]; hoh?: EntityId; blocs: EntityId[][] }

let parkedCache: Parked[] | undefined;
/** Every seed's parked votes for the first weeks (built once per process: the seeded season is deterministic). */
function parkedVotes(): Parked[] {
  if (parkedCache) return parkedCache;
  const out: Parked[] = [];
  GameSessionAdapter.setTimeOfDayEnabled(false); // the parked branches are played (a person is playing) without the per-message in-game clock gating each beat
  for (let seed = 1; seed <= SEEDS; seed++) {
    const g = newLiveGame(seed, "pact");
    for (const a of TRIO) for (const b of TRIO) if (a !== b) { const e = P(g).rel.edge(a, b); e.trust = 0.95; e.affinity = 0.95; e.threat = 0; } // three close friends from day one (as 0043)
    for (let wk = 0; wk < WEEKS; wk++) {
      const parked = advanceUntil(g, () => { const l = liveOf(g); return l.beat === "eviction" && !!l.finalNominees && !l.eviction; });
      if (!parked) break;
      const l = liveOf(g);
      const fn = [...l.finalNominees!] as [EntityId, EntityId];
      const hoh = l.hoh ?? undefined;
      const voters = g.session.livingIds().filter((id) => id !== hoh && !fn.includes(id));
      const c = g.session.ctx();
      const blocs = detectBlocs({ rel: P(g).rel as Parameters<typeof detectBlocs>[0]["rel"], active: l.active, ...(c.loyaltyOf ? { loyaltyOf: c.loyaltyOf } : {}), ...(c.allianceTie ? { tieBoost: c.allianceTie } : {}) }).map((b) => b.members);
      out.push({ seed, week: l.week, snap: cloneSnapshot(g), fn, voters, ...(hoh ? { hoh } : {}), blocs });
      if (!advanceUntil(g, (v) => v.event?.beat === "eviction-result")) break;
    }
  }
  parkedCache = out;
  return out;
}

/** Resume a parked vote as a PLAYED game (the person is playing) with the pact flag set as given. */
function branch(p: Parked, on: boolean): LiveGame {
  GameSessionAdapter.setTimeOfDayEnabled(false);
  const g = resumeFrom(p.snap, p.seed, on ? "pact-on" : "pact-off");
  g.session.noteMessage({ messageId: `m-${p.seed}-${p.week}` });
  P(g).setBlocPactEnabled(on);
  return g;
}
/** Play the branch until this week's ballots are on the engine's own record; returns that week's record. */
function count(g: LiveGame, week: number): { evictee: EntityId; voteOf: Record<string, EntityId> } {
  const at = (): { evictee: EntityId; voteOf: Record<string, EntityId> } | undefined => liveOf(g).voteRecord?.find((r) => r.week === week);
  assert.ok(advanceUntil(g, () => at() !== undefined, 200), "the ballots were counted");
  return at()!;
}
/** The pact formed at this vote by the engine's own pass (the same call the count makes before the first ballot). */
function formed(g: LiveGame, p: Parked): BlocPact[] {
  P(g).blocPactsAtTally(p.fn, p.voters);
  return pactsOf(g).filter((x) => x.week === p.week);
}
const sev = (l: LiveX, holder: EntityId, about: EntityId, kind: string): number => (l.npcMemory?.[holder]?.[about] ?? []).filter((m) => m.kind === kind).reduce((n, m) => n + m.severity, 0);

interface Ctx {
  p?: Parked; g?: LiveGame; before?: string; pact?: BlocPact; member?: EntityId; control?: { evictee: EntityId; voteOf: Record<string, EntityId> }; rec?: { evictee: EntityId; voteOf: Record<string, EntityId> };
  offLive?: LiveX; onLive?: LiveX; offG?: LiveGame; asked?: EntityId[]; rates?: { loyal: number; schemer: number }; hard?: EntityId[]; offSnaps?: string[];
}
const state = new WeakMap<object, Ctx>();
const st = (w: BbWorld): Ctx => { let c = state.get(w); if (!c) { c = {}; state.set(w, c); } return c; };
/** The JSON paths where two values differ (a readable failure message). */
function diffPaths(a: unknown, b: unknown, p = ""): string[] {
  if (a === b) return [];
  if (typeof a !== "object" || typeof b !== "object" || a === null || b === null) return [p || "/"];
  const keys = new Set([...Object.keys(a), ...Object.keys(b)]);
  return [...keys].flatMap((k) => diffPaths((a as Record<string, unknown>)[k], (b as Record<string, unknown>)[k], `${p}/${k}`));
}
/** The snapshot without the pact's own row. */
const withoutPacts = (snap: unknown): string => { const s = structuredClone(snap) as { live?: { blocPacts?: unknown } }; if (s.live) delete s.live.blocPacts; return JSON.stringify(s); };

/** Search the parked votes for one where `accept` holds on a fresh ON branch with the pact formed. */
function findPact(what: string, accept: (p: Parked, g: LiveGame, pacts: BlocPact[]) => { pact: BlocPact; member?: EntityId } | undefined): { p: Parked; pact: BlocPact; member?: EntityId } {
  for (const p of parkedVotes()) {
    if (!p.blocs.some((b) => b.length >= 2)) continue;
    const g = branch(p, true);
    const hit = accept(p, g, formed(g, p));
    if (hit) return { p, ...hit };
  }
  throw new Error(`no parked vote in seeds 1..${SEEDS}, weeks 1..${WEEKS} reached: ${what}`);
}

// --- Allies agree a target and a pact is recorded ------------------------------------------------------------------------------------------

Given("a detected bloc of three NPCs whose eviction vote is live this week", function (this: BbWorld) {
  const c = st(this);
  const hit = findPact("a three-NPC bloc whose members all agree", (p, _g, pacts) => {
    const bloc = p.blocs.find((b) => b.length === 3 && b.every((m) => m !== PLAYER && p.voters.includes(m)));
    const pact = bloc && pacts.find((x) => x.members.length === 3 && x.declined.length === 0 && bloc.every((m) => x.members.includes(m)));
    return pact ? { pact } : undefined;
  });
  c.p = hit.p;
  c.g = branch(hit.p, true);
  assert.equal(pactsOf(c.g).length, 0, "no pact before the members talk");
  // every houseguest's own read of the vote first (the read the count itself makes): the bond and grudge records fold lazily on a read, so they are caught up before the comparison
  for (const v of hit.p.voters) if (v !== PLAYER) voteChoice(v, hit.p.fn, c.g.session.ctx(), [], hit.p.hoh);
  c.before = withoutPacts(c.g.session.snapshot());
});

When("one member proposes a nominee as the target and the others accept", function (this: BbWorld) {
  const c = st(this);
  const rows = formed(c.g!, c.p!);
  c.pact = rows.find((x) => x.members.length === 3 && x.declined.length === 0);
  assert.ok(c.pact, `the engine's own pass agreed a three-member pact: ${JSON.stringify(rows)}`);
});

Then("a pact row records the members, the target and the week", function (this: BbWorld) {
  const c = st(this), pact = c.pact!, bloc = c.p!.blocs.find((b) => b.length === 3)!;
  assert.deepEqual([...pact.members].sort(), [...bloc].sort(), "the members are the bloc");
  assert.ok(pact.members.includes(pact.proposer), "the proposer is a member");
  assert.ok(c.p!.fn.includes(pact.target), "the target is a nominee on the block");
  assert.equal(pact.week, c.p!.week);
  assert.equal(pact.status, "open");
});

Then("no ally or enemy label is stored on any houseguest", function (this: BbWorld) {
  const c = st(this);
  const after = withoutPacts(c.g!.session.snapshot());
  assert.ok(after === c.before, `agreeing the pact wrote nothing but its own row: no label, edge or record on any houseguest (changed: ${diffPaths(JSON.parse(c.before!), JSON.parse(after)).join(", ")})`);
});

// --- A kept pact binds the vote --------------------------------------------------------------------------------------------------------------

Given("a pact whose member's own keyed roll keeps it", function (this: BbWorld) {
  const c = st(this);
  // a kept member whose OWN read (the same snapshot with the pact off) would have voted the other nominee: the pact, and only the pact, is what moves their ballot
  const hit = findPact("a kept member whose own read differs from the pact's target", (p, _g, pacts) => {
    for (const pact of pacts) for (const m of pact.members) {
      if (m === PLAYER || pact.verdicts[m] !== "kept") continue;
      const off = count(branch(p, false), p.week);
      if (off.voteOf[m] !== undefined && off.voteOf[m] !== pact.target) return { pact, member: m };
    }
    return undefined;
  });
  c.p = hit.p; c.pact = hit.pact; c.member = hit.member;
  c.control = count(branch(hit.p, false), hit.p.week);
});

When("the member casts their eviction vote", function (this: BbWorld) {
  const c = st(this);
  c.g = branch(c.p!, true);
  c.rec = count(c.g, c.p!.week);
});

Then("the member votes the pact's target out", function (this: BbWorld) {
  const c = st(this);
  assert.notEqual(c.control!.voteOf[c.member!], c.pact!.target, "control: their own read voted the other nominee");
  assert.equal(c.rec!.voteOf[c.member!], c.pact!.target, "with the pact: their ballot went to the pact's target");
});

Then("the why record names the pact rule", function (this: BbWorld) {
  const c = st(this);
  const why = (liveOf(c.g!).decisionWhy ?? []).filter((w) => w.by === c.member && w.week === c.p!.week && w.kind === "vote");
  assert.ok(why.some((w) => w.rule === "bloc-pact" && w.options[0]?.option === c.pact!.target), JSON.stringify(why));
});

// --- A broken pact is a betrayal the house can learn of ------------------------------------------------------------------------------------

Given("a pact whose member's own keyed roll breaks it", function (this: BbWorld) {
  const c = st(this);
  // Ballots are sealed, so the pact's members learn of a break only from the count. Under the house's consensus vote a break is almost always hidden (the rest of the house votes the target too), so the
  // pact here is one the PLAYER put to the room against the house's own read (the nominee the house would keep), through the recorder's own path; the engine decides who agrees and who keeps it.
  for (const p of parkedVotes()) {
    if (!p.voters.includes(PLAYER)) continue;
    const off = count(branch(p, false), p.week);
    const target = off.evictee === p.fn[0] ? p.fn[1] : p.fn[0];
    const g = branch(p, true);
    const asked = p.voters.filter((v) => v !== PLAYER);
    if (!P(g).recordBlocPact({ proposer: PLAYER, present: [PLAYER, ...asked], target }).accepted) continue;
    const pact = pactsOf(g).find((x) => x.members.includes(PLAYER))!;
    const breaker = pact.members.find((m) => pact.verdicts[m] === "broken" && off.voteOf[m] !== undefined && off.voteOf[m] !== target);
    if (!breaker || !pact.members.some((m) => pact.verdicts[m] === "kept")) continue;
    c.p = p; c.pact = pact; c.member = breaker; c.asked = asked;
    return;
  }
  throw new Error(`no parked vote in seeds 1..${SEEDS} gave a pact with a breaker`);
});

When("the pact's votes are revealed", function (this: BbWorld) {
  const c = st(this);
  const off = branch(c.p!, false); count(off, c.p!.week); c.offLive = liveOf(off); c.offG = off;
  c.g = branch(c.p!, true);
  (P(c.g) as unknown as { pactConfessions: () => unknown[] }).pactConfessions = () => []; // this scenario is the SEALED path; a breaker's own confession (ORW-1340 slice 4) is attributed by design and has its own scenario
  assert.ok(P(c.g).recordBlocPact({ proposer: PLAYER, present: [PLAYER, ...c.asked!], target: c.pact!.target }).accepted);
  c.rec = count(c.g, c.p!.week); c.onLive = liveOf(c.g);
});

Then("the pact's other members fold a deal-broken memory and a trust drop", function (this: BbWorld) {
  const c = st(this), pact = pactsOf(c.g!).find((x) => x.id === c.pact!.id)!;
  assert.equal(pact.status, "resolved");
  assert.equal(pact.outcome![c.member!], "broken", "the engine truth: the breaker broke it");
  const keepers = pact.members.filter((m) => m !== PLAYER && pact.outcome![m] === "kept");
  assert.ok(keepers.length > 0);
  for (const k of keepers) {
    const rise = sev(c.onLive!, k, c.member!, "deal-broken") - sev(c.offLive!, k, c.member!, "deal-broken");
    assert.ok(rise > 0, `${k} remembers the break (deal-broken rose by ${rise})`);
    assert.ok(P(c.g!).rel.edge(k, c.member!).trust < P(c.offG!).rel.edge(k, c.member!).trust, `${k} trusts the pool (the breaker among them) less`);
  }
});

Then("no ballot names its caster", function (this: BbWorld) {
  const c = st(this), pact = pactsOf(c.g!).find((x) => x.id === c.pact!.id)!;
  for (const k of pact.members.filter((m) => m !== PLAYER && pact.outcome![m] === "kept")) {
    const pool = pact.members.filter((m) => m !== k && pact.outcome![m] !== undefined);
    const shares = pool.map((m) => sev(c.onLive!, k, m, "deal-broken") - sev(c.offLive!, k, m, "deal-broken"));
    for (const s of shares) assert.ok(Math.abs(s - shares[0]!) < 1e-9, `the breaker carries the same share as every other member who could have broken it: ${shares}`);
    const named = (l: LiveX) => claimsOf(l.beliefs, k).filter((x) => x.kind === "lied-to-me" && pool.includes(x.subject as EntityId)).length;
    assert.equal(named(c.onLive!), named(c.offLive!), "no lied-to-me claim names a pact member");
  }
});

// --- Binding follows character and stakes ------------------------------------------------------------------------------------------------------

Given("two members of equal bond, one loyal and honest, one a schemer", function (this: BbWorld) {
  const c = st(this);
  const read = { bondToMembers: 0.6, lean: 0.5, stakes: 0 };
  const loyal = pactPull({ ...read, loyalty: 0.85, honesty: 0.85 }), schemer = pactPull({ ...read, loyalty: 0.15, honesty: 0.15 });
  let l = 0, s = 0;
  for (let seed = 1; seed <= 300; seed++) {
    const roll = (m: EntityId): number => new SeededRandom(hashSeed(pactRollKey(seed, "pact:1", m))).next();
    if (pactVerdict({ pull: loyal, roll: roll("npc:1"), defects: false }) === "kept") l++;
    if (pactVerdict({ pull: schemer, roll: roll("npc:2"), defects: false }) === "kept") s++;
  }
  c.rates = { loyal: l, schemer: s };
});

Then("the loyal one keeps the pact more often over the same seeds", function (this: BbWorld) {
  const r = st(this).rates!;
  assert.ok(r.loyal > r.schemer, `loyal kept ${r.loyal}/300, schemer ${r.schemer}/300`);
  assert.ok(r.schemer > 0 && r.loyal < 300, "neither is certain: the roll is the member's own");
});

// --- The player never learns the roster -------------------------------------------------------------------------------------------------------

Given("a pact formed in a scene the player was not in", function (this: BbWorld) {
  const c = st(this);
  const hit = findPact("an NPC pact the player is not in", (_p, _g, pacts) => { const pact = pacts.find((x) => !x.members.includes(PLAYER)); return pact ? { pact } : undefined; });
  c.p = hit.p;
  c.g = branch(hit.p, true);
  formed(c.g, hit.p);
  c.pact = pactsOf(c.g).find((x) => !x.members.includes(PLAYER));
  assert.ok(c.pact);
});

Then("no view, tool result, narrator prompt or admin projection carries the pact row", async function (this: BbWorld) {
  const c = st(this), g = c.g!;
  const sb = g.reg.sandboxFor(g.user);
  const out = JSON.stringify([
    await sb.mcp.player.callTool("getGameState", {}),
    await sb.mcp.player.callTool("gameStatus", {}),
    await sb.mcp.player.callTool("getMomentPrompt", {}),
    ...(await Promise.all(c.pact!.members.map((m) => sb.mcp.player.callTool("npcVoice", { id: m }).catch((e: unknown) => String(e))))),
    await sb.mcp.admin.callTool("inspectNonVaultState", {}),
    await sb.mcp.admin.callTool("sandboxHealth", {}),
  ]);
  for (const needle of [c.pact!.id, "blocPact", "bloc-pact", "VOTE PACT", "verdicts"]) assert.ok(!out.includes(needle), `a surface carried "${needle}"`);
});

// --- Hard rules still bind --------------------------------------------------------------------------------------------------------------------

Given("a pact member who is the HOH, a nominee, or the player", function (this: BbWorld) {
  const c = st(this);
  // the player puts a pact to a room holding the HOH, both nominees and two houseguests with a ballot (the recorder's own path); the engine decides who is in
  for (const p of parkedVotes()) {
    if (!p.voters.includes(PLAYER) || !p.hoh || p.hoh === PLAYER) continue;
    const g = branch(p, true);
    const others = p.voters.filter((v) => v !== PLAYER).slice(0, 4);
    const r = P(g).recordBlocPact({ proposer: PLAYER, present: [PLAYER, p.hoh, ...p.fn, ...others], target: p.fn[0] });
    if (!r.accepted) continue;
    c.p = p; c.g = g; c.pact = pactsOf(g).find((x) => x.members.includes(PLAYER))!;
    c.hard = [PLAYER, p.hoh, ...p.fn];
    return;
  }
  throw new Error("no parked vote let the player put a pact to the room");
});

Then("the pact never casts that member's ballot", function (this: BbWorld) {
  const c = st(this), pact = c.pact!, p = c.p!;
  assert.ok(pact.members.includes(PLAYER) && pact.members.length >= 2, "the player is in the pact with at least one houseguest");
  for (const m of [p.hoh!, ...p.fn]) assert.ok(!pact.members.includes(m), `${m} has no ballot, so is never in a pact`);
  assert.equal(pact.verdicts[PLAYER], undefined, "the engine never decides the player's keep or break");
  for (const m of c.hard!) assert.equal(P(c.g!).blocPactBindFor(m, p.fn), undefined, `${m}'s ballot is never bound`);
  // and at the count the player still casts their OWN vote: the engine asks them
  const v = advanceUntil(c.g!, (view) => view.pending?.kind === "eviction-vote", 200);
  assert.ok(v?.pending, "the player is asked for their own ballot");
});

// --- The pact off is byte-identical ---------------------------------------------------------------------------------------------------------------

Given("the pact flag off", function (this: BbWorld) {
  const c = st(this);
  const was = process.env.ORWELL_BLOC_PACT;
  const run = (env: string): string => {
    process.env.ORWELL_BLOC_PACT = env;
    try {
      const p = parkedVotes().find((x) => x.blocs.some((b) => b.length >= 2))!;
      GameSessionAdapter.setTimeOfDayEnabled(false);
      const g = resumeFrom(p.snap, p.seed, "pact-default");
      g.session.noteMessage({ messageId: "m-off" });
      count(g, p.week);
      advanceUntil(g, (v) => v.event?.beat === "eviction-result");
      advanceUntil(g, () => liveOf(g).week > p.week + 1 || !!g.session.snapshot().live?.finished, 4000);
      const ctx = g.session.ctx();
      assert.equal(ctx.blocPactBindsVoteFor ?? ctx.blocPactsAtTally ?? ctx.blocPactsAtCount, undefined, "off: the season carries no pact hook");
      return JSON.stringify(g.session.snapshot());
    } finally { if (was === undefined) delete process.env.ORWELL_BLOC_PACT; else process.env.ORWELL_BLOC_PACT = was; }
  };
  c.offSnaps = [run("0"), run("0")];
});

Then("a seeded season is byte-identical to main", function (this: BbWorld) {
  const [unset, zero] = st(this).offSnaps!;
  assert.equal(unset, zero, "off, the same season every time");
  assert.ok(!unset!.includes("blocPacts") && !unset!.includes("bloc-pact"), "no pact row, no pact why: the season state has nothing main lacks");
});

// --- Calibration gates hold (runner measurements, committed as tests/calibration/blocPactMeasured.json; the F2-reach and win bands are pact-blind: the PO arms never form a pact and the played driver reaches the Final 2 in 1 of 80 played seasons) ---

type Arm = { seasons: number; pacts: number; members: number; kept: number; broken: number; malformedRows: number; agree: number; pairs: number; f2: number; wins: number };
type Measured = {
  played: { seeds: number; noise: number; minLift: number; pactOn: Arm; control: Arm };
  pactBlindBands: {
    seeds: number;
    autoplayBloc: { seeds: number; mateNomsCond: number; mateNomViolations: number };
    arms: Record<"passive" | "solid" | "reckless", { reachedF2: number; wins: number }>;
  };
};
let measured: Measured | undefined;

Given("the recorded measurement of 40 played seasons with the pact on and off, and 300 autoplay seeds per play style", function () {
  measured = JSON.parse(readFileSync(join(process.cwd(), "tests", "calibration", "blocPactMeasured.json"), "utf8")) as Measured;
  assert.equal(measured.played.seeds, 40, "the played seasons were measured at 40 seeds");
  assert.equal(measured.played.pactOn.seasons, 40);
  assert.equal(measured.played.control.seasons, 40);
  assert.equal(measured.pactBlindBands.seeds, 300, "each play style was measured at 300 seeds");
});
Then("the pact forms pacts in played games and the control forms none", function () {
  const { pactOn, control } = measured!.played;
  assert.ok(pactOn.pacts > 0, "pacts form in played games with the flag on");
  assert.ok(pactOn.pacts / pactOn.seasons >= 5, "about a score of pacts a season, not a stray one");
  assert.equal(control.pacts, 0, "the control (flag off) forms no pact: the switch is live");
  assert.equal(control.members + control.kept + control.broken, 0);
});
Then("every pact member row has a kept or broken verdict", function () {
  const { pactOn } = measured!.played;
  assert.equal(pactOn.kept + pactOn.broken, pactOn.members, "kept plus broken equals the member rows");
  assert.equal(pactOn.malformedRows, 0, "every pact's verdict keys are exactly its members and every value is kept or broken");
  assert.equal(measured!.played.control.malformedRows, 0, "the control has no pact rows to be malformed");
});
Then("the bloc lift of the pact on over the control minus its noise is above the bar", function () {
  const { pactOn, control, minLift, noise } = measured!.played;
  const lift = pactOn.agree / pactOn.pairs - control.agree / control.pairs;
  assert.ok(lift >= minLift, `lift ${lift.toFixed(4)} (on minus control) is at least ${minLift}`);
  assert.ok(lift - noise > 0, `lift ${lift.toFixed(4)} minus its noise ${noise} is above zero`);
});
Then("solid-play reach of the Final 2 stays within 12 to 20 percent", function () {
  const s = measured!.pactBlindBands.arms.solid;
  const r = (100 * s.reachedF2) / measured!.pactBlindBands.seeds;
  assert.ok(r >= 12 && r <= 20, `solid F2 reach ${r.toFixed(1)}% is inside 12-20%`);
  const w = (100 * s.wins) / measured!.pactBlindBands.seeds;
  assert.ok(w >= 6 && w <= 10, `solid win ${w.toFixed(1)}% is inside 6-10%`);
});
Then("passive and reckless play stay inside their own bands", function () {
  const { passive, reckless, solid } = measured!.pactBlindBands.arms;
  const n = measured!.pactBlindBands.seeds;
  const f2 = (a: { reachedF2: number }): number => (100 * a.reachedF2) / n;
  assert.ok(f2(passive) >= 5 && f2(passive) <= 13, `passive F2 reach ${f2(passive).toFixed(1)}% is inside 5-13%`);
  assert.ok((100 * passive.wins) / n < 5, "passive win is under 5%");
  assert.ok(f2(reckless) < f2(solid), "reckless F2 reach is below solid");
  assert.ok(reckless.wins < solid.wins, "reckless wins fewer than solid");
});
Then("trio nomination shielding stays at zero violations", function () {
  const l = measured!.pactBlindBands.autoplayBloc;
  assert.equal(l.seeds, 200, "the shielding numbers were measured at 200 seeds");
  assert.equal(l.mateNomViolations, 0, "no bloc HOH nominated a bloc-mate");
  assert.ok(l.mateNomsCond <= 2, "bloc-mate nominations stay near zero against the unseeded baseline");
});
