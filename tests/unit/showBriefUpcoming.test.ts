import { describe, it, expect } from "vitest";
import { buildShowBrief } from "../../src/engine/showBrief";
import type { GameStateView, HouseguestCard } from "../../src/ports/GameSession";

/** ORW-1251 (turn contract step 6, TC-6.7 prompt part): the narrator's facts carry what is coming up next in the day, in house terms. Roles only. */
const house = [0, 1].map((i) => ({ id: `npc:${i + 1}`, name: `NPC ${"AB"[i]}`, status: "active" }) as HouseguestCard);
const SECRET = "SECRET-MARKER-XYZ";
const view = (daySchedule?: Record<string, unknown>): GameStateView => ({
  started: true, beatSeq: 5, player: { id: "player", name: "The Player" }, house, clockLabel: "10:25am, Day 2",
  whereabouts: { room: "kitchen", present: [{ id: "npc:1", name: "NPC A" }], nearby: [], turnsHere: 2, companions: [{ id: "npc:1", name: "NPC A", turnsHere: 2 }], tracked: [] },
  ...(daySchedule ? { daySchedule } : {}),
} as unknown as GameStateView);
const lineOf = (v: GameStateView): string | undefined => buildShowBrief(v, {})!.text.split("\n").find((l) => /^Coming up/i.test(l));

describe("the upcoming-event line in the brief (ORW-1251)", () => {
  it("names a competition due later today in house terms and says production has not announced it", () => {
    const l = lineOf(view({ headerPhase: "afternoon", next: "hoh-competition", phase: "afternoon", due: false, minutesUntil: 240 }))!;
    expect(l).toContain("HOH competition");
    expect(l).toContain("this afternoon");
    expect(l).toMatch(/not announced/i);
  });
  it("says tomorrow when the event is behind tonight", () => {
    const l = lineOf(view({ headerPhase: "evening", next: "nominations", phase: "morning", due: false, tomorrow: true, minutesUntil: 600 }))!;
    expect(l).toContain("nomination ceremony");
    expect(l).toContain("tomorrow morning");
  });
  it("says production has announced it once it is due", () => {
    const l = lineOf(view({ headerPhase: "afternoon", next: "veto-competition", phase: "afternoon", due: true, minutesUntil: 0 }))!;
    expect(l).toContain("Power of Veto competition");
    expect(l).toMatch(/has announced/i);
    expect(l).not.toMatch(/not announced/i);
  });
  it("is one line, and there is none when nothing is scheduled", () => {
    const b = buildShowBrief(view({ headerPhase: "afternoon", next: "hoh-competition", phase: "afternoon", due: false, minutesUntil: 240 }), {})!;
    expect(b.text.split("\n").filter((l) => /^Coming up/i.test(l))).toHaveLength(1);
    expect(lineOf(view())).toBeUndefined();
  });
  it("carries no clock time and no hidden field", () => {
    const l = lineOf(view({ headerPhase: "afternoon", next: "hoh-competition", phase: "afternoon", due: false, minutesUntil: 240, nominees: SECRET, plan: SECRET, targetHour: 15.5 }))!;
    expect(l).not.toContain(SECRET);
    expect(l).not.toMatch(/\d{1,2}:\d{2}|\b\d{1,2}\s?(am|pm)\b|\d+ minutes/i);
  });
});
