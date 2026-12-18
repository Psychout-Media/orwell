import { describe, it, expect } from "vitest";
import { playedGame } from "../support/playedGame";
import { PLAYER, type EntityId } from "../../src/domain/ids";
import type { GameSessionAdapter } from "../../src/adapters/engine/GameSessionAdapter";

/** ORW-1702: the HOH-room no-show line. A player who has left the house skipped nothing, and the line names the crown's own week, so two crowns never print the same words. Roles only. */
type Inside = { live: { week: number; evictionOrder: EntityId[]; hohRoom?: { done: string[]; used: string[]; held?: { key: string; hoh: string; field: string; text: string; slighted?: boolean } } }; slightHohNoShow(hoh: EntityId): void; livingIds(): EntityId[] };
const noShows = (g: ReturnType<typeof playedGame>): string[] => (g.sb.engine.events.queryAll() as Array<{ type: string; content: string }>).filter((e) => e.type === "hoh-room" && e.content.includes("did not come up")).map((e) => e.content);

function crown(seed: number) {
  const g = playedGame({ seed });
  g.playUntil(() => (g.s as unknown as Inside).live?.week >= 2, 4000, "week 2");
  const x = g.s as unknown as Inside;
  const hoh = x.livingIds().find((i) => i !== PLAYER)!;
  const hold = (key: string): void => { (x.live.hohRoom ??= { done: [], used: [] }).held = { key, hoh, field: "f", text: "t" }; };
  return { g, x, hoh, hold };
}

describe("ORW-1702 - the HOH-room no-show", () => {
  it("a player still in the house is slighted once, in the crown's own week", () => {
    const { g, x, hoh, hold } = crown(3);
    const before = noShows(g).length;
    hold(`1:${hoh}`);
    x.live.week = 3; // the window closes two weeks after the crown
    x.slightHohNoShow(hoh);
    x.slightHohNoShow(hoh); // once per held crown
    const lines = noShows(g).slice(before);
    expect(lines).toHaveLength(1);
    expect(lines[0]).toContain("(week one)");
    expect(lines[0]).not.toContain("(week three)");
  });

  it("two crowns closing in one week print different lines", () => {
    const { g, x, hoh, hold } = crown(4);
    const before = noShows(g).length;
    x.live.week = 5;
    hold(`3:${hoh}`); x.slightHohNoShow(hoh);
    hold(`4:${hoh}`); x.slightHohNoShow(hoh);
    const lines = noShows(g).slice(before);
    expect(lines).toHaveLength(2);
    expect(new Set(lines).size).toBe(2);
  });

  it("a player who has left the house is slighted never: no line, and the HOH's read of them does not move", () => {
    const { g, x, hoh, hold } = crown(5);
    const rel = (g.s as unknown as { rel: { peek(a: EntityId, b: EntityId): { trust: number; affinity: number } } }).rel;
    x.live.evictionOrder.push(PLAYER);
    const before = noShows(g).length, e0 = { ...rel.peek(hoh, PLAYER) };
    hold(`2:${hoh}`);
    x.slightHohNoShow(hoh);
    expect(noShows(g).length).toBe(before);
    expect({ ...rel.peek(hoh, PLAYER) }).toEqual(e0);
  });
});
