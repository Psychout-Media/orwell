import { describe, it, expect } from "vitest";
import { GameSessionRegistry } from "../../src/composition/registry";
import { McpServer } from "../../src/adapters/mcp/McpServer";
import { PLAYER } from "../../src/domain/ids";
import { GameSessionAdapter } from "../../src/adapters/engine/GameSessionAdapter";
import { advancePremiere } from "../support/premiereAdvance";
import { resolvePending } from "../../features/support/answerPending";

/**
 * ORW-1573 (the 11-28 shape): two toasts released, ONE reply voices the whole circle, and the engine then released every one of those houseguests again, so they toasted twice. A toast the player was shown is
 * written back (`recordToastsShown`, over the MCP boundary) and that houseguest is never released again. The player's own slot is never taken by it. Roles only.
 */
let n = 0;
function circle(seed: number) {
  const sb = new GameSessionRegistry().sandboxFor(`t1573-${n++}`);
  sb.session.setPremiereEntrancesEnabled(true);
  sb.session.createCharacter({ playerName: "The Player", seed });
  for (let i = 0; i < 40 && sb.session.premiereIntros()?.entrance?.stage === "entrances"; i++) sb.session.advanceGame();
  const server = new McpServer("player", { player: sb.player, admin: sb.admin, summary: sb.summary, commands: sb.commands, session: sb.session });
  return { sb, server };
}
type Detail = { speakers?: Array<string | { id: string; name: string; isPlayer?: boolean }>; closed?: boolean };
const releasedIn = (v: { event?: { detail?: unknown } | null }) => ((v.event?.detail as Detail | undefined)?.speakers ?? []).filter((x): x is { id: string; name: string; isPlayer?: boolean } => typeof x !== "string");

describe("ORW-1573: a toast shown ahead of its release is never released again", () => {
  for (const seed of [41, 44]) {
    it(`seed ${seed}: two released, one reply voices the whole circle; every houseguest toasts exactly once and the player keeps their turn`, async () => {
      const { sb, server } = circle(seed);
      const toasts = new Map<string, number>();
      let playerTurns = 0;
      const release = () => {
        const v = sb.session.advanceGame();
        for (const x of releasedIn(v)) if (x.isPlayer) playerTurns++; else toasts.set(x.name, (toasts.get(x.name) ?? 0) + 1);
        return v;
      };
      while (toasts.size < 2) release();
      const everyone = sb.session.premiereIntros()!.entrance!.arrivedNames!;
      const ahead = everyone.filter((name) => !toasts.has(name));
      const seqBefore = sb.session.snapshot().beatSeq;
      const res = (await server.callTool("recordToastsShown", { names: [...everyone, "The Player", "The host"] })) as { recorded: number };
      expect(res.recorded).toBe(ahead.length);
      for (const name of ahead) toasts.set(name, (toasts.get(name) ?? 0) + 1);
      expect(sb.session.snapshot().beatSeq, "no beat moves for a write-back").toBe(seqBefore);
      expect(((await server.callTool("recordToastsShown", { names: ahead })) as { recorded: number }).recorded).toBe(0);
      for (let i = 0; i < 40 && sb.session.premiereIntros()?.entrance?.stage === "toast"; i++) release();
      expect(sb.session.premiereIntros()?.entrance?.stage).toBe("done");
      expect([...toasts.values()].every((c) => c === 1), JSON.stringify([...toasts])).toBe(true);
      expect(toasts.size).toBe(everyone.length);
      expect(playerTurns).toBe(1);
      expect(sb.session.snapshot().live!.premiereEntrance!.toastShown).not.toContain(PLAYER);
    });
  }

  for (const seed of [41, 44]) {
    it(`seed ${seed} (slice 3): toasts shown during the entrances count only for houseguests who have walked in, and those are never released at the circle`, async () => {
      const sb = new GameSessionRegistry().sandboxFor(`t1573-${n++}`);
      sb.session.setPremiereEntrancesEnabled(true);
      sb.session.createCharacter({ playerName: "The Player", seed });
      const server = new McpServer("player", { player: sb.player, admin: sb.admin, summary: sb.summary, commands: sb.commands, session: sb.session });
      const ent = () => sb.session.premiereIntros()!.entrance!;
      for (let i = 0; i < 40 && (ent().arrivedNames!.length < 5 || !ent().playerInside); i++) sb.session.advanceGame();
      expect(ent().stage).toBe("entrances");
      const inside = [...ent().arrivedNames!];
      const pe = sb.session.snapshot().live!.premiereEntrance!;
      const outsideIds = pe.order.slice(pe.arrived).filter((id) => id !== PLAYER);
      expect(outsideIds.length).toBeGreaterThan(0);
      const allNames = (sb.session.snapshot().house!.npcs as Array<{ id: string; name: string }>);
      const outside = outsideIds.map((id) => allNames.find((h) => h.id === id)!.name);
      const seqBefore = sb.session.snapshot().beatSeq;
      const res = (await server.callTool("recordToastsShown", { names: [...inside, ...outside, "The Player"] })) as { recorded: number };
      expect(res.recorded, "only those inside count").toBe(inside.length);
      expect(sb.session.snapshot().beatSeq, "no beat moves for a write-back").toBe(seqBefore);
      expect(sb.session.snapshot().live!.premiereEntrance!.toastShown).not.toContain(PLAYER);
      for (const id of outsideIds) expect(sb.session.snapshot().live!.premiereEntrance!.toastShown).not.toContain(id);
      const toasts = new Map<string, number>(inside.map((x) => [x, 1]));
      let playerTurns = 0;
      for (let i = 0; i < 80 && ent().stage !== "done"; i++) {
        const v = sb.session.advanceGame();
        for (const x of releasedIn(v)) if (x.isPlayer) playerTurns++; else toasts.set(x.name, (toasts.get(x.name) ?? 0) + 1);
      }
      expect(ent().stage).toBe("done");
      expect([...toasts.entries()].filter(([, c]) => c !== 1), "every houseguest toasts exactly once").toEqual([]);
      for (const name of outside) expect(toasts.get(name), `${name} had not walked in, so is still released`).toBe(1);
      expect(toasts.size).toBe(ent().arrivedNames!.length);
      expect(playerTurns).toBe(1);
    });
  }

  it("slice 3, a played game: a houseguest whose toast was shown during the entrances is still introduced once when the circle is called", async () => {
    const reg = new GameSessionRegistry().sandboxFor(`t1573-${n++}`);
    const s = reg.session as GameSessionAdapter;
    s.setPremiereEntrancesEnabled(true); s.setBedRushEnabled(true); s.setHouseTourEnabled(true); s.setMeetTheCastEnabled(true);
    s.createCharacter({ playerName: "The Player", seed: 7 });
    s.noteMessage({ messageId: "m1" });
    const pe = () => s.snapshot().live!.premiereEntrance!;
    for (let i = 0; i < 40 && (pe().arrived < 6 || pe().arrived <= pe().playerPos); i++) advancePremiere(s);
    expect(pe().stage).toBe("entrances");
    const inside = s.premiereIntros()!.entrance!.arrivedNames!;
    expect((s.recordToastsShown({ names: inside })).recorded).toBe(inside.length);
    expect(pe().introduced, "nobody is introduced before the circle").toBeUndefined();
    for (let i = 0; i < 40 && pe().stage === "entrances"; i++) advancePremiere(s);
    expect(pe().stage).toBe("toast");
    expect(pe().introduced!.length, "the shown toasts are introduced as the circle arms").toBe(inside.length);
    for (let i = 0; i < 40 && pe().stage === "toast"; i++) { const v = advancePremiere(s); if (v.pending) resolvePending(v.pending, (req) => void s.submitDecision(req)); }
    const intro = pe().introduced!;
    expect(new Set(intro).size, "no one twice").toBe(intro.length);
    expect([...intro].sort()).toEqual([...pe().order].sort());
  });

  it("slice 3, the knowledge wall: a toast recorded before the player has walked in is not the player's (not a witness, not journal-visible); after the player walks in it is", async () => {
    let checked = 0;
    for (const seed of [41, 44, 3, 5, 7, 9, 11, 13]) {
      const sb = new GameSessionRegistry().sandboxFor(`t1573-${n++}`);
      sb.session.setPremiereEntrancesEnabled(true);
      sb.session.createCharacter({ playerName: "The Player", seed });
      const pe = () => sb.session.snapshot().live!.premiereEntrance!;
      if (pe().playerPos < 2) continue; // the player walks in too early for a houseguest to be inside before them
      for (let i = 0; i < 40 && pe().arrived < 2; i++) sb.session.advanceGame();
      expect(pe().arrived, "still before the player's walk-in").toBeLessThanOrEqual(pe().playerPos);
      const early = sb.session.premiereIntros()!.entrance!.arrivedNames![0]!;
      const inside = pe().order.slice(0, pe().arrived);
      expect(sb.session.recordToastsShown({ names: [early] }).recorded).toBe(1);
      const ev = sb.engine.events.queryAll().find((e) => e.content === `${early} gives a toast`)!;
      expect(ev, "the toast is recorded").toBeDefined();
      expect(ev.witnessSet, "the player was not there").not.toContain(PLAYER);
      expect([...ev.witnessSet].sort(), "the witnesses are those inside at the time").toEqual([...inside].sort());
      expect(JSON.stringify(sb.player.getVisibleState()), "not in the player's knowledge").not.toContain(`${early} gives a toast`);
      for (let i = 0; i < 40 && pe().arrived <= pe().playerPos; i++) sb.session.advanceGame();
      expect(pe().stage).toBe("entrances");
      const later = sb.session.premiereIntros()!.entrance!.arrivedNames!.find((x) => x !== early)!;
      expect(sb.session.recordToastsShown({ names: [later] }).recorded).toBe(1);
      const ev2 = sb.engine.events.queryAll().find((e) => e.content === `${later} gives a toast`)!;
      expect(ev2.witnessSet, "after walking in, the player is a witness").toContain(PLAYER);
      expect(JSON.stringify(sb.player.getVisibleState()), "and it is the player's knowledge").toContain(`${later} gives a toast`);
      checked++;
    }
    expect(checked, "the sample has seeds where houseguests walk in before the player").toBeGreaterThan(0);
  });

  it("ORW-1616: a held toast is told to who was in the room when it was voiced, not to a houseguest who walked in before the reply was confirmed", () => {
    let checked = 0;
    for (const seed of [41, 44, 3, 5, 7, 9]) {
      const sb = new GameSessionRegistry().sandboxFor(`t1573-${n++}`);
      sb.session.setPremiereEntrancesEnabled(true);
      sb.session.createCharacter({ playerName: "The Player", seed });
      const pe = () => sb.session.snapshot().live!.premiereEntrance!;
      for (let i = 0; i < 40 && pe().arrived < 2; i++) sb.session.advanceGame();
      if (pe().stage !== "entrances") continue;
      const early = sb.session.premiereIntros()!.entrance!.arrivedNames![0]!;
      const before = pe().arrived;
      sb.session.recordToastsShown({ names: [early], phase: "draft" });
      for (let i = 0; i < 60 && pe().arrived < before + 2 && pe().stage === "entrances"; i++) sb.session.advanceGame(); // past the player's own walk-in, to the next houseguest
      if (pe().arrived < before + 2) continue;
      const late = pe().order[pe().arrived - 1]!;
      if (late === PLAYER) continue;
      sb.session.recordToastsShown({ names: [early] });
      const ev = sb.engine.events.queryAll().find((e) => e.content === `${early} gives a toast`)!;
      expect(ev, "the held toast is told once the reply confirms it").toBeDefined();
      expect(ev.witnessSet, "someone who walked in after it was voiced did not hear it").not.toContain(late);
      checked++;
    }
    expect(checked, "at least one seed walks a houseguest in between the draft and its confirmation").toBeGreaterThan(0);
  });

  it("ORW-1616: a houseguest held back by a draft reading is told only when the shown reply confirms them, and released again (toasting once) when it does not", async () => {
    const { sb, server } = circle(41);
    const toasts = new Map<string, number>();
    const release = () => {
      const v = sb.session.advanceGame();
      for (const x of releasedIn(v)) if (!x.isPlayer) toasts.set(x.name, (toasts.get(x.name) ?? 0) + 1);
      return v;
    };
    while (toasts.size < 2) release();
    const ahead = sb.session.premiereIntros()!.entrance!.arrivedNames!.filter((name) => !toasts.has(name));
    const [kept, cut] = ahead;
    const toasted = () => sb.session.snapshot().live!.premiereEntrance!.toastShown ?? [];
    const told = (name: string) => sb.engine.events.queryAll().filter((e) => e.content === `${name} gives a toast`).length;
    // the draft: both held back from the release, nothing told (no event, no introduction)
    const draft = (await server.callTool("recordToastsShown", { names: [kept, cut], phase: "draft" })) as { recorded: number };
    expect(draft.recorded).toBe(2);
    expect(toasted().length, "a held houseguest is not a toast shown (it neither closes the circle nor introduces them)").toBe(0);
    expect(sb.session.premiereIntros()!.entrance!.draftHeld).toBe(2);
    expect(told(kept) + told(cut), "a draft tells nothing").toBe(0);
    // the shown reply holds only one of them: that one is told, the other is let go
    const fin = (await server.callTool("recordToastsShown", { names: [kept] })) as { recorded: number; retracted?: number };
    expect(fin.retracted).toBe(1);
    expect(toasted().length).toBe(1);
    expect(sb.session.premiereIntros()!.entrance!.draftHeld, "nothing is held any more").toBeUndefined();
    expect([told(kept), told(cut)], "the confirmed one is told now, the one let go never").toEqual([1, 0]);
    // the one let go is released later and toasts once; the confirmed one is never released
    for (let i = 0; i < 40 && sb.session.premiereIntros()?.entrance?.stage === "toast"; i++) release();
    expect(toasts.get(kept) ?? 0, "shown ahead, never released").toBe(0);
    expect(toasts.get(cut), "let go, so it toasts once at its own release").toBe(1);
    // the guard: a toast kept in the final text stays recorded (a second final changes nothing)
    expect(((await server.callTool("recordToastsShown", { names: [kept] })) as { recorded: number }).recorded).toBe(0);
  });

  it("ORW-1616: a draft never closes the circle: with only held-back houseguests left the circle waits, and letting them go lets each toast once", async () => {
    const { sb, server } = circle(41);
    const toasts = new Map<string, number>();
    const release = () => {
      const v = sb.session.advanceGame();
      for (const x of releasedIn(v)) if (!x.isPlayer) toasts.set(x.name, (toasts.get(x.name) ?? 0) + 1);
      return v;
    };
    while (toasts.size < 2) release();
    const everyone = sb.session.premiereIntros()!.entrance!.arrivedNames!;
    const rest = everyone.filter((name) => !toasts.has(name));
    expect(((await server.callTool("recordToastsShown", { names: rest, phase: "draft" })) as { recorded: number }).recorded).toBe(rest.length);
    for (let i = 0; i < 6; i++) release(); // only held-back houseguests remain (and the player's own slot): nobody is released to them and the circle does not close
    const stageNow = sb.session.premiereIntros()?.entrance?.stage;
    expect(["toast"], "a draft never closes the circle").toContain(stageNow);
    expect(rest.every((name) => !toasts.has(name)), "held back, so not released").toBe(true);
    const fin = (await server.callTool("recordToastsShown", { names: [] })) as { retracted?: number };
    expect(fin.retracted).toBe(rest.length);
    for (let i = 0; i < 60 && sb.session.premiereIntros()?.entrance?.stage === "toast"; i++) release();
    expect(sb.session.premiereIntros()?.entrance?.stage).toBe("done");
    expect(everyone.every((name) => toasts.get(name) === 1), JSON.stringify([...toasts])).toBe(true);
  });

  it("ORW-1616: a malformed phase is refused", async () => {
    const { server } = circle(41);
    await expect(server.callTool("recordToastsShown", { names: [], phase: "later" })).rejects.toThrow();
  });

  it("before the premiere or after the circle nothing is recorded, and a malformed call is refused", async () => {
    const sb = new GameSessionRegistry().sandboxFor(`t1573-${n++}`);
    sb.session.setPremiereEntrancesEnabled(true);
    expect(sb.session.recordToastsShown({ names: ["Anyone"] }), "before the premiere exists (no game yet)").toEqual({ recorded: 0 });
    sb.session.createCharacter({ playerName: "The Player", seed: 41 });
    const server = new McpServer("player", { player: sb.player, admin: sb.admin, summary: sb.summary, commands: sb.commands, session: sb.session });
    for (let i = 0; i < 80 && sb.session.premiereIntros()?.entrance?.stage !== "done"; i++) sb.session.advanceGame();
    expect(sb.session.premiereIntros()?.entrance?.stage).toBe("done");
    const names = (sb.session.snapshot().house!.npcs as Array<{ name: string }>).map((h) => h.name);
    expect(await server.callTool("recordToastsShown", { names })).toEqual({ recorded: 0 });
    await expect(server.callTool("recordToastsShown", { names: "everyone" })).rejects.toThrow();
  });

  it("ORW-1616: the circle does not close while a held-back houseguest is all that remains behind an absent one", () => {
    const { sb } = circle(41);
    const s = sb.session as unknown as { advanceGame(): { event?: { detail?: unknown } | null }; recordToastsShown(r: { names: string[]; phase?: string }): { recorded: number }; premiereIntros(): { entrance?: { arrivedNames?: string[] } } | null; snapshot(): { live?: { premiereEntrance?: { stage: string; order: string[]; toastShown?: string[]; spoke: string[]; toastDraft?: string[] } } } };
    const pe = () => s.snapshot().live!.premiereEntrance!;
    let guard = 0;
    while (pe().stage === "toast" && (pe().toastShown?.length ?? 0) + pe().spoke.length < 2 && guard++ < 10) s.advanceGame();
    const ahead = (s.premiereIntros()?.entrance?.arrivedNames ?? []).filter((_n, i) => i >= 0).slice(-2);
    expect(ahead.length).toBeGreaterThan(0);
    s.recordToastsShown({ names: ahead, phase: "draft" });
    expect(pe().toastDraft?.length ?? 0, "something is held").toBeGreaterThan(0);
    for (let i = 0; i < 40 && pe().stage === "toast"; i++) s.advanceGame();
    expect(pe().stage, "held houseguests keep the circle open").toBe("toast");
    s.recordToastsShown({ names: [] }); // the shown reply holds none of them: they are let go
    for (let i = 0; i < 80 && pe().stage === "toast"; i++) s.advanceGame();
    expect(pe().stage).toBe("done");
  });

  it("ORW-1625: with the others away, a houseguest held back by a draft reading keeps the circle open until the shown reply lets them go", () => {
    const { sb } = circle(41);
    const s = sb.session as unknown as { advanceGame(): unknown; recordToastsShown(r: { names: string[]; phase?: string }): { recorded: number }; premiereIntros(): { entrance?: { arrivedNames?: string[] } } | null; diaryAwayIds: () => string[]; snapshot(): { live?: { premiereEntrance?: { stage: string; order: string[]; toastShown?: string[]; spoke: string[]; toastDraft?: string[] } } } };
    const pe = () => s.snapshot().live!.premiereEntrance!;
    let guard = 0;
    while (pe().stage === "toast" && (pe().toastShown?.length ?? 0) + pe().spoke.length < 2 && guard++ < 10) s.advanceGame();
    const held = (s.premiereIntros()?.entrance?.arrivedNames ?? []).slice(-1);
    expect(held.length, "someone is ahead to be held").toBe(1);
    s.recordToastsShown({ names: held, phase: "draft" });
    const heldIds = pe().toastDraft ?? [];
    expect(heldIds.length).toBe(1);
    const away = pe().order.filter((id) => id !== "host" && !heldIds.includes(id) && !pe().spoke.includes(id) && id !== (sb.session.snapshot() as { playerId?: string }).playerId);
    expect(away.length, "there are others still to speak, so someone can be away").toBeGreaterThan(0);
    s.diaryAwayIds = () => away; // the absent houseguests are passed over, never released a toast
    for (let i = 0; i < 40 && pe().stage === "toast"; i++) s.advanceGame();
    expect(away.every((id) => pe().spoke.includes(id)), "the absent ones were passed").toBe(true);
    expect(pe().stage, "only the held-back houseguest remains: the circle waits for the shown reply").toBe("toast");
    s.recordToastsShown({ names: [] });
    for (let i = 0; i < 40 && pe().stage === "toast"; i++) s.advanceGame();
    expect(pe().stage).toBe("done");
  });
});
