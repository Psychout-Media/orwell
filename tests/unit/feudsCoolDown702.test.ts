import { describe, expect, it } from "vitest";
import { recheckAgenda, seedAgenda, type AgendaBoard, type AgendaView } from "../../src/engine/agenda";
import { AGENDA } from "../../src/engine/agendaConstants";
import { foldScene, bondOf, type BondStore } from "../../src/engine/bondRecord";

/** ORW-702: feuds burn out (a revenge goal is let go once the grudge has cooled) and warm time together eases resentment. Roles only. */
const OWNER = "npc:o", FOE = "npc:a", OTHER = "npc:x";
const board: AgendaBoard = { day: 3, week: 1, inHouse: [OWNER, FOE, OTHER, "player"], evicted: [], juryStarted: false, finalFive: false, nominees: [], weekClosed: false };
const view = (over: Partial<AgendaView> = {}): AgendaView => ({
  owner: OWNER, character: { archetype: "analyst", strategyStyle: "social", secretKinds: [] },
  threats: [FOE, OTHER].map((toward) => ({ toward, threat: 0.3 })), affinity: [FOE, OTHER].map((toward) => ({ toward, affinity: 0.4 })),
  grudges: [], emotional: 0.5, allianceMates: [], secretExposed: false, openQuestions: [], answered: [], powerWins: 0, ...over,
});
const grudge = (salience: number) => view({ grudges: [{ toward: FOE, salience, ref: "betrayed" }] });
const revengeOn = (a: ReturnType<typeof recheckAgenda>) => a.goals.filter((g) => g.kind === "revenge" && g.target === FOE && g.status === "active");

describe("ORW-702: a feud burns out", () => {
  const formed = recheckAgenda(seedAgenda(view(), board, 7), grudge(0.9), board, "week-start", 7);
  it("a revenge goal forms from a strong grudge", () => expect(revengeOn(formed)).toHaveLength(1));
  it("it is held while the grudge is still felt, even below the level it forms at", () => {
    const mid = (AGENDA.revengeGrudge + AGENDA.revengeLetGo) / 2;
    expect(revengeOn(recheckAgenda(formed, grudge(mid), board, "night", 7))).toHaveLength(1);
  });
  it("it is let go once the grudge has cooled, and the history keeps it", () => {
    const cooled = recheckAgenda(formed, grudge(AGENDA.revengeLetGo - 0.05), board, "night", 7);
    expect(revengeOn(cooled)).toHaveLength(0);
    expect(cooled.history.some((g) => g.kind === "revenge" && g.status === "dropped" && g.endNote?.includes("let it go"))).toBe(true);
  });
  it("a believed grievance still holds it", () => {
    const believed = view({ grudges: [{ toward: FOE, salience: 0.1, ref: "betrayed" }], believedGrievances: [{ toward: FOE, strength: 0.7, ref: "voted-against-me" }] });
    expect(revengeOn(recheckAgenda(formed, believed, board, "night", 7))).toHaveLength(1);
  });
  it("it does not flicker: a cooled feud is not re-formed until the grudge is strong again", () => {
    const cooled = recheckAgenda(formed, grudge(AGENDA.revengeLetGo - 0.05), board, "night", 7);
    expect(revengeOn(recheckAgenda(cooled, grudge(0.45), board, "night", 7))).toHaveLength(0);
  });
});

describe("ORW-702: time together eases a grudge", () => {
  it("a bonding scene lowers resentment (not only strain), a conflict raises it, and it never goes below zero", () => {
    const store: BondStore = {};
    foldScene(store, "conflict", ["a", "b"]); foldScene(store, "conflict", ["a", "b"]);
    const hot = bondOf(store, "a", "b").resentment;
    expect(hot).toBeGreaterThan(0.1);
    foldScene(store, "bonding", ["a", "b"]);
    expect(bondOf(store, "a", "b").resentment).toBeLessThan(hot);
    for (let i = 0; i < 40; i++) foldScene(store, "bonding", ["a", "b"]);
    expect(bondOf(store, "a", "b").resentment).toBe(0);
  });
});
