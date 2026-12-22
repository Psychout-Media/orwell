import { describe, it, expect } from "vitest";
import { playedGame } from "../support/playedGame";

/**
 * ORW-1320 through the real path: nothing is arranged. A played game (real sandbox, the real Orchestrator tick between turns) is played from the first turn; the world block the narrator is handed
 * after each turn's own settle is read. Whenever the house's own off-screen tick put two houseguests together next door, the block carries one nameless "Within earshot" item
 * (a room and a tone word, nothing else). The hand test (worldBlockEarshot1320) feeds the cues in by hand, so it cannot tell whether the orchestrator's tick feeds them at all. Roles only.
 */
type Any = any; // eslint-disable-line @typescript-eslint/no-explicit-any
const HIDDEN = /\b(trust|affinity|threat|secret|vault|plan|scheme|alliance)\b|\d/i;

describe("ORW-1320 - what is heard next door reaches the narrator from a played game", () => {
  it("the real tick yields earshot items in play; each is a nameless room-and-tone word, at most three, and carries nothing hidden", () => {
    let items = 0;
    for (const seed of [1, 4, 5, 7]) {
      const g = playedGame({ seed, user: `rp1320-${seed}` });
      const s = g.s as Any;
      for (let i = 0; i < 8; i++) {
        const v = g.turn();
        if (v.finished) break;
        const msg = `rp1320-${seed}-${i}`;
        s.noteMessage({ messageId: msg, worldFirst: true });
        const settled = s.settleWorld({ messageId: msg, worldFirst: true });
        const p = s.getMomentPrompt({ moment: "social", worldFirst: true, snapshotId: settled.snapshotId });
        const line = String(p.worldBlock ?? "").split("\n").find((l: string) => l.startsWith("Within earshot"));
        if (!line) continue;
        const body = line.replace(/^Within earshot \(noticeable, not required\): /, "").replace(/\.$/, "");
        const parts = body.split("; ");
        expect(parts.length, line).toBeLessThanOrEqual(3);
        for (const part of parts) {
          items++;
          expect(part, line).toMatch(/^(raised voices|easy talk and the odd laugh) from /);
          expect(part, "no hidden word or number rides along").not.toMatch(HIDDEN);
          for (const h of s.getGameState().house as Array<{ name: string }>) expect(part, "a voice the player cannot place is never named").not.toContain(h.name);
        }
        expect(new Set(parts.map((x) => x.split(" from ")[1])).size, "one item per room").toBe(parts.length);
      }
    }
    expect(items, "non-vacuous: the real tick put the house's talk within earshot").toBeGreaterThan(0);
  }, 110_000);
});
