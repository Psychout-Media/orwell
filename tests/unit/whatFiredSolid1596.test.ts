import { describe, it, expect } from "vitest";
import { playSeason } from "../support/whatFired/player";

/**
 * ORW-1596: the solid social player (`survive` + `solid`) plays a steady social game: no exposure or accusation, at most the one confrontation it is provoked into, one or two
 * lasting alliances (not a new one every few hours) and deals only when needed (at most one a week). The plain talking rotation, same seed, is hostile from week 1: that
 * contrast is why the 1596 harness's 0/24 Final 2 reach measured the script, not the game. Roles only.
 */
const HOSTILE = ["exposeSecret", "accuseTie"] as const;

describe("ORW-1596: the solid social player", () => {
  it("makes no hostile moves, keeps to two alliances and one deal a week; the plain rotation on the same seed is hostile", async () => {
    const solid = await playSeason({ seed: 3, user: "solid-1596", maxMessages: 400, survive: true, solid: true });
    const plain = await playSeason({ seed: 3, user: "plain-1596", maxMessages: 400 });
    expect(solid.solid).toBe(true);
    for (const k of HOSTILE) expect(solid.tried[k] ?? 0, k).toBe(0);
    expect(solid.tried["confront"] ?? 0, "one provoked confrontation at most").toBeLessThanOrEqual(1);
    expect(solid.tried["formAlliance"] ?? 0, "one or two lasting alliances").toBeLessThanOrEqual(2);
    expect(solid.tried["makeDeal"] ?? 0, "at most one deal a week").toBeLessThanOrEqual(solid.week);
    expect(HOSTILE.reduce((n, k) => n + (plain.tried[k] ?? 0), 0) + (plain.tried["confront"] ?? 0), "the plain rotation is hostile from week 1").toBeGreaterThan(0);
    expect(plain.tried["formAlliance"] ?? 0).toBeGreaterThan(solid.tried["formAlliance"] ?? 0);
  }, 600_000);
});
