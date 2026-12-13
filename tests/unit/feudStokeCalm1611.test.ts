import { describe, it, expect } from "vitest";
import { playMixGame } from "../support/houseMixDriver";
import { feudStep, feudBoilsOver } from "../../src/engine/choreFeud";

/**
 * ORW-1611 slice 2 (ORW-48): the player stokes or calms a feud in chat. Everything is said in words and recorded through `recordInteraction`'s model-proposed `aboutEdges`;
 * the engine keeps the bounded, seeded amount (ADR 0005). (1) The feud's step is read from the clashes and the pair's reads, so a pair whose reads recovered does not boil over;
 * (2) after a calm the pair's step is lower than after the same scene without it, on the same seed; (3) taking one side in front of the other moves the other's read of the player.
 * Played seasons through the real orchestrator; roles only.
 */
type Any = any; // eslint-disable-line @typescript-eslint/no-explicit-any

describe("a feud's step is read from the pair's reads (ORW-1611 slice 2)", () => {
  it("a sour pair boils over at the third clash; a pair whose reads recovered does not; nothing boils over before the third", () => {
    const sour = { affinity: 0.1, threat: 0.4 }, warm = { affinity: 0.8, threat: 0.05 };
    expect(feudBoilsOver(3, feudStep(3, [sour, sour]))).toBe(true);
    expect(feudBoilsOver(3, feudStep(3, [warm, warm])), "restored reads: the feud does not escalate").toBe(false);
    expect(feudBoilsOver(2, feudStep(2, [{ affinity: 0, threat: 1 }, { affinity: 0, threat: 1 }])), "never before the third").toBe(false);
    expect(feudStep(2, [warm, sour])).toBeLessThan(feudStep(2, [sour, sour]));
  });
});

const SAID = "The player talked with the two of them about the quarrel.";

/** Play a season until a running feud's two houseguests and the player are all awake, then bring the two into the player's room and have the player say `scene` to one of them. */
async function sceneWithFeud(seed: number, scene: (holder: string, about: string) => Record<string, unknown> | undefined): Promise<{ step: number; aboutReadsPlayer: { affinity: number; trust: number }; pair: [string, string] } | undefined> {
  let sess: Any, done = false, out: Any;
  await playMixGame(seed, 2500, {
    advanceEvery: 6, stopAtWeek: 6,
    onStep: (s) => { sess = s; },
    stopWhen: () => done,
    onMessage: async (call) => {
      if (done || !sess?.live?.choreFeuds) return;
      const awake = sess.awakeNow?.();
      const me = sess.house.player.id;
      const out0 = new Set(sess.live.evictionOrder ?? []);
      const key = Object.keys(sess.live.choreFeuds).sort().find((k) => k.split("|").every((id) => !out0.has(id) && (!awake || awake.has(id))));
      if (!key || (awake && !awake.has(me))) return;
      const [holder, about] = key.split("|") as [string, string];
      const room = sess.presence.get(me);
      if (!room || room === "diary-room") return;
      sess.presence.set(holder, room); sess.presence.set(about, room); sess.sendOccupancy = null; // setup: both of the pair are in the player's room for the scene (the roster read at send time is retaken)
      const args = scene(holder, about);
      await call("recordInteraction", { initiator: "player", witnessSet: ["player", holder, about], content: SAID, kind: "strategy", ...(args ?? {}) });
      const last = (sess.record.events() as Any[]).filter((e) => e.content === SAID).at(-1);
      if (!last?.witnessSet?.includes(holder) || !last.witnessSet.includes(about)) throw new Error(`setup: the pair did not witness the scene (${JSON.stringify(last?.witnessSet)} ${holder} ${about} ${room} ${sess.presence.get(holder)})`);
      const n = sess.live.choreFeuds[key].n;
      const e = sess.rel.edge(about, me);
      out = { step: sess.feudStepOf?.(holder, about, n) ?? Number.NaN, aboutReadsPlayer: { affinity: e.affinity, trust: e.trust }, pair: [holder, about] };
      done = true;
    },
  });
  return out;
}

describe("the player stokes or calms a feud in words (ORW-1611 slice 2)", () => {
  it("after a calm the pair's step is lower than after the same scene without it, on the same seed", async () => {
    let compared = 0;
    for (const seed of [8, 11]) {
      const plain = await sceneWithFeud(seed, () => undefined);
      const calm = await sceneWithFeud(seed, (holder, about) => ({ consequence: { aboutEdges: [{ holder, about, direction: "warmer", emphasis: "strong" }, { holder: about, about: holder, direction: "warmer", emphasis: "strong" }] } }));
      if (!plain || !calm) continue;
      expect(calm.pair).toEqual(plain.pair);
      expect(calm.step, `seed ${seed}: a calmed feud's step falls`).toBeLessThan(plain.step);
      compared++;
    }
    expect(compared).toBeGreaterThan(0);
  }, 1_800_000);

  it("taking one side in front of the other cools the other's read of the player", async () => {
    let compared = 0;
    for (const seed of [8, 11]) {
      const plain = await sceneWithFeud(seed, () => undefined);
      const side = await sceneWithFeud(seed, (holder, about) => ({ consequence: { aboutEdges: [{ holder, about, direction: "cooler", emphasis: "notable" }] } }));
      if (!plain || !side) continue;
      expect(side.pair).toEqual(plain.pair);
      expect(side.aboutReadsPlayer.affinity, `seed ${seed}: the other one saw the player take a side`).toBeLessThan(plain.aboutReadsPlayer.affinity);
      compared++;
    }
    expect(compared).toBeGreaterThan(0);
  }, 1_800_000);
});
