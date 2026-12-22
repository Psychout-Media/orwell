import { describe, it, expect } from "vitest";
import { composeRuntime } from "../../src/composition/runtime";
import { FakeClock } from "../../src/adapters/time/FakeClock";
import { PLAYER } from "../../src/domain/ids";
import { resolvePending } from "../../features/support/answerPending";
import { endHeldNight } from "../support/heldNight";
import { firstSeedWhere, firstSeedsWhere, NotReached } from "../support/firstSeedWhere";
import { speechActionOf } from "../../src/engine/houseSpeech";

/**
 * ORW-1688 / ORW-1599 / ORW-1629 / ORW-1671, reached through play: the player asks houseguests for a private word, talks, sends messages and answers what the engine asks, until the engine's own
 * arrival window keeps a visitor out of a talk. Nothing is set by hand (no mocked planner, no edited presence, trust or goals); private state is only read. Each seed (with its user id, which the seeded game also reads) is one that reaches the
 * case; a change to the seeded game can move it, and the failure then says the case was not reached. Roles only.
 */

/* eslint-disable @typescript-eslint/no-explicit-any */
interface Deferred { visitor: string; partner: string; room: string; plan: { kind: string; goalId?: string; court?: boolean; truthful: boolean; with: string[] } }

async function game(seed: number, user: string, archetype: string) {
  const reg = composeRuntime({ clock: new FakeClock(), seed }).registry;
  const mcp = reg.resolver()("player", user);
  const call = (name: string, args: Record<string, unknown> = {}): Promise<any> => mcp.callTool(name, args) as Promise<any>;
  await call("createCharacter", { playerName: "P", seed, archetype });
  const sb = reg.sandboxFor(user);
  const s = sb.session as any; // read only
  let n = 0;
  const msg = async (): Promise<void> => {
    const messageId = `m${++n}`;
    await call("noteMessage", { messageId, worldFirst: true });
    await call("settleWorld", { messageId, worldFirst: true });
  };
  const advance = async (tag: string): Promise<boolean> => {
    const view = await call("advanceGame");
    if (view.pending) resolvePending(view.pending, (req) => void sb.session.submitDecision(req));
    if (view.held) await endHeldNight(call, tag, undefined, { stopWhenDue: true });
    return view.finished === true;
  };
  /** The visitor the talk is holding back right now, if the plan it cut carried an approach. */
  const held = (court?: boolean): Deferred | undefined => {
    const hold = s.live.talkHold;
    const entry = (Object.entries(hold?.deferredApproach ?? {}) as [string, { plan: Deferred["plan"] }][]).find(([, a]) => !court || a.plan.court);
    return entry ? { visitor: entry[0], partner: hold.npc, room: hold.room, plan: entry[1].plan } : undefined;
  };
  const inPlayersRoom = (id: string): boolean => s.presence.get(id) === s.presence.get(PLAYER);
  const awake = async (): Promise<string[]> => ((await call("gameStatus")).awake ?? []).map((x: { id: string }) => x.id);
  return { call, s, msg, advance, held, inPlayersRoom, awake };
}

/** Ask for private words and talk game until a visitor is held back. */
async function playUntilHeld(seed: number, user: string) {
  const g = await game(seed, user, "floater");
  for (let i = 0; i < 60; i++) {
    await g.msg();
    let d = g.held();
    if (d) return { ...g, d };
    const ids = await g.awake();
    if (i % 3 === 0 && ids.length) await g.call("askToTalkAlone", { npcId: ids[(i + seed) % ids.length] });
    else {
      const here = await g.call("whereabouts");
      if (here?.present?.length) await g.call("recordInteraction", { initiator: PLAYER, witnessSet: [PLAYER, here.present[0].id], kind: "strategy", content: "the two talk game" });
    }
    d = g.held();
    if (d) return { ...g, d };
    if (i % 4 === 3) {
      if (await g.advance(`${user}-${i}`)) break;
      d = g.held();
      if (d) return { ...g, d };
    }
  }
  throw new Error(`seed ${seed} no longer reaches a held-back visitor`);
}

/** Compete until the player is HOH, then take private words upstairs until a houseguest of the court is held back. */
async function playUntilCourtHeld(seed: number, user: string) {
  const g = await game(seed, user, "comp-beast");
  let hoh: { id: string } | null = null;
  for (let i = 0; i < 40 && !hoh; i++) {
    await g.msg();
    await g.advance(`${user}${i}`);
    hoh = (await g.call("gameStatus")).hoh;
  }
  expect(hoh?.id, `seed ${seed} no longer gives the player the first HOH`).toBe(PLAYER);
  for (let i = 0; i < 45; i++) {
    await g.msg();
    let d = g.held(true);
    if (d) return { ...g, d };
    const ids = await g.awake();
    if (i % 3 === 0 && ids.length) await g.call("askToTalkAlone", { npcId: ids[(i + seed) % ids.length] });
    d = g.held(true);
    if (d) return { ...g, d };
    if (i % 5 === 4) {
      await g.advance(`${user}b${i}`);
      d = g.held(true);
      if (d) return { ...g, d };
    }
  }
  throw new Error(`seed ${seed} no longer reaches a held-back court visitor`);
}

type Run = Awaited<ReturnType<typeof playUntilHeld>>;

/** Keep talking (plain messages) until the held-back visitor is in the player's room. */
async function waitForEntrance(r: Run, messages = 40): Promise<void> {
  // ORW-1688: until they are in (or the talk that held them has ended), not a fixed 12: an entrance can queue behind the arrival window for a while on a seed that is slower to settle.
  for (let i = 0; i < messages && !r.inPlayersRoom(r.d.visitor) && (r.s.live.talkHold?.deferred ?? []).includes(r.d.visitor); i++) await r.msg();
}

/** What the page of a failed entrance needs to name the cause: where they are, whether the move is queued, what still holds them. */
function entranceState(r: Run): string {
  const v = r.d.visitor;
  return JSON.stringify({ visitor: v, at: r.s.presence.get(v), room: r.s.live.talkHold?.room, held: (r.s.live.talkHold?.deferred ?? []).includes(v), queued: r.s.deferredRoomMoves.filter((m: { id: string }) => m.id === v).length });
}

/** What must be true the moment the visitor is held back: they are outside, the plan was meant for the player, and no approach from it exists yet. */
function expectHeldOutside(r: Run, goalId: string): void {
  expect(r.d.visitor).not.toBe(r.d.partner);
  expect(r.d.plan.with).toContain(PLAYER);
  expect(r.inPlayersRoom(r.d.visitor), "the arrival window kept them out").toBe(false);
  expect(r.s.live.talkHold.deferred).toContain(r.d.visitor);
  const early = r.s.live.goalApproaches?.[r.d.visitor];
  expect(early?.goalId === goalId && early?.hour === r.s.live.talkHold.since, "nothing raised while they are outside").toBe(false);
}

/**
 * The seed is found, not pinned (Coordinator, 2026-12-18: this file needed a new seed twice in one day, and about 1 seed in 60 reaches the case it needs). Each case scans seeds 1-60 in a fixed order
 * for the first whose played game reaches the precondition (`reach` below says only whether the game GOT there; the assertions are made on what happened), and the scan fails naming the range when
 * fewer seeds than the case needs qualify. `hint` is the last seed known to qualify, tried first, so the usual run plays one game.
 */
const WIDE = { maxSeasons: 120, budgetMs: 600_000, reason: "about 1 seed in 60 plays to a held-back visitor whose plan is a spoken line; the wide range is what keeps an engine change from needing a re-pin" } as const;
const scan = (what: string, hint?: number[]) => ({ from: 1, to: 120, sandbox: (s: number) => `probe${s}`, what, ...(hint ? { hint } : {}), wide: WIDE });
/** Whether the visitor is held outside with a plan for the player and nothing raised yet (the same facts `expectHeldOutside` asserts, as a precondition). */
function heldOutside(r: Run): boolean {
  const early = r.s.live.goalApproaches?.[r.d.visitor];
  return r.d.visitor !== r.d.partner && r.d.plan.with.includes(PLAYER) && !r.inPlayersRoom(r.d.visitor) && !!r.s.live.talkHold?.deferred?.includes(r.d.visitor) && !!r.d.plan.goalId && !(early?.goalId === r.d.plan.goalId && early?.hour === r.s.live.talkHold.since);
}
/** Play to a held-back visitor (any seed that does not get there does not qualify) and keep it only when `ok` holds. */
async function reachHeld(seed: number, ok: (r: Run) => boolean | Promise<boolean>): Promise<Run> {
  let r: Run;
  try { r = await playUntilHeld(seed, `probe${seed}`); } catch (e) { throw new NotReached(String((e as Error).message)); }
  if (!heldOutside(r) || !(await ok(r))) throw new NotReached(`seed ${seed} holds a visitor back, but not the one this case needs`);
  return r;
}

describe("ORW-1629 through play: a visitor the arrival window holds back comes in with what they came for", () => {
  it("they walk in by an ordinary entrance and their goal approach and aimed step are raised (on two seeds that reach it)", async () => {
    // the case needs the visitor to walk in within the wait (a seed whose entrance is dropped is the next case's); `ok` plays the wait, after checking they were held outside when it began
    const found = await firstSeedsWhere(2, (seed) => reachHeld(seed, async (x) => { const goalId = x.d.plan.goalId!; expectHeldOutside(x, goalId); /* the claim: held outside, nothing raised yet */ await waitForEntrance(x); return x.inPlayersRoom(x.d.visitor); }), scan("a held-back visitor walks in by an ordinary entrance", [20, 2]));
    for (const { at: r } of found) {
      const goalId = r.d.plan.goalId!;
      expect(goalId).toBeDefined();
      expect(r.inPlayersRoom(r.d.visitor), `they came in ${entranceState(r)}`).toBe(true);
      expect(r.s.live.goalApproaches?.[r.d.visitor]).toMatchObject({ goalId });
      expect(r.s.live.aimedAtPlayer?.some((a: { actor: string; goalId: string }) => a.actor === r.d.visitor && a.goalId === goalId)).toBe(true);
      expect(r.s.live.talkHold?.deferredApproach?.[r.d.visitor]).toBeUndefined();
      expect(r.s.live.talkHold?.deferred ?? []).not.toContain(r.d.visitor);
    }
  }, 900_000);

  it("a line they meant to say is kept through the wait, including when the entrance has to queue", async () => {
    // the case needs a plan that carries a spoken line to the player (a cook or a comfort carries none), and the engine's own rule for which kinds speak
    // ORW-1786: the claim is about a visitor whose line is raised AND who comes in; a seed where the talk ends first (held, then never arrives) is a different case, so the wait is played inside the scan and such a seed does not qualify (as the court case below does)
    const { at: r } = await firstSeedWhere((seed) => reachHeld(seed, async (x) => {
      if (!speechActionOf(x.d.plan.kind)) return false;
      const goalId = x.d.plan.goalId!;
      expectHeldOutside(x, goalId);
      // read the line as the held approach is raised, which is when they land (the planner may set the same goal with its own line while they are still on the way)
      let raisedAs: unknown;
      const raise = x.s.raiseDeferredApproach.bind(x.s); // observed, not changed
      x.s.raiseDeferredApproach = (id: string): void => {
        const held = id === x.d.visitor && x.s.live.talkHold?.deferredApproach?.[id];
        raise(id);
        if (held) raisedAs = structuredClone(x.s.live.goalApproaches?.[id]);
      };
      for (let i = 0; i < 12 && raisedAs === undefined; i++) await x.msg();
      if (raisedAs === undefined) throw new NotReached(`held, but the talk ended before the line was raised`); // not this case's seed (the claim below is about a raised line)
      expect(raisedAs).toMatchObject({ goalId, say: { kind: x.d.plan.kind, truthful: x.d.plan.truthful } });
      await waitForEntrance(x);
      return x.inPlayersRoom(x.d.visitor);
    }), scan("a visitor is held back whose plan is a spoken line to the player, kept through the wait, and who then comes in", [67]));
    expect(r.inPlayersRoom(r.d.visitor), `they came in ${entranceState(r)}`).toBe(true);
    expect(r.s.live.goalApproaches?.[r.d.visitor]?.say).toBeDefined();
  }, 900_000);
});

describe("ORW-1671 through play: a court visitor held back from the player HOH's private word keeps the court approach", () => {
  it("they come in as the court", async () => {
    const { at: r } = await firstSeedWhere(async (seed) => {
      let run: Awaited<ReturnType<typeof playUntilCourtHeld>>;
      try { run = await playUntilCourtHeld(seed, `probe${seed}`); } catch (e) { throw new NotReached(String((e as Error).message)); } // the player must win the first HOH and a court visitor be held back
      expectHeldOutside(run, "court");
      // ORW-1688: the claim is about a visitor who DOES come in, so a seed where the talk ends first (they were held, then never arrive) does not reach the precondition. The nightly seed catalog hands the scan seeds that
      // only reach "held back"; taking one of those straight into the entrance assertions is what failed the PR runs of 2026-12-18 (the main push runs scanned from the hint and found one that enters).
      await waitForEntrance(run);
      if (!run.inPlayersRoom(run.d.visitor)) throw new NotReached(`held back, but never came in: ${entranceState(run)}`);
      return run;
    }, scan("a court visitor is held back from the player HOH's private word and then comes in", [236]));
    expect(r.s.live.goalApproaches?.[r.d.visitor]).toMatchObject({ goalId: "court" });
    expect(r.s.live.talkHold?.deferredApproach?.[r.d.visitor]).toBeUndefined();
  }, 900_000);
});

describe("ORW-1629 through play: an entrance that queues and is then dropped keeps the visitor held", () => {
  it("nothing is raised while they are outside: they stay held, and their approach comes only with them", async () => {
    // the case needs an entrance that QUEUES (so the visitor is on the way, still held) and is then dropped or lands; a seed whose entrance never queues does not qualify
    const { at: run } = await firstSeedWhere(async (seed) => {
      const r = await reachHeld(seed, () => true);
      const v = r.d.visitor;
      const st: { atRaise?: { inside: boolean }; wasQueued: boolean; onTheWay: Array<{ held: boolean; raised: boolean }> } = { wasQueued: false, onTheWay: [] };
      const raise = r.s.raiseDeferredApproach.bind(r.s); // observed, not changed
      r.s.raiseDeferredApproach = (id: string): void => {
        if (id === v && r.s.live.talkHold?.deferredApproach?.[v]) st.atRaise = { inside: r.s.presence.get(v) === r.s.live.talkHold.room };
        raise(id);
      };
      const queued = (): boolean => r.s.deferredRoomMoves.some((m: { id: string }) => m.id === v);
      for (let i = 0; i < 12 && !(st.wasQueued && !queued()); i++) {
        await r.msg();
        st.wasQueued ||= queued();
        if (queued()) st.onTheWay.push({ held: !!r.s.live.talkHold?.deferred?.includes(v), raised: st.atRaise !== undefined });
      }
      if (!st.wasQueued) throw new NotReached(`seed ${seed}: the entrance never queued`);
      return { r, v, st };
    }, scan("an entrance queues behind a held-back visitor", [32]));
    const { r, v, st } = run;
    for (const w of st.onTheWay) { expect(w.held, "still held while on the way").toBe(true); expect(w.raised, "nothing raised while on the way").toBe(false); }
    const wasQueued = st.wasQueued;
    let atRaise = st.atRaise;
    expect(wasQueued, "the entrance queued").toBe(true);
    for (let i = 0; i < 40 && !st.atRaise && r.s.live.talkHold?.deferred?.includes(v); i++) await r.msg();
    atRaise = st.atRaise;
    // the talk may end first; either they came in and it was raised then, or nothing was raised at all
    if (atRaise) expect(atRaise).toEqual({ inside: true });
    else expect(r.s.live.talkHold?.deferredApproach?.[v] !== undefined || r.s.live.talkHold?.deferred?.includes(v) !== true).toBe(true);
  }, 900_000);
});
