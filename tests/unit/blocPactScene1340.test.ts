import { describe, it, expect } from "vitest";
import { GameSessionRegistry } from "../../src/composition/registry";
import { composeRuntime } from "../../src/composition/runtime";
import { FakeClock } from "../../src/adapters/time/FakeClock";
import { PLAYER } from "../../src/domain/ids";
import { playMixGame } from "../support/houseMixDriver";

/**
 * 0212 slice 3 / ORW-1340: a bloc pact formed in a house-life scene. Houseguests of one bloc who count votes together while the eviction vote is live agree the week's pact in that scene; the
 * tally still covers the groups no scene reached. Real seeded session; the bloc is a stub group so the scene is the only variable. Roles only.
 */
async function week(seed: number, user: string) {
  const reg = composeRuntime({ clock: new FakeClock(), seed }).registry as GameSessionRegistry;
  const mcp = reg.resolver()("player", user);
  await mcp.callTool("createCharacter", { playerName: "The Player", seed, archetype: "floater" });
  const sess = reg.sandboxFor(user).session as any;
  await mcp.callTool("noteMessage", { messageId: "warm" }); // the player has played: a played game
  const npcs: string[] = sess.livingIds().filter((i: string) => i !== PLAYER);
  const [hoh, n1, n2, a, b, c] = npcs;
  sess.live.hoh = hoh;
  sess.live.nominees = [n1, n2];
  sess.pactGroups = () => [{ members: [a, b, c].sort() }];
  const count = (actor: string, withs: string[], kind = "count-votes") => sess.pactFromScene({ actor, with: withs, kind });
  const rows = (): any[] => (sess.live.blocPacts?.items ?? []).filter((p: any) => p.week === sess.live.week);
  return { sess, hoh, n1, n2, a, b, c, count, rows };
}

describe("0212 slice 3: a pact is agreed in a scene", () => {
  it("votes counted together by a bloc while the vote is live agree a pact on a nominee, among the bloc's own members", async () => {
    let formed = 0;
    for (const seed of [3, 5, 7, 11, 13, 17]) {
      const w = await week(seed, `u1340s-${seed}`);
      w.count(w.a, [w.b, w.c]);
      for (const p of w.rows()) {
        formed++;
        expect(p.source).toBe("npc");
        expect(p.proposer).toBe(w.a);
        expect([w.n1, w.n2]).toContain(p.target);
        expect(p.members.every((m: string) => [w.a, w.b, w.c].includes(m))).toBe(true);
        expect(p.members.length).toBeGreaterThanOrEqual(2);
      }
    }
    expect(formed).toBeGreaterThan(0);
  });

  it("only counting votes does it; the player in the scene, a group the actor is not in, a non-nominee week, and the flag off write nothing", async () => {
    const w = await week(5, "u1340n");
    w.count(w.a, [w.b], "gossip");
    w.count(w.a, [PLAYER, w.b]);
    w.count(w.a, [w.hoh]); // the HOH has no ballot, and is in no group with them
    w.count(w.n1, [w.b]); // a nominee has no ballot
    expect(w.rows()).toHaveLength(0);
    w.sess.live.nominees = [];
    w.count(w.a, [w.b, w.c]);
    expect(w.rows()).toHaveLength(0);
    w.sess.live.nominees = [w.n1, w.n2];
    w.sess.setBlocPactEnabled(false);
    w.count(w.a, [w.b, w.c]);
    expect(w.rows()).toHaveLength(0);
  });

  it("a member already in this week's pact is not asked again, and once the tally has agreed the week's pacts a scene adds none", async () => {
    let checked = 0;
    for (const seed of [3, 5, 7, 11, 13, 17]) {
      const w = await week(seed, `u1340t-${seed}`);
      w.count(w.a, [w.b, w.c]);
      const before = w.rows().length;
      if (before === 0) continue;
      checked++;
      w.count(w.a, [w.b, w.c]);
      expect(w.rows()).toHaveLength(before);
      const l = w.sess.pactLedger(); l.markFormed(w.sess.live.week); w.sess.live.blocPacts = l.toJSON();
      w.count(w.b, [w.c]);
      expect(w.rows()).toHaveLength(before);
    }
    expect(checked).toBeGreaterThan(0);
  });
});

describe("0212 slice 3: the real house-life loop reaches it", () => {
  it("a played game's counted votes call the scene seam, and a scene-formed pact is a legal open row", async () => {
    let calls = 0, rows = 0, bad = 0;
    for (const seed of [3, 11, 5]) {
      let wrapped = false;
      await playMixGame(seed, 700, { advanceEvery: 6, stopAtWeek: 5, onStep: (x) => {
        const s = x as any;
        if (!wrapped) { wrapped = true; const orig = s.pactFromScene.bind(s); s.pactFromScene = (p: any) => { if (p.kind === "count-votes") calls++; return orig(p); }; }
        for (const p of s.live?.blocPacts?.items ?? []) if (p.status === "open" && p.week === s.live.week) { rows++; if (p.members.length < 2 || p.members.includes(p.target)) bad++; }
      } });
      if (calls > 0 && rows > 0) break;
    }
    expect(calls).toBeGreaterThan(0);
    expect(rows).toBeGreaterThan(0);
    expect(bad).toBe(0);
  }, 240000);
});
