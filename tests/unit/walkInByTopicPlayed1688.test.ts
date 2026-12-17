import { describe, it, expect } from "vitest";
import { GameSessionRegistry } from "../../src/composition/registry";
import type { GameSessionAdapter } from "../../src/adapters/engine/GameSessionAdapter";
import type { AskToTalkAloneResult, GameSession } from "../../src/ports/GameSession";
import { resolvePending } from "../../features/support/answerPending";
import { advancePremiere } from "../support/premiereAdvance";
import { PLAYER } from "../../src/domain/ids";

/**
 * ORW-1688 / ORW-1604: the walk-in by topic, reached through play: a created game, the played premiere, then only player-channel tool calls (the private ask, a recorded scene, a narrated arrival and the
 * per-message `noteMessage` + `settleWorld` pair) and the Vault-free `whereabouts` read. No presence, relationship, hold or alliance is set by hand. Each case is run twice on the same seed, the only
 * difference being whether the talk has a subject. Roles only.
 */
type Where = NonNullable<ReturnType<GameSession["whereabouts"]>>;
type How = "no-subject" | "named-in-the-ask" | "named-in-a-scene" | "scene-with-no-subject";

async function play(seed: number, skipAsk: number, how: How) {
  const reg = new GameSessionRegistry();
  const user = `orw1688-walkin-${seed}-${skipAsk}-${how}`;
  const mcp = reg.resolver()("player", user);
  const s = reg.sandboxFor(user).session as GameSessionAdapter;
  s.setPremiereEntrancesEnabled(true);
  s.setBedRushEnabled(false);
  await mcp.callTool("createCharacter", { playerName: "P", seed });
  const live = (s as unknown as { live: { playedGame?: boolean; premiereEntrance?: { stage?: string } } }).live;
  live.playedGame = true;
  const step = (): void => {
    const v = advancePremiere(s);
    if (v.pending) resolvePending(v.pending, (req) => void s.submitDecision(req));
  };
  for (let i = 0; i < 80 && live.premiereEntrance?.stage !== "done"; i++) step();
  for (let i = 0; i < 60 && s.whereabouts()?.houseEvent; i++) step();

  const npcs = s.getGameState().house.map((h) => h.id).filter((id) => id !== PLAYER);
  const nameOf = (id: string): string => s.getGameState().house.find((h) => h.id === id)!.name;
  await mcp.callTool("noteMessage", { messageId: "m1" });
  // the one the talk will be about / who walks in: never the partner
  const other = (partner: string): string => npcs.slice(1).find((id) => id !== partner)!;
  let partner = "";
  let room = "";
  for (const id of npcs.slice(skipAsk)) {
    const r = (await mcp.callTool("askToTalkAlone", { npcId: id, ...(how === "named-in-the-ask" ? { about: [other(id)] } : {}) })) as AskToTalkAloneResult;
    if (r.outcome === "accepted") { partner = id; room = r.room!; break; }
  }
  expect(partner, "somebody agreed to a private word").not.toBe("");
  const walker = other(partner);
  await mcp.callTool("noteMessage", { messageId: "m2" });
  if (how === "named-in-a-scene" || how === "scene-with-no-subject") {
    await mcp.callTool("recordInteraction", { initiator: PLAYER, witnessSet: [PLAYER, partner], content: "a strategy talk", kind: "strategy", ...(how === "named-in-a-scene" ? { promise: { what: "keep it between us", subject: walker } } : {}) });
  }
  expect(await mcp.callTool("moveHouseguest", { id: walker, room })).toMatchObject({ status: "moved" });
  await mcp.callTool("noteMessage", { messageId: "m3", worldFirst: true });
  await mcp.callTool("settleWorld", { messageId: "m3", worldFirst: true });
  const view = (await mcp.callTool("whereabouts", {})) as Where;
  const asked = view.privateTalk?.asked?.map((a) => a.name) ?? [];
  return { view, askedTheWalker: asked.includes(nameOf(walker)), partner, walker, talkWith: view.privateTalk?.with.id };
}

describe("ORW-1604: a private talk's subject who walks in is asked for a minute (played)", () => {
  for (const [seed, skipAsk] of [[1, 0], [4, 0], [9, 1]] as const) {
    it(`seed ${seed}: the subject named in the player's ask is asked; the same walk-in in a talk with no subject is not`, async () => {
      const about = await play(seed, skipAsk, "named-in-the-ask");
      const none = await play(seed, skipAsk, "no-subject");
      expect([about.partner, about.walker]).toEqual([none.partner, none.walker]); // one and the same scene but for the subject
      expect(about.talkWith).toBe(about.partner);
      expect(about.askedTheWalker).toBe(true);
      expect(none.askedTheWalker).toBe(false);
      expect(JSON.stringify(about.view)).not.toMatch(/"about":|affinity|threat/);
    }, 60_000);

    it(`seed ${seed}: a subject named only by a scene recorded inside the talk has the same effect`, async () => {
      const scene = await play(seed, skipAsk, "named-in-a-scene");
      const bare = await play(seed, skipAsk, "scene-with-no-subject");
      expect([scene.partner, scene.walker]).toEqual([bare.partner, bare.walker]);
      expect(scene.askedTheWalker).toBe(true);
      expect(bare.askedTheWalker).toBe(false);
    }, 60_000);
  }
});
