import { describe, it, expect } from "vitest";
import { GameSessionRegistry } from "../../src/composition/registry";
import { Orchestrator } from "../../src/composition/orchestrator";
import { InMemoryEventStore } from "../../src/adapters/inmemory/InMemoryEventStore";
import { InMemoryKnowledgeService } from "../../src/adapters/inmemory/InMemoryKnowledgeService";
import { ACTIONS, actionLine } from "../../src/engine/houseLife";
import type { ActionKind } from "../../src/engine/houseLife";
import { ACTION_TOPIC, catchChance, overheardGist, retellGist, type HeardScene } from "../../src/engine/overheardSound";
import { surfaceOverheard } from "../../src/engine/presence";
import { renderSurfacedFacts } from "../../src/engine/momentPrompts";
import { humanizeIds } from "../../src/domain/humanize";
import { PLAYER, npc } from "../../src/domain/ids";
import type { VoiceProfile } from "../../src/domain/voiceProfile";

// ORW-1526: what carries through a wall - who the other voice was, and roughly what about. Never the scheme. Roles only.

const SPEAKER = npc(1), PARTNER = npc(2), THIRD = npc(3);
/** The whole grammar a gist may be built from. */
const CLAUSE = /^(the other voice was npc:\d+|it sounded like talk about (other people|the game|votes)|(npc:\d+|player)'s name came up)$/;
const voice = (energy: string, rhythm: string, directness: string): VoiceProfile => ({ energy, rhythm, directness, register: "plainspoken", humor: "dry", stressTell: "x", signature: "x", lexicon: [] });
const LOUD = voice("manic", "rambling", "blunt"), QUIET = voice("flat", "clipped", "evasive");
const scene = (id: string, action: ActionKind): HeardScene & { id: string } => ({
  id, initiator: SPEAKER, type: ACTIONS[action].fold ?? "strategy", witnessSet: [SPEAKER, PARTNER],
  content: `${actionLine({ actor: SPEAKER, kind: action, with: [PARTNER], about: THIRD } as never)} SENTINEL-SECRET npc:9`,
  houseLife: { action, about: THIRD, manner: "SENTINEL-MANNER", habit: "SENTINEL-HABIT", ritual: "SENTINEL-RITUAL" } as never,
});
const gists = (action: ActionKind, v: VoiceProfile = LOUD, muffled = false, n = 300) =>
  Array.from({ length: n }, (_, i) => overheardGist(scene(`offscreen:${action}:${i}`, action), { seed: 7, voice: v, muffled }));

describe("ORW-1526: the gist of an overheard off-screen scene", () => {
  it("wall: only the fixed clauses, only the people in the scene or named in it, never the line, manner, habit or motive word", () => {
    for (const action of Object.keys(ACTIONS) as ActionKind[]) {
      for (const g of gists(action, LOUD, false, 80)) {
        if (g === undefined) continue;
        const clauses = g.split("; ");
        for (const c of clauses) expect(c, `${action}: ${g}`).toMatch(CLAUSE);
        for (const id of g.match(/npc:\d+/g) ?? []) expect([PARTNER, THIRD]).toContain(id);
        // never the whole scheme: a name with its subject matter is never caught together
        expect(clauses.some((c) => c.endsWith("name came up")) && clauses.some((c) => c.startsWith("it sounded"))).toBe(false);
        expect(g).not.toMatch(/SENTINEL|alliance|pitch|betray|frame|plant|recruit|beg|promise|campaign|wedge|flip/i);
      }
    }
  });

  it("the player's own name, when it carries, reads as their name and not as an id", () => {
    const heard = Array.from({ length: 80 }, (_, i) => overheardGist({ ...scene(`offscreen:me${i}`, "beg"), houseLife: { action: "beg", about: PLAYER } }, { seed: 7, voice: LOUD, muffled: false }))
      .find((g) => g?.endsWith("name came up"))!;
    expect(heard).toBeDefined();
    const shown = humanizeIds(heard, [{ id: PLAYER, name: "Role Player-Name" }, { id: PARTNER, name: "Role Partner" }]);
    expect(shown).toContain("Role Player-Name's name came up");
    expect(shown).not.toMatch(/npc:|\bplayer's/);
  });

  it("every action with a topic is a real action", () => {
    for (const a of ACTION_TOPIC.keys()) expect(Object.keys(ACTIONS)).toContain(a);
  });

  it("different intentions sound alike: the topic never tells a pitch from a promise, or a plea from a campaign", () => {
    const topics = (a: ActionKind) => new Set(gists(a).flatMap((g) => g?.match(/talk about [a-z ]+/g) ?? []));
    for (const group of [["pitch", "make-a-promise", "check-in", "recruit"], ["beg", "campaign-against", "count-votes", "flip-a-vote"], ["frame", "fish", "leak", "gossip"]] as ActionKind[][]) {
      const first = topics(group[0]!);
      expect(first.size).toBe(1);
      for (const a of group) expect(topics(a), a).toEqual(first);
    }
  });

  it("partial and varied: a loud careless speaker gives away more than a quiet one, and a closed door less", () => {
    const share = (v: VoiceProfile, muffled = false) => gists("pitch", v, muffled).filter((g) => g !== undefined).length;
    expect(share(LOUD)).toBeGreaterThan(share(QUIET));
    expect(share(LOUD)).toBeGreaterThan(share(LOUD, true));
    expect(share(QUIET)).toBeGreaterThan(0);
    expect(share(LOUD)).toBeLessThan(300); // sometimes nothing more than the voice
    expect(new Set(gists("pitch")).size).toBeGreaterThan(3);
    expect(catchChance({ voice: LOUD, muffled: false })).toBeLessThan(1);
  });

  it("the same seed and scene always give the same gist; another seed varies it", () => {
    const run = (seed: number) => Array.from({ length: 40 }, (_, i) => overheardGist(scene(`offscreen:k${i}`, "pitch"), { seed, voice: LOUD, muffled: false }));
    expect(run(1)).toEqual(run(1));
    expect(run(1)).not.toEqual(run(2));
  });

  it("a first retelling is faithful; later ones may lose or shift it, never add a person", () => {
    const g = `the other voice was ${PARTNER}; it sounded like talk about the game`;
    expect(retellGist(g, 1, "a")).toBe(g);
    const later = Array.from({ length: 200 }, (_, i) => retellGist(g, 2, `k${i}`));
    expect(later.some((x) => x !== g)).toBe(true);
    for (const x of later) for (const c of x?.split("; ") ?? []) expect(c).toMatch(CLAUSE);
    for (const x of later) expect(x?.match(/npc:\d+/g) ?? []).toEqual(x?.includes("npc:") ? [PARTNER] : []);
  });

  it("the gist goes with the fact when it is passed on, and the narrator reads it", () => {
    const events = new InMemoryEventStore();
    const k = new InMemoryKnowledgeService(events);
    const content = `${SPEAKER} talked strategy with ${PARTNER}`;
    events.record({ id: "offscreen:h", ts: 1, type: "strategy", initiator: SPEAKER, witnessSet: [SPEAKER, PARTNER], hidden: true, content });
    const gist = "it sounded like talk about votes";
    surfaceOverheard(THIRD, { eventId: "offscreen:h", content, heard: SPEAKER, gist, knowledge: k });
    const f = k.knownTo(THIRD).at(-1)!;
    expect(f.gist).toBe(gist);
    expect(k.transmitGossip(THIRD, PLAYER, { content: f.content, factId: f.id, hops: 1 }, `told-by:${THIRD}`).gist).toBe(gist);
    expect(k.surfaceInformationTo(npc(4), { content: f.content }, `told-by:${THIRD}`)?.gist).toBe(gist);
    expect(k.transmitGossip(PARTNER, PLAYER, { content: "something else", factId: "other" }, `told-by:${PARTNER}`).gist).toBeUndefined();
    expect(renderSurfacedFacts([{ content: SPEAKER, gist }])).toContain(`(what carried: ${gist})`);
    const restored = new InMemoryKnowledgeService(events);
    restored.load(k.serialize());
    expect(restored.knownTo(THIRD).at(-1)!.gist).toBe(gist);
  });

  it("played ticks: a gist sits only on an overhear (or a retelling), names only that scene's people, and the player sees names, not ids", () => {
    let carried = 0;
    for (const seed of [11, 12, 13, 14]) {
      const reg = new GameSessionRegistry();
      const orch = new Orchestrator(reg, { now: () => seed }, { seed });
      const sb = reg.sandboxFor(`gist-${seed}`);
      sb.session.createCharacter({ playerName: "The Player", seed });
      for (let i = 0; i < 60; i++) orch.advance(`gist-${seed}`, "offscreen-tick");
      const events = sb.engine.events.queryAll();
      for (const [holder, facts] of Object.entries(sb.engine.knowledge.serialize().knowledge)) {
        for (const f of facts) {
          if (f.gist === undefined) continue;
          carried++;
          for (const c of f.gist.split("; ")) expect(c).toMatch(CLAUSE);
          if (!f.pathway.startsWith("overheard:")) continue;
          const e = events.find((x) => `overheard:${x.id}` === f.pathway)!;
          expect(e.witnessSet).not.toContain(holder);
          const allowed = [...e.witnessSet, e.houseLife?.about];
          for (const id of f.gist.match(/npc:\d+|\bplayer\b/g) ?? []) expect(allowed).toContain(id);
        }
      }
      for (const f of sb.player.getVisibleState().knowledge) expect(f.gist ?? "").not.toMatch(/npc:\d/);
    }
    expect(carried).toBeGreaterThan(0);
  });
});
