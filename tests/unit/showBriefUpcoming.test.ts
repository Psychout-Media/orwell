import { describe, it, expect } from "vitest";
import { buildShowBrief } from "../../src/engine/showBrief";
import { renderGameContext } from "../../src/engine/momentPrompts";
import type { GameStateView, HouseguestCard } from "../../src/ports/GameSession";

/** ORW-1251 (turn contract step 6, TC-6.7 prompt part): the narrator's facts carry what is coming up next in the day, in house terms. Roles only. */
const house = [0, 1].map((i) => ({ id: `npc:${i + 1}`, name: `NPC ${"AB"[i]}`, status: "active" }) as HouseguestCard);
const SECRET = "SECRET-MARKER-XYZ";
const view = (daySchedule?: Record<string, unknown>): GameStateView => ({
  started: true, beatSeq: 5, phase: "hoh-competition", player: { id: "player", name: "The Player" }, house, clockLabel: "10:25am, Day 2",
  whereabouts: { room: "kitchen", present: [{ id: "npc:1", name: "NPC A" }], nearby: [], turnsHere: 2, companions: [{ id: "npc:1", name: "NPC A", turnsHere: 2 }], tracked: [] },
  ...(daySchedule ? { daySchedule } : {}),
} as unknown as GameStateView);
const lineOf = (v: GameStateView): string | undefined => buildShowBrief(v, {})!.text.split("\n").find((l) => /^Coming up/i.test(l));

describe("the upcoming-event line in the brief (ORW-1251)", () => {
  it("names a competition that is due soon in house terms and says production has not announced it", () => {
    const l = lineOf(view({ headerPhase: "afternoon", next: "hoh-competition", phase: "afternoon", due: false, minutesUntil: 30 }))!;
    expect(l).toContain("HOH competition");
    expect(l).toContain("this afternoon");
    expect(l).toMatch(/not announced/i);
  });
  it("says tomorrow when the event is behind tonight", () => {
    const l = lineOf(view({ headerPhase: "evening", next: "nominations", phase: "morning", due: false, tomorrow: true, minutesUntil: 600 }))!;
    expect(l).toContain("nomination ceremony");
    expect(l).toContain("tomorrow morning");
  });
  it("is said at every distance while the event is not yet due (only the wording changes), and silent once it is due (the game context announces it then)", () => {
    for (const m of [240, 90, 30]) expect(lineOf(view({ headerPhase: "morning", next: "hoh-competition", phase: "afternoon", due: false, minutesUntil: m }))).toContain("HOH competition");
    expect(lineOf(view({ headerPhase: "morning", next: "hoh-competition", phase: "afternoon", due: false, minutesUntil: 240 }))).toContain("later this afternoon");
    expect(lineOf(view({ headerPhase: "afternoon", next: "veto-competition", phase: "afternoon", due: true, minutesUntil: 0 }))).toBeUndefined();
  });
  it("the built prompt holds exactly one statement of the upcoming event: the brief while it is soon, the game context once it is due, never both", () => {
    const base = { headerPhase: "afternoon", next: "hoh-competition", phase: "afternoon" };
    const count = (ds: Record<string, unknown>) => {
      const v = { ...view(ds), moment: "free" } as unknown as GameStateView;
      const text = buildShowBrief(v, {})!.text + "\n" + renderGameContext(v);
      return text.split("\n").filter((l) => /HOH competition/.test(l) && /Coming up|COMING UP|IT IS TIME|HAS ALREADY BEEN CALLED/i.test(l)).length;
    };
    expect(count({ ...base, due: false, minutesUntil: 30 })).toBe(1);
    expect(count({ ...base, due: false, tomorrow: true, minutesUntil: 700 })).toBe(1);
    expect(count({ ...base, due: true, minutesUntil: 0 })).toBe(1);
  });
  it("is one line, and there is none when nothing is scheduled", () => {
    const b = buildShowBrief(view({ headerPhase: "afternoon", next: "hoh-competition", phase: "afternoon", due: false, minutesUntil: 30 }), {})!;
    expect(b.text.split("\n").filter((l) => /^Coming up/i.test(l))).toHaveLength(1);
    expect(lineOf(view())).toBeUndefined();
  });
  it("carries no clock time and no hidden field", () => {
    const l = lineOf(view({ headerPhase: "afternoon", next: "hoh-competition", phase: "afternoon", due: false, minutesUntil: 30, nominees: SECRET, plan: SECRET, targetHour: 15.5 }))!;
    expect(l).not.toContain(SECRET);
    expect(l).not.toMatch(/\d{1,2}:\d{2}|\b\d{1,2}\s?(am|pm)\b|\d+ minutes/i);
  });
});
