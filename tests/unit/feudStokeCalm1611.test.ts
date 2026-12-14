import { describe, it, expect, beforeAll, afterAll } from "vitest";
import { GameSessionAdapter } from "../../src/adapters/engine/GameSessionAdapter";
import { playMixGame } from "../support/houseMixDriver";
import { feudStep, feudBoilsOver } from "../../src/engine/choreFeud";
import { GameSessionRegistry } from "../../src/composition/registry";
import { PLAYER } from "../../src/domain/ids";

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

// ── review of #4334 ──

describe("a calmed feud holds off, and a side taken is one metered reaction from one the player spoke with (review of #4334)", () => {
  const warm = { affinity: 0.8, threat: 0 };
  beforeAll(() => { GameSessionAdapter.setTimeOfDayEnabled(true); });
  afterAll(() => { GameSessionAdapter.setTimeOfDayEnabled(null); }); // back to the env default, not pinned to what it read

  it("a pair whose reads recovered never boils over, however many clashes (the clash count no longer outgrows the heat floor)", () => {
    for (const n of [3, 4, 5, 6, 9]) expect(feudBoilsOver(n, feudStep(n, [warm, warm])), `clash ${n}`).toBe(false);
    expect(feudBoilsOver(5, feudStep(5, [{ affinity: -0.5, threat: 0.6 }, { affinity: -0.5, threat: 0.6 }]))).toBe(true);
  });

  /** A played sandbox with a running feud between two houseguests, all three awake in one room. */
  function feudSandbox(user: string) {
    const sb = new GameSessionRegistry().sandboxFor(user);
    sb.session.createCharacter({ playerName: "The Player", archetype: "floater", seed: 61 });
    const sess = sb.session as Any;
    sess.live.playedGame = true;
    sess.messageMode = true; // setup: a played game in message mode (with the clock on, below), so the played-game meter has its window
    sess.live.timeOfDay ??= "afternoon";
    const [holder, about] = (sess.house.npcs as Any[]).slice(0, 2).map((n) => n.id as string) as [string, string];
    sess.live.choreFeuds = { [[holder, about].sort().join("|")]: { n: 2, seen: 1 } };
    return { sb, sess, holder, about };
  }
  const cool = (sb: Any, holder: string, about: string, edges: Any[], kind: string | null | undefined = "strategy"): number => { // null = no kind at all (undefined takes the default)
    const before = sb.engine.relationships.edge(about, PLAYER).affinity;
    sb.commands.recordInteraction({ initiator: PLAYER, witnessSet: [PLAYER, holder, about], content: "The player talked with the two of them about the quarrel.", ...(kind ? { kind } : {}), consequence: { aboutEdges: edges } });
    return before - sb.engine.relationships.edge(about, PLAYER).affinity;
  };

  /** The side-taking reaction alone: the cool with the pitch, less the same scene's cool without it (same sandbox name, so the same season and draws). */
  const sideCool = (name: string, edges: (h: string, a: string) => Any[], scenes = 1, kind: string | undefined = "strategy"): number[] => {
    const plain = feudSandbox(name), side = feudSandbox(name);
    const out: number[] = [];
    for (let i = 0; i < scenes; i++) out.push(cool(side.sb, side.holder, side.about, edges(side.holder, side.about), kind) - cool(plain.sb, plain.holder, plain.about, [], kind));
    return out;
  };

  it("duplicate side-taking entries in one scene react once", () => {
    const [once] = sideCool("feud-dup", (holder, about) => [{ holder, about, direction: "cooler" }]);
    const [twice] = sideCool("feud-dup", (holder, about) => [{ holder, about, direction: "cooler" }, { holder, about, direction: "less-trust" }]);
    expect(once!).toBeGreaterThan(0);
    expect(twice!).toBeCloseTo(once!, 6);
  });

  it("the cool on the other one's read of the player is worn through the meter, like every player edge", () => {
    const { sb, holder, about } = feudSandbox("feud-meter");
    const meter = (sb.commands as Any).meterCounts as Map<string, number>;
    expect((sb.commands as Any).foldWindowProvider?.(), "a played game has a meter window").not.toBeNull();
    // a pitch-only scene (no kind): nothing else in it folds the other one's read of the player, so only the side-taking reaction can wear that edge's meter
    cool(sb, holder, about, [{ holder, about, direction: "cooler" }], null);
    expect(meter.get(`${about}->${PLAYER}`), "the cooled edge is counted on the meter").toBe(1);
    cool(sb, holder, about, [{ holder, about, direction: "cooler" }], null);
    expect(meter.get(`${about}->${PLAYER}`), "a repeat in the window counts again, so it lands smaller").toBe(2);
  });

  it("a holder the player did not speak with (not among the scene's parties) takes no side", () => {
    const { sess, sb, holder, about } = feudSandbox("feud-bystander");
    const before = sb.engine.relationships.edge(about, PLAYER).affinity;
    expect(sess.notePlayerFeudPitch(holder, about, "cooler", [PLAYER, holder, about], [PLAYER, about])).toBe(false);
    expect(sb.engine.relationships.edge(about, PLAYER).affinity).toBe(before);
    expect(sess.notePlayerFeudPitch(holder, about, "cooler", [PLAYER, holder, about], [PLAYER, holder])).toBe(true);
  });
});
