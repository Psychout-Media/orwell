import { describe, it, expect } from "vitest";
import { playedGame } from "../support/playedGame";
import { isPrivateTalk } from "../../src/engine/walkIn";

/**
 * ORW-1637: strategic talks of three or more form in play. The planner named one partner for every goal step, so every strategic talk (a recruit, a plant, a frame, a count of votes) was a pair and the
 * strategic walk-in of a group (WALKIN_GROUPS) had nothing to catch. A season is played through the player's levers; the hidden strategic talks on the record are counted by how many houseguests were in
 * them. With ORWELL_STRATEGIC_GROUPS=0 every one is a pair and this test fails. The rate is held to something realistic: groups are a minority of strategic talks. Roles only.
 */
type Ev = { hidden: boolean; witnessSet: string[]; houseLife?: { action: string } };

function sizes(seed: number): number[] {
  const g = playedGame({ seed, user: `orw1637-${seed}` });
  for (let i = 0; i < 300 && !(g.s.snapshot() as unknown as { live: { finished?: boolean } }).live.finished; i++) g.turn();
  const out: number[] = [];
  for (const e of g.sb.engine.events.queryAll() as unknown as Ev[]) {
    const hl = e.houseLife;
    if (!hl || !e.hidden || !isPrivateTalk(hl.action)) continue;
    out.push(new Set(e.witnessSet.filter((x) => x !== "player")).size);
  }
  return out;
}

describe("strategic group talks form in play (ORW-1637)", () => {
  it("a played season holds strategic talks of three or more, and they stay a minority", () => {
    const all = [1, 2, 3].flatMap((s) => sizes(s));
    const groups = all.filter((n) => n >= 3).length;
    expect(all.length, "the season has strategic talks at all").toBeGreaterThan(20);
    expect(groups, "some strategic talks are three or more houseguests").toBeGreaterThan(0);
    expect(groups / all.length, "groups are the exception, not the rule").toBeLessThan(0.4);
  }, 600_000);
});
