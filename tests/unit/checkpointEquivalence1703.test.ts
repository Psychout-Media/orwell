import { describe, it, expect, beforeAll } from "vitest";
import { Orchestrator, type Fault } from "../../src/composition/orchestrator";
import { FakeClock } from "../../src/adapters/time/FakeClock";
import { patternsFoundIn } from "../../src/composition/multiSubstring";
import { isSuperset, type GameState } from "../../src/domain/saveState";
import { toGameState, type SessionSnapshot } from "../../src/engine/sessionSnapshot";
import { PLAYER } from "../../src/domain/ids";
import { playedGame, type PlayedGame } from "../support/playedGame";
import { referenceCheckpoint, referenceIsSuperset, referencePatternsFoundIn } from "../support/checkpointReference";

/**
 * ORW-1703: the integrity checkpoint was made cheaper (the hidden-line list in two plain passes, a bit filter in front of the multi-pattern search's Map, the knowledge map filled in a loop).
 * It must refuse exactly what it refused before, with the same fault kind and detail. Each case below plants one violation in a copy of a played game's state and asks both the real check
 * and the pre-ORW-1703 one (tests/support/checkpointReference.ts, verbatim) on the fast (trusted-prefix) and the full path. The planted changes are made on the snapshot directly, so none of
 * them goes through a tracked writer: a change the live loop's dirty set never saw is caught (or not) exactly as before. The season-long side-by-side run is
 * tests/uat/checkpointIdentity1703.test.ts. Roles only.
 */
type Any = any; // eslint-disable-line @typescript-eslint/no-explicit-any
const clone = <T>(x: T): T => JSON.parse(JSON.stringify(x)) as T;
const shape = (fs: Fault[]) => fs.map((f) => ({ kind: f.kind, detail: f.detail }));

let g: PlayedGame;
let base: SessionSnapshot;
let orch: Orchestrator;
beforeAll(() => {
  g = playedGame({ seed: 3, user: "ckpt-eq" });
  g.playUntil(() => (g.s as Any).week >= 3, 5000, "week 3");
  base = clone(g.reg.snapshot("ckpt-eq"));
  orch = new Orchestrator(g.reg, new FakeClock(), { seed: 3 });
}, 120_000);

/** Both checks on the same pair, both paths, with and without the daily-event rule; returns the real check's faults (fast path, daily rule off) after asserting they agree everywhere. */
function both(candidate: SessionSnapshot, baseline: SessionSnapshot = base): Fault[] {
  const sb = g.reg.sandboxFor("ckpt-eq");
  let first: Fault[] | undefined;
  for (const trustEventPrefix of [true, false]) for (const requireDailyEvent of [false, true]) {
    const real = orch.checkpoint(baseline, candidate, sb, "offscreen-tick", { requireDailyEvent, trustEventPrefix });
    const ref = referenceCheckpoint(baseline, candidate, sb, "offscreen-tick", { requireDailyEvent, trustEventPrefix });
    expect(shape(real), `trust=${trustEventPrefix} daily=${requireDailyEvent}`).toEqual(shape(ref));
    first ??= real;
  }
  return first!;
}
const kinds = (fs: Fault[]) => fs.map((f) => f.kind);

describe("ORW-1703: the cheaper checkpoint refuses exactly what the old one refused, with the same kind", () => {
  it("a clean copy passes both; with no new event both report the missing daily event", () => {
    expect(both(clone(base))).toEqual([]);
    const sb = g.reg.sandboxFor("ckpt-eq");
    expect(kinds(orch.checkpoint(base, clone(base), sb, "offscreen-tick", {}))).toEqual(["no-daily-event"]);
    expect(kinds(referenceCheckpoint(base, clone(base), sb, "offscreen-tick", {}))).toEqual(["no-daily-event"]);
  });

  it("degradation: a dropped event (last or middle), a shrunk soul history, a removed or rewritten fact, a lost vault record, edge, suspicion or character change", () => {
    const cases: Array<[string, (c: Any) => boolean]> = [
      ["last event dropped", (c) => { c.events = c.events.slice(0, -1); return true; }],
      ["middle event dropped", (c) => { c.events = [...c.events.slice(0, 10), ...c.events.slice(11)]; return true; }],
      ["middle event rewritten (the full path sees it, the fast path trusts the prefix - both before and after)", (c) => { c.events = c.events.map((e: Any, i: number) => (i === 10 ? { ...e, content: `${e.content} (rewritten)` } : e)); return true; }],
      ["soul memory shrunk", (c) => { const hg = c.house.npcs.find((n: Any) => n.soul.memory.length > 0); if (!hg) return false; hg.soul.memory.pop(); return true; }],
      ["emotional history shrunk", (c) => { const hg = c.house.npcs.find((n: Any) => (n.soul.emotionalHistory ?? []).length > 0); if (!hg) return false; hg.soul.emotionalHistory.pop(); return true; }],
      ["knowledge fact removed", (c) => { const e = Object.entries(c.knowledge.knowledge).find(([, fs]) => (fs as Any[]).length > 0); if (!e) return false; (e[1] as Any[]).shift(); return true; }],
      ["knowledge fact rewritten", (c) => { const e = Object.entries(c.knowledge.knowledge).find(([, fs]) => (fs as Any[]).length > 0); if (!e) return false; (e[1] as Any[])[0].content += " (rewritten)"; return true; }],
      ["vault record removed", (c) => { if (!(c.vault ?? []).length) return false; c.vault = c.vault.slice(1); return true; }],
      ["relationship edge removed", (c) => { c.relationships = c.relationships.slice(1); return true; }],
      ["character changed", (c) => { c.house.npcs[0].character.archetype = `${c.house.npcs[0].character.archetype}-x`; return true; }],
      ["suspicion removed", (c) => { const e = Object.entries(c.knowledge.suspicions ?? {}).find(([, s]) => (s as Any[]).length > 0); if (!e) return false; (e[1] as Any[]).shift(); return true; }],
    ];
    let planted = 0, refused = 0;
    for (const [name, plant] of cases) {
      const c = clone(base);
      if (!plant(c)) continue;
      planted++;
      const sb = g.reg.sandboxFor("ckpt-eq");
      const full = orch.checkpoint(base, c, sb, "offscreen-tick", { requireDailyEvent: false, trustEventPrefix: false });
      expect(shape(full), name).toEqual(shape(referenceCheckpoint(base, c, sb, "offscreen-tick", { requireDailyEvent: false, trustEventPrefix: false })));
      both(c);
      if (kinds(full).includes("degradation")) refused++;
    }
    expect(planted, "the played state holds every kind of detail planted on").toBeGreaterThanOrEqual(9);
    expect(refused, "each planted loss is a real refusal on the full path").toBe(planted);
  });

  it("degradation in the engine-only session stores, planted straight into the snapshot (no tracked writer, so outside any dirty set)", () => {
    const cases: Array<[string, (c: Any) => boolean]> = [
      ["a deal dropped", (c) => { if (!(c.deals ?? []).length) return false; c.deals = c.deals.slice(1); return true; }],
      ["a bond record dropped", (c) => { const ks = Object.keys(c.live?.bonds ?? {}); if (!ks.length) return false; delete c.live.bonds[ks[0]!]; return true; }],
      ["a holder's beliefs emptied", (c) => { const ks = Object.keys(c.live?.beliefs ?? {}).filter((k) => (c.live.beliefs[k] ?? []).length); if (!ks.length) return false; c.live.beliefs[ks[0]!] = []; return true; }],
      ["an agenda dropped", (c) => { const ks = Object.keys(c.live?.agendas ?? {}); if (!ks.length) return false; delete c.live.agendas[ks[0]!]; return true; }],
      ["a routine dropped", (c) => { const ks = Object.keys(c.live?.routines ?? {}).filter((k) => c.live.routines[k].length); if (!ks.length) return false; c.live.routines[ks[0]!].pop(); return true; }],
      ["the tick stream rewound", (c) => { if (!c.streamPos?.tick) return false; c.streamPos.tick -= 1; return true; }],
    ];
    let planted = 0;
    for (const [name, plant] of cases) {
      const c = clone(base);
      if (!plant(c)) continue;
      planted++;
      const got = both(c);
      expect(kinds(got), name).toContain("degradation");
    }
    expect(planted).toBeGreaterThanOrEqual(4);
  });

  it("vault-leak: an unsanctioned hidden line in the player's view is refused by both (one line, and among many so the multi-pattern search runs); a line the player saw first is not", () => {
    const sb = g.reg.sandboxFor("ckpt-eq");
    const view = sb.player.vaultLeakSweep();
    const inView = "visibleEvents"; // a word of the player's own projection, said by no event and no fact
    expect(view.includes(inView)).toBe(true);
    const hiddenEv = (i: number, content: string) => ({ id: `ckpt-eq-hidden-${i}`, ts: 10_000_000 + i, type: "conversation", initiator: "npc:1", witnessSet: ["npc:1", "npc:2"], hidden: true, content });
    const withHidden = (contents: string[]) => { const c = clone(base); c.events = [...c.events, ...contents.map((x, i) => hiddenEv(i, x))] as Any; return c; };
    const filler = Array.from({ length: 20 }, (_, i) => `two houseguests whisper about plan number ${i} in the storage room`);
    expect(kinds(both(withHidden([inView])))).toEqual(["vault-leak"]);
    expect(kinds(both(withHidden([...filler, inView])))).toEqual(["vault-leak"]);
    expect(both(withHidden(filler))).toEqual([]);
    // the fast path scans only the hidden lines new since the baseline, as before: an older hidden line already in the view is left to the full path, which refuses it (a scan that started
    // one line early or late would disagree with the reference here)
    const older = withHidden([inView]);
    const newer = clone(older); newer.events = [...newer.events, ...filler.map((x, i) => hiddenEv(100 + i, x))] as Any;
    const sb2 = g.reg.sandboxFor("ckpt-eq");
    expect(kinds(orch.checkpoint(older, newer, sb2, "offscreen-tick", { requireDailyEvent: false, trustEventPrefix: true }))).toEqual([]);
    expect(kinds(orch.checkpoint(older, newer, sb2, "offscreen-tick", { requireDailyEvent: false, trustEventPrefix: false }))).toEqual(["vault-leak"]);
    both(newer, older);
    const justOne = clone(older); justOne.events = [...justOne.events, hiddenEv(200, inView.slice(1))] as Any;
    expect(kinds(both(justOne, older)), "the one new line is scanned on the fast path").toEqual(["vault-leak"]);
    const seen = (base.events as Any[]).find((e) => !e.hidden && e.witnessSet.includes(PLAYER) && e.content.length > 20 && view.includes(e.content));
    expect(seen, "a line the player witnessed is in the view").toBeDefined();
    expect(both(withHidden([...filler, seen.content])), "the player had those words first: sanctioned by both").toEqual([]);
  });

  it("the superset check and the multi-pattern search agree with their references on the played state and on random inputs", () => {
    const gs = toGameState(base);
    const later = toGameState(g.reg.snapshot("ckpt-eq"));
    for (const trustEventPrefix of [true, false]) {
      expect(isSuperset(later, gs, { trustEventPrefix })).toBe(referenceIsSuperset(later, gs, { trustEventPrefix }));
      const lost = { ...later, knowledge: later.knowledge.slice(1) } as GameState;
      expect(isSuperset(lost, gs, { trustEventPrefix })).toBe(referenceIsSuperset(lost, gs, { trustEventPrefix }));
      expect(isSuperset(lost, gs, { trustEventPrefix })).toBe(false);
    }
    let seed = 1703;
    const r = () => { seed = (seed * 1664525 + 1013904223) >>> 0; return seed / 4294967296; };
    const word = (n: number, abc: string) => Array.from({ length: n }, () => abc[Math.floor(r() * abc.length)]).join("");
    for (let round = 0; round < 30; round++) {
      const abc = round % 3 === 0 ? "ab" : round % 3 === 1 ? "abcdé “”\u{1F600}" : "abcdefghijklmnopqrstuvwxyz ";
      const text = word(Math.floor(r() * 20_000), abc);
      const patterns = Array.from({ length: 1 + Math.floor(r() * 800) }, () => (r() < 0.3 && text.length > 40 ? text.slice(Math.floor(r() * (text.length - 40))).slice(0, 16 + Math.floor(r() * 24)) : word(Math.floor(r() * 40), abc)));
      const got = patternsFoundIn(text, patterns);
      expect(got).toEqual(referencePatternsFoundIn(text, patterns));
      expect(got).toEqual(new Set(patterns.filter((p) => p && text.includes(p))));
    }
  });
});
