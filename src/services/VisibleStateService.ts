import { createHash } from "node:crypto";
import type { EventStore } from "../ports/EventStore";
import type { KnowledgeService } from "../ports/KnowledgeService";
import type { EntityId } from "../domain/ids";
import type { GameEvent } from "../domain/event";
import { classify } from "../domain/event";
import type { KnowledgeFact, Suspicion } from "../domain/knowledge";
import { makeForPlayerScrub, confidenceWord } from "../domain/humanize";
import { isMateriallyDistorted } from "../domain/beliefReliability";

export interface VisibleState {
  forEntity: EntityId;
  visibleEvents: GameEvent[];
  knowledge: KnowledgeFact[];
}

/** A public houseguest roster entry (id → public display name). Non-Vault: names are public facts. */
export type RosterEntry = { id: EntityId; name: string };

/** An event as it leaves for the player: the content scrubbed, and the engine-only `feud` marker dropped (ORW-1611: a quarrel marked `recur` would tell of earlier quarrels the player never saw). */
function outwardEvent(e: GameEvent, scrub: (s: string) => string): GameEvent {
  const { feud: _engineOnly, ...rest } = e;
  return { ...rest, content: scrub(e.content) };
}

/**
 * ORW-1624: the fields of an event that may leave for the player. An ALLOW-LIST, never a strip-list: a field added to `GameEvent` stays inside until it is named here with a reason.
 * (A strip-list leaked `interactionKind`, `sceneParties`, `compRound`, `baseContent` (raw ids that undo the content scrub), `reveal`, and `feud`/`houseLife`/`seenBy` rode the same road.)
 * `witnessSet` is the player's own audience and `hidden` is false on everything that reaches here.
 */
export const OUTWARD_EVENT_KEYS = ["id", "ts", "type", "initiator", "witnessSet", "hidden", "content"] as const;

/** ORW-1624: ids are minted from `events.count()` (and a hidden event takes a number too), so a raw id lets the player count the events they were not shown. Outward an id is an opaque, stable, salted digest (the salt is random per game and never projected). */
function digestId(id: string, salt: string): string {
  return `ev:${createHash("sha256").update(`${salt}|${id}`).digest("hex").slice(0, 16)}`;
}

/**
 * The ONLY state source for outward channels. It reads the non-Vault
 * `EventStore` (filtered to events the entity witnessed) plus the entity's
 * `KnowledgeState`. It has no handle to the Vault — there is no method, and no
 * dependency, by which Vault data could enter the visible projection.
 *
 * Player-facing CONTENT scrub (audit R4-03 / C-01): the raw stores interpolate machine tokens —
 * entity ids (`npc:8`) and pathway/diffusion slugs (`overheard:offscreen:alliance:1:594987875`,
 * a gossip drift suffix ` · more or less#754`) — into event/knowledge content. The narrator
 * receives this content as context, so it must read as PROSE, not plumbing. An optional public
 * roster resolver (wired from the live session — names are public, never Vault) lets this service
 * substitute ids → names and neutralize slug noise via the pure `humanizeForPlayer`. With no roster
 * (the pure in-memory composition has no live cast) it still scrubs slug noise; it just can't name.
 */
export class VisibleStateService {
  /** Optional public-roster provider. Pure/Vault-free: returns id→name pairs for the live cast. */
  private roster: () => readonly RosterEntry[] = () => [];

  constructor(
    private readonly events: EventStore,
    private readonly knowledge: KnowledgeService,
  ) {}

  private idSalt: () => string = () => "";
  /** raw id -> digest (so a sweep over the whole log hashes each id once), and digest -> raw (so a tool that is handed a projected fact id can find the real one). Reset when the salt changes. */
  private digests = new Map<string, string>();
  private raws = new Map<string, string>();
  private digestSalt = "";
  /** the visible-event rank cursor: how many visible events precede log index `rankAt` (see `visibleRankBefore`). */
  private rankAt = 0;
  private rankCount = 0;
  private rankFor: EntityId | null = null;
  /** ORW-1624: the per-game salt of the opaque outward event ids (so a digest cannot be rebuilt from a guessed id). */
  setIdSalt(fn: () => string): void {
    this.idSalt = fn;
  }

  /** ORW-1629: opaque-looking ids a rebuilt projection did not hold: asked again, they answer at once instead of projecting the player's whole knowledge on every request. Cleared when a new digest is minted. */
  private readonly unknownIds = new Set<string>();
  private lastRebuildMs = 0;

  /** The opaque outward form of an engine id (cached). */
  private opaque(id: string): string {
    const salt = this.idSalt();
    if (salt !== this.digestSalt) { this.digests.clear(); this.raws.clear(); this.digestSalt = salt; }
    let d = this.digests.get(id);
    if (d === undefined) { d = digestId(id, salt); this.digests.set(id, d); this.raws.set(d, id); this.unknownIds.clear(); }
    return d;
  }

  /**
   * ORW-1624: the engine id behind a projected (opaque) id, for a tool that was handed one (confront, exposeSecret, tradeSecret). An id that is not a projected one comes back unchanged. If the
   * map has not seen it yet (a restart since the player read it) the player's knowledge is projected once to rebuild it.
   */
  resolveOpaqueId(id: string, entity: EntityId): string {
    if (!id.startsWith("ev:")) return id;
    if (this.unknownIds.has(id) && this.digestSalt === this.idSalt()) return id;
    const now = Date.now();
    const salted = this.digestSalt !== this.idSalt();
    if (salted || (!this.raws.has(id) && now - this.lastRebuildMs >= 1000)) { this.lastRebuildMs = now; this.getVisibleStateFor(entity); } // at most one rebuild a second, however many different ids ask: a stream of made-up ids cannot force a scan each
    const raw = this.raws.get(id);
    if (raw === undefined) { if (this.unknownIds.size >= 256) this.unknownIds.clear(); this.unknownIds.add(id); }
    return raw ?? id;
  }

  /**
   * ORW-1624: the outward `ts` of an event is its place among the events THIS entity witnessed (0, 1, 2 ...), never the engine's own `ts`: that is `events.count()` on several records, and two
   * of them at 212 and 230 would tell the player that 17 events happened out of their sight. The visible order is append-only, so a rank is stable; a cursor keeps the delta tail O(delta).
   */
  private visibleRankBefore(entity: EntityId, index: number): number {
    if (this.rankFor !== entity || index < this.rankAt || this.events.count() < this.rankAt) { this.rankFor = entity; this.rankAt = 0; this.rankCount = 0; }
    if (index > this.rankAt) {
      for (const e of this.events.eventsSince(this.rankAt).slice(0, index - this.rankAt)) if (classify(e, entity) === "VISIBLE") this.rankCount++;
      this.rankAt = index;
    }
    return this.rankCount;
  }

  private outward(e: GameEvent, scrub: (s: string) => string, rank: number): GameEvent {
    const out: Record<string, unknown> = {};
    for (const k of OUTWARD_EVENT_KEYS) out[k] = (e as unknown as Record<string, unknown>)[k];
    out.id = this.opaque(e.id);
    out.ts = rank;
    out.content = scrub(e.content);
    return out as unknown as GameEvent;
  }

  /** Wire the public roster so player-facing content names houseguests instead of echoing ids. */
  setRoster(fn: () => readonly RosterEntry[]): void {
    this.roster = fn;
  }

  /** The live public roster (id → public name). Vault-free — names only; for surface-side scrubs. */
  publicRoster(): readonly RosterEntry[] {
    return this.roster();
  }

  /** The player-facing content scrub: ids → names + slug-noise neutralized (Vault-free, pure). */
  private clean(content: string): string {
    return makeForPlayerScrub(this.roster())(content);
  }

  /**
   * ORW-1624: the pathway as the player may hold it. An overheard fact's pathway carries the hidden scene's own id (`overheard:offscreen:<type>:<event count>:...`), which names the scene's kind
   * and counts the events: only the kind crosses ("overheard"). Who told them ("told-by:<houseguest>") is a person the player met, so it stays; "witnessed", "diary-room" and the like are kinds already.
   */
  private outwardPathway(pathway: string): string {
    if (pathway.startsWith("told-by:")) return pathway;
    const colon = pathway.indexOf(":");
    return colon < 0 ? pathway : pathway.slice(0, colon);
  }

  /**
   * Project one knowledge fact into its OUTWARD-safe shape (#1239 — the Memory Wall projection audit):
   *   - STRIP `originalContent` — the undistorted TRUTH behind a distorted belief. The player does not
   *     hold that; carrying it outward leaks truth through the distortion model (0002/0094 dramatic
   *     irony collapses). This is the priority leak fix: strip it at the boundary so NO downstream
   *     consumer can ever render it (defense-in-depth beyond the FE route's own drop, PR #1238).
   *   - STRIP the raw belief NUMBERS (`confidence` / `distortion` / `hops`): "never show the player a
   *     number", and the number shouldn't cross the boundary at all. They are replaced by…
   *   - ADD Vault-safe QUALITATIVE words computed from those numbers before they're dropped: a
   *     `confidenceBand` clarity word (`confidenceWord`) and a `distorted` boolean
   *     (`isMateriallyDistorted`, single-sourced from the 0094 thresholds).
   * `content` is already scrubbed by the caller. Byte-identical for a plain witnessed fact (no belief
   * metadata ⇒ no numbers to strip; `confidenceBand`="clearly" from the default certainty, `distorted`=false).
   */
  private toPlayerKnowledge(fact: KnowledgeFact, rank: number): KnowledgeFact {
    // Omit the truth-leak + raw-number fields; keep everything else (id, content, pathway, subject, …).
    const { originalContent, confidence, distortion, hops, ...safe } = fact;
    return {
      ...safe,
      pathway: this.outwardPathway(fact.pathway),
      ts: rank, // ORW-1624: the place among the facts this player holds, never the knowledge store's global tick (a gap would count the gossip they never heard)
      id: this.opaque(fact.id), // ORW-1624: ids are minted from the event count; the player holds only the digest
      ...(fact.factId !== undefined ? { factId: this.opaque(fact.factId) } : {}),
      ...(fact.sourceEventId !== undefined ? { sourceEventId: this.opaque(fact.sourceEventId) } : {}),
      confidenceBand: confidenceWord(confidence ?? 1),
      distorted: isMateriallyDistorted({ confidence, distortion }),
    };
  }

  getVisibleStateFor(entity: EntityId): VisibleState {
    // Build the scrub ONCE for this read (the id matcher compiles once), then apply it across the whole
    // visible log + knowledge — instead of recompiling 16 per-id regexes for every event/fact. The
    // projection cleans the entire growing log per commit (the checkpoint's vault-leak sweep), so this
    // batch reuse was the dominant per-season cost (CPU-profiled). Byte-identical to per-item cleaning.
    const scrub = makeForPlayerScrub(this.roster());
    return {
      forEntity: entity,
      visibleEvents: this.events
        .query({ witnessedBy: entity })
        .map((e) => outwardEvent(e, scrub)),
      knowledge: this.knowledge
        .knownTo(entity)
        .map((k, i) => this.toPlayerKnowledge({ ...k, content: scrub(k.content), ...(k.gist !== undefined ? { gist: scrub(k.gist) } : {}) }, i)),
    };
  }

  /**
   * 0065 Part E — the player-visible events appended AT OR AFTER `fromIndex` in the append-only log, in
   * order: the O(Δ) delta tail. It slices the immutable log tail FIRST (`eventsSince` — copies only
   * Δ elements) and then applies the SAME witness filter + roster scrub `getVisibleStateFor` uses — so
   * the result is Vault-free by construction (hidden events the entity never witnessed are dropped) and
   * the work is bounded by the number of events since `fromIndex`, never the whole log. `fromIndex` is
   * an event-log length (a count), clamped to `[0, total]`.
   */
  visibleEventsSince(entity: EntityId, fromIndex: number): GameEvent[] {
    const scrub = makeForPlayerScrub(this.roster());
    const from = Math.max(0, Math.min(fromIndex, this.events.count()));
    let rank = this.visibleRankBefore(entity, from);
    return this.events
      .eventsSince(from)
      .filter((e) => classify(e, entity) === "VISIBLE")
      .map((e) => outwardEvent(e, scrub));
  }

  /**
   * The entity's pathway-free hunches. Non-Vault: a suspicion is, by definition,
   * a belief with no in-game pathway — it carries no Vault content. A social read
   * (0012) may hint at these without naming any off-screen event.
   */
  suspicionsFor(entity: EntityId): Suspicion[] {
    return this.knowledge.suspicionsOf(entity).map((s, i) => {
      const { confidence, ...rest } = s; // ORW-1624: the raw number never crosses; a word does
      return { ...rest, ts: i, id: this.opaque(s.id), content: this.clean(s.content), confidenceBand: confidenceWord(confidence ?? 0.3) } as Suspicion // a hunch the model gave no certainty for is a faint one, never "clearly";
    });
  }
}
