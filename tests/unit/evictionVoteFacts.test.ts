import { describe, it, expect } from "vitest";
import { mkdtempSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { FileSaveStore } from "../../src/adapters/engine/FileSaveStore";
import { GameSessionRegistry } from "../../src/composition/registry";
import { renderGameContext, evictionVoteLines } from "../../src/engine/momentPrompts";
import type { LiveSeasonState } from "../../src/engine/liveSeason";

/**
 * ORW-863 - the narrator is told who casts the eviction vote. A speaker off the block said they had no vote to give; a nominee said "before I vote". A REAL seeded session is played
 * (no state set by hand) to the veto ceremony, and the context the narrator receives must name exactly the HOH and the two nominees as the people with no ballot. Roles only.
 */
type Any = Record<string, any>;
const HOH = { id: "h", name: "Hana" };
const NOMS = [{ id: "i", name: "Ivo" }, { id: "j", name: "Jun" }];
const NAMES = ["Hana", "Ivo", "Jun", "Kai", "Lee"];

/** Play a real seeded session until the structural beat is `target` (and no ceremony or decision is open when `quiet`). */
function playTo(target: string, quiet: boolean) {
  const s = new GameSessionRegistry(new FileSaveStore(mkdtempSync(join(tmpdir(), "orwell-ev-")))).sandboxFor("u").session as unknown as Any;
  s.createCharacter({ playerName: "P", seed: 5 });
  s.noteMessage({ messageId: "m1" });
  s.scheduleGateBypass = true;
  for (let i = 0; i < 400; i++) {
    const live = s.live as LiveSeasonState;
    if (live.beat === target && (!quiet || (!live.pending && !live.ceremony))) break;
    const p = s.advanceGame().pending;
    if (p && p.kind === "comp-round") s.submitDecision({ kind: "comp-round", intent: "compete" });
    else if (p && p.kind === "comp-intent") s.submitDecision({ kind: "comp-intent", intent: "compete" });
    else if (p && p.kind === "nominations") s.submitDecision({ kind: "nominations", choice: [p.options[0].id, p.options[1].id] });
    else if (p && p.kind === "houseguests-choice") s.submitDecision({ kind: "houseguests-choice", pick: p.options[0].id });
    else if (p && p.kind === "veto-decision") s.submitDecision({ kind: "veto-decision", use: false });
    else if (p && p.kind === "replacement") s.submitDecision({ kind: "replacement", replacement: p.options[0].id ?? p.options[0] });
  }
  expect((s.live as LiveSeasonState).beat).toBe(target);
  return s;
}
const voteLines = (ctx: string) => ctx.split("\n").filter((l) => l.includes("Eviction vote (engine truth)"));

describe("the eviction vote line says only what is certain until the block is final (ORW-863)", () => {
  for (const phase of ["nominations", "veto-competition", "veto-draw", "veto-ceremony"]) {
    it(`${phase}: no voter and no nominee is named, the HOH tie-break is said once`, () => {
      const [line] = evictionVoteLines({ hoh: HOH, nominees: NOMS }, phase);
      expect(line).toBeDefined();
      for (const n of NAMES) expect(line).not.toContain(n);
      expect(line!.match(/tie/g)!.length).toBe(1);
      expect(line).not.toMatch(/NO ballot/);
      expect(line).toMatch(/nominees do not vote/);
    });
  }
  it("the player's own position is stated plainly: voter, nominee, Head of Household", () => {
    const at = (id: string) => evictionVoteLines({ hoh: HOH, nominees: NOMS }, "veto-ceremony", id)[0]!;
    expect(at("p")).toMatch(/the player is not on the block as it stands now, and votes unless that changes/);
    expect(at("i")).toMatch(/the player is on the block as it stands now, and a nominee does not vote/);
    expect(at("i")).not.toMatch(/player votes/);
    expect(at("h")).toMatch(/the player is the HOH and votes only to break a tie/);
    expect(at("h")).not.toMatch(/the player included|player votes\b(?! only)/);
    for (const id of ["p", "i", "h"]) expect(at(id)).not.toMatch(/the player included/);
    expect(evictionVoteLines({ hoh: HOH, nominees: NOMS }, "veto-ceremony")[0]).not.toMatch(/As for the player/);
  });
  it("is empty when nobody holds the HOH yet and no one is nominated", () => {
    expect(evictionVoteLines({ hoh: null, nominees: [] }, "hoh-competition")).toEqual([]);
  });
  it("final three and the finale (a jury phase where the house does not vote): absent", () => {
    for (const phase of ["final-eviction", "finale"]) expect(evictionVoteLines({ hoh: HOH, nominees: NOMS }, phase)).toEqual([]);
  });
});

describe("the eviction vote is a fact the narrator is handed (real session)", () => {
  it("veto competition: the certain-only line is present and names nobody", () => {
    const s = playTo("veto-competition", false);
    const v = s.getGameState();
    const lines = voteLines(renderGameContext(v));
    expect(lines.length).toBe(1);
    for (const h of v.house) expect(lines[0]).not.toContain(h.name);
  });
  it("veto ceremony before the decision: certain-only line, no names", () => {
    const s = playTo("veto-ceremony", true);
    const v = s.getGameState();
    expect(v.ceremony.nominees.length).toBe(2);
    const lines = voteLines(renderGameContext(v));
    expect(lines.length).toBe(1);
    for (const h of v.house) expect(lines[0]).not.toContain(h.name);
  });
  it("eviction day: the new line is absent and the existing eviction-day line takes over", () => {
    const s = playTo("eviction", true);
    const ctx = renderGameContext(s.getGameState());
    expect(voteLines(ctx).length).toBe(0);
    expect(ctx).toContain("Eviction vote tonight:");
  });
});
