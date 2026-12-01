import { describe, it, expect } from "vitest";
import { resolvePlayerAddress, lastSpeakerOf, type AddressPerson } from "../../src/engine/addressee";
import { renderHardConstraints, playerAddressLines } from "../../src/engine/momentPrompts";
import { GameSessionRegistry } from "../../src/composition/registry";
import type { GameSessionAdapter } from "../../src/adapters/engine/GameSessionAdapter";
import { resolvePending } from "../../features/support/answerPending";

/**
 * ORW-1336 (season 3 prod, 12-01): a question or request aimed at ONE houseguest in a full room came back with 4-7 speakers in 13 of 52
 * replies after the circle, while a one-on-one lounge scene held at one speaker. ORW-1335: "what list is <houseguest> on?" was answered
 * about the player. The narrator brief had no addressee and no subject slot: everyone present plus a room-wide rule (ORW-1227).
 * Line shapes are paraphrased from the audit, never quoted.
 */
const kitchen: AddressPerson[] = ["Dana Reyes", "Kai Brooks", "Lena Ortiz", "Marcus Hale", "Priya Shah", "Theo Grant"].map((name, i) => ({ id: `npc:${i + 1}`, name }));
const [dana, kai, lena, marcus] = kitchen as [AddressPerson, AddressPerson, AddressPerson, AddressPerson];
const crowdReplyDanaSpoke = `The kitchen hums. "I'm not making promises tonight," Dana says, folding a towel. Marcus laughs at something across the island.`;

describe("ORW-1336 / ORW-1335: who the player's line is aimed at, and who it is about", () => {
  it("a one-person question in a crowd, by name, is addressed to that one houseguest", () => {
    for (const text of ["Dana, what's your plan for the week?", "hey Dana can you help me with the dishes", "what do you think, Dana?", "I turn to Dana and ask if she's okay"]) {
      const a = resolvePlayerAddress({ text, present: kitchen });
      expect(a.kind, text).toBe("one");
      expect(a.to.map((p) => p.name), text).toEqual(["Dana Reyes"]);
    }
  });

  it("a two-person 'you' with no name goes to the one houseguest the last reply showed speaking", () => {
    const a = resolvePlayerAddress({ text: "do you really mean that?", present: kitchen, previousReply: crowdReplyDanaSpoke });
    expect(a).toMatchObject({ kind: "one", via: "last-speaker" });
    expect(a.to).toEqual([dana]);
    expect(lastSpeakerOf(crowdReplyDanaSpoke, kitchen)).toEqual(dana);
  });

  it("a 'you' in a private talk, or with the only houseguest present, goes to them", () => {
    expect(resolvePlayerAddress({ text: "what are you thinking?", present: kitchen, privateTalkWith: kai })).toMatchObject({ kind: "one", to: [kai], via: "private-talk" });
    expect(resolvePlayerAddress({ text: "what are you thinking?", present: [lena] })).toMatchObject({ kind: "one", to: [lena], via: "only-one" });
  });

  it("a question ABOUT a named houseguest puts them in the subject slot, not the player, and they are not the one addressed", () => {
    const a = resolvePlayerAddress({ text: "what list is Kai on?", present: kitchen, previousReply: crowdReplyDanaSpoke });
    expect(a.about).toEqual([kai]);
    expect(a.kind).toBe("one");
    expect(a.to).toEqual([dana]);
    const b = resolvePlayerAddress({ text: "Dana, is Kai on your list?", present: kitchen });
    expect(b).toMatchObject({ kind: "one", to: [dana], about: [kai] });
    const c = resolvePlayerAddress({ text: "what do you think about Marcus's deal?", present: kitchen, privateTalkWith: lena });
    expect(c).toMatchObject({ kind: "one", to: [lena], about: [marcus] });
    // someone who is not in the room can only be talked about
    const d = resolvePlayerAddress({ text: "where is Kai sleeping tonight?", present: [dana, lena], house: kitchen });
    expect(d.about).toEqual([kai]);
  });

  it("control: a question about the player stays about the player (no subject slot)", () => {
    const a = resolvePlayerAddress({ text: "am I on your list?", present: kitchen, previousReply: crowdReplyDanaSpoke });
    expect(a.about).toEqual([]);
    expect(a.to).toEqual([dana]);
  });

  it("control: a room-wide line is not narrowed to one person", () => {
    for (const text of ["you all like orange juice?", "hey everyone, who's cooking tonight?", "guys what are we doing about the vote"]) {
      expect(resolvePlayerAddress({ text, present: kitchen, previousReply: crowdReplyDanaSpoke }).kind, text).toBe("room");
    }
  });

  it("control: a group the player started (several named, or 'you two') may each answer", () => {
    const a = resolvePlayerAddress({ text: "Dana, Kai, Lena: come sit with me, I want to talk strategy", present: kitchen });
    expect(a.kind).toBe("group");
    expect(a.to.map((p) => p.id).sort()).toEqual([dana.id, kai.id, lena.id].sort());
    expect(resolvePlayerAddress({ text: "you two have been quiet", present: [dana, kai] })).toMatchObject({ kind: "group", to: [dana, kai] });
  });
});

describe("ORW-1336 / ORW-1335: the speaker brief", () => {
  const view = (playerAddress?: unknown) => ({
    started: true,
    player: { id: "player", name: "The Player" },
    whereabouts: { present: kitchen },
    house: kitchen.map((p) => ({ ...p, status: "active" })),
    presentKnowledge: [],
    ...(playerAddress ? { playerAddress } : {}),
  }) as any;

  it("a one-person line caps the reply at the addressee plus at most one other voice, addressee first", () => {
    const hc = renderHardConstraints(view({ kind: "one", to: ["Dana Reyes"], about: [] }))!;
    expect(hc).toMatch(/ADDRESSED TO ONE[^\n]*speaking to Dana Reyes\. Dana Reyes answers, and their answer comes first\. At most ONE other houseguest may speak aloud/);
    expect(hc).toMatch(/not a panel/);
  });

  it("ORW-1167: in a private talk the one-person line allows no other voice", () => {
    const l = playerAddressLines({ kind: "one", to: ["Kai Brooks"], about: [] }, true).join("\n");
    expect(l).toMatch(/in their private talk\. Kai Brooks answers; nobody else speaks\./);
    expect(l).not.toMatch(/At most ONE other/);
  });

  it("an 'about' question puts the named houseguest in the subject slot", () => {
    const hc = renderHardConstraints(view({ kind: "one", to: ["Dana Reyes"], about: ["Kai Brooks"] }))!;
    expect(hc).toMatch(/THE PLAYER IS ASKING ABOUT Kai Brooks: the subject of the question is Kai Brooks[^\n]*not the player\. Answer about Kai Brooks/);
  });

  it("control: a room-wide line adds no cap (the ORW-1227 rule stands), and a group may each answer", () => {
    const base = renderHardConstraints(view())!;
    expect(base).toContain("ROOM-WIDE LINES: when the player speaks to the whole room, usually one or two houseguests answer aloud");
    expect(base).not.toMatch(/ADDRESSED TO/);
    expect(playerAddressLines(undefined)).toEqual([]);
    const g = playerAddressLines({ kind: "group", to: ["Dana Reyes", "Kai Brooks", "Lena Ortiz"], about: [] });
    expect(g.join("\n")).toMatch(/speaking to Dana Reyes, Kai Brooks and Lena Ortiz\. Each of them may answer/);
    expect(g.join("\n")).not.toMatch(/At most ONE other/);
  });
});

describe("ORW-1336: the engine reads the player's line on the moment-prompt request", () => {
  let n = 0;
  function crowded(): GameSessionAdapter {
    for (let seed = 1; seed <= 30; seed++) {
      const s = new GameSessionRegistry().sandboxFor(`pa1336-${n++}`).session;
      s.createCharacter({ playerName: "P", seed });
      for (let i = 0; i < 3000; i++) {
        const v = s.advanceGame();
        const wa = s.getGameState().whereabouts;
        if (s.getGameState().started && !v.pending && wa && wa.present.filter((p) => !p.outOfEarshot).length >= 3) return s;
        if (v.pending) resolvePending(v.pending, (req) => void s.submitDecision(req));
        if (v.finished) break;
      }
    }
    throw new Error("no crowded room");
  }

  it("a named one-person line reaches the hard constraints as ADDRESSED TO ONE; no line, no change", () => {
    const s = crowded();
    const gs = s.getGameState();
    const asleep = new Set((gs.asleep ?? []).map((a) => a.id));
    const here = gs.whereabouts!.present.filter((p) => !p.outOfEarshot && !asleep.has(p.id));
    const target = here[0]!;
    const first = target.name.split(/\s+/)[0]!;
    const before = s.getMomentPrompt({}).hardConstraints ?? "";
    expect(before).not.toMatch(/ADDRESSED TO/);
    const hc = s.getMomentPrompt({ playerLine: `${first}, can I ask you something?` }).hardConstraints ?? "";
    expect(hc).toContain(`the player is speaking to ${target.name}.`);
    expect(hc).toMatch(/At most ONE other houseguest may speak aloud/);
    const room = s.getMomentPrompt({ playerLine: "hey everyone, how's it going?" }).hardConstraints ?? "";
    expect(room).toBe(before);
  });
});
