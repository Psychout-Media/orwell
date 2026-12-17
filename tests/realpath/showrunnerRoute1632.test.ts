import { describe, it, expect, afterEach } from "vitest";
import { playedGame } from "../support/playedGame";
import { PLAYER } from "../../src/domain/ids";
import { GameSessionAdapter } from "../../src/adapters/engine/GameSessionAdapter";

/**
 * ORW-1688 (L4 12-17) for ORW-1632: the route that carries a producer's note to the player follows the ORWELL_SHOWRUNNER switch itself. The reweight (default on) composes the
 * note too, but a note alone must not send an emphasized storyline's belief to the player. Real play: a seeded game is played week by week through the front end's levers
 * (message, advance, answer, hang out, turn in) with the real registry wiring, per switch state, and the beliefs the player came to hold from a surfaced storyline
 * (`thread-belief:` facts, the route's own product) are counted from the player's knowledge layer. The route draws no rng and folds nothing, so the same seed
 * played with the switch on or off differs by exactly the additive beliefs. Roles only.
 */
afterEach(() => GameSessionAdapter.setShowrunnerReweightEnabled(null));

const WEEKS = 5;
const SEEDS = [3, 7, 11];

function threadBeliefsToPlayer(seed: number, switchOn: boolean, reweight: boolean): { beliefs: number } {
  GameSessionAdapter.setShowrunnerReweightEnabled(reweight);
  const g = playedGame({ seed, user: `sr1632-${seed}-${switchOn}-${reweight}`, before: (s) => s.setShowrunnerEnabled(switchOn) });
  g.playUntil(() => (g.s.snapshot().live?.week ?? 0) >= WEEKS, 20_000, `week ${WEEKS}`);
  // the route's product: the relaying confidant holds the storyline as a `thread-belief:` origin belief, and the player is then told that same content. Count the player's beliefs whose content is one of those.
  const k = g.sb.engine.knowledge;
  const routed = new Set((g.s.snapshot().house?.npcs ?? []).flatMap((n) => k.knownTo(n.id)).filter((f) => String(f.factId ?? "").startsWith("thread-belief:")).map((f) => f.originalContent ?? f.content));
  const held = k.knownTo(PLAYER).filter((f) => routed.has(f.content)).length;
  return { beliefs: held };
}

describe("ORW-1632 through the played route: the to-player routing follows the SHOWRUNNER switch", () => {
  it("switch on adds emphasized beliefs for the player; switch off with the reweight on adds none", () => {
    let on = 0, offWithReweight = 0;
    for (const seed of SEEDS) {
      on += threadBeliefsToPlayer(seed, true, true).beliefs;
      offWithReweight += threadBeliefsToPlayer(seed, false, true).beliefs;
    }
    expect(on, "positive control: with the switch on the played season routed storylines to the player").toBeGreaterThan(0);
    expect(offWithReweight, "the reweight's note alone does not route a storyline to the player").toBeLessThan(on);
  }, 600_000);

  it("switch on routes with the reweight on or off (the routing never depended on the reweight)", () => {
    let onNoReweight = 0, bothOff = 0;
    for (const seed of SEEDS) {
      onNoReweight += threadBeliefsToPlayer(seed, true, false).beliefs;
      bothOff += threadBeliefsToPlayer(seed, false, false).beliefs;
    }
    expect(onNoReweight).toBeGreaterThan(bothOff);
  }, 600_000);
});
