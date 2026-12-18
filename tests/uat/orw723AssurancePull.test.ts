import { describe, it, expect } from "vitest";
import { readdirSync, readFileSync, statSync } from "node:fs";
import { join } from "node:path";
import { spawn } from "node:child_process";
import { fileURLToPath } from "node:url";
import { play } from "../support/orw723Play";
import { voteChoice, type SeasonCtx } from "../../src/engine/liveSeason";
import { RelationshipModel } from "../../src/engine/relationships";
import { PLAYER } from "../../src/domain/ids";
import { assurancePull, assuranceKeepChance, pullKeeps, assuranceTermScale, pullVerdict, decideKeep } from "../../src/engine/assurances";

/**
 * ORW-723 (Ryne: "Depends on the person. For sure."): a vote promise's pull comes from the voter's own loyalty, honesty and bond to the nominee. Pure shape tests, then
 * real seeded games (the house-mix driver, no state injected): both outcomes occur, the pull of the keepers is higher than the pull of the breakers, a break folds once and
 * leaves the assured with the existing lied-to-me claim, and `ORWELL_ASSURANCE_PULL=0` is the old fixed weight.
 */
describe("ORW-723 the pull is monotone in the person", () => {
  const base = { loyalty: 0.5, honesty: 0.5, bond: 0.5, threat: 0.3 };
  it("rises with loyalty, honesty and bond and falls with threat", () => {
    for (const k of ["loyalty", "honesty", "bond"] as const) {
      let prev = -1;
      for (let x = 0; x <= 1.0001; x += 0.1) { const p = assurancePull({ ...base, [k]: x }); expect(p).toBeGreaterThanOrEqual(prev); prev = p; }
      expect(assurancePull({ ...base, [k]: 1 })).toBeGreaterThan(assurancePull({ ...base, [k]: 0 }));
    }
    expect(assurancePull({ ...base, threat: 0 })).toBeGreaterThan(assurancePull({ ...base, threat: 1 }));
  });
  it("is bounded and the keep chance and term scale follow it", () => {
    expect(assurancePull({ loyalty: 9, honesty: 9, bond: 9, threat: -9 })).toBeLessThanOrEqual(1);
    expect(assurancePull({ loyalty: -9, honesty: -9, bond: -9, threat: 9 })).toBeGreaterThanOrEqual(0);
    expect(assuranceKeepChance(0.9)).toBeGreaterThan(assuranceKeepChance(0.2));
    expect(assuranceTermScale(0.9)).toBeGreaterThan(assuranceTermScale(0.2));
  });
  it("at the same roll a loyal, honest, bonded voter keeps and a scheming, unbonded one breaks", () => {
    const loyal = assurancePull({ loyalty: 0.9, honesty: 0.9, bond: 0.8, threat: 0.1 });
    const schemer = assurancePull({ loyalty: 0.1, honesty: 0.1, bond: 0.1, threat: 0.7 });
    const rolls = [0.5, 0.6, 0.7];
    for (const r of rolls) { expect(pullKeeps(loyal, r)).toBe(true); expect(pullKeeps(schemer, r)).toBe(false); }
  });
});

type Played = Awaited<ReturnType<typeof play>>;
/** ORW-1425: one seed per child process (same code, same seed, so the same game); the eight seeds of the ON test now run side by side instead of one after the other. */
function playChild(seed: number, off: boolean): Promise<Played> {
  return new Promise((resolve, reject) => {
    const file = fileURLToPath(new URL("../support/orw723Play.ts", import.meta.url));
    const child = spawn(process.execPath, ["--import", "tsx", file, String(seed), off ? "1" : "0"], { cwd: process.cwd(), env: process.env, stdio: ["ignore", "pipe", "pipe"] });
    let out = "", err = "";
    child.stdout.on("data", (d) => { out += d; });
    child.stderr.on("data", (d) => { err += d; });
    child.on("error", reject);
    child.on("close", (code) => {
      if (code !== 0) return reject(new Error(`seed ${seed} exited ${code}: ${err.slice(-2000)}`));
      const r = JSON.parse(out.trim().split("\n").pop() ?? "{}");
      resolve({ ...r, shields: new Set<number>(r.shields) });
    });
  });
}
const mean = (xs: number[]) => xs.reduce((a, b) => a + b, 0) / (xs.length || 1);

describe("ORW-723 the pull DECIDES a sincere promise (it is not an extra gate on decideKeep)", () => {
  const ROLLS = Array.from({ length: 2000 }, (_, i) => (i + 0.5) / 2000);
  const loyal = assurancePull({ loyalty: 0.85, honesty: 0.85, bond: 0.5, threat: 0.2 });
  const schemer = assurancePull({ loyalty: 0.15, honesty: 0.15, bond: 0.2, threat: 0.5 });
  const rate = (f: (r: number) => boolean) => ROLLS.filter(f).length / ROLLS.length;
  it("a loyal voter keeps a sincere promise usually even where the old cost-benefit said break; a scheming one breaks it usually even where it said keep", () => {
    const legacyBreak = decideKeep({ keepWeight: 0.2, sincerity: 1, breakBenefit: 0.6 }), legacyKeep = decideKeep({ keepWeight: 0.9, sincerity: 1, breakBenefit: 0.0 });
    expect(legacyBreak).toBe(false); expect(legacyKeep).toBe(true);
    expect(rate((r) => pullVerdict({ plan: undefined, sincerity: 1, legacyKeep: legacyBreak, pull: loyal, roll: r }))).toBeGreaterThanOrEqual(0.7);
    expect(rate((r) => pullVerdict({ plan: undefined, sincerity: 1, legacyKeep: legacyKeep, pull: schemer, roll: r }))).toBeLessThanOrEqual(0.35);
    // the control: the old AND-gate design (legacy && pullKeeps) cannot lift a loyal voter's keep rate above the legacy verdict
    expect(rate((r) => legacyBreak && pullKeeps(loyal, r))).toBe(0);
  });
  it("a planned betrayal always breaks; a faked promise keeps the faking model's verdict", () => {
    expect(rate((r) => pullVerdict({ plan: true, sincerity: 1, legacyKeep: true, pull: loyal, roll: r }))).toBe(0);
    expect(pullVerdict({ plan: undefined, sincerity: 0.1, legacyKeep: true, pull: schemer, roll: 0.99 })).toBe(true);
    expect(pullVerdict({ plan: undefined, sincerity: 0.1, legacyKeep: false, pull: loyal, roll: 0.01 })).toBe(false);
  });
});

describe("ORW-723 a kept sincere promise BINDS the vote (red-first: the soft term never decided one)", () => {
  const ctxOf = (extra: Partial<SeasonCtx> = {}, trust = 0.5): SeasonCtx => ({ rel: new RelationshipModel(trust), player: PLAYER, ...extra } as unknown as SeasonCtx);
  it("a bound voter never evicts the assured, whatever the rest of the read says; no hook or a hook naming a non-nominee changes nothing", () => {
    for (let k = 0; k < 40; k++) {
      const fn: [string, string] = k % 2 ? ["npc:2", "npc:3"] : ["npc:3", "npc:2"];
      const ctx = (extra: Partial<SeasonCtx> = {}) => { const c = ctxOf(extra, (k % 10) / 10); c.rel.edge("npc:1", "npc:2").threat = (k % 7) / 7; c.rel.edge("npc:1", "npc:3").threat = ((k * 3) % 7) / 7; return c; };
      expect(voteChoice("npc:1", fn, ctx({ assuranceBindsVoteFor: () => "npc:2" }))).toBe("npc:3");
      expect(voteChoice("npc:1", fn, ctx({ assuranceBindsVoteFor: () => "npc:3" }))).toBe("npc:2");
      const free = voteChoice("npc:1", fn, ctx());
      expect(voteChoice("npc:1", fn, ctx({ assuranceBindsVoteFor: () => undefined }))).toBe(free);
      expect(voteChoice("npc:1", fn, ctx({ assuranceBindsVoteFor: () => "npc:9" }))).toBe(free);
    }
  });
});

describe("ORW-723 in real play", () => {
  // ORW-985: a seed is ~10 s of one core; eight at once on a shared runner took 100+ s in ONE test. The eight seeds now play as one `it` each (every seed still plays),
  // memoised so the aggregate `it` makes the original assertions over the union of all eight.
  const SEEDS = Array.from({ length: 24 }, (_, i) => i + 1); // ORW-702: 24 seeds, not 8. On the goal-hour ceiling 0.6 seeds 1-8 flip the mean by sampling alone (kept 0.641 vs broke 0.675, n small); over 1-24 the rule holds on both ceilings (0.7: kept 0.635 vs broke 0.485, n 32/23; 0.6: kept 0.657 vs broke 0.567, n 25/20)
  const memo = new Map<number, Promise<Played>>();
  const seedGame = (seed: number): Promise<Played> => { let p = memo.get(seed); if (!p) { p = playChild(seed, false); memo.set(seed, p); } return p; };
  for (const seed of SEEDS) it.concurrent(`ON: seed ${seed} plays to week 5`, async () => { expect((await seedGame(seed)).kept).toBeDefined(); }, 120_000);
  it("ON: both outcomes occur, keepers carry a higher pull than breakers, shields vary by person", async () => {
    // ORW-1154: 8 seeds, not 4. On the sleep branch seeds 1-4 hold only 8 kept promises, and one or two outliers flipped the mean (kept 0.537 vs broke 0.556);
    // over 1-8 the rule holds clearly (kept 0.575 vs broke 0.516, n 8/14 on 1-4 widened). A bigger sample, assertions unchanged.
    const all = await Promise.all(SEEDS.map(seedGame));
    const kept = all.flatMap((a) => a.kept), broke = all.flatMap((a) => a.broke);
    expect(kept.length).toBeGreaterThan(0);
    expect(broke.length).toBeGreaterThan(0);
    expect(mean(kept)).toBeGreaterThan(mean(broke));
    expect(new Set(all.flatMap((a) => [...a.shields])).size).toBeGreaterThan(2); // not one fixed weight
    expect(all.every((a) => a.claimOnceOk)).toBe(true);
    expect(all.reduce((x, a) => x + a.bindsSeen, 0)).toBeGreaterThan(0); // a kept promise binds in real play
    expect(all.reduce((x, a) => x + a.illegal, 0)).toBe(0); // never the HOH, a nominee, the player, or a promise whose verdict is break
    expect(all.reduce((x, a) => x + a.boundBroken, 0)).toBe(0); // a bound voter did not vote the assured out, so it was never broken
  }, 120_000);
  it("OFF: the shield is the one fixed weight (or none)", async () => {
    const off = await playChild(1, true);
    expect(off.shields.size).toBeLessThanOrEqual(2);
    expect([...off.shields].every((x) => x === 0 || x === 150)).toBe(true);
  }, 120_000);
});

describe("ORW-723 wall sentinel", () => {
  it("no port, surface or MCP adapter names the pull or its trait reads, so no number reaches the player, narrator or admin", () => {
    const walk = (d: string): string[] => readdirSync(d).flatMap((f) => { const p = join(d, f); return statSync(p).isDirectory() ? walk(p) : p.endsWith(".ts") ? [p] : []; });
    for (const f of [...walk("src/ports"), ...walk("src/surfaces"), ...walk("src/adapters/mcp")]) {
      const s = readFileSync(f, "utf8");
      expect(s, f).not.toMatch(/assurancePullOf|assuranceTraitsOf|assurancePull\b|assuranceKeepChance|assuranceTermScale/);
    }
  });
});
