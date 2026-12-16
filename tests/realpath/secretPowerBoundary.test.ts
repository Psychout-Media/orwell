import { describe, it, expect } from "vitest";
import { PLAYER_TOOLS, PLAYER_AGENT_LEVERS } from "../../src/surfaces/tools/registry";
import { PLAYER } from "../../src/domain/ids";
import { playerOutReason } from "../../src/engine/inHouse";
import { duplicateLiveDeal } from "../../src/engine/dealLegality";
import type { ExposeResult, TradeResult } from "../../src/ports/GameSession";
import { playUntil, firstStop, learned, wfScan, type Stop } from "./playedSeason";

/**
 * Features 0093 + 0099 - the BOUNDARY test (the four-place wiring gate). The static gates MISS a missing McpServer dispatch (#4): a lever wired in the port + adapter + registry but
 * NOT dispatched typechecks, passes test:arch + the manifest drift test, and is DEAD at runtime. This dispatches `exposeSecret`, `tradeSecret` and a `makeDeal` with leverage
 * THROUGH the player's MCP channel on the production runtime, on a secret the player LEARNED in a played season (ORW-810: before, the secret was planted by hand).
 * The stop: the first moment the player holds a fact about a living houseguest that reached them through a houseguest (a told / overheard pathway). Roles only.
 */

/** A fact the player learned through a houseguest about a living houseguest, if the player holds one. */
const aboutLiving = (s: Stop) => learned(s).find((f) => f.subject !== undefined && f.subject !== PLAYER && s.sess.livingIds().includes(f.subject));
/** The player-channel fact id of that fact (the id the front end reads off the player's view). */
async function onView(at: Stop): Promise<{ at: Stop; subject: string; factId: string }> {
  const fact = aboutLiving(at)!;
  const view = await at.call("getVisibleStateFor", { entity: "player" });
  const place = at.engine.knowledge.knownTo(PLAYER).findIndex((f) => f.id === fact.id); // ORW-1624: the projection keeps the store's order and its ids are opaque, so the fact is found by its place
  const seen = (view.knowledge as Array<{ id: string }>)[place];
  expect(seen, "the learned fact is on the player's own view").toBeDefined();
  return { at, subject: fact.subject!, factId: seen!.id };
}
/** The first moment the player holds a learned fact about a living houseguest in `seed`'s season. */
async function secretLearned(seed: number): Promise<{ at: Stop; subject: string; factId: string }> {
  return onView(await playUntil(seed, (s) => aboutLiving(s) !== undefined, { user: `wf-${seed}` }));
}
/** ORW-1645: the same moment in the first season that reaches it. What the player hears is the houseguests' to tell, so the seasons are scanned with no hint. */
async function aSecretLearned(): Promise<{ at: Stop; subject: string; factId: string }> {
  return onView(await firstStop((s) => aboutLiving(s) !== undefined, wfScan([], "the player learned a fact about a living houseguest")));
}

describe("0093/0099 - exposeSecret + tradeSecret are on the player channel + in the lever manifest", () => {
  it("both are advertised player tools (the boundary bug: missing from PLAYER_TOOLS)", () => {
    const names = PLAYER_TOOLS.map((t) => t.name);
    expect(names).toContain("exposeSecret");
    expect(names).toContain("tradeSecret");
  });

  it("both are MODEL levers (in the agent lever manifest, not FE-only infra)", () => {
    expect(PLAYER_AGENT_LEVERS).toContain("exposeSecret");
    expect(PLAYER_AGENT_LEVERS).toContain("tradeSecret");
  });
});

describe("0093/0099 - the levers DISPATCH through the player channel on a secret learned in a played season (the missing-#4 gate)", () => {
  it("exposeSecret on a learned secret is resolved by the engine (exposed), not rejected as unavailable or dead", async () => {
    const { at, factId } = await aSecretLearned();
    const res = (await at.call("exposeSecret", { factId })) as ExposeResult;
    expect(res).toBeTruthy();
    expect(res.exposed).toBe(true); // the engine actually resolved it - not a silent no-op (#4 wired)
  }, 1_200_000);

  it("tradeSecret of a learned secret to another houseguest is resolved (accepted or declined)", async () => {
    const { at, subject, factId } = await aSecretLearned();
    const recipient = at.sess.livingIds().find((id: string) => id !== PLAYER && id !== subject)!;
    const res = (await at.call("tradeSecret", { factId, toNpcId: recipient, askKind: "vote" })) as TradeResult;
    expect(res).toBeTruthy();
    expect(typeof res.accepted).toBe("boolean"); // the engine resolved it (accepted or declined) - dispatched
  }, 1_200_000);

  it("makeDeal dispatches WITH a leverage descriptor on the learned secret (the optional secret rides the existing tool)", async () => {
    // ORW-892: whether the partner agrees to the deal is their own read of the player, so the deal is asserted, not scanned for. The precondition (the ORW-1198 way: the old seeds first) is that the player is still in the house, no open safety deal with that houseguest already stands this week (the engine refuses a duplicate, `already-live`; the season's own play can have made one), and that the season reaches a learned secret about a living houseguest while the player is still in the house (an evicted player cannot make deals)
    const found = await firstStop((s) => { const f = aboutLiving(s); return playerOutReason(s.sess.live) === undefined && f !== undefined && duplicateLiveDeal(s.sess.deals.all, "safety", PLAYER, f.subject!, s.sess.live.week) === undefined; }, wfScan([5, 4, 3], "the player, still in the house, learned a fact about a living houseguest with whom they have no open safety deal this week"));
    const { at, subject, factId } = await onView(found);
    // Leverage is about the deal PARTNER (the subject of the held secret).
    const res = (await at.call("makeDeal", { with: subject, kind: "safety", terms: "keep me safe", leverage: { factId } })) as { id?: string; refused?: true; reason?: string } | null;
    // ORW-1682: the partner's answer is their own (ORW-892), so the test follows it rather than assume a yes: a valid request is ANSWERED (a deal, or the typed refusal), never
    // null (null is "invalid request", the dead-dispatch case this gate exists for). With the seeds reversed the first season that reaches the moment has the partner say no.
    expect(res, "makeDeal with a leverage descriptor is answered, not rejected as invalid").not.toBeNull();
    if (res!.refused === true) expect(res!.id).toBeUndefined(); // refused: no deal was made
    else expect(res!.id).toBeTruthy(); // the deal formed (additive); leverage colored it
  }, 600_000);

  it("the arg-guard refuses a malformed call with a 400-shaped field error, never a 500", async () => {
    const { at } = await aSecretLearned();
    // No factId and no bluff => the requireShape guard refuses (a deliberate field error, not a blind cast).
    await expect(at.call("exposeSecret", {})).rejects.toThrow(/factId/);
    await expect(at.call("tradeSecret", { toNpcId: at.sess.livingIds().find((id: string) => id !== PLAYER) })).rejects.toThrow(/factId/);
  }, 1_200_000);
});
