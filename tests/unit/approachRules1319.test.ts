import { describe, it, expect } from "vitest";
import { readFileSync } from "node:fs";
import { runHangOut, type HangOutProbes } from "../../src/engine/hangOut";
import { SeededRandom } from "../../src/adapters/random/SeededRandom";

/**
 * ORW-1319 (TC-6.2) hard rules, pinned structurally: a houseguest never comes to the player twice in a row without a player message between, and nobody
 * steps in on a private talk. The engine raises an approach in exactly two places, both of which are a player action (a message, or a wait the player
 * asked for), and a wait stops at the FIRST approach. The private-talk gate is behaviour-tested in tests/uat/realPathTalkAlone.test.ts. Roles only.
 */
const SRC = readFileSync(new URL("../../src/adapters/engine/GameSessionAdapter.ts", import.meta.url), "utf8");

function probes(approach: HangOutProbes["approach"]): HangOutProbes {
  return {
    eventDue: () => false, bedtime: () => false, hoursUntilEvent: () => null, advance: () => {},
    pulled: () => null, approach, observed: () => null,
  } as HangOutProbes;
}

describe("never two approaches in a row without a player message (TC-6.2)", () => {
  it("a wait stops at the first approach and asks for no second one", () => {
    let asked = 0;
    const r = runHangOut(probes(() => { asked++; return { npc: "npc:1", desire: "plea" }; }), new SeededRandom(3), { maxBeats: 12 });
    expect(r.stopReason).toBe("npc-approach");
    expect(asked).toBe(1);
  });

  it("the engine raises an approach in exactly two places, the per-message tick and the player's wait, so no background path adds one", () => {
    const calls = SRC.split("\n").filter((l) => /this\.desireApproach\(/.test(l));
    expect(calls, "every call site of desireApproach").toHaveLength(2);
  });

  it("a wait does not raise a second approach on a player turn that already had one, and a real approach marks the turn", () => {
    expect(SRC).toContain("this.approachTurn === this.playerTurnNo) ? this.desireApproach(awakeNpcs())");
    expect(SRC).toContain("this.approachTurn = this.playerTurnNo;");
  });

  it("the per-message tick runs once per player message (it sits in noteMessage, after the turn counter moves)", () => {
    const i = SRC.indexOf("const hit = this.desireApproach(ids);");
    const before = SRC.slice(0, i);
    expect(before.lastIndexOf("this.playerTurnNo++")).toBeGreaterThan(before.lastIndexOf("  noteMessage("));
  });
});

describe("nobody steps in on a private talk, except the one narrow break-in (TC-6.2, amended by ORW-1535)", () => {
  it("while a private talk is held the picker lets through only the plain desire pick, past a bold-and-deadline gate, once per talk: every other reason to come waits", () => {
    const i = SRC.indexOf("private desireApproach(");
    const head = SRC.slice(i, i + 12000);
    expect(head, "a talk already broken into admits nobody, before any ranking").toContain("if (privHold && live.talkHold?.brokeIn === true) return null;");
    expect(head.indexOf("if (privHold && live.talkHold?.brokeIn === true) return null;"), "that gate comes before any ranking").toBeLessThan(head.indexOf("rankApproaches"));
    expect(head).toContain("const priv = live.playedGame === true ? this.talkHoldNow() : null;");
    expect(head).toContain("const privHold = priv?.private ? priv : null;");
    const hold = head.indexOf("const priv = live.playedGame === true ? this.talkHoldNow() : null;");
    expect(hold, "the private-talk hold is read before ranking").toBeLessThan(head.indexOf("rankApproaches"));
    const gate = head.indexOf("const picked = privHold ?");
    expect(gate, "the private-talk gate exists").toBeGreaterThan(0);
    const body = head.slice(gate, gate + 900);
    for (const waits of ["missed", "brings", "byGoal && asking === byGoal", "picked0.npc !== best.npc", "breakInWill("]) expect(body, `the gate refuses ${waits}`).toContain(waits);
  });
});
