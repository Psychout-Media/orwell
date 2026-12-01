import { describe, it, expect } from "vitest";
import { GameSessionRegistry } from "../../src/composition/registry";

/** ORW-1253 - the game never speaks for the player: the rule is stated once, in the positive, and says where the reply stops. */
function started() {
  const sb = new GameSessionRegistry().sandboxFor(`pvr-${Math.random()}`);
  sb.session.createCharacter({ playerName: "The Player", archetype: "floater", seed: 7 });
  sb.session.advanceGame(); sb.session.advanceGame();
  (sb.session as unknown as { live: { playedGame?: boolean } }).live.playedGame = true;
  return sb;
}

describe("ORW-1253 the player's voice rule", () => {
  it("is stated once, in the positive, and names where the reply stops", () => {
    const hc = started().session.getMomentPrompt({}).hardConstraints ?? "";
    expect(hc.match(/PLAYER'S VOICE/g)?.length).toBe(1);
    expect(hc).toMatch(/only what their own message this turn states/i);
    expect(hc).toMatch(/stop where the player would next (?:have to )?speak or choose/i);
    expect(hc).toMatch(/typed action/i);
  });
});
