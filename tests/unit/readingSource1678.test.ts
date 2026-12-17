import { describe, it, expect } from "vitest";
import { GameSessionRegistry } from "../../src/composition/registry";
import type { GameSessionAdapter } from "../../src/adapters/engine/GameSessionAdapter";
import { PLAYER } from "../../src/domain/ids";
import type { RelationshipModel } from "../../src/engine/relationships";
import type { SourceAsk } from "../../src/engine/sourceAsk";

/**
 * ORW-1678 (0151 follow-up): the turn's reading says what the player did about a source; the engine reads no words for it when the reading is given. An ask and an answer in words that
 * no phrase list would catch still land; a message the reading calls neither does nothing even when its words match a phrase; with no reading (or the switch off) the words still read. Roles only.
 */
type Priv = { presence: Map<string, string>; claimSourceNote: string | null; live: { playedGame?: boolean; sourceAsks?: SourceAsk[]; week: number } };
const SENTINEL = "Zzsentinelsrcname";
function season(seed: number) {
  const s = new GameSessionRegistry().sandboxFor(`orw1678-${seed}-${Math.random()}`).session as GameSessionAdapter;
  s.setNpcBeliefsEnabled(true);
  s.setCoverSlipsEnabled(true);
  s.createCharacter({ playerName: "P", seed });
  const p = s as unknown as Priv;
  p.live.playedGame = true;
  const [teller, asker, subj] = s.livingIds().filter((i) => i !== PLAYER) as [string, string, string];
  (s as unknown as { house: { npcs: Array<{ id: string; name: string }> } }).house.npcs.find((n) => n.id === teller)!.name = SENTINEL;
  s.tellClaim({ speaker: teller, listener: PLAYER, kind: "going-after", subject: subj, object: asker, isTrue: true, intent: "inform" });
  for (const id of [teller, asker, subj]) p.presence.set(id, p.presence.get(PLAYER)!);
  (s as unknown as { rel: RelationshipModel }).rel.edge(asker, PLAYER).trust = 0.15;
  s.noteMessage({ messageId: `m-${seed}` });
  return { s, p, teller, asker, subj };
}
function asked() {
  for (let seed = 1; seed <= 80; seed++) {
    const c = season(seed);
    c.s.recordPlayerStatement({ to: c.asker, about: c.subj, kind: "going-after", object: c.asker });
    if ((c.p.live.sourceAsks ?? []).length > 0) return c;
  }
  throw new Error("no seed asked");
}

describe("ORW-1678 the reading's source ask and answer", () => {
  it("an answer the reading names lands as the same read, whatever the words (and a ruled-out name is not in it)", () => {
    const c = asked();
    c.s.resolvePlayerMove({ text: "Honestly it was somebody I trust, no more than that.", source: { kind: "answer", named: [c.teller] } });
    expect(c.p.live.sourceAsks![0]!.read).toBe("matches");
    const d = asked();
    d.s.resolvePlayerMove({ text: "Hard to say.", source: { kind: "answer", named: [], declined: true } });
    expect(d.p.live.sourceAsks![0]!.read).toBe("dodged");
    const e = asked();
    const other = e.s.livingIds().find((i) => i !== PLAYER && i !== e.teller && i !== e.asker)!;
    e.s.resolvePlayerMove({ text: "Not the first one you would think of.", source: { kind: "answer", named: [other] } });
    expect(e.p.live.sourceAsks![0]!.read).toBe("contradicted");
  });
  it("a message the reading calls neither is no answer, even with the teller's name in it; with no reading nothing is read (no text reader remains)", () => {
    const c = asked();
    c.s.resolvePlayerMove({ text: `${SENTINEL} told me.`, source: { kind: "none" } });
    expect(c.p.live.sourceAsks![0]!.read).toBeUndefined();
    const d = asked();
    d.s.resolvePlayerMove({ text: `${SENTINEL} told me.` });
    expect(d.p.live.sourceAsks![0]!.read).toBeUndefined();
  });
  it("an ask the reading makes is answered by the engine whatever the words; one it does not make is not, even for the old phrase", () => {
    const c = season(1);
    c.s.resolvePlayerMove({ text: "Hm, where did you pick that up, then?", source: { kind: "ask", who: [] } });
    expect(c.p.claimSourceNote, "the reading's ask is disposed").toBeTruthy();
    const d = season(1);
    d.s.resolvePlayerMove({ text: "Who told you that?", source: { kind: "none" } });
    expect(d.p.claimSourceNote, "the reading ran and called it nothing").toBeNull();
    const e = season(1);
    e.s.resolvePlayerMove({ text: "Who told you that?" });
    expect(e.p.claimSourceNote, "no reading: no text reader, nothing is disposed").toBeNull();
  });
  it("the switch off reads nothing, even when a reading is given (no text reader remains)", () => {
    const c = asked();
    c.s.setReadingSourceEnabled(false);
    c.s.resolvePlayerMove({ text: `${SENTINEL} told me.`, source: { kind: "answer", named: [c.teller] } });
    expect(c.p.live.sourceAsks![0]!.read).toBeUndefined();
  });
});
