import { describe, it, expect } from "vitest";
import { playedGame } from "../support/playedGame";

/**
 * ORW-1079 / ORW-1503: the flag-off half of the played-season check, split from mentorPuppet1079.test.ts so the two full seasons run in two files (two
 * workers, two shards) instead of one file that took about 6 minutes by itself and set the length of a CI round. Same seed, same assertions.
 */
describe("ORW-1079 in a played season, flag off (the real decision path)", () => {
  type Why = { kind: string; options: Array<{ option: string; role: string; terms?: Array<[string, number]> }> };
  const steerDecided = (log: Why[]): number => log.filter((w) => w.kind === "vote").filter((w) => {
    const term = (role: string) => w.options.find((o) => o.role === role)?.terms?.find(([k]) => k === "steer")?.[1] ?? 0;
    return term("chosen") > 0;
  }).length;

  it("with the flag off nothing is recorded and no vote carries the term", () => {
    const off = playedGame({ seed: 3, user: "mp1079-off", before: (s) => s.setMentorPuppetEnabled(false) });
    off.playToCrown();
    const liveOff = (off.s as unknown as { live: { steering?: unknown; decisionWhy?: Why[] } }).live;
    expect(liveOff.steering).toBeUndefined();
    expect(steerDecided(liveOff.decisionWhy ?? [])).toBe(0);
  }, 900_000);
});
