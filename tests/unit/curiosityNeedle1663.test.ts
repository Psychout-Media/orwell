import { describe, it, expect } from "vitest";
import { GameSessionRegistry } from "../../src/composition/registry";
import { CURIOSITY_NEEDLES } from "../../src/engine/curiosityNeedle";

/**
 * ORW-1663 (the ORW-509 follow-on): the Day-1 curiosity needle is dealt by the engine and reaches the narrator's prompt through the premiere (a played
 * season, the real adapter), and a confirmed restart carries it so the next season's line differs. Vault-free: generic framing only. Roles only.
 */

const needleOf = (reg: GameSessionRegistry, user: string): string | null => {
  const g = reg.sandboxFor(user).session as unknown as { getGameState(): { curiosityNeedle?: string; started: boolean } };
  return g.getGameState().curiosityNeedle ?? null;
};

describe("ORW-1663 the curiosity needle fires in a played season", () => {
  it("the premiere view carries one generic line, and the narrator's context voices it", () => {
    const reg = new GameSessionRegistry();
    reg.sandboxFor("needle-a").session.createCharacter({ playerName: "The Player", seed: 71 });
    const line = needleOf(reg, "needle-a");
    expect(line).toBeTruthy();
    expect(line!.length).toBeGreaterThan(20);
    const prompt = (reg.sandboxFor("needle-a").session as unknown as { getMomentPrompt(r: object): object }).getMomentPrompt({});
    expect(JSON.stringify(prompt)).toContain(line!);
    expect(JSON.stringify(prompt)).toContain("CURIOSITY NEEDLE");
  });
  it("the same seed deals the same line (nothing stored; a restore deals it again)", () => {
    const a = new GameSessionRegistry(); const b = new GameSessionRegistry();
    a.sandboxFor("n1").session.createCharacter({ playerName: "The Player", seed: 72 });
    b.sandboxFor("n2").session.createCharacter({ playerName: "The Player", seed: 72 });
    expect(needleOf(a, "n1")).toBe(needleOf(b, "n2"));
  });
  it("a confirmed restart deals a different line than the dead season's, whatever the seeds", () => {
    for (const [s1, s2] of [[81, 82], [83, 84], [85, 86], [87, 88]] as const) {
      const reg = new GameSessionRegistry();
      const user = `needle-r-${s1}`;
      reg.sandboxFor(user).session.createCharacter({ playerName: "The Player", seed: s1 });
      const first = needleOf(reg, user);
      reg.sandboxFor(user).session.createCharacter({ playerName: "The Player", seed: s2, confirmRestart: true });
      const second = needleOf(reg, user);
      expect(first && second).toBeTruthy();
      expect(second).not.toBe(first);
    }
  });
  it("the line is generic framing: it names no houseguest of the season", () => {
    const reg = new GameSessionRegistry();
    reg.sandboxFor("needle-v").session.createCharacter({ playerName: "The Player", seed: 73 });
    const line = needleOf(reg, "needle-v")!;
    const roster = (reg.sandboxFor("needle-v").session as unknown as { getGameState(): { house: { name: string }[] } }).getGameState().house.map((h) => h.name);
    for (const n of roster) expect(line).not.toContain(n);
    expect(CURIOSITY_NEEDLES.length).toBeGreaterThan(0);
  });
});
