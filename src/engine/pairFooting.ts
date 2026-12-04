/**
 * ORW-1492 (ADR 0023 Q12): a public footing word for a PAIR of houseguests who are here with the player, so the narrator is not left to make a hidden rival warm or an ally cold.
 * Pure. It reads PUBLIC records the player has seen (who the HOH put up, who shares the block) and nothing else: no edge, no soul, no Vault value ever reaches it, and no number comes out.
 * Only a closed word, only for a pair with such a record, and no record means no word. Witnessed pair scenes would widen the sources later, once the engine records them.
 */
export type PairWord = "tense" | "guarded" | "easy";

export interface PairFootingFacts {
  /** The HOH and the nominees as the house knows them this week (public). */
  hoh?: string;
  nominees?: readonly string[];
  /** The member lists of the alliances the PLAYER is in (the player knows who is in them). Two members here: easy with each other. */
  alliances?: ReadonlyArray<readonly string[]>;
}

/** The word for each pair among `here` (ids) that a public record supports, in a stable order. HOH and a nominee: tense. The two nominees together: guarded. */
export function pairFooting(here: readonly string[], facts: PairFootingFacts): Array<{ a: string; b: string; word: PairWord }> {
  const inRoom = new Set(here);
  const out: Array<{ a: string; b: string; word: PairWord }> = [];
  const noms = (facts.nominees ?? []).filter((n) => inRoom.has(n));
  if (facts.hoh && inRoom.has(facts.hoh)) for (const n of noms) if (n !== facts.hoh) out.push({ a: facts.hoh, b: n, word: "tense" });
  if (noms.length === 2 && noms[0] !== noms[1]) out.push({ a: noms[0]!, b: noms[1]!, word: "guarded" });
  for (const members of facts.alliances ?? []) {
    const here2 = members.filter((m) => inRoom.has(m));
    for (let i = 0; i < here2.length; i++) for (let j = i + 1; j < here2.length; j++) {
      const a = here2[i]!, b = here2[j]!;
      if (!out.some((o) => (o.a === a && o.b === b) || (o.a === b && o.b === a))) out.push({ a, b, word: "easy" });
    }
  }
  return out;
}
