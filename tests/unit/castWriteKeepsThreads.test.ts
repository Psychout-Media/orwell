import { describe, it, expect } from "vitest";
import { GameSessionRegistry } from "../../src/composition/registry";

/**
 * ORW-1544 — a `recordCastProfile` write on a season already being played never rebuilds or erases
 * hidden state it does not carry; a thread that has progressed survives even a full re-author.
 */

function playedGame(user: string, seed: number) {
  const reg = new GameSessionRegistry();
  const sb = reg.sandboxFor(user);
  sb.session.createCharacter({ playerName: "The Player", seed });
  const id = sb.session.getGameState().house.find((h) => h.status === "active")!.id;
  expect(sb.session.activateThread(id)).toBeTruthy();
  return { sb, id };
}

type Sb = ReturnType<typeof playedGame>["sb"];
const threadsOf = (sb: Sb, id: string) => (sb.session.snapshot().storyThreads ?? []).filter((t) => t.sourceId === id);

/** The whole persisted session, minus the target's PUBLIC look facets a look write is meant to change. */
function everythingElse(sb: Sb, id: string): unknown {
  const core = JSON.parse(JSON.stringify(sb.session.snapshot()));
  const c = core.house.npcs.find((n: { id: string }) => n.id === id).character;
  delete c.physicalCharacteristics;
  delete c.appearance;
  delete c.presentation;
  delete c.deepProfileAuthored;
  return core;
}

describe("ORW-1544 — a mid-season cast write keeps played story threads", () => {
  it("a look-only write changes nothing hidden: threads, profile, memory and the rest stay as stored", () => {
    const { sb, id } = playedGame("orw1544-look", 31);
    const before = everythingElse(sb, id);
    const phys = sb.session.snapshot().house!.npcs.find((n) => n.id === id)!.character.physicalCharacteristics!;
    const res = sb.session.recordCastProfile({
      houseguestId: id,
      physicalCharacteristics: { ...phys, hair: "short dark curls" },
    });
    expect(res.accepted).toBe(true);
    expect(res.hiddenFields).toEqual([]);
    expect(everythingElse(sb, id)).toEqual(before);
  });

  it("a style-family-only write changes no thread", () => {
    const { sb, id } = playedGame("orw1544-family", 32);
    const before = threadsOf(sb, id);
    sb.session.recordCastProfile({ houseguestId: id, presentation: "not a known family" });
    expect(threadsOf(sb, id)).toEqual(before);
  });

  it("a full re-author keeps every progressed thread as stored and adds the new ones under free ids", () => {
    const { sb, id } = playedGame("orw1544-full", 33);
    const played = threadsOf(sb, id).filter((t) => t.status !== "dormant");
    expect(played.length).toBeGreaterThan(0);
    const secrets = ["keeps a second phone number nobody knows about", "once walked out of a family business"];
    const res = sb.session.recordCastProfile({
      houseguestId: id, secrets, trueGoals: ["wants to leave with a clean name"], weakness: "cannot refuse a favor",
    });
    expect(res.accepted).toBe(true);
    const after = threadsOf(sb, id);
    for (const t of played) expect(after).toContainEqual(t);
    expect(new Set(after.map((t) => t.id)).size).toBe(after.length);
    for (const s of secrets) expect(after.some((t) => t.premise.endsWith(s) && t.status === "dormant")).toBe(true);
  });

  it("an occupation-only write does not re-derive the hidden profile of a houseguest whose story is in play", () => {
    const { sb, id } = playedGame("orw1544-job", 34);
    const profile = sb.session.snapshot().deepProfiles![id];
    const threads = threadsOf(sb, id);
    sb.session.recordCastProfile({ houseguestId: id, vocation: "court reporter" });
    expect(sb.session.snapshot().deepProfiles![id]).toEqual(profile);
    expect(threadsOf(sb, id)).toEqual(threads);
  });
});
