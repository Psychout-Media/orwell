import { describe, it, expect } from "vitest";
import { playSeason } from "../support/whatFired/player";
import { firstSeedWhere } from "../support/firstSeedWhere";

/**
 * ORW-756 (741d): OVERHEARD FRAGMENTS in a PLAYED season. A houseguest talking behind a wall or across a room can be half-heard (spec 0049 / 0077: `rollOverhears`, a strict, muffled fragment of the line, low confidence,
 * pathway `overheard:<event>`). The fragment carries the subject of its scene ENGINE-SIDE ONLY (the Coordinator's ruling, 2026-12-14): the secret-break and leverage consumers read it from the knowledge service, and the
 * player's hearing stays nameless (ORW-579 / ORW-1526), so neither the visible state nor the player-knowledge reader ever shows it.
 * This test brings overheard fragments into the real-path coverage: in a played season one reaches the player through the engine's own roll, it is a strict fragment (it ends cut off), its pathway is the overheard one,
 * the engine holds its subject (it fails with the feature off), and the player's own view carries it with no subject.
 * HEAVY LANE (tests/uat/**, the `real-path` leg).
 */
interface Fact { content: string; pathway: string; subject?: string; confidence?: number }
describe("ORW-756 REAL PATH: overheard fragments", () => {
  it("REAL PATH: an overheard fragment reaches the player in a played season with its subject held engine-side and never shown", async () => {
    // ORW-880: the first seed from 3 whose season gets an overheard fragment to the player (the precondition)
    const { at: { on, fragment, viewKnowledge } } = await firstSeedWhere(async (seed, sandbox) => {
      let fragment: Fact | undefined, viewKnowledge: Array<{ content: string; subject?: string }> = [];
      const on = await playSeason({ user: sandbox,
        seed, maxMessages: 1500,
        watch: ({ engine }) => { fragment = (engine.knowledge.knownTo("player") as Fact[]).find((k) => k.pathway.startsWith("overheard")); return !!fragment; },
        after: async ({ call }) => { viewKnowledge = (await call("getVisibleStateFor", { entity: "player" })).knowledge ?? []; },
      });
      return on.stopped === "watched" ? { on, fragment, viewKnowledge } : undefined;
    }, { from: 1, to: 12, hint: 3, sandbox: (s) => `wf-${s}`, what: "an overheard fragment reaching the player" });
    expect(on.milestones["pathway.overheard"]).toBeGreaterThanOrEqual(1);
    expect(fragment!.content).toMatch(/^\(overheard, muffled\) .+…$/);
    expect(fragment!.subject, "the engine holds the subject of the scene the player half-heard").toMatch(/^npc:/);
    // the player's own view holds the same fragment, with no subject
    const seen = viewKnowledge.find((k) => k.content.includes("(overheard"));
    expect(seen, "the player's view carries the fragment").toBeDefined();
    expect(seen!.subject).toBeUndefined();
  }, 600_000);
});
