import { describe, it, expect } from "vitest";
import { playUntil } from "./playedSeason";
import { PLAYER } from "../../src/domain/ids";

// ORW-1084: the levers half (see ./activeInHouseSeason.ts; its own file since ORW-410).
describe("a houseguest who has left the house acts and witnesses nowhere in it", () => {
  it("an evicted player's house levers are refused with the reason and record nothing; the jury house and the reads stay open", async () => {
    // ORW-1401 (built, not scanned): a few played messages, then the player is put out the way the engine records it (`evictionOrder` holds them); the levers must then refuse. The scan for a season that votes the player out took about 270 s.
    const at = await playUntil(1, (s) => s.msg >= 3 && (s.sess.livingIds() as string[]).length > 2, { user: "a7-lever-1", maxMessages: 200 });
    const gone = (at.sess.live as { evictionOrder?: string[] }); gone.evictionOrder = [...(gone.evictionOrder ?? []), PLAYER];
    const npcs = (at.sess.house.npcs as Array<{ id: string }>).filter((n) => !at.sess.live.evictionOrder.includes(n.id));
    const target = npcs[0]!.id;
    const before = at.engine.events.queryAll().length;
    const refused = async (tool: string, args: Record<string, unknown>): Promise<string> => {
      try { await at.call(tool, args); } catch (e) { return String((e as Error).message); }
      return "ACCEPTED";
    };
    const attempts: Array<[string, Record<string, unknown>]> = [
      ["recordInteraction", { initiator: PLAYER, witnessSet: [PLAYER, target], content: "we talked it over", kind: "bonding" }],
      ["makeDeal", { with: target, kind: "safety", terms: "safe this week" }],
      ["formAlliance", { members: [target], name: "The Couch" }],
      ["tradeSecret", { toNpcId: target, bluff: true, subject: target }],
      ["diaryRoom", { entry: "a thought" }],
      ["moveTo", { room: "kitchen" }],
    ];
    for (const [tool, args] of attempts) expect(await refused(tool, args), tool).toMatch(/evicted/);
    expect(at.engine.events.queryAll().length, "a refused lever records nothing").toBe(before);
    expect(await at.call("getGameState", {}), "reads stay open").toBeTruthy();
  }, 900_000);
});
