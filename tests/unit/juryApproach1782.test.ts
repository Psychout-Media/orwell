import { describe, it, expect } from "vitest";
import { GameSessionRegistry } from "../../src/composition/registry";
import type { GameSessionAdapter } from "../../src/adapters/engine/GameSessionAdapter";
import type { AdvanceView, SubmitDecisionReq } from "../../src/ports/GameSession";
import { JURY_HOUSE_PACING } from "../../src/engine/juryHouseConstants";
import { PLAYER } from "../../src/domain/ids";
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
/** The test's own recount of a juror's lean: their bond ((trust + affinity) / 2) toward each houseguest in the field. Engine-side truth the test may read; the player never sees it. */
type Edges = { rel: { edge(a: string, b: string): { trust: number; affinity: number } } };
function leanOf(session: unknown, juror: string, field: string[]): Map<string, number> {
  const rel = (session as Edges).rel;
  return new Map(field.map((id) => { const e = rel.edge(juror, id); return [id, (e.trust + e.affinity) / 2]; }));
}
/** The claim the juror told the player, as the player's knowledge holds it (told-by the juror), or undefined. */
function claimHeld(sb: { engine: { knowledge: { knownTo(id: string): readonly { content: string; pathway?: string; confidence: number }[] } } }, juror: string, pickName: string) {
  return sb.engine.knowledge.knownTo(PLAYER).find((f) => f.pathway === `told-by:${juror}` && f.content.includes(`backing ${pickName}`));
}
const nominatorsOf = (digests: readonly { hoh: string | null; nominees: string[]; replacement?: string; saved?: string; evictee: string | null }[] | undefined, juror: string): Set<string> =>
  new Set((digests ?? []).filter((d) => d.hoh && (d.nominees.includes(juror) || d.replacement === juror || d.saved === juror || d.evictee === juror)).map((d) => d.hoh!));

const LINE = "- A JUROR COMES OVER";
interface Seen { pickName?: string; claim?: { content: string; confidence: number }; arrivalInSamePrompt?: boolean; finalThree?: boolean; day: number; who: string; why?: string; pick?: string; line: string; bearing: string; after: boolean; newcomersToday: string[]; field: string[]; pickSeen?: number; nextSeen?: number }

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
        // The pick, recounted here: the juror's own lean, never toward a houseguest who nominated them.
        const noms = nominatorsOf(live.weekDigests, a.who);
        const counts = leanOf(sb.session, a.who, field.filter((id) => !noms.has(id)));
        const pickName = a.pick ? st.house.find((h) => h.id === a.pick)!.name : "";
        if (a.pick) expect(noms.has(a.pick), "never a houseguest who nominated the juror").toBe(false);
        const others = [...counts].filter(([id]) => id !== a.pick).map(([, c]) => c);
        seen.push({ ...(a.pick ? { pickName } : {}), arrivalInSamePrompt: promptText.includes(`${st.house.find((h) => h.id === a.who)?.name ?? "\u0000"} has just joined the jury house`), ...(a.why === "news" && !(live.voteRecord ?? []).some((r) => r.evictee === a.who) ? { finalThree: true } : {}), day: a.day, who: a.who, ...(a.why ? { why: a.why } : {}), ...(a.pick ? { pick: a.pick } : {}), line, bearing: jurors.find((j) => j.id === a.who)!.bearing, after: after.has(a.who),
          newcomersToday: friendly.filter((j) => after.has(j.id) && !(before.newsCame ?? []).includes(j.id) && live.juryPacing?.seen?.[j.id] !== undefined && ((live.weekDigests ?? []).filter((d) => d.evictee === j.id).at(-1)?.week ?? live.week) >= live.week - 1).map((j) => j.id), field,
          ...(a.pick ? { pickSeen: counts.get(a.pick) ?? 0, nextSeen: Math.max(0, ...others) } : {}) });
      }
    }
    const v = sb.session.advanceGame();
    if (v.pending) resolve(sb.session, v.pending);
    if (v.finished) break;
  }
  for (const x of seen) if (x.why === "lobby") { const held = claimHeld(sb as never, x.who, x.pickName!); if (held) x.claim = { content: held.content, confidence: held.confidence }; }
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
          expect(x.pickSeen!, "the juror leans to them").toBeGreaterThanOrEqual(JURY_HOUSE_PACING.pickBond);
          expect(x.nextSeen! - x.pickSeen!, "their top, or within the stickiness margin of it").toBeLessThanOrEqual(JURY_HOUSE_PACING.pickLead + 1e-9);
          expect(x.line).toMatch(/wanting to tell the player who they're backing to win \(name nobody yet/);
          expect(x.line, "the pick is never named on the approach: only the talk hands it over, when it is recorded").not.toContain(x.pickName!);
          expect(x.line, "the narrator is handed the claim, never a number").not.toMatch(/(?<!npc:)\b\d/);
          expect(x.claim, "the advance-only driver never talks with a juror: no claim is recorded").toBeUndefined();
        } else {
          plain++;
          expect(x.line).not.toMatch(/fresh from the house|backing/);
        }
      }
    }
    console.log(`JURY-APPROACH seeds=${SEEDS.length} seatedGames=${seatedGames} news=${news} (no-ballot evictees ${f3news}) lobby=${lobby} plain=${plain}`);
    expect(seatedGames).toBeGreaterThan(0);
    expect(news, "a newcomer comes over with news in play").toBeGreaterThan(0);
    expect(lobby, "a juror says who they're backing").toBeGreaterThan(0);
  }, 900_000);

  it("in a played season (the player in the house's rooms, NPC scenes around them), a juror comes over to say who they're backing, in about 1 approach in 5 or more", async () => {
    let lobby = 0, approaches = 0;
    for (const seed of [3, 4]) {
      const days = new Set<number>();
      await playMixGame(seed, 6000, { advanceEvery: 6, stopWhenFinished: true, onStep: (raw) => {
        const s = raw as GameSessionAdapter;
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
        const counts = leanOf(s, a.who, field);
        const mine = counts.get(a.pick!) ?? 0;
        expect(mine).toBeGreaterThanOrEqual(JURY_HOUSE_PACING.pickBond);
        for (const [id, c] of counts) if (id !== a.pick) expect(c - mine).toBeLessThanOrEqual(JURY_HOUSE_PACING.pickLead + 1e-9);
        expect(line).toMatch(/wanting to tell the player who they're backing to win \(name nobody yet/);
        expect(line).not.toContain(s.getGameState().house.find((h) => h.id === a.pick)!.name);
        expect(line).not.toMatch(/(?<!npc:)\b\d/);
      } });
    }
    console.log(`JURY-APPROACH played: approaches=${approaches} lobby=${lobby}`);
    expect(lobby / approaches, "about 1 approach in 5 or more says who they're backing").toBeGreaterThanOrEqual(0.2);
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
        expect(x.line).not.toMatch(/fresh from the house|backing/);
      }
    }
  }, 900_000);

  it("the pick is the juror's own lean, told as a claim: no number reaches the narrator or the player, and never a houseguest who nominated or evicted them", () => {
    let sb = new GameSessionRegistry().sandboxFor(`ja${n++}`);
    for (let seed = 1; seed <= 40; seed++) {
      sb = new GameSessionRegistry().sandboxFor(`ja${n++}`);
      sb.session.createCharacter({ playerName: "P", seed });
      for (let i = 0; i < 9000 && sb.session.getGameState().player?.status !== "jury"; i++) { const v = sb.session.advanceGame(); if (v.pending) resolve(sb.session, v.pending); if (v.finished) break; }
      if (sb.session.getGameState().player?.status === "jury" && sb.session.snapshot().live!.active.length >= 3) break;
    }
    const st = sb.session.getGameState();
    expect(st.player?.status).toBe("jury");
    const live = sb.session.snapshot().live!;
    const adapter = sb.session as never as { jurorPick(j: string): string | undefined };
    const rel = (sb.session as never as Edges).rel;
    const set = (a: string, b: string, v: number): void => { Object.assign(rel.edge(a, b), { trust: v, affinity: v }); };
    const juror = st.juryHouse!.jurors[0]!.id;
    const noms = nominatorsOf(live.weekDigests, juror);
    const pool = live.active.filter((id) => !noms.has(id) && id !== live.hoh);
    expect(pool.length).toBeGreaterThanOrEqual(2);
    const [friend, bystander] = [pool[0]!, pool[1]!];
    for (const id of live.active) set(juror, id, 0.25);
    expect(adapter.jurorPick(juror), "edges at the untouched baseline: no lean, no pick").toBeUndefined();
    set(juror, friend, 0.6); set(juror, bystander, 0.6);
    expect(adapter.jurorPick(juror), "a dead heat at the top is no lean (never settled by id order)").toBeUndefined();
    set(juror, bystander, 0.25);
    expect(adapter.jurorPick(juror), "the houseguest they lean to most").toBe(friend);
    // Sticky: once they have said the friend, a near-equal rival does not flip it; a clear new favourite does.
    const cS = sb.session.snapshot(); cS.live!.juryPacing = { ...(cS.live!.juryPacing ?? {}), lobbied: { [juror]: friend } }; sb.session.restore(cS);
    set(juror, bystander, 0.63);
    expect(adapter.jurorPick(juror), "a near-equal rival does not flip who they back").toBe(friend);
    set(juror, bystander, 0.7);
    expect(adapter.jurorPick(juror), "a clear new favourite does").toBe(bystander);
    set(juror, bystander, 0.25);
    const cS2 = sb.session.snapshot(); delete cS2.live!.juryPacing!.lobbied; sb.session.restore(cS2);
    const hoh = pool.find((id) => id !== friend && id !== bystander) ?? live.active.find((id) => id !== friend && id !== bystander)!;
    for (const id of live.active) set(juror, id, 0.25);
    set(juror, hoh, 0.9);
    expect(adapter.jurorPick(juror)).toBe(hoh);

    // Told, not read: when the juror comes over to say it, the player holds it as the juror's claim, and the narrator's line carries the name only.
    const cA = sb.session.snapshot();
    cA.live!.juryPacing = { seen: Object.fromEntries(st.juryHouse!.jurors.map((j) => [j.id, 0])), newsCame: st.juryHouse!.jurors.map((j) => j.id) };
    cA.live!.mannerByEvictee = { ...(cA.live!.mannerByEvictee ?? {}), [juror]: { [PLAYER]: { respected: true } } as never }; // warm toward the player
    sb.session.restore(cA);
    for (const j of st.juryHouse!.jurors) if (j.id !== juror) for (const id of live.active) set(j.id, id, 0.25);
    const line = sb.session.getMomentPrompt({}).systemPrompt.split("\n").find((l) => l.startsWith(LINE));
    const a = sb.session.snapshot().live!.juryPacing?.approach;
    expect(a?.who).toBe(juror);
    expect(a?.why).toBe("lobby");
    const hohName = st.house.find((h) => h.id === hoh)!.name;
    expect(line).toMatch(/wanting to tell the player who they're backing to win \(name nobody yet/);
    expect(line, "the pick is never named before the talk records it").not.toContain(hohName);
    expect(line!.replace(/npc:\d+/g, ""), "no number crosses").not.toMatch(/\d/);
    expect(claimHeld(sb as never, juror, hohName), "a read tells nothing: a prompt built but never played leaves no claim").toBeUndefined();
    sb.session.getMomentPrompt({});
    expect(claimHeld(sb as never, juror, hohName), "nor a second read of the same beat").toBeUndefined();
    // An unrelated commit tells nothing (a write-back, another window's turn).
    (sb.session as never as { persist(): void }).persist();
    expect(claimHeld(sb as never, juror, hohName), "an unrelated commit tells nothing").toBeUndefined();
    const other = st.juryHouse!.jurors.find((j) => j.id !== juror);
    if (other) { sb.session.askJuror(other.id); expect(claimHeld(sb as never, juror, hohName), "nor a talk with another juror").toBeUndefined(); }
    // The pick left the game since the approach was shown (evicted): the talk tells nothing.
    const cP = sb.session.snapshot();
    const cE = sb.session.snapshot(); cE.live!.active = cE.live!.active.filter((id) => id !== hoh); sb.session.restore(cE);
    expect(sb.session.askJuror(juror)?.backing, "a pick no longer in the game is never told").toBeUndefined();
    expect(claimHeld(sb as never, juror, hohName)).toBeUndefined();
    sb.session.restore(cP);
    const res = sb.session.askJuror(juror, undefined, "talk-1"); // the player talks with the juror who came over
    expect(sb.session.askJuror(juror, undefined, "talk-1")?.backing, "a retry under the same key hands the same claim back").toBe(res?.backing);
    const held = claimHeld(sb as never, juror, hohName);
    expect(res?.backing, "the talk hands back exactly the claim recorded, to voice (whether or not they also share a fact)").toBe(held?.content);
    expect(held, "the player's journal holds the juror's claim once they talk").toBeDefined();
    expect(sb.session.askJuror(juror)?.backing, "a second talk hands nothing back").toBeUndefined();
    expect(sb.engine.knowledge.knownTo(PLAYER).filter((f) => f.pathway === `told-by:${juror}` && f.content.includes(`backing ${hohName}`)).length, "told once").toBe(1);
    expect(sb.session.snapshot().live!.juryPacing?.approach?.told, "kept in the saved state").toBe(true);
    const brief = (sb.session as never as { jurorBriefFor(f: string[]): Array<{ finalist: { id: string }; heard: string[] }> | undefined }).jurorBriefFor([hoh]);
    expect(brief?.find((b) => b.finalist.id === hoh)?.heard.some((h) => h.includes(`backing ${hohName}`)), "the claim reaches the informed juror-vote card").toBe(true);
    expect(held!.confidence).toBeLessThan(1);
    expect(held!.content).not.toMatch(/\d|trust|affinity/);
    // The engine-wide Vault-wall check: no edge value is in the claim or the player's view.
    expect(JSON.stringify(sb.session.getGameState())).not.toMatch(/"(trust|affinity|threat)"/);

    // Never a houseguest who nominated the juror, however often the player saw them warm together: plant the public nomination record (that week's HOH named the juror).
    const core = sb.session.snapshot();
    core.live!.weekDigests = [...(core.live!.weekDigests ?? []), { week: 99, hoh, nominees: [juror, bystander], vetoHolder: null, vetoUsed: false, evictee: null, juryCount: 0 }];
    sb.session.restore(core);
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
    expect(adapter.jurorPick(juror), "a new week's HOH the juror leans to is a fair pick").toBe(hoh);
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
