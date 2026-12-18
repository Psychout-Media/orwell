import { describe, it, expect } from "vitest";
import { PLAYER, type EntityId } from "../../src/domain/ids";
import { composeRuntime } from "../../src/composition/runtime";
import { FakeClock } from "../../src/adapters/time/FakeClock";
import { PLAYER_FACT_PREFIX } from "../../src/engine/playerFacts";

/** ORW-1683 - a player pleading to stay is not plotting; real scheming still is. Roles only: the player, the HOH, a voter, a third houseguest. */
type Live = { hoh?: EntityId; nominees?: EntityId[]; vetoHolder?: EntityId; beat: string; playedGame?: boolean };

const PACKAGE = { kind: "package", terms: "look after me", parts: [{ kind: "safety" }, { kind: "final-two" }] };

async function house(tag: string) {
  const reg = composeRuntime({ clock: new FakeClock(), seed: 3 }).registry;
  const user = `plea-${tag}`;
  const mcp = reg.resolver()("player", user);
  await mcp.callTool("createCharacter", { playerName: "The Player", seed: 3, archetype: "floater" });
  await mcp.callTool("noteMessage", { messageId: "m0" });
  const sb = reg.sandboxFor(user);
  const session = sb.session as unknown as { live: Live; livingIds(): EntityId[]; setPlayerFactsEnabled(on: boolean): void };
  session.setPlayerFactsEnabled(true);
  session.live.playedGame = true;
  const [hoh, voter, third] = session.livingIds().filter((id) => id !== PLAYER) as [EntityId, EntityId, EntityId];
  const held = (): number => session.livingIds().filter((id) => id !== PLAYER)
    .flatMap((id) => sb.engine.knowledge.knownTo(id)).filter((k) => k.factId?.startsWith(`${PLAYER_FACT_PREFIX}strategy:`)).length;
  /** Strategy facts about the player that anyone holds after twelve strategy scenes with `to`. */
  const talk = async (to: EntityId, about?: EntityId): Promise<number> => {
    for (let i = 0; i < 12; i++) {
      (sb.session as unknown as { notePlayerScene(k: unknown, s: unknown): void }).notePlayerScene(sb.engine.knowledge,
        { eventId: `evt:t${i}`, kind: "strategy", content: "a talk", parties: [to], witnesses: [PLAYER, to], about: about ? [about] : [] });
    }
    return held();
  };
  /** ORW-1696: the same twelve strategy scenes, but recorded through the player's real `recordInteraction` (the scene's `about` is derived by the engine, never set by hand). */
  const talkRecorded = async (to: EntityId, named?: EntityId): Promise<number> => {
    for (let i = 0; i < 12; i++) {
      await mcp.callTool("recordInteraction", { initiator: PLAYER, witnessSet: [PLAYER, to], kind: "strategy", content: `a talk ${i}`,
        ...(named ? { consequence: { aboutEdges: [{ holder: to, about: named, direction: "more-threatened" }] } } : {}) });
    }
    return held();
  };
  /** Twelve pitched deals to different houseguests, through the player channel. */
  const pitch = async (): Promise<number> => {
    for (const to of session.livingIds().filter((id) => id !== PLAYER).slice(0, 12)) await mcp.callTool("makeDeal", { with: to, kind: "final-two", terms: "look after me" });
    return held();
  };
  /** The plotting pitches the engine takes in for one `makeDeal` call. */
  const pitched = async (req: Record<string, unknown>): Promise<Array<{ kind: string }>> => {
    const seen: Array<{ kind: string }> = [];
    (sb.session as unknown as { setDealPitchSink(fn: (s: { kind: string }) => void): void }).setDealPitchSink((s) => seen.push(s));
    await mcp.callTool("makeDeal", req);
    return seen;
  };
  /** Twelve pitched packages, through the player channel. */
  const pitchPackages = async (): Promise<number> => {
    for (const to of session.livingIds().filter((id) => id !== PLAYER).slice(0, 12)) await mcp.callTool("makeDeal", { with: to, ...PACKAGE });
    return held();
  };
  return { live: session.live, hoh, voter, third, talk, talkRecorded, pitch, pitched, pitchPackages };
}

describe("ORW-1683 - a plea to stay is not plotting", () => {
  it("a nominee asking a voter to keep them leaves no plotting tale", async () => {
    const h = await house("block");
    Object.assign(h.live, { hoh: h.hoh, nominees: [PLAYER, h.third], beat: "eviction" });
    expect(await h.talk(h.voter)).toBe(0);
  });
  it("making the case to the HOH before nominations leaves none either", async () => {
    const h = await house("hoh");
    Object.assign(h.live, { hoh: h.hoh, nominees: undefined, beat: "nominations" });
    expect(await h.talk(h.hoh)).toBe(0);
  });
  it("naming a target while on the block is scheming and is taken in", async () => {
    const h = await house("target");
    Object.assign(h.live, { hoh: h.hoh, nominees: [PLAYER, h.third], beat: "eviction" });
    expect(await h.talk(h.voter, h.third)).toBeGreaterThan(0);
  });
  it("the same talk with someone who holds no power over the player's week is scheming", async () => {
    const h = await house("free");
    Object.assign(h.live, { hoh: h.hoh, nominees: undefined, beat: "nominations" });
    expect(await h.talk(h.voter)).toBeGreaterThan(0);
  });
  it("pitching deals while on the block is scheming, through the player channel", async () => {
    const h = await house("pitch");
    Object.assign(h.live, { hoh: h.hoh, nominees: [PLAYER, h.third], beat: "eviction" });
    expect(await h.pitch()).toBeGreaterThan(0);
  });
  it("a pitched deal is one plotting pitch", async () => {
    const h = await house("one");
    Object.assign(h.live, { hoh: h.hoh, nominees: undefined, beat: "nominations" });
    expect((await h.pitched({ with: h.voter, kind: "final-two", terms: "look after me" })).map((s) => s.kind)).toEqual(["strategy"]);
  });
  it("a package deal is one plotting pitch, not one per part", async () => {
    const h = await house("bundle");
    Object.assign(h.live, { hoh: h.hoh, nominees: undefined, beat: "nominations" });
    expect((await h.pitched({ with: h.voter, ...PACKAGE })).map((s) => s.kind)).toEqual(["strategy"]);
  });
  it("pitched packages leave plotting tales in the house", async () => {
    const h = await house("bundles");
    Object.assign(h.live, { hoh: h.hoh, nominees: undefined, beat: "nominations" });
    expect(await h.pitchPackages()).toBeGreaterThan(0);
  });
  it("ORW-1696: through the real recordInteraction, a nominee's plea leaves no tale, and the same scene off the block does", async () => {
    const block = await house("rec-block");
    Object.assign(block.live, { hoh: block.hoh, nominees: [PLAYER, block.third], beat: "eviction" });
    expect(await block.talkRecorded(block.voter)).toBe(0);
    const free = await house("rec-free");
    Object.assign(free.live, { hoh: free.hoh, nominees: undefined, beat: "nominations" });
    expect(await free.talkRecorded(free.voter), "the recorded path does reach the house").toBeGreaterThan(0);
  });
  it("ORW-1696: through the real recordInteraction, naming a target while on the block is scheming", async () => {
    const h = await house("rec-target");
    Object.assign(h.live, { hoh: h.hoh, nominees: [PLAYER, h.third], beat: "eviction" });
    expect(await h.talkRecorded(h.voter, h.third)).toBeGreaterThan(0);
  });
});
