import { describe, expect, it } from "vitest";
import { UPCOMING_SOON_MINUTES, upcomingLine } from "../../src/engine/showBrief";
import type { GameStateView } from "../../src/ports/GameSession";

// ORW-1349 cases 2 and 3, pinned. The line is stateless: it is stated on EVERY turn the event is scheduled and not yet due, so a turn that
// moves the clock a long way cannot skip it (the narrator heard it on the turn before the jump); only the wording ("soon" or "later") depends on the clock.
type Ds = NonNullable<GameStateView["daySchedule"]>;
const ds = (over: Partial<Ds>): Ds => ({ next: "hoh-competition", phase: "afternoon", due: false, ...over }) as Ds;

describe("ORW-1349: the upcoming line across clock jumps and a missing clock", () => {
  it("with no clock minutes the line never says soon", () => {
    const line = upcomingLine(ds({ minutesUntil: undefined }))!;
    expect(line).toMatch(/^Coming up:/);
    expect(line).not.toMatch(/soon/i);
    expect(line).toMatch(/later this afternoon/);
  });

  it("an event more than an hour off says later; within the hour says soon", () => {
    expect(upcomingLine(ds({ minutesUntil: UPCOMING_SOON_MINUTES + 1 }))).toMatch(/later this afternoon/);
    expect(upcomingLine(ds({ minutesUntil: UPCOMING_SOON_MINUTES }))).toMatch(/this afternoon, soon/);
    expect(upcomingLine(ds({ minutesUntil: 5 }))).toMatch(/this afternoon, soon/);
  });

  it("every not-yet-due turn carries the line, whatever the distance, so a long jump into the due turn cannot skip the lead-in", () => {
    for (const minutesUntil of [600, 240, 120, 61, 60, 30, 1, 0, undefined]) {
      expect(upcomingLine(ds({ minutesUntil })), `minutesUntil=${minutesUntil}`).toMatch(/^Coming up:/);
    }
  });

  it("a due event is stated by the game context's IT IS TIME line, so this line is silent then", () => {
    expect(upcomingLine(ds({ due: true, minutesUntil: 0 }))).toBeUndefined();
  });
});
