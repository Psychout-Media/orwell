import { describe, it, expect } from "vitest";
import { playedGame } from "../support/playedGame";

/**
 * ORW-1326 (TC-6.9): what the narrator is handed for houseguests who are together with the player (the chance to banter): measured over played seasons. Per turn with two or more awake houseguests in
 * earshot, every line of the brief, world block and prompt that names two of them is collected; none may carry a number or a hidden relation word, and the count of lines that state a PUBLIC pair tone
 * (how the two get on, from the engine's relationship read) is recorded. Today the engine hands none: the only relation facts are each houseguest's read toward the PLAYER, so the narrator invents the
 * pair's tone. This test pins the wall (no hidden number or hidden relation word for a pair) and the current absence (flip `PAIR_TONE_ITEMS` to a floor when the slice lands). Roles only.
 */
const SEEDS = [1, 2, 3];
const TURNS = 250;
const HIDDEN_PAIR = /\b(trust|affinity|threat|rival|enemy|nemesis|best friends?|hates?|despises?)\b|\d\.\d{2}/i;
const PAIR_TONE = /\b(get on|get along|friendly with|cool toward|cold toward|tense with|warm with|at odds)\b/i;

describe("what the narrator is handed about two houseguests together (played seasons)", () => {
  it("no hidden number or relation word for a pair; the pair tone items are counted", () => {
    let chances = 0, pairLines = 0, toneItems = 0;
    const samples = new Set<string>();
    for (const seed of SEEDS) {
      const g = playedGame({ seed, user: `banter-facts-1326-${seed}` });
      const s = g.s as any;
      for (let i = 0; i < TURNS; i++) {
        let v: any;
        try { v = g.turn(); } catch { break; }
        if (v.finished) break;
        const wa = s.whereabouts();
        const here = (wa?.present ?? []).filter((x: any) => !x.outOfEarshot);
        if (!wa || here.length < 2 || wa.houseEvent) continue;
        chances++;
        const names: string[] = here.map((h: any) => String(h.name));
        const mp = s.getMomentPrompt({ moment: "social", brief: {} });
        const text = [mp.showBrief?.text ?? "", mp.worldBlock ?? "", mp.systemPrompt].join("\n");
        for (const line of text.split("\n")) {
          if (names.filter((n) => line.includes(n)).length < 2) continue;
          pairLines++;
          expect(line, `seed ${seed} turn ${i}: a line naming two houseguests carries no hidden number or relation word`).not.toMatch(HIDDEN_PAIR);
          if (PAIR_TONE.test(line)) toneItems++;
          if (samples.size < 4) samples.add(line.slice(0, 160));
        }
      }
    }
    console.log(`BANTER chances=${chances} pairLines=${pairLines} pairToneItems=${toneItems}\n${[...samples].join("\n")}`);
    expect(chances, "non-vacuous: turns with two or more houseguests together").toBeGreaterThan(50);
    // the current state: no engine pair tone reaches the narrator. When a public pair-footing item lands, this becomes: every such item matches the engine's public read of the pair.
    expect(toneItems).toBe(0);
  }, 300_000);
});
