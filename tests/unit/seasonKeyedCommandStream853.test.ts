import { describe, it, expect } from "vitest";
import { GameSessionRegistry } from "../../src/composition/registry";
import { SeededRandom } from "../../src/adapters/random/SeededRandom";
import { hashSeed } from "../../src/engine/characterFactory";
import type { SessionSnapshot } from "../../src/engine/sessionSnapshot";

/**
 * ORW-853 (Coordinator ruling 2026-12-13): the player-action stream (the command seam's scene folds and next-door overhears) is keyed on
 * the season's seed and the user, `commands:${seed}:${user}`. On main it was keyed on the user alone, so every season one user played
 * rolled the player's actions from the same place whatever the seed. One season still replays identically, and a restart continues it.
 * Roles only.
 */
type Streamy = { rng: { next(): number } };
const draws = (sb: { commands: unknown }, n = 8): number[] => Array.from({ length: n }, () => (sb.commands as Streamy).rng.next());

function season(user: string, seed: number) {
  const reg = new GameSessionRegistry();
  const sb = reg.sandboxFor(user);
  sb.session.createCharacter({ playerName: "The Player", archetype: "floater", seed });
  return { reg, sb };
}

describe("ORW-853: the player-action stream is keyed on the season and the user", () => {
  it("a returning player's next season does not replay the last season's player-action rolls", () => {
    expect(draws(season("returning-player", 101).sb)).not.toEqual(draws(season("returning-player", 202).sb));
  });

  it("the same season (seed and user) replays the identical stream", () => {
    expect(draws(season("replay-player", 303).sb)).toEqual(draws(season("replay-player", 303).sb));
  });

  it("two users on the same seed draw their own streams", () => {
    expect(draws(season("user-a", 404).sb)).not.toEqual(draws(season("user-b", 404).sb));
  });

  it("a cast warm then createCharacter on the same seed keys the stream once (the warm's seed is adopted)", () => {
    const reg = new GameSessionRegistry();
    const sb = reg.sandboxFor("warm-player");
    sb.session.preSeedCast({ seed: 505 });
    sb.session.createCharacter({ playerName: "The Player", archetype: "floater", seed: 505 });
    expect(draws(sb)).toEqual(draws(season("warm-player", 505).sb));
  });

  it("a restart continues the season-keyed stream where the save left it", () => {
    const { reg, sb } = season("restart-player", 606);
    draws(sb, 5);
    const snap = reg.snapshot("restart-player");
    expect(snap.streamPos?.commandsSeason).toBe(true);
    const expected = draws(sb, 6);
    const back = new GameSessionRegistry().restore("restart-player", snap);
    expect(draws(back, 6)).toEqual(expected);
  });

  it("a save from before the change (no marker) resumes on its own per-user stream, unchanged", () => {
    const { reg, sb } = season("old-save-player", 707);
    draws(sb, 4);
    const snap = reg.snapshot("old-save-player");
    const old: SessionSnapshot = { ...snap, streamPos: { commands: snap.streamPos?.commands ?? 0 } };
    const back = new GameSessionRegistry().restore("old-save-player", old);
    const legacy = new SeededRandom(hashSeed("commands:old-save-player"));
    legacy.seekTo(4);
    expect(draws(back, 5)).toEqual(Array.from({ length: 5 }, () => legacy.next()));
  });
});
