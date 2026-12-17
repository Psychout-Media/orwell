import { describe, it, expect } from "vitest";
import { GameSessionRegistry } from "../../src/composition/registry";
import { GameSessionAdapter } from "../../src/adapters/engine/GameSessionAdapter";
import { PLAYER } from "../../src/domain/ids";
import { markerRows, MEASURE_STEPS, ECHO_ASKS } from "../support/whatFired/player";

/**
 * ORW-1685 (ORW-1664 leftovers, from #4461 and #4472): the what-fired report counts the phrase echo's "who told you that?" walk and the lies told on it. `echo-walk` is the steps the player walked back along
 * an echo chain (each true name lets the named teller be asked next), counted by the measuring player at the ask (`echo-ask`), since a later echo of the same fact starts its chain over; `echo-lie` is the times
 * a cunning holder named someone outside the chain (the engine's echoLies, never shown), read from the engine's own state. Roles only.
 */
type Priv = { presence: Map<string, string>; fakingCunningOf(id: string): number; live: Record<string, unknown> & { playedGame?: boolean; echoChains?: Record<string, string[]>; echoReveal?: Record<string, number>; echoLies?: unknown[] } };
const FACT = "player-fact:confided:e1";
function season(seed: number) {
  const s = new GameSessionRegistry().sandboxFor(`w1685-${seed}-${Math.random()}`).session as GameSessionAdapter;
  s.createCharacter({ playerName: "P", seed });
  const p = s as unknown as Priv;
  p.live.playedGame = true;
  const [echoer, teller, confidant] = s.livingIds().filter((i) => i !== PLAYER) as [string, string, string];
  p.live.echoChains = { [FACT]: [echoer, teller, confidant, PLAYER] }; // the echoer heard it from the teller, the teller from the confidant, the confidant from the player
  p.live.echoReveal = { [FACT]: 1 };
  for (const id of [echoer, teller, confidant]) p.presence.set(id, p.presence.get(PLAYER)!);
  return { s, p, echoer, teller };
}
const nm = (s: GameSessionAdapter, id: string): string => (s as unknown as { nameOf(i: string): string }).nameOf(id);
const askAsTheScript = (s: GameSessionAdapter, id: string) => s.resolvePlayerMove({ text: `${nm(s, id)}, who told you that?`, source: { kind: "ask", who: [id] } });

describe("ORW-1685: the what-fired report counts the echo chain walked and the lies told on it", () => {
  it("the rows read the engine's echo state; no echo, no rows", () => {
    expect(markerRows([], { echoReveal: { a: 1, b: 3 }, echoLies: [{}, {}] }), "the walk is counted at the ask by the measuring player, not from the end state").toEqual({ "echo-lie": 2 });
    expect(markerRows([], {})).toEqual({});
  });

  it("the measuring player has an echo-ask step and a bounded number of asks a season", () => {
    expect(MEASURE_STEPS).toContain("echo-ask");
    expect(ECHO_ASKS).toBeGreaterThan(0);
  });

  it("an honest holder's true name moves the chain one step (what the measuring player counts as echo-walk) and is no lie", () => {
    for (const seed of [1, 2, 3, 4, 5, 6, 7, 8, 9, 10]) {
      const g = season(seed);
      g.p.fakingCunningOf = () => 0;
      askAsTheScript(g.s, g.echoer);
      if ((g.p.live.echoReveal?.[FACT] ?? 1) === 1) continue; // a loyal one would not say: nothing walked
      expect(g.p.live.echoReveal?.[FACT]).toBe(2);
      expect(markerRows([], g.p.live)).toEqual({});
      askAsTheScript(g.s, g.teller); // the named teller can be asked next, as the script does
      expect(markerRows([], g.p.live)["echo-lie"]).toBeUndefined();
      return;
    }
    throw new Error("no seed had the holder name their teller");
  });

  it("a cunning holder's lie is counted as an echo lie and walks nothing", () => {
    let lies = 0;
    for (const seed of [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16, 17, 18, 19, 20]) {
      const g = season(seed);
      g.p.fakingCunningOf = () => 1;
      askAsTheScript(g.s, g.echoer);
      const rows = markerRows([], g.p.live);
      if (rows["echo-lie"]) {
        lies++;
        expect(rows["echo-lie"]).toBe(1);
        expect(g.p.live.echoReveal?.[FACT], "a lie names no one in the chain, so nothing is walked").toBe(1);
      }
    }
    expect(lies, "the lie comes up on some seeds").toBeGreaterThan(0);
  });
});
