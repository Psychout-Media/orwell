import { describe, it, expect } from "vitest";
import { resolvePending } from "../../features/support/answerPending";
import { endHeldNightSync } from "../support/heldNight";
import { GameSessionRegistry } from "../../src/composition/registry";
import { PLAYER } from "../../src/domain/ids";
import * as juryConstants from "../../src/engine/juryConstants";

/**
 * ORW-1609 (0129) - the jury roundtable (`ORWELL_JURY_ROUNDTABLE`, default ON). Before the finale vote each NPC juror's margin between the finalists moves by `pull` of the mean pre-talk
 * margin of the jurors they talk to, capped, in one order-free round with no rng. Seasons are PLAYED to the crown (createCharacter, advanceGame, submitDecision; no state set by hand), once
 * with the roundtable on and once off on the same seed: everything before the finale vote is identical, the ON jury's recorded reasons carry the roundtable part, and the OFF jury's do not
 * (on main there is no roundtable part at all). Roles only.
 */
type Why = { kind: string; by: string; options: Array<{ option: string; terms: Array<[string, number]>; total: number }> };

function season(seed: number, roundtable: boolean): { live: ReturnType<ReturnType<GameSessionRegistry["sandboxFor"]>["session"]["snapshot"]>["live"] } {
  const s = new GameSessionRegistry().sandboxFor(`rt1609-${seed}-${roundtable}`).session;
  (s as { setJuryRoundtableEnabled?: (on: boolean) => void }).setJuryRoundtableEnabled?.(roundtable); // the dial the flag sets (spelled optional so the test reads the same on code without it)
  s.createCharacter({ playerName: "P", seed });
  for (let i = 0; i < 9000; i++) {
    const v = s.advanceGame();
    if (v.held) endHeldNightSync(s);
    if (v.pending) resolvePending(v.pending, (req) => void s.submitDecision(req));
    if (v.finished) break;
  }
  const live = s.snapshot().live;
  expect(live?.winner, "the season reached its crown").toBeTruthy();
  return { live };
}
const juryWhys = (live: { decisionWhy?: unknown[] } | undefined): Why[] => ((live?.decisionWhy ?? []) as Why[]).filter((w) => w.kind === "jury-vote");
/** The roundtable's cap (read when a part exists). */
const cap = (): number => (juryConstants as unknown as { JURY_ROUNDTABLE: { cap: number } }).JURY_ROUNDTABLE.cap;
const termOf = (w: Why, name: string): number[] => w.options.flatMap((o) => o.terms.filter(([n]) => n === name).map(([, v]) => v));

describe("ORW-1609 - the roundtable, played to the crown", () => {
  it("changes nothing before the finale vote, and the jury's recorded reasons carry the roundtable part only when it is on", () => {
    let seen = false;
    for (const seed of [1, 2, 3]) {
      const on = season(seed, true).live!;
      const off = season(seed, false).live!;
      expect(on.evictionOrder, "the season before the vote is identical").toEqual(off.evictionOrder);
      expect(on.finalTwo).toEqual(off.finalTwo);
      expect(on.jury).toEqual(off.jury);
      const offWhys = juryWhys(off);
      expect(offWhys.length, "the jury voted").toBeGreaterThan(0);
      for (const w of offWhys) expect(termOf(w, "roundtable"), "off: no roundtable part").toEqual([]);
      const onWhys = juryWhys(on);
      for (const w of onWhys) {
        expect(w.by, "the player-juror is never moved by the room").not.toBe(PLAYER);
        const parts = termOf(w, "roundtable");
        // half the shift toward one finalist, the same half away from the other
        if (parts.length === 2) expect(parts[0]! + parts[1]!).toBeCloseTo(0);
        for (const v of parts) expect(Math.abs(v)).toBeLessThanOrEqual(cap() / 2 + 1e-12);
      }
      if (onWhys.some((w) => termOf(w, "roundtable").length > 0)) seen = true;
    }
    expect(seen, "on: at least one juror was moved by the jurors they talk to").toBe(true);
    // sized under a single grievance manner (JURY_WEIGHTS.manner x |MANNER_LEAN.disrespected|): the room sharpens a read, never overrides how the game went
    expect(cap()).toBeLessThan(juryConstants.JURY_WEIGHTS.manner * Math.abs(juryConstants.MANNER_LEAN.disrespected));
  }, 900_000);
});
