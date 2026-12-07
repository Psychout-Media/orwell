import { describe, it, expect } from "vitest";
import { McpServer } from "../../src/adapters/mcp/McpServer";
import { GameSessionRegistry } from "../../src/composition/registry";
import { checkCardClaim, type PublicLifeCard } from "../../src/engine/ownLifeCheck";

/** ORW-1312 (TC-5.2): what a houseguest says about their own life is checked against their public card and, if it fits, remembered with who heard it. Roles only. */
const card = (over: Partial<PublicLifeCard> = {}): PublicLifeCard => ({ hometown: "Tucson, AZ", vocation: "bartender", age: 27, ...over });

describe("the public-card check", () => {
  it("names the card field a statement contradicts", () => {
    expect(checkCardClaim("back home in Duluth we had real winters", card())).toBe("hometown");
    expect(checkCardClaim("I grew up over a bakery in Duluth", card())).toBe("hometown");
    expect(checkCardClaim("I'm from Ohio, so I know corn", card())).toBe("hometown");
    expect(checkCardClaim("I work as a firefighter", card())).toBe("vocation");
    expect(checkCardClaim("I'm thirty-four years old and tired", card())).toBe("age");
    expect(checkCardClaim("I'm 22, relax", card())).toBe("age");
  });

  it("passes what fits the card or is only a difference, never a contradiction", () => {
    for (const ok of [
      "I grew up over a bakery in Tucson",
      "I'm from Arizona",
      "my mom grew up in Duluth",
      "I lived in Duluth for a year",
      "I grew up near Phoenix",
      "I was a firefighter before this",
      "I'm a bartender, so I hear everything",
      "I'm 100 percent sure",
      "I'm twenty-seven",
      "we split the rent four ways",
      "I raised my hand first, ask Duluth",
    ]) expect(checkCardClaim(ok, card()), ok).toBeUndefined();
    expect(checkCardClaim("I grew up in Duluth", card({ biography: "Born in Duluth, they moved south as a teenager." }))).toBeUndefined();
    expect(checkCardClaim("I'm from Minneapolis", card({ hometown: "outside Minneapolis, MN" }))).toBeUndefined();
    expect(checkCardClaim("I grew up in Duluth", card({ hometown: undefined }))).toBeUndefined();
  });
});

type Entry = { id: string; category: string; text: string; scope: { kind: string; id?: string }; provenance: { witnesses: string[] } };
type Res = { accepted: boolean; results?: Array<{ type: string; accepted: boolean; reason?: string }> };

function setup(seed = 7) {
  const sb = new GameSessionRegistry().sandboxFor(`bio-${seed}-${Math.random()}`);
  sb.session.createCharacter({ playerName: "The Player", seed });
  sb.session.noteMessage({ messageId: "m-1" });
  sb.session.setRoomCanonEnabled(true);
  const server = new McpServer("player", { player: sb.player, admin: sb.admin, summary: sb.summary, commands: sb.commands, session: sb.session });
  const wa = sb.session.whereabouts()!;
  const here = wa.present[0]!.id as string;
  const inner = sb.session as unknown as { house: { npcs: Array<{ id: string; character: Record<string, unknown>; hiddenElements?: unknown }> }; canonLedger: { entries: Entry[] } };
  const npc = inner.house.npcs.find((n) => n.id === here)!;
  Object.assign(npc.character, { hometown: "Duluth, MN", vocation: "bartender", age: 27, biography: "" });
  const bio = () => inner.canonLedger.entries.filter((e) => e.category === "biography");
  let n = 0;
  const say = async (text: string, extra: Record<string, unknown> = {}) =>
    ((await server.callTool("recordTexture", { messageId: `r${++n}`, items: [{ type: "ownLife", entry: { npcId: here, category: "biography", text, ...extra } }] })) as Res).results![0]!;
  return { sb, server, here, room: wa.room, npc, bio, say };
}

describe("recordTexture ownLife biography", () => {
  it("records the statement as the houseguest's own, with who heard it", async () => {
    const { say, bio, here } = setup();
    expect(await say("I grew up over a bakery in Duluth")).toMatchObject({ accepted: true });
    expect(bio()).toHaveLength(1);
    expect(bio()[0]!.scope).toEqual({ kind: "houseguest", id: here });
    expect(bio()[0]!.provenance.witnesses).toEqual(expect.arrayContaining(["player", here]));
  });

  it("refuses a statement against the card, naming the field and nothing else", async () => {
    const { say, bio, npc } = setup();
    npc.character["hometown"] = "Tucson, AZ";
    const r = await say("back home in Duluth");
    expect(r).toEqual({ type: "ownLife", accepted: false, reason: "contradicts-card:hometown" });
    expect(bio()).toHaveLength(0);
  });

  it("reads only the public card: hidden elements change nothing", async () => {
    const a = setup(), b = setup();
    b.npc.hiddenElements = ["actually grew up in Tucson and works as a firefighter"];
    for (const line of ["I grew up over a bakery in Duluth", "I work as a firefighter"]) expect(await a.say(line)).toEqual(await b.say(line));
  });

  it("allows numbers in a life story, still fences relationships, and keeps its own budget beside habits", async () => {
    const { say, bio } = setup();
    expect((await say("we split the rent 4 ways")).accepted).toBe(true);
    expect((await say("I trust the player completely")).accepted).toBe(false);
    expect((await say("I have two older sisters")).accepted).toBe(true);
    expect((await say("my dad ran a hardware store")).accepted).toBe(true);
    expect(bio()).toHaveLength(3);
  });

  it("refuses what the proposer says contradicts that houseguest's recorded story, and only a real entry of theirs", async () => {
    const { say, bio, server, room, here } = setup();
    await say("I have two older sisters");
    const view = (await server.callTool("roomCanonOf", { roomId: room })) as { said?: Array<{ id: string; npcId: string; text: string }> };
    expect(view.said).toEqual([{ id: bio()[0]!.id, npcId: here, text: "I have two older sisters" }]);
    expect(await say("I am an only child", { contradicts: bio()[0]!.id })).toMatchObject({ accepted: false, reason: "contradicts-biography" });
    expect(await say("I played the oboe", { contradicts: "canon:999" })).toMatchObject({ accepted: true });
  });

  it("is shown to the narrator while that houseguest is here", async () => {
    const { say, sb } = setup();
    const brief = () => sb.session.getMomentPrompt({ brief: {} }).showBrief!.text;
    expect(brief()).not.toContain("said about their own life");
    await say("I grew up over a bakery in Duluth");
    expect(brief()).toContain("I grew up over a bakery in Duluth");
    expect(brief()).toContain("said about their own life");
  });

  it("survives a save and reload", async () => {
    const { say, sb, bio } = setup();
    await say("I grew up over a bakery in Duluth");
    const snap = (sb.session as unknown as { canonLedger: unknown }).canonLedger;
    const { restoreCanon, serializeCanon } = await import("../../src/engine/canonLedger");
    const back = restoreCanon(JSON.parse(JSON.stringify(serializeCanon(snap as never))));
    expect(back.problems).toEqual([]);
    expect(back.ledger.entries.filter((e) => e.category === "biography")).toHaveLength(bio().length);
  });
});
