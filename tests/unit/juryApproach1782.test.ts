import { describe, it, expect } from "vitest";
import { GameSessionRegistry } from "../../src/composition/registry";
import type { GameSessionAdapter } from "../../src/adapters/engine/GameSessionAdapter";
import type { AdvanceView, SubmitDecisionReq } from "../../src/ports/GameSession";
import { JURY_HOUSE_PACING, JURY_PICK_SCENES, JURY_PICK_BREAKS } from "../../src/engine/juryHouseConstants";
import { PLAYER } from "../../src/domain/ids";
import { sceneKindOf, sceneOnlookers, scenePeople } from "../../src/domain/event";
import { playMixGame } from "../support/houseMixDriver";

/**
 * ORW-1782 (0129: jurors approach the player - "a new arrival with fresh news, a juror lobbying for their pick"). Played on the real path: advanceGame from casting to the crown, the moment
 * prompt read every beat once the player sits on the jury (that read is what drives the jury-house pacing). Roles only: player, juror, newcomer, houseguest, finalist.
 */
let n = 0;
function resolve(s: GameSessionAdapter, p: NonNullable<AdvanceView["pending"]>): void {
  const submit = (req: SubmitDecisionReq): void => void s.submitDecision(req);
  if (p.kind === "nominations") submit({ kind: "nominations", choice: [p.options[0]!.id, p.options[1]!.id] });
  else if (p.kind === "veto-decision") submit({ kind: "veto-decision", use: false });
  else if (p.kind === "replacement") submit({ kind: "replacement", replacement: p.options[0]!.id });
  else if (p.kind === "comp-intent") submit({ kind: "comp-intent", intent: "compete" });
  else if (p.kind === "comp-round") submit({ kind: "comp-round", intent: "compete" });
  else if (p.kind === "finale-statement") submit({ kind: "finale-statement", statement: "x" });
  else if (p.kind === "finale-answer") submit({ kind: "finale-answer", appeal: p.appeals![0]! });
  else if (p.kind === "juror-vote") submit({ kind: "juror-vote", vote: p.options[0]!.id });
  else if (p.kind === "exit-interview") submit({ kind: "exit-interview", vote: p.stances![0]! });
  else if (p.kind === "spectator-choice") submit({ kind: "spectator-choice", vote: "watch" });
  else if (p.kind === "finale-interview") submit({ kind: "finale-interview", vote: "gracious" });
  else submit({ kind: p.kind, vote: p.options[0]!.id } as never);
}
/** The test's own recount of a juror's pick evidence: warm scenes (by scene kind) the player witnessed, the people IN them only; never a houseguest who nominated the juror. */
function pickEvidence(events: readonly { hidden: boolean; type: string; interactionKind?: string; witnessSet: string[]; sceneParties?: string[]; houseLife?: { seenBy?: string[] }; initiator?: string }[], juror: string, field: string[]): Map<string, number> {
  const counts = new Map<string, number>();
  for (const e of events) {
    const kind = sceneKindOf(e);
    const warm = JURY_PICK_SCENES.has(kind);
    if (e.hidden || (!warm && !JURY_PICK_BREAKS.has(kind)) || !e.witnessSet.includes(PLAYER)) continue;
    const look = new Set(sceneOnlookers(e));
    const cast = new Set([...scenePeople(e), ...(e.initiator ? [e.initiator] : [])].filter((id) => !look.has(id)));
    if (cast.has(juror)) for (const id of cast) if (field.includes(id)) counts.set(id, warm ? (counts.get(id) ?? 0) + 1 : 0);
  }
  return counts;
}
const nominatorsOf = (digests: readonly { hoh: string | null; nominees: string[]; replacement?: string; saved?: string; evictee: string | null }[] | undefined, juror: string): Set<string> =>
  new Set((digests ?? []).filter((d) => d.hoh && (d.nominees.includes(juror) || d.replacement === juror || d.saved === juror || d.evictee === juror)).map((d) => d.hoh!));

const LINE = "- A JUROR COMES OVER";
interface Seen { arrivalInSamePrompt?: boolean; finalThree?: boolean; day: number; who: string; why?: string; pick?: string; line: string; bearing: string; after: boolean; newcomersToday: string[]; field: string[]; pickSeen?: number; nextSeen?: number }

/** One season to the crown; every approach the narrator was handed, with the state it was handed in. */
function play(seed: number, reasons: boolean): { seen: Seen[]; seated: boolean } {
  const sb = new GameSessionRegistry().sandboxFor(`ja${n++}`);
  sb.session.createCharacter({ playerName: "P", seed });
  sb.session.setJuryApproachReasonsEnabled(reasons);
  const seen: Seen[] = [];
  let seated = false;
  for (let i = 0; i < 9000; i++) {
    const st = sb.session.getGameState();
    if (st.player?.status === "jury") {
      seated = true;
      const before = structuredClone(sb.session.snapshot().live!.juryPacing ?? {});
      const promptText = sb.session.getMomentPrompt({}).systemPrompt;
      const line = promptText.split("\n").find((l) => l.startsWith(LINE));
      const live = sb.session.snapshot().live!;
      const a = live.juryPacing?.approach;
      if (line && a && !seen.some((x) => x.day === a.day)) {
        const jurors = st.juryHouse!.jurors;
        const order = live.evictionOrder;
        const after = new Set(order.slice(order.lastIndexOf(PLAYER) + 1));
        const friendly = jurors.filter((j) => j.bearing === "warm" || j.bearing === "even");
        const field = (live.finale?.finalists ?? live.active).filter((id) => id !== PLAYER && id !== a.who);
        // The pick, recounted here from the record: warm scenes the PLAYER witnessed with the juror in them.
        const noms = nominatorsOf(live.weekDigests, a.who);
        const counts = pickEvidence(sb.engine.events.queryAll() as never, a.who, field.filter((id) => !noms.has(id)));
        if (a.pick) expect(noms.has(a.pick), "never a houseguest who nominated the juror").toBe(false);
        const others = [...counts].filter(([id]) => id !== a.pick).map(([, c]) => c);
        seen.push({ arrivalInSamePrompt: promptText.includes(`${st.house.find((h) => h.id === a.who)?.name ?? "\u0000"} has just joined the jury house`), ...(a.why === "news" && !(live.voteRecord ?? []).some((r) => r.evictee === a.who) ? { finalThree: true } : {}), day: a.day, who: a.who, ...(a.why ? { why: a.why } : {}), ...(a.pick ? { pick: a.pick } : {}), line, bearing: jurors.find((j) => j.id === a.who)!.bearing, after: after.has(a.who),
          newcomersToday: friendly.filter((j) => after.has(j.id) && !(before.newsCame ?? []).includes(j.id) && live.juryPacing?.seen?.[j.id] !== undefined && ((live.weekDigests ?? []).filter((d) => d.evictee === j.id).at(-1)?.week ?? live.week) >= live.week - 1).map((j) => j.id), field,
          ...(a.pick ? { pickSeen: counts.get(a.pick) ?? 0, nextSeen: Math.max(0, ...others) } : {}) });
      }
    }
    const v = sb.session.advanceGame();
    if (v.pending) resolve(sb.session, v.pending);
    if (v.finished) break;
  }
  return { seen, seated };
}

describe("ORW-1782: a juror with fresh news or a pick to lobby for comes over (played to the crown)", () => {
  const SEEDS = Array.from({ length: 16 }, (_, i) => i + 1);
  it("the reason picks who comes over: a newcomer first, then a pick to lobby for; once a day, warm or even only, within the talks; voiced as engine truth", () => {
    let news = 0, lobby = 0, plain = 0, seatedGames = 0, f3news = 0;
    for (const seed of SEEDS) {
      const { seen, seated } = play(seed, true);
      if (seated) seatedGames++;
      expect(new Set(seen.map((x) => x.day)).size, "once a day").toBe(seen.length);
      const newsWho = new Set<string>();
      for (const x of seen) {
        expect(["warm", "even"], "only a warm or even juror comes over").toContain(x.bearing);
        if (x.newcomersToday.length > 0) expect(x.why, "a newcomer evicted this week or last, not yet come over, comes first").toBe("news");
        if (x.why === "news") {
          news++;
          if (x.finalThree) f3news++;
          expect(x.after, "news comes from a juror who joined after the player").toBe(true);
          expect(x.newcomersToday, "only while their news is fresh").toContain(x.who);
          expect(newsWho.has(x.who), "a newcomer brings their news once").toBe(false);
          newsWho.add(x.who);
          expect(x.line, "the news is handed: their public arrival line").toMatch(/fresh from the house with news \(voice only this public record: .+ was evicted in week \d+/);
          expect(x.line, "never re-announced as an arrival (ORW-745: news on one beat only)").not.toContain("has just joined");
          expect(x.arrivalInSamePrompt, "not on the beat their arrival is shown").toBe(false);
        } else if (x.why === "lobby") {
          lobby++;
          expect(x.field, "the pick is still in the game (a finalist, once there are finalists)").toContain(x.pick);
          expect(x.pick).not.toBe(PLAYER);
          expect(x.pickSeen!, "the player has seen them warm together").toBeGreaterThanOrEqual(JURY_HOUSE_PACING.pickScenes);
          expect(x.pickSeen! - x.nextSeen!, "clearly ahead of anyone else the player saw them with").toBeGreaterThanOrEqual(JURY_HOUSE_PACING.pickLead);
          expect(x.line).toMatch(/to talk up .+, the houseguest the player has seen them closest with \(an opinion they voice, never a vote\)/);
          expect(x.line).not.toMatch(/\d\.\d/);
        } else {
          plain++;
          expect(x.line).not.toMatch(/fresh from the house|to talk up/);
        }
      }
    }
    console.log(`JURY-APPROACH seeds=${SEEDS.length} seatedGames=${seatedGames} news=${news} (no-ballot evictees ${f3news}) lobby=${lobby} plain=${plain}`);
    expect(seatedGames).toBeGreaterThan(0);
    expect(news, "a newcomer comes over with news in play").toBeGreaterThan(0);
    // No lobbying is required here: these seasons give the player no social scenes, so the player has seen no juror be warm with anyone (the played seasons below do).
  }, 900_000);

  it("in a played season (the player in the house's rooms, NPC scenes around them), a juror comes over to lobby for the houseguest the player has seen them warmest with", async () => {
    let lobby = 0, approaches = 0;
    for (const seed of [3, 4]) {
      const days = new Set<number>();
      await playMixGame(seed, 6000, { advanceEvery: 6, stopWhenFinished: true, onStep: (raw) => {
        const s = raw as GameSessionAdapter;
        const record = (raw as never as { record: { events(): { hidden: boolean; type: string; witnessSet: string[]; initiator?: string }[] } }).record;
        if (s.getGameState().player?.status !== "jury") return;
        const line = s.getMomentPrompt({}).systemPrompt.split("\n").find((l) => l.startsWith(LINE));
        const live = s.snapshot().live!;
        const a = live.juryPacing?.approach;
        if (!line || !a || days.has(a.day)) return;
        days.add(a.day);
        approaches++;
        if (a.why !== "lobby") return;
        lobby++;
        const noms = nominatorsOf(live.weekDigests, a.who);
        expect(noms.has(a.pick!), "never a houseguest who nominated the juror").toBe(false);
        const field = (live.finale?.finalists ?? live.active).filter((id) => id !== PLAYER && id !== a.who && !noms.has(id));
        const counts = pickEvidence(record.events() as never, a.who, field);
        const mine = counts.get(a.pick!) ?? 0;
        expect(mine).toBeGreaterThanOrEqual(JURY_HOUSE_PACING.pickScenes);
        for (const [id, c] of counts) if (id !== a.pick) expect(mine - c).toBeGreaterThanOrEqual(JURY_HOUSE_PACING.pickLead);
        expect(line).toContain(`to talk up ${s.getGameState().house.find((h) => h.id === a.pick)!.name}, the houseguest the player has seen them closest with`);
      } });
    }
    console.log(`JURY-APPROACH played: approaches=${approaches} lobby=${lobby}`);
    expect(lobby, "a juror comes over to lobby for their pick in play").toBeGreaterThan(0);
  }, 1_800_000);

  it("a newcomer with no ballot record (the Final 3 HOH's lone eviction) still brings their news: the week comes from the public weekly record", () => {
    for (let seed = 1; seed <= 40; seed++) {
      const sb = new GameSessionRegistry().sandboxFor(`ja${n++}`);
      sb.session.createCharacter({ playerName: "P", seed });
      for (let i = 0; i < 9000; i++) {
        const v = sb.session.advanceGame();
        if (v.pending) resolve(sb.session, v.pending);
        if (v.finished) break;
        const st = sb.session.getGameState();
        const live = sb.session.snapshot().live!;
        if (st.player?.status !== "jury") continue;
        const order = live.evictionOrder;
        const newcomer = st.juryHouse!.jurors.find((j) => (j.bearing === "warm" || j.bearing === "even") && order.lastIndexOf(j.id) > order.lastIndexOf(PLAYER));
        if (!newcomer) continue;
        // As the lone eviction leaves it: no ballots for them, only the public digest line, written this week.
        const core = sb.session.snapshot();
        core.live!.voteRecord = (core.live!.voteRecord ?? []).filter((r) => r.evictee !== newcomer.id);
        core.live!.weekDigests = (core.live!.weekDigests ?? []).filter((d) => d.evictee !== newcomer.id).concat([{ week: core.live!.week - 1, hoh: null, nominees: [], vetoHolder: null, vetoUsed: false, evictee: newcomer.id, juryCount: 0 }]);
        core.live!.juryPacing = { seen: { [newcomer.id]: 0 } };
        sb.session.restore(core);
        const reason = (sb.session as never as { juryApproachReason(p: unknown, f: string[], r: number, seq: number): { who: string; why: string } | undefined }).juryApproachReason(sb.session.snapshot().live!.juryPacing, [newcomer.id], 0, 1);
        expect(reason).toEqual({ who: newcomer.id, why: "news" });
        return;
      }
    }
    throw new Error("no seed seated a newcomer after the player");
  }, 900_000);

  it("switched off: ORW-1390's daily approach only, no reason given", () => {
    for (const seed of SEEDS.slice(0, 6)) {
      const { seen } = play(seed, false);
      for (const x of seen) {
        expect(x.why).toBeUndefined();
        expect(x.line).not.toMatch(/fresh from the house|to talk up/);
      }
    }
  }, 900_000);

  it("the pick is the player's own knowledge: a hidden warm scene between a juror and a houseguest never makes them the pick", () => {
    // Plant only HIDDEN warm scenes between each juror and one houseguest still in the game: off-screen, the player not a witness. No juror may lobby for that houseguest on their strength.
    let sb = new GameSessionRegistry().sandboxFor(`ja${n++}`);
    for (let seed = 1; seed <= 40; seed++) {
      sb = new GameSessionRegistry().sandboxFor(`ja${n++}`);
      sb.session.createCharacter({ playerName: "P", seed });
      for (let i = 0; i < 9000 && sb.session.getGameState().player?.status !== "jury"; i++) { const v = sb.session.advanceGame(); if (v.pending) resolve(sb.session, v.pending); if (v.finished) break; }
      if (sb.session.getGameState().player?.status === "jury" && sb.session.snapshot().live!.active.length > 0) break;
    }
    const st = sb.session.getGameState();
    expect(st.player?.status).toBe("jury");
    const live = sb.session.snapshot().live!;
    const target = live.active[0]!;
    const adapter = sb.session as never as { jurorPick(j: string): string | undefined };
    const before = new Map(st.juryHouse!.jurors.map((j) => [j.id, adapter.jurorPick(j.id)]));
    let k = 0;
    for (const j of st.juryHouse!.jurors) for (let r = 0; r < 6; r++) sb.engine.events.record({ id: `zz-hidden-${k++}`, type: "bonding", initiator: j.id, witnessSet: [j.id, target], hidden: true, content: "off-screen" } as never);
    for (const j of st.juryHouse!.jurors) expect(adapter.jurorPick(j.id), "hidden scenes change no pick").toBe(before.get(j.id));

    // The player's own recorded scenes count (a conversation whose kind is bonding), by the people IN them: a bystander who only heard gets nothing.
    const juror = st.juryHouse!.jurors[0]!.id;
    const noms = nominatorsOf(live.weekDigests, juror);
    const pool = live.active.filter((id) => !noms.has(id));
    expect(pool.length).toBeGreaterThanOrEqual(2);
    const [friend, bystander] = [pool[0]!, pool[1]!];
    for (let r = 0; r < 30; r++) sb.engine.events.record({ id: `zz-seen-${k++}`, type: "conversation", interactionKind: "bonding", initiator: PLAYER, witnessSet: [PLAYER, juror, friend, bystander], sceneParties: [PLAYER, juror, friend], hidden: false, content: "a warm talk" } as never);
    expect(adapter.jurorPick(juror), "the player's own recorded scenes count").toBe(friend);
    const ev = pickEvidence(sb.engine.events.queryAll() as never, juror, pool);
    expect(ev.get(bystander) ?? 0, "a bystander is not one of the people in the scene").toBeLessThan(ev.get(friend)!);

    // A falling-out the player saw resets it: after a witnessed betrayal by the friend, the friend is no longer the pick.
    sb.engine.events.record({ id: `zz-break-${k++}`, type: "conversation", interactionKind: "betrayal", initiator: friend, witnessSet: [PLAYER, juror, friend], sceneParties: [juror, friend], hidden: false, content: "a betrayal" } as never);
    expect(adapter.jurorPick(juror), "a betrayal the player saw resets the count").not.toBe(friend);
    // ...a hidden betrayal (the player not there) changes nothing they know.
    const j2 = st.juryHouse!.jurors.find((x) => x.id !== juror);
    if (j2) {
      const p2 = adapter.jurorPick(j2.id);
      if (p2) { sb.engine.events.record({ id: `zz-hbreak-${k++}`, type: "conversation", interactionKind: "betrayal", initiator: p2, witnessSet: [j2.id, p2], hidden: true, content: "off-screen" } as never); expect(adapter.jurorPick(j2.id)).toBe(p2); }
    }

    // Never a houseguest who nominated the juror, however often the player saw them warm together: plant the public nomination record (that week's HOH named the juror).
    const hoh = pool.find((id) => id !== friend && id !== bystander)!;
    const core = sb.session.snapshot();
    core.live!.weekDigests = [...(core.live!.weekDigests ?? []), { week: 99, hoh, nominees: [juror, bystander], vetoHolder: null, vetoUsed: false, evictee: null, juryCount: 0 }];
    sb.session.restore(core);
    for (let r = 0; r < 90; r++) sb.engine.events.record({ id: `zz-nom-${k++}`, type: "conversation", interactionKind: "alliance", initiator: PLAYER, witnessSet: [PLAYER, juror, hoh], sceneParties: [PLAYER, juror, hoh], hidden: false, content: "a warm talk" } as never);
    expect(pickEvidence(sb.engine.events.queryAll() as never, juror, [hoh]).get(hoh), "seen far more often than anyone").toBeGreaterThan(60);
    expect(adapter.jurorPick(juror), "the HOH who nominated them is never their pick").not.toBe(hoh);
    // This week's HOH, before the week rolls onto the record: put the juror on the live block.
    const c1 = sb.session.snapshot();
    c1.live!.weekDigests = (c1.live!.weekDigests ?? []).filter((d) => d.week !== 99);
    c1.live!.hoh = hoh; c1.live!.nominees = [juror, bystander];
    sb.session.restore(c1);
    expect(adapter.jurorPick(juror), "nor this week's HOH who put them up, before the week is on the record").not.toBe(hoh);
    const c0 = sb.session.snapshot(); c0.live!.hoh = undefined; c0.live!.nominees = undefined; sb.session.restore(c0);
    // ...but not the NEXT week's HOH: last week's evictee stays on the live state after the roll, and once its digest is written it is not this week's.
    const cN = sb.session.snapshot();
    cN.live!.evictee = juror;
    cN.live!.weekDigests = [...(cN.live!.weekDigests ?? []), { week: 98, hoh: null, nominees: [], vetoHolder: null, vetoUsed: false, evictee: juror, juryCount: 0 }];
    cN.live!.hoh = hoh;
    sb.session.restore(cN);
    expect(adapter.jurorPick(juror), "a new week's HOH, seen warm with the juror, is a fair pick").toBe(hoh);
    const cM = sb.session.snapshot(); cM.live!.weekDigests = (cM.live!.weekDigests ?? []).filter((d) => d.week !== 98); cM.live!.hoh = undefined; cM.live!.evictee = undefined; sb.session.restore(cM);
    // The Final 4 lone voter who evicted them, in public.
    const cV = sb.session.snapshot();
    cV.live!.voteRecord = [...(cV.live!.voteRecord ?? []), { week: 97, evictee: juror, voteOf: { [hoh]: juror } }];
    sb.session.restore(cV);
    expect(adapter.jurorPick(juror), "nor the lone voter who evicted them at Final 4").not.toBe(hoh);
    const cW = sb.session.snapshot(); cW.live!.voteRecord = (cW.live!.voteRecord ?? []).filter((r) => r.week !== 97); sb.session.restore(cW);
    // A battle-back returnee evicted again: their OLD digest does not stand for the new eviction, so this week's HOH who evicted them alone is still excluded.
    // As the engine leaves it: the battle-back removed them from the eviction order, the new eviction pushed them once, and their week-1 digest is still on the record; the newest digest is someone else's.
    const cB = sb.session.snapshot();
    cB.live!.evictionOrder = [...cB.live!.evictionOrder.filter((x) => x !== juror), juror];
    cB.live!.weekDigests = [...(cB.live!.weekDigests ?? []).filter((d) => d.evictee !== juror), { week: 1, hoh: null, nominees: [], vetoHolder: null, vetoUsed: false, evictee: juror, juryCount: 0 }, { week: 2, hoh: null, nominees: [], vetoHolder: null, vetoUsed: false, evictee: bystander, juryCount: 0 }];
    cB.live!.evictee = juror; cB.live!.hoh = hoh; cB.live!.nominees = undefined;
    sb.session.restore(cB);
    expect(adapter.jurorPick(juror), "a returnee's old digest does not hide this week's lone eviction").not.toBe(hoh);
    expect((sb.session as never as { evictedWeek(id: string): number }).evictedWeek(juror), "and their news is this week's").toBe(sb.session.snapshot().live!.week);
    const cR = sb.session.snapshot(); cR.live!.evictee = undefined; cR.live!.hoh = undefined; sb.session.restore(cR);
    for (const variant of ["saved", "evictee"] as const) {
      const c2 = sb.session.snapshot();
      c2.live!.weekDigests = (c2.live!.weekDigests ?? []).filter((d) => d.week !== 99).concat([{ week: 99, hoh, nominees: [], vetoHolder: null, vetoUsed: variant === "saved", evictee: variant === "evictee" ? juror : null, juryCount: 0, ...(variant === "saved" ? { saved: juror } : {}) }]);
      sb.session.restore(c2);
      expect(adapter.jurorPick(juror), `nor the HOH who put them up before the veto saved them, or who evicted them alone (${variant})`).not.toBe(hoh);
    }
  }, 900_000);
});
