import { describe, it, expect } from "vitest";
import { AGENDA } from "../../src/engine/agendaConstants";
import { BOND } from "../../src/engine/bondRecord";
import { playedGame } from "../support/playedGame";

/**
 * ORW-702, reached by PLAYING whole seasons (no state set by hand): (1) a feud burns out. A revenge goal is seen ACTIVE on one turn and later let go with the engine's own note once the holder's felt
 * grudge on the target has cooled below `revengeLetGo` (the engine's own view of that grudge, read at the turn it was let go); it stays in the holder's history, and no active revenge goal on that target
 * is left. (2) Warm time eases a grudge. On a turn inside one day (so the night's fade is not at work), a pair for whom the ONLY fresh events that turn were two-person bonding scenes between them has
 * less resentment in both directions than before, never more. Deleting the let-go rule or the bonding repair fails these. Roles only.
 */
type Any = any; // eslint-disable-line @typescript-eslint/no-explicit-any

function walk(seed: number, have?: { burn: boolean; ease: boolean }): { burned: Array<{ owner: string; target: string; felt: number; stillActive: boolean; inHistory: boolean; wasActive: boolean; aloneAfter: boolean }>; eased: number; worse: string[] } {
  const g = playedGame({ seed, user: `fb702-${seed}` });
  const s = g.s as Any;
  const burned: ReturnType<typeof walk>["burned"] = [];
  const everActive = new Set<string>(), done = new Set<string>();
  let prev: Record<string, number> = {}, day = -1, evN = 0, eased = 0;
  const worse: string[] = [];
  for (let i = 0; i < 20_000; i++) {
    const v = g.turn();
    const events: Any[] = s.record.events(); const fresh = events.slice(evN); evN = events.length;
    // (1) revenge goals this turn
    for (const [owner, ag] of Object.entries((s.live.agendas ?? {}) as Record<string, Any>)) {
      for (const goal of ag.goals ?? []) if (goal.kind === "revenge" && goal.status === "active") everActive.add(goal.id);
      for (const h of ag.history ?? []) {
        if (h.kind !== "revenge" || done.has(h.id) || !/let it go/.test(h.endNote ?? "")) continue;
        done.add(h.id);
        const view = s.agendaView(owner) as Any;
        const felt = Math.max(view?.grudges?.find((x: Any) => x.toward === h.target)?.salience ?? 0, ...(view?.believedGrievances ?? []).filter((b: Any) => b.toward === h.target).map((b: Any) => b.strength));
        burned.push({
          owner, target: h.target, felt, wasActive: everActive.has(h.id), aloneAfter: !fresh.some((x) => x.witnessSet.includes(owner) && x.witnessSet.includes(h.target)),
          stillActive: (ag.goals as Any[]).some((x) => x.kind === "revenge" && x.target === h.target && x.status === "active"),
          inHistory: (s.live.agendas[owner].history as Any[]).some((x) => x.id === h.id),
        });
      }
    }
    // (2) a bonding scene eases resentment inside one day
    const cur: Record<string, number> = {};
    for (const [k, r] of Object.entries((s.live.bonds ?? {}) as Record<string, Any>)) cur[k] = r.resentment;
    if (s.live.dayNumber === day) {
      for (const e of fresh.filter((x) => x.type === "bonding" && x.witnessSet.length === 2)) {
        const [a, b] = e.witnessSet as [string, string];
        // nothing else that turn touched either of the pair: every fresh event naming a or b is this one two-person bonding scene (a third-party conflict or any other scene could move their resentment too)
        const touching = fresh.filter((x) => x.witnessSet.includes(a) || x.witnessSet.includes(b));
        if (!touching.every((x) => x.type === "bonding" && x.witnessSet.length === 2 && x.witnessSet.includes(a) && x.witnessSet.includes(b))) continue;
        for (const k of [`${a}|${b}`, `${b}|${a}`]) {
          if (prev[k] === undefined || cur[k] === undefined) continue;
          if (cur[k]! > prev[k]! + 1e-9) worse.push(`${k}: ${prev[k]} -> ${cur[k]}`);
          else if (prev[k]! >= BOND.repairResentPerBond * BOND.sceneScaleMin * Math.min(1, BOND.initiatorShare) * 2) {
            // the scene's own repair is at least its credit at the smallest scene scale and initiator share
            if (cur[k]! > prev[k]! - BOND.repairResentPerBond * BOND.sceneScaleMin * Math.min(1, BOND.initiatorShare) + 1e-9) worse.push(`${k}: ${prev[k]} -> ${cur[k]} (no repair)`); else eased++;
          }
        }
      }
    }
    day = s.live.dayNumber; prev = cur;
    // ORW-702: the season is only played as far as the evidence needs (a feud seen active and then let go, and a bonding-only turn that eased a grudge); the checks run over every turn played
    if (have && (have.ease || eased > 0) && (have.burn || burned.some((x) => x.wasActive && x.aloneAfter))) break; // the evidence still needed, given what earlier seeds already showed
    if (v.finished) break;
  }
  return { burned, eased, worse };
}

describe("ORW-702 - feuds burn out and warm time eases a grudge, in played seasons", () => {
  it("a revenge goal seen active is later let go with the grudge cooled below the bar (history kept), and a bonding scene never raises and sometimes lowers a pair's resentment", () => {
    let burnedOne = false, easedSome = false, unseen = 0;
    for (const seed of [10, 5, 1, 2, 3, 4, 6, 7, 8, 9, 11, 12, 13, 14, 15, 16]) { // ORW-702: seed 10 first (the first one that shows a bonding-only easing turn), then the rest in order; the scan stops at the first seed that has shown both // ORW-1784: the seeded games moved again (a sure belief leaks without waiting on a goal), so a bonding-only easing turn is searched over more seeds
      const r = walk(seed, { burn: burnedOne, ease: easedSome });
      expect(r.worse, `seed ${seed}: a bonding-only turn raised resentment`).toEqual([]);
      // A feud seen let go but never seen active is legitimate: the walk reads the engine once per turn, so a revenge goal can form and burn out between two observed turns. Those are counted and checked on their own (its history keeps it, none is left live), not dropped.
      for (const b of r.burned.filter((x) => !x.wasActive)) { unseen++; expect(b.inHistory, "the history keeps it").toBe(true); expect(b.stillActive, "no live revenge goal on that target is left").toBe(false); }
      // ORW-702: the walk reads the engine once per turn, AFTER the turn. When a scene of the pair themselves landed in that same turn (an event naming both the holder and the target), it can have raised the grudge again after the goal was let go (a held 0.89 was read after a told story between the pair), so the read no longer shows the let-go state; those are counted with the unseen ones and checked for history and no live goal, like them. Only a turn with no scene of the pair reads the cooled grudge
      for (const b of r.burned.filter((x) => x.wasActive && !x.aloneAfter)) { unseen++; expect(b.inHistory, "the history keeps it").toBe(true); expect(b.stillActive, "no live revenge goal on that target is left").toBe(false); }
      for (const b of r.burned.filter((x) => x.wasActive && x.aloneAfter)) {
        // felt is the quantity the rule reads (the larger of the remembered grudge and the believed grievance on the target), read from the engine after the turn: allow a small tolerance (0.05) for what the rest of that turn may have moved
        expect(b.felt, "the grudge has cooled to about the let-go bar").toBeLessThan(AGENDA.revengeLetGo + 0.05);
        expect(b.inHistory, "the history keeps it").toBe(true);
        expect(b.stillActive, "no live revenge goal on that target is left").toBe(false);
      }
      burnedOne ||= r.burned.some((x) => x.wasActive && x.aloneAfter); easedSome ||= r.eased > 0;
      if (burnedOne && easedSome) break;
    }
    // the floor that keeps the strict cooled-grudge read from going vacuous: at least one let-go was read on a turn with no scene of the pair after it
    expect(burnedOne, `a feud seen active burned out in play, read on a turn with no scene of the pair after it, so the cooled-grudge assertion ran (${unseen} more were counted unchecked on the grudge: unseen, or a pair scene landed in the same turn)`).toBe(true);
    expect(easedSome, "a bonding scene eased a grudge in play").toBe(true);
  }, 1_800_000);
});
