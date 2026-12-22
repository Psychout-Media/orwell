import { describe, it, expect } from "vitest";
import { createHash } from "node:crypto";
import { playedGame } from "../support/playedGame";
import { EARSHOT_ITEM_SEPARATOR, EARSHOT_LINE_PREFIX, EARSHOT_MAX_ITEMS } from "../../src/engine/earshot";

/**
 * ORW-1320 (TC-6.3), reached by PLAYING (no presence, scene or earshot cue written by hand): in a played season, whenever the narrator's real world block carries the "Within earshot" line, it
 * holds at most three items, each a room and a tone word, and never a houseguest's name. The season is played the way the front end plays a world-first turn: the player's message is announced
 * world-first, the world is settled, the moment's prompt is asked for with the snapshot the settle returned, then the engine advances. The seasons are scanned in order (not pinned) until at least
 * one earshot line has been seen. Reading the prompt must not change the played season: a second test plays the same seed with and without the prompt read and compares a digest of the saved state. Roles only.
 */
/* eslint-disable @typescript-eslint/no-explicit-any */
const SEEDS = [1, 2, 3, 4, 5, 6];
const TURNS = 400;
const WANT_LINES = 10;
const escapeRe = (x: string): string => x.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
/** The name as a whole word, case-insensitive. */
const mentions = (text: string, name: string): boolean => new RegExp(`(^|[^\\p{L}\\p{N}])${escapeRe(name)}($|[^\\p{L}\\p{N}])`, "iu").test(text);

describe("what can be heard next door reaches the narrator as up to three nameless items (played)", () => {
  it("every earshot line in a played season is at most three items and names no houseguest", () => {
    let lines = 0, seen = 0;
    const samples: string[] = [];
    for (const seed of SEEDS) {
      let s: any;
      let block = "";
      const g = playedGame({
        seed, user: `earshot-1320-${seed}`, worldFirst: true,
        onMessage: (messageId) => {
          block = "";
          if (s.whereabouts()?.room === undefined) return; // the player is out of the house (evicted): no room, no world block (the engine throws for this state: reported separately)
          const settled = s.settleWorld({ messageId, worldFirst: true });
          block = String(s.getMomentPrompt({ moment: "social", worldFirst: true, snapshotId: settled.snapshotId }).worldBlock ?? "");
          seen++;
        },
      });
      s = g.s;
      for (let i = 0; i < TURNS && lines < WANT_LINES; i++) {
        let v: any;
        try { v = g.turn(); } catch (e) { throw new Error(`seed ${seed} turn ${i}: ${(e as Error).message}`); }
        if (v.finished) break;
        const line = block.split("\n").find((l) => l.startsWith(EARSHOT_LINE_PREFIX));
        if (!line) continue;
        lines++;
        const gs = s.getGameState();
        const names = [...((gs.house ?? []) as Array<{ name: string }>).map((h) => h.name), gs.player?.name].filter((n): n is string => typeof n === "string" && n !== "");
        expect(names.length, "the roster and the player's name were read").toBeGreaterThan(2);
        const afterColon = line.slice(EARSHOT_LINE_PREFIX.length);
        const items = afterColon.trim().replace(/\.$/, "").split(EARSHOT_ITEM_SEPARATOR);
        expect(items.length, `seed ${seed} turn ${i}: at most three items`).toBeLessThanOrEqual(EARSHOT_MAX_ITEMS);
        for (const n of names) expect(mentions(line, n), `seed ${seed} turn ${i}: no name in the earshot line`).toBe(false);
        expect(afterColon, "the items carry no number").not.toMatch(/\d/);
        if (samples.length < 3) samples.push(line);
      }
      if (lines >= WANT_LINES) break;
    }
    expect(seen, "turns were played").toBeGreaterThan(10);
    expect(lines, `the world block carried an earshot line in a played season (${samples.join(" | ")})`).toBeGreaterThan(0);
  }, 600_000);

  it("reading the moment's prompt after the settle does not change the played season (same seed, with and without the read)", () => {
    const TURNS_PLAYED = 60;
    const run = (read: boolean): { digest: string; turns: number; inHouse: boolean } => {
      let s: any;
      const g = playedGame({
        seed: 2, user: "earshot-1320-digest", worldFirst: true,
        onMessage: (messageId) => {
          if (s.whereabouts()?.room === undefined) return;
          const settled = s.settleWorld({ messageId, worldFirst: true });
          if (read) s.getMomentPrompt({ moment: "social", worldFirst: true, snapshotId: settled.snapshotId });
        },
      });
      s = g.s;
      let turns = 0;
      for (; turns < TURNS_PLAYED; turns++) if (g.turn().finished) break;
      return { digest: createHash("sha256").update(JSON.stringify(s.snapshot())).digest("hex"), turns, inHouse: s.getGameState().player?.status !== "evicted" && s.whereabouts()?.room !== undefined };
    };
    const withRead = run(true), without = run(false);
    expect(withRead.turns, "both runs played the same number of turns").toBe(TURNS_PLAYED);
    expect(without.turns).toBe(TURNS_PLAYED);
    expect(withRead.inHouse && without.inHouse, "the player was still in the house at the end of both").toBe(true);
    expect(withRead.digest).toBe(without.digest);
  }, 600_000);
});
