import { Given, When, Then } from "@cucumber/cucumber";
import assert from "node:assert/strict";
import type { BbWorld } from "../support/world";
import { GameSessionRegistry } from "../../src/composition/registry";
import { Orchestrator } from "../../src/composition/orchestrator";
import { McpServer } from "../../src/adapters/mcp/McpServer";
import { surfaceOverheard } from "../../src/engine/presence";
import { HEARD_TONES } from "../../src/engine/overheardSound";
import { PLAYER } from "../../src/domain/ids";

// Feature 0070 / ORW-1526 — overheard sound lines. HARD rule: roles only, no names.
// A model writes nameless "how it sounded" lines for a fixed set of tones; one reaches a person only on the fact a real overhear made.

const LINES: Record<string, string[]> = {
  raised: ["voices climbing over each other until a hand slaps a table.", "one sharp voice, then a longer, hotter answer.", "a door of a cupboard banging between clipped words."],
  everyday: ["easy chatter broken by a snort of laughter.", "the clink of cups under two lazy voices.", "someone humming while the other talks on."],
  tender: ["soft laughter that trails off into a long quiet.", "a murmur, a pause, and a small pleased sigh.", "two warm voices very close together."],
  hushed: ["two low voices that stop whenever a floorboard creaks.", "a long whisper and one quick, tight reply.", "murmuring that never rises enough to catch a word."],
};

let txUsers = 0;

function txGame(w: BbWorld, seed: number): void {
  const reg = new GameSessionRegistry();
  const user = `tx${txUsers++}`;
  const orch = new Orchestrator(reg, { now: () => seed }, { seed });
  const sb = reg.sandboxFor(user);
  sb.session.createCharacter({ playerName: "The Player", seed });
  const server = new McpServer("player", { player: sb.player, admin: sb.admin, summary: sb.summary, commands: sb.commands, session: sb.session });
  w.txRegistry = reg; w.txUser = user; w.txSandbox = sb; w.txOrch = orch; w.txServer = server;
}

async function writeAll(server: McpServer): Promise<boolean[]> {
  const out: boolean[] = [];
  for (const tone of HEARD_TONES) out.push(((await server.callTool("recordOffscreenSceneTexture", { tone, lines: LINES[tone] })) as { ok: boolean }).ok);
  return out;
}

/** The last off-screen tick's hidden scenes the player was not in (the engine's own record). */
function hiddenScenes(w: BbWorld) {
  return w.txSandbox!.engine.events.queryAll().filter((e) => e.id.startsWith("offscreen:") && e.hidden && !e.witnessSet.includes(PLAYER));
}

function playerSurfaces(w: BbWorld): string {
  const sb = w.txSandbox!;
  return JSON.stringify([sb.session.getGameState(), sb.player.getVisibleState(), sb.session.getMomentPrompt({}), sb.session.getMomentPrompt({ moment: "social" }), sb.engine.knowledge.knownTo(PLAYER)]);
}

Given("a live game with off-screen scenes recorded this tick", function (this: BbWorld) {
  for (let seed = 701; seed < 713; seed++) {
    txGame(this, seed);
    this.txOrch!.advance(this.txUser!, "offscreen-tick");
    if (hiddenScenes(this).length > 0) return;
  }
  throw new Error("no seed in 701..712 produced an off-screen scene on the first tick");
});

When("the sound-line requests are read over the player channel", async function (this: BbWorld) {
  this.txPlayerRead = (await this.txServer!.callTool("getOffscreenSceneSkeletons", {})) as import("../../src/ports/GameSession").OffscreenSceneSkeleton[];
});

Then("the requests are the fixed tones, naming no scene, person, room or day", function (this: BbWorld) {
  assert.deepEqual(this.txPlayerRead!.map((r) => r.tone), [...HEARD_TONES]);
  // A game with no off-screen scene at all asks for exactly the same thing: the requests carry nothing about what happened.
  const reg = new GameSessionRegistry();
  const fresh = reg.sandboxFor("tx-fresh");
  fresh.session.createCharacter({ playerName: "The Player", seed: 1 });
  assert.deepEqual(this.txPlayerRead, fresh.session.getOffscreenSceneSkeletons());
});

When("sound lines are written back over the channel", async function (this: BbWorld) {
  this.txWriteOk = (await writeAll(this.txServer!)).every(Boolean);
});

Then("the write-back is accepted and nothing more is asked for", function (this: BbWorld) {
  assert.ok(this.txWriteOk);
  assert.deepEqual(this.txSandbox!.session.getOffscreenSceneSkeletons(), []);
});

Then("no player or admin surface shows a written line before an overhear", function (this: BbWorld) {
  const sb = this.txSandbox!;
  sb.syncAdmin();
  const blob = playerSurfaces(this) + JSON.stringify(sb.admin.inspect()) + JSON.stringify(sb.session.gameStatus());
  for (const line of Object.values(LINES).flat()) assert.ok(!blob.includes(line), `a written line crossed with no pathway: ${line}`);
});

When("the player overhears one of those scenes", function (this: BbWorld) {
  const scene = hiddenScenes(this)[0]!;
  const sound = this.txSandbox!.session.overheardSound(scene);
  assert.ok(sound, "a written bank gives the scene a sound");
  surfaceOverheard(PLAYER, { eventId: scene.id, content: scene.content, heard: scene.initiator, sounded: sound, knowledge: this.txSandbox!.engine.knowledge });
  this.txSound = sound;
});

Then("the narrator is told how it sounded and never the hidden line", function (this: BbWorld) {
  const prompt = JSON.stringify(this.txSandbox!.session.getMomentPrompt({}));
  assert.ok(prompt.includes(`how it sounded: ${this.txSound}`), "the overheard sound never reached the narrator");
  for (const e of hiddenScenes(this)) assert.ok(!playerSurfaces(this).includes(e.content), "a hidden scene's own line crossed");
});

When("a write-back attempts to name a scene, set a witness, flip the hidden flag, or carry a relationship number", async function (this: BbWorld) {
  const events = this.txSandbox!.engine.events;
  this.txBefore = JSON.stringify(events.queryAll());
  this.txRefusals = [];
  for (const [field, value] of [["eventId", "offscreen:x"], ["witnessSet", ["player"]], ["hidden", false], ["relationshipTrust", 0.9]] as const) {
    try {
      await this.txServer!.callTool("recordOffscreenSceneTexture", { tone: "hushed", lines: LINES["hushed"], [field]: value });
      this.txRefusals.push(`${field}: NOT REFUSED`);
    } catch (err) {
      this.txRefusals.push(`${field}: ${(err as Error).message}`);
    }
  }
});

Then("the write-back is refused at the channel boundary", function (this: BbWorld) {
  assert.equal(this.txRefusals!.length, 4);
  for (const line of this.txRefusals!) assert.ok(!line.endsWith("NOT REFUSED") && line.includes(line.split(":")[0]!), line);
});

Then("no event is created or changed and no line is kept", function (this: BbWorld) {
  assert.equal(JSON.stringify(this.txSandbox!.engine.events.queryAll()), this.txBefore);
  assert.equal(this.txSandbox!.session.snapshot().soundBank, undefined);
});

Given("two identical seeded games", function (this: BbWorld) {
  const mk = () => {
    const reg = new GameSessionRegistry();
    const user = "tx-fold"; // the same user name: the engine keys its seeded streams on it
    const orch = new Orchestrator(reg, { now: () => 704 }, { seed: 704 });
    const sb = reg.sandboxFor(user);
    sb.session.createCharacter({ playerName: "The Player", seed: 704 });
    return { sb, orch, user };
  };
  this.txGameA = mk(); this.txGameB = mk();
});

When("one advances off-screen ticks with no sound lines", function (this: BbWorld) {
  const a = this.txGameA!;
  for (let i = 0; i < 6; i++) a.orch.advance(a.user, "offscreen-tick");
});

When("the other advances the same ticks with sound lines written", function (this: BbWorld) {
  const b = this.txGameB!;
  for (const tone of HEARD_TONES) assert.ok(b.sb.session.recordOffscreenSceneTexture({ tone, lines: LINES[tone]! }).ok);
  for (let i = 0; i < 6; i++) b.orch.advance(b.user, "offscreen-tick");
});

Then("both games produce the byte-identical seeded relationship fold", function (this: BbWorld) {
  const a = this.txGameA!.sb, b = this.txGameB!.sb;
  const fold = (sb: typeof a): string => {
    const ids = [...sb.session.getGameState().house.map((h) => h.id as string), PLAYER as string];
    return JSON.stringify(ids.flatMap((x) => ids.filter((y) => y !== x).map((y) => sb.engine.relationships.edge(x as never, y as never))));
  };
  assert.equal(fold(b), fold(a));
  assert.equal(JSON.stringify(b.engine.events.queryAll()), JSON.stringify(a.engine.events.queryAll()), "the sound lines changed an event");
});

Then("only how an overhear sounded differs between them", function (this: BbWorld) {
  const strip = (sb: NonNullable<BbWorld["txGameA"]>["sb"]): string => JSON.stringify(sb.engine.knowledge.serialize(), (k, v) => (k === "sounded" ? undefined : v));
  assert.equal(strip(this.txGameB!.sb), strip(this.txGameA!.sb));
});

When("the writer fails or no model is configured", function (this: BbWorld) {
  const s = this.txSandbox!.session;
  this.txFailedWrites = [
    s.recordOffscreenSceneTexture({ tone: "no-such-tone", lines: LINES["hushed"]! }).ok,
    s.recordOffscreenSceneTexture({ tone: "hushed", lines: ["   "] }).ok,
  ];
});

Then("an overhear carries no sound line and the game advance is unaffected", function (this: BbWorld) {
  const sb = this.txSandbox!;
  assert.deepEqual(this.txFailedWrites, [false, false]);
  assert.equal(sb.session.overheardSound(hiddenScenes(this)[0]!), undefined);
  assert.ok(sb.session.advanceGame(), "advanceGame returned nothing");
});
