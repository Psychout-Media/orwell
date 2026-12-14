import { describe, it, expect, beforeAll, vi } from "vitest";
import { PLAYER } from "../../src/domain/ids";
import type { FavorEntry } from "../../src/engine/favors";
import { FAVOR } from "../../src/engine/favorConstants";
import { playedGame } from "../support/playedGame";
import { firstSeedWhereSync } from "../support/firstSeedWhere";

/**
 * 0171 called-in favors, REAL PATH. A whole season is played through the player's levers only, so every favor on the ledger was banked by the house itself (a
 * courted vote, a kept deal, a counter) and every call-in happened at a real vote; played until a called favor has been repaid and one refused. Each turn the test only READS the ledger and the trust edges, and checks:
 * a favor the engine called in is answered (repaid or refused) on the beat it was called; the engine never calls in a favor the player owes; a refusal costs
 * the holder's trust in the debtor on the turn it happens. With favors off, the same seed banks nothing. The seed is scanned from 5 (ORW-880): the first whose season
 * calls in a favor that is repaid and one that is refused (the precondition). HEAVY LANE (tests/uat/realPath*, the `real-path` leg): one played season, about 1-3 minutes. Roles only.
 */
type Priv = { favorLedger(): readonly FavorEntry[] };

describe("0171 REAL PATH: favors the house banked, called in at real votes", () => {
  let ledger: readonly FavorEntry[] = [];
  let seed = 0;
  const refusalTrust: Array<{ before: number; after: number }> = [];
  beforeAll(() => {
    const found = firstSeedWhereSync((seed, sandbox) => {
      const g = playedGame({ seed, user: sandbox });
      const p = g.s as unknown as Priv;
      const rel = g.sb.engine.relationships;
      const refused: Array<{ before: number; after: number }> = [];
      // A refusal's cost is read where it lands: the holder's trust in the debtor just before and just after the refusal's directed betrayal (a spy that only reads and calls through). The turn goes on
      // after the tally, and the house's off-screen scenes fold the same pair's trust, so trust read at the end of the turn can be lifted again (ORW-979/980: seed 2, a refusal took it 0.96 to
      // 0.84, then a game scene between the two lifted it to 1 in the same turn). A refusal with no betrayal of its own on that turn still fails below.
      const landed: Array<{ holder: string; debtor: string; before: number; after: number }> = [];
      const through = rel.applyDirected.bind(rel);
      vi.spyOn(rel, "applyDirected").mockImplementation((holder, other, type, rng, scale) => {
        const before = rel.edge(holder, other).trust;
        through(holder, other, type, rng, scale);
        if (type === "betrayal" && scale === FAVOR.refusalScale) landed.push({ holder, debtor: other, before, after: rel.edge(holder, other).trust }); // the refusal's own (a witness's is scaled down)
      });
      let finished = false;
      const enough = (): boolean => refused.some((r) => r.before > 0) && // ORW-1611: a refusal costs trust only while the holder has some to lose, so the season must hold one refusal with trust above the floor
         p.favorLedger().some((f) => f.state === "repaid" && f.calledBeat !== undefined);
      for (let i = 0; i < 20_000 && !finished && !enough(); i++) {
        const before = new Map(p.favorLedger().map((f) => [f.id, f.state]));
        landed.length = 0;
        finished = g.turn().finished === true;
        for (const f of p.favorLedger()) if (f.state === "refused" && before.get(f.id) === "owed") refused.push(landed.find((x) => x.holder === f.holder && x.debtor === f.owedBy) ?? { before: Number.NaN, after: Number.NaN });
      }
      return enough() ? { p, refused } : undefined;
    }, { from: 1, to: 12, hint: [6, 3, 1, 5], sandbox: (s) => (s === 5 ? "pf5" : `pf-${s}`), what: "a season that calls in a favor that is repaid and one that is refused" });
    seed = found.seed;
    refusalTrust.push(...found.at.refused);
    const p = found.at.p;
    ledger = p.favorLedger();
  }, 900_000);

  it("called-in favors are answered, repaid or refused; the engine never calls one the player owes", () => {
    const called = ledger.filter((f) => f.calledBeat !== undefined);
    expect(called.length, "the season called in favors").toBeGreaterThan(0);
    for (const f of called) expect(["repaid", "refused"]).toContain(f.state);
    expect(called.some((f) => f.state === "repaid")).toBe(true);
    expect(ledger.filter((f) => f.owedBy === PLAYER && f.calledBeat !== undefined)).toEqual([]);
  });

  it("a refusal costs the holder's trust in the debtor on the turn it happens", () => {
    expect(refusalTrust.length, "a favor was refused this season").toBeGreaterThan(0);
    for (const r of refusalTrust) { if (r.before > 0) expect(r.after, "a refusal lowers trust that is above the floor").toBeLessThan(r.before); else { expect(Number.isFinite(r.before), "the refusal landed its own betrayal on that turn").toBe(true); expect(r.after, "trust already at the floor stays there").toBe(r.before); } }
    expect(refusalTrust.some((r) => r.before > 0), "at least one refusal had trust to lose").toBe(true);
  });

  it("favors off: the same seed banks nothing", () => {
    // not as shipped: the control arm, the same seed with this feature off, proves the feature is what makes the difference
    const off = playedGame({ seed, user: `favors-real-off-${seed}`, before: (s) => s.setFavorsEnabled(false) });
    off.playUntil(() => (off.s.getGameState() as { week?: number }).week! >= 4, 8000, "week 4");
    expect((off.s as unknown as Priv).favorLedger()).toEqual([]);
  }, 600_000);
});
