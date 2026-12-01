import { describe, it, expect } from "vitest";
import { buildShowBrief, parseSeenState } from "../../src/engine/showBrief";
import { doingNowSection } from "../../src/engine/routineNow";
import type { GameStateView, HouseguestCard } from "../../src/ports/GameSession";

/** ORW-1251 / ORW-1160: the narrator is told what present houseguests are doing, and to voice every exit and entrance this reply. Roles only. */
const id = (i: number) => `npc:${i + 1}`;
const ref = (i: number) => ({ id: id(i), name: `NPC ${"ABCDEFG"[i]}` });
const house = Array.from({ length: 6 }, (_, i) => ({ id: id(i), name: ref(i).name, status: "active" }) as HouseguestCard);
const view = (present: number[]): GameStateView => ({
  started: true, beatSeq: 5, player: { id: "player", name: "The Player" }, house, clockLabel: "10:25am, Day 1",
  whereabouts: { room: "kitchen", present: present.map(ref), nearby: [], turnsHere: 2, companions: present.map((i) => ({ ...ref(i), turnsHere: 2 })), tracked: [] },
} as unknown as GameStateView);
const SECRET = "SECRET-MARKER-XYZ";
const routines = {
  [id(0)]: [
    { slot: "morning", place: "kitchen", action: "cook", company: "alone", strength: 0.8, source: "authored", gist: "hums over a pan of eggs" },
    { slot: "evening", place: "kitchen", action: "read", company: "alone", strength: 0.8, source: "authored", gist: "reads by the window" },
  ],
  [id(1)]: [{ slot: "morning", place: "living-room", action: "stretch", company: "alone", strength: 0.8, source: "authored", gist: "stretches on the rug" }],
  [id(2)]: [{ slot: "morning", place: "kitchen", action: "cook", company: "alone", strength: 0.8, source: "authored", gist: `tidies up ${SECRET}`.slice(0, 5) }],
};
const nm = (i: string) => house.find((h) => h.id === i)?.name ?? "someone";

describe("doingNowSection (ORW-1251)", () => {
  it("names a present houseguest whose routine matches this room and part of day, and not one who does not match", () => {
    const t = doingNowSection(routines as never, [id(0), id(1)], "kitchen", "morning", nm)!;
    expect(t).toContain("NPC A");
    expect(t).toContain("hums over a pan of eggs");
    expect(t).not.toContain("NPC B");
    expect(t).not.toContain("reads by the window");
  });
  it("gives nothing when nobody matches", () => {
    expect(doingNowSection(routines as never, [id(1)], "kitchen", "morning", nm)).toBeUndefined();
  });
  it("carries only the public routine words: no secret field can appear", () => {
    const r = { [id(0)]: [{ slot: "morning", place: "kitchen", action: "cook", company: "alone", strength: 1, source: "authored", gist: "stirs a pot", secret: SECRET, agenda: SECRET }] };
    const t = doingNowSection(r as never, [id(0)], "kitchen", "morning", nm)!;
    expect(t).toContain("stirs a pot");
    expect(t).not.toContain(SECRET);
  });
  it("caps at four lines, shortest first, and stays under the size budget", () => {
    const many = Object.fromEntries([0, 1, 2, 3, 4, 5].map((i) => [id(i), [{ slot: "morning", place: "kitchen", action: "cook", company: "alone", strength: 1, source: "authored", gist: "x".repeat(10 + i * 40) }]]));
    const t = doingNowSection(many as never, [0, 1, 2, 3, 4, 5].map(id), "kitchen", "morning", nm)!;
    expect(t.split("\n").length).toBeLessThanOrEqual(5);
    expect(t.length).toBeLessThanOrEqual(700);
    expect(t).not.toContain("NPC F");
  });
});

describe("buildShowBrief (ORW-1251, ORW-1160)", () => {
  it("places the doing-now text in section 1 when supplied", () => {
    const b = buildShowBrief(view([0]), {}, undefined, undefined, undefined, undefined, () => "RIGHT NOW: NPC A hums.")!;
    expect(b.text.split("\n\n")[1]).toContain("RIGHT NOW: NPC A hums.");
  });
  it("tells the narrator to voice an exit and an arrival in this reply", () => {
    const known = new Set(house.map((h) => h.id));
    const first = buildShowBrief(view([0, 1]), {})!;
    const seen = parseSeenState(first.seen, known);
    const second = buildShowBrief(view([0, 2]), { seen: first.seen })!;
    expect(seen).toBeDefined();
    const changed = second.text.split("\n\n")[2]!;
    expect(changed).toMatch(/Show in this reply, once, in a clause, before anything else happens/i);
    expect(changed).toMatch(/NPC C walked in/);
    expect(changed).toMatch(/NPC B left/);
  });
  it("adds no voice-it instruction when nobody came or went", () => {
    const first = buildShowBrief(view([0]), {})!;
    const second = buildShowBrief(view([0]), { seen: first.seen })!;
    expect(second.text).not.toMatch(/Show in this reply/);
  });
});
