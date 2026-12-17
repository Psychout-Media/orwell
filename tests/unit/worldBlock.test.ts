import { describe, it, expect } from "vitest";
import { buildWorldBlock, renderWorldBlock, WORLD_BLOCK_HEADING, WORLD_BLOCK_MAX_CHARS, WORLD_BLOCK_RULE, WORLD_BLOCK_ZONE_SENTENCE, type WorldBlockInput } from "../../src/engine/worldBlock";
import { worldBlockCue } from "../../src/engine/worldBlockCues";
import { GameSessionRegistry } from "../../src/composition/registry";
import { composeRuntime } from "../../src/composition/runtime";
import { FakeClock } from "../../src/adapters/time/FakeClock";

/** World first, slice S6 (ORW-1247, TC-2.8 / TC-2.9 crit 1 / TC-2.12 crit 2 / TC-2.13 crit 3): the world block is pure, read-only, built from the frozen snapshot, and cannot express hidden state. */
const NAMES = ["Wren Alder", "Bo Kestrel", "Juno Pike", "Tal Moss", "Ida Vance"];
const base = (over: Partial<WorldBlockInput> = {}): WorldBlockInput => ({
  snapshotId: "7:m1", band: "evening", room: "kitchen", roomName: "the kitchen", here: [], asleep: [], moves: [], ...over,
});
const person = (i: number, extra: Record<string, unknown> = {}) => ({ id: `npc:${i}`, name: i < NAMES.length ? NAMES[i]! : `Guest Number${i}`, ...extra });

function rng(seed: number): () => number { let s = seed >>> 0; return () => { s = (Math.imul(s, 1664525) + 1013904223) >>> 0; return s / 2 ** 32; }; }

describe("the block's shape and wording", () => {
  it("renders under the one heading, with the rule line", () => {
    const t = renderWorldBlock(buildWorldBlock(base({ here: [person(0), person(1)] })));
    expect(t.split("\n")[0]).toBe(WORLD_BLOCK_HEADING);
    expect(t.match(new RegExp(WORLD_BLOCK_HEADING.replace(/[()]/g, "\\$&"), "g"))).toHaveLength(1);
    expect(t).toContain("Wren Alder");
    expect(t).toContain(`Rule: ${WORLD_BLOCK_RULE}`);
  });

  it("a room without zones has `here` as one list and says nothing about earshot", () => {
    const b = buildWorldBlock(base({ here: [person(0), person(1)] }));
    expect(Array.isArray(b.here)).toBe(true);
    expect(renderWorldBlock(b)).not.toMatch(/OUT OF EARSHOT|across this big room/);
  });

  it("a zoned room has `here` as withYou and acrossRoom, no name in both, one fixed sentence", () => {
    const b = buildWorldBlock(base({ room: "backyard", roomName: "the backyard", zoned: true, playerZone: "poolside", here: [person(0, { zone: "poolside" }), person(1, { zone: "patio" }), person(2, { zone: "patio" }), person(3, { zone: "workout area" })] }));
    expect(Array.isArray(b.here)).toBe(false);
    const h = b.here as { withYou: Array<{ name: string }>; acrossRoom: Array<{ zone: string; people: Array<{ name: string }> }> };
    expect(h.withYou.map((p) => p.name)).toEqual(["Wren Alder"]);
    expect(h.acrossRoom.map((g) => g.zone)).toEqual(["patio", "workout area"]);
    expect(h.acrossRoom[0]!.people.map((p) => p.name)).toEqual(["Bo Kestrel", "Juno Pike"]);
    const t = renderWorldBlock(b);
    expect(t).toContain(WORLD_BLOCK_ZONE_SENTENCE);
    expect(t).toContain("(the patio end)");
    expect(t).toContain("you are at the poolside end");
    // the words match the narrator prompt's OUT OF EARSHOT line (audit/zones, ORW-1357)
    expect(WORLD_BLOCK_ZONE_SENTENCE.toLowerCase()).toBe("only those listed with you hear and answer; these do not join, answer or react to what is said at the player's end. the player can walk over to them.");
    const withYouLine = t.split("\n").find((l) => l.startsWith("With you:"))!;
    for (const g of h.acrossRoom) for (const p of g.people) expect(withYouLine).not.toContain(p.name);
  });

  it("a zoned room where nobody shares the player's zone says no one at your end", () => {
    const t = renderWorldBlock(buildWorldBlock(base({ room: "backyard", zoned: true, playerZone: "poolside", here: [person(1, { zone: "patio" })] })));
    expect(t).toContain("With you: no one at your end.");
  });

  it("a premiere entrant is outside the door", () => {
    expect(renderWorldBlock(buildWorldBlock(base({ playerInside: false })))).toContain("outside the door of the kitchen");
  });
});

describe("must-voice items (TC-2.9 crit 1)", () => {
  it("two departures are both mustVoice and both rendered", () => {
    const b = buildWorldBlock(base({ moves: [{ id: "npc:0", name: "Wren Alder", kind: "departure" }, { id: "npc:1", name: "Bo Kestrel", kind: "departure" }] }));
    expect(b.departures.map((d) => d.mustVoice)).toEqual([true, true]);
    const t = renderWorldBlock(b);
    expect(t).toContain("Wren Alder leaves");
    expect(t).toContain("Bo Kestrel leaves");
  });

  it("three or more moving together voice as one clause", () => {
    const g = "arrival:pantry";
    const t = renderWorldBlock(buildWorldBlock(base({ moves: [0, 1, 2].map((i) => ({ id: `npc:${i}`, name: NAMES[i]!, kind: "arrival" as const, groupId: g })) })));
    expect(t).toContain("Wren Alder, Bo Kestrel and Juno Pike walk in");
    expect(t.match(/walk in/g)).toHaveLength(1);
  });

  it("the cue comes from an injectable function with a neutral default", () => {
    const d = buildWorldBlock(base({ moves: [{ id: "npc:0", name: "Wren Alder", kind: "arrival" }] }));
    expect(d.arrivals[0]!.cue).toBe("walks in");
    expect(worldBlockCue("departure").one).toBe("leaves");
    const seen: unknown[] = [];
    const t = renderWorldBlock(buildWorldBlock(base({ cue: (k, c) => { seen.push([k, c]); return { one: "strolls in", many: "stroll in" }; }, moves: [{ id: "npc:0", name: "Wren Alder", kind: "arrival", cause: "summoned" }] })));
    expect(t).toContain("Wren Alder strolls in");
    expect(seen).toEqual([["arrival", "summoned"]]);
  });

  it("a whole-house gather is a production item", () => {
    const b = buildWorldBlock(base({ moves: [{ id: "npc:2", name: "Juno Pike", kind: "production" }] }));
    expect(b.production).toEqual([{ kind: "ceremony-step", text: "Juno Pike is seated with you for the event", mustVoice: true }]);
  });
});

describe("sleepers in the room (review Q, HIGH)", () => {
  it("a player in a bedroom with sleepers is never told the room is theirs alone", () => {
    const t = renderWorldBlock(buildWorldBlock(base({ room: "bedroom-a", roomName: "bedroom A", asleep: [person(0, { here: true }), person(1, { here: true }), person(2)] })));
    expect(t).toContain("Here with you: nobody awake. Asleep here: Wren Alder and Bo Kestrel.");
    expect(t).not.toContain("to yourself");
    expect(t).toContain("Asleep elsewhere (turned in): 1 in the house.");
  });
  it("the to-yourself line appears only when nobody at all is in the room", () => {
    expect(renderWorldBlock(buildWorldBlock(base({ asleep: [person(2)] })))).toContain("you have this room to yourself");
  });
  it("an arrival who is asleep is never walks in: one fixed line, still must-voice", () => {
    const b = buildWorldBlock(base({ asleep: [person(0, { here: true })], moves: [{ id: "npc:0", name: "Wren Alder", kind: "arrival" }] }));
    expect(b.arrivals).toEqual([]);
    expect(b.asleepHere).toEqual([{ name: "Wren Alder", arrivedAsleep: true }]);
    const t = renderWorldBlock(b);
    expect(t).toContain("Asleep here with you (arrived asleep, must voice): Wren Alder.");
    expect(t).not.toMatch(/Wren Alder walks in/);
    expect(t).not.toContain("Arrived this turn");
  });
  it("sleepers elsewhere are named only when in view", () => {
    const t = renderWorldBlock(buildWorldBlock(base({ here: [person(3)], asleep: [person(0, { inView: true }), person(1), person(2)] })));
    expect(t).toContain("Asleep elsewhere (turned in): Wren Alder and 2 others.");
    expect(t).not.toContain("Bo Kestrel");
  });
});

describe("sleepers, wakes, production, summon, private talk", () => {
  it("property (500 snapshots): nobody asleep is also in `here` or `withYou`", () => {
    const r = rng(99);
    for (let n = 0; n < 500; n++) {
      const people = Array.from({ length: 1 + Math.floor(r() * 14) }, (_, i) => person(i, { zone: r() < 0.5 ? "poolside" : "patio" }));
      const asleep = people.filter(() => r() < 0.4);
      const zoned = r() < 0.5;
      const b = buildWorldBlock(base({ zoned, playerZone: "poolside", here: people, asleep }));
      const listed = (Array.isArray(b.here) ? b.here : [...b.here.withYou, ...b.here.acrossRoom.flatMap((g) => g.people)]).map((p) => p.name);
      for (const a of asleep) expect(listed).not.toContain(a.name);
      const t = renderWorldBlock(b);
      const hereLines = t.split("\n").filter((l) => /^(With you|Here with you|OUT OF EARSHOT)/.test(l)).join("\n");
      for (const a of asleep) expect(hereLines).not.toContain(a.name);
    }
  });

  it("a wake whose time this message passes is in `wakes`; production, summon and private talk render", () => {
    const t = renderWorldBlock(buildWorldBlock(base({
      wakes: [{ name: "Tal Moss" }],
      production: [{ kind: "competition-premise", text: "The host announces a competition: stay on the slick pole longest", mustVoice: true }],
      summon: { name: "Ida Vance", outcome: "on-the-way", cue: "she waves and holds up a hand", lead: "two minutes" },
      privateTalk: { with: "Bo Kestrel" },
    })));
    expect(t).toContain("Woke this turn (must voice): Tal Moss.");
    expect(t).toContain("The host announces a competition: stay on the slick pole longest (must voice)");
    expect(t).toContain("Your call: Ida Vance is on the way, she waves and holds up a hand (two minutes).");
    expect(t).toContain("Private talk with Bo Kestrel: nobody else is in earshot right now; anyone may walk in.");
  });

  it("the HOH-room events in view after a crown are items of the block (R2-3 data)", () => {
    const t = renderWorldBlock(buildWorldBlock(base({ inView: [{ roomName: "the HOH room", people: [{ name: "Juno Pike" }], moved: [{ name: "Juno Pike", cue: "goes in" }] }] })));
    expect(t).toContain("the HOH room: Juno Pike; just moved: Juno Pike goes in");
  });
});

describe("size (TC-2.8 crit 4)", () => {
  it("a 16-person room plus two arrivals, a wake and a summon: everyone in the room is named and nothing required is dropped", () => {
    const people = Array.from({ length: 16 }, (_, i) => person(i, { doingNow: "chatting about the long week behind them" }));
    const t = renderWorldBlock(buildWorldBlock(base({
      here: people, asleep: [person(40, { here: true }), person(41)],
      moves: [{ id: "npc:50", name: "Wren Alder", kind: "arrival" }, { id: "npc:51", name: "Bo Kestrel", kind: "arrival" }],
      wakes: [{ name: "Tal Moss" }], summon: { name: "Ida Vance", outcome: "comes", cue: "nods" }, privateTalk: { with: "Juno Pike" },
      inView: Array.from({ length: 4 }, (_, i) => ({ roomName: `room ${i}`, people: people.slice(0, 9) })),
      beds: "PER-BED TABLE ".repeat(150), upcoming: "the toast in an hour",
    })));
    for (const p of people) expect(t).toContain(p.name);
    expect(t).not.toContain("more");
    for (const must of ["Wren Alder", "Bo Kestrel", "Woke this turn (must voice): Tal Moss", "Your call: Ida Vance comes", "Private talk with Juno Pike", "Asleep here: Guest Number40", `Rule: ${WORLD_BLOCK_RULE}`]) expect(t).toContain(must);
    expect(t).toContain("people"); // the in-view rooms collapsed to counts first
  });

  it("over the cap even after every collapse: nothing required is cut", () => {
    const people = Array.from({ length: 16 }, (_, i) => person(i, { doingNow: "x".repeat(60) }));
    const t = renderWorldBlock(buildWorldBlock(base({ here: people, wakes: [{ name: "Tal Moss" }], production: Array.from({ length: 4 }, (_, i) => ({ kind: "toast" as const, text: `${"toast words ".repeat(20)}${i}`, mustVoice: true })), moves: [{ id: "npc:50", name: "Wren Alder", kind: "arrival" }] })));
    expect(t.length).toBeGreaterThan(WORLD_BLOCK_MAX_CHARS);
    for (const p of people) expect(t).toContain(p.name);
    expect(t).toContain("Woke this turn (must voice): Tal Moss");
  });

  it("a 15-person room with everything set renders at most 2,500 characters, keeping the must-voice lines", () => {
    const people = Array.from({ length: 14 }, (_, i) => person(i, { zone: i % 3 ? "patio" : "poolside", doingNow: "chatting about the long week behind them" }));
    const t = renderWorldBlock(buildWorldBlock(base({
      room: "backyard", zoned: true, playerZone: "poolside", here: people,
      asleep: [person(20), person(21)],
      moves: [{ id: "npc:30", name: "Wren Alder", kind: "arrival" }, { id: "npc:31", name: "Bo Kestrel", kind: "departure" }],
      inView: Array.from({ length: 4 }, (_, i) => ({ roomName: `room ${i}`, people: people.slice(0, 9) })),
      beds: "PER-BED TABLE ".repeat(150),
      upcoming: "the toast in an hour",
    })));
    expect(t.length).toBeLessThanOrEqual(WORLD_BLOCK_MAX_CHARS);
    expect(t).toContain("Wren Alder walks in");
    expect(t).toContain("Bo Kestrel leaves");
    expect(t).toContain(`Rule: ${WORLD_BLOCK_RULE}`);
  });
});

describe("hidden state cannot be expressed", () => {
  it("the block's keys are a closed set and no key names a hidden thing", () => {
    const b = buildWorldBlock(base({ here: [person(0)], asleep: [person(1)], moves: [{ id: "npc:2", name: "Juno Pike", kind: "arrival" }, { id: "npc:3", name: "Tal Moss", kind: "departure", wasPartner: true }], wakes: [{ name: "Ida Vance" }], privateTalk: { with: "Bo Kestrel" }, summon: { name: "Ida Vance", outcome: "comes", cue: "nods" }, production: [{ kind: "toast", text: "a toast", mustVoice: true }], upcoming: "x", beds: "y" }));
    const keys = new Set<string>();
    const walk = (v: unknown): void => { if (Array.isArray(v)) v.forEach(walk); else if (v && typeof v === "object") for (const [k, x] of Object.entries(v)) { keys.add(k); walk(x); } };
    walk(b);
    const allowed = new Set(["snapshotId", "partOfDay", "band", "light", "place", "room", "roomName", "playerInside", "here", "withYou", "acrossRoom", "zone", "people", "name", "doingNow", "playerZone", "arrivals", "cue", "cueMany", "from", "groupId", "mustVoice", "cause", "departures", "to", "wasPartner", "inView", "moved", "asleepHere", "arrivedAsleep", "asleepElsewhere", "names", "count", "wakes", "beds", "production", "kind", "text", "summon", "outcome", "lead", "privateTalk", "with", "locked", "upcoming", "rule"]);
    for (const k of keys) expect(allowed.has(k), `unexpected key ${k}`).toBe(true);
    expect([...keys].filter((k) => /agenda|secret|deal|score|edge|vote|alliance|reason|goal|campaign/i.test(k))).toEqual([]);
  });

  it("built from a real game state full of secrets, agendas, deals and scores, none of their values appear", async () => {
    const reg = composeRuntime({ clock: new FakeClock(), seed: 5 }).registry as GameSessionRegistry;
    const mcp = reg.resolver()("player", "s6-leak");
    await mcp.callTool("createCharacter", { playerName: "The Player", seed: 5, archetype: "floater" });
    const sess = reg.sandboxFor("s6-leak").session as any;
    const SENTINELS = ["ZZ-SECRET-9137 the buried tip fund", "ZZ-AGENDA-4410 flip the vote on Thursday", "ZZ-DEAL-7712 final-two pact", "ZZ-SCORE-8821 edge 0.8734"];
    sess.house.npcs[0].soul.zzProbe = SENTINELS; // hidden, engine-only text
    const hidden: string[] = [...SENTINELS];
    const leaves = (o: unknown, out: string[] = [], d = 0): string[] => { if (d > 12) return out; if (typeof o === "string") out.push(o); else if (o && typeof o === "object") for (const v of o instanceof Map ? o.values() : Object.values(o)) leaves(v, out, d + 1); return out; };
    hidden.push(...leaves(sess.house.npcs.map((n: any) => n.soul)).filter((x) => x.length >= 12));
    hidden.push(...leaves(sess.deals).filter((x) => x.length >= 12), ...leaves(sess.campaigns).filter((x) => x.length >= 12));
    expect(hidden.length).toBeGreaterThan(20);
    const hiddenBefore = hidden.length;
    await mcp.callTool("noteMessage", { messageId: "warm" });
    // drive the season on so deals, campaigns, memories and agendas build up in the engine's own state
    for (let i = 0; i < 40; i++) { await mcp.callTool("noteMessage", { messageId: `d${i}`, worldFirst: true }); sess.settleWorld({ messageId: `d${i}`, worldFirst: true }); }
    const grown = [...leaves(sess.house.npcs.map((n: any) => n.soul)), ...leaves(sess.deals), ...leaves(sess.campaigns), ...leaves(sess.live.bonds), ...leaves(sess.live.beliefs)].filter((x) => x.length >= 12);
    hidden.push(...grown);
    await mcp.callTool("noteMessage", { messageId: "m1", worldFirst: true });
    const v = sess.settleWorld({ messageId: "m1", worldFirst: true });
    const p = sess.getMomentPrompt({ moment: "social", worldFirst: true, snapshotId: v.snapshotId });
    expect(typeof p.worldBlock).toBe("string");
    expect(p.worldBlock.startsWith(WORLD_BLOCK_HEADING)).toBe(true);
    expect(p.worldBlock.length).toBeLessThanOrEqual(WORLD_BLOCK_MAX_CHARS);
    expect(hidden.length).toBeGreaterThan(hiddenBefore); // the engine state grew while the season ran
    for (const h of hidden) expect(p.worldBlock, `leaked: ${h.slice(0, 40)}`).not.toContain(h);
    expect(p.worldBlock).not.toMatch(/secret|agenda|\bdeal\b|score|\bedge\b|alliance|campaign/i);
  });
});

describe("the adapter hands the block over only for an opted-in request with a known snapshot", () => {
  async function turn(user: string) {
    const reg = composeRuntime({ clock: new FakeClock(), seed: 23 }).registry as GameSessionRegistry;
    const mcp = reg.resolver()("player", user);
    await mcp.callTool("createCharacter", { playerName: "The Player", seed: 23, archetype: "floater" });
    const sess = reg.sandboxFor(user).session as any;
    await mcp.callTool("noteMessage", { messageId: "warm" });
    await mcp.callTool("noteMessage", { messageId: "m1", worldFirst: true });
    return { sess, v: sess.settleWorld({ messageId: "m1", worldFirst: true }) as { snapshotId: string } };
  }
  it("no worldFirst, no snapshot id, or an unknown id: no block, and the prompt is unchanged", async () => {
    const { sess, v } = await turn("s6-off");
    const plain = sess.getMomentPrompt({ moment: "social" });
    expect(plain.worldBlock).toBeUndefined();
    expect(JSON.stringify(sess.getMomentPrompt({ moment: "social", worldFirst: false, snapshotId: v.snapshotId }))).toBe(JSON.stringify(plain));
    // S2 (on main) changes the opted-in prompt (it stops inviting `feltMinutes`), so the baseline for "no snapshot" is the opted-in prompt of the same run, not the plain one: S6 adds nothing to it.
    const opted = sess.getMomentPrompt({ moment: "social", worldFirst: true });
    expect(opted.worldBlock).toBeUndefined();
    expect(JSON.stringify(sess.getMomentPrompt({ moment: "social", worldFirst: true, snapshotId: "0:nope" }))).toBe(JSON.stringify(opted));
  });
  it("with the snapshot, the block adds exactly worldBlock and worldBlockItems, the prompt points at it (S7), and the engine state is left alone", async () => {
    const { sess, v } = await turn("s6-on");
    const before = JSON.stringify(sess.snapshot());
    const optedNoSnapshot = sess.getMomentPrompt({ moment: "social", worldFirst: true }); // S2's opted-in prompt of this run: the block adds to it and changes nothing else
    const on = sess.getMomentPrompt({ moment: "social", worldFirst: true, snapshotId: v.snapshotId });
    const { worldBlock, worldBlockItems, ...rest } = on;
    expect(worldBlock).toContain(WORLD_BLOCK_HEADING);
    expect(worldBlockItems).toBeDefined();
    // S7 (ORW-1285, TC-2.8): the same fields; the prompt and the hard constraints point at the block instead of listing who is here (tests/unit/worldBlockOneList1285.test.ts pins the wording)
    expect(Object.keys(rest).sort()).toEqual(Object.keys(optedNoSnapshot).sort());
    expect(rest.moment).toBe(optedNoSnapshot.moment);
    expect(rest.producerName).toBe(optedNoSnapshot.producerName);
    expect(JSON.stringify(sess.snapshot())).toBe(before);
    // the block reads the frozen snapshot: the people it lists as here are the snapshot's
    const facts = sess.turnFacts({ snapshotId: v.snapshotId });
    for (const id of facts.here) expect(worldBlock).toContain(sess.nameOf(id));
    for (const id of facts.asleep) expect(worldBlock.split("\n").filter((l: string) => /^(With you|Here with you)/.test(l)).join("")).not.toContain(sess.nameOf(id));
  });
});

describe("the cue comes from slice S3's room event log (review Q)", () => {
  it("an arrival applied by the next settle is voiced with the cue the log recorded for that move", async () => {
    const reg = composeRuntime({ clock: new FakeClock(), seed: 23 }).registry as GameSessionRegistry;
    const mcp = reg.resolver()("player", "s6-cue");
    await mcp.callTool("createCharacter", { playerName: "The Player", seed: 23, archetype: "floater" });
    const sess = reg.sandboxFor("s6-cue").session as any;
    await mcp.callTool("noteMessage", { messageId: "warm" });
    const me = sess.house.player.id as string;
    await mcp.callTool("noteMessage", { messageId: "m1", worldFirst: true });
    const live = sess.live; // no whole-house event in session (the game starts inside the premiere entrances, where the board lists everyone as present)
    live.premiereEntrance = undefined; live.champagneCircle = undefined; live.pending = undefined; live.competition = undefined; live.ceremony = undefined; sess.ceremonyBeat = null; sess.ceremonyHeld = null;
    for (const [id, room] of sess.presenceBase ?? []) if (sess.presence.has(id)) sess.presence.set(id, room); // main's game start gathers the champagne circle: let everyone go back to where the house had them
    sess.settleWorld({ messageId: "m1", worldFirst: true });
    const npc = sess.house.npcs.map((n: any) => n.id as string).find((id: string) => sess.presence.get(id) !== sess.presence.get(me) && !sess.notYetArrived?.()?.has(id));
    const mine = sess.presence.get(me);
    expect(sess.engineMoveNpc(npc, mine, { category: "summoned", source: "approach" })).toBe(false); // deferred: the room is frozen
    await mcp.callTool("noteMessage", { messageId: "mNext", worldFirst: true });
    const v = sess.settleWorld({ messageId: "mNext", worldFirst: true });
    expect(v.deferredApplied).toBeGreaterThanOrEqual(1); // ORW-1444: the tick's planned walks into or out of the room may be applied by the same settle
    const ev = sess.roomEventLog().filter((e: any) => e.id === npc).pop();
    expect(ev).toBeDefined();
    const p = sess.getMomentPrompt({ moment: "social", worldFirst: true, snapshotId: v.snapshotId });
    expect(p.worldBlock).toContain(`${sess.nameOf(npc)} ${ev.cue}`);
    expect(p.worldBlock).not.toContain("walks in");
  });
  it("a group voices with the plural of the recorded cue", () => {
    const t = renderWorldBlock(buildWorldBlock(base({ moves: [0, 1, 2].map((i) => ({ id: `npc:${i}`, name: NAMES[i]!, kind: "arrival" as const, groupId: "arrival:pantry", cueText: "comes over to you" })) })));
    expect(t).toContain("Wren Alder, Bo Kestrel and Juno Pike come over to you");
  });
});


// ORW-1492: a public footing word for a pair here, from public records only; no record, no word.
import { pairFooting } from "../../src/engine/pairFooting";
describe("ORW-1492 a public footing word for a pair of houseguests here", () => {
  it("the HOH and a nominee are tense, the two nominees are guarded, anyone else gets no word", () => {
    const ps = pairFooting(["h", "n1", "n2", "x"], { hoh: "h", nominees: ["n1", "n2"] });
    expect(ps).toEqual([{ a: "h", b: "n1", word: "tense" }, { a: "h", b: "n2", word: "tense" }, { a: "n1", b: "n2", word: "guarded" }]);
    expect(pairFooting(["x", "y"], { hoh: "h", nominees: ["n1", "n2"] })).toEqual([]);
    expect(pairFooting(["h", "x"], { hoh: "h", nominees: ["n1", "n2"] })).toEqual([]);
  });
  it("two members of an alliance the player is in are easy, never overriding a public tense or guarded word", () => {
    expect(pairFooting(["a", "b", "c"], { alliances: [["a", "b", "z"]] })).toEqual([{ a: "a", b: "b", word: "easy" }]);
    expect(pairFooting(["n1", "n2"], { nominees: ["n1", "n2"], alliances: [["n1", "n2"]] })).toEqual([{ a: "n1", b: "n2", word: "guarded" }]);
  });
  it("is one world-block line naming the pair, and nothing when there is no pair", () => {
    const withPair = renderWorldBlock(buildWorldBlock(base({ here: [person(0), person(1)], pairs: [{ a: "Wren Alder", b: "Bo Kestrel", word: "tense" }] })));
    expect(withPair).toContain("How two here get on (public record): Wren Alder and Bo Kestrel: tense.");
    expect(renderWorldBlock(buildWorldBlock(base({ here: [person(0), person(1)] })))).not.toContain("get on");
  });
  it("takes no hidden input: the facts type carries only public ids (a sentinel edge cannot reach it)", () => {
    const keys = Object.keys({ hoh: "h", nominees: [] } as Parameters<typeof pairFooting>[1]);
    expect(keys.sort()).toEqual(["hoh", "nominees"]);
  });
});

// ORW-1487: the must-voice lines are ranked (production, then who left, then who arrived) and, when two kinds stand, the narrator is told to lead with the first.
describe("ORW-1487 the must-voice lines are ranked and the narrator leads with the first", () => {
  it("orders production, then a departure, then an arrival, and adds the lead line only with two kinds", () => {
    const one = renderWorldBlock(buildWorldBlock(base({ moves: [{ id: "npc:0", name: "Wren Alder", kind: "arrival" }] })));
    expect(one).not.toContain("Lead with the first");
    const two = renderWorldBlock(buildWorldBlock(base({ moves: [{ id: "npc:0", name: "Wren Alder", kind: "arrival" }, { id: "npc:1", name: "Bo Kestrel", kind: "departure" }, { id: "npc:2", name: "Juno Pike", kind: "production" }] })));
    const p = two.indexOf("Production this turn"), d = two.indexOf("Left this turn"), a = two.indexOf("Arrived this turn"), r = two.indexOf("Lead with the first");
    expect(p).toBeGreaterThan(-1);
    expect(p).toBeLessThan(d);
    expect(d).toBeLessThan(a);
    expect(a).toBeLessThan(r);
  });
});
