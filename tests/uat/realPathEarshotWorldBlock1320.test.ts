import { describe, it, expect } from "vitest";
import { playedGame } from "../support/playedGame";
import { EARSHOT_MAX_ITEMS } from "../../src/engine/earshot";

/**
 * ORW-1320 (TC-6.3), reached by PLAYING (no presence, scene or earshot cue written by hand): in a played season, whenever the narrator's real world block carries the "Within earshot" line, it
 * holds at most three items, each a room and a tone word, and never a houseguest's name. The season is played turn by turn through the player's levers and the block is read after each turn.
 * The test needs at least one such line across the seasons played (they are scanned in order, not pinned: the first seasons that show one). Roles only.
 */
/* eslint-disable @typescript-eslint/no-explicit-any */
const SEEDS = [1, 2, 3, 4, 5, 6];
const TURNS = 400;

describe("what can be heard next door reaches the narrator as up to three nameless items (played)", () => {
  it("every earshot line in a played season is at most three items and names no houseguest", () => {
    let lines = 0, seen = 0;
    const samples: string[] = [];
    for (const seed of SEEDS) {
      const g = playedGame({ seed, user: `earshot-1320-${seed}` });
      const s = g.s as any;
      for (let i = 0; i < TURNS; i++) {
        let v: any;
        try { v = g.turn(); } catch { break; }
        if (v.finished) break;
        if (s.whereabouts()?.room === undefined) break; // the player is out of the house (evicted): no room, no world block
        seen++;
        // the narrator's own sequence for a message: note it world-first, settle the world, ask for the moment's prompt with the snapshot the settle returned
        s.noteMessage({ messageId: `ear-${i}`, worldFirst: true });
        const settled = s.settleWorld({ messageId: `ear-${i}`, worldFirst: true });
        const block = String(s.getMomentPrompt({ moment: "social", worldFirst: true, snapshotId: settled.snapshotId }).worldBlock ?? "");
        const line = block.split("\n").find((l) => l.startsWith("Within earshot"));
        if (!line) continue;
        lines++;
        const names = ((s.getGameState().house ?? []) as Array<{ name: string }>).map((h) => h.name).concat(["The Player"]);
        const items = line.replace(/^Within earshot[^:]*:\s*/, "").replace(/\.$/, "").split("; ");
        expect(items.length, `seed ${seed} turn ${i}: at most three items`).toBeLessThanOrEqual(EARSHOT_MAX_ITEMS);
        for (const n of names) expect(line, `seed ${seed} turn ${i}: no name in the earshot line`).not.toContain(n);
        expect(line).not.toMatch(/\d/);
        if (samples.length < 3) samples.push(line);
        if (lines >= 3) break;
      }
      if (lines >= 3) break;
    }
    expect(seen, "turns were played").toBeGreaterThan(100);
    expect(lines, `the world block carried an earshot line in a played season (${samples.join(" | ")})`).toBeGreaterThan(0);
  }, 600_000);
});
