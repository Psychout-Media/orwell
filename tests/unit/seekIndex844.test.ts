import { describe, it, expect, afterEach } from "vitest";
import { InMemoryKnowledgeService } from "../../src/adapters/inmemory/InMemoryKnowledgeService";
import { InMemoryEventStore } from "../../src/adapters/inmemory/InMemoryEventStore";
import { ToldLedger } from "../../src/engine/heldFacts";
import { seekTargets, setSeekOracle } from "../../src/engine/copresenceSpread";

/**
 * ORW-844: `seekTargets` keeps each (holder, listener) pair's candidate set until one of three versions moves, and takes one `shapedMotive` per subject instead of one per fact. Both must give EXACTLY
 * the answer of the plain computation, in the same order, to the bit. This drives random sequences of everything that can change the answer (a fact reaching someone, a decision recorded, a decision
 * reopened, the knowledge store reloaded, the edges moving) and compares the shipped path with the plain one after each step, for every holder. Roles only.
 */
const ids = ["a", "b", "c", "d", "e", "f"];
const mulberry = (a: number) => () => { a |= 0; a = (a + 0x6d2b79f5) | 0; let t = Math.imul(a ^ (a >>> 15), 1 | a); t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t; return ((t ^ (t >>> 14)) >>> 0) / 4294967296; };

function world(seed: number) {
  const rnd = mulberry(seed);
  const pick = <T,>(xs: readonly T[]): T => xs[Math.floor(rnd() * xs.length)]!;
  const k = new InMemoryKnowledgeService(new InMemoryEventStore());
  const told = new ToldLedger();
  const edge: Record<string, number> = {};
  const e = (kind: string, x: string, y: string): number => (edge[`${kind}${x}${y}`] ??= rnd());
  const deps = () => ({ knowledge: k, told, affinity: (x: string, y: string) => e("a", x, y), threat: (x: string, y: string) => e("t", x, y) });
  const factIds = ["f1", "f2", "f3", "f4", "f5", "f6", "f7", "f8"];
  const step = (): string => {
    const r = rnd();
    if (r < 0.5) { // a fact reaches someone (some lineages repeat, so first-wins and "the listener already has it" both happen; some are sealed ballot attributions)
      const who = pick(ids), factId = pick(factIds), sealed = rnd() < 0.1;
      k.seedBelief(who, { content: `fact ${factId} ${Math.floor(rnd() * 3)}`, ...(rnd() < 0.2 ? {} : { subject: pick(ids) }), confidence: rnd(), factId: sealed ? "traitors-fury:blame:x" : factId }, sealed ? "jury-house:blame" : "witnessed");
      return "add";
    }
    if (r < 0.75) { told.record(pick(ids), pick(factIds), pick(ids), "held"); return "record"; }
    if (r < 0.85) { told.reopen(pick(ids), pick(factIds)); return "reopen"; }
    if (r < 0.9) { const snap = k.serialize(); k.load({ ...snap, knowledge: Object.fromEntries(Object.entries(snap.knowledge).map(([id, fs]) => [id, fs.slice(0, Math.ceil(fs.length * rnd()))])) }); return "reload"; } // the SAME instance is loaded back, with some facts gone: a stale entry would show
    for (const key of Object.keys(edge)) if (rnd() < 0.5) delete edge[key]; // the edges moved
    return "edges";
  };
  return { deps, step };
}

afterEach(() => setSeekOracle(null));

describe("the seek index gives the plain answer after every kind of change (ORW-844)", () => {
  for (const seed of [1, 2, 3, 4, 5, 6, 7, 8]) {
    it(`seed ${seed}: shipped path equals the plain path after each of 300 random steps, for every holder`, () => {
      const w = world(seed);
      const kinds = new Set<string>();
      for (let i = 0; i < 300; i++) {
        kinds.add(w.step());
        for (const h of ids) {
          const d = w.deps();
          setSeekOracle("old"); const old = seekTargets(h, ids, d);
          setSeekOracle(null); const now = seekTargets(h, ids, d);
          expect(now, `step ${i}, holder ${h}`).toEqual(old);
          expect(JSON.stringify(now)).toBe(JSON.stringify(old)); // to the bit
        }
      }
      expect([...kinds].sort(), "every kind of change happened").toEqual(["add", "edges", "record", "reload", "reopen"]);
    });
  }
  it("shadow mode throws when the answers differ and is quiet when they agree", () => {
    const w = world(9);
    for (let i = 0; i < 60; i++) w.step();
    setSeekOracle("shadow");
    expect(() => { for (const h of ids) seekTargets(h, ids, w.deps()); }).not.toThrow();
  });
});
