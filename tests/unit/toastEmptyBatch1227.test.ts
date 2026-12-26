import { describe, it, expect } from "vitest";
import { GameSessionRegistry } from "../../src/composition/registry";

/**
 * ORW-1227: a toast-stage turn before the game has released ANY speaker (the batch is empty) used to name nobody, so the narrator read "every houseguest speaker the game lists" as the whole circle (a 15-speaker reply
 * on the 2026-12-21 rig run). The frame now says plainly that no toast is released and nobody toasts; once a speaker is released the one-speaker line stands.
 */
let n = 0;
function circle(seed: number) {
  const sb = new GameSessionRegistry().sandboxFor(`t1227-${n++}`);
  sb.session.setPremiereEntrancesEnabled(true);
  sb.session.createCharacter({ playerName: "The Player", seed });
  for (let i = 0; i < 40 && sb.session.premiereIntros()?.entrance?.stage === "entrances"; i++) sb.session.advanceGame();
  return sb;
}
const toastLine = (sb: ReturnType<typeof circle>) => sb.session.getMomentPrompt({ moment: "premiere" }).systemPrompt.split("\n").find((l) => l.includes("THE TOAST (engine truth)")) ?? "";

describe("the toast frame with nothing released", () => {
  for (const seed of [41, 42]) {
    it(`seed ${seed}: an empty batch says no toast is released and names no speaker; a released speaker restores the one-speaker line`, () => {
      const sb = circle(seed);
      const e = sb.session.premiereIntros()?.entrance;
      expect(e?.stage).toBe("toast");
      expect((e?.speakers ?? []).length, "the circle opens with nothing released").toBe(0);
      {
        const line = toastLine(sb);
        expect(line).toMatch(/NO toast has been released this turn/);
        expect(line).toMatch(/No houseguest gives a toast/);
        expect(line).not.toMatch(/Voice EVERY houseguest speaker/);
        expect(line).not.toMatch(/Speakers this batch/);
      }
      sb.session.advanceGame();
      const after = toastLine(sb);
      expect(after).not.toMatch(/NO toast has been released/);
      expect(after).toMatch(/Speakers this batch/);
    });
  }
});

describe("the empty-batch frame is never wordless", () => {
  it("it always tells the narrator what to do next (the first speaker comes from advanceGame; production pacing covers only the entrances)", () => {
    const sb = circle(43);
    expect(sb.session.premiereIntros()?.entrance?.productionPaced).toBeUndefined();
    expect(toastLine(sb)).toMatch(/call advanceGame once to bring the first speaker/);
  });
});
