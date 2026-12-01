import { describe, it, expect } from "vitest";
import { castingStatusOf, emptyIntake, mergeCastingUpdate } from "../../src/engine/castingIntake";
import { renderGameContext, MOMENT_PROMPTS } from "../../src/engine/momentPrompts";
import { GameSessionAdapter } from "../../src/adapters/engine/GameSessionAdapter";

// ORW-1176 (prod 2026-11-28): casting never asked the player's age or look, so the season opened with age 0 and a blank look.
const base = { playerName: "x", backstory: "b", motivation: "m", personaArchetype: "p" };
const ctx = (status: ReturnType<typeof castingStatusOf>) =>
  renderGameContext({ started: false, player: null, house: [], casting: status } as any);

describe("ORW-1176 casting asks the player's age and look", () => {
  it("both are recorded fields, and identityOnFile waits for both (a decline counts as asked)", () => {
    const st = castingStatusOf(mergeCastingUpdate(emptyIntake(), base));
    expect(st.known.playerAge).toBeUndefined();
    expect(st.finalizable).toBe(true);
    expect(st.identityOnFile).toBe(false);
    const age = castingStatusOf(mergeCastingUpdate(emptyIntake(), { ...base, playerAge: "34" }));
    expect(age.identityOnFile).toBe(false);
    const both = castingStatusOf(mergeCastingUpdate(emptyIntake(), { ...base, playerAge: "34", playerAppearance: "unstated" }));
    expect(both.identityOnFile).toBe(true);
  });

  it("the board fact tells the producer to ask before wrapping up", () => {
    const text = ctx(castingStatusOf(mergeCastingUpdate(emptyIntake(), base)));
    expect(text).toContain("ONE THING LEFT");
    expect(text).toContain("age and look");
    expect(text).toContain("Do NOT announce a wrap-up");
    const done = ctx(castingStatusOf(mergeCastingUpdate(emptyIntake(), { ...base, playerAge: "34", playerAppearance: "tall, red hair" })));
    expect(done).toContain("READY TO START");
    expect(done).not.toContain("ONE THING LEFT");
  });

  it("synonym keys land on the fields", () => {
    const i = mergeCastingUpdate(emptyIntake(), { age: "29", look: "short, dark curls" } as any);
    expect(i.playerAge).toBe("29");
    expect(i.playerAppearance).toBe("short, dark curls");
  });

  it("createCharacter seats the player with the stated age and look", () => {
    const s = new GameSessionAdapter();
    s.updateCasting({ ...base, playerAge: "I'm 34", playerAppearance: "broad-shouldered, shaved head, flannel" });
    s.createCharacter({ seed: 11 });
    const c = s.snapshot().house!.player.character;
    expect(c.age).toBe(34);
    expect(c.appearance).toBe("broad-shouldered, shaved head, flannel");
  });

  it("a declined age and look take the seeded producer draw: never 0, never blank, same seed same draw", () => {
    const make = (seed: number) => {
      const s = new GameSessionAdapter();
      s.updateCasting({ ...base, playerAge: "unstated", playerAppearance: "unstated" });
      s.createCharacter({ seed });
      return s.snapshot().house!.player.character;
    };
    const a = make(11);
    expect(a.age).toBeGreaterThanOrEqual(18);
    expect(a.appearance.length).toBeGreaterThan(0);
    expect(make(11).appearance).toBe(a.appearance);
  });

  it("an intake that never asked still leaves the engine's neutral empty player (no invented canon)", () => {
    const s = new GameSessionAdapter();
    s.createCharacter({ playerName: "N", seed: 3 });
    const c = s.snapshot().house!.player.character;
    expect(c.age).toBe(0);
    expect(c.appearance).toBe("");
  });

  it("the interview prompt asks for both and forbids hinting at the rest of the cast", () => {
    const p = MOMENT_PROMPTS["character-creation"]!;
    expect(p).toContain("playerAge");
    expect(p).toContain("playerAppearance");
    expect(p).toContain("Say nothing of the other fifteen");
    expect(p).toContain("never tease that anything is hidden");
    expect(p).toContain("WITH the createCharacter call in the same reply");
  });
});
