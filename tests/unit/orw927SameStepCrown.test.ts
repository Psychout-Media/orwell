import { describe, it, expect } from "vitest";
import { mkdtempSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { FileSaveStore } from "../../src/adapters/engine/FileSaveStore";
import { GameSessionRegistry } from "../../src/composition/registry";
import { renderGameContext } from "../../src/engine/momentPrompts";

/**
 * ORW-927 - a comp-round approach press that CROWNS the competition in the same step. #3226 told the exits such a press resolves, but only while a competition was still live; a press that ran the last
 * rounds and crowned left no live competition, so the drops went untold. Drives a REAL seeded session through the real `submitDecision` path to a comp-round card, narrows that one veto field to
 * three players (a full field never crowns inside one press, so the field is the only thing arranged; the press, the chained advance, the crown and the framing are the engine's own),
 * and reads the view + context the narrator gets on the next message. Roles only.
 */
type Any = Record<string, any>;
const boot = (): Any => {
  const s = new GameSessionRegistry(new FileSaveStore(mkdtempSync(join(tmpdir(), "orwell-927c-")))).sandboxFor("u").session as unknown as Any;
  s.createCharacter({ playerName: "P", seed: 5 });
  s.noteMessage({ messageId: "m1" });
  s.scheduleGateBypass = true;
  return s;
};

/** Play the real loop to the veto competition's approach card (the competition is created by the press itself). */
function toVetoApproachCard(s: Any): boolean {
  for (let i = 0; i < 300; i++) {
    const p = s.advanceGame().pending;
    if (p && p.kind === "comp-round" && s.live.beat === "veto-competition" && !s.live.competition) return true;
    if (p && p.kind === "comp-round") s.submitDecision({ kind: "comp-round", intent: "compete" });
    else if (p && p.kind === "comp-intent") s.submitDecision({ kind: "comp-intent", intent: "compete" });
    else if (p && p.kind === "nominations") s.submitDecision({ kind: "nominations", choice: [p.options[0].id, p.options[1].id] });
    else if (p && p.kind === "houseguests-choice") s.submitDecision({ kind: "houseguests-choice", choice: p.options[0].id });
  }
  return false;
}

/** The veto field is arranged to three (the HOH and the two nominees); the press, the chained advance, the crown and the framing are the engine's own. */
function crownedInOnePress(): { s: Any; field: string[] } {
  const s = boot();
  expect(toVetoApproachCard(s), "the veto approach card was reached").toBe(true);
  const field = (s.live.vetoField as string[]).slice(0, 3);
  s.live.vetoField = [...field];
  s.submitDecision({ kind: "comp-round", intent: "compete" });
  return { s, field };
}

describe("a press that crowns the competition in the same step", () => {
  it("the game really did crown in that one press (the precondition)", () => {
    const { s } = crownedInOnePress();
    expect(s.live.competition, "the competition is gone: crowned in the press").toBeUndefined();
  });

  it("the next message is told every exit the press ran, plus the winner, once", () => {
    const { s, field } = crownedInOnePress();
    const winner = s.live.compSilentCrown.winner as string;
    const dropped = field.filter((id) => id !== winner);
    expect([...s.live.compSilentOut].sort()).toEqual([...dropped].sort());
    s.noteMessage({ messageId: "m2" });
    const f = s.getGameState().ceremony.competition;
    expect(f, "the floor survives the crown").toBeDefined();
    expect(f.justOut.map((x: Any) => x.id).sort()).toEqual([...dropped].sort());
    expect(f.stillIn.map((x: Any) => x.id)).toEqual([winner]);
    const ctx = renderGameContext(s.getGameState());
    for (const d of dropped) expect(ctx).toContain(s.nameOf(d));
    expect(ctx).toMatch(/NOT YET TOLD/);
    expect(ctx).toMatch(/DECIDED: .* is the last one standing/);
    // told on exactly one message: the one after that no longer carries it
    s.noteMessage({ messageId: "m3" });
    expect(s.getGameState().ceremony.competition, "told once, then cleared").toBeUndefined();
  });

  it("is Vault-free: only public ids and names cross", () => {
    const { s } = crownedInOnePress();
    s.noteMessage({ messageId: "m2" });
    const f = s.getGameState().ceremony.competition;
    expect(Object.keys(f).sort()).toEqual(["justOut", "out", "stillIn"]);
    const keys = new Set<string>();
    const walk = (v: unknown): void => { if (Array.isArray(v)) v.forEach(walk); else if (v && typeof v === "object") for (const [k, x] of Object.entries(v)) { keys.add(k); walk(x); } };
    walk(f);
    expect([...keys].sort(), "every nested key is a public id or name").toEqual(["id", "justOut", "name", "out", "stillIn"]);
  });

  it("a hidden decision-cue reply that tells the crown marks it told: the player's next message is not handed the same exits and winner again", () => {
    const { s } = crownedInOnePress();
    expect(s.live.compSilentCrown, "the crown record exists before the reply").toBeDefined();
    s.markCompetitionVoiced(); // the end of the reply the hidden cue produced (no noteMessage ran for it)
    s.noteMessage({ messageId: "m2" });
    expect(s.getGameState().ceremony.competition, "nothing is owed to the next player message").toBeUndefined();
    expect(s.live.compSilentOut).toBeUndefined();
    expect(s.live.compSilentCrown).toBeUndefined();
  });

  it("exits an earlier reply already voiced are carried on the crown so they stay marked ALREADY VOICED", () => {
    const { s } = crownedInOnePress();
    const crown = s.live.compSilentCrown;
    expect(Array.isArray(crown.told ?? [])).toBe(true);
    for (const id of crown.told ?? []) expect(s.live.compSilentOut).not.toContain(id);
  });
});
