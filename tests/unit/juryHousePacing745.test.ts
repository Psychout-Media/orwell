import { describe, it, expect } from "vitest";
import { GameSessionRegistry } from "../../src/composition/registry";
import type { GameSessionAdapter } from "../../src/adapters/engine/GameSessionAdapter";
import type { AdvanceView, SubmitDecisionReq } from "../../src/ports/GameSession";
import { JURY_HOUSE_PACING } from "../../src/engine/juryHouseConstants";

/**
 * ORW-745 (0129 leftovers) - the juror-player's jury house, paced like the show: a few talks a day (typed refusal past the cap, reset on a new day, persisted),
 * arrival news handed once, the since-you-left catch-up handed once and extended per day. Played through advanceGame only; roles only.
 */
let seq = 0;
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
/** A game stopped the moment the player sits on the jury with at least one other juror. */
function jurorGame() {
  for (let seed = 1; seed <= 120; seed++) {
    const sb = new GameSessionRegistry().sandboxFor(`jp${seq++}`);
    sb.session.createCharacter({ playerName: "P", seed });
    for (let i = 0; i < 8000; i++) {
      const v = sb.session.advanceGame();
      const st = sb.session.getGameState();
      if (st.player?.status === "jury" && (st.juryHouse?.jurors.length ?? 0) >= 1 && !v.pending) return sb;
      if (v.pending) resolve(sb.session, v.pending);
      if (v.finished) break;
    }
  }
  throw new Error("no seed seated the player on the jury");
}
type Sb = ReturnType<typeof jurorGame>;
const day = (sb: Sb): number => { const l = sb.session.snapshot().live!; return l.dayNumber ?? l.week; };
const prompt = (sb: Sb): string => sb.session.getMomentPrompt({}).systemPrompt;
/** Advance (resolving cards) until `done`, never past the finale card; false if the season ended first. */
function advanceUntil(sb: Sb, done: () => boolean): boolean {
  for (let i = 0; i < 4000; i++) {
    const v = sb.session.advanceGame();
    if (v.pending) { if (v.pending.kind === "juror-vote") return false; resolve(sb.session, v.pending); }
    if (done()) return true;
    if (v.finished) return false;
  }
  return false;
}

describe("ORW-745 (1) brisk: a few jury-house talks a day", () => {
  it("allows the day's talks, then a typed plain refusal that draws and moves nothing", () => {
    const sb = jurorGame();
    const j = sb.session.getGameState().juryHouse!.jurors[0]!.id;
    for (let i = 0; i < JURY_HOUSE_PACING.talksPerDay; i++) expect(sb.session.askJuror(j)!.refused).toBeUndefined();
    const r = sb.session.askJuror(j)!;
    expect(r).toMatchObject({ told: false, refused: "wrapped-up-for-the-day", reason: JURY_HOUSE_PACING.wrappedUpReason });
    expect(r.content).toBeUndefined();
    const before = JSON.stringify(sb.session.snapshot().live);
    sb.session.askJuror(j);
    expect(JSON.stringify(sb.session.snapshot().live), "a refused talk changes nothing").toBe(before);
  });
  it("persists across a save/restore, and a new in-game day resets it", () => {
    const sb = jurorGame();
    const j = sb.session.getGameState().juryHouse!.jurors[0]!.id;
    for (let i = 0; i < JURY_HOUSE_PACING.talksPerDay; i++) sb.session.askJuror(j);
    sb.session.restore(JSON.parse(JSON.stringify(sb.session.snapshot())));
    expect(sb.session.askJuror(j)!.refused).toBe("wrapped-up-for-the-day");
    const d0 = day(sb);
    expect(advanceUntil(sb, () => day(sb) !== d0 && sb.session.getGameState().player?.status === "jury"), "the season reaches another day with the player still a juror").toBe(true);
    const j2 = sb.session.getGameState().juryHouse!.jurors[0]!.id;
    expect(sb.session.askJuror(j2)!.refused).toBeUndefined();
  });
  it("the flag off (ORWELL_JURY_HOUSE_PACING=0): no cap, no news (the old behaviour)", () => {
    const sb = jurorGame();
    sb.session.setJuryHousePacingEnabled(false);
    const j = sb.session.getGameState().juryHouse!.jurors[0]!.id;
    for (let i = 0; i < JURY_HOUSE_PACING.talksPerDay + 3; i++) expect(sb.session.askJuror(j)!.refused).toBeUndefined();
    expect(prompt(sb)).not.toContain("THE HOUSE SINCE YOU LEFT");
  });
  it("a player who is not a juror gets null, as before", () => {
    const sb = new GameSessionRegistry().sandboxFor(`jp-act${seq++}`);
    sb.session.createCharacter({ playerName: "P", seed: 3 });
    sb.session.advanceGame();
    expect(sb.session.askJuror("nobody")).toBeNull();
  });
});

describe("ORW-745 (2)(3) news on arrival and the since-you-left catch-up, each handed once", () => {
  it("a new juror's arrival rides ONE beat's prompt (public facts), and the catch-up is public ceremony lines only", () => {
    const sb = jurorGame();
    const known = () => sb.session.getGameState().juryHouse!.jurors.map((x) => x.id);
    const start = new Set(known());
    const reached = advanceUntil(sb, () => known().some((id) => !start.has(id)));
    expect(reached, "another evictee joins the jury while the player is a juror").toBe(true);
    const arrivedId = known().find((id) => !start.has(id))!;
    const arrived = sb.session.getGameState().juryHouse!.jurors.find((x) => x.id === arrivedId)!;
    const p1 = prompt(sb);
    expect(p1).toContain("JURY HOUSE NEWS");
    expect(p1).toContain(`${arrived.name} has just joined the jury house`);
    expect(prompt(sb), "the same beat reads the same prompt").toContain("JURY HOUSE NEWS");
    // every catch-up line is a PUBLIC season line the record holds, and no hidden scene text rides in either line
    const events = sb.engine.events.queryAll();
    const hidden = events.filter((e) => e.hidden).map((e) => String(e.content)).filter((c) => c.trim().length >= 12);
    const block = [...p1.matchAll(/- (?:JURY HOUSE NEWS|THE HOUSE SINCE YOU LEFT)[^\n]*/g)].map((m) => m[0]).join("\n");
    for (const h of hidden) expect(block, "no hidden scene in the jury-house lines").not.toContain(h);
    // one beat on, the arrival is no longer news
    sb.session.advanceGame();
    expect(prompt(sb)).not.toContain(`${arrived.name} has just joined the jury house`);
  });
  it("the catch-up appears once the broadcast has shown something since the player left, and reads only public season lines", () => {
    const sb = jurorGame();
    let got = "";
    const found = advanceUntil(sb, () => { const m = /- THE HOUSE SINCE YOU LEFT[^\n]*/.exec(prompt(sb)); if (m) got = m[0]; return !!m; });
    expect(found, "a catch-up is handed while the player is a juror").toBe(true);
    const publicLines = sb.engine.events.queryAll().filter((e) => !e.hidden && String(e.id).startsWith("season:")).map((e) => String(e.content).trim().slice(0, 240));
    const lines = got.replace(/^[^:]*results[^:]*: /, "").split(" | ");
    expect(lines.length).toBeGreaterThan(0);
    for (const l of lines) expect(publicLines, `public line: ${l}`).toContain(l.trim());
  });
  it("a save without the pacing record is byte-identical to before (the record is absent until first used)", () => {
    const sb = jurorGame();
    expect(sb.session.snapshot().live!.juryPacing).toBeUndefined();
  });
});

describe("ORW-1390: a juror comes over on their own, within the day's talks", () => {
  const line = (text: string) => text.split("\n").find((l) => l.startsWith("- A JUROR COMES OVER")) ?? "";

  it("once a day, a warm or even juror; the same prompt repeats it, the next beat does not; the talk still counts", () => {
    const sb = jurorGame();
    const first = line(prompt(sb));
    expect(first, "a juror comes over").not.toBe("");
    const jurors = sb.session.getGameState().juryHouse!.jurors;
    const who = jurors.find((j) => first.includes(j.name))!;
    expect(["warm", "even"]).toContain(who.bearing);
    expect(line(prompt(sb)), "the same beat shows it again").toBe(first);
    for (let i = 0; i < JURY_HOUSE_PACING.talksPerDay; i++) expect(sb.session.askJuror(who.id)!.refused).toBeUndefined();
    expect(sb.session.askJuror(who.id)!.refused, "an approach adds no talk").toBe("wrapped-up-for-the-day");
    expect(line(prompt(sb)), "a later beat of the same day does not show it again").toBe("");
  });

  it("nobody comes over once the day's talks are used, or with the flag off", () => {
    const used = jurorGame();
    const j = used.session.getGameState().juryHouse!.jurors[0]!.id;
    for (let i = 0; i < JURY_HOUSE_PACING.talksPerDay; i++) used.session.askJuror(j);
    expect(line(prompt(used))).toBe("");
    const off = jurorGame();
    off.session.setJuryHousePacingEnabled(false);
    expect(line(prompt(off))).toBe("");
  });
});
