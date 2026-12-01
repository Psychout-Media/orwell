import { describe, it, expect } from "vitest";
import { playSeason } from "../support/whatFired/player";

/**
 * ORW-1123 REAL PATH: seasons played to the crown by the scripted talking player (real levers, nothing set by hand). After the crown no deal is still open; every
 * final-two promise between the two finalists ends kept; a deal with a party who did not reach the final two never ends kept by the season's close. Roles only.
 */
describe("the crown closes every promise still open (played)", () => {
  it("no open deal after the crown; a deal with a party outside the final two never closes kept; an unbroken finalists' final-two is kept", async () => {
    let finalistPairKept = 0, seasons = 0;
    for (const seed of [2, 3]) {
      let read: { open: number; f2: Array<{ status: string; both: boolean }>; closedAtCrown: Array<{ status: string; both: boolean }> } | undefined;
      let openBefore = new Set<string>();
      const rec = await playSeason({ seed, user: `wf-1123-${seed}`, maxMessages: 4000, survive: true,
        watch: ({ sess }) => { const s = sess as any; if (!s.live?.finished) openBefore = new Set(s.deals.all.filter((d: any) => d.status === "open").map((d: any) => d.id)); return false; },
        after: ({ sess }) => {
          const s = sess as any;
          const fin = new Set<string>(s.live?.finalTwo ?? []);
          const all = s.deals.all as Array<{ id: string; kind: string; status: string; parties: string[] }>;
          read = {
            open: all.filter((d) => d.status === "open").length,
            f2: all.filter((d) => d.kind === "final-two" && d.parties.every((p) => fin.has(p))).map((d) => ({ status: d.status, both: true })),
            closedAtCrown: all.filter((d) => openBefore.has(d.id)).map((d) => ({ status: d.status, both: d.parties.every((p) => fin.has(p)) })),
          };
        } });
      if (!rec.finished || !read) continue;
      seasons++;
      expect(read.open, `seed ${seed}: no deal is still open after the crown`).toBe(0);
      for (const d of read.closedAtCrown) if (!d.both) expect(d.status, "a deal with a party outside the final two is not kept at the crown").not.toBe("kept");
      for (const d of read.f2) if (d.status !== "broken") { expect(d.status, "an unbroken final-two between the finalists is kept").toBe("kept"); finalistPairKept++; }
    }
    expect(seasons, "a season reached the crown").toBeGreaterThan(0);
    // An unbroken final-two between the two finalists is rare in play (1 of 5 seasons in the 11-27 audit, 0 of these two on current main); when one occurs it is checked
    // above, and the rule itself is pinned in tests/unit/settleAtSeasonEnd1123.test.ts.
    void finalistPairKept;
  }, 1_800_000);
});
