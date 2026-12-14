import { describe, it, expect, vi } from "vitest";
const shapeOff = vi.hoisted(() => ({ off: false }));
vi.mock("../../src/engine/weekShape", async (orig) => {
  const real = await orig<typeof import("../../src/engine/weekShape")>();
  return { ...real, weekShapeLine: (v: Parameters<typeof real.weekShapeLine>[0]) => (shapeOff.off ? undefined : real.weekShapeLine(v)) };
});
import { weekShapeLine, weekStage, WEEK_SHAPE_MAX_CHARS } from "../../src/engine/weekShape";
import { buildShowBrief } from "../../src/engine/showBrief";
import type { GameStateView } from "../../src/ports/GameSession";

/**
 * ORW-279 slice 1: the weekly tension curve, one short number-free line in the Show Brief (section 8). Reads only the player-visible view. Roles only.
 */
const ME = "player";
const house = (n: number, status = "active") => Array.from({ length: n }, (_, i) => ({ id: `npc:${i + 1}`, name: `NPC ${i + 1}`, status }));
const view = (next: string, over: Record<string, unknown> = {}): GameStateView => ({
  started: true,
  beatSeq: 1,
  week: 2,
  phase: "week",
  player: { id: ME, name: "The Player" },
  house: house(14),
  daySchedule: { next, due: false, phase: "afternoon", headerPhase: "afternoon" },
  ceremony: { hoh: { id: "npc:1", name: "NPC 1" }, nominees: [{ id: "npc:2", name: "NPC 2" }, { id: "npc:3", name: "NPC 3" }], veto: { holder: null, used: false, players: [] } },
  ...over,
}) as unknown as GameStateView;

const briefOf = (v: GameStateView) => buildShowBrief({ ...v, whereabouts: { room: "living-room", present: [], nearby: [], turnsHere: 0, companions: [], tracked: [] } } as unknown as GameStateView, {});

describe("ORW-279: weekShape", () => {
  it("names one stage per milestone of the cadence", () => {
    const stages = Object.fromEntries(["hoh-competition", "nominations", "veto-draw", "veto-competition", "veto-ceremony", "eviction", "final-eviction", "finale"].map((m) => [m, weekStage(view(m))]));
    expect(stages).toEqual({
      "hoh-competition": "release", "nominations": "building", "veto-draw": "building", "veto-competition": "building",
      "veto-ceremony": "peak", "eviction": "peak", "final-eviction": "peak", "finale": "peak",
    });
    expect(weekStage(view("hoh-competition", { week: 1 }))).toBe("setup");
    expect(weekStage(view("hoh-competition", { daySchedule: { next: "hoh-competition", due: true } }))).toBe("setup");
  });

  it("the same view gives the same bytes", () => {
    const v = view("veto-competition");
    expect(weekShapeLine(v)).toBe(weekShapeLine(structuredClone(v)));
  });

  it("stakes add a clause and never move the stage", () => {
    const base = weekShapeLine(view("veto-ceremony"))!;
    const onBlock = weekShapeLine(view("veto-ceremony", { ceremony: { hoh: { id: "npc:1", name: "x" }, nominees: [{ id: ME, name: "The Player" }], veto: { holder: null, used: false, players: [] } } }))!;
    const hoh = weekShapeLine(view("veto-ceremony", { ceremony: { hoh: { id: ME, name: "The Player" }, nominees: [], veto: { holder: null, used: false, players: [] } } }))!;
    const late = weekShapeLine(view("eviction", { house: house(3) }))!;
    expect(onBlock).toContain("You are on the block.");
    expect(hoh).toContain("You hold the power this week.");
    expect(late).toContain("The end is close.");
    expect(base).not.toMatch(/block|power this week|end is close/);
    for (const l of [base, onBlock, hoh]) expect(l.startsWith("8. THE WEEK'S SHAPE: peak,")).toBe(true);
    // last week's ceremony state is not read at the start of a week
    expect(weekShapeLine(view("hoh-competition", { ceremony: { hoh: { id: ME, name: "x" }, nominees: [{ id: ME, name: "x" }], veto: { holder: null, used: false, players: [] } } }))).not.toMatch(/block|power/);
  });

  it("carries no digit and no percentage, and stays short", () => {
    for (const m of ["hoh-competition", "nominations", "veto-ceremony", "eviction", "finale"]) for (const over of [{}, { house: house(3) }]) {
      const l = weekShapeLine(view(m, over))!;
      expect(l.replace(/^8\./, "")).not.toMatch(/[0-9%]/);
      expect(l.length).toBeLessThanOrEqual(WEEK_SHAPE_MAX_CHARS);
    }
  });

  it("the HOH keeps the cue through the lead-up to nominations, not before the new HOH is crowned", () => {
    const mine = { ...view("x").ceremony, hoh: { id: ME, name: "The Player" } };
    expect(weekShapeLine(view("nominations", { ceremony: mine }))).toContain("You hold the power");
    expect(weekShapeLine(view("hoh-competition", { ceremony: mine }))).not.toContain("You hold the power");
  });

  it("reads only the player-visible view: hidden sentinels on the object never reach the line or the brief", () => {
    const v = view("nominations") as unknown as Record<string, unknown>;
    v["vault"] = { secrets: ["SENTINEL-VAULT"] };
    v["relationships"] = { "npc:1": { trust: 0.987654 } };
    (v["house"] as Array<Record<string, unknown>>)[0]!["hiddenGoal"] = "SENTINEL-GOAL";
    const line = weekShapeLine(v as unknown as GameStateView)!;
    const brief = briefOf(v as unknown as GameStateView)!;
    for (const out of [line, brief.text]) { expect(out).not.toContain("SENTINEL"); expect(out).not.toContain("0.987654"); }
  });

  it("is section 8 of the brief, last, and the other sections are byte-identical with or without it", () => {
    const withShape = briefOf(view("veto-competition"))!;
    shapeOff.off = true; // the same view, with only section 8 switched off
    const without = briefOf(view("veto-competition"))!;
    shapeOff.off = false;
    expect(withShape.sections.slice(0, -1)).toEqual(without.sections);
    expect(withShape.text.startsWith(without.text)).toBe(true);
    expect(withShape.sections[withShape.sections.length - 1]!.id).toBe("shape");
    expect(without.sections.some((s) => s.id === "shape")).toBe(false);
    const shape = weekShapeLine(view("veto-competition"))!;
    expect(withShape.text.endsWith(shape)).toBe(true);
    // the section is one short line; its size is the cost of the whole change
    expect(withShape.sections.at(-1)!.tokens).toBeLessThanOrEqual(45);
    // no schedule, no week, no game: no section
    expect(weekShapeLine({ ...view("veto-competition"), week: 0 } as unknown as GameStateView)).toBeUndefined();
    expect(weekShapeLine({ ...view("veto-competition"), started: false } as unknown as GameStateView)).toBeUndefined();
    expect(weekShapeLine({ ...view("veto-competition"), daySchedule: undefined } as unknown as GameStateView)).toBeUndefined();
  });
});
