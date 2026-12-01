import { describe, it, expect } from "vitest";
import { GameSessionAdapter } from "../../src/adapters/engine/GameSessionAdapter";
import { renderGameContext, MOMENT_PROMPTS } from "../../src/engine/momentPrompts";
import { buildShowBrief } from "../../src/engine/showBrief";
import type { GameStateView } from "../../src/ports/GameSession";

/**
 * ORW-1236: the narrator described night while the engine said evening. The part of the day was stated three times (the brief's NOW block, the GAME CONTEXT, a tail directive) and never as
 * light the narrator could play. Now: ONE statement, near the scene facts, with the light; no other block states or implies another part of the day. Roles only.
 */
const base = () => new GameSessionAdapter().createCharacter({ playerName: "The Player", seed: 11 });
const withBand = (band: string): GameStateView => ({ ...base(), clockLabel: undefined, clockBand: band } as GameStateView);
const statements = (txt: string) => txt.split("\n").filter((l) => /^- Part of the day:/.test(l));

describe("the part of the day is stated once, with its light", () => {
  it("evening: exactly one statement, it carries playable evening light and refuses night", () => {
    const ctx = renderGameContext(withBand("evening, Day 1"));
    const st = statements(ctx);
    expect(st).toHaveLength(1);
    expect(st[0]).toMatch(/evening, Day 1 \(engine truth\)/);
    expect(st[0]).toMatch(/lamps/i);
    expect(st[0]).toMatch(/NOT night/);
    expect(ctx).not.toMatch(/THE PART OF THE DAY IS/);
  });

  it("night: the statement says night with full dark", () => {
    const st = statements(renderGameContext(withBand("night, Day 1")));
    expect(st).toHaveLength(1);
    expect(st[0]).toMatch(/night, Day 1 \(engine truth\)/);
    expect(st[0]).toMatch(/Full dark/);
    expect(st[0]).not.toMatch(/NOT night/);
  });

  it.each([
    ["late night, Day 1", /not yet dawn/],
    ["night, Day 1", /not yet the dead of late night/],
    ["evening, Day 1", /NOT night/],
    ["afternoon, Day 1", /not yet evening/],
    ["midday, Day 1", /not morning any more/],
    ["morning, Day 1", /not yet the high bright noon/],
  ])("%s: the one statement also says what the band is not", (band, re) => {
    const st = statements(renderGameContext(withBand(band)));
    expect(st).toHaveLength(1);
    expect(st[0]).toMatch(re);
  });

  it("the show brief does not state the part of the day a second time (not at the top, not on a change)", () => {
    const v = (band: string) => ({ started: true, beatSeq: 5, player: { id: "player", name: "The Player" }, house: [], clockBand: band, whereabouts: { room: "living-room", present: [], nearby: [], turnsHere: 1, companions: [], tracked: [] } }) as unknown as GameStateView;
    const first = buildShowBrief(v("evening, Day 1"))!;
    expect(first.text).toContain("1. NOW");
    expect(first.text).not.toMatch(/evening/i);
    const moved = buildShowBrief(v("night, Day 1"), { seen: first.seen })!;
    expect(moved.text).not.toMatch(/night, Day 1/);
  });

  it("the premiere moment text does not call its evening the first night", () => {
    expect(MOMENT_PROMPTS.premiere).not.toMatch(/first night/i);
  });
});
