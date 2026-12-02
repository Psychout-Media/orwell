import { describe, it, expect } from "vitest";
import { playSeason } from "../support/agendaSeasonDriver";
import type { GameSessionAdapter } from "../../src/adapters/engine/GameSessionAdapter";
import type { DealLedger } from "../../src/engine/deals";

/**
 * ORW-1395 (follow-up to ORW-1123 / #3685): the crown closes every deal still open, judged on a CONSTRUCTED late state so it never depends on what a seeded season happened to leave open.
 * A played season is driven headlessly through the real loop; the moment the finale begins (the two finalists known, the crown still ahead), three deals are opened in the engine's own ledger: a final-two
 * between the two finalists, a final-two between a finalist and a juror, and an untested conditional between the finalists. The season then plays on to the crown through the real
 * advance, and the finale's result settles them. No seed is scanned: any finished season qualifies. Roles only.
 */
type Live = { finale?: { finalists?: [string, string] }; finished?: boolean; jury?: string[]; evictionOrder?: string[]; week: number };

describe("ORW-1395: the crown closes the deals still open, on a constructed late state", () => {
  it("a final-two between the finalists ends kept; one with a juror and an untested conditional lapse; none is open after the crown", () => {
    let s: GameSessionAdapter | undefined;
    let made: { finalists?: ReturnType<DealLedger["make"]>; outside?: ReturnType<DealLedger["make"]>; untested?: ReturnType<DealLedger["make"]> } = {};
    const run = playSeason(1, {
      configure: (x) => { s = x; },
      observe: (live) => {
        const l = live as unknown as Live;
        const fin = l.finale?.finalists; // the finale is under way: the two finalists are known, the crown (which writes live.finalTwo and settles the deals) is still ahead
        if (made.finalists || l.finished || !fin || fin.length !== 2) return;
        const [a, b] = fin;
        const juror = (l.jury ?? []).find((j) => j !== a && j !== b) ?? (l.evictionOrder ?? []).find((j) => j !== a && j !== b);
        if (!juror) return;
        const ledger = (s as unknown as { deals: DealLedger }).deals;
        made = {
          finalists: ledger.make([a, b], "final-two", "final two together", undefined, l.week),
          outside: ledger.make([a, juror], "final-two", "final two together", undefined, l.week),
          untested: ledger.make([a, b], "conditional", "if one of us is up", undefined, l.week),
        };
      },
    });
    expect(run.finished, "the season reached the crown").toBe(true);
    expect(made.finalists, "the deals were opened after the final two were set and before the crown").toBeDefined();
    expect(made.finalists!.status, "a final-two between the two finalists ends kept").toBe("kept");
    expect(made.outside!.status, "a final-two with a juror lapses").toBe("lapsed");
    expect(made.untested!.status, "an untested conditional lapses").toBe("lapsed");
    const all = (s as unknown as { deals: { all: Array<{ status: string }> } }).deals.all;
    expect(all.filter((d) => d.status === "open"), "no deal is still open after the crown").toEqual([]);
  }, 120_000);
});
