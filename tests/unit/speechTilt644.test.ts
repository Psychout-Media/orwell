import { describe, it, expect } from "vitest";
import { GameSessionRegistry } from "../../src/composition/registry";
import { PLAYER } from "../../src/domain/ids";
import { DECISION } from "../../src/engine/decisionConstants";
import { CAMPAIGN } from "../../src/engine/campaigns";
import { voteChoice, VOTE_TERM_NAMES, type SeasonCtx } from "../../src/engine/liveSeason";

/**
 * ORW-644 (Ryne 2026-11-17): a nominee's plea leans an UNDECIDED voter a little toward keeping them; a campaign stays the main lever. Pure vote seam + the live adapter's tilt. Roles only.
 */
const stubCtx = (threat: Record<string, number>, hook?: SeasonCtx["speechTiltFor"]): SeasonCtx => ({
  player: PLAYER,
  statsOf: () => ({ physical: 0.5, mental: 0.5, social: 0.5 }),
  rel: { edge: (_h: string, o: string) => ({ trust: 0.3, affinity: 0.3, threat: threat[o] ?? 0.3 }), bondStrength: () => 0.3 },
  ...(hook ? { speechTiltFor: hook } : {}),
} as unknown as SeasonCtx);

describe("ORW-644: the speech lean at the vote", () => {
  it("is a named term, before the steer term", () => {
    expect(VOTE_TERM_NAMES.indexOf("speech")).toBe(VOTE_TERM_NAMES.indexOf("endgame") + 1);
    expect(VOTE_TERM_NAMES.at(-1)).toBe("steer");
  });
  it("an undecided voter (even scores) is leaned toward keeping the nominee who pleaded better; no hook is byte-identical", () => {
    const fn: [string, string] = ["nom-a", "nom-b"];
    const plain = voteChoice("voter", fn, stubCtx({}), []);
    expect(plain).toBe("nom-a"); // an exact tie evicts the first
    const lean = (n: string) => (n === "nom-a" ? -0.02 : 0);
    expect(voteChoice("voter", fn, stubCtx({}, lean), [])).toBe("nom-b"); // the plea of nom-a kept them
    expect(voteChoice("voter", fn, stubCtx({}, () => 0), [])).toBe(plain);
  });
  it("a voter who has made up their mind (a real gap) is not moved by a speech", () => {
    const fn: [string, string] = ["nom-a", "nom-b"];
    const gap = DECISION.vote.speechSwing + 0.2;
    const decided = voteChoice("voter", fn, stubCtx({ "nom-a": 0.3 + gap }), []);
    expect(decided).toBe("nom-a"); // the bigger threat goes
    expect(voteChoice("voter", fn, stubCtx({ "nom-a": 0.3 + gap }, (n) => (n === "nom-a" ? -5 : 0)), [])).toBe("nom-a");
  });
  it("the lean is small: well under a campaign's own push", () => {
    expect(DECISION.vote.speechBase).toBeLessThan(CAMPAIGN.base / 2);
  });
});

describe("ORW-644: the live adapter's lean", () => {
  const seam = (seed: number) => {
    const sb = new GameSessionRegistry().sandboxFor(`speech-${seed}`);
    sb.session.createCharacter({ playerName: "The Player", archetype: "floater", seed });
    sb.session.advanceGame(); sb.session.advanceGame();
    return sb.session as unknown as { live: { active: string[] }; speechTiltOf(n: string, v: string): number; setSpeechTiltEnabled(on: boolean): void };
  };
  it("is never positive, never past speechBase, and zero for a nominee toward themself", () => {
    const g = seam(644);
    const [n, v] = g.live.active.filter((i) => i !== PLAYER) as [string, string];
    const t = g.speechTiltOf(n, v);
    expect(t).toBeLessThanOrEqual(0);
    expect(t).toBeGreaterThanOrEqual(-DECISION.vote.speechBase);
    expect(g.speechTiltOf(n, n)).toBe(0);
  });
});
