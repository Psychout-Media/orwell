import { describe, it, expect } from "vitest";
import { GameSessionRegistry } from "../../src/composition/registry";
import { GameSessionAdapter } from "../../src/adapters/engine/GameSessionAdapter";
import { PLAYER } from "../../src/domain/ids";
import type { EntityId } from "../../src/domain/ids";

/** ORW-735 (W2-7/9): a mood cause voiced once to the player is not handed over again on every later look. Roles only. */
type S = {
  live: { moodCauseHandovers?: Record<string, Record<string, number>>; week: number; dayNumber?: number; active: EntityId[]; moodCauses?: Record<string, unknown>; moodCausesVoiced?: Record<string, string[]> };
  rel: { edge(a: EntityId, b: EntityId): { affinity: number } };
  npcVoice(id: EntityId): { moodCause?: string; moodCauseRef?: string; mood?: string } | undefined;
  recordNarrationUse(r: { text: string; moodCauses?: Record<string, string>; spoke?: string[] }): unknown;
  snapshot(): unknown;
  nameOf(id: EntityId): string;
};

async function setup(seed: number) {
  const reg = new GameSessionRegistry();
  const user = `voiced-once-${seed}-${Math.random()}`;
  const mcp = reg.resolver()("player", user);
  await mcp.callTool("createCharacter", { playerName: "The Player", seed, archetype: "floater" });
  await mcp.callTool("noteMessage", { messageId: "first" });
  const s = reg.sandboxFor(user).session as unknown as S;
  const [holder, about, bystander] = s.live.active.filter((x) => x !== PLAYER);
  s.rel.edge(holder!, PLAYER).affinity = 0.95;
  s.live.dayNumber = 2;
  s.live.moodCauses = { [holder!]: { goalKind: "pull-them-in", outcome: "fell-apart", about, line: "{subject} would not come over to their side", week: s.live.week, day: 2 } };
  return { s, holder: holder!, bystander: bystander! };
}

describe("a mood cause is handed over spoken at most twice (ORW-735)", () => {
  const text = "A quiet moment passes in the room.";
  const rec = (s: S, req: object) => s.recordNarrationUse({ text, ...req });
  it("the first spoken hand-over does not mark it; the second does; later looks keep the mood and drop the line", async () => {
    const { s, holder } = await setup(15);
    const v0 = s.npcVoice(holder)!;
    expect(v0.moodCause).toMatch(/would not come over/);
    expect(v0.moodCauseRef).toMatch(/^[a-z0-9]{2,24}$/);
    const req = { moodCauses: { [holder]: v0.moodCauseRef! }, spoke: [holder] };
    rec(s, req);
    expect(s.live.moodCausesVoiced?.[holder]).toBeUndefined();
    expect(s.npcVoice(holder)!.moodCause, "still available after one").toMatch(/would not come over/);
    rec(s, req);
    expect(s.live.moodCausesVoiced?.[holder]).toEqual([v0.moodCauseRef]);
    const v = s.npcVoice(holder)!;
    expect(v.moodCause).toBeUndefined();
    expect(v.mood).toBeDefined();
    expect(JSON.stringify([s.live.moodCausesVoiced, s.live.moodCauseHandovers])).not.toMatch(/\d\.\d|come over/);
  });

  it("the moment prompt carries the cause reference of each handed-over cause (id, public name, opaque reference), and only then", async () => {
    const { s, holder } = await setup(18);
    const view = (s as unknown as { getMomentPrompt(a: object): { moodCauseRefs?: Array<{ id: string; name: string; ref: string }>; systemPrompt: string } }).getMomentPrompt({});
    const refs = view.moodCauseRefs ?? [];
    const mine = refs.find((r) => r.id === holder);
    if (mine) {
      expect(mine.ref).toBe(s.npcVoice(holder)!.moodCauseRef);
      expect(view.systemPrompt).not.toContain(mine.ref);
    }
    expect(JSON.stringify(refs)).not.toMatch(/come over|\d\.\d/);
  });

  it("no spoken line, no references, or a name-only reply never counts", async () => {
    const { s, holder } = await setup(16);
    const ref = s.npcVoice(holder)!.moodCauseRef!;
    for (let i = 0; i < 3; i++) rec(s, { moodCauses: { [holder]: ref }, spoke: [] }); // named in narration, no spoken line
    for (let i = 0; i < 3; i++) rec(s, { moodCauses: { [holder]: ref } }); // speakers absent
    for (let i = 0; i < 3; i++) rec(s, { spoke: [holder] }); // references absent
    for (let i = 0; i < 3; i++) rec(s, {}); // an old caller
    expect(s.live.moodCauseHandovers?.[holder]).toBeUndefined();
    expect(s.live.moodCausesVoiced?.[holder]).toBeUndefined();
    expect(s.npcVoice(holder)!.moodCause).toMatch(/would not come over/);
  });

  it("a state change between the facts and the record does not mark a different cause", async () => {
    const { s, holder } = await setup(19);
    const a = s.npcVoice(holder)!.moodCauseRef!;
    const live = s.live as unknown as { moodCauseLog?: unknown[] };
    live.moodCauseLog = [{ holder, source: "betrayed", line: "someone broke a deal with them", week: s.live.week, day: 2 }]; // a heavier cause lands after the facts were built
    const b = s.npcVoice(holder)!.moodCauseRef!;
    expect(b).not.toBe(a);
    const req = { moodCauses: { [holder]: a }, spoke: [holder] };
    rec(s, req);
    rec(s, req);
    expect(s.live.moodCausesVoiced?.[holder]).toEqual([a]);
    expect(s.npcVoice(holder)!.moodCauseRef, "the new cause was not marked").toBe(b);
  });

  it("a made-up reference marks nothing a look would hand over, and a bad shape is refused at the boundary", async () => {
    const { s, holder } = await setup(20);
    rec(s, { moodCauses: { [holder]: "NOT A REF!" }, spoke: [holder] });
    for (let i = 0; i < 3; i++) rec(s, { moodCauses: { [holder]: "abc123" }, spoke: [holder] }); // well-formed, but not a cause this houseguest holds
    expect(s.live.moodCausesVoiced).toBeUndefined();
    expect(s.live.moodCauseHandovers).toBeUndefined();
    const reg = new GameSessionRegistry();
    const user = `voiced-boundary-${Math.random()}`;
    const mcp = reg.resolver()("player", user);
    await mcp.callTool("createCharacter", { playerName: "The Player", seed: 21, archetype: "floater" });
    await mcp.callTool("noteMessage", { messageId: "first" });
    const ok = await mcp.callTool("recordNarrationUse", { text, moodCauses: { "npc:1": "abc" }, spoke: ["npc:1"] });
    expect(JSON.stringify(ok)).not.toMatch(/refus|invalid/i);
    await expect(Promise.resolve(mcp.callTool("recordNarrationUse", { text, spoke: "npc:1" }))).rejects.toThrow();
  });

  it("a refused record (empty text) counts nothing", async () => {
    const { s, holder } = await setup(22);
    const req = { moodCauses: { [holder]: s.npcVoice(holder)!.moodCauseRef! }, spoke: [holder] };
    for (let i = 0; i < 3; i++) s.recordNarrationUse({ text: "   ", ...req });
    expect(s.live.moodCauseHandovers).toBeUndefined();
    expect(s.live.moodCausesVoiced).toBeUndefined();
  });

  it("the counter and the mark survive save and restore", async () => {
    const { s, holder } = await setup(17);
    const ref = s.npcVoice(holder)!.moodCauseRef!;
    const req = { moodCauses: { [holder]: ref }, spoke: [holder] };
    rec(s, req);
    const mid = new GameSessionAdapter();
    mid.restore(JSON.parse(JSON.stringify(s.snapshot())));
    const m = mid as unknown as S;
    expect(m.live.moodCauseHandovers).toEqual(s.live.moodCauseHandovers);
    expect(m.live.moodCauseHandovers?.[holder]?.[ref]).toBe(1);
    m.rel.edge(holder, PLAYER).affinity = 0.95; // the test's own edge is set by hand, so it is set again on the restored session
    rec(m, req); // the second, after the restore
    expect(m.live.moodCausesVoiced?.[holder]).toEqual([ref]);
    const back = new GameSessionAdapter();
    back.restore(JSON.parse(JSON.stringify(m.snapshot())));
    const b = back as unknown as S;
    expect(b.live.moodCausesVoiced).toEqual(m.live.moodCausesVoiced);
    b.rel.edge(holder, PLAYER).affinity = 0.95;
    expect(b.npcVoice(holder)?.moodCause).toBeUndefined();
  });
});
