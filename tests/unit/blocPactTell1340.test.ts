import { describe, it, expect } from "vitest";
import { GameSessionRegistry } from "../../src/composition/registry";
import { composeRuntime } from "../../src/composition/runtime";
import { FakeClock } from "../../src/adapters/time/FakeClock";
import { PLAYER } from "../../src/domain/ids";

/**
 * 0212 slice 4 / ORW-1340: the telling route. A pact member whose own read is to break a pact aimed at the player may warn the player (a true `targets-you` told claim about the proposer), only when they really talk to the player.
 * Real seeded session; the row is hand-made so the verdict is the variable. Roles only.
 */
async function setup(seed: number, user: string) {
  const reg = composeRuntime({ clock: new FakeClock(), seed }).registry as GameSessionRegistry;
  const mcp = reg.resolver()("player", user);
  await mcp.callTool("createCharacter", { playerName: "The Player", seed, archetype: "floater" });
  const sess = reg.sandboxFor(user).session as any;
  await mcp.callTool("noteMessage", { messageId: "warm" });
  const [proposer, breaker, keeper, other] = sess.livingIds().filter((i: string) => i !== PLAYER) as string[];
  const row = (target: string, verdicts: Record<string, string>) => ({ id: "pact:1", week: sess.live.week, proposer, members: [proposer, breaker, keeper].sort(), declined: [], target, other, source: "npc", status: "open", verdicts });
  const told = (): any[] => (sess.live.claims?.items ?? []).filter((c: any) => c.listener === PLAYER && c.kind === "targets-you");
  const near = (who: string) => { sess.presence?.set?.(who, sess.presence.get(PLAYER)); };
  const bond = (who: string, on: boolean) => { sess.rel.bondStrength = (a: string, b: string) => (a === who && b === PLAYER ? (on ? 1 : 0) : 0.5); };
  return { sess, proposer, breaker, keeper, other, row, told, near, bond };
}

describe("0212 slice 4: a breaker may warn the player", () => {
  it("a breaker in the player's room, bonded, tells them the proposer's group means them (true, about the proposer)", async () => {
    const w = await setup(5, "u1340t1");
    w.near(w.breaker); w.bond(w.breaker, true);
    w.sess.pactBreakerWarnsPlayer(w.row(PLAYER, { [w.proposer]: "kept", [w.breaker]: "broken", [w.keeper]: "kept" }));
    const t = w.told();
    expect(w.sess.presence?.get(w.breaker)).toBeDefined();
    expect(t.length).toBe(1);
    expect(t[0].speaker).toBe(w.breaker);
    expect(t[0].subject).toBe(w.proposer);
    expect(t[0].isTrue).toBe(true);
  });

  it("a keeper, the proposer, a pact aimed at someone else, an unbonded breaker, and a breaker out of the room tell nothing", async () => {
    const w = await setup(5, "u1340t2");
    w.near(w.breaker); w.near(w.keeper); w.near(w.proposer); w.bond(w.breaker, true);
    w.sess.pactBreakerWarnsPlayer(w.row(PLAYER, { [w.proposer]: "broken", [w.breaker]: "kept", [w.keeper]: "kept" }));
    w.sess.pactBreakerWarnsPlayer(w.row(w.other, { [w.proposer]: "kept", [w.breaker]: "broken", [w.keeper]: "kept" }));
    w.bond(w.breaker, false);
    w.sess.pactBreakerWarnsPlayer(w.row(PLAYER, { [w.proposer]: "kept", [w.breaker]: "broken", [w.keeper]: "kept" }));
    expect(w.told()).toHaveLength(0);
    w.bond(w.breaker, true);
    w.sess.presence?.set?.(w.breaker, "elsewhere-room");
    w.sess.pactBreakerWarnsPlayer(w.row(PLAYER, { [w.proposer]: "kept", [w.breaker]: "broken", [w.keeper]: "kept" }));
    expect(w.told()).toHaveLength(0);
  });
});
