import { describe, it, expect } from "vitest";
import { keepCredit } from "../../src/engine/voteTalk";
import { PLAYER } from "../../src/domain/ids";
import { playUntil, type Stop } from "../realpath/playedSeason";
import { firstSeedWhere } from "../support/firstSeedWhere";
import { watchVoteTalk, beliefOf, type Talk } from "../realpath/voteTalkPlay";

/**
 * ORW-594 (Fable T2-13) + ORW-613: vote talk steers, a vote lie can be caught by the public count, and the player hears how people voted - in a PLAYED season (ORW-810: before,
 * the vote record, the bonds and the tellings were all set by hand). Each test stops at the first vote talk that shows what it needs, in the first seed that gets there
 * (ORW-880: scanned in a fixed order, the hints first):
 *  - from seed 3: the first eviction's vote talk (week 2) tells the player, and credits a believed keep;
 *  - the unanimous-count catch is a direct unit test now (ORW-1198, tests/unit/voteTalkUnanimousCount.test.ts).
 * The pure checks stay in tests/unit/voteTalkSteers.test.ts, with the two catches play has not reached (a catch BY COUNTING with keep votes left, and a keep claim told after the
 * count is public): forty seasons played to the crown (seeds 1-40 in the sandboxes wf-<seed>; ORW-829, 2026-11-24) never produced either, so those stay hand-set there
 * with a todo. Roles only.
 */
const firstTalk = async (hint: number | number[], wanted: (s: Stop, t: Talk) => boolean): Promise<{ at: Stop; talk: Talk }> =>
  (await firstSeedWhere(async (seed, sandbox) => {
    let hit: Talk | undefined;
    const at = await playUntil(seed, watchVoteTalk((s, t) => { if (wanted(s, t)) { hit = t; return true; } return false; }), { user: sandbox });
    return { at, talk: hit! };
  }, { from: 1, to: 30, hint, sandbox: (s) => `wf-${s}`, what: "the vote talk the test needs (ORW-995 census cast)", wide: { maxSeasons: 8, budgetMs: 1_200_000, reason: "ORW-1175: CI plays main's catalog seeds first and the circle-seated premiere moved the played seasons, so several of them miss for minutes each before the hint is tried" } })).at;

describe("vote talk in a played season", () => {
  it("the player is told how someone voted, as a scene they were in (never whether it is true)", async () => {
    // ORW-1159 on the ORW-995 cast: probe found 15 and 30 (seeds 1-13, 15, 17-22, 24, 27, 30, 36, 81, 135 probed one per process; 27, 17, 81, 135 do not reach it).
    // ORW-1159 + ORW-1167: the tether and earshot both moved the played seasons; seed 5 no longer reaches it first, so 1 and 3 lead.
    // ORW-1175: the champagne circle seats the whole house at the premiere and moves the played seasons again; probed one per process, seed 9 reaches it and passes (1, 3, 5 no longer do within the time limit).
    const { at, talk } = await firstTalk([9], (_s, t) => t.told.some((c) => c.listener === PLAYER));
    const toPlayer = talk.told.filter((c) => c.listener === PLAYER);
    for (const c of toPlayer) {
      const scene = at.engine.events.queryAll().find((e) => !e.hidden && e.type === "conversation" && e.witnessSet.includes(PLAYER) && e.witnessSet.includes(c.speaker) && /voted to keep/.test(String(e.content)));
      expect(scene, "the telling is a scene the player witnessed").toBeDefined();
      expect(String(scene!.content)).not.toMatch(/\b(true|false|lie|lying|truth)\b/i);
    }
    // the player's own view carries the scene, and nothing of the engine's claim bookkeeping
    const view = JSON.stringify(await at.call("getVisibleStateFor", { entity: "player" }));
    expect(view).toMatch(/voted to keep/);
    expect(view).not.toContain("voted-to-keep");
  }, 1_500_000); // ORW-1175: the wide scan above can take up to 1_200_000 ms of missed catalog seeds before the hint is tried; the scan is bounded (5 seasons or 600 s), so the test waits for it

  it("a believed keep earns credit exactly when the listener liked the one kept", async () => {
    // ORW-833: a keep told again (same speaker, listener and kept nominee) lands on the belief an earlier telling planted, and that belief may already carry the earlier
    // telling's credit (the engine never credits one belief twice). Such a belief is skipped: its credit was earned at the earlier liking, not this one.
    const creditedBefore = new WeakSet<object>();
    const markCredited = (s: Stop) => { for (const list of Object.values((s.sess.live?.beliefs ?? {}) as Record<string, Array<{ impact?: { trust?: number } }>>)) for (const b of list) if ((b.impact?.trust ?? 0) > 0) creditedBefore.add(b); };
    const credited = (s: Stop, t: Talk) => {
      const hit = t.told.some((c) => { const b = beliefOf(s, c.listener, c.id); return c.listener !== PLAYER && !!b && !creditedBefore.has(b) && (b.impact?.trust ?? 0) > 0; });
      if (!hit) markCredited(s);
      return hit;
    };
    const { at, talk } = await firstTalk([1, 3], credited);
    let withCredit = 0;
    for (const c of talk.told.filter((x) => x.listener !== PLAYER)) {
      const b = beliefOf(at, c.listener, c.id);
      if (!b || b.refuted) continue; // not believed (or already caught): nothing to credit
      if (creditedBefore.has(b)) continue; // credited by an earlier telling of the same keep
      const likes = at.sess.rel.edge(c.listener, c.object!).affinity;
      const earned = (b.impact?.trust ?? 0) > 0;
      expect(earned, "credit iff the listener liked the one kept").toBe(keepCredit(likes) > 0);
      if (earned) {
        withCredit++;
        expect(b.impact!.trust!, "the credit is the keep credit for that liking (less only where trust was already near full)").toBeLessThanOrEqual(keepCredit(likes) + 1e-12);
      }
    }
    expect(withCredit).toBeGreaterThan(0);
  }, 120_000);

  // ORW-1198: "a unanimous count catches every believed keep claim at once, and a credit it earned is taken back" is proven directly in tests/unit/voteTalkUnanimousCount.test.ts
  // (the house built at the eviction, the engine's own vote talk run over game seeds), not by searching played seasons for seven lucky things at one eviction.
});
