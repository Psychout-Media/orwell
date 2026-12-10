import { describe, it, expect } from "vitest";
import { mkdtempSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { FileSaveStore } from "../../src/adapters/engine/FileSaveStore";
import { GameSessionRegistry } from "../../src/composition/registry";
import { PLAYER } from "../../src/domain/ids";
import type { LiveSeasonState } from "../../src/engine/liveSeason";
import type { BeliefClaim } from "../../src/engine/beliefStore";
import { playerToldEvictee } from "../../src/engine/productionHost";
import { renderHostBlock } from "../../src/engine/momentPrompts";

/**
 * ORW-735 (W2-12, turn 646): a houseguest voted out on a played game thanked the player for keeping them, after the player had voted them out and said so to their face.
 * The narrator was handed no fact about it. When the houseguest HOLDS the belief that the player told them they voted against them, the host block now says so.
 * Roles only. The ballots stay sealed: the line is what the player TOLD the evictee, never a ballot.
 */
type Any = Record<string, any>;
const told = (holder: string, object: string, week: number, extra: Partial<BeliefClaim> = {}): BeliefClaim =>
  ({ id: `${holder}|heard-rumor|${PLAYER}|${object}|${week}|voted-against`, holder, kind: "heard-rumor", subject: PLAYER, object, nature: "voted-against", source: PLAYER, value: true, origin: "told", confidence: 0.8, week, ...extra }) as BeliefClaim;

describe("playerToldEvictee (pure)", () => {
  it("is true only for the evictee's own live belief that the player told them they voted against them, this week or the last", () => {
    expect(playerToldEvictee([told("e", "e", 3)], "e", PLAYER, 3)).toBe(true);
    expect(playerToldEvictee([told("e", "e", 2)], "e", PLAYER, 3)).toBe(true);
    const direct = (extra: Partial<BeliefClaim> = {}): BeliefClaim => ({ id: "d", holder: "e", kind: "voted-against-me", subject: PLAYER, source: PLAYER, value: true, origin: "told", confidence: 0.8, week: 3, ...extra }) as BeliefClaim;
    expect(playerToldEvictee([direct()], "e", PLAYER, 3)).toBe(true); // "I voted you out", said straight to them
    expect(playerToldEvictee([direct({ source: "other" })], "e", PLAYER, 3)).toBe(false);
    expect(playerToldEvictee([direct({ subject: "other" })], "e", PLAYER, 3)).toBe(false);
    expect(playerToldEvictee([told("e", "e", 1)], "e", PLAYER, 3)).toBe(false); // too old
    expect(playerToldEvictee([told("e", "x", 3)], "e", PLAYER, 3)).toBe(false); // about someone else's ballot
    expect(playerToldEvictee([told("e", "e", 3, { refuted: true })], "e", PLAYER, 3)).toBe(false);
    expect(playerToldEvictee([told("e", "e", 3, { source: "other" })], "e", PLAYER, 3)).toBe(false); // heard from a third party, not told by the player
    expect(playerToldEvictee([told("e", "e", 3, { nature: "voted-to-keep" })], "e", PLAYER, 3)).toBe(false);
    expect(playerToldEvictee([], "e", PLAYER, 3)).toBe(false);
  });
});

const boot = (seed = 5): Any => {
  const s = new GameSessionRegistry(new FileSaveStore(mkdtempSync(join(tmpdir(), "orwell-735-")))).sandboxFor("u").session as unknown as Any;
  s.createCharacter({ playerName: "Player", seed });
  s.noteMessage({ messageId: "m1" });
  s.scheduleGateBypass = true;
  return s;
};
function toEviction(s: Any): void {
  for (let i = 0; i < 300; i++) {
    const live = s.live as LiveSeasonState;
    if (live.beat === "eviction" && !live.pending && !live.ceremony && !live.eviction) break;
    const p = s.advanceGame().pending;
    if (!p) continue;
    if (p.kind === "comp-round") s.submitDecision({ kind: "comp-round", intent: "compete" });
    else if (p.kind === "comp-intent") s.submitDecision({ kind: "comp-intent", intent: "compete" });
    else if (p.kind === "nominations") s.submitDecision({ kind: "nominations", choice: [p.options[0].id, p.options[1].id] });
    else if (p.kind === "houseguests-choice") s.submitDecision({ kind: "houseguests-choice", pick: p.options[0].id });
    else if (p.kind === "veto-decision") s.submitDecision({ kind: "veto-decision", use: false });
  }
  const live = s.live as LiveSeasonState;
  const others = live.active.filter((h) => h !== PLAYER);
  live.hoh = others[0]!;
  const pool = others.filter((h) => h !== live.hoh);
  live.finalNominees = [pool[0]!, pool[1]!];
  live.nominees = [...live.finalNominees];
  live.preEvictionNightPassed = true;
}
function toEvicteeGoodbye(s: Any): void {
  for (let i = 0; i < 80; i++) {
    const ev = s.getGameState().eviction;
    if (ev?.evictee && (ev.stage === "goodbye" || ev.stage === "exit-interview")) return;
    const p = (s.live as LiveSeasonState).pending as Any | undefined;
    if (p?.kind === "eviction-vote") s.submitDecision({ kind: "eviction-vote", vote: p.nominees[0] });
    else if (p?.kind === "tie-break") s.submitDecision({ kind: "tie-break", vote: p.nominees[0] });
    else if (p?.kind === "goodbye-message") s.submitDecision({ kind: "goodbye-message", vote: "warm" });
    else s.advanceGame();
  }
  throw new Error("no evictee reached the goodbyes");
}

describe("the host block tells the narrator what the player told the evictee (played game)", () => {
  it("names it when the player really told the evictee, and says nothing for the other nominee", () => {
    for (const toldIdx of [0, 1]) {
      const s = boot(5);
      toEviction(s);
      const live = s.live as LiveSeasonState;
      const nominees = live.finalNominees!;
      // the real telling path: the player says "I voted to evict you" to ONE nominee
      const said = s.tellClaim({ speaker: PLAYER, listener: nominees[toldIdx], kind: "voted-against", subject: PLAYER, object: nominees[toldIdx], intent: "inform" });
      expect(said).toBeDefined();
      toEvicteeGoodbye(s);
      const ev = s.getGameState().eviction;
      expect(ev.evictee.id).not.toBe(PLAYER);
      const block = renderHostBlock(s.getGameState()).join("\n");
      if (ev.evictee.id === nominees[toldIdx]) {
        expect(ev.host.playerToldVote).toBe(true);
        expect(block).toMatch(/told .*voted to evict/i);
      } else {
        expect(ev.host.playerToldVote).toBeUndefined();
        expect(block).not.toMatch(/voted to evict/i);
      }
    }
  }, 180_000);
});
