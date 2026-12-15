import { describe, it, expect } from "vitest";
import { playToCrown } from "../support/playToCrown";
import { GameSessionRegistry } from "../../src/composition/registry";
import { PLAYER } from "../../src/domain/ids";
import * as juryConstants from "../../src/engine/juryConstants";
import { roundtableNudges } from "../../src/engine/liveSeason";
import { expectedRoundtable, type Rel } from "../support/juryRoundtableCheck";

/**
 * ORW-1609 (0129) - the jury roundtable (`ORWELL_JURY_ROUNDTABLE`, default ON). Before the finale vote each NPC juror's margin between the finalists moves by `pull` of the mean pre-talk
 * margin of the jurors they talk to, capped, in one order-free round with no rng. Seasons are PLAYED to the crown (createCharacter, advanceGame, submitDecision; no state set by hand), once
 * with the roundtable on and once off on the same seed: everything before the finale vote is identical, the ON jury's recorded reasons carry the roundtable part, and the OFF jury's do not
 * (on main there is no roundtable part at all). Roles only.
 */
type Why = { kind: string; by: string; options: Array<{ option: string; terms: Array<[string, number]>; total: number }> };

function season(seed: number, roundtable: boolean): { live: ReturnType<ReturnType<GameSessionRegistry["sandboxFor"]>["session"]["snapshot"]>["live"]; rel: Rel } {
  const sb = new GameSessionRegistry().sandboxFor(`rt1609-${seed}-${roundtable}`);
  const s = sb.session;
  (s as { setJuryRoundtableEnabled?: (on: boolean) => void }).setJuryRoundtableEnabled?.(roundtable); // the dial the flag sets (spelled optional so the test reads the same on code without it)
  s.createCharacter({ playerName: "P", seed });
  playToCrown(s);
  const live = s.snapshot().live;
  expect(live?.winner, "the season reached its crown").toBeTruthy();
  return { live, rel: sb.engine.relationships as unknown as Rel };
}

const juryWhys = (live: { decisionWhy?: unknown[] } | undefined): Why[] => ((live?.decisionWhy ?? []) as Why[]).filter((w) => w.kind === "jury-vote");
/** The roundtable's cap (read when a part exists). */
const cap = (): number => (juryConstants as unknown as { JURY_ROUNDTABLE: { cap: number } }).JURY_ROUNDTABLE.cap;
const termOf = (w: Why, name: string): number[] => w.options.flatMap((o) => o.terms.filter(([n]) => n === name).map(([, v]) => v));

describe("ORW-1609 - the roundtable, played to the crown", () => {
  it("changes nothing before the finale vote, and the jury's recorded reasons carry the roundtable part only when it is on", () => {
    let seen = false;
    for (const seed of [1, 2, 3]) {
      const onSeason = season(seed, true);
      const on = onSeason.live!;
      const off = season(seed, false).live!;
      expect(on.evictionOrder, "the season before the vote is identical").toEqual(off.evictionOrder);
      expect(on.finalTwo).toEqual(off.finalTwo);
      expect(on.jury).toEqual(off.jury);
      const offWhys = juryWhys(off);
      expect(offWhys.length, "the jury voted").toBeGreaterThan(0);
      for (const w of offWhys) expect(termOf(w, "roundtable"), "off: no roundtable part").toEqual([]);
      const onWhys = juryWhys(on);
      const want = expectedRoundtable(onWhys, on.finalTwo!, onSeason.rel);
      for (const w of onWhys) {
        expect(w.by, "the player-juror is never moved by the room").not.toBe(PLAYER);
        const parts = termOf(w, "roundtable");
        // review of #4335: a WHY records only its non-zero parts, so a juror the room did not move has none; a moved one has exactly two, half toward one finalist and the same half away from the other
        expect([0, 2], `${w.by}: no part, or one per finalist`).toContain(parts.length);
        if (parts.length === 2) expect(parts[0]! + parts[1]!).toBeCloseTo(0);
        for (const v of parts) expect(Math.abs(v)).toBeLessThanOrEqual(cap() / 2 + 1e-12);
        // the exact shift: the part toward the first finalist is half the capped pull of the mean pre-talk margin of the jurors this one talks to
        const toFirst = (w.options.find((o) => o.option === on.finalTwo![0])?.terms ?? []).find(([n]) => n === "roundtable")?.[1] ?? 0;
        expect(toFirst, `${w.by}: the exact roundtable part`).toBeCloseTo(want.get(w.by)!, 9);
      }
      if (onWhys.some((w) => termOf(w, "roundtable").length > 0)) seen = true;
    }
    expect(seen, "on: at least one juror was moved by the jurors they talk to").toBe(true);
    // sized under a single grievance manner (JURY_WEIGHTS.manner x |MANNER_LEAN.disrespected|): the room sharpens a read, never overrides how the game went
    expect(cap()).toBeLessThan(juryConstants.JURY_WEIGHTS.manner * Math.abs(juryConstants.MANNER_LEAN.disrespected));
  }, 900_000);
});

describe("roundtableNudges, on a small graph (review of #4335)", () => {
  const { pull, cap: CAP } = (juryConstants as unknown as { JURY_ROUNDTABLE: { pull: number; cap: number } }).JURY_ROUNDTABLE;
  const margins: Record<string, number> = { a: 0.2, b: -0.1, c: 0.3, d: 0.4 };
  const edges = new Set(["a|b", "a|c"]); // a talks to b and c; b and c only to a; d to nobody
  const talks = (x: string, y: string): boolean => edges.has(`${x}|${y}`) || edges.has(`${y}|${x}`);

  it("each juror moves by pull x the mean margin of the jurors they talk to, from the pre-talk margins", () => {
    const out = roundtableNudges(["a", "b", "c", "d"], (j) => margins[j]!, talks);
    expect(out.get("a")).toBeCloseTo(pull * ((-0.1 + 0.3) / 2), 12);
    expect(out.get("b")).toBeCloseTo(pull * 0.2, 12);
    expect(out.get("c")).toBeCloseTo(pull * 0.2, 12);
  });

  it("a juror who talks to nobody is unmoved", () => {
    expect(roundtableNudges(["a", "b", "c", "d"], (j) => margins[j]!, talks).has("d")).toBe(false);
  });

  it("the shift is capped, in both directions", () => {
    const big = roundtableNudges(["x", "y", "z"], (j) => (j === "x" ? 0 : j === "y" ? 100 : -100), (p, q) => (p === "x" || q === "x") && p !== q);
    expect(big.has("y"), "y hears only x, whose margin is 0: no shift").toBe(false);
    const up = roundtableNudges(["x", "y"], (j) => (j === "y" ? 100 : 0), () => true);
    const down = roundtableNudges(["x", "y"], (j) => (j === "y" ? -100 : 0), () => true);
    expect(up.get("x")).toBe(CAP);
    expect(down.get("x")).toBe(-CAP);
  });

  it("the result does not depend on the jurors' order", () => {
    const one = roundtableNudges(["a", "b", "c", "d"], (j) => margins[j]!, talks);
    const two = roundtableNudges(["d", "c", "b", "a"], (j) => margins[j]!, talks);
    expect(new Map([...two].sort())).toEqual(new Map([...one].sort()));
  });
});
