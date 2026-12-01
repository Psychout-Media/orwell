import { describe, it, expect } from "vitest";
import { DealLedger } from "../../src/engine/deals";

/** ORW-1123: settleAtSeasonEnd closes every open deal once: kept when its parties both reached the final two and it was tested; lapsed otherwise. Roles only. */
describe("DealLedger.settleAtSeasonEnd", () => {
  it("keeps the finalists' final-two, lapses the rest, leaves closed deals alone", () => {
    const l = new DealLedger();
    const f2 = l.make(["fa", "fb"], "final-two", "final two together", undefined, 1);
    const other = l.make(["fa", "x"], "final-two", "final two together", undefined, 1);
    const cond = l.make(["fa", "fb"], "conditional", "if one of us is up", undefined, 1);
    const shield = l.make(["fb", "fa"], "target-other", "won't come after you", undefined, 2);
    const done = l.make(["fa", "fb"], "safety", "safe this week", undefined, 1); done.status = "broken";
    const out = l.settleAtSeasonEnd(["fa", "fb"]);
    expect(f2.status).toBe("kept"); expect(shield.status).toBe("kept");
    expect(other.status).toBe("lapsed"); expect(cond.status).toBe("lapsed");
    expect(done.status).toBe("broken");
    expect(out.kept.length + out.lapsed.length).toBe(4);
    expect(l.settleAtSeasonEnd(["fa", "fb"])).toEqual({ kept: [], lapsed: [] }); // once
  });
});
