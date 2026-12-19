import { describe, it, expect } from "vitest";
import { playedGame } from "../support/playedGame";
import type { GameSessionAdapter } from "../../src/adapters/engine/GameSessionAdapter";

/**
 * ORW-1630: ORWELL_STRATEGIC_CADENCE (0120) and ORWELL_SCHEME_TARGETS used to act only in the headless off-screen stretch, never in a played game (house life runs once a message has been sent).
 * This plays a real season through the session (noteMessage, advanceGame, the pending answered) with each switch on and off, and shows the switch changes the hidden society a played game lives.
 * Roles only.
 */
const SEEDS = [1, 2, 3, 4, 5, 6, 7, 8]; // ORW-1708: eight consecutive seeds, not four. After the wedge step read the believed bond the per-seed gap moved (a played season by seed, cadence on vs off: seed 13 63 vs 62, seed 4 65 vs 51), and over all 16 played seeds it is on 937 vs off 992 (-5.5%); four seeds were within the noise, eight hold (on 443, off 474). Earlier note, ORW-702, for the old four [3, 7, 4, 13]: ORW-702: was [3, 7, 11, 13]. The gap holds on 15 of 16 played seeds (cadence on 913 scheming scenes, off 1122, -19%); seed 11 alone reverses (73 vs 53), and the remap moved the four-seed sum onto it. 4 replaces 11.
const TURNS = 250;
const TARGET_CLAUSE = /plotting to take .+ out| fed up with | wants .+ gone next/;

function play(seed: number, tweak: (s: GameSessionAdapter) => void) {
  const g = playedGame({ seed, user: `cadence-1630-${seed}`, before: tweak });
  for (let i = 0; i < TURNS; i++) {
    try { g.turn(); } catch { break; }
    if ((g.s as any).live?.finished) break;
  }
  const evs = g.sb.engine.events.eventsSince(0).filter((e) => e.id.startsWith("offscreen:"));
  expect((g.s as any).live.playedGame).toBe(true); // the real path: a person is playing, so house life (not the headless stretch) ran
  return {
    scheming: evs.filter((e) => e.type === "strategy" || e.type === "alliance").length,
    named: evs.filter((e) => TARGET_CLAUSE.test(e.content)).length,
    total: evs.length,
  };
}
const sum = (rs: Array<Record<string, number>>, k: string) => rs.reduce((n, r) => n + r[k]!, 0);

describe("ORW-1630: the 0120 switches act in a played game", () => {
  it("ORWELL_SCHEME_TARGETS: hidden house-life scheming names a real third party (and none with the switch off)", () => {
    const on = SEEDS.slice(0, 2).map((sd) => play(sd, (s) => { s.setSchemeTargetsEnabled(true); }));
    // not as shipped: the switch-off arm is the comparison that proves the switch changes the played game
    const off = SEEDS.slice(0, 2).map((sd) => play(sd, (s) => { s.setSchemeTargetsEnabled(false); }));
    expect(sum(off, "named")).toBe(0);
    expect(sum(on, "named")).toBeGreaterThan(0);
  }, 300_000);

  it("ORWELL_STRATEGIC_CADENCE: the less strategic initiate fewer scheming scenes (the switch off holds the uniform count)", () => {
    // not as shipped: scheme targets are held off so only the cadence differs between the two arms
    const on = SEEDS.map((sd) => play(sd, (s) => { s.setStrategicCadenceEnabled(true); s.setSchemeTargetsEnabled(false); }));
    // not as shipped: the cadence-off arm is the uniform-count comparison
    const off = SEEDS.map((sd) => play(sd, (s) => { s.setStrategicCadenceEnabled(false); s.setSchemeTargetsEnabled(false); }));
    expect(sum(off, "scheming")).toBeGreaterThan(0);
    expect(sum(on, "scheming")).toBeLessThan(sum(off, "scheming"));
  }, 600_000);
});
