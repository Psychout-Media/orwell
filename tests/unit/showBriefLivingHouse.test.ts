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
const pickOf = (rs: Record<string, unknown[]>, part = "morning") => (i: string) => (rs[i] ?? []).find((x) => (x as { slot: string }).slot === part) as never;
const nm = (i: string) => house.find((h) => h.id === i)?.name ?? "someone";

describe("doingNowSection (ORW-1251)", () => {
  it("names a present houseguest whose routine matches this room and part of day, and not one who does not match", () => {
    const t = doingNowSection(pickOf(routines as never), [id(0), id(1)], "kitchen", "morning", nm)!;
    expect(t).toContain("NPC A");
    expect(t).toContain("cook");
    expect(t).not.toContain("NPC B");
    expect(t).not.toContain("reads by the window");
  });
  it("uses only the engine's own pick: a habit the engine says has slipped is never stated (ORW-1251 review)", () => {
    expect(doingNowSection(() => undefined, [id(0)], "kitchen", "morning", nm)).toBeUndefined();
    const two = { [id(0)]: [
      { slot: "morning", place: "kitchen", action: "cook", company: "alone", strength: 0.5, source: "authored" },
      { slot: "morning", place: "kitchen", action: "read", company: "alone", strength: 0.9, source: "authored" },
    ] };
    const t = doingNowSection((i) => two[i]?.[1] as never, [id(0)], "kitchen", "morning", nm)!;
    expect(t).toContain("NPC A: read");
    expect(t).not.toContain("cook");
  });
  it("gives nothing when nobody matches", () => {
    expect(doingNowSection(pickOf(routines as never), [id(1)], "kitchen", "morning", nm)).toBeUndefined();
  });
  it("carries only the public routine words: no secret field can appear", () => {
    const r = { [id(0)]: [{ slot: "morning", place: "kitchen", action: "cook", company: "alone", strength: 1, source: "authored", gist: "stirs a pot", secret: SECRET, agenda: SECRET }] };
    const t = doingNowSection(pickOf(r as never), [id(0)], "kitchen", "morning", nm)!;
    expect(t).toContain("cook");
    expect(t).not.toContain(SECRET);
  });
  it("never emits the model-written gist, which may carry backstory, secret or agenda wording (ORW-1251 review)", () => {
    const r = { [id(0)]: [{ slot: "morning", place: "kitchen", action: "cook", company: "alone", strength: 1, source: "authored", gist: `cooks while plotting to vote out NPC B, secret: ${SECRET}` }] };
    const t = doingNowSection(pickOf(r as never), [id(0)], "kitchen", "morning", nm)!;
    expect(t).not.toContain(SECRET);
    expect(t).not.toMatch(/plotting|vote out|secret/i);
    expect(t).toContain("NPC A: cook");
  });
  it("caps at four lines, shortest first, and stays under the size budget", () => {
    const many = Object.fromEntries([0, 1, 2, 3, 4, 5].map((i) => [id(i), [{ slot: "morning", place: "kitchen", action: "cook", company: "alone", strength: 1, source: "authored", gist: "x".repeat(10 + i * 40) }]]));
    const t = doingNowSection(pickOf(many as never), [0, 1, 2, 3, 4, 5].map(id), "kitchen", "morning", nm)!;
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
  const changedOf = (b: { text: string }) => b.text.split("\n\n")[2]!;
  const voiced = (entries: Array<[string, "in" | "out"]>) => new Map(entries.map(([i, dir]) => [i, { dir }])) as never;
  it("does not announce again an arrival the narrator already voiced and the engine adopted; an unvoiced one still is", () => {
    const first = buildShowBrief(view([0]), {})!;
    const second = buildShowBrief(view([0, 1, 2]), { seen: first.seen }, undefined, undefined, undefined, undefined, undefined, voiced([[id(1), "in"]]))!;
    const c = changedOf(second);
    expect(c).not.toMatch(/NPC B walked in/);
    expect(c).toMatch(/NPC C walked in/);
    const third = buildShowBrief(view([0, 1]), { seen: first.seen }, undefined, undefined, undefined, undefined, undefined, voiced([[id(1), "in"]]))!;
    expect(changedOf(third)).not.toMatch(/Show in this reply/);
  });
  it("does not announce again an exit the narrator already voiced", () => {
    const first = buildShowBrief(view([0, 1, 2]), {})!;
    const second = buildShowBrief(view([0]), { seen: first.seen }, undefined, undefined, undefined, undefined, undefined, voiced([[id(1), "out"]]))!;
    const c = changedOf(second);
    expect(c).not.toMatch(/NPC B left/);
    expect(c).toMatch(/NPC C left/);
  });
  it("does not announce a premiere arrival that has already been voiced", () => {
    const first = buildShowBrief(view([0]), {})!;
    const v = { ...view([0, 1]), premiere: { entrance: { stage: "entrances", voiced: true, justArrived: ref(1) } } } as unknown as GameStateView;
    expect(changedOf(buildShowBrief(v, { seen: first.seen })!)).not.toMatch(/Show in this reply/);
  });
  it("caps the list like the other lists, and says a whole-house move as one line", () => {
    const first = buildShowBrief(view([]), {})!;
    const big = (present: number[]): GameStateView => ({ ...view(present), house: [...house, ...[6, 7, 8, 9, 10, 11].map((i) => ({ id: id(i), name: `NPC ${i}`, status: "active" }) as HouseguestCard)],
      whereabouts: { room: "kitchen", present: present.map((i) => ({ id: id(i), name: `NPC ${i}` })), nearby: [], turnsHere: 2, companions: present.map((i) => ({ id: id(i), name: `NPC ${i}`, turnsHere: 2 })), tracked: [] } } as unknown as GameStateView);
    const some = buildShowBrief(big([0, 1, 2, 3, 4, 5, 6, 7, 8, 9]), { seen: buildShowBrief(big([]), {})!.seen })!;
    const line = changedOf(some).split("\n").find((l) => /Show in this reply/.test(l))!;
    expect(line).toMatch(/and \d+ more/);
    const all = buildShowBrief(view([0, 1, 2, 3, 4, 5]), { seen: first.seen })!;
    expect(first).toBeDefined();
    const l2 = changedOf(all).split("\n").filter((l) => /Show in this reply/.test(l));
    expect(l2).toHaveLength(1);
    expect(l2[0]).toMatch(/everyone|the whole house/i);
    expect(l2[0]).not.toMatch(/NPC A walked in; NPC B/);
  });
  it("says where or how someone left when the engine knows, else that they left the room", () => {
    const first = buildShowBrief(view([0, 1, 2]), {})!;
    const v = { ...view([0]), asleep: [{ id: id(1) }] } as unknown as GameStateView;
    const c = changedOf(buildShowBrief(v, { seen: first.seen })!);
    expect(c).toMatch(/NPC B went to bed/);
    expect(c).toMatch(/NPC C left the room/);
  });
});

describe("buildShowBrief handed-over list (ORW-1160 review)", () => {
  it("returns the names of the exits and entrances it told the narrator to show, and not the ones already shown", () => {
    const first = buildShowBrief(view([0, 1]), {})!;
    const second = buildShowBrief(view([0, 2, 3]), { seen: first.seen }, undefined, undefined, undefined, undefined, undefined, new Map([[id(3), { dir: "in" as const }]]) as never) as unknown as { handedOver?: { left: string[]; arrived: string[] } };
    expect(second.handedOver).toEqual({ left: ["NPC B"], arrived: ["NPC C"] });
  });
});

describe("doingNowSection never carries an agenda (TC-6.1 / ORW-1318, acceptance 1 and 2)", () => {
  it("a 9am living-room routine gives a doing-now line in the 9am living-room block; a goal kind or gist on the same record is never emitted", () => {
    const r = [{ slot: "morning", place: "living-room", action: "yoga", company: "alone", strength: 0.8, source: "authored", gist: "yoga while plotting the downfall of the HOH", goal: "eliminate-rival", agenda: { kind: "target", target: "npc:9" } }];
    const t = doingNowSection(() => r[0] as never, [id(0)], "living-room", "morning", nm)!;
    expect(t).toContain("NPC A: yoga");
    for (const leak of ["plotting", "downfall", "eliminate", "rival", "target", "agenda", "goal", "npc:9"]) expect(t.toLowerCase()).not.toContain(leak);
    expect(t.length).toBeLessThan(600);
  });
});
