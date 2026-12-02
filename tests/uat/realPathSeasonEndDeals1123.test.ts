import { describe, it, expect } from "vitest";
import { playSeason } from "../support/whatFired/player";
import { firstSeedWhere } from "../support/firstSeedWhere";

/**
 * ORW-1123 REAL PATH: a season played to the crown by the scripted talking player (real levers, nothing set by hand). The crown closes every deal still open: none is open
 * after it; a deal whose parties both reached the final two (and that a closing can test: not a conditional pact, not an undelivered information promise) ends KEPT; a deal
 * with a party outside the final two never ends kept. Roles only. The rule itself is pinned in tests/unit/settleAtSeasonEnd1123.test.ts.
 *
 * Seed-independent (Coordinator line-stop 2026-12-02; the ORW-1237 D11 pattern): the old test pinned seeds 2 and 3 and asserted on every finalists' final-two ever made,
 * so a gameplay change that moved the season (a final-two that lapsed weeks before the crown by another path) failed it. Now the seed is scanned (`firstSeedWhere`, hint 2)
 * for a season that reaches the crown with a deal still open, and only the deals the crown closed are judged.
 * HEAVY LANE (tests/uat/**, the `real-path` leg, ORW-414): a full season, several minutes on the runner; it was the slowest per-PR test in the unit shards.
 */
type Closed = { kind: string; status: string; both: boolean };
const UNTESTED = (d: { kind: string; delivered?: boolean }): boolean => d.kind === "conditional" || (d.kind === "information" && !d.delivered);

describe("ORW-1123 REAL PATH: the crown closes every promise still open", () => {
  it("no open deal after the crown; a closed deal between the finalists is kept; one with a party outside the final two is not", async () => {
    const found = await firstSeedWhere(async (seed, sandbox) => {
      let openBefore = new Set<string>();
      let read: { open: number; closed: Closed[] } | undefined;
      const rec = await playSeason({ seed, user: sandbox, maxMessages: 4000, survive: true,
        watch: ({ sess }) => { const s = sess as any; if (!s.live?.finished) openBefore = new Set(s.deals.all.filter((d: any) => d.status === "open").map((d: any) => d.id)); return false; },
        after: ({ sess }) => {
          const s = sess as any;
          const fin = new Set<string>(s.live?.finalTwo ?? []);
          const all = s.deals.all as Array<{ id: string; kind: string; status: string; parties: string[]; delivered?: boolean }>;
          read = {
            open: all.filter((d) => d.status === "open").length,
            closed: all.filter((d) => openBefore.has(d.id)).map((d) => ({ kind: UNTESTED(d) ? "untested" : d.kind, status: d.status, both: d.parties.every((p) => fin.has(p)) })),
          };
        } });
      return rec.finished && read && read.closed.length > 0 ? read : undefined;
    }, { from: 1, to: 12, hint: [2], sandbox: (s) => `wf-1123-${s}`, what: "a played season that reaches the crown with at least one deal still open" });
    const { open, closed } = found.at;
    expect(open, "no deal is still open after the crown").toBe(0);
    for (const d of closed) {
      if (!d.both) expect(d.status, "a deal with a party outside the final two is not kept at the crown").not.toBe("kept");
      else if (d.kind !== "untested") expect(d.status, `a ${d.kind} deal between the two finalists, open at the crown, ends kept`).toBe("kept");
    }
  }, 1_800_000);
});
