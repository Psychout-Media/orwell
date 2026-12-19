import { describe, expect, it } from "vitest";
import { recheckAgenda, seedAgenda, type AgendaBoard, type AgendaView } from "../../src/engine/agenda";
import { AGENDA } from "../../src/engine/agendaConstants";
import { foldScene, bondOf, type BondStore } from "../../src/engine/bondRecord";
import { recordClaim, type BeliefStore } from "../../src/engine/beliefStore";
import { believedGrievances, heldGrievances, BELIEF_PULL } from "../../src/engine/beliefDecisions";
import { believedGrievance } from "../../src/engine/beliefDecisions";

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

describe("ORW-1704: a feud founded on a BELIEF cools at revengeLetGo, read from the real belief store", () => {
  // The strength comes from the real writers and readers (recordClaim, believedGrievances, heldGrievances), never a hand-fed number the session cannot produce.
  const store: BeliefStore = {};
  recordClaim(store, { holder: OWNER, kind: "voted-against-me", subject: FOE, object: OWNER, value: true, origin: "told", confidence: 0.95, week: 1 });
  const viewAt = (week: number): AgendaView => view({
    believedGrievances: believedGrievances(store, OWNER, [FOE, OTHER], week),
    heldGrievances: heldGrievances(store, OWNER, [FOE, OTHER], week),
  });
  const strengthAt = (week: number): number => believedGrievance(store, OWNER, FOE, week).strength;
  it("the belief fades under the revenge bar while still above the let-go line, and the revenge goal is held", () => {
    const weeks = [1, 2, 3, 4, 5, 6].filter((w) => strengthAt(w) < BELIEF_PULL.revengeBar && strengthAt(w) >= AGENDA.revengeLetGo);
    expect(weeks.length, "a week the belief is below the bar but still felt").toBeGreaterThan(0);
    let a = recheckAgenda(seedAgenda(view(), board, 7), viewAt(1), board, "week-start", 7);
    expect(revengeOn(a)).toHaveLength(1);
    for (const w of weeks) {
      expect(believedGrievances(store, OWNER, [FOE], w), "the belief is out of the bar-only list").toHaveLength(0);
      a = recheckAgenda(a, viewAt(w), { ...board, week: w }, "night", 7);
      expect(revengeOn(a), `week ${w}: held at ${strengthAt(w).toFixed(2)}`).toHaveLength(1);
    }
  });
  it("it is let go once the belief itself has cooled below revengeLetGo", () => {
    const cold = [8, 10, 12, 16, 20, 30].find((w) => strengthAt(w) < AGENDA.revengeLetGo)!;
    expect(cold).toBeDefined();
    let a = recheckAgenda(seedAgenda(view(), board, 7), viewAt(1), board, "week-start", 7);
    a = recheckAgenda(a, viewAt(cold), { ...board, week: cold }, "night", 7);
    expect(revengeOn(a)).toHaveLength(0);
  });
});
