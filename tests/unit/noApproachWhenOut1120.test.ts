import { describe, it, expect } from "vitest";
import { playedGame } from "../support/playedGame";
import { PLAYER } from "../../src/domain/ids";

/**
 * ORW-1120, rebuilt on a constructed state (ORW-1401). It lives in tests/unit because the real-path guard (ORW-758) keeps tests/realpath to played state, and this one plants the departure. The old version played a whole 2500-message season to seed 5 to see the player evicted, about 500 s). The claim: while the player is in the house,
 * houseguests do want to approach them; once the player is out (evicted: the spectator's watch) and after the crown, `socialInitiatives` returns no one. A played game is driven to a moment where
 * approaches exist; then the player's departure is planted in the engine's own state (the player in the eviction order; then the season finished) and the same read is repeated, with the control that
 * undoing the plant brings the approaches back, so the zero is the departure's doing and not an empty house. Roles only.
 */
describe("nobody wants to approach a player who has left the house (played)", () => {
  it("approaches while in the house; none while out, none after the crown", () => {
    const g = playedGame({ seed: 5, user: "wf-1120" });
    const s = g.s as any;
    const n = (): number => (s.socialInitiatives() as unknown[]).length;
    g.playUntil(() => n() > 0, 400, "a houseguest wanting to approach the player");
    const inHouse = n();
    expect(inHouse, "positive control: houseguests approach the player while they are in the house").toBeGreaterThan(0);

    const live = s.live as { evictionOrder: string[]; finished?: boolean };
    const order = live.evictionOrder;
    live.evictionOrder = [...order, PLAYER];
    expect(n(), "no approach while the player is out (evicted)").toBe(0);
    live.evictionOrder = order;
    expect(n(), "control: with the player back in the house the same read approaches again").toBe(inHouse);

    live.finished = true;
    expect(n(), "no approach after the crown").toBe(0);
    live.finished = false;
    expect(n(), "control: unfinished again, approaches return").toBe(inHouse);
  }, 300_000);
});
